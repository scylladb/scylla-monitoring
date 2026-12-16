#!/usr/bin/env python3
# Starts a Prometheus, the Thanos sidecar with start-thanos-sc.sh and the
# Thanos query with start-thanos.sh, the way start-all.sh does with
# --thanos-sc --thanos and --local-thanos, and checks them against the real
# servers: the sidecar finds Prometheus by its container name, the query gets
# its endpoints from the inline --endpoint.sd-config, sees the sidecar as a
# store and answers PromQL with the Prometheus data, the
# cluster label is a replica label unless -R is given, and the Grafana
# datasource points at the query. Skipped without docker or the images.
# start-thanos.sh always publishes ports 10903 and 10904, and the sidecar's
# default HTTP port is 10912, so they must be free.
# Run: python3 tests/test_thanos.py
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

import yaml

NET = "thanos-test-net"
PROM_PORT = "9190"
PROM = "aprom-" + PROM_PORT  # the name start-thanos-sc.sh looks for with PROMETHEUS_PORT set
SIDECAR = "sidecartest"      # start-thanos-sc.sh -n test
QUERY = "thanos-test"
SC_PORT = "10991"
SC_HTTP_PORT = "10992"
URL = "http://127.0.0.1:10904"
DATASOURCE = "grafana/provisioning/datasources/thanos.yaml"
CONTAINERS = [QUERY, SIDECAR, PROM]
PROM_CONFIG = {
    "global": {"scrape_interval": "1s", "external_labels": {"monitor": "scylla-monitor", "cluster": "c1"}},
    "scrape_configs": [{"job_name": "prometheus", "static_configs": [{"targets": ["localhost:9090"]}]}],
}


def version(name):
    return subprocess.run(["bash", "-c", ". ./versions.sh && echo $" + name], stdout=subprocess.PIPE,
                          universal_newlines=True).stdout.strip()


