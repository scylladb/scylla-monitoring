#!/usr/bin/env bash

. versions.sh
. network-lib.sh
if [ -f env.sh ]; then
	. env.sh
fi

if [ "$LOG_FILE" = "" ]; then
	LOG_FILE="./run.log"
fi

log() {
    local level="$1"
    shift
    local msg="$*"
    local ts

    ts="$(date '+%F %T')"

    # full format to file
    printf '%s [%s] %s\n' "$ts" "$level" "$msg" >> "$LOG_FILE"

    # only message to stdout
    printf '%s\n' "$msg"
}

run_script() {
    local script="$1"
    shift
    local start end rc

    start=$(date +%s)

    log INFO "Starting $script $*"
    if [ "$VERBOSE" = "1" ]; then
        "$script" "$@" 2>&1 | tee -a "$LOG_FILE"
        rc=${PIPESTATUS[0]}
    else
        "$script" "$@" >>"$LOG_FILE" 2>&1
        rc=$?
    fi

    end=$(date +%s)

    if [ "$rc" -eq 0 ]; then
        log INFO "Finished $script successfully in $((end-start))s"
    else
        log ERROR "Failed $script rc=$rc after $((end-start))s"
    fi

    return "$rc"
}

CURRENT_VERSION="master"
if [ -f CURRENT_VERSION.sh ]; then
	CURRENT_VERSION=$(cat CURRENT_VERSION.sh)
fi

if [ -z "$BRANCH_VERSION" ]; then
	BRANCH_VERSION=$CURRENT_VERSION
fi
if [ -z ${DEFAULT_VERSION[$CURRENT_VERSION]} ]; then
	BRANCH_VERSION=$(echo $CURRENT_VERSION | cut -d'.' -f1,2)
fi

# NO_MANAGER=1 in env.sh or the environment is --no-manager, unless -M, -N or
# -L is on the command line; MANAGER_VERSION="none" is its older form
if [ "$MANAGER_VERSION" = "none" ]; then
	NO_MANAGER=1
	MANAGER_VERSION=""
fi
if [ -z "$MANAGER_VERSION" ]; then
	MANAGER_VERSION=${MANAGER_DEFAULT_VERSION[$BRANCH_VERSION]}
fi
if [[ ! -v GRAFANA_ENV_ARRAY ]]; then
    GRAFANA_ENV_ARRAY=()
fi

if [ "$1" = "--version" ]; then
	echo "Scylla-Monitoring Stack version: $CURRENT_VERSION"
	echo "Supported versions:" ${SUPPORTED_VERSIONS[$BRANCH_VERSION]}
	echo "Manager supported versions:" ${MANAGER_SUPPORTED_VERSIONS[$BRANCH_VERSION]}
	exit
fi

if [ "$(id -u)" -eq 0 ]; then
	log WARNING "Running as root is not advised, please check the documentation on how to run as non-root user"
	USER_PERMISSIONS="-u 0:0"
else
	GROUPID=$(id -g)
	USER_PERMISSIONS="-u $UID:$GROUPID"
fi

group_args=()
is_podman="$(docker --help | grep -o podman)"
if [ ! -z "$is_podman" ]; then
	group_args+=(--userns=keep-id)
fi

if [[ $(uname) == "Linux" ]]; then
	readlink_command="readlink -f"
elif [[ $(uname) == "Darwin" ]]; then
	readlink_command="realpath "
fi

function usage {
	__usage="Usage: $(basename $0) [-h] [--version] [-e] [-d Prometheus data-dir] [-L resolve the servers from the manager running on the given address] [-G path to grafana data-dir] [-s scylla-target-file] [--servers comma separated server list] [-n node-target-file] [-l] [-v comma separated versions] [-j additional dashboard to load to Grafana, multiple params are supported] [-c grafana environment variable, multiple params are supported] [-b Prometheus command line options] [-g grafana port ] [ -p prometheus port ] [-a admin password] [-m alertmanager port] [ -M scylla-manager version ] [-D encapsulate docker param] [-r alert-manager-config] [-R prometheus-alert-file] [-N manager target file] [-A bind-to-ip-address] [-C alertmanager commands] [-Q Grafana anonymous role (Admin/Editor/Viewer)] [--allow-embedding] [--disable-embedding] [-S start with a system specific dashboard set] [-T additional-prometheus-targets] [--log-collector alloy|promtail] [--no-log-collector] [--no-alertmanager] [--no-manager] [--p999] [--loki-port port] [--loki-rules-dir dir] [--loki-retention duration] [--promtail-port port] [--alloy-port port] [--alloy-syslog-port port] [--no-syslog-hostname-instance] [--auto-restart] [--no-renderer] [-f alertmanager-dir] [--grafana-render-token token] [--grafana-render-token-to-file path]

Options:
  -h print this help and exit
  --version print the current monitoring version and the supported versions and exit.
  -e                             - Deprecated and ignored, it will be removed in a future release.
  -d path/to/Prometheus/data/dir - Set an external data directory for the Prometheus data
  -L ip                          - Resolve the servers from a Scylla Manager running on the given address.
  -G path/to/Grafana/data-dir    - Set an external data directory for the Grafana data.
  -s path/to/scylla-target-file  - Read Scylla's target from the given file.
  --servers server1,server2      - Set the Scylla targets from the command line instead of a target file.
                                   Each server is an address with an optional port, for example
                                   --servers 10.0.0.1,10.0.0.2:9180
  -n path/to/node-target-file    - Override scylla target file for node_exporter.
  -l                             - If Set use the local host network, especially useful when a container needs
                                   to access the local host.
  -v comma separated versions    - Specify one or more Scylla versions, check --version for the supported versions.
  -j additional dashboard        - List additional dashboards to load to Grafana, multiple params are supported.
  -c grafana_environment         - Grafana environment variable, multiple params are supported.
  -b Prometheus command          - Prometheus command line options.
  -g grafana port                - Override the default Grafana port.
  -p prometheus port             - Override the default Prometheus port.
  -a admin password              - Set Grafana's Admin password.
  -m alertmanager port           - Override the default Prometheus port.
  -M scylla-manager version      - Override the default Scylla Manager version to use.
                                   -M none is a deprecated form of --no-manager.
  -D docker param                - Encapsulate docker param, the parameter will be used by all containers.
  -r alert-manager-config        - Override the default alert-manager configuration file, or a directory holding config.yml.
  -f path/to/alertmanager/data   - If set, the alertmanager would store its data in the given directory.
  -R prometheus-alert-file       - Override the default Prometheus alerts configuration file.
  -N path/to/manager/target file - Set the location of the target file for Scylla Manager.
  -A bind-to-ip-address          - Bind to a specific interface.
  -C alertmanager commands       - Pass the command to the alertmanager.
  -Q Grafana anonymous role      - Set the Grafana anonymous role to one of Admin/Editor/Viewer.
  -S dashbards-list              - Override the default set of dashboards with the spcefied one.
  -T path/to/prometheus-targets  - Adds additional Prometheus target files.
  -k path/to/loki/storage        - When set, will use the given directory for Loki's data
                                   Can also be set with LOKI_DIR='-k path' in env.sh/environment.
  --loki-rules-dir dir           - The directory of the Loki alert rule files, the default is loki/rules/scylla.
                                   Loki loads every file in it; an empty directory is no Loki alerts.
                                   Can also be set with LOKI_RULE_DIR in env.sh/environment.
  --loki-retention duration      - How long Loki keeps the logs, for example 24h, 7d or 2w; 0s keeps them
                                   forever. The default is 24h.
                                   Can also be set with LOKI_RETENTION in env.sh/environment.
  --log-collector alloy|promtail - Choose the log collector that feeds Loki, the default is alloy.
                                   Promtail is deprecated upstream and will be removed.
                                   Can also be set with LOG_COLLECTOR in env.sh/environment.
  --no-log-collector             - If set, do not run Loki or any log collector (Alloy or Promtail).
                                   Can also be set with LOG_COLLECTOR=none in env.sh/environment.
  --no-loki                      - [Deprecated] see --no-log-collector
  --no-alertmanager              - If set, do not run the Alertmanager.
  --no-manager                   - If set, there is no Scylla Manager: no manager dashboards, and Prometheus
                                   scrapes neither the manager nor its agents.
                                   Can also be set with NO_MANAGER=1 in env.sh/environment.
                                   It is also the case when no Scylla Manager target file is found.
  --p999                         - If set, Prometheus also records the 99.9th percentile latencies
                                   (prometheus/prom_rules_optional/p999.rules.yml).
                                   Can also be set with P999=1 in env.sh/environment.
  --loki-port port               - If set, loki would use the given port number
  --promtail-port port           - If set, promtail would use the given port number
  --promtail-binary-port port    - If set, promtail would use the given port number for the binary protocol
  --alloy-port port              - If set, alloy would use the given port number for its http server
                                   Can also be set with ALLOY_PORT in env.sh/environment.
  --alloy-syslog-port port       - If set, alloy would listen for syslog on the given port number
                                   Can also be set with ALLOY_SYSLOG_PORT in env.sh/environment.
  --no-syslog-hostname-instance  - If set, the instance label of a log line is always the address its sender
                                   connects from. By default, a syslog hostname that is an IP address is
                                   the instance, so nodes that send through a proxy keep their own.
  --no-cas                       - If set, Prometheus will drop all cas related metrics while scrapping
  --no-cdc                       - If set, Prometheus will drop all cdc related metrics while scrapping
  --auto-restart                 - If set, auto restarts the containers on failure.
  --no-renderer                  - If set, do not run the Grafana renderer container.
  --verbose                      - If set, print sub-script output to the console in addition to the log file.
  --thanos-sc                    - If set, run thanos sidecar with the Prometheus server.
  --thanos                       - If set, run thanos query as a Grafana datasource.
  --local-thanos                 - If set, run thanos query as a front end to the local thanos sidecar.
  --enable-protobuf              - [Deprecated]If set, enable the experimental Prometheus Protobuf with Native histograms support.
  --native-histogram             - If set, enable the Prometheus Protobuf with Native histograms support.
  --scrap [scrap duration]       - Change the default Prometheus scrap duration. Duration is in seconds.
  --cluster-label label          - Set the cluster label on Prometheus's and Grafana's own metrics, as an
                                   external label, on targets that have no cluster label (my-cluster
                                   without it), and on the alerts Loki sends. Use it only when the monitor
                                   serves one cluster, with the cluster label of its targets as the value.
                                   Can also be set with CLUSTER_LABEL in env.sh/environment.
  --vector-store path/to/file.yml - [depricated] see vector-search
  --vector-search path/to/file.yml- Specifiy a vector search target file, the file should contain a list of vector search servers.
  --target-directory             - If set, prometheus/targets/ directory will be set as a root directory for the target files
                                   the file names should be scylla_servers.yml, node_exporter_servers.yml, scylla_manager_agents.yml, and scylla_manager_servers.yml
  --stack id                     - Use this option when running a secondary stack, id could be 1-4
  --limit container,param        - Allow to set a specific Docker parameter for a container, where container can be:
                                   prometheus, alertmanager, grafana, grafanarender, loki, promtail, alloy, sidecar, thanos, vmalert, datadog
  --volume container,src:dst     - Mount a host path into a container (same container names as --limit).
  --param container,flag         - Add a command-line flag to the process in a container (same container names as --limit).
  --archive  data-directory      - Treat data directory as an archive. This disables Prometheus time-to-live (infinite retention), and would run a minimal mode
  --quick-startup                - If set, the script will not validate that each of the processes start correctly.
  --grafana-render-token token   - Use the provided renderer token instead of generating one.
  --grafana-render-token-to-file path - Write the renderer token to the provided file path.
                                   Can also be configured via GRAFANA_RENDERER_TOKEN_FILE in env.sh/environment.
The script starts Scylla Monitoring stack.
"
	echo "$__usage"
}

