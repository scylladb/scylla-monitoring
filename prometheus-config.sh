#!/usr/bin/env bash
usage="$(basename "$0") [-h] [-m alert_manager address]  [-L] [-T additional-prometheus-targets] [-G grafana address] [--compose] [--cluster-label label] [-D docker param] [-A bind address] [--alertmanager-port port] [--grafana-port port] [--no-alertmanager] [--no-manager] [--output-dir dir] -- Generate Prometheus's configuration file
Without -m and -G, the Alertmanager and Grafana addresses are worked out the way start-all.sh does, from -D, -A, -s and the ports.
--no-manager leaves out the scylla_manager and manager_agent jobs; start-all.sh passes it for NO_MANAGER=1.
--output-dir writes prometheus.yml into the given directory instead of prometheus/build, for checking it."
CONSUL_ADDRESS=""
COMPOSE=0

BASE_DIR="$PWD/prometheus/build"
if [ -f env.sh ]; then
	. env.sh
fi
. network-lib.sh
# only --no-manager; start-all.sh resolves NO_MANAGER=1 against its command line
NO_MANAGER=""
DOCKER_PARAM_FROM_FILE=""
if [ "$DOCKER_PARAM" != "" ]; then
	DOCKER_PARAM_FROM_FILE="1"
fi

if [ "$1" = "" ]; then
	echo "$usage"
	exit
fi
for arg; do
	shift
	if [ -z "$PARAM" ]; then
		case $arg in
		--compose)
			COMPOSE=1
			AM_ADDRESS="aalert:9093"
			;;
		--no-cas-cdc)
			NO_CAS="1"
			NO_CDC="1"
			;;
		--no-cas)
			NO_CAS="1"
			;;
		--no-cdc)
			NO_CDC="1"
			;;
		--scrap)
			PARAM="scrap"
			;;
		--cluster-label)
			PARAM="cluster-label"
			;;
		--alertmanager-port)
			PARAM="alertmanager-port"
			;;
		--grafana-port)
			PARAM="grafana-port"
			;;
		--output-dir)
			PARAM="output-dir"
			;;
		--no-alertmanager)
			NO_ALERTMANAGER="1"
			;;
		--no-manager)
			NO_MANAGER="1"
			;;
		--vector-store)
			VECTOR_SEARCH="1"
			;;
        --vector-search)
            VECTOR_SEARCH="1"
            ;;
        --native-histogram)
        	NATIVE_HISTOGRAM="1"
            ;;
		--no-node-exporter-file)
			NO_NODE_EXPORTER_FILE="1"
			;;
		--no-manager-agent-file)
			NO_MANAGER_AGENT_FILE="1"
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
			echo "Error: No value given to --$PARAM"
			echo
			usage
			exit 1
		fi
		if [ "$PARAM" = "scrap" ]; then
			SCRAP_INTERVAL="$NOSPACE"
		fi
		if [ "$PARAM" = "cluster-label" ]; then
			CLUSTER_LABEL="$arg"
		fi
		if [ "$PARAM" = "alertmanager-port" ]; then
			ALERTMANAGER_PORT="$arg"
		fi
		if [ "$PARAM" = "grafana-port" ]; then
			GRAFANA_BARE_PORT="$arg"
		fi
		if [ "$PARAM" = "output-dir" ]; then
			OUTPUT_DIR="$arg"
		fi
		unset PARAM
	fi
done
# an option left waiting for its value, such as a last --output-dir, would
# otherwise be ignored, and the live prometheus/build written
if [ -n "$PARAM" ]; then
	echo "Error: No value given to --$PARAM" >&2
	echo "$usage" >&2
	exit 1
fi

while getopts ':hL:m:T:E:G:s:D:A:' option; do
	case "$option" in
	h)
		echo "$usage"
		exit
		;;
	L)
		CONSUL_ADDRESS="$OPTARG"
		;;
	T)
		PROMETHEUS_TARGETS+=("$OPTARG")
		;;
	m)
		AM_ADDRESS="$OPTARG"
		;;
	s)
		BASE_DIR="$PWD/prometheus/build/stack/$OPTARG"
		STACK_ID="$OPTARG"
		;;
	D)
		# as in start-all.sh, -D replaces a DOCKER_PARAM from env.sh
		if [ "$DOCKER_PARAM_FROM_FILE" = "1" ]; then
			DOCKER_PARAM=""
			DOCKER_PARAM_FROM_FILE=""
		fi
		DOCKER_PARAM="$DOCKER_PARAM $OPTARG"
		;;
	A)
		BIND_ADDRESS="$OPTARG:"
		;;
	E)
		EVALUATION_INTERVAL="$OPTARG"
		;;
	G)  GRAFANA_ADDRESS="$OPTARG"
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