def docker(*args, check=True):
    return subprocess.run(["docker"] + list(args), check=check, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def get(path, **params):
    with urllib.request.urlopen(URL + path + ("?" + urllib.parse.urlencode(params) if params else ""),
                                timeout=10) as r:
        return json.loads(r.read().decode())["data"]


def wait_for(what, fn, seconds=60):
    """fn's first true value; it may raise until Thanos answers."""
    end = time.time() + seconds
    while True:
        try:
            value = fn()
            if value:
                return value
        except (OSError, ValueError):
            pass
        assert time.time() < end, "timed out waiting for " + what
        time.sleep(1)


def up():
    """The labels of the series of up, read through the query."""
    return [r["metric"] for r in get("/api/v1/query", query="up")["result"]]


def start_query(*args):
    docker("rm", "-f", QUERY, check=False)
    subprocess.run(["./start-thanos.sh", "-D", "--net " + NET, "-A", "127.0.0.1", "-N", QUERY,
                    "-S", SIDECAR + ":10911"] + list(args), check=True, stdout=subprocess.DEVNULL)
    wait_for("the query to be ready", lambda: urllib.request.urlopen(URL + "/-/ready", timeout=10).status == 200)


def endpoint_config():
    """The query's endpoint flags: the inline endpoint config, never the deprecated --endpoint."""
    args = json.loads(subprocess.run(["docker", "inspect", "-f", "{{json .Args}}", QUERY], check=True,
                                     stdout=subprocess.PIPE, universal_newlines=True).stdout)
    assert not [a for a in args if a.startswith(("--endpoint=", "--store"))], args
    configs = [a.split("=", 1)[1] for a in args if a.startswith("--endpoint.sd-config=")]
    assert len(configs) == 1, args
    return configs[0]


def start_sidecar(data, http_port, *args):
    docker("rm", "-f", SIDECAR, check=False)
    subprocess.run(["./start-thanos-sc.sh", "-d", data, "-D", "--net " + NET, "-n", "test", "-A", "127.0.0.1",
                    "-p", SC_PORT] + list(args), check=True, stdout=subprocess.DEVNULL,
                   env=dict(os.environ, PROMETHEUS_PORT=PROM_PORT))
    wait_for("the sidecar on port " + http_port, lambda: urllib.request.urlopen(
        "http://127.0.0.1:%s/-/ready" % http_port, timeout=10).status == 200)


def test_thanos(tmp, prometheus_image):
    data = os.path.join(tmp, "data")
    os.makedirs(data)
    with open(os.path.join(tmp, "prometheus.yml"), "w") as f:
        yaml.safe_dump(PROM_CONFIG, f)
    docker("network", "create", NET)
    subprocess.run(["docker", "run", "-d", "--net", NET, "--name", PROM, "-u", "%d:%d" % (os.getuid(), os.getgid()),
                    "-v", tmp + "/prometheus.yml:/etc/prometheus/prometheus.yml:z", "-v", data + ":/prometheus:z",
                    prometheus_image, "--config.file=/etc/prometheus/prometheus.yml",
                    "--storage.tsdb.path=/prometheus"], check=True, stdout=subprocess.DEVNULL)

    # the sidecar's HTTP is published on 10912, or on the port -H gives;
    # without -a, the sidecar reaches Prometheus by the name start-all.sh gives it
    start_sidecar(data, "10912")
    start_sidecar(data, SC_HTTP_PORT, "-H", SC_HTTP_PORT)

    # --thanos: cluster is the replica label, so it is dropped from the results
    start_query()
    # the same text make_compose.py writes in the compose file
    assert endpoint_config() == json.dumps({"endpoints": [{"address": SIDECAR + ":10911"}]}), endpoint_config()
    stores = wait_for("the sidecar to be a store", lambda: get("/api/v1/stores").get("sidecar"))
    assert stores[0]["name"] == SIDECAR + ":10911", stores
    assert stores[0]["labelSets"] == [{"monitor": "scylla-monitor", "cluster": "c1"}], stores
    series = wait_for("Prometheus data through the query", up)
    assert series == [{"__name__": "up", "instance": "localhost:9090", "job": "prometheus",
                       "monitor": "scylla-monitor"}], series
    # the Grafana datasource is the query, by its container name on the network
    datasource = yaml.safe_load(open(DATASOURCE))["datasources"]
    assert [(d["name"], d["url"]) for d in datasource] == [("thanos", "http://%s:10904" % QUERY)], datasource

    # --local-thanos: -R keeps the cluster label, which names the monitor.
    # Every -S and every comma-separated address is an endpoint; the unreachable ones
    # do not keep the query from answering with the sidecar's data
    start_query("-R", "--no-thanos-datasource", "-S", "127.0.0.1:1,127.0.0.1:2")
    assert yaml.safe_load(endpoint_config()) == {"endpoints": [
        {"address": a} for a in (SIDECAR + ":10911", "127.0.0.1:1", "127.0.0.1:2")]}, endpoint_config()
    series = wait_for("Prometheus data through the query", up)
    assert series == [{"__name__": "up", "cluster": "c1", "instance": "localhost:9090", "job": "prometheus",
                       "monitor": "scylla-monitor"}], series


def port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


if __name__ == "__main__":
    thanos = "docker.io/thanosio/thanos:" + version("THANOS_VERSION")
    prometheus = "docker.io/prom/prometheus:" + version("PROMETHEUS_VERSION")
    if not shutil.which("docker") or any(docker("image", "inspect", i, check=False).returncode for i in
                                         (thanos, prometheus)):
        print("skipped: docker, %s or %s is not available" % (thanos, prometheus))
        sys.exit(77)  # tests/run.sh counts it as skipped
    for name in CONTAINERS:
        if docker("container", "inspect", name, check=False).returncode == 0:
            sys.exit("a %s container exists and the test would remove it; remove it first" % name)
    if docker("network", "inspect", NET, check=False).returncode == 0:
        sys.exit("a %s network exists and the test would remove it; remove it first" % NET)
    busy = [p for p in (10903, 10904, 10912, int(SC_PORT), int(SC_HTTP_PORT)) if not port_free(p)]
    if busy:
        sys.exit("ports %s are in use; start-thanos.sh needs them" % busy)
    # start-thanos.sh writes the Grafana datasource in the monitoring directory; put back what was there
    before = open(DATASOURCE).read() if os.path.exists(DATASOURCE) else None
    tmp = tempfile.mkdtemp(prefix="test_thanos")
    try:
        test_thanos(tmp, prometheus)
    finally:
        for name in CONTAINERS:
            docker("rm", "-f", name, check=False)
        docker("network", "rm", NET, check=False)
        if before is None:
            if os.path.exists(DATASOURCE):
                os.remove(DATASOURCE)
        else:
            open(DATASOURCE, "w").write(before)
        shutil.rmtree(tmp, ignore_errors=True)
    print("ok")
