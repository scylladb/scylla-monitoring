#!/usr/bin/env python3
# Checks configure_scylla_datasource.py: the datasource file and certificates
# each option writes, on top of the settings that are there, and the container
# it restarts; and grafana-datasource.sh, which start-all.sh runs: when it keeps
# the file, copies the template or changes only the login.
# Run: python3 tests/test_configure_scylla_datasource.py
import contextlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import yaml

SCRIPT = "configure_scylla_datasource.py"
CERT_DIR = "/var/lib/grafana/provisioning/scylla-certs/"
FAKE_DOCKER = r"""#!/bin/bash
echo "$*" >>"$DOCKER_LOG"
case "$1" in
ps) echo "$DOCKER_PS" ;;
inspect) printf '/%s\n/var/lib/grafana/provisioning=%s\n' "${!#}" "$DOCKER_SOURCE" ;;
restart) exit ${DOCKER_RESTART_STATUS:-0} ;;
esac
"""


class Monitor:
    """A copy of the files the scripts need, and a docker that only records."""

    def __init__(self, tmp, image=False):
        self.dir = os.path.join(tmp, "monitoring dir")
        os.makedirs(os.path.join(self.dir, "grafana"))
        for f in (SCRIPT, "grafana-datasource.sh", "grafana/datasource.yml", "grafana/datasource.loki.yml",
                  "grafana/datasource.scylla.yml", "grafana/datasource.psswd.scylla.yml"):
            shutil.copy(f, os.path.join(self.dir, f))
        if image:  # as set_scylla_datasource_json_data of the cloud images does
            for f in ("datasource.scylla.yml", "datasource.psswd.scylla.yml"):
                path = os.path.join(self.dir, "grafana", f)
                text = open(path).read()
                assert "    host: ''\n" in text
                open(path, "w").write(text.replace(
                    "    host: ''\n", "    host: ''\n    connectionScope: 'any'\n    enableTls: true\n    tlsSkipVerify: true\n"))
        self.bin = os.path.join(tmp, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "docker"), "w") as f:
            f.write(FAKE_DOCKER)
        os.chmod(os.path.join(self.bin, "docker"), 0o755)
        self.log = os.path.join(tmp, "docker.log")

    def path(self, name="datasources/datasource.scylla.yml", stack=""):
        return os.path.join(self.dir, "grafana", stack, "provisioning", name)

    def run(self, cmd, stdin="", status=0, **env):
        environ = {k: v for k, v in os.environ.items() if not k.startswith("SCYLLA_")}
        environ.update(env, PATH=self.bin + ":" + environ["PATH"], DOCKER_LOG=self.log)
        environ.setdefault("DOCKER_SOURCE", self.path(""))
        open(self.log, "w").close()
        r = subprocess.run(cmd, cwd=self.dir, input=stdin, env=environ, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True)
        assert r.returncode == status, (cmd, r.returncode, r.stdout)
        return r.stdout

    def configure(self, *args, **kwargs):
        return self.run([sys.executable, SCRIPT] + list(args), **kwargs)

    def start(self, *args, **kwargs):
        """What start-all.sh runs for the datasources."""
        return self.run(["./grafana-datasource.sh", "-p", "aprom:9090", "-m", "aalert:9093"] + list(args), **kwargs)

    def text(self, **kwargs):
        with open(self.path(**kwargs)) as f:
            return f.read()

    def datasource(self, **kwargs):
        doc = yaml.safe_load(self.text(**kwargs))
        assert doc["apiVersion"] == 1 and len(doc["datasources"]) == 1, doc
        ds = doc["datasources"][0]
        assert ds["name"] == "scylla-datasource" and ds["type"] == "scylladb-scylla-datasource", ds
        return ds

    def restarted(self):
        return [line.split()[1] for line in open(self.log) if line.startswith("restart ")]


@contextlib.contextmanager
def monitor(**kwargs):
    with tempfile.TemporaryDirectory() as tmp:
        yield Monitor(tmp, **kwargs)


def make_certs(d):
    """A CA, and two client certificates."""
    def openssl(*args):
        subprocess.run(("openssl",) + args, check=True, cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.crt", "-subj", "/CN=ca")
    for name in ("one", "two"):
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", name + ".key", "-out", name + ".csr", "-subj",
                "/CN=" + name)
        openssl("x509", "-req", "-in", name + ".csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial", "-out",
                name + ".crt")
    openssl("rsa", "-aes256", "-passout", "pass:secret", "-in", "one.key", "-out", "encrypted.key")


