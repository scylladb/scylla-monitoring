#!/usr/bin/env bash

is_podman="$(docker --help | grep -o podman)"
. versions.sh
. network-lib.sh
if [ -f env.sh ]; then
	. env.sh
fi

VERSIONS=$DEFAULT_VERSION
LOKI_RULE_DIR=${LOKI_RULE_DIR:-$PWD/loki/rules/scylla}
LOKI_CONF_DIR=$PWD/loki/conf
PROMTAIL_CONFIG_DIR=$PWD/loki/promtail/build
DOCKER_PARAM=""
BIND_ADDRESS=""
LOKI_COMMANDS="--ingester.wal-enabled=false"
LOKI_DIR=""
usage="$(basename "$0") [-h] [-l] [--no-promtail start only loki, env: NO_PROMTAIL=1] [-D encapsulate docker param] [-m alert_manager address] [-k loki data dir] [--loki-rules-dir dir] [--loki-retention duration] [--cluster-label label] [--no-syslog-hostname-instance]

  -k path/to/loki/storage  - Loki's data directory, default: inside the container.
  --loki-rules-dir dir     - The directory of the Loki alert rule files, env: LOKI_RULE_DIR, default: loki/rules/scylla.
                             Loki loads every file in it; an empty directory is no alerts. -r is the same.
  --loki-retention duration - How long Loki keeps the logs (24h, 7d, 2w; 0s is forever), env: LOKI_RETENTION, default: 24h.
  --cluster-label label    - The cluster label on the alerts Loki sends, env: CLUSTER_LABEL.
  --no-syslog-hostname-instance - Promtail's instance label is always the address the sender connects from;
                             by default, a syslog hostname that is an IP address is the instance."
if [ "$(id -u)" -ne 0 ]; then
	GROUPID=$(id -g)
	USER_PERMISSIONS="-u $UID:$GROUPID"
fi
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
        --quick-startup)
            QUICK_STARTUP=1
            ;;
		--no-promtail)
			NO_PROMTAIL=1
			;;
		--no-syslog-hostname-instance)
			NO_SYSLOG_HOSTNAME_INSTANCE=1
			;;
		--volume)
			LIMIT="1"
			VOLUME="1"
			;;
		--param)
			LIMIT="1"
			PARAM="1"
			;;
		--loki-rules-dir | --loki-retention | --cluster-label)
			LIMIT="1"
			PARAM="$arg"
			;;
		*)
			set -- "$@" "$arg"
			;;
		esac
	else
		DOCR=$(echo $arg | cut -d',' -f1)
		VALUE=$(echo $arg | cut -d',' -f2- | sed 's/#/ /g')
		NOSPACE=$(echo $arg | sed 's/ /#/g')
		if [ "$PARAM" = "--loki-rules-dir" ]; then
			LOKI_RULE_DIR=$arg
			unset PARAM
		elif [ "$PARAM" = "--loki-retention" ]; then
			LOKI_RETENTION=$arg
			unset PARAM
		elif [ "$PARAM" = "--cluster-label" ]; then
			CLUSTER_LABEL=$arg
			unset PARAM
		elif [ "$PARAM" = "1" ]; then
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
if [ "$DOCKER_PARAM" != "" ]; then
	DOCKER_PARAM_FROM_FILE="1"
fi

while getopts ':hlp:D:m:A:k:t:T:r:C:' option; do
	case "$option" in
	h)
		echo "$usage"
		exit
		;;
	p)
		LOKI_PORT=$OPTARG
		;;
	t)
		PROMTAIL_PORT=$OPTARG
		;;
	T)
		PROMTAIL_BIN_PORT=$OPTARG
		;;
	r)
		LOKI_RULE_DIR=$OPTARG
		;;
	l)
		if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
			DOCKER_PARAM="$DOCKER_PARAM --net=host"
		fi
		;;
	D)
		if [ "$DOCKER_PARAM_FROM_FILE" = "1" ]; then
			DOCKER_PARAM=""
			DOCKER_PARAM_FROM_FILE=""
		fi
		DOCKER_PARAM="$DOCKER_PARAM $OPTARG"
		;;
	C)
		LOKI_COMMANDS="$LOKI_COMMANDS $OPTARG"
		;;
	A)
		BIND_ADDRESS="$OPTARG:"
		;;
	k)
		LOKI_DIR=$(readlink -m $OPTARG)
		if [ ! -d $LOKI_DIR ]; then
			mkdir -p $LOKI_DIR
		fi
		LOKI_DIR="-v $LOKI_DIR:/tmp/loki:z"
		;;
	m)
		ALERT_MANAGER_ADDRESS=$OPTARG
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
if [ ! -d "$LOKI_RULE_DIR" ]; then
	echo "Error: the Loki rules directory $LOKI_RULE_DIR does not exist" >&2
	exit 1
