#!/usr/bin/env bash

. versions.sh
. network-lib.sh
if [ -f env.sh ]; then
	. env.sh
fi

function usage {
	__usage="Usage: $(basename $0) [-h] [-S ip:port] [-A bind-address] [-R] [-s stack]

Options:
  -h print this help and exit
  -S sidecart address         - A side cart address:port multiple side cart can be comma delimited
  -A bind-to-ip-address       - Bind to a specific interface.
  -R                          - Do not use cluster as a replica label, for a query in front of
                                the local sidecar, where cluster identifies the monitor.
  -s stack                    - The data source file goes to that stack's Grafana, grafana/stack/<stack>.

The script starts Thanos query, it connect to external Thanos side carts and act as a grafana data source
"
	echo "$__usage"
}

function update_data_source {
	# Grafana reads this datasource from its own container, so prefer the container
	# name where it resolves: it survives Docker reassigning addresses.
	if stack_network >/dev/null; then
		THANOS_ADDRESS="$THANOS_NAME"
	else
		THANOS_ADDRESS="$(first_container_address $THANOS_NAME)"
		if [ -z "$THANOS_ADDRESS" ]; then
			THANOS_ADDRESS=$(hostname -I | awk '{print $1}')
		fi
	fi
	THANOS_ADDRESS="$THANOS_ADDRESS:10904"
	__datasource="# config file version
apiVersion: 1
datasources:
- name: thanos
  type: prometheus
  url: http://$THANOS_ADDRESS
  access: proxy
  basicAuth: false
"
	mkdir -p grafana$STACK/provisioning/datasources
	echo "$__datasource" >grafana$STACK/provisioning/datasources/thanos.yaml
}
LIMITS=""
VOLUMES=""
PARAMS=""
for arg; do
	shift
	if [ -z "$LIMIT" ]; then
		case $arg in
		--limit)
			LIMIT="1"
			;;
        --no-thanos-datasource)
            NO_THANOS_DATASOURCE="1"
            ;;
		--volume)
			LIMIT="1"
			VOLUME="1"
			;;
		--param)
			LIMIT="1"
			PARAM="1"
			;;
		*)
			set -- "$@" "$arg"
			;;
		esac
	else
		DOCR=$(echo $arg | cut -d',' -f1)
		VALUE=$(echo $arg | cut -d',' -f2- | sed 's/#/ /g')
		NOSPACE=$(echo $arg | sed 's/ /#/g')
		if [ "$PARAM" = "1" ]; then
			if [ -z "${DOCKER_PARAMS[$DOCR]}" ]; then
				DOCKER_PARAMS[$DOCR]=""
			fi
			DOCKER_PARAMS[$DOCR]="${DOCKER_PARAMS[$DOCR]} $VALUE"
			PARAMS="$PARAMS --param $NOSPACE"
			unset PARAM
		else
			if [ -z "${DOCKER_LIMITS[$DOCR]}" ]; then
				DOCKER_LIMITS[$DOCR]=""
			fi
			if [ "$VOLUME" = "1" ]; then
				SRC=$(echo $VALUE | cut -d':' -f1)
				DST=$(echo $VALUE | cut -d':' -f2-)
				SRC=$(readlink -m $SRC)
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
SIDECAR=()
BIND_ADDRESS=""
REPLICA_LABEL=("--query.replica-label=cluster")

if [ "$DOCKER_PARAM" != "" ]; then
	DOCKER_PARAM_FROM_FILE="1"
else
	DOCKER_PARAM=""
fi

STACK=""
while getopts ':hlp:S:N:D:A:Rs:' option; do
	case "$option" in
	l)
		if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
			DOCKER_PARAM="$DOCKER_PARAM --net=host"
		fi
		;;
	h)
		usage
		exit
		;;
	S)
		IFS=','
		for s in $OPTARG; do
			SIDECAR+=("{\"address\": \"$s\"}")
		done
		IFS=$' \t\n'
		;;
	D)
		if [ "$DOCKER_PARAM_FROM_FILE" = "1" ]; then
			DOCKER_PARAM=""
			DOCKER_PARAM_FROM_FILE=""
		fi
		DOCKER_PARAM="$DOCKER_PARAM $OPTARG"
		;;
	N) THANOS_NAME=$OPTARG
	    ;;
	A)
		BIND_ADDRESS="$OPTARG:"
		;;
	R)
		REPLICA_LABEL=()
		;;
	s)
		STACK="/stack/$OPTARG"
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

if [ -z "$THANOS_NAME" ]; then
    THANOS_NAME=thanos
fi

# The endpoints go inline as Thanos' endpoint config (JSON is YAML), the
# replacement for the deprecated --endpoint flag; the format matches make_compose.py.
ENDPOINT_FLAGS=()
if [ ${#SIDECAR[@]} -gt 0 ]; then
	printf -v ENDPOINTS '%s, ' "${SIDECAR[@]}"
	ENDPOINT_FLAGS=("--endpoint.sd-config={\"endpoints\": [${ENDPOINTS%, }]}")
fi

PORT_FLAGS=()
if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
	PORT_FLAGS=(-p ${BIND_ADDRESS}10903:10903 -p ${BIND_ADDRESS}10904:10904)
fi

docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["thanos"]} "${PORT_FLAGS[@]}" -i --name $THANOS_NAME -- docker.io/thanosio/thanos:$THANOS_VERSION \
	query \
	"--debug.name=query0" \
	"--grpc-address=0.0.0.0:10903" \
	"--grpc-grace-period=1s" \
	"--http-address=0.0.0.0:10904" \
	"--http-grace-period=1s" \
    "--query.promql-engine=thanos" \
	"${REPLICA_LABEL[@]}" \
	${DOCKER_PARAMS["thanos"]} \
	"${ENDPOINT_FLAGS[@]}"

if [ -z "$NO_THANOS_DATASOURCE" ]; then
    update_data_source
else
	# Grafana keeps a data source whose file is gone, so the file deletes it
	mkdir -p grafana$STACK/provisioning/datasources
	printf 'apiVersion: 1\ndeleteDatasources:\n- name: thanos\n  orgId: 1\n' >grafana$STACK/provisioning/datasources/thanos.yaml
fi
