#!/usr/bin/env python3
"""Every dashboard query filters by the selected cluster, with one spelling.

usage: test_cluster_matcher.py [file...]

Without files it runs as a test: the self-test, then grafana/types.json, the
merge definition and every dashboard template that git tracks.

Reports each query that has
  - a selector without a cluster matcher, or a metric with no selector, or
  - a cluster matcher other than cluster="$cluster".

Not checked, because they select the cluster in their own way:
  - the Scylla Manager dashboards and the scylla_manager_* metrics: the
    cluster label of Scylla Manager is its own cluster id;
  - label_values(<metric>, cluster): the query of the cluster variable.

Exit status is 1 when anything is reported.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKIP_FILES = ("scylla-manager.template.json", "scylla-manager.dbaas.template.json")
SPELLINGS = ('cluster="$cluster"', 'cluster!~".*VAR"')  # the second is the on_the_fly switch

# "<...expr|__legacyStringValue|definition|query>": "<value>" in JSON, and query: <value> in the merge YAML
JSON_QUERY = re.compile(r'"(?:[^"\\]*/)?(?:expr|__legacyStringValue|definition|query)"\s*:\s*"((?:[^"\\]|\\.)*)"')
YAML_QUERY = re.compile(r'^\s+query:\s*(.+)$', re.M)
SELECTOR = re.compile(r'([a-zA-Z_:][a-zA-Z0-9_:]*)?\s*\{([^{}]*)\}')  # the name is optional: {__name__=~"..."}
MATCHER = re.compile(r'cluster\s*(?:=~|!~|!=|=)\s*"[^"]*"')
METRIC = re.compile(r'(?<![\w$.\[])([a-z][a-z0-9]*[_:][a-zA-Z0-9_:]*|up)(?![\w(\[]|\s*\()')


def problems(query):
    """The reasons a query does not filter by cluster the standard way."""
    q = re.sub(r'\$\{[^{}]*\}', 'VAR', query)  # ${quantile:raw} is not a selector
    if re.fullmatch(r'\s*label_values\([^,]*,\s*cluster\)\s*', q) or not re.search(r'[_({]', q):
        return []  # the cluster variable, or a custom variable's list of values
    found = []
    for name, body in SELECTOR.findall(q):
        if name.startswith("scylla_manager_"):
            continue
        body = re.sub(r'\s', '', body)
        found += [f"{m}: use cluster=\"$cluster\"" for m in MATCHER.findall(body) if m not in SPELLINGS]
        if 'cluster="$cluster"' not in body:
            found.append(f"{name}{{...}} has no cluster=\"$cluster\"")
    # What is left outside selectors, strings, label lists and label_values' label is a bare metric name.
    rest = re.sub(r',[^,()]*\)\s*$', ')', q) if q.lstrip().startswith(("label_values", "query_result")) else q
    rest = SELECTOR.sub(' ', rest)
    rest = re.sub(r'"[^"]*"|\[\[\w+\]\]|\$\w+', ' ', rest)
    rest = re.sub(r'\b(by|without|on|ignoring|group_left|group_right)\s*\([^()]*\)', ' ', rest)
    for name in METRIC.findall(rest):
        if not name.startswith("scylla_manager_"):
            found.append(f"{name} has no cluster=\"$cluster\"")
    return found


def check_file(path):
    text = open(path).read()
    if path.endswith((".yaml", ".yml")):
        queries = YAML_QUERY.findall(text)
    else:
        queries = [q.encode().decode("unicode_escape") for q in JSON_QUERY.findall(text)]
    return [(q, p) for q in queries for p in problems(q)]


def self_test():
    ok = ['sum(rate(m_total{cluster="$cluster", dc=~"$dc"}[1m])) by ([[by]], scheduling_group_name)',
          'label_values(scylla_reactor_utilization, cluster)',
          'label_values(scylla_reactor_utilization{cluster="$cluster"}, dc)',
          'm_a{quantile="${quantile:raw}", cluster="$cluster", cluster!~".*${on_the_fly:raw}"}',
          'label_values(scylla_manager_cluster_name, name)',
          'scylla_manager_a{cluster="$sm_cluster_id"} and on(cluster) m_a{cluster="$cluster"}',
          'label_values({__name__=~"m_.*", cluster="$cluster"}, op)',
          'Cluster : cluster, Node : instance']
    bad = ['sum(m_total{dc=~"$dc"})', 'count(scylla_reactor_utilization) by (dc)',
           'm_a{cluster=~"$cluster|$^"}', 'm_a{cluster=~"$cluster"}', 'm_a{}',
           'm_a{cluster="$cluster"} / m_b', 'label_values(m_a, shard)', 'node_filesystem_avail_bytes',
           'label_values({__name__=~"m_.*"}, op)', 'count(up) by (dc)', 'm_a{cluster="$sm_cluster_id"}']
    for q in ok:
        assert not problems(q), (q, problems(q))
    for q in bad:
        assert problems(q), q


def main():
    files = sys.argv[1:]
    if not files:
        self_test()
        tracked = subprocess.run(["git", "ls-files", "grafana/*.template.json"], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.split()
        files = [os.path.join(ROOT, f) for f in ["grafana/types.json", "grafana/scylla-all.merge.yaml"] + tracked
                 if os.path.basename(f) not in SKIP_FILES]
    failed = False
    for path in files:
        for query, problem in check_file(path):
            failed = True
            print(f"{os.path.relpath(path, ROOT)}: {problem}\n    {query[:160]}")
    if failed:
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
