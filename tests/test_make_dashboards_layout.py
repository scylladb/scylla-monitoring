#!/usr/bin/env python3
# Checks make_dashboards.py Grafana 13 layouts: rows/tabs nesting and section variables.
# Run: python3 tests/test_make_dashboards_layout.py
import copy
import json
import os
import sys
from types import SimpleNamespace

# Runs from the repository root, where make_dashboards.py and grafana/ are.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import make_dashboards as md

TYPES = md.get_json_file("grafana/types.json")
EXAMPLE = md.get_json_file("grafana/examples/tabs-example.template.json")
ARGS = SimpleNamespace(panel_as_spec=True)


def build(template, version="master"):
    md.id = 1
    md.strip_class = True
    result = copy.deepcopy(template)
    md.update_object(result, TYPES, [md.parse_version(v) for v in version.split(".")], [], {})
    md.make_grafana_13(result, ARGS)
    return result["dashboard"]["spec"]


def sections(layout):
    return layout["spec"].get("rows") or layout["spec"].get("tabs")


def raises(template, text):
    try:
        build(template)
    except ValueError as e:
        assert text in str(e), e
        return
    raise AssertionError(f"expected ValueError containing {text!r}")


spec = build(EXAMPLE)
root = spec["layout"]
assert root["kind"] == "TabsLayout"
overview, latency, per_dc = sections(root)
assert [t["kind"] for t in (overview, latency, per_dc)] == ["TabsLayoutTab"] * 3
assert overview["spec"]["layout"]["kind"] == "GridLayout"
assert "collapse" not in overview["spec"]

# section variable: kind+spec only, on the tab that declares it
assert latency["spec"]["variables"] == [v for v in latency["spec"]["variables"] if set(v) == {"kind", "spec"}]
assert [v["spec"]["name"] for v in latency["spec"]["variables"]] == ["quantile"]
assert [v["spec"]["name"] for v in spec["variables"]] == ["cluster", "dc"]

# rows inside a tab, tabs inside a row
assert latency["spec"]["layout"]["kind"] == "RowsLayout"
reads, lwt = sections(latency["spec"]["layout"])
assert lwt["kind"] == "RowsLayoutRow" and lwt["spec"]["collapse"] is True
assert lwt["spec"]["layout"]["kind"] == "TabsLayout"
assert [t["spec"]["title"] for t in sections(lwt["spec"]["layout"])] == ["Paxos", "Errors"]

# tab repeat normalised, conditional rendering kept
assert per_dc["spec"]["repeat"] == {"mode": "variable", "value": "dc"}
assert per_dc["spec"]["conditionalRendering"]["kind"] == "ConditionalRenderingGroup"
assert len(spec["elements"]) == 9

# dashversion filtering drops the LWT row with its tabs and panels
old = build(EXAMPLE, "2024.2")
assert [r["spec"]["title"] for r in sections(sections(old["layout"])[1]["spec"]["layout"])] == ["Reads and writes (p$quantile)"]
assert len(old["elements"]) == 5

# a root with rows still gives a RowsLayout
as_rows = copy.deepcopy(EXAMPLE)
as_rows["dashboard"]["rows"] = as_rows["dashboard"].pop("tabs")
assert build(as_rows)["layout"]["kind"] == "RowsLayout"

bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["tabs"][0]["rows"] = [{"class": "row", "panels": [{"class": "rps_panel"}]}]
raises(bad, "expected one of")

bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["panels"] = [{"class": "rps_panel"}]
raises(bad, "expected one of ['rows', 'tabs']")

# a section needs one of panels/rows/tabs; a typo must not silently drop it
bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["tabs"][0]["panel"] = bad["dashboard"]["tabs"][0].pop("panels")
raises(bad, "has [], expected one of")

bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["rows"] = bad["dashboard"].pop("tabs")
bad["dashboard"]["row"] = bad["dashboard"].pop("rows")
raises(bad, "has [], expected one of ['rows', 'tabs']")

# an unknown class fails instead of silently adding nothing
bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["tabs"][0]["panels"][0]["class"] = "rps_panle"
raises(bad, "class 'rps_panle' not found")

