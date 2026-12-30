#!/usr/bin/env bash
#
# Runs every tests/test_*.py, or the ones given on the command line, and
# exits non-zero if any of them fails; a test that exits 77 is skipped.
# test_loki.py, test_thanos.py and test_scylla_datasource_e2e.py, which start
# real servers and take a minute, run only when they are given.
#
# usage: tests/run.sh [test file...]

cd "$(dirname "$0")/.." || exit 1

if [ $# -eq 0 ]; then
	set --
	for t in tests/test_*.py; do
		case "$t" in
		tests/test_loki.py | tests/test_thanos.py | tests/test_scylla_datasource_e2e.py) ;;
		*) set -- "$@" "$t" ;;
		esac
	done
fi

failed=()
skipped=()
for t in "$@"; do
	echo "== $t"
	python3 "$t"
	case $? in
	0) ;;
	77) skipped+=("$t") ;;
	*) failed+=("$t") ;;
	esac
done

if [ ${#failed[@]} -ne 0 ]; then
	echo "FAILED: ${failed[*]}"
	exit 1
fi
if [ ${#skipped[@]} -ne 0 ]; then
	echo "SKIPPED: ${skipped[*]}"
fi
echo "$(($# - ${#skipped[@]})) tests passed, ${#skipped[@]} skipped"
