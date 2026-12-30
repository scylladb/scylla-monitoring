#!/usr/bin/env python3
# Configures Grafana's ScyllaDB datasource, the one that reads tables over CQL:
# the nodes, the login, TLS and the client certificate. It writes the datasource
# file and the certificates to Grafana's provisioning directory, which the
# Grafana container mounts, and restarts Grafana if it runs.
#
# An option changes its own setting; the others stay as they are, so
# --password-file alone rotates the password. The first run starts from the
# datasource file of the stack, or from its template, grafana/datasource.scylla.yml.
import argparse
import getpass
import os
import shutil
import ssl
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(ROOT, "grafana", "datasource.scylla.yml")
TYPE = "scylladb-scylla-datasource"
# scylla_monitoring_config.py looks for the script's name in the first line
MARK = "# Written by configure_scylla_datasource.py, use it to change the settings\n"
MOUNT = "/var/lib/grafana/provisioning"  # where the container sees the provisioning directory
CERTS = "scylla-certs"
# option, setting of the plugin, file name
CERT_FILES = (("ca", "tlsCaCertPath", "ca.crt"),
              ("client_cert", "tlsClientCertPath", "client.crt"),
              ("client_key", "tlsClientKeyPath", "client.key"))


class ConfigError(Exception):
    pass


def parse_args(argv):
    p = argparse.ArgumentParser(
        description="Configure Grafana's ScyllaDB (CQL) datasource and restart Grafana if it runs. "
                    "Settings without an option stay as they are.")
    p.add_argument("--hosts", metavar="HOST[:PORT],...", help="ScyllaDB nodes to connect to; Grafana reads only from "
                   "nodes of their cluster. The default port is 9042, or 9142 with TLS")
    p.add_argument("--user", help="CQL user; asks for the password without --password-file")
    p.add_argument("--password-file", metavar="FILE", help="file with the CQL password, - for stdin")
    p.add_argument("--no-login", action="store_true", help="remove the user and password, for a cluster that "
                   "authenticates by certificate")
    p.add_argument("--ca", metavar="FILE", help="PEM, the CA of the nodes' certificates, up to its self-signed root. "
                   "Turns on TLS and verification of the nodes")
    p.add_argument("--client-cert", metavar="FILE", help="PEM, the client certificate (mTLS). Turns on TLS")
    p.add_argument("--client-key", metavar="FILE", help="PEM, the key of --client-cert, without a passphrase")
    p.add_argument("--tls", choices=("on", "off"), help="turn TLS on or off; off also removes the certificates")
    p.add_argument("--tls-verify", choices=("on", "off"), help="verify the nodes' certificates")
    p.add_argument("--reset", action="store_true", help="start from the default settings; alone, go back to them")
    p.add_argument("--stack", metavar="ID", help="configure a secondary stack, as in start-all.sh --stack")
    p.add_argument("--no-restart", action="store_true", help="only write the files")
    args = p.parse_args(argv)
    if not any(v for k, v in vars(args).items() if k not in ("stack", "no_restart")):
        p.error("nothing to configure")
    if bool(args.client_cert) != bool(args.client_key):
        p.error("--client-cert and --client-key go together")
    if args.tls == "off" and (args.ca or args.client_cert):
        p.error("--tls off cannot be used with certificates")
    if args.no_login and (args.user or args.password_file):
        p.error("--no-login cannot be used with --user or --password-file")
    if args.stack and not args.stack.isalnum():
        p.error("--stack: not a stack id: " + args.stack)
    return args


def literal(value):
    """Grafana expands $NAME in provisioning files; $$ is a $."""
    return value.replace("$", "$$")


def load(path):
    """The file's content and the ScyllaDB datasource in it."""
    try:
        with open(path) as f:
            doc = yaml.safe_load(f)
        return doc, next(d for d in doc["datasources"] if d.get("type") == TYPE)
    except (yaml.YAMLError, StopIteration, KeyError, TypeError, AttributeError):
        # not the YAML error itself: it quotes the file, which has a password
        raise ConfigError("%s has no valid ScyllaDB datasource; use --reset to start from the defaults" % path)


def read_password(args, stdin):
    if args.password_file == "-":
        password = stdin.read()
    elif args.password_file:
        with open(args.password_file) as f:
            password = f.read()
    elif stdin.isatty():
        password = getpass.getpass("Password for %s: " % args.user)
    else:
        raise ConfigError("--user needs --password-file")
    password = password.rstrip("\r\n")
    if not password:
        raise ConfigError("the password is empty")
    return password


def set_login(ds, args, stdin):
    if args.no_login:
        ds.pop("secureJsonData", None)
    elif args.user or args.password_file:
        login = ds.get("secureJsonData") or {}
        if args.user:
            login["user"] = literal(args.user)
        elif not login.get("user"):
            raise ConfigError("--password-file needs --user, no user is configured")
        login["password"] = literal(read_password(args, stdin))
        ds["secureJsonData"] = login


