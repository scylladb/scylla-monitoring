#!/usr/bin/env python3
# Starts Loki with start-loki.sh, on ports of its own, and checks it against
# the real server: logs pushed to it are stored and read back, the rules
# directory and the cluster label of the alerts are the ones given, and the
# shipped rules load. Skipped without docker or the Loki image.
# Run: python3 tests/test_loki.py
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

import yaml

PORT = "3199"
NAME = "loki-" + PORT
URL = "http://127.0.0.1:" + PORT
RULES = {"groups": [{"name": "test", "rules": [{
    "alert": "testLog", "expr": 'sum by (instance) (rate({app="scylla"}[1h])) > 0', "for": "20s"}]}]}


def get(path):
    with urllib.request.urlopen(URL + path, timeout=10) as r:
        return r.read().decode()


def wait_for(what, fn, seconds=60):
    """fn's first true value; it may raise until Loki answers."""
    end = time.time() + seconds
    while True:
        try:
            value = fn()
            if value:
                return value
        except OSError:
            pass
        assert time.time() < end, "timed out waiting for " + what
        time.sleep(1)


def start(*args):
    # -m: no Alertmanager to look for; --no-promtail: Loki alone
    subprocess.run(["docker", "rm", "-f", NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["./start-loki.sh", "--no-promtail", "-p", PORT, "-m", "127.0.0.1:9093"] + list(args), check=True,
                   env=dict(os.environ, QUICK_STARTUP="1"))
    wait_for("Loki to be ready", lambda: get("/ready"))


def rule_names():
    return sorted(r["alert"] for groups in yaml.safe_load(get("/loki/api/v1/rules")).values()
                  for g in groups for r in g["rules"])


def test_loki(tmp):
    data, rules = os.path.join(tmp, "data"), os.path.join(tmp, "rules")
    os.makedirs(rules)
    with open(os.path.join(rules, "my-rules.yaml"), "w") as f:
        yaml.safe_dump(RULES, f)
    start("-k", data, "--loki-rules-dir", rules, "--loki-retention", "48h", "--cluster-label", "it's #1")

    # the settings reached Loki's configuration
    config = yaml.safe_load(get("/config"))
    assert config["limits_config"]["retention_period"] == "2d", config["limits_config"]["retention_period"]
    assert config["ruler"]["external_labels"] == {"cluster": "it's #1"}
    # the rules of the directory, whatever the file is called, are the ones loaded
    assert wait_for("the rules", rule_names) == ["testLog"]

    # push log lines, as the collector does, and read them back
    lines = ["[shard 0] large_data - test line %d" % i for i in range(5)]
    now = time.time_ns()
    push = {"streams": [{"stream": {"app": "scylla", "instance": "10.0.0.1", "module": "large_data"},
                         "values": [[str(now + i), line] for i, line in enumerate(lines)]}]}
    req = urllib.request.Request(URL + "/loki/api/v1/push", json.dumps(push).encode(),
                                 {"Content-Type": "application/json"})
    assert urllib.request.urlopen(req, timeout=10).status == 204
    query = "/loki/api/v1/query_range?" + urllib.parse.urlencode(
        {"query": '{app="scylla", instance="10.0.0.1"}', "start": now - 10**9, "end": now + 60 * 10**9,
         "direction": "forward"})

    def read():
        return [v[1] for s in json.loads(get(query))["data"]["result"] for v in s["values"]]
    assert wait_for("the pushed lines", read) == lines

    # stopped, as kill-all.sh stops it, Loki writes the logs to its data
    # directory; started again on it, with the default rules directory, it
    # still has them
    subprocess.run(["docker", "stop", NAME], check=True, stdout=subprocess.DEVNULL)
    chunks = [n for _, _, names in os.walk(os.path.join(data, "chunks")) for n in names]
    assert chunks, "no chunks in the data directory"
    start("-k", data)
    assert wait_for("the stored lines", read) == lines
    # the shipped rules load: Loki accepts every expression
    shipped = yaml.safe_load(open("loki/rules/scylla/loki-rule.yaml"))
    assert wait_for("the shipped rules", rule_names) == sorted(r["alert"] for g in shipped["groups"] for r in g["rules"])
    assert not yaml.safe_load(get("/config"))["ruler"].get("external_labels")

    # an empty rules directory is no Loki alerts
    empty = os.path.join(tmp, "empty")
    os.makedirs(empty)
    start("--loki-rules-dir", empty)
    try:
        raise AssertionError("rules loaded: " + get("/loki/api/v1/rules"))
    except urllib.error.HTTPError as e:
        assert e.code == 404


if __name__ == "__main__":
    version = subprocess.run(["bash", "-c", ". ./versions.sh && echo $LOKI_VERSION"], stdout=subprocess.PIPE,
                             universal_newlines=True).stdout.strip()
    image = "grafana/loki:" + version
    if not shutil.which("docker") or subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.DEVNULL).returncode != 0:
        print("skipped: docker or %s is not available" % image)
        sys.exit(77)  # tests/run.sh counts it as skipped
    if subprocess.run(["docker", "container", "inspect", NAME], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode == 0:
        sys.exit("a %s container exists and the test would remove it; remove it first" % NAME)
    # start-loki.sh writes Loki's config in the monitoring directory; put back what was there
    conf = "loki/conf/loki-config.yaml"
    before = open(conf).read() if os.path.exists(conf) else None
    tmp = tempfile.mkdtemp(prefix="test_loki")
    try:
        test_loki(tmp)
    finally:
        subprocess.run(["docker", "rm", "-f", NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if before is None:
            os.remove(conf)
        else:
            open(conf, "w").write(before)
        # Loki may have written the data as another user
        subprocess.run(["docker", "run", "--rm", "-v", tmp + ":/t:z", "--entrypoint", "sh", image, "-c",
                        "rm -rf /t/*"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(tmp, ignore_errors=True)
    print("ok")