def test_login(certs):
    with monitor() as m:
        m.configure("--hosts", "10.0.0.1, 10.0.0.2", "--user", "monitor", "--password-file", "-", stdin="first\n")
        ds = m.datasource()
        assert ds["jsonData"] == {"host": "10.0.0.1,10.0.0.2"}, ds
        assert ds["secureJsonData"] == {"user": "monitor", "password": "first"}, ds
        assert stat.S_IMODE(os.stat(m.path()).st_mode) == 0o600
        # rotation: only the password changes
        with open(os.path.join(m.dir, "new"), "w") as f:
            f.write("second")
        m.configure("--password-file", "new")
        assert m.datasource() == dict(ds, secureJsonData={"user": "monitor", "password": "second"})
        # YAML's special characters stay as they are; Grafana reads $$ as $
        m.configure("--password-file", "-", stdin="a'b\"c: #$HOME {} \\")
        assert m.datasource()["secureJsonData"]["password"] == "a'b\"c: #$$HOME {} \\"
        m.configure("--no-login")
        assert "secureJsonData" not in m.datasource()
        assert m.datasource()["jsonData"] == ds["jsonData"]


def test_tls(certs):
    c = lambda name: os.path.join(certs, name)
    with monitor() as m:
        m.configure("--hosts", "10.0.0.1", "--ca", c("ca.crt"), "--client-cert", c("one.crt"),
                    "--client-key", c("one.key"))
        tls = {"host": "10.0.0.1", "enableTls": True, "tlsSkipVerify": False, "tlsCaCertPath": CERT_DIR + "ca.crt",
               "tlsClientCertPath": CERT_DIR + "client.crt", "tlsClientKeyPath": CERT_DIR + "client.key"}
        assert m.datasource()["jsonData"] == tls, m.datasource()
        assert stat.S_IMODE(os.stat(m.path("scylla-certs")).st_mode) == 0o700
        for name, source in (("ca.crt", "ca.crt"), ("client.crt", "one.crt"), ("client.key", "one.key")):
            path = m.path("scylla-certs/" + name)
            assert open(path).read() == open(c(source)).read()
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        # rotation: only the client certificate changes
        m.configure("--client-cert", c("two.crt"), "--client-key", c("two.key"))
        assert m.datasource()["jsonData"] == tls
        assert open(m.path("scylla-certs/client.crt")).read() == open(c("two.crt")).read()
        assert open(m.path("scylla-certs/ca.crt")).read() == open(c("ca.crt")).read()
        m.configure("--tls-verify", "off")
        assert m.datasource()["jsonData"] == dict(tls, tlsSkipVerify=True)
        m.configure("--tls", "off")
        assert m.datasource()["jsonData"] == {"host": "10.0.0.1", "enableTls": False, "tlsSkipVerify": True}
        assert not os.path.exists(m.path("scylla-certs"))


def test_image(certs):
    """On an image, an option changes its own setting only: hosts alone keep TLS on."""
    with monitor(image=True) as m:
        m.start(SCYLLA_USER="monitor", SCYLLA_PSSWD="first")
        m.configure("--hosts", "10.0.0.1")
        assert m.datasource()["jsonData"] == {"host": "10.0.0.1", "enableTls": True, "tlsSkipVerify": True}
        assert m.datasource()["secureJsonData"] == {"user": "monitor", "password": "first"}
        m.configure("--ca", os.path.join(certs, "ca.crt"))
        assert m.datasource()["jsonData"]["tlsSkipVerify"] is False


def test_rejected(certs):
    """A mistake changes nothing, and no message has the password."""
    c = lambda name: os.path.join(certs, name)
    with monitor() as m:
        m.configure("--hosts", "10.0.0.1", "--ca", c("ca.crt"))
        before = m.text(), sorted(os.listdir(m.path("scylla-certs")))
        for args, status, message in (
                ([], 2, "nothing to configure"),
                (["--stack", "1"], 2, "nothing to configure"),
                (["--stack", "../x", "--tls", "on"], 2, "not a stack id"),
                (["--client-cert", c("one.crt")], 2, "go together"),
                (["--tls", "off", "--ca", c("ca.crt")], 2, "cannot be used"),
                (["--no-login", "--user", "u"], 2, "cannot be used"),
                (["--client-cert", c("one.crt"), "--client-key", c("two.key")], 1, "not a PEM certificate and its key"),
                (["--client-cert", c("one.crt"), "--client-key", c("encrypted.key")], 1, "passphrase"),
                (["--ca", c("one.key")], 1, "not a PEM certificate"),
                (["--ca", c("missing")], 1, "missing"),
                (["--hosts", " , "], 1, "no host"),
                (["--user", "u"], 1, "needs --password-file"),
                (["--user", "u", "--password-file", "-"], 1, "empty"),
                (["--password-file", "/dev/null"], 1, "no user is configured")):
            out = m.configure(*args, status=status)
            assert message in out, (args, out)
            assert (m.text(), sorted(os.listdir(m.path("scylla-certs")))) == before, args
            assert not m.restarted(), args
        with open(m.path(), "w") as f:
            f.write("password: 'hunter2\n")
        out = m.configure("--tls", "on", status=1)
        assert "--reset" in out and "hunter2" not in out, out