is_local() {
	for var in "$@"; do
		if grep -q '\s127.' $1; then
			log WARNING "Local host found in $1"
			grep '\s127.' $1
			return 0
		fi
		if grep -q 'localhost' $1; then
			return 0
		fi
	done
	return 1
}

if [ -z "$PROMETHEUS_RULES" ]; then
	PROMETHEUS_RULES="$PWD/prometheus/prom_rules/:/etc/prometheus/prom_rules/"
fi

if [ -z "$VERSIONS" ]; then
	VERSIONS=${DEFAULT_VERSION[$BRANCH_VERSION]}
fi

if [ -z "$SCYLLA_TARGET_FILES" ]; then
	SCYLLA_TARGET_FILES=($PWD/prometheus/scylla_servers.yml $PWD/scylla_servers.yml)
fi
if [ -z "$SCYLLA_MANGER_TARGET_FILES" ]; then
	SCYLLA_MANGER_TARGET_FILES=($PWD/prometheus/scylla_manager_servers.yml $PWD/scylla_manager_servers.yml)
	MANAGER_FILE_DEFAULT=1
fi
if [ -z "$GRAFANA_ADMIN_PASSWORD" ]; then
	GRAFANA_ADMIN_PASSWORD=""
fi

if [ -z "$ALERTMANAGER_PORT_CMD" ]; then
	ALERTMANAGER_PORT_CMD=""
fi

if [ -z "$DOCKER_PARAM" ]; then
	DOCKER_PARAM=""
fi
if [ -z "$DATA_DIR" ]; then
	DATA_DIR=""
fi
if [ -z "$DATA_DIR_CMD" ]; then
	DATA_DIR_CMD=""
fi
if [ -z "$CONSUL_ADDRESS" ]; then
	CONSUL_ADDRESS=""
fi
if [ -z "$PROMETHEUS_TARGETS" ]; then
	PROMETHEUS_TARGETS=""
fi
if [ -z "$BIND_ADDRESS" ]; then
	BIND_ADDRESS=""
fi
if [ -z "$BIND_ADDRESS_CONFIG" ]; then
	BIND_ADDRESS_CONFIG=""
fi
if [ -z "$GRAFNA_ANONYMOUS_ROLE" ]; then
	GRAFNA_ANONYMOUS_ROLE=""
fi
if [ -z "$GRAFANA_RENDERER_TOKEN" ]; then
	GRAFANA_RENDERER_TOKEN=""
fi
if [ -z "$GRAFANA_RENDERER_TOKEN_FILE" ] && [ ! -z "$GRAFANA_RENDERER_TOKEN_TO_FILE" ]; then
	GRAFANA_RENDERER_TOKEN_FILE="$GRAFANA_RENDERER_TOKEN_TO_FILE"
fi
if [ -z "$GRAFANA_RENDERER_TOKEN_FILE" ]; then
	GRAFANA_RENDERER_TOKEN_FILE=""
fi
if [ -z "$SPECIFIC_SOLUTION" ]; then
	SPECIFIC_SOLUTION=""
fi
if [ -z "$LDAP_FILE" ]; then
	LDAP_FILE=""
fi
if [ -z "$RUN_RENDERER" ]; then
	RUN_RENDERER="-E"
fi
if [ -z "$RUN_LOKI" ]; then
	RUN_LOKI=1
fi
if [ -z "$RUN_THANOS_SC" ]; then
	RUN_THANOS_SC=0
fi
if [ -z "$RUN_THANOS" ]; then
	RUN_THANOS=0
fi
if [ -z "$ALERT_MANAGER_DIR" ]; then
	ALERT_MANAGER_DIR=""
fi
if [ -z "$LOKI_DIR" ]; then
	LOKI_DIR=""
fi
if [ -z "$LOKI_PORT_CMD" ]; then
	LOKI_PORT_CMD=""