# an empty list still counts as the key being set
bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["panels"] = []
raises(bad, "expected one of ['rows', 'tabs']")

bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["tabs"][0]["rows"] = []
raises(bad, "expected one of")

# a list emptied by version filtering drops its section instead of failing
filtered = copy.deepcopy(EXAMPLE)
filtered["dashboard"]["tabs"].append({"class": "row", "title": "New", "rows": [
    {"class": "row", "dashversion": ["<2020.1"], "panels": [{"class": "rps_panel"}]}]})
assert [t["spec"]["title"] for t in sections(build(filtered)["layout"])] == ["Overview", "Latency", "DC $dc"]

# -G5 rejects tabs and nesting at any depth with a clear error
for template in (EXAMPLE, as_rows):
    g5 = copy.deepcopy(template)
    md.update_object(g5, TYPES, [md.MASTER_VERSION], [], {})
    try:
        md.make_grafana_5(g5, ARGS)
        raise AssertionError("expected ValueError from make_grafana_5")
    except ValueError as e:
        assert "only supported in the Grafana 13 format" in str(e), e

bad = copy.deepcopy(EXAMPLE)
bad["dashboard"]["tabs"][1]["variables"].append(copy.deepcopy(bad["dashboard"]["tabs"][1]["variables"][0]))
raises(bad, "duplicate variable names ['quantile']")

# SCYLLADB-2587: version tags pick a panel's queries and are left out of the output
tagged = copy.deepcopy(EXAMPLE)
tagged["dashboard"]["tabs"][0]["panels"][0]["spec/data/spec/queries"] = [
    {"class": "graph_query", "spec/query/spec/expr": "old", "dashversion": ["<2027.1"]},
    {"class": "graph_query", "spec/query/spec/expr": "new", "dashversion": [">2027.1"]}]
for version, kept, dropped in (("2026.4", "old", "new"), ("master", "new", "old")):
    spec = build(tagged, version)
    exprs = [q["spec"]["query"]["spec"]["expr"] for e in spec["elements"].values()
             for q in e["spec"].get("data", {}).get("spec", {}).get("queries", [])]
    assert kept in exprs and dropped not in exprs
    assert "dashversion" not in json.dumps(spec)
plain = copy.deepcopy(tagged)
md.update_object(plain, TYPES, [md.MASTER_VERSION], [], {})
assert "dashversion" not in json.dumps(plain)

# issue 3033: grid positions
def positions(*grid_pos):
    template = copy.deepcopy(EXAMPLE)
    template["dashboard"]["tabs"] = [{"class": "row", "title": "Grid", "panels": [
        {"class": "rps_panel", "gridPos": dict(g)} for g in grid_pos]}]
    items = sections(build(template)["layout"])[0]["spec"]["layout"]["spec"]["items"]
    return [(i["spec"]["x"], i["spec"]["y"]) for i in items]


# a panel that does not fit in the rest of the row starts the next one
got = positions({"w": 16, "h": 6}, {"w": 16, "h": 6})
assert got == [(0, 0), (0, 6)], got

# the next row starts below the tallest panel of the row, not below the last one
got = positions({"w": 12, "h": 12}, {"w": 12, "h": 6}, {"w": 24, "h": 8})
assert got == [(0, 0), (12, 0), (0, 12)], got
got = positions({"w": 8, "h": 12}, {"w": 8, "h": 6}, {"w": 12, "h": 4}, {"w": 12, "h": 2}, {"w": 24, "h": 6})
assert got == [(0, 0), (8, 0), (0, 12), (12, 12), (0, 16)], got

# an explicit x is kept
got = positions({"w": 12, "h": 6}, {"x": 14, "w": 10, "h": 6}, {"w": 6, "h": 6})
assert got == [(0, 0), (14, 0), (0, 6)], got

# issue 3033: a path index past the end of its list is an error that names the key
for path in ("spec/variables/0/spec/name", "spec/variables/0"):
    bad = copy.deepcopy(EXAMPLE)
    bad["dashboard"]["spec/variables"] = []
    bad["dashboard"][path] = "x"
    raises(bad, f"'{path}'")

print("ok")
