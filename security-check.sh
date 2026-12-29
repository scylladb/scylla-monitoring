#!/usr/bin/env bash
# Look for known vulnerabilities in the latest release: the container images
# that its versions.sh pins, and the datasource plugin that it bundles.
# Usage: ./security-check.sh [release tag]
#
# Prints JSON to stdout with the high and critical findings of each artifact.
# target "released" is what the release uses. target "candidate" is the newest
# upstream image in the same minor version, or in the same major version if
# there is none: a finding that is not in the candidate is fixed by an upgrade.
# Exits with 1 if anything was not scanned.
# Needs docker, jq and curl. SBOMs and the vulnerability database are cached in
# ~/.local/share/security-check (SECURITY_CHECK_DIR).
set -euo pipefail
cd "$(dirname "$0")"

TRIVY=ghcr.io/aquasecurity/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 # 0.77.0
DATA="${SECURITY_CHECK_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/security-check}"
mkdir -p "$DATA/sbom" "$DATA/trivy"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/out" "$TMP/running"

trivy() {
	docker run --rm --user "$(id -u):$(id -g)" -e TRIVY_CACHE_DIR=/cache \
		-v "$DATA/trivy:/cache:z" -v "$TMP:/in:ro,z" "$TRIVY" "$@"
}

# not_scanned <artifact> <version> <target> <reason>
not_scanned() {
	echo "$1 $2 ($3): not scanned: $4" >&2
	jq -n --arg a "$1" --arg v "$2" --arg t "$3" --arg r "$4" \
		'{artifact: $a, version: $v, target: $t, status: "not_scanned", reason: $r}' >"$(mktemp -p "$TMP/out")"
}