fi
if [ -z "$LOG_COLLECTOR" ]; then
	LOG_COLLECTOR="alloy"
fi
CLUSTER_LABEL_ARGS=()
if [ -n "$CLUSTER_LABEL" ]; then
	CLUSTER_LABEL_ARGS=(--cluster-label "$CLUSTER_LABEL")
fi
LIMITS=""
VOLUMES=""
PARAMS=""
NO_MANAGER_ARG=""
MANAGER_ARG=""
MANAGER_VERSION_ARG=""
for arg; do
	if [ "$arg" = "--compose" ]; then
		log INFO "Using compose"
		exec ./make_compose.py "$@"
	fi
	if [ "$arg" = "--verbose" ]; then
		VERBOSE="1"
	fi
done

for arg; do
	shift
	if [ -z "$LIMIT" ]; then
		case $arg in
		--verbose)
			VERBOSE="1"
			;;
		--no-loki)
			log WARNING "--no-loki is deprecated, use --no-log-collector instead."
			RUN_LOKI=0
			;;
		--no-log-collector)
			LOG_COLLECTOR="none"
			;;
		--log-collector)
			LIMIT="1"
			PARAM="log-collector"
			;;
		--alloy-port)
			LIMIT="1"
			PARAM="alloy-port"
			;;
		--alloy-syslog-port)
			LIMIT="1"
			PARAM="alloy-syslog-port"
			;;
		--no-syslog-hostname-instance)
			SYSLOG_HOSTNAME_INSTANCE_CMD="--no-syslog-hostname-instance"
			;;
		--no-alertmanager)
			SKIP_ALERTMANAGER=1
			;;
		--no-manager)
			NO_MANAGER_ARG=1
			;;
		--p999)
			P999=1
			;;
        --quick-startup)
            QUICK_STARTUP=1
            ;;
		--loki-rules-dir)
			LIMIT="1"
			PARAM="loki-rules-dir"
			;;
		--loki-retention)
			LIMIT="1"
			PARAM="loki-retention"
			;;
		--loki-port)
			LIMIT="1"
			PARAM="loki-port"
			;;
		--promtail-port)
			LIMIT="1"
			PARAM="promtail-port"
			;;
		--promtail-binary-port)
			LIMIT="1"
			PARAM="promtail-binary-port"
			;;
		--no-renderer)
			RUN_RENDERER=""
			;;
		--thanos-sc)
			RUN_THANOS_SC=1
			;;
		--thanos)
			RUN_THANOS=1
			;;
		--local-thanos)
		    RUN_LOCAL_THANOS=1
		    ;;
        --no-thanos-datasource)
            NO_THANOS_DATASOURCE="1"
            ;;
		--auto-restart)
			AUTO_RESTART="--restart=unless-stopped"
			;;
		--victoria-metrics)
			VICTORIA_METRICS="1"
			;;
		--auth)
			GRAFANA_ENV_ARRAY+=(--auth)
			;;
        --support-dashboard)
            SUPPORT_DASHBOARD="1"
            ;;
        --clear)
            GRAFANA_ENV_ARRAY+=(--clear)
            ;;
		--disable-anonymous)
			GRAFANA_ENV_ARRAY+=(--disable-anonymous)
			;;
		--allow-embedding)
			GRAFANA_ENV_ARRAY+=(--allow-embedding)
			;;
		--disable-embedding)
			GRAFANA_ENV_ARRAY+=(--disable-embedding)
			;;
		--enable-protobuf)
			NATIVE_HISTOGRAM="1"
			;;
		--native-histogram)
			NATIVE_HISTOGRAM="1"
			;;
		--alternator)
			RUN_ALTERNATOR="1"
			;;
		--limit)
			LIMIT="1"
			;;
		--volume)
			LIMIT="1"
			VOLUME="1"
			;;
		--param)
			LIMIT="1"
			PARAM="param"
			;;
		--evaluation-interval)
			LIMIT="1"
			PARAM="evaluation-interval"
			;;
		--manager-agents)
			LIMIT="1"
			PARAM="manager-agents"
			;;
		--datadog-api-keys)
			LIMIT="1"
			PARAM="datadog-api-keys"
			;;
		--datadog-hostname)
			LIMIT="1"
			PARAM="datadog-hostname"
			;;
		--stack)
			LIMIT="1"
			PARAM="stack"
			;;
		--scrap)
			LIMIT="1"
			PARAM="scrap"
			;;
		--cluster-label)
			LIMIT="1"
			PARAM="cluster-label"
			;;
		--vector-store)
			LIMIT="1"
			PARAM="vector-search"
			VECTOR_SEARCH_CMD="--vector-search"
			;;
        --vector-search)
            LIMIT="1"
            PARAM="vector-search"
            VECTOR_SEARCH_CMD="--vector-search"
            ;;
		--grafana-render-token)
			LIMIT="1"
			PARAM="grafana-render-token"
			;;
		--grafana-render-token-to-file)
			LIMIT="1"
			PARAM="grafana-render-token-to-file"
			;;
		--no-cas-cdc)
			PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS --no-cas-cdc"
			;;
		--no-cas)
			PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS --no-cas"
			;;
		--no-cdc)
			PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS --no-cdc"
			;;
		--target-directory)
			LIMIT="1"
			PARAM="target-directory"
			;;
		--servers)
			LIMIT="1"
			PARAM="servers"
			;;
		--help)
			usage
			;;
		--archive)
			ARCHIVE="1"
			LIMIT="1"
			PARAM="archive"
			;;
		*)
			set -- "$@" "$arg"
			;;
		esac
	else
		DOCR=$(echo $arg | cut -d',' -f1)
		VALUE=$(echo $arg | cut -d',' -f2- | sed 's/#/ /g')
		NOSPACE=$(echo $arg | sed 's/ /#/g')
		if [[ $NOSPACE == --* ]]; then
			log ERROR "Error: No value given to --$PARAM"
			echo
			usage
			exit 1
		fi
		if [ "$PARAM" = "param" ]; then
			if [ -z "${DOCKER_PARAMS[$DOCR]}" ]; then
				DOCKER_PARAMS[$DOCR]=""
			fi
			DOCKER_PARAMS[$DOCR]="${DOCKER_PARAMS[$DOCR]} $VALUE"
			PARAMS="$PARAMS --param $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "evaluation-interval" ]; then
			PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS -E $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "manager-agents" ]; then
			SCYLLA_MANGER_AGENT_TARGET_FILE="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "target-directory" ]; then
			TARGET_DIRECTORY="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "servers" ]; then
			SCYLLA_SERVERS="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "datadog-api-keys" ]; then
			DATDOGPARAM="$DATDOGPARAM -A $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "datadog-hostname" ]; then
			DATDOGPARAM="$DATDOGPARAM -H $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "loki-rules-dir" ]; then
			LOKI_RULE_DIR="$arg"
			unset PARAM
		elif [ "$PARAM" = "loki-retention" ]; then
			LOKI_RETENTION="$arg"
			unset PARAM
		elif [ "$PARAM" = "loki-port" ]; then
			LOKI_PORT="$NOSPACE"
			LOKI_PORT_CMD="$LOKI_PORT_CMD -p $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "promtail-port" ]; then
			LOKI_PORT_CMD="$LOKI_PORT_CMD -t $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "promtail-binary-port" ]; then
			LOKI_PORT_CMD="$LOKI_PORT_CMD -T $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "log-collector" ]; then
			LOG_COLLECTOR="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "alloy-port" ]; then
			ALLOY_PORT="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "alloy-syslog-port" ]; then
			ALLOY_SYSLOG_PORT="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "stack" ]; then
			STACK_ID="$NOSPACE"
			STACK_CMD="-s $NOSPACE"
			STACK="/stack/$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "scrap" ]; then
			SCRAP_CMD="--scrap $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "cluster-label" ]; then
			CLUSTER_LABEL_ARGS=(--cluster-label "$arg")
			unset PARAM
		elif [ "$PARAM" = "vector-search" ]; then
			VECTOR_SEARCH="$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "grafana-render-token" ]; then
			GRAFANA_RENDERER_TOKEN="$VALUE"
			unset PARAM
		elif [ "$PARAM" = "grafana-render-token-to-file" ]; then
			GRAFANA_RENDERER_TOKEN_FILE="$VALUE"
			unset PARAM
		elif [ "$PARAM" = "archive" ]; then
			DATA_DIR="$NOSPACE"
			unset PARAM
		else
			if [ -z "${DOCKER_LIMITS[$DOCR]}" ]; then
				DOCKER_LIMITS[$DOCR]=""
			fi
			if [ "$VOLUME" = "1" ]; then
				SRC=$(echo $VALUE | cut -d':' -f1)
				DST=$(echo $VALUE | cut -d':' -f2-)
				SRC=$($readlink_command "$SRC")
				DOCKER_LIMITS[$DOCR]="${DOCKER_LIMITS[$DOCR]} -v $SRC:$DST"
				VOLUMES="$VOLUMES --volume $NOSPACE"
				unset VOLUME
			else
				DOCKER_LIMITS[$DOCR]="${DOCKER_LIMITS[$DOCR]} $VALUE"
				LIMITS="$LIMITS --limit $NOSPACE"
			fi
		fi
		unset LIMIT
	fi
