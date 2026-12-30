#!/usr/bin/env python3
# Starts two ScyllaDB nodes, one that authenticates by password and one by
# client certificate, and the monitoring stack with start-all.sh. Rotates the
# password and the client certificate with configure_scylla_datasource.py, and
# the password with start-all.sh, and reads system.clients through Grafana as
# the CQL dashboard does. The rows show the user and the encryption of Grafana's
# own connection. Each rotation first checks that the old credentials fail.
# The stack runs from a copy of the repository, on ports, a network and
# containers of its own. Skipped without docker or the images. It takes about
# a minute.
# Run: python3 tests/test_scylla_datasource_e2e.py
#   SCYLLA_VERSION  the ScyllaDB image (default 2026.2)
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

import yaml

SCYLLA_IMAGE = "scylladb/scylla:" + os.environ.get("SCYLLA_VERSION", "2026.2")
NET, SUBNET = "scylla-datasource-e2e", "172.29.77.0/24"
PASSWORD_NODE, CERT_NODE = "172.29.77.11", "172.29.77.12"
NODES = {PASSWORD_NODE: NET + "-password", CERT_NODE: NET + "-cert"}
GRAFANA_PORT, PROM_PORT, AM_PORT = "13371", "19371", "19372"
GRAFANA, PROM, AM = "agraf-" + GRAFANA_PORT, "aprom-" + PROM_PORT, "aalert-" + AM_PORT
URL = "http://127.0.0.1:" + GRAFANA_PORT
CLIENTS = "select address, username, ssl_enabled, driver_name from system.clients"
MINE = "grafana-e2e"  # the CQL user; the certificates also have MINE-2


def output(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, universal_newlines=True, **kwargs).stdout


def docker(*args, check=True):
    return subprocess.run(("docker",) + args, check=check, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                          universal_newlines=True)


def version(name):
    return output("bash", "-c", ". ./versions.sh && echo $" + name).strip()


def wait_for(what, fn, seconds=60):
    """fn's first true value; it may raise until the server answers."""
    end, error = time.time() + seconds, None
    while time.time() < end:
        try:
            value = fn()
            if value:
                return value
        except (OSError, ValueError, subprocess.CalledProcessError) as e:
            error = e
        time.sleep(0.5)
    raise AssertionError("timed out waiting for %s: %s" % (what, error))


def make_certs(d):
    """ca signs the nodes, client-ca the clients: one and two."""
    def openssl(*args):
        subprocess.run(("openssl",) + args, check=True, cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.makedirs(d)
    for ca in ("ca", "client-ca", "other-ca"):
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", ca + ".key", "-out", ca + ".crt",
                "-subj", "/CN=" + ca)
    with open(os.path.join(d, "node.ext"), "w") as f:
        f.write("subjectAltName=" + ",".join("IP:" + ip for ip in NODES))
    for name, cn, ca, extra in (("node", "node", "ca", ["-extfile", "node.ext"]), ("one", MINE, "client-ca", []),
                                ("two", MINE + "-2", "client-ca", [])):
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", name + ".key", "-out", name + ".csr",
                "-subj", "/CN=" + cn)
        openssl("x509", "-req", "-in", name + ".csr", "-CA", ca + ".crt", "-CAkey", ca + ".key", "-CAcreateserial",
                "-out", name + ".crt", *extra)
    for f in os.listdir(d):
        os.chmod(os.path.join(d, f), 0o644)  # the node reads them as another user


def cql(node, statements):
    """Runs the statements on the maintenance socket, which needs no login."""
    subprocess.run(["docker", "exec", "-i", NODES[node], "cqlsh", "/var/lib/scylla/cql.m"], input=statements,
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, universal_newlines=True, timeout=30)


def start_node(tmp, ip, authenticator):
    config = os.path.join(tmp, ip + ".yaml")
    with open(config, "w") as f:
        f.write(output("docker", "run", "--rm", "--entrypoint", "cat", SCYLLA_IMAGE, "/etc/scylla/scylla.yaml"))
        f.write("\n" + yaml.safe_dump({
            "authenticator": authenticator,
            "auth_certificate_role_queries": [{"source": "SUBJECT", "query": r"CN=([^,\s]+)"}],
            "native_transport_port_ssl": 9142,
            "client_encryption_options": {"enabled": True, "certificate": "/certs/node.crt", "keyfile": "/certs/node.key",
                                          "truststore": "/certs/client-ca.crt", "require_client_auth": True}}))
    os.chmod(config, 0o644)
    docker("run", "-d", "--name", NODES[ip], "--net", NET, "--ip", ip, "-v", config + ":/etc/scylla/scylla.yaml:z",
           "-v", os.path.join(tmp, "certs") + ":/certs:ro,z", SCYLLA_IMAGE, "--smp", "1", "--memory", "1G",
           "--overprovisioned", "1", "--developer-mode", "1")
    wait_for("ScyllaDB " + ip, lambda: cql(ip, "SELECT key FROM system.local;") is None)


