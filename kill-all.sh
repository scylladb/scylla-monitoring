#!/usr/bin/env bash
. versions.sh
usage="$(basename "$0") [-h] [-g grafana port ] [ -p prometheus port ] [-m alertmanager port] [-w max wait time for prometheus] [--alloy-port port, env: ALLOY_PORT] [--traefik remove the traefik container start-traefik.sh started] -- kills existing Grafana and Prometheus Docker instances at given ports"
GRAFANA_PORT=""
PROMETHEUS_PORT=""
ALERTMANAGER_PORT=""
PROMETHEUS_NAME="aprom"
PROMETHEUS_KILL_WAITTIME="120"
LOKI_PORT=""
LOKI_NAME="loki"
PROMTAIL_PORT=""
KILL_TRAEFIK=""
ALLOY_PORT=${ALLOY_PORT:+-p $ALLOY_PORT}
for arg; do
	shift
	if [ -z "$LIMIT" ]; then
		case $arg in
		--loki-port)
			LIMIT="1"
			PARAM="loki-port"
			;;
		--promtail-port)
			LIMIT="1"
			PARAM="promtail-port"
			;;
		--alloy-port)
			LIMIT="1"
			PARAM="alloy-port"
			;;
		--stack)
			LIMIT="1"
			PARAM="stack"
			;;
		--traefik)
			KILL_TRAEFIK=1
			;;
		*)
			set -- "$@" "$arg"
			;;
		esac
	else
		DOCR=$(echo $arg | cut -d',' -f1)
		VALUE=$(echo $arg | cut -d',' -f2- | sed 's/#/ /g')
		NOSPACE=$(echo $arg | sed 's/ /#/g')
		if [ "$PARAM" = "loki-port" ]; then
			LOKI_PORT="-p $NOSPACE"
			LOKI_NAME="loki-$NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "promtail-port" ]; then
			PROMTAIL_PORT="-p $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "alloy-port" ]; then
			ALLOY_PORT="-p $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "stack" ]; then
			STACK_ID="$NOSPACE"
			unset PARAM
		fi
		unset LIMIT
	fi
done
while getopts ':hg:p:w:m:' option; do
	case "$option" in
	h)
		echo "$usage"
		exit
		;;
	g)
		GRAFANA_PORT="-p $OPTARG"
		;;
	p)
		PROMETHEUS_PORT="-p $OPTARG"
		PROMETHEUS_NAME="aprom-$OPTARG"
		;;
	m)
		ALERTMANAGER_PORT="-p $OPTARG"
		;;
	w)
		PROMETHEUS_KILL_WAITTIME=$OPTARG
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

if [ "$STACK_ID" != "" ]; then
	PROMETHEUS_PORT="-p "${STACK_PROMETHEUS["$STACK_ID"]}
	GRAFANA_PORT="-p "${STACK_GRAFANA["$STACK_ID"]}
	ALERTMANAGER_PORT="-p "${STACK_ALERTMANAGER["$STACK_ID"]}
	PROMETHEUS_NAME="aprom-"${STACK_PROMETHEUS["$STACK_ID"]}
fi

# SIGTERM, wait for a clean shutdown, kill after the timeout
docker stop -t $PROMETHEUS_KILL_WAITTIME $PROMETHEUS_NAME
./kill-container.sh $PROMETHEUS_PORT -b aprom
./kill-container.sh $GRAFANA_PORT -b agraf
./kill-container.sh $ALERTMANAGER_PORT -b aalert
if [ -z $STACK_ID ]; then
	./kill-container.sh -b agrafrender
	./kill-container.sh -b vmalert
	# SIGTERM first: Loki runs without a WAL, and writes the logs it holds in
	# memory to its data directory when it stops
	if [ "$(docker ps -q -f name=^$LOKI_NAME\$)" ]; then
		docker stop $LOKI_NAME
	fi
	./kill-container.sh $LOKI_PORT -b loki
	./kill-container.sh $PROMTAIL_PORT -b promtail
	./kill-container.sh $ALLOY_PORT -b alloy
	./kill-container.sh -b sidecar1
	./kill-container.sh -b thanos
	./kill-container.sh -b datadog-agent
fi
# --traefik: started by start-traefik.sh, and removed only on request, so
# a caller that starts traefik before kill-all.sh keeps it. Removed for every
# stack, since its name is the same for all of them. Removed by its exact
# name, since a name filter would also match other containers holding
# "traefik", and only when it mounts this directory's traefik config, so
# another traefik on the host stays
if [ -n "$KILL_TRAEFIK" ] && docker inspect -f '{{range .Mounts}}{{.Source}} {{end}}' traefik 2>/dev/null | grep -qF "$PWD/traefik/build/"; then
	docker rm -f traefik >/dev/null 2>&1 || true
fi
HOST_NETWORK="monitor-net"
if [ "$STACK_ID" != "" ]; then
    HOST_NETWORK="$HOST_NETWORK$STACK_ID"
fi
docker network rm $HOST_NETWORK  >/dev/null 2>&1 || true