done

if [ ! -z $LIMIT ]; then
	log ERROR "Error: No value given to --$PARAM"
	echo
	usage
	exit -1
fi
if [ "$DOCKER_PARAM" != "" ]; then
	DOCKER_PARAM_FROM_FILE="1"
fi
while getopts ':hleEd:g:p:v:s:n:a:c:j:b:m:r:R:M:G:D:L:N:C:Q:A:f:P:S:T:k:' option; do
	case "$option" in
	h)
		usage
		exit
		;;
	v)
		VERSIONS=$OPTARG
		;;
	e)
		log WARNING "-e is deprecated and ignored, it will be removed in a future release."
		;;
	M)
		# -M none is --no-manager
		if [ "$OPTARG" = "none" ]; then
			NO_MANAGER_ARG=1
		else
			MANAGER_VERSION=$OPTARG
			MANAGER_VERSION_ARG=$OPTARG
			MANAGER_ARG=1
		fi
		;;
	d)
		DATA_DIR=$OPTARG
		;;
	G)
		EXTERNAL_VOLUME="-G $OPTARG"
		;;
	A)
		BIND_ADDRESS="$OPTARG:"
		BIND_ADDRESS_CONFIG="-A $OPTARG"
		;;
	r)
		ALERT_MANAGER_RULE_CONFIG="-r $OPTARG"
		;;
	R)
		if [[ -d "$OPTARG" ]]; then
			PROMETHEUS_RULES=$($readlink_command $OPTARG)":/etc/prometheus/prom_rules/"
		else
			PROMETHEUS_RULES=$($readlink_command $OPTARG)":/etc/prometheus/prometheus.rules.yml"
		fi
		;;
	g)
		GRAFANA_BARE_PORT="$OPTARG"
		GRAFANA_PORT="-g $OPTARG"
		;;
	m)
		ALERTMANAGER_PORT="$OPTARG"
		;;
	T)
		PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS -T $OPTARG"
		;;
	Q)
		GRAFNA_ANONYMOUS_ROLE="-Q $OPTARG"
		;;
	p)
		PROMETHEUS_PORT=$OPTARG
		;;
	s)
		SCYLLA_TARGET_FILES=("$OPTARG")
		;;
	n)
		NODE_TARGET_FILE=$OPTARG
		;;
	l)
		if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
			DOCKER_PARAM="$DOCKER_PARAM --net=host"
		fi
		;;
	L)
		CONSUL_ADDRESS="-L $OPTARG"
		MANAGER_ARG=1
		;;
	P)
		LDAP_FILE="-P $OPTARG"
		;;
	a)
		# Passed to start-grafana.sh in the environment, out of the process list.
		export GRAFANA_ADMIN_PASSWORD="$OPTARG"
		;;
	j)
		GRAFANA_DASHBOARD_ARRAY+=("$OPTARG")
		;;
	c)
		GRAFANA_ENV_ARRAY+=(-c "$OPTARG")
		;;
	C)
		ALERTMANAGER_COMMANDS+=("$OPTARG")
		;;
	D)
		if [ "$DOCKER_PARAM_FROM_FILE" = "1" ]; then
			DOCKER_PARAM=""
			DOCKER_PARAM_FROM_FILE=""
		fi
		DOCKER_PARAM="$DOCKER_PARAM $OPTARG"
		;;
	b)
		PROMETHEUS_COMMAND_LINE_OPTIONS_ARRAY+=("$OPTARG")
		;;
	N)
		SCYLLA_MANGER_TARGET_FILES=($OPTARG)
		MANAGER_FILE_DEFAULT=""
		MANAGER_ARG=1
		;;
	S)
		SPECIFIC_SOLUTION="-S $OPTARG"
		;;
	E)
		RUN_RENDERER="-E"
		;;
	f)
		ALERT_MANAGER_DIR="-f $OPTARG"
		;;
	k)
		LOKI_DIR="-k $OPTARG"
		;;
	:)
		printf "missing argument for -%s\n" "$OPTARG" >&2
		echo "$usage" >&2
		exit 1
		;;
	\?)
		printf "illegal option: -%s\n" "$OPTARG" >&2
		echo "$usage" >&2
		exit 1
		;;
	esac
done
case "$LOG_COLLECTOR" in
alloy | promtail) ;;
none)
	RUN_LOKI=0
	;;
*)
	echo "Unknown --log-collector '$LOG_COLLECTOR', use alloy, promtail or none" >&2
	exit 1
	;;
esac
# --no-manager always turns Scylla Manager off; NO_MANAGER=1 from env.sh or the
# environment does, unless -M, -N or -L is on the command line. An archive's
# scylla.txt can only turn it off.
if [ "$NO_MANAGER_ARG" = "1" ]; then
	NO_MANAGER=1
elif [ "$MANAGER_ARG" = "1" ]; then
	NO_MANAGER=""
fi
# recorded_command_line <args>: sets LAST_COMMAND_LINE to the args without
# the secrets, as scylla.txt records them; make_compose.py's recorded() is the same.
recorded_command_line() {
	local arg prev="" setting
	LAST_COMMAND_LINE=()
	for arg in "$@"; do
		case "$prev" in
		-a | --grafana-render-token | --datadog-api-keys) arg="***" ;;
		# a Grafana setting whose name says it is a secret
		-c)
			setting=${arg%%=*}
			if [[ ${setting^^} =~ PASSWORD|SECRET|TOKEN|KEY ]]; then
				arg="$setting=***"
			fi
			;;
		# the values of the environment variables docker sets
		-D) arg=$(sed -E 's/((^|[[:space:]])(-e|--env)([[:space:]]+|=)[^=[:space:]]+=)[^[:space:]]*/\1***/g' <<<"$arg") ;;
		esac
		LAST_COMMAND_LINE+=("$arg")
		prev=$arg
	done
}