class Monitor:
    def __init__(self, tmp):
        """A copy of the files in git, without env.sh and the other local files."""
        self.dir = os.path.join(tmp, "monitoring")
        for f in output("git", "ls-files").splitlines() + ["configure_scylla_datasource.py"]:
            if os.path.isfile(f) and f.split("/")[0] not in ("docs", "packer", "tests") or f.endswith("metrics.yaml"):
                os.makedirs(os.path.join(self.dir, os.path.dirname(f)), exist_ok=True)
                shutil.copy(f, os.path.join(self.dir, f))
        self.certs = os.path.join(tmp, "certs")

    def run(self, *cmd, stdin="", **env):
        environ = {k: v for k, v in os.environ.items() if not k.startswith(("SCYLLA_", "GF_", "GRAFANA_"))}
        r = subprocess.run(cmd, cwd=self.dir, env=dict(environ, **env), input=stdin, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True)
        assert r.returncode == 0, "%s\n%s" % (" ".join(cmd), r.stdout)
        return r.stdout

    def start(self, **env):
        # not kill-all.sh, which also removes the Loki of another stack
        docker("rm", "-f", GRAFANA, PROM, AM, check=False)
        self.run("./start-all.sh", "-g", GRAFANA_PORT, "-p", PROM_PORT, "-m", AM_PORT, "-A", "127.0.0.1", "-D",
                 "--net " + NET, "--servers", PASSWORD_NODE, "--no-log-collector", "--no-renderer", "--no-manager",
                 "-c", "GF_PLUGINS_PREINSTALL_DISABLED=true", **env)
        self.wait()

    def wait(self):
        wait_for("Grafana", lambda: request("/api/health")["database"] == "ok")

    def configure(self, *args, stdin=""):
        prometheus = started(PROM)
        args = [os.path.join(self.certs, a) if a.endswith((".crt", ".key")) else a for a in args]
        assert "Restarted " + GRAFANA in self.run(sys.executable, "configure_scylla_datasource.py", *args, stdin=stdin)
        assert started(PROM) == prometheus, "only Grafana should restart"
        self.wait()

    def restart_grafana(self):
        """Closes Grafana's CQL connections: an open one outlives a rotation."""
        docker("restart", GRAFANA)
        self.wait()


def started(container):
    return output("docker", "inspect", "-f", "{{.Id}} {{.State.StartedAt}}", container)


def request(path, body=None):
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body else None,
                                 {"Content-Type": "application/json", "Authorization": "Basic YWRtaW46YWRtaW4="})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        text = e.read().decode()  # a query that fails has its error in the body
        if '"results"' in text:
            return json.loads(text)
        raise


def query(node):
    """The connections of Grafana the node lists, as (user, encrypted), or the error."""
    uid = request("/api/datasources/name/scylla-datasource")["uid"]
    result = request("/api/ds/query", {"from": "now-1h", "to": "now", "queries": [{
        "refId": "A", "datasource": {"uid": uid, "type": "scylladb-scylla-datasource"}, "queryText": CLIENTS,
        "queryHost": node, "allHosts": True}]})["results"]["A"]
    if result.get("error"):
        return result["error"]
    frame = result["frames"][0]
    columns = dict(zip([f["name"] for f in frame["schema"]["fields"]], frame["data"]["values"]))
    mine = [i for i, user in enumerate(columns["username"]) if user.startswith(MINE)]
    return {(columns["username"][i], columns["ssl_enabled"][i]) for i in mine}


def expect(node, user, encrypted):
    got = query(node)
    assert got == {(user, encrypted)}, "expected %s, encrypted: %s, got %s" % (user, encrypted, got)


def expect_error(node, *messages):
    got = query(node)
    assert isinstance(got, str) and any(m in got for m in messages), "expected an error with %s, got %s" % (messages, got)


def step(name):
    print("%3ds %s" % (time.time() - START, name), flush=True)


def set_password(password):
    cql(PASSWORD_NODE, "ALTER ROLE \"%s\" WITH PASSWORD = '%s';" % (MINE, password.replace("'", "''")))


