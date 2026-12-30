#!/usr/bin/env bash
usage="$(basename "$0") [-h] [-p ip:port address of prometheus ] [-m alert_manager address] [-L loki address] [--compose] -- Generate grafana's datasource file"

if [ "$1" = "" ]; then
	echo "$usage"
	exit
fi
BASE_DIR="grafana/provisioning/datasources"
if [ "$1" = "--compose" ]; then
	DB_ADDRESS="aprom:9090"
	ALERT_MANAGER_ADDRESS="aalert:9093"
	LOKI_ADDRESS="loki:3100"
else
	while getopts ':hlEg:n:p:v:a:x:c:j:m:G:M:D:A:S:P:L:Q:s:' option; do
		case "$option" in
		h)
			echo "$usage"
			exit
			;;
		p)
			DB_ADDRESS=$OPTARG
			;;
		m)
			AM_ADDRESS="-m $OPTARG"
			ALERT_MANAGER_ADDRESS=$OPTARG
			;;
		L)
			LOKI_ADDRESS=$OPTARG
			;;
		s)
			BASE_DIR="grafana/stack/$OPTARG/provisioning/datasources"
			;;
		S)
			SCRAP_INTERVAL="$OPTARG"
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
fi
mkdir -p $BASE_DIR
rm -f $BASE_DIR/datasource.yaml
sed "s/DB_ADDRESS/$DB_ADDRESS/" grafana/datasource.yml | sed "s/AM_ADDRESS/$ALERT_MANAGER_ADDRESS/" >$BASE_DIR/datasource.yaml
if [ -z "$LOKI_ADDRESS" ]; then
	rm -f $BASE_DIR/datasource.loki.yaml
else
	sed "s/LOKI_ADDRESS/$LOKI_ADDRESS/" grafana/datasource.loki.yml >$BASE_DIR/datasource.loki.yaml
fi
SCYLLA_DATASOURCE=$BASE_DIR/datasource.scylla.yml
if [ -z "$SCYLLA_USER" ] || [ -z "$SCYLLA_PSSWD" ]; then
	# without a user and password, an existing file stays as it is
	[ -f "$SCYLLA_DATASOURCE" ] || cp grafana/datasource.scylla.yml "$SCYLLA_DATASOURCE"
else
	# a user and password replace the file
	# YAML single-quoted strings, with ' doubled, take any value as is. The
	# replacements are quoted so a & in them stays literal.
	user="'${SCYLLA_USER//\'/\'\'}'"
	psswd="'${SCYLLA_PSSWD//\'/\'\'}'"
	datasource=$(<grafana/datasource.psswd.scylla.yml)
	datasource=${datasource//"'SCYLLA_USER'"/"$user"}
	datasource=${datasource//"'SCYLLA_PSSWD'"/"$psswd"}
	rm -f "$SCYLLA_DATASOURCE"
	(umask 077 && printf '%s\n' "$datasource" >"$SCYLLA_DATASOURCE")
fi

if [[ "$SCRAP_INTERVAL" != "" ]]; then
	sed -i "s/    timeInterval: *'[[:digit:]]*.*/    timeInterval: '${SCRAP_INTERVAL}s'/g" $BASE_DIR/datasource.yaml
fi