# read_scylla_txt <file>: sets the variables an archive's scylla.txt records,
# KEY=value or KEY="value" lines. An archive may come from another host, so
# the file is read, not sourced: other keys, and values that are not a
# version, are ignored.
read_scylla_txt() {
	local key value
	while IFS='=' read -r key value || [ -n "$key" ]; do
		case "$key" in
		VERSIONS | MANAGER_VERSION | NO_MANAGER | RUN_ALTERNATOR | PROMETHEUS_VERSION) ;;
		*) continue ;;
		esac
		value=${value#\"}
		value=${value%\"}
		if [[ ! $value =~ ^[A-Za-z0-9._,-]*$ ]]; then
			log WARNING "$1: $key is ignored, its value is not a version"
			continue
		fi
		printf -v "$key" '%s' "$value"
	done <"$1"
}

if [ "$ARCHIVE" == "1" ]; then
	PROMETHEUS_COMMAND_LINE_OPTIONS_ARRAY+=(--storage.tsdb.retention.time=100y)
	RUN_LOKI=0
	SKIP_ALERTMANAGER="1"
	RUN_RENDERER=""
	CONSUL_ADDRESS="-L 127.0.0.1:0"
	if [ ! -d $DATA_DIR/ ]; then
		log ERROR "The giving data directory $DATA_DIR does not exist"
		exit 1
	fi
	if [ -f $DATA_DIR/scylla.txt ]; then
		read_scylla_txt "$DATA_DIR/scylla.txt"
		log INFO "Taking version from $DATA_DIR/scylla.txt"
		log INFO "Version set to $VERSIONS"
	else
		log WARNING "scylla.txt not found in $DATA_DIR/. You can use it to start the monitoring stack with a given version"
		log WARNING "For example, to start the monitoring stack with version 2014.1 and manager 3.3"
		log WARNING 'echo VERSIONS="2024.1">'$DATA_DIR/scylla.txt
		log WARNING 'echo MANAGER_VERSION="3.3">>'$DATA_DIR/scylla.txt
	fi
fi

# older archives recorded a stack without Scylla Manager as the version none
if [ "$MANAGER_VERSION" = "none" ]; then
	NO_MANAGER=1
	MANAGER_VERSION=""
fi
# -M always gets a value, also when an archive recorded an empty version
if [ -z "$MANAGER_VERSION" ]; then
	MANAGER_VERSION=${MANAGER_DEFAULT_VERSION[$BRANCH_VERSION]}
fi
# With separate target files, no Scylla Manager target file is no Scylla
# Manager. A target directory can get the file while the stack runs, and with
# -L the manager is the source of the targets, so both keep it.
if [ "$NO_MANAGER" != "1" ] && [ -z "$TARGET_DIRECTORY" ] && [ -z "$CONSUL_ADDRESS" ]; then
	for f in ${SCYLLA_MANGER_TARGET_FILES[@]}; do
		if [ -f $f ]; then
			SCYLLA_MANGER_TARGET_FILE=$f
			break
		fi
	done
	if [ -z $SCYLLA_MANGER_TARGET_FILE ]; then
		if [ -z "$MANAGER_FILE_DEFAULT" ]; then
			log ERROR "Scylla-Manager target file '${SCYLLA_MANGER_TARGET_FILES}' does not exist, you can use prometheus/scylla_manager_servers.example.yml as an example."
			exit 1
		fi
		NO_MANAGER=1
		if [ -n "$MANAGER_VERSION_ARG" ]; then
			log WARNING "-M $MANAGER_VERSION_ARG is ignored: no Scylla Manager target file was found, starting without Scylla Manager. Use -N to set the file."
		else
			log INFO "No Scylla Manager target file was found, starting without Scylla Manager"
		fi
	fi
fi
NO_MANAGER_CMD=""
if [ "$NO_MANAGER" = "1" ]; then
	NO_MANAGER_CMD="--no-manager"
fi
if [ -z "$VERSIONS" ]; then
	log ERROR "Scylla-version was not not found, add the -v command-line with a specific version (i.e. -v 2021.1)"
	exit 1
fi
if [ "$QUICK_STARTUP" = "1" ]; then
    QUICK_STARTUP_CMD="--quick-startup"
fi
if [ ! "$SUPPORT_DASHBOARD" = "" ]; then
    SUPPORT_DASHBOARD="--support-dashboard"
    GRAFANA_ENV_ARRAY+=(--support-dashboard)
fi
if [ "$CURRENT_VERSION" = "master" ]; then
	if [ "$ARCHIVE" = "" ]; then
		echo ""
		echo "*****************************************************"
		echo "* WARNING: You are using the unstable master branch *"
		echo "* Check the README.md file for the stable releases  *"
		echo "*****************************************************"
		./generate-dashboards.sh -v $VERSIONS -M $MANAGER_VERSION $NO_MANAGER_CMD $STACK_CMD "$SUPPORT_DASHBOARD" $VECTOR_SEARCH_CMD
	else
		./generate-dashboards.sh -v $VERSIONS -F -R 0 -M $MANAGER_VERSION $NO_MANAGER_CMD $STACK_CMD $VECTOR_SEARCH_CMD
	fi
	log INFO "Generating the dashboards"

fi

# Added after the options are parsed, and not in the --auto-restart case itself:
# there it would land in DOCKER_PARAM before the option loop, look like a value
# inherited from env.sh, and be thrown away by the first -D.
if [ ! -z "$AUTO_RESTART" ]; then
	DOCKER_PARAM="$DOCKER_PARAM $AUTO_RESTART"
fi

if [ -z "$ALERTMANAGER_PORT" ]; then
	ALERTMANAGER_PORT="9093"
else
	if [  $ALERTMANAGER_PORT != "9093" ]; then
		ALERTMANAGER_PORT_CMD="-p $ALERTMANAGER_PORT"
	fi
fi

if [[ $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
	if [ ! -z "$ALERTMANAGER_PORT_CMD" ] || [ ! -z "$GRAFANA_PORT" ] || [ ! -z $PROMETHEUS_PORT ]; then
		log ERROR "Port mapping is not supported with host network, remove the -l flag from the command line"
		exit 1
	fi
	if [ -n "$BIND_ADDRESS" ]; then
		log WARNING "-A is ignored with host network (-l): the services listen on every interface of the host"
	fi
	HOST_NETWORK=host
	GRAFANA_ADDRESS="-G localhost:3000"
elif [[ ! $DOCKER_PARAM = *"--net"* ]]; then
    HOST_NETWORK=$(default_network "$STACK_ID")
    if ! docker network inspect $HOST_NETWORK >/dev/null 2>&1; then
      docker network create $HOST_NETWORK
    fi
    DOCKER_PARAM="$DOCKER_PARAM --net=$HOST_NETWORK"
fi

if [ ! -z "$SCYLLA_SERVERS" ]; then
	if [ ! -z "$TARGET_DIRECTORY" ] || [ ! -z "$CONSUL_ADDRESS" ]; then
		log ERROR "--servers cannot be used with --target-directory or with -L (Scylla Manager based targets)"
		exit 1
	fi
	GENERATED_SCYLLA_TARGET_FILE="$PWD/prometheus/build$STACK/scylla_servers.yml"
	mkdir -p $(dirname $GENERATED_SCYLLA_TARGET_FILE)
	echo "# Generated by $(basename $0) --servers $SCYLLA_SERVERS, do not edit" > $GENERATED_SCYLLA_TARGET_FILE
	echo "- targets:" >> $GENERATED_SCYLLA_TARGET_FILE
	for server in $(echo $SCYLLA_SERVERS | tr ',' ' '); do
		echo "  - $server" >> $GENERATED_SCYLLA_TARGET_FILE
	done
	log INFO "Using the Scylla targets from the command line: $SCYLLA_SERVERS"
	SCYLLA_TARGET_FILES=("$GENERATED_SCYLLA_TARGET_FILE")
fi

if [ -z "$TARGET_DIRECTORY" ] && [ -z "$CONSUL_ADDRESS" ]; then
	for f in ${SCYLLA_TARGET_FILES[@]}; do
		if [ -f $f ]; then
			SCYLLA_TARGET_FILE=$f
			break
		fi
	done

	if [ -z $SCYLLA_TARGET_FILE ]; then
		log ERROR "Scylla target file '${SCYLLA_TARGET_FILES}' does not exist, you can use prometheus/scylla_servers.example.yml as an example."
		exit 1
	fi

	if [ -z $NODE_TARGET_FILE ]; then
		PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS --no-node-exporter-file"
		NODE_TARGET_FILE=$SCYLLA_TARGET_FILE
	fi

	# without Scylla Manager, Prometheus has no manager or agent targets
	if [ "$NO_MANAGER" = "1" ]; then
		SCYLLA_MANGER_AGENT_TARGET_FILE=""
	elif [ -z $SCYLLA_MANGER_AGENT_TARGET_FILE ]; then
		PROMETHEUS_TARGETS="$PROMETHEUS_TARGETS --no-manager-agent-file"
		SCYLLA_MANGER_AGENT_TARGET_FILE=$SCYLLA_TARGET_FILE
	fi
	if [ ! -f $NODE_TARGET_FILE ]; then
		log ERROR "Node target file '${NODE_TARGET_FILE}' does not exist"
		exit 1
	fi

	if [ -z "$HOST_NETWORK" ]; then
		if is_local $SCYLLA_TARGET_FILE $SCYLLA_MANGER_TARGET_FILE $NODE_TARGET_FILE; then
			echo "Warning: It seems that you are trying to connect to localhost (either localhost or IP on the 127.x.x.x range)."
			echo "  For example, maybe Scylla Manager is running on the localhost."
			echo "If that is the case, you should set your Docker to use the host network. You can do that with the -l flag."
			echo ""
		fi
	fi
	if [ -z "$VECTOR_SEARCH" ]; then
		VECTOR_SEARCH=""
	else
		VECTOR_SEARCH="-v "$($readlink_command $VECTOR_SEARCH)":/etc/scylla.d/prometheus/targets/vector_search_servers.yml"
	fi
	SCYLLA_TARGET_FILE="-v "$($readlink_command $SCYLLA_TARGET_FILE)":/etc/scylla.d/prometheus/targets/scylla_servers.yml"
	NODE_TARGET_FILE="-v "$($readlink_command $NODE_TARGET_FILE)":/etc/scylla.d/prometheus/targets/node_exporter_servers.yml"
	if [ "$NO_MANAGER" != "1" ]; then
		SCYLLA_MANGER_TARGET_FILE="-v "$($readlink_command $SCYLLA_MANGER_TARGET_FILE)":/etc/scylla.d/prometheus/targets/scylla_manager_servers.yml"
		SCYLLA_MANGER_AGENT_TARGET_FILE="-v "$($readlink_command $SCYLLA_MANGER_AGENT_TARGET_FILE)":/etc/scylla.d/prometheus/targets/scylla_manager_agents.yml"
	fi
else
    if [ ! -z "$VECTOR_SEARCH" ]; then
        if [ "$VECTOR_SEARCH" != "vector_search_servers.yml" ]; then
            log WARNING "When using target directory the vector-search file is called vector_search_servers.yml and should be inside the target directory"
        fi
    fi
    VECTOR_SEARCH=""
	SCYLLA_TARGET_FILE=""
	SCYLLA_MANGER_TARGET_FILE=""
	SCYLLA_MANGER_AGENT_TARGET_FILE=""
	NODE_TARGET_FILE=""
fi

if [ "$TARGET_DIRECTORY" != "" ]; then
	SCYLLA_TARGET_FILE="-v "$($readlink_command $TARGET_DIRECTORY)":/etc/scylla.d/prometheus/targets/:z"
	if [ ! -f $TARGET_DIRECTORY/scylla_servers.yml ]; then
		log WARNING "WARNING: Using $TARGET_DIRECTORY for Prometheus target directory, scylla_servers.yml is missing, make sure to create it, or ScyllaDB targets will be missing"
	fi
	if [ ! -f $TARGET_DIRECTORY/node_exporter_servers.yml ]; then
		log WARNING "WARNING: Using $TARGET_DIRECTORY for Prometheus target directory, node_exporter_servers.yml is missing, make sure to create it, or node-exporter targets will be missing"
	fi
	if [ ! -f $TARGET_DIRECTORY/scylla_manager_agents.yml ]; then
		log WARNING "WARNING: Using $TARGET_DIRECTORY for Prometheus target directory, scylla_manager_agents.yml is missing, make sure to create it, or ScyllaDB manager-agent targets will be missing"
	fi
	if [ ! -f $TARGET_DIRECTORY/scylla_manager_servers.yml ]; then
		log WARNING "WARNING: Using $TARGET_DIRECTORY for Prometheus target directory, scylla_manager_servers.yml is missing, make sure to create it, or ScyllaDB manager target will be missing"
	fi
fi
if [ -z $DATA_DIR ]; then
	USER_PERMISSIONS=""
	log WARNING "WARNING: Without an external Prometheus directory, Prometheus data will be deleted on shutdown, use the -d command line flag for data persistence."
else
	if [ -d $DATA_DIR ]; then
		log INFO "Loading prometheus data from $DATA_DIR"
	else
		log INFO "Creating data directory $DATA_DIR"
		mkdir -p $DATA_DIR
	fi
	if [[ "$VICTORIA_METRICS" = "1" ]]; then
		DATA_DIR_CMD="-v "$($readlink_command $DATA_DIR)":/victoria-metrics-data"
	else
		DATA_DIR_CMD="-v "$($readlink_command $DATA_DIR)":/prometheus/data:Z"
	fi
fi

if [ "$VERSIONS" = "latest" ]; then
	if [ -z "$BRANCH_VERSION" ] || [ "$BRANCH_VERSION" = "master" ]; then
		log ERROR "Default versions (-v latest) is not supported on the master branch, use specific version instead"
		exit 1
	fi
	VERSIONS=${DEFAULT_VERSION[$BRANCH_VERSION]}
	log WARNING "The use of -v latest is deprecated. Use a specific version instead."
else
	if [ "$VERSIONS" = "all" ]; then
		VERSIONS=$ALL
	fi
fi
if [ "$STACK_ID" != "" ]; then
	log INFO "Running a seconddary stack $STACK_ID"
	echo "Note that the following containers will not run: loki, promtail, alloy, grafana renderer"
	echo "to stop it use ./kill-all.sh --stack $STACK_ID"
	RUN_LOKI=0
	RUN_RENDERER=""
	PROMETHEUS_PORT=${STACK_PROMETHEUS["$STACK_ID"]}
	GRAFANA_BARE_PORT=${STACK_GRAFANA["$STACK_ID"]}
	GRAFANA_PORT="-g$GRAFANA_BARE_PORT"
	# Set the port itself, not just the flag: the alertmanager's container name is
	# derived from it, both here and in start-alertmanager.sh.
	ALERTMANAGER_PORT=${STACK_ALERTMANAGER["$STACK_ID"]}
	ALERTMANAGER_PORT_CMD="-p $ALERTMANAGER_PORT"
fi

ALERTMANAGER_COMMAND=""
for val in "${ALERTMANAGER_COMMANDS[@]}"; do
	ALERTMANAGER_COMMAND="$ALERTMANAGER_COMMAND -C $val"
done

if [ "$SKIP_ALERTMANAGER" = "1" ]; then
	AM_ADDRESS="127.0.0.1:9093"
else
	run_script ./start-alertmanager.sh $ALERTMANAGER_PORT_CMD $QUICK_STARTUP_CMD $ALERT_MANAGER_DIR -D "$DOCKER_PARAM" $LIMITS $VOLUMES $PARAMS $ALERTMANAGER_COMMAND $BIND_ADDRESS_CONFIG $ALERT_MANAGER_RULE_CONFIG
	if [ $? -ne 0 ]; then
		exit 1
	fi
	# start-alertmanager.sh names the container after the -p it is handed, so read
	# the name off the flag that is actually passed: env.sh can set
	# ALERTMANAGER_PORT_CMD while leaving the port itself unset.
	ALERTMANAGER_PORT_ARG=$(echo "$ALERTMANAGER_PORT_CMD" | sed -n 's/.*-p[[:space:]]*\([^[:space:]]*\).*/\1/p')
	if [ -n "$ALERTMANAGER_PORT_ARG" ]; then
		ALERTMANAGER_PORT=$ALERTMANAGER_PORT_ARG
	fi
	AM_ADDRESS=$(alertmanager_address "$ALERTMANAGER_PORT_ARG" "$ALERTMANAGER_PORT")
fi

LOKI_ADDRESS=""
if [ $RUN_LOKI -eq 1 ]; then
	NO_PROMTAIL_CMD=""
	if [ "$LOG_COLLECTOR" = "alloy" ]; then
		NO_PROMTAIL_CMD="--no-promtail"
	fi
	LOKI_ARGS=("${CLUSTER_LABEL_ARGS[@]}")
	if [ -n "$LOKI_RULE_DIR" ]; then
		LOKI_ARGS+=(--loki-rules-dir "$LOKI_RULE_DIR")
	fi
	if [ -n "$LOKI_RETENTION" ]; then
		LOKI_ARGS+=(--loki-retention "$LOKI_RETENTION")
	fi
	run_script ./start-loki.sh $NO_PROMTAIL_CMD $SYSLOG_HOSTNAME_INSTANCE_CMD $BIND_ADDRESS_CONFIG $LOKI_DIR $LOKI_PORT_CMD $QUICK_STARTUP_CMD -D "$DOCKER_PARAM" $LIMITS $VOLUMES $PARAMS -m $AM_ADDRESS "${LOKI_ARGS[@]}"
	if [ $? -ne 0 ]; then
		exit 1
	fi
	# Named the way start-loki.sh names it: after the -p it is handed, or after the
	# LOKI_PORT it reads from env.sh itself when it is handed none, and in both
	# cases after a port having been given at all rather than after its value, so
	# --loki-port 3100 names the container loki-3100.
	LOKI_PORT_ARG=$(echo "$LOKI_PORT_CMD" | sed -n 's/.*-p[[:space:]]*\([^[:space:]]*\).*/\1/p')
	if [ -z "$LOKI_PORT_ARG" ]; then
		LOKI_PORT_ARG=$LOKI_PORT
	fi
	if [ -z "$LOKI_PORT_ARG" ]; then
		LOKI_NAME=loki
	else
		LOKI_NAME=loki-$LOKI_PORT_ARG
		LOKI_PORT=$LOKI_PORT_ARG
	fi
	if [ -z "$LOKI_PORT" ]; then
		LOKI_PORT=3100
	fi
	LOKI_ADDRESS=$(service_address $LOKI_NAME 3100 $LOKI_PORT)
	if [ "$LOG_COLLECTOR" = "alloy" ]; then
		run_script ./start-alloy.sh --loki-address $LOKI_ADDRESS ${ALLOY_PORT:+--alloy-port $ALLOY_PORT} ${ALLOY_SYSLOG_PORT:+--alloy-syslog-port $ALLOY_SYSLOG_PORT} $SYSLOG_HOSTNAME_INSTANCE_CMD $BIND_ADDRESS_CONFIG $QUICK_STARTUP_CMD -D "$DOCKER_PARAM" $LIMITS $VOLUMES $PARAMS
		if [ $? -ne 0 ]; then
			exit 1
		fi
	fi
	LOKI_ADDRESS="-L $LOKI_ADDRESS"
fi

if [ -z $PROMETHEUS_PORT ]; then
	PROMETHEUS_PORT=9090
	PROMETHEUS_NAME=aprom
else
	PROMETHEUS_NAME=aprom-$PROMETHEUS_PORT
fi

docker container inspect $PROMETHEUS_NAME >/dev/null 2>&1
if [ $? -eq 0 ]; then
	printf "\nSome of the monitoring docker instances ($PROMETHEUS_NAME) exist. Make sure all containers are killed and removed. You can use kill-all.sh for that\n"
	exit 1
fi

# Exit if Docker engine is not running
if [ ! "$(docker ps)" ]; then
	echo "Error: Docker engine is not running"
	exit 1
fi

for val in "${PROMETHEUS_COMMAND_LINE_OPTIONS_ARRAY[@]}"; do
	if [[ $val = "--"* ]]; then
		PROMETHEUS_COMMAND_LINE_OPTIONS+=" $val"
	else
		echo "Using single hyphen is deprecated and will be removed in future version use -$val instead"
		PROMETHEUS_COMMAND_LINE_OPTIONS+=" -$val"
	fi
done
if [ "$NATIVE_HISTOGRAM" = "1" ]; then
	NATIVE_HISTOGRAM="--native-histogram"
else
	NATIVE_HISTOGRAM=""
fi
# Prometheus scrapes Grafana, from its own container. Left alone under host
# networking, where it was already set to localhost, and on a network that
# resolves no names: Grafana is started at the end of this script, so there is
# no container address to inspect yet, and container_address would fall back to
# BIND_ADDRESS, which is the loopback address of the Prometheus container
# itself when the stack was started with -A 127.0.0.1. prometheus-config.sh
# keeps its own default there.
if [ -z "$GRAFANA_ADDRESS" ] && stack_network >/dev/null; then
	# -g sets the bare port too, but env.sh can set GRAFANA_PORT to the flag
	# itself, and start-grafana.sh is handed that flag either way.
	if [ -z "$GRAFANA_BARE_PORT" ]; then
		case "$GRAFANA_PORT" in
		-g*)
			GRAFANA_BARE_PORT=$(echo "${GRAFANA_PORT#-g}" | tr -d '[:space:]')
			;;
		esac
	fi
	GRAFANA_ADDRESS="-G $(grafana_container_name "$GRAFANA_BARE_PORT"):3000"
fi

./prometheus-config.sh -m $AM_ADDRESS $STACK_CMD $GRAFANA_ADDRESS $NATIVE_HISTOGRAM $SCRAP_CMD $CONSUL_ADDRESS $PROMETHEUS_TARGETS $VECTOR_SEARCH_CMD $NO_MANAGER_CMD "${CLUSTER_LABEL_ARGS[@]}"
if [ "$DATA_DIR" != "" ] && [ "$ARCHIVE" != "1" ]; then
	DATE=$(date +"%Y-%m-%d_%H_%M_%S")
	if [ -f $DATA_DIR/scylla.txt ]; then
		mv $DATA_DIR/scylla.txt $DATA_DIR/scylla.$DATE.txt
	fi
	# the command line is quoted, and kept without the secrets
	recorded_command_line "$@"
	printf 'LAST_COMMAND_LINE=%q\n' "${LAST_COMMAND_LINE[*]}" >$DATA_DIR/scylla.txt
	echo VERSIONS='"'"$VERSIONS"'"' >>$DATA_DIR/scylla.txt
	# Without Scylla Manager, the version none is still written next to
	# NO_MANAGER, for the readers that only know MANAGER_VERSION; it goes
	# away with the manager versions.
	if [ "$NO_MANAGER" = "1" ]; then
		echo 'MANAGER_VERSION="none"' >>$DATA_DIR/scylla.txt
		echo 'NO_MANAGER="1"' >>$DATA_DIR/scylla.txt
	else
		echo MANAGER_VERSION='"'"$MANAGER_VERSION"'"' >>$DATA_DIR/scylla.txt
	fi
	echo MONITORING_VERSION='"'"$CURRENT_VERSION"'"' >>$DATA_DIR/scylla.txt
	echo PROMETHEUS_VERSION='"'"$PROMETHEUS_VERSION"'"' >>$DATA_DIR/scylla.txt
	echo LAST_RUN='"'"$DATE"'"' >>$DATA_DIR/scylla.txt
	if [ "$RUN_ALTERNATOR" = "1" ]; then
		echo RUN_ALTERNATOR=1 >>$DATA_DIR/scylla.txt
	fi
fi
if [  "$HOST_NETWORK" != "host" ]; then
	PORT_MAPPING="-p $BIND_ADDRESS$PROMETHEUS_PORT:9090"
fi
# --p999 or P999=1: the optional rules are mounted next to prom_rules, so
# they are loaded with -R too
P999_RULES=""
P999_VMALERT=""
if [ "$P999" = "1" ]; then
	P999_RULES="-v $PWD/prometheus/prom_rules_optional/p999.rules.yml:/etc/prometheus/prom_rules_optional/p999.rules.yml:z"
	P999_VMALERT="-rule=/etc/prometheus/prom_rules_optional/*yml"
fi
if [[ "$VICTORIA_METRICS" = "1" ]]; then
	echo "Using victoria metrics"

	docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["prometheus"]} $DATA_DIR_CMD $PORT_MAPPING --name $PROMETHEUS_NAME \
		-v $PWD/prometheus/build$STACK/:/etc/prometheus/config/:z \
		$SCYLLA_TARGET_FILE \
		$SCYLLA_MANGER_TARGET_FILE \
		$NODE_TARGET_FILE \
		$SCYLLA_MANGER_AGENT_TARGET_FILE \
		victoriametrics/victoria-metrics:$VICTORIA_METRICS_VERSION $PROMETHEUS_COMMAND_LINE_OPTIONS \
		${DOCKER_PARAMS["prometheus"]} -promscrape.config=/etc/prometheus/config/prometheus.yml -promscrape.config.strictParse=false -httpListenAddr=:9090
else
	docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["prometheus"]} $USER_PERMISSIONS \
		$DATA_DIR_CMD \
		"${group_args[@]}" \
		-v $PWD/prometheus/build$STACK/:/etc/prometheus/config/:z \
		-v $PROMETHEUS_RULES:z \
		$P999_RULES \
		$SCYLLA_TARGET_FILE \
		$SCYLLA_MANGER_TARGET_FILE \
		$NODE_TARGET_FILE \
		$VECTOR_SEARCH \
		$SCYLLA_MANGER_AGENT_TARGET_FILE \
		$PORT_MAPPING --name $PROMETHEUS_NAME docker.io/prom/prometheus:$PROMETHEUS_VERSION \
		--web.enable-lifecycle --enable-feature=promql-experimental-functions --config.file=/etc/prometheus/config/prometheus.yml $PROMETHEUS_COMMAND_LINE_OPTIONS \
		${DOCKER_PARAMS["prometheus"]}