def set_connection(ds, args):
    settings = ds["jsonData"] = ds.get("jsonData") or {}
    if args.hosts:
        hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
        if not hosts:
            raise ConfigError("--hosts: no host given")
        settings["host"] = literal(",".join(hosts))
        # any is for a datasource without hosts; without it, only nodes of the cluster are allowed
        if settings.get("connectionScope") == "any":
            del settings["connectionScope"]
    for option, setting, name in CERT_FILES:
        if args.tls == "off":
            settings.pop(setting, None)
        elif getattr(args, option):
            settings[setting] = "/".join((MOUNT, CERTS, name))
            settings["enableTls"] = True
    if args.ca:
        settings["tlsSkipVerify"] = False
    if args.tls:
        settings["enableTls"] = args.tls == "on"
    if args.tls_verify:
        settings["tlsSkipVerify"] = args.tls_verify == "off"


def check_certs(args):
    """Rejects what the plugin would fail on only when it connects."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if args.ca:
        try:
            context.load_verify_locations(args.ca)
        except ssl.SSLError as e:
            raise ConfigError("%s is not a PEM certificate: %s" % (args.ca, e))
    if args.client_cert:
        def passphrase():
            raise ConfigError("%s has a passphrase, which the datasource does not support" % args.client_key)
        try:
            context.load_cert_chain(args.client_cert, args.client_key, passphrase)
        except ssl.SSLError as e:
            raise ConfigError("%s and %s are not a PEM certificate and its key: %s"
                              % (args.client_cert, args.client_key, e))


def write(path, data):
    """Replaces the file at once; only its owner, who also runs Grafana, can read it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def configure(args, provisioning, stdin):
    path = os.path.join(provisioning, "datasources", "datasource.scylla.yml")
    certs = os.path.join(provisioning, CERTS)
    doc, ds = load(path if os.path.exists(path) and not args.reset else TEMPLATE)
    # everything that can be wrong is found before the first file changes
    new = {}
    for option, _, name in CERT_FILES:
        if getattr(args, option):
            with open(getattr(args, option), "rb") as f:
                new[name] = f.read()
    check_certs(args)
    set_connection(ds, args)
    set_login(ds, args, stdin)

    if new:
        os.makedirs(certs, mode=0o700, exist_ok=True)
    for name, data in new.items():
        write(os.path.join(certs, name), data)
    only_reset = not any(v for k, v in vars(args).items() if k not in ("reset", "stack", "no_restart"))
    mark = "" if only_reset else MARK
    write(path, (mark + yaml.safe_dump(doc, default_flow_style=False, sort_keys=False)).encode())
    # only now, when no file refers to them
    if not new and (args.reset or args.tls == "off"):
        shutil.rmtree(certs, ignore_errors=True)
    elif args.reset:
        for name in {name for _, _, name in CERT_FILES} - set(new):
            if os.path.exists(os.path.join(certs, name)):
                os.unlink(os.path.join(certs, name))
    return path


def grafana_containers(provisioning):
    """The running containers that mount this provisioning directory, whatever their name, port or network."""
    def docker(*args):
        return subprocess.run(("docker",) + args, check=True, stdout=subprocess.PIPE, universal_newlines=True).stdout
    names = []
    for container in docker("ps", "-q").split():
        try:
            lines = docker("inspect", "-f", '{{.Name}}{{range .Mounts}}{{"\\n"}}{{.Destination}}={{.Source}}{{end}}',
                           container).splitlines()
        except subprocess.CalledProcessError:
            continue  # it stopped since docker ps
        for mount in lines[1:]:
            destination, _, source = mount.partition("=")
            if destination == MOUNT and os.path.realpath(source) == os.path.realpath(provisioning):
                names.append(lines[0].lstrip("/"))
    return names


def main(argv=None, stdin=sys.stdin):
    args = parse_args(argv)
    base = os.path.join(ROOT, "grafana", "stack", args.stack) if args.stack else os.path.join(ROOT, "grafana")
    provisioning = os.path.join(base, "provisioning")
    if os.geteuid() == 0 and os.stat(ROOT).st_uid != 0:
        # Grafana runs as the user that starts the stack, and could not read root's files
        print("Run it as the user that runs the monitoring stack, not as root", file=sys.stderr)
        return 1
    try:
        print("Wrote " + configure(args, provisioning, stdin))
    except (ConfigError, OSError, UnicodeDecodeError) as e:
        print("Error: %s. Nothing was changed" % e if isinstance(e, ConfigError) else "Error: %s" % e, file=sys.stderr)
        return 1
    if args.no_restart:
        return 0
    try:
        containers = grafana_containers(provisioning)
        for name in containers:
            subprocess.run(["docker", "restart", name], check=True, stdout=subprocess.DEVNULL)
            print("Restarted " + name)
    except (OSError, subprocess.CalledProcessError) as e:
        print("Error: the settings are written, but Grafana was not restarted: %s" % e, file=sys.stderr)
        return 1
    if not containers:
        print("Grafana is not running, it reads the settings when it starts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
