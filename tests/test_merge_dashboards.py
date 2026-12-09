#!/usr/bin/env python3
# Checks merge_dashboards.py: tab order, global/local variable split, tab visibility.
# Run: python3 tests/test_merge_dashboards.py
import copy
import os
import sys
from types import SimpleNamespace

# Runs from the repository root, where make_dashboards.py and grafana/ are.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import make_dashboards as md
import merge_dashboards as mg

TYPES = md.get_json_file("grafana/types.json")


def var(name, query="q"):
    return {"class": "hidden_query_variable", "spec/name": name,
            "spec/query/spec/__legacyStringValue": query}


def dash(title, variables):
    return {"dashboard": {"class": "dashboard", "spec/title": title, "metadata/name": title,
                          "spec/variables": variables,
                          "spec/annotations": [{"class": "annotation_restart"}],
                          "rows": [{"class": "row", "title": title + " row",
                                    "panels": [{"class": "plain_text", "span": 12}]}]}}


# A variable that holds the address of dashboard B, one of the merged dashboards.
LINK = {"class": "link_variable", "spec/name": "b_link", "spec/query": "B/b?"}

TEMPLATES = {
    "a": dash("A", [var("cluster"), var("ks"), LINK]),
    "b": dash("B", [var("cluster"), var("ks"), var("node", "local node")]),
    "c": dash("C", [var("cluster")]),
}
CONF = {
    "title": "All", "name": "all",
    "globals": ["cluster", "node"],
    "conditions": {"has_b": {"query": "label_values(up{job=\"b\"}, job)"}},
    "tabs": [{"template": "c"},
             {"template": "a", "hide_when": "has_b"},
             {"template": "b", "show_when": "has_b", "local": ["node"]}],
}


def merge(conf=CONF, templates=TEMPLATES):
    return mg.merge(copy.deepcopy(conf), lambda p: copy.deepcopy(templates[p]), TYPES)["dashboard"]


out = merge()
c, a, b = out["tabs"]
assert [t["title"] for t in out["tabs"]] == ["C", "A", "B"]
assert [mg.var_name(v, TYPES) for v in out["spec/variables"]] == ["cluster", "b_link", "has_b"]
# A link to a merged dashboard becomes a link to its tab.
assert out["spec/variables"][1]["spec/query"] == "all/all?dtab=b&"
assert "variables" not in c
assert [mg.var_name(v, TYPES) for v in a["variables"]] == ["ks"]
assert [mg.var_name(v, TYPES) for v in b["variables"]] == ["ks", "node"]
assert "conditionalRendering" not in c
assert a["conditionalRendering"]["spec/items/0/spec/operator"] == "notMatches"
assert "spec/items/0/spec/operator" not in b["conditionalRendering"]
assert out["spec/annotations"] == [{"class": "annotation_restart"}]

# A global defined differently in two tabs is an error.
bad = copy.deepcopy(TEMPLATES)
bad["c"]["dashboard"]["spec/variables"] = [var("cluster", "other")]
try:
    merge(templates=bad)
    raise AssertionError("expected ValueError for a conflicting global")
except ValueError as e:
    assert "cluster" in str(e), e

# With "from", that template's definition wins and differing tab copies are dropped.
picked = merge(conf=dict(CONF, globals=[{"name": "cluster", "from": "c"}, "node"]), templates=bad)
assert picked["spec/variables"][0]["spec/query/spec/__legacyStringValue"] == "other"
assert all(mg.var_name(v, TYPES) != "cluster" for t in picked["tabs"] for v in t.get("variables", []))

# The merged template renders as a TabsLayout with conditional rendering on the tabs.
md.id = 1
md.strip_class = True
rendered = {"dashboard": out}
md.update_object(rendered, TYPES, [md.parse_version("master")], [], {})
md.make_grafana_13(rendered, SimpleNamespace(panel_as_spec=True))
spec = rendered["dashboard"]["spec"]
assert spec["layout"]["kind"] == "TabsLayout"
tabs = spec["layout"]["spec"]["tabs"]
cr = tabs[1]["spec"]["conditionalRendering"]["spec"]
assert cr["visibility"] == "hide" and cr["items"][0]["spec"] == {"operator": "notMatches", "value": "^$", "variable": "has_b"}
assert tabs[2]["spec"]["conditionalRendering"]["spec"]["items"][0]["spec"]["operator"] == "matches"
assert [v["spec"]["name"] for v in tabs[2]["spec"]["variables"]] == ["ks", "node"]
print("ok")