fi

if [ $? -ne 0 ]; then
	echo "Error: Prometheus container failed to start"
	echo "For more information use: docker logs $PROMETHEUS_NAME"
	exit 1
fi

# Number of retries waiting for a Docker container to start
RETRIES=35

# Wait till Prometheus is available
printf "Wait for Prometheus container to start."
TRIES=0
if [ ! "$QUICK_STARTUP" = "1" ]; then
    until $(curl --output /dev/null -f --silent http://localhost:$PROMETHEUS_PORT) || [ $TRIES -eq $RETRIES ]; do
    	printf '.'
    	((TRIES = TRIES + 1))
    	sleep 1
    done
fi
echo

if [ ! "$(docker ps -q -f name=$PROMETHEUS_NAME)" ]; then
	echo "Error: Prometheus container failed to start"
	echo "For more information use: docker logs $PROMETHEUS_NAME"
	exit 1
fi

# Can't use localhost here, because the monitoring may be running remotely.
# Also note that the port to which we need to connect is 9090, regardless of which port we bind to at localhost.
DB_ADDRESS=$(service_address $PROMETHEUS_NAME 9090)

if [[ "$VICTORIA_METRICS" = "1" ]]; then
	echo "running vmalert"

	docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["vmalert"]} \
		--name vmalert \
		-v $PROMETHEUS_RULES:z \
		$P999_RULES \
		victoriametrics/vmalert:$VICTORIA_METRICS_VERSION -rule=/etc/prometheus/prom_rules/*yml $P999_VMALERT \
		-datasource.url=http://$DB_ADDRESS \
		-notifier.url=http://$AM_ADDRESS \
		-remoteWrite.url=http://$DB_ADDRESS \
		-remoteRead.url=http://$DB_ADDRESS ${DOCKER_PARAMS["vmalert"]}
fi
if [ $RUN_THANOS_SC -eq 1 ]; then
	if [ -z $DATA_DIR ]; then
		log WARNING "You must use external prometheus directory to use the thanos side cart"
	else
		run_script ./start-thanos-sc.sh -d $DATA_DIR -D "$DOCKER_PARAM" -a $DB_ADDRESS $LIMITS $VOLUMES $PARAMS $BIND_ADDRESS_CONFIG
	fi
fi

if [ ! -z "$NO_THANOS_DATASOURCE" ]; then
    NO_THANOS_DATASOURCE="--no-thanos-datasource"
fi
if [ $RUN_THANOS -eq 1 ]; then
	SC_ADDRESS_FLAG=""
	if [ $RUN_THANOS_SC -eq 1 ]; then
		if [[ $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
			SC_ADDRESS_FLAG="-S localhost:10911"
		else
			SC_ADDRESS_FLAG="-S sidecar1:10911"
		fi
	fi
	run_script ./start-thanos.sh $NO_THANOS_DATASOURCE $STACK_CMD -D "$DOCKER_PARAM" $LIMITS $VOLUMES $PARAMS $BIND_ADDRESS_CONFIG $SC_ADDRESS_FLAG
elif [ "$RUN_LOCAL_THANOS" = "1" ]; then
    if [[ $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
        SC_ADDRESS="localhost:10911"
    else
        SC_ADDRESS="sidecar1:10911"
    fi
    run_script ./start-thanos.sh $NO_THANOS_DATASOURCE $STACK_CMD -D "$DOCKER_PARAM" $LIMITS $VOLUMES $PARAMS $BIND_ADDRESS_CONFIG -S $SC_ADDRESS -R
fi

for val in "${GRAFANA_DASHBOARD_ARRAY[@]}"; do
	GRAFANA_DASHBOARD_COMMAND="$GRAFANA_DASHBOARD_COMMAND -j $val"
done
if [ ! -z "$DATDOGPARAM" ]; then
	run_script ./start-datadog.sh $DATDOGPARAM -D "$DOCKER_PARAM" $LIMITS $VOLUMES $PARAMS -p $DB_ADDRESS
fi
if [ "$RUN_ALTERNATOR" = 1 ]; then
	GRAFANA_ENV_ARRAY+=(--alternator)
fi
grafana_renderer_args=()
if [ ! -z "$GRAFANA_RENDERER_TOKEN" ]; then
	grafana_renderer_args+=(--grafana-render-token "$GRAFANA_RENDERER_TOKEN")
fi
if [ ! -z "$GRAFANA_RENDERER_TOKEN_FILE" ]; then
	grafana_renderer_args+=(--grafana-render-token-to-file "$GRAFANA_RENDERER_TOKEN_FILE")
fi
run_script ./start-grafana.sh $QUICK_STARTUP_CMD $SCRAP_CMD $LDAP_FILE $LOKI_ADDRESS $LIMITS $VOLUMES $PARAMS $BIND_ADDRESS_CONFIG $RUN_RENDERER $SPECIFIC_SOLUTION -p $DB_ADDRESS $GRAFNA_ANONYMOUS_ROLE -D "$DOCKER_PARAM" $GRAFANA_PORT $EXTERNAL_VOLUME -m $AM_ADDRESS -M $MANAGER_VERSION $NO_MANAGER_CMD -v $VERSIONS "${GRAFANA_ENV_ARRAY[@]}" $GRAFANA_DASHBOARD_COMMAND $STACK_CMD $VECTOR_SEARCH_CMD "${grafana_renderer_args[@]}"
# run_script sends the output of its script to the log file, so a renderer that
# failed to start would otherwise leave the stack looking healthy while every
# render fails at use time. Grafana itself is up, so this is a warning.
if [ ! -z "$RUN_RENDERER" ] && [ -z "$(docker ps -q -f name=agrafrender)" ]; then
	log WARNING "The Grafana renderer is not running, Grafana was started without rendering support. See $LOG_FILE"
fi
