#!/usr/bin/env bash
#
# Creates grafana/scylla-all.template.json, the template of the dashboard
# that holds all the dashboards as tabs. generate-dashboards.sh renders it
# with the other dashboards, so run this before it.
#
# usage: ./merge_dashboards.sh [merge_dashboards.py options]

cd "$(dirname "$0")" || exit 1
./merge_dashboards.py grafana/scylla-all.merge.yaml "$@"
