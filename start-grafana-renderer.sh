#!/usr/bin/env bash

. versions.sh
if [ -f env.sh ]; then
	. env.sh
fi

VERSION="$GRAFANA_RENDERER_VERSION"
DOCKER_PARAM=""
GRAFANA_NAME="agrafrender"
BIND_ADDRESS=""
GRAFANA_RENDPORT="8081"

usage="$(basename "$0") [-h] [-D encapsulate docker param] [-A bind-to-ip-address] -- Start the grafana render container"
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
while getopts ':hlg:D:T:A:' option; do
	case "$option" in
	h)
		echo "$usage"
		exit
		;;
	l)
		DOCKER_PARAM="$DOCKER_PARAM --net=host"
		;;
	D)
		DOCKER_PARAM="$DOCKER_PARAM $OPTARG"
		;;
	T)
		GRAFANA_RENDERER_TOKEN="$OPTARG"
		;;
	A)
		BIND_ADDRESS="$OPTARG:"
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

if [ "$(id -u)" -ne 0 ]; then
	GROUPID=$(id -g)
	USER_PERMISSIONS="-u $UID:$GROUPID"
fi

if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
	PORT_MAPPING="-p $BIND_ADDRESS$GRAFANA_RENDPORT:8081"
fi

# The renderer is handed the token Grafana is about to be given, so it has to be
# the one this run started: a renderer left from an earlier run holds that run's
# token and would reject every render. Replace it. --rm used to clear the exited
# ones, before it had to go so that --auto-restart could work.
if docker container inspect $GRAFANA_NAME >/dev/null 2>&1; then
	echo "Replacing the existing Grafana renderer ($GRAFANA_NAME)"
	if ! docker rm -f -v $GRAFANA_NAME >/dev/null 2>&1; then
		printf "\nFailed to remove the existing $GRAFANA_NAME container, remove it and try again, or use kill-all.sh\n"
		exit 1
	fi
fi

docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["grafanarender"]} $PORT_MAPPING \
	-e "AUTH_TOKEN=$GRAFANA_RENDERER_TOKEN" \
	--name $GRAFANA_NAME docker.io/grafana/grafana-image-renderer:$VERSION server \
	${DOCKER_PARAMS["grafanarender"]}
