#!/usr/bin/env python3
# Checks the URL the Grafana renderer calls Grafana back on, and the ports
# Grafana and the renderer are published on: grafana_callback_path in
# network-lib.sh, which start-grafana.sh uses, and the compose definition
# make_compose.py builds. The callback carries the path of the root URL only
# when Grafana serves from it; -A changes the published address only.
# Run: python3 tests/test_renderer_callback.py
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import make_compose as mc

TARGETS = ["--target-directory", os.path.join("tests", "data", "make_compose", "targets")]
ENVIRON = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GRAFANA_RENDERER_TOKEN": "test-token"}
SUB_PATH = "GF_SERVER_SERVE_FROM_SUB_PATH=true"
# (root URL, serve from sub path) -> the path in the callback URL
PATHS = [
    (None, None, ""),
    ("/cluster/1/monitor", None, ""),
    ("/cluster/1/monitor/", "false", ""),
    ("https://monitor.example.com/cluster/1/monitor/", None, ""),
    ("https://monitor.example.com", "true", ""),
    ("/cluster/1/monitor", "true", "/cluster/1/monitor"),
    ("/cluster/1/monitor/", "true", "/cluster/1/monitor"),
    ("https://monitor.example.com/cluster/1/monitor/", "true", "/cluster/1/monitor"),
    ("%(protocol)s://%(domain)s:%(http_port)s/grafana/", "true", "/grafana"),
]


def test_shell_callback_path():
    for root, sub_path, expected in PATHS:
        out = subprocess.run(["bash", "-c", '. ./network-lib.sh; grafana_callback_path "$1" "$2"', "_",
                              root or "", sub_path or ""], stdout=subprocess.PIPE, universal_newlines=True, check=True)
        assert out.stdout.strip() == expected, (root, sub_path, out.stdout)


def test_shell_env_value():
    """grafana_env_value in start-grafana.sh: -c, -D and --limit grafana values, the last one on the docker run line"""
    root = "GF_SERVER_ROOT_URL"
    script = ('eval "$(sed -n \'/^grafana_env_value() {/,/^}/p\' start-grafana.sh)"; declare -A DOCKER_LIMITS; '
              'DOCKER_PARAM=$1; DOCKER_LIMITS[grafana]=$2; shift 2; GRAFANA_ENV_COMMAND=("$@"); '
              'export GF_SERVER_ROOT_URL=/from-env; grafana_env_value GF_SERVER_ROOT_URL')
    for docker, limit, command, expected in [
            ("", "", [], ""),
            ("", "", ["-e", root + "=/c"], "/c"),
            ("", "", ["-e", root], "/from-env"),
            ("--restart=unless-stopped -e %s=/d" % root, "", [], "/d"),
            ("--env %s=/d" % root, "", [], "/d"),
            ("--env=%s=/d" % root, "", [], "/d"),
            ("-e%s=/d" % root, "", [], "/d"),
            ("-te %s=/d" % root, "", [], "/d"),
            ("-e %s" % root, "", [], "/from-env"),
            ("-v /e/%s=/d:/e" % root, "", [], ""),
            ("-e %s=/d" % root, "--env %s=/l" % root, [], "/l"),
            ("-e %s=/d" % root, "--env %s=/l" % root, ["-e", root + "=/c"], "/c"),
            # a whole -eNAME=value that ends in e takes no value after it
            ("-eGF_X=true -e%s=/d" % root, "", [], "/d"),
            ("-e%s=/one -e%s=/d" % (root, root), "", [], "/d"),
            ("-e %s_X=/d" % root, "", [], "")]:
        out = subprocess.run(["bash", "-c", script, "_", docker, limit] + command, stdout=subprocess.PIPE,
                             universal_newlines=True, check=True)
        assert out.stdout.strip() == expected, (docker, limit, command, out.stdout)


def grafana(argv, environ=ENVIRON):
    """(callback URL, renderer URL, Grafana's ports, the renderer's ports)"""
    services = mc.build(["-v", "2025.3"] + TARGETS + argv, environ=environ, cwd=ROOT, env_file=os.devnull,
                        ids=(1000, 1000)).compose["services"]
    env = dict(e.partition("=")[::2] for e in services["agraf"]["environment"])
    return (env["GF_RENDERING_CALLBACK_URL"], env["GF_RENDERING_SERVER_URL"], services["agraf"].get("ports"),
            services["agrafrender"].get("ports"))


def test_compose_callback_path():
    for root, sub_path, expected in PATHS:
        argv = (["-c", "GF_SERVER_ROOT_URL=" + root] if root else []) + (
            ["-c", "GF_SERVER_SERVE_FROM_SUB_PATH=" + sub_path] if sub_path else [])
        assert grafana(argv)[0] == "http://agraf:3000%s/" % expected, (root, sub_path, grafana(argv)[0])


def test_compose_ports():
    cloud = ["-A", "127.0.0.1", "-c", "GF_SERVER_ROOT_URL=/cluster/1/monitor"]
    assert grafana([]) == ("http://agraf:3000/", "http://agrafrender:8081/render", ["3000:3000"], ["8081:8081"])
    assert grafana(cloud) == ("http://agraf:3000/", "http://agrafrender:8081/render", ["127.0.0.1:3000:3000"],
                              ["127.0.0.1:8081:8081"])
    assert grafana(cloud + ["-c", SUB_PATH])[0] == "http://agraf:3000/cluster/1/monitor/"
    # a name given twice: the last value is the one Grafana gets
    assert grafana(cloud + ["-c", SUB_PATH, "-c", "GF_SERVER_ROOT_URL=/other"])[0] == "http://agraf:3000/other/"
    assert grafana(cloud + ["-c", SUB_PATH, "-c", "GF_SERVER_SERVE_FROM_SUB_PATH=false"])[0] == "http://agraf:3000/"
    # the values of -D and --limit grafana count too, and go after the -c ones
    assert grafana(cloud + ["-D", "-e " + SUB_PATH])[0] == "http://agraf:3000/cluster/1/monitor/"
    assert grafana(cloud + ["--limit", "grafana,--env " + SUB_PATH])[0] == "http://agraf:3000/cluster/1/monitor/"
    assert grafana(["-c", SUB_PATH, "-D", "--env GF_SERVER_ROOT_URL=/d"])[0] == "http://agraf:3000/d/"
    assert grafana(cloud + ["-c", SUB_PATH, "-D", "-e GF_SERVER_SERVE_FROM_SUB_PATH=false"])[0] == "http://agraf:3000/"
    # a NAME alone, after a -c value for it, takes the value of the environment
    exported = dict(ENVIRON, GF_SERVER_SERVE_FROM_SUB_PATH="true")
    assert grafana(cloud + ["-c", "GF_SERVER_SERVE_FROM_SUB_PATH=false", "-D", "-e GF_SERVER_SERVE_FROM_SUB_PATH"],
                   exported)[0] == "http://agraf:3000/cluster/1/monitor/"
    # on the host network nothing is published, and the two use localhost
    assert grafana(["-l", "-c", "GF_SERVER_ROOT_URL=/cluster/1/monitor"]) == (
        "http://127.0.0.1:3000/", "http://127.0.0.1:8081/render", None, None)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")