def test_reset(certs):
    with monitor() as m:
        m.configure("--hosts", "10.0.0.1", "--ca", os.path.join(certs, "ca.crt"))
        m.configure("--reset", "--hosts", "10.0.0.2")
        assert m.datasource()["jsonData"] == {"host": "10.0.0.2"}
        m.configure("--reset")
        assert m.datasource() == yaml.safe_load(open("grafana/datasource.scylla.yml"))["datasources"][0]
        assert SCRIPT not in m.text() and not os.path.exists(m.path("scylla-certs"))


def test_failed_write(certs):
    """The certificates stay when the file that refers to them cannot be replaced."""
    c = lambda name: os.path.join(certs, name)
    with monitor() as m:
        m.configure("--hosts", "h", "--ca", c("ca.crt"), "--client-cert", c("one.crt"), "--client-key", c("one.key"))
        before = m.text()
        os.chmod(m.path("datasources"), 0o500)
        try:
            for option in (["--tls", "off"], ["--reset"]):
                m.configure(*option, status=1)
                assert m.text() == before
                assert sorted(os.listdir(m.path("scylla-certs"))) == ["ca.crt", "client.crt", "client.key"]
        finally:
            os.chmod(m.path("datasources"), 0o700)
        # a reset with a CA leaves no client certificate behind
        m.configure("--reset", "--hosts", "h", "--ca", c("ca.crt"))
        assert os.listdir(m.path("scylla-certs")) == ["ca.crt"]


def test_restart(certs):
    """The running Grafana that mounts the directory restarts, whatever its name."""
    with monitor() as m:
        assert "not running" in m.configure("--hosts", "h")
        assert "Restarted agraf-3001" in m.configure("--hosts", "h", DOCKER_PS="agraf-3001")
        assert m.restarted() == ["agraf-3001"]
        m.configure("--hosts", "h", DOCKER_PS="agraf", DOCKER_SOURCE="/another/grafana/provisioning")
        assert not m.restarted()
        m.configure("--hosts", "h", "--no-restart", DOCKER_PS="agraf")
        assert not m.restarted()
        out = m.configure("--hosts", "h", status=1, DOCKER_PS="agraf", DOCKER_RESTART_STATUS="1")
        assert "Grafana was not restarted" in out, out
        # a secondary stack has its own directory
        m.configure("--stack", "2", "--hosts", "second", DOCKER_PS="agraf-3002",
                    DOCKER_SOURCE=m.path("", stack="stack/2"))
        assert m.datasource(stack="stack/2")["jsonData"] == {"host": "second"}
        assert m.datasource()["jsonData"] == {"host": "h"}
        assert m.restarted() == ["agraf-3002"]


def test_start(certs):
    """grafana-datasource.sh writes the file when it is missing or when it gets a login."""
    login = dict(SCYLLA_USER="monitor", SCYLLA_PSSWD="it's & $1")
    with monitor() as m:
        m.start()
        assert m.text() == open("grafana/datasource.scylla.yml").read()
        m.start(**login)
        with_login = m.text()
        assert m.datasource()["secureJsonData"] == {"user": "monitor", "password": "it's & $1"}
        assert stat.S_IMODE(os.stat(m.path()).st_mode) == 0o600
        # without a login the file stays; half a login is none
        m.start()
        assert m.text() == with_login
        m.start(SCYLLA_USER="other")
        assert m.text() == with_login
        # the other datasources are written each time
        m.run(["./grafana-datasource.sh", "-p", "other:1", "-m", "am:2"])
        assert "other:1" in open(m.path("datasources/datasource.yaml")).read()


def test_start_after_configure(certs):
    """start-all.sh keeps the script's file without a login, and replaces it with one."""
    for stack, args in (("", []), ("stack/1", ["-s", "1"])):
        with monitor() as m:
            m.configure(*(["--stack", "1"] if stack else []), "--hosts", "10.0.0.1", "--ca", os.path.join(certs, "ca.crt"),
                        "--user", "monitor", "--password-file", "-", stdin="first")
            before = m.text(stack=stack)
            m.start(*args)
            assert m.text(stack=stack) == before
            m.start(*args, SCYLLA_USER="monitor", SCYLLA_PSSWD="second")
            assert m.datasource(stack=stack)["secureJsonData"] == {"user": "monitor", "password": "second"}
            assert "10.0.0.1" not in m.text(stack=stack) and SCRIPT not in m.text(stack=stack)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as certs:
        make_certs(certs)
        for test in (test_login, test_tls, test_image, test_rejected, test_reset, test_failed_write, test_restart, test_start,
                     test_start_after_configure):
            test(certs)
            print("ok " + test.__name__)