def test_password(monitor):
    step("start-all.sh with a login, then the script sets the host")
    monitor.configure("--hosts", PASSWORD_NODE)
    expect(PASSWORD_NODE, MINE, False)

    step("rotate the password with the script")
    second = "s3cond $HOME 'q\" #: {x}"
    set_password(second)
    monitor.restart_grafana()
    expect_error(PASSWORD_NODE, "password are incorrect")
    monitor.configure("--password-file", "-", stdin=second)
    expect(PASSWORD_NODE, MINE, False)

    step("rotate the password with start-all.sh, which replaces the file")
    third = "th1rd & 'x"
    set_password(third)
    monitor.start(SCYLLA_USER=MINE, SCYLLA_PSSWD=third)
    monitor.configure("--hosts", PASSWORD_NODE)
    expect(PASSWORD_NODE, MINE, False)

    step("start-all.sh without a login keeps the datasource")
    monitor.start()
    expect(PASSWORD_NODE, MINE, False)


def test_mtls(monitor):
    step("a node that requires a client certificate, with a password")
    monitor.configure("--ca", "ca.crt")
    expect_error(PASSWORD_NODE, "certificate required", "connection reset", "broken pipe", "EOF", "no connections")
    monitor.configure("--client-cert", "one.crt", "--client-key", "one.key")
    expect(PASSWORD_NODE, MINE, True)

    step("the node's certificate is verified")
    monitor.configure("--ca", "other-ca.crt")
    expect_error(PASSWORD_NODE, "certificate signed by unknown authority", "failed to verify certificate")


def test_certificate_login(monitor):
    step("a node that authenticates by certificate, without a password")
    monitor.configure("--hosts", CERT_NODE, "--ca", "ca.crt", "--no-login")
    expect(CERT_NODE, MINE, True)

    step("rotate the client certificate")
    cql(CERT_NODE, 'ALTER ROLE "%s" WITH LOGIN = false;' % MINE)
    monitor.restart_grafana()
    got = query(CERT_NODE)
    assert isinstance(got, str), "the old certificate still works: %s" % got
    monitor.configure("--client-cert", "two.crt", "--client-key", "two.key")
    expect(CERT_NODE, MINE + "-2", True)


def main():
    images = [SCYLLA_IMAGE] + [i + version(v) for i, v in (("grafana/grafana:", "GRAFANA_VERSION"),
                                                           ("prom/prometheus:", "PROMETHEUS_VERSION"),
                                                           ("prom/alertmanager:", "ALERT_MANAGER_VERSION"))]
    for image in images:
        if not shutil.which("docker") or docker("image", "inspect", image, check=False).returncode:
            print("skipped: no docker, or no image " + image)
            return 77
    containers = list(NODES.values()) + [GRAFANA, PROM, AM]
    docker("rm", "-f", *containers, check=False)
    docker("network", "rm", NET, check=False)
    with tempfile.TemporaryDirectory(prefix="scylla-datasource-e2e-") as tmp:
        try:
            docker("network", "create", "--subnet", SUBNET, NET)
            make_certs(os.path.join(tmp, "certs"))
            monitor = Monitor(tmp)
            first = "f1rst"
            step("start ScyllaDB and the stack")
            with concurrent.futures.ThreadPoolExecutor() as pool:
                for job in [pool.submit(start_node, tmp, PASSWORD_NODE, "PasswordAuthenticator"),
                            pool.submit(start_node, tmp, CERT_NODE, "com.scylladb.auth.CertificateAuthenticator"),
                            pool.submit(monitor.start, SCYLLA_USER=MINE, SCYLLA_PSSWD=first)]:
                    job.result()
            grant = 'GRANT SELECT ON KEYSPACE system TO "%s";'
            cql(PASSWORD_NODE, "CREATE ROLE \"%s\" WITH PASSWORD = '%s' AND LOGIN = true;" % (MINE, first) + grant % MINE)
            for role in (MINE, MINE + "-2"):
                cql(CERT_NODE, 'CREATE ROLE "%s" WITH LOGIN = true;' % role + grant % role)
            test_password(monitor)
            test_mtls(monitor)
            test_certificate_login(monitor)
            step("ok")
        except BaseException:
            for name in (GRAFANA, NODES[PASSWORD_NODE], NODES[CERT_NODE]):
                r = subprocess.run(["docker", "logs", "--tail", "15", name], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, universal_newlines=True)
                print("== %s\n%s" % (name, r.stdout))
            raise
        finally:
            docker("rm", "-f", "-v", *containers, check=False)
            docker("network", "rm", NET, check=False)
    return 0


if __name__ == "__main__":
    START = time.time()
    sys.exit(main())