if [ -n "$OUTPUT_DIR" ]; then
	BASE_DIR="$OUTPUT_DIR"
fi
# Without -D naming a network, start-all.sh attaches the containers to the one
# it creates.
if [ -z "$(network_param)" ]; then
	DOCKER_PARAM="$DOCKER_PARAM --net=$(default_network "$STACK_ID")"
fi
if [ -z "$AM_ADDRESS" ]; then
	if [ "$NO_ALERTMANAGER" = "1" ]; then
		AM_ADDRESS="127.0.0.1:9093"
	else
		ALERTMANAGER_PORT=${ALERTMANAGER_PORT:-9093}
		ALERTMANAGER_PORT_ARG=""
		if [ "$ALERTMANAGER_PORT" != "9093" ]; then
			ALERTMANAGER_PORT_ARG=$ALERTMANAGER_PORT
		fi
		AM_ADDRESS=$(alertmanager_address "$ALERTMANAGER_PORT_ARG" "$ALERTMANAGER_PORT")
	fi
fi
# Prometheus scrapes Grafana from its own container: localhost with host
# networking, the container name on a network that resolves names, and the
# default below otherwise.
if [ "$GRAFANA_ADDRESS" = "" ]; then
	if [ "$(network_param)" = "host" ]; then
		GRAFANA_ADDRESS="localhost:3000"
	elif stack_network >/dev/null; then
		GRAFANA_ADDRESS="$(grafana_container_name "$GRAFANA_BARE_PORT"):3000"
	fi
fi
if [ "$GRAFANA_ADDRESS" = "" ]; then
    GRAFANA_ADDRESS="agraf:3000"
fi

mkdir -p "$BASE_DIR"/
if [ -z $CONSUL_ADDRESS ]; then
	sed "s/AM_ADDRESS/$AM_ADDRESS/" $PWD/prometheus/prometheus.yml.template| sed "s/GRAFANA_ADDRESS/$GRAFANA_ADDRESS/" >"$BASE_DIR"/prometheus.yml
else
	if [[ ! $CONSUL_ADDRESS = *":"* ]]; then
		CONSUL_ADDRESS="$CONSUL_ADDRESS:5090"
	fi
	sed "s/AM_ADDRESS/$AM_ADDRESS/" $PWD/prometheus/prometheus.consul.yml.template | sed "s/MANAGER_ADDRESS/$CONSUL_ADDRESS/" | sed "s/GRAFANA_ADDRESS/$GRAFANA_ADDRESS/" >"$BASE_DIR"/prometheus.yml
fi

# Without Scylla Manager, neither the manager nor its agents are scraped
if [ "$NO_MANAGER" = "1" ]; then
	awk '/^- job_name: / { skip = ($3 == "manager_agent" || $3 == "scylla_manager") } !skip' \
		"$BASE_DIR"/prometheus.yml >"$BASE_DIR"/prometheus.yml.new && mv "$BASE_DIR"/prometheus.yml.new "$BASE_DIR"/prometheus.yml
fi

# The cluster label of the jobs that scrape the monitoring stack itself, an
# external label, so a Thanos querier can tell the monitors apart, and the
# cluster label of a target that has none, in place of my-cluster; as a YAML
# single-quoted string, awk takes it from the environment as is. Prometheus
# expands environment variables in external labels and $ in a relabel
# replacement, so $ is written as $$ there.
DEFAULT_CLUSTER_YAML="'my-cluster'"
if [ -n "$CLUSTER_LABEL" ]; then
	CLUSTER_LABEL_YAML="'${CLUSTER_LABEL//\'/\'\'}'"
	DEFAULT_CLUSTER_YAML="${CLUSTER_LABEL_YAML//\$/\$\$}"
	CLUSTER_LABEL_YAML="$CLUSTER_LABEL_YAML" DEFAULT_CLUSTER_YAML="$DEFAULT_CLUSTER_YAML" awk '
		/^ *# CLUSTER_LABEL$/ { print "      labels:"; print "        cluster: " ENVIRON["CLUSTER_LABEL_YAML"]; next }
		/^    monitor: .scylla-monitor.$/ { print; print "    cluster: " ENVIRON["DEFAULT_CLUSTER_YAML"]; next }
		/ # DEFAULT_CLUSTER$/ { print "      replacement: " ENVIRON["DEFAULT_CLUSTER_YAML"]; next }
		{ print }' "$BASE_DIR"/prometheus.yml >"$BASE_DIR"/prometheus.yml.new && mv "$BASE_DIR"/prometheus.yml.new "$BASE_DIR"/prometheus.yml