fi
# docker needs an absolute path; readlink -m is not there on macOS
LOKI_RULE_DIR=$(CDPATH= cd -- "$LOKI_RULE_DIR" >/dev/null && pwd)
if [ -z $LOKI_PORT ]; then
	LOKI_PORT=3100
	LOKI_NAME=loki
else
	LOKI_NAME=loki-$LOKI_PORT
fi

if [[ $LOKI_DIR = "" ]]; then
	USER_PERMISSIONS=""
fi

docker container inspect $LOKI_NAME >/dev/null 2>&1
if [ $? -eq 0 ]; then
	printf "\nSome of the monitoring docker instances ($LOKI_NAME) exist. Make sure all containers are killed and removed. You can use kill-all.sh for that\n"
	exit 1
fi

if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
	PORT_MAPPING="-p $BIND_ADDRESS$LOKI_PORT:3100"
fi

if [ -z $ALERT_MANAGER_ADDRESS ]; then
	# Named the way start-alertmanager.sh names it, off the same ALERTMANAGER_PORT
	# out of env.sh, and after a port having been given at all rather than after its
	# value: start-alertmanager.sh -p 9093 names the container aalert-9093, not
	# aalert. It cannot see a port that was given on that script's command line
	# rather than in env.sh, so use -m for anything else.
	if [ -z "$ALERTMANAGER_PORT" ]; then
		ALERTMANAGER_NAME=aalert
	else
		ALERTMANAGER_NAME=aalert-$ALERTMANAGER_PORT
	fi
	if stack_network >/dev/null; then
		# A name keeps resolving after Docker reassigns container addresses.
		ALERT_MANAGER_ADDRESS="$ALERTMANAGER_NAME:9093"
	else
		IP=$(first_container_address $ALERTMANAGER_NAME)
		ALERT_MANAGER_ADDRESS="$IP:9093"
	fi
fi

# The Alertmanager address, the retention and, as a quoted YAML string, the
# cluster label of the alerts; awk reads them from the environment, so no
# value needs escaping.
if [ -n "$CLUSTER_LABEL" ]; then
	CLUSTER_LABEL_YAML="'${CLUSTER_LABEL//\'/\'\'}'"
fi
AM="$ALERT_MANAGER_ADDRESS" RETENTION="$LOKI_RETENTION" CLUSTER_LABEL_YAML="$CLUSTER_LABEL_YAML" awk '
	/^ *# CLUSTER_LABEL$/ {
		if (ENVIRON["CLUSTER_LABEL_YAML"] != "") { print "  external_labels:"; print "    cluster: " ENVIRON["CLUSTER_LABEL_YAML"] }
		next
	}
	/^ *retention_period:/ && ENVIRON["RETENTION"] != "" { print "  retention_period: " ENVIRON["RETENTION"]; next }
	{ sub(/ALERTMANAGER/, ENVIRON["AM"]); print }' loki/conf/loki-config.template.yaml >loki/conf/loki-config.yaml

docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["loki"]} -i $PORT_MAPPING \
	$USER_PERMISSIONS \
	-v "$LOKI_RULE_DIR":/etc/loki/rules/fake:z \
	-v $LOKI_CONF_DIR:/mnt/config:z \
	$LOKI_DIR \
	--name $LOKI_NAME docker.io/grafana/loki:$LOKI_VERSION $LOKI_COMMANDS --config.file=/mnt/config/loki-config.yaml ${DOCKER_PARAMS["loki"]}

