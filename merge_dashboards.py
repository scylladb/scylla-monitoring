#!/usr/bin/env python3
# Merge dashboard templates into one tabbed template, driven by a YAML file.
# The output is a template; render it with make_dashboards.py like any other.
#
#   ./merge_dashboards.py grafana/scylla-all.merge.yaml
#
# See grafana/scylla-all.merge.yaml for the file format.
import argparse
import json
import re
import sys

import yaml

GATE_KEYS = ("dashversion", "dashproduct", "dashproductreject")


def var_field(var, types, field):
    """A field of a template variable's spec, following its class chain in types.json if needed."""
    while True:
        value = var.get("spec/" + field) or var.get("spec", {}).get(field)
        if value or "class" not in var:
            return value
        var = types[var["class"]]


def var_name(var, types):
    return var_field(var, types, "name")


def slug(title):
    """The URL form of a dashboard or tab title, as Grafana builds it."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def gate(obj):
    return json.dumps({k: obj[k] for k in GATE_KEYS if k in obj}, sort_keys=True)


def tab_visibility(conf, conditions):
    """conditionalRendering for show_when/hide_when, or None."""
    if "show_when" in conf and "hide_when" in conf:
        raise ValueError(f"{conf['template']}: both show_when and hide_when")
    cond = conf.get("show_when") or conf.get("hide_when")
    if cond is None:
        return None
    if cond not in conditions:
        raise ValueError(f"{conf['template']}: unknown condition '{cond}'")
    # conditionalRendering_var hides the section while the variable is empty.
    result = {"class": "conditionalRendering_var", "spec/items/0/spec/variable": cond}
    if "hide_when" in conf:
        result["spec/items/0/spec/operator"] = "notMatches"
    return result


def merge(conf, load_template, types):
    # A globals entry is a name (every tab must define it identically) or
    # {name: ..., from: template} (that template's definition wins, tab copies are dropped).
    sources = {}
    for g in conf.get("globals", []):
        if isinstance(g, dict):
            sources[g["name"]] = g["from"]
        else:
            sources[g] = None
    globals_ = list(sources)
    conditions = conf.get("conditions", {})
    global_vars = {}  # (name, gate) -> definition
    owner = {}        # (name, gate) -> template that defined it first
    for name, path in sources.items():
        if path is None:
            continue
        found = [v for v in load_template(path)["dashboard"].get("spec/variables", []) if var_name(v, types) == name]
        if not found:
            raise ValueError(f"global variable '{name}': not defined in {path}")
        for var in found:
            global_vars[(name, gate(var))], owner[(name, gate(var))] = var, path
    local_names = {}  # tab-local name -> templates defining it
    tabs = []
    link_vars = {}    # name -> a variable that holds the address of a merged dashboard
    base = None
    dashes = [load_template(t["template"])["dashboard"] for t in conf["tabs"]]
    # The address of each merged dashboard -> the address of its tab; a link adds the leading /d/.
    tab_urls = {
        f"{d['metadata/name']}/{slug(d['spec/title'])}?":
        f"{conf['name']}/{slug(conf['title'])}?dtab={slug(t.get('title', d['spec/title']))}&"
        for t, d in zip(conf["tabs"], dashes) if "metadata/name" in d and "spec/title" in d}

    for tab_conf, dash in zip(conf["tabs"], dashes):
        path = tab_conf["template"]
        base = base or dash
        keep_local = set(tab_conf.get("local", []))
        tab_vars = []
        for var in dash.get("spec/variables", []):
            name = var_name(var, types)
            if name in conditions:
                raise ValueError(f"{path}: variable '{name}' collides with a condition")
            url = var_field(var, types, "query")
            if isinstance(url, str) and url in tab_urls:
                # A link to a merged dashboard stays in this dashboard and opens the tab.
                link_vars[name] = dict(var, **{k: tab_urls[url] for k in
                                               ("spec/query", "spec/current/text", "spec/current/value")})
                continue
            if name in globals_ and name not in keep_local:
                if sources[name]:
                    continue
                key = (name, gate(var))
                if key not in global_vars:
                    global_vars[key], owner[key] = var, path
                elif global_vars[key] != var:
                    raise ValueError(f"global variable '{name}' differs between {owner[key]} and {path}")
                continue
            tab_vars.append(var)
            if name not in keep_local:  # a declared local is intended, so no warning
                local_names.setdefault(name, set()).add(path)

        tab = {"class": "row", "title": tab_conf.get("title", dash.get("spec/title", ""))}
        tab.update({k: dash[k] for k in GATE_KEYS if k in dash})
        visibility = tab_visibility(tab_conf, conditions)
        if visibility:
            tab["conditionalRendering"] = visibility
        if tab_vars:
            tab["variables"] = tab_vars
        tab["rows"] = dash["rows"]
        tabs.append(tab)

    for name, paths in sorted(local_names.items()):
        if len(paths) > 1 or name in globals_:
            print(f"warning: tab variable '{name}' is defined in {', '.join(sorted(paths))}"
                  f"{' and globally' if name in globals_ else ''}; its URL key gets a -N suffix",
                  file=sys.stderr)

    condition_vars = [{
        "class": "hidden_query_variable",
        "spec/name": name,
        "spec/label": name,
        "spec/query/spec/__legacyStringValue": c["query"],
    } for name, c in conditions.items()]

    # The dashboard level settings, annotations included, are the first template's.
    skip = {"rows", "tabs", "spec/variables", "originalTitle"} | set(GATE_KEYS)
    dashboard = {k: v for k, v in base.items() if k not in skip}
    dashboard["spec/title"] = conf["title"]
    dashboard["metadata/name"] = conf["name"]
    ordered = sorted(global_vars.items(), key=lambda kv: globals_.index(kv[0][0]))
    dashboard["spec/variables"] = [v for _, v in ordered] + list(link_vars.values()) + condition_vars
    dashboard["tabs"] = tabs
    return {"dashboard": dashboard}


def load_json(path):
    with open(path) as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser(description="Merge dashboard templates into one tabbed template")
    parser.add_argument("definition", help="merge definition YAML file")
    parser.add_argument("-t", "--types", default="grafana/types.json", help="types file (default: %(default)s)")
    parser.add_argument("-o", "--output", help="output template (default: 'output' from the YAML)")
    args = parser.parse_args()
    with open(args.definition) as f:
        conf = yaml.safe_load(f)
    result = merge(conf, load_json, load_json(args.types))
    with open(args.output or conf["output"], "w") as f:
        json.dump(result, f, indent=4)
        f.write("\n")


if __name__ == "__main__":
    main()