# scan_sbom <artifact> <version> <target> <sbom file>
scan_sbom() {
	local in
	in="$(mktemp -p "$TMP")"
	if ! jq -e '.components | length > 0' "$4" >/dev/null 2>&1; then
		not_scanned "$1" "$2" "$3" "the SBOM is empty or not valid"
		return
	fi
	if [ -n "$DB_ERROR" ]; then
		not_scanned "$1" "$2" "$3" "the vulnerability database could not be updated"
		return
	fi
	cp "$4" "$in"
	if ! trivy sbom -q --cache-backend memory --skip-db-update --format json "/in/${in##*/}" >"$in.result" ||
		! jq --arg a "$1" --arg v "$2" --arg t "$3" '
			[.Results[]? | .Target as $file | .Vulnerabilities[]?
				| {id: .VulnerabilityID, package: .PkgName, severity: .Severity, installed: .InstalledVersion,
				   fixed: (.FixedVersion // ""), title: (.Title // ""), url: (.PrimaryURL // ""),
				   file: (if (.PkgPath // "") != "" then .PkgPath else $file end)}]
			| unique_by([.id, .package, .installed, .file]) as $all
			| {artifact: $a, version: $v, target: $t, status: "scanned",
			   lower_severity: ([$all[] | select(.severity | IN("HIGH", "CRITICAL") | not)] | length),
			   findings: [$all[] | select(.severity | IN("HIGH", "CRITICAL"))]}' "$in.result" >"$in.json"; then
		not_scanned "$1" "$2" "$3" "trivy failed"
		return
	fi
	mv "$in.json" "$(mktemp -p "$TMP/out")"
}

# report <project> <release>: print the result; exit 1 if anything was not scanned
report() {
	jq -s --arg p "$1" --arg r "$2" --arg d "$(date +%F)" \
		'{project: $p, release: $r, date: $d, artifacts: sort_by(.artifact, .target)}' "$TMP"/out/* >"$TMP/report.json"
	cat "$TMP/report.json"
	jq -e 'all(.artifacts[]; .status == "scanned")' "$TMP/report.json" >/dev/null
}

# One download at a time: the checks of several repositories share the database.
# An old database would make a new vulnerability look like a clean result.
DB_ERROR=
flock "$DATA/trivy.lock" docker run --rm --user "$(id -u):$(id -g)" -e TRIVY_CACHE_DIR=/cache \
	-v "$DATA/trivy:/cache:z" "$TRIVY" image --download-db-only -q --timeout 30m >&2 || DB_ERROR=1

RELEASE="${1:-}"
if [ -z "$RELEASE" ]; then
	RELEASE="$(git ls-remote --tags --refs origin | sed 's#.*refs/tags/##' |
		grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1)"
	# Only this tag: fetching all of them fails if any old local tag differs.
	git fetch -q origin "refs/tags/$RELEASE:refs/tags/$RELEASE"
elif ! git rev-parse -q --verify "$RELEASE^{commit}" >/dev/null; then
	git fetch -q origin "refs/tags/$RELEASE:refs/tags/$RELEASE"
fi
git show "$RELEASE:versions.sh" >"$TMP/versions.sh"

# image_sbom <artifact> <image> <version> <target>
# The SBOM of a version does not change, so it is created once.
image_sbom() {
	local sbom="$DATA/sbom/$1-$3.json" part
	if ! jq -e '.components | length > 0' "$sbom" >/dev/null 2>&1; then
		part="$(mktemp -p "$TMP")"
		if ! trivy image -q --image-src remote --platform linux/amd64 --cache-backend memory \
			--format cyclonedx "docker.io/$2:$3" >"$part"; then
			not_scanned "$1" "$3" "$4" "cannot read the image docker.io/$2:$3"
			return
		fi
		mv "$part" "$sbom"
	fi
	scan_sbom "$1" "$3" "$4" "$sbom"
}

# newest_upstream <image> <version>: the candidate version, empty if there is none
newest_upstream() {
	local v="${2#v}" prefix found
	for prefix in "${v%.*}." "${v%%.*}."; do
		found="$(curl -sSf --retry 2 "https://hub.docker.com/v2/repositories/$1/tags?page_size=100&name=$prefix" |
			jq -r '.results[].name' |
			{ grep -E "^v?${prefix//./\\.}[0-9.]+(-security-[0-9]+)?$" || true; } | sort -V | tail -1)" || return 1
		if [ -n "$found" ] && [ "$found" != "$2" ] &&
			[ "$(printf '%s\n%s\n' "$2" "$found" | sort -V | tail -1)" = "$found" ]; then
			echo "$found"
			return
		fi
	done
}

check_image() { # <artifact> <image> <variable in versions.sh>
	local version candidate repo="$2"
	version="$(sed -n "s/^$3=\"\{0,1\}\([^\"]*\)\"\{0,1\}$/\1/p" "$TMP/versions.sh")"
	if [ -z "$version" ]; then
		not_scanned "$1" unknown released "$3 is not in versions.sh of $RELEASE"
		return
	fi
	image_sbom "$1" "$2" "$version" released
	[[ "$repo" == */* ]] || repo="library/$repo"
	if ! candidate="$(newest_upstream "$repo" "$version")"; then
		not_scanned "$1" unknown candidate "cannot list the upstream versions"
	elif [ -n "$candidate" ]; then
		image_sbom "$1" "$2" "$candidate" candidate
	fi
}

check_plugin() {
	local dir=grafana/plugins/scylla-plugin/dist version part
	mkdir "$TMP/plugin"
	git archive "$RELEASE" "$dir" | tar -x -C "$TMP/plugin"
	version="$(jq -r .info.version "$TMP/plugin/$dir/plugin.json")"
	part="$(mktemp -p "$TMP")"
	if ! trivy rootfs -q --cache-backend memory --format cyclonedx /in/plugin >"$part"; then
		not_scanned scylla-plugin "$version" released "trivy failed"
		return
	fi
	scan_sbom scylla-plugin "$version" released "$part"
}

# A check that dies leaves its file in running/, so it cannot look clean.
touch "$TMP/running/scylla-plugin"
{ check_plugin; rm "$TMP/running/scylla-plugin"; } &
while read -r artifact image variable; do
	while [ "$(jobs -rp | wc -l)" -ge 4 ]; do wait -n || true; done
	touch "$TMP/running/$artifact"
	{ check_image "$artifact" "$image" "$variable" </dev/null; rm "$TMP/running/$artifact"; } &
done <<'IMAGES'
grafana grafana/grafana GRAFANA_VERSION
grafana-image-renderer grafana/grafana-image-renderer GRAFANA_RENDERER_VERSION
prometheus prom/prometheus PROMETHEUS_VERSION
alertmanager prom/alertmanager ALERT_MANAGER_VERSION
loki grafana/loki LOKI_VERSION
alloy grafana/alloy ALLOY_VERSION
optional-promtail grafana/promtail PROMTAIL_VERSION
optional-thanos thanosio/thanos THANOS_VERSION
optional-victoria-metrics victoriametrics/victoria-metrics VICTORIA_METRICS_VERSION
optional-vmalert victoriametrics/vmalert VICTORIA_METRICS_VERSION
optional-traefik traefik TRAEFIK_VERSION
IMAGES
wait

for artifact in $(ls "$TMP/running"); do
	not_scanned "$artifact" unknown unknown "the check stopped before it finished"
done
report scylla-monitoring "$RELEASE"