if [ $? -ne 0 ]; then
	echo "Error: Loki container failed to start"
	echo "For more information use: docker logs $LOKI_NAME"
	exit 1
fi

# Wait till Loki is available
TRIES=0
RETRIES=25
if [ ! "$QUICK_STARTUP" = "1" ]; then
    until $(curl --output /dev/null -f --silent http://localhost:$LOKI_PORT/ready) || [ $TRIES -eq $RETRIES ]; do
    	((TRIES = TRIES + 1))
    	sleep 1
    done
fi
if [ ! "$(docker ps -q -f name=$LOKI_NAME)" ]; then
	echo "Error: Loki container failed to start"
	exit 1
fi

if [ "$NO_PROMTAIL" = "1" ]; then
	exit 0
fi

# Promtail reaches Loki over the same network, so address it by name when that
# network resolves names. The name outlives the address Loki happens to have now.
if stack_network >/dev/null; then
	LOKI_ADDRESS="$LOKI_NAME:3100"
else
	IP=$(first_container_address $LOKI_NAME)
	LOKI_ADDRESS="$IP:3100"
	if [ "$LOKI_ADDRESS" = ":3100" ]; then
		if [[ $(uname) == "Linux" ]]; then
			HOST_IP=$(hostname -I | awk '{print $1}')
		elif [[ $(uname) == "Darwin" ]]; then
			HOST_IP=$(ifconfig en0 | awk '/inet / {print $2}')
		fi
		LOKI_ADDRESS="$HOST_IP:3100"
	fi
fi

if [ -z $PROMTAIL_PORT ]; then
	PROMTAIL_PORT=9080
	PROMTAIL_NAME=promtail
else
	PROMTAIL_NAME=promtail-$PROMTAIL_PORT
fi
if [ -z $PROMTAIL_BIN_PORT ]; then
	PROMTAIL_BIN_PORT=1514
fi

docker container inspect $PROMTAIL_NAME >/dev/null 2>&1
if [ $? -eq 0 ]; then
	printf "\nSome of the monitoring docker instances ($PROMTAIL_NAME) exist. Make sure all containers are killed and removed. You can use kill-all.sh for that\n"
	exit 1
fi

if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
	PROMTAIL_PORT_MAPPING="-p $BIND_ADDRESS$PROMTAIL_PORT:9080 -p ${BIND_ADDRESS}$PROMTAIL_BIN_PORT:1514"
fi

mkdir -p $PROMTAIL_CONFIG_DIR
HOSTNAME_INSTANCE=""
if [ "$NO_SYSLOG_HOSTNAME_INSTANCE" = "1" ]; then
	HOSTNAME_INSTANCE="/syslog-hostname-instance begin/,/syslog-hostname-instance end/d"
fi
sed -e "s/LOKI_IP/$LOKI_ADDRESS/" -e "$HOSTNAME_INSTANCE" loki/promtail/promtail_config.template.yml >$PROMTAIL_CONFIG_DIR/config.yml

docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["promtail"]} -i $PROMTAIL_PORT_MAPPING \
	-v $PROMTAIL_CONFIG_DIR:/etc/promtail/conf:ro,z \
	--name $PROMTAIL_NAME docker.io/grafana/promtail:$PROMTAIL_VERSION --config.file=/etc/promtail/conf/config.yml ${DOCKER_PARAMS["promtail"]}

if [ $? -ne 0 ]; then
	echo "Error: Promtail container failed to start"
	echo "For more information use: docker logs $PROMTAIL_NAME"
	exit 1
fi

# Wait till Loki is available
RETRIES=25
TRIES=0
if [ ! "$QUICK_STARTUP" = "1" ]; then
    until $(curl --output /dev/null -f --silent http://localhost:$PROMTAIL_PORT/ready) || [ $TRIES -eq $RETRIES ]; do
    	((TRIES = TRIES + 1))
    	sleep 1
    done
fi

if [ ! "$(docker ps -q -f name=$PROMTAIL_NAME)" ]; then
	echo "Error: Promtail container failed to start"
	exit 1
fi
