#!/usr/bin/env python3
# Checks the rules in prometheus/prom_rules/ with the promtool unit
# tests in tests/data/prometheus_rules/, using the Prometheus image of
# versions.sh when it is pulled, and checks that every advisor alert has
# a documentation page and the dashboard of its subject.
# Run: python3 tests/test_prometheus_rules.py
import os
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import scylla_monitoring_config as smc

DATA = os.path.join("tests", "data", "prometheus_rules")
RULES = os.path.join("prometheus", "prom_rules")
ADVISOR_DOCS = os.path.join("docs", "source", "use-monitoring", "advisor")
DOCS_INDEX = os.path.join(ADVISOR_DOCS, "index.rst")
# The subject of an advisor alert, its advisor label, sets the dashboard that shows it.
ADVISOR_DASHBOARDS = {
    "driver": "cql", "query": "cql", "consistency": "cql", "lwt": "cql",
    "errors": "scylla-detailed", "overload": "scylla-detailed", "dataModel": "scylla-detailed",
}

# The advisor alerts that name a node or a DC, and the recording rule with their per-cluster total.
ADVISOR_CLUSTER_TOTALS = {
    "nodeLocalErrors": "errors:replica_failed",
    "nodeIOErrors": "errors:io",
    "nodeCLErrors": "errors:unavailable",
    "scRequestErrors": "errors:strong_consistency",
}


def test_advisor_rules():
    with open(DOCS_INDEX) as f:
        index = f.read()
    alerts = []
    cluster_rules = set()
    for name in sorted(os.listdir(RULES)):
        if not name.endswith(".yml"):
            continue
        with open(os.path.join(RULES, name)) as f:
            for group in yaml.safe_load(f)["groups"]:
                for rule in group["rules"]:
                    labels = rule.get("labels", {})
                    if "record" in rule and labels.get("by") == "cluster" and labels.get("dd") == "1":
                        cluster_rules.add(rule["record"])
                    if "record" in rule and name == "advisor.rules.yml":
                        assert rule["record"] in cluster_rules, "%s: needs by=cluster and dd=1 labels" % rule["record"]
                    if "alert" in rule and ("advisor" in labels or name == "advisor.rules.yml"):
                        alerts.append((rule["alert"], labels, rule["expr"]))
    assert alerts
    for alert, labels, expr in alerts:
        total = ADVISOR_CLUSTER_TOTALS.get(alert)
        if total:
            assert total in cluster_rules, "%s: %s needs by=cluster and dd=1 labels" % (alert, total)
        else:
            assert any(re.search(r"(?<![\w:])%s(?![\w:])" % re.escape(r), expr) for r in cluster_rules), \
                "%s: reads no recording rule with by=cluster and dd=1 labels" % alert
        advisor = labels.get("advisor")
        assert advisor in ADVISOR_DASHBOARDS, "%s: advisor label %r is not a subject" % (alert, advisor)
        assert labels.get("dashboard") == ADVISOR_DASHBOARDS[advisor], \
            "%s: dashboard label should be %s" % (alert, ADVISOR_DASHBOARDS[advisor])
        assert os.path.isfile(os.path.join(ADVISOR_DOCS, alert + ".rst")), "%s: no documentation page" % alert
        assert "<%s>" % alert in index, "%s: not listed in the advisor index" % alert


def test_rules():
    image = "prom/prometheus:" + smc.stack_versions(ROOT)[0]
    if not shutil.which("docker") or subprocess.run(["docker", "image", "inspect", image],
                                                    capture_output=True).returncode:
        print("skipped promtool: docker or %s is not available" % image)
        return
    user = "%d:%d" % (os.getuid(), os.getgid())
    with tempfile.TemporaryDirectory() as tmp:
        for d in (DATA, RULES):
            shutil.copytree(d, os.path.join(tmp, d))
        for name in sorted(os.listdir(DATA)):
            result = subprocess.run(["docker", "run", "--rm", "-u", user, "-v", tmp + ":/c:ro,z", "-w", "/c",
                                     "--entrypoint", "promtool", image, "test", "rules", os.path.join(DATA, name)],
                                    capture_output=True, text=True)
            if result.returncode:
                print(result.stdout, result.stderr)
            assert result.returncode == 0


if __name__ == "__main__":
    test_advisor_rules()
    test_rules()
    print("ok")