fi

if [[ "$EVALUATION_INTERVAL" != "" ]]; then
	sed -i "s/  evaluation_interval: [[:digit:]]*.*/  evaluation_interval: ${EVALUATION_INTERVAL}/g" "$BASE_DIR"/prometheus.yml
fi

if [ "$NATIVE_HISTOGRAM" = "1" ]; then
	sed -i "s/  scrape_native_histograms:.*/  scrape_native_histograms: true/g" "$BASE_DIR"/prometheus.yml
fi
if [[ "$SCRAP_INTERVAL" != "" ]]; then
	sed -i "s/  scrape_interval: [[:digit:]]*.*# *Default.*/  scrape_interval: ${SCRAP_INTERVAL}s/g" "$BASE_DIR"/prometheus.yml
	TIMEOUT=$(($SCRAP_INTERVAL - 5))
	sed -i "s/  scrape_timeout: [[:digit:]]*.*# *Default.*/  scrape_timeout: ${TIMEOUT}s/g" "$BASE_DIR"/prometheus.yml
fi
if [ "$NO_CAS" = "1" ] && [ "$NO_CDC" = "1" ]; then
	sed -i "s/ *# FILTER_METRICS.*/    - source_labels: [__name__]\\n      regex: '(.*_cdc_.*|.*_cas.*)'\\n      action: drop/g" "$BASE_DIR"/prometheus.yml
elif [ "$NO_CAS" = "1" ]; then
	sed -i "s/ *# FILTER_METRICS.*/    - source_labels: [__name__]\\n      regex: '(.*_cas.*)'\\n      action: drop/g" "$BASE_DIR"/prometheus.yml
elif [ "$NO_CDC" = "1" ]; then
	sed -i "s/ *# FILTER_METRICS.*/    - source_labels: [__name__]\\n      regex: '(.*_cdc_.*)'\\n      action: drop/g" "$BASE_DIR"/prometheus.yml
fi
if [ "$NO_NODE_EXPORTER_FILE" = "1" ]; then
	sed -i "s/ *# NODE_EXPORTER_PORT_MAPPING.*/    - source_labels: [__address__]\\n      regex:  '(.*):\\\\d+'\\n      target_label: __address__\\n      replacement: '\$\{1\}'\\n/g" "$BASE_DIR"/prometheus.yml
fi
if [ "$NO_MANAGER_AGENT_FILE" = "1" ]; then
	sed -i "s/ *# MANAGER_AGENT_PORT_MAPPING.*/    - source_labels: [__address__]\\n      regex:  '(.*):\\\\d+'\\n      target_label: __address__\\n      replacement: \'\$\{1\}\'\\n/g" "$BASE_DIR"/prometheus.yml
fi

for val in "${PROMETHEUS_TARGETS[@]}"; do
	if [[ ! -f $val ]]; then
		echo "Target file $val does not exists"
		exit 1
	fi
	cat $val >>"$BASE_DIR"/prometheus.yml
done

if [ ! -z "$VECTOR_SEARCH" ]; then
	__target="- job_name: vector_search
  honor_labels: false
  file_sd_configs:
    - files:
      - /etc/scylla.d/prometheus/targets/vector_search_servers.yml
  relabel_configs:
    - source_labels: [__address__, __port__]
      regex:  '(.+);$'
      target_label: __address__
      replacement: '\${1}:6080'
    - source_labels: [instance, __address__]
      regex: ';(.+):.+'
      action: replace
      target_label: instance
      replacement: '\${1}'
    - source_labels: [cluster]
      regex: '^$'
      target_label: cluster
      replacement: ${DEFAULT_CLUSTER_YAML}
  metric_relabel_configs:
    - source_labels: [keyspace, index_name]
      separator: ','
      target_label: ks_index
- job_name: vector_search_os
  honor_labels: false
  file_sd_configs:
    - files:
      - /etc/scylla.d/prometheus/targets/vector_search_servers.yml
  relabel_configs:
    - source_labels: [__address__]
      regex:  '(.+)[:]\d+$'
      target_label: __address__
      replacement: '\${1}'
    - source_labels: [__address__]
      regex:  '(.+)'
      target_label: __address__
      replacement: '\${1}:9100'
    - source_labels: [instance, __address__]
      regex: ';(.+):.+'
      action: replace
      target_label: instance
      replacement: '\${1}'
    - source_labels: [cluster]
      regex: '^$'
      target_label: cluster
      replacement: ${DEFAULT_CLUSTER_YAML}
      "
	echo "$__target" >>"$BASE_DIR"/prometheus.yml
fi