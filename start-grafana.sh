#!/usr/bin/env bash
# start-all.sh -a exports the password; it wins over env.sh, as -a always did
INHERITED_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-}"
: "${CURRENT_VERSION:=master}"
: "${GRAFANA_RENDERER_TOKEN:=}"
: "${GRAFANA_RENDERER_TOKEN_FILE:=}"
if [ -f CURRENT_VERSION.sh ]; then
	CURRENT_VERSION=$(cat CURRENT_VERSION.sh)
fi
LOCAL=""
if [ -z "$GRAFANA_ADMIN_PASSWORD" ]; then
	GRAFANA_ADMIN_PASSWORD="admin"
fi
if [ -z "$GRAFANA_AUTH" ]; then
	GRAFANA_AUTH=false
fi
if [ -z "$GRAFANA_AUTH_ANONYMOUS" ]; then
	GRAFANA_AUTH_ANONYMOUS=true
fi
EXTERNAL_VOLUME=""
BIND_ADDRESS=""
if [ -z "$ANONYMOUS_ROLE" ]; then
	ANONYMOUS_ROLE="Admin"
fi
SPECIFIC_SOLUTION=""
LDAP_FILE=""

DATA_SOURCES=""
LIMITS=""
VOLUMES=""
PARAMS=""
DEFAULT_THEME="light"
. versions.sh
. network-lib.sh
. UA.sh
if [ -f env.sh ]; then
	. env.sh
fi
if [ -n "$INHERITED_ADMIN_PASSWORD" ]; then
	GRAFANA_ADMIN_PASSWORD="$INHERITED_ADMIN_PASSWORD"
fi
# it may be set in the start-all.sh form, "-a <password>"
GRAFANA_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD#-a }"
if [ -z "$GRAFANA_RENDERER_TOKEN_FILE" ] && [ ! -z "$GRAFANA_RENDERER_TOKEN_TO_FILE" ]; then
	GRAFANA_RENDERER_TOKEN_FILE="$GRAFANA_RENDERER_TOKEN_TO_FILE"
fi
DOCKER_PARAM=""

BRANCH_VERSION=$CURRENT_VERSION
if [ -z ${DEFAULT_VERSION[$CURRENT_VERSION]} ]; then
	BRANCH_VERSION=$(echo $CURRENT_VERSION | cut -d'.' -f1,2)
fi

MANAGER_VERSION=${MANAGER_DEFAULT_VERSION[$BRANCH_VERSION]}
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
		--alternator)
			RUN_ALTERNATOR="1"
			;;
		--volume)
			LIMIT="1"
			VOLUME="1"
			;;
		--param)
			LIMIT="1"
			PARAM="1"
			;;
		--scrap)
			PARAM="scrap"
			LIMIT="1"
			;;
		--grafana-render-token)
			PARAM="grafana-render-token"
			LIMIT="1"
			;;
		--grafana-render-token-to-file)
			PARAM="grafana-render-token-to-file"
			LIMIT="1"
			;;
		--auth)
			GRAFANA_AUTH=true
			;;
		--no-manager)
			NO_MANAGER_CMD="--no-manager"
			;;
		--disable-anonymous)
			GRAFANA_AUTH_ANONYMOUS=false
			;;
		--allow-embedding)
			GRAFANA_ALLOW_EMBEDDING=true
			GRAFANA_COOKIE_SECURE=true
			GRAFANA_COOKIE_SAMESITE=none
			;;
		--disable-embedding)
			GRAFANA_ALLOW_EMBEDDING=false
			GRAFANA_COOKIE_SECURE=false
			GRAFANA_COOKIE_SAMESITE=lax
			;;
        --vector-store)
            VECTOR_SEARCH="--vector-search"
            ;;
        --vector-search)
            VECTOR_SEARCH="--vector-search"
            ;;
        --clear)
            GRAFANA_DASHBOARD_COMMAND="$GRAFANA_DASHBOARD_COMMAND --clear"
            ;;
        --support-dashboard)
            SUPPORT_DASHBOARD="1"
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
		elif [ "$PARAM" = "scrap" ]; then
			SCRAP_INTERVAL="-S $NOSPACE"
			unset PARAM
		elif [ "$PARAM" = "grafana-render-token" ]; then
			GRAFANA_RENDERER_TOKEN="$VALUE"
			unset PARAM
		elif [ "$PARAM" = "grafana-render-token-to-file" ]; then
			GRAFANA_RENDERER_TOKEN_FILE="$VALUE"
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
usage="$(basename "$0") [-h] [-v comma separated versions ] [--no-manager no Scylla Manager dashboards] [-g grafana port ] [-G path to external dir] [-n grafana container name ] [-p ip:port address of prometheus ] [-j additional dashboard to load to Grafana, multiple params are supported] [-c grafana environment variable, multiple params are supported] [-x http_proxy_host:port] [-m alert_manager address] [-a admin password] [ -M scylla-manager version ] [-D encapsulate docker param] [-Q Grafana anonymous role (Admin/Editor/Viewer)] [--allow-embedding] [--disable-embedding] [-S start with a system specific dashboard set] [-P ldap_config_file] [--grafana-render-token token] [--grafana-render-token-to-file path] -- loads the prometheus datasource and the Scylla dashboards into an existing grafana installation"
if [ "$DOCKER_PARAM" != "" ]; then
	DOCKER_PARAM_FROM_FILE="1"
fi
while getopts ':hlEg:n:p:v:a:x:c:j:m:G:M:D:A:S:P:L:Q:s:' option; do
	case "$option" in
	h)
		echo "$usage"
		exit
		;;
	v)
		VERSIONS=$OPTARG
		;;
	M)
		MANAGER_VERSION=$OPTARG
		;;
	g)
		GRAFANA_PORT=$OPTARG
		;;
	G)
		EXTERNAL_VOLUME="-v "$(readlink -m $OPTARG)":/var/lib/grafana"
		if [ ! -d $OPTARG ]; then
			echo "Creating grafana external directory $OPTARG"
			mkdir -p $OPTARG
		fi
		;;
	n)
		GRAFANA_NAME=$OPTARG
		;;
	p)
		DATA_SOURCES="$DATA_SOURCES -p $OPTARG"
		;;
	m)
		DATA_SOURCES="$DATA_SOURCES -m $OPTARG"
		;;
	L)
		DATA_SOURCES="$DATA_SOURCES -L $OPTARG"
		;;
	l)
		if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
			DOCKER_PARAM="$DOCKER_PARAM --net=host"
		fi
		;;
	P)
		LDAP_FILE="$OPTARG"
		GRAFANA_ENV_ARRAY+=("GF_AUTH_LDAP_ENABLED=true" "GF_AUTH_LDAP_CONFIG_FILE=/etc/grafana/ldap.toml" "GF_AUTH_LDAP_ALLOW_SIGN_UP=true")
		LDAP_FILE="-v "$(readlink -m $OPTARG)":/etc/grafana/ldap.toml"
		GRAFANA_AUTH=true
		GRAFANA_AUTH_ANONYMOUS=false
		;;
	D)
		if [ "$DOCKER_PARAM_FROM_FILE" = "1" ]; then
			DOCKER_PARAM=""
			DOCKER_PARAM_FROM_FILE=""
		fi
		DOCKER_PARAM="$DOCKER_PARAM $OPTARG"
		;;
	Q)
		ANONYMOUS_ROLE=$OPTARG
		;;
	a)
		GRAFANA_ADMIN_PASSWORD=$OPTARG
		;;
	x)
		HTTP_PROXY="$OPTARG"
		;;
	c)
		GRAFANA_ENV_ARRAY+=("$OPTARG")
		;;
	j)
		GRAFANA_DASHBOARD_ARRAY+=("$OPTARG")
		;;
	A)
		BIND_ADDRESS="$OPTARG:"
		;;
	S)
		SPECIFIC_SOLUTION="-S $OPTARG"
		;;
	s)
		STACK="/stack/$OPTARG"
		STACK_CMD="-s $OPTARG"
		;;
	E)
		RUN_RENDERER="-E"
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
if [ "$SUPPORT_DASHBOARD" = "1" ]; then
    GRAFANA_DASHBOARD_COMMAND="$GRAFANA_DASHBOARD_COMMAND --support-dashboard"
    GRAFANA_AUTH=true
    QUICK_STARTUP=""
fi
if [ -z $GRAFANA_PORT ]; then
	GRAFANA_PORT=3000
	if [ -z $GRAFANA_NAME ]; then
		GRAFANA_NAME=agraf
	fi
fi
if [ -z $ANALYTICS_REPORTING_ENABLED ]; then
	ANALYTICS_REPORTING_ENABLED="false"
fi
if [ -z $ANALYTICS_CHECK_FOR_UPDATES ]; then
	ANALYTICS_CHECK_FOR_UPDATES="false"
fi
if [ -z $ANALYTICS_CHECK_FOR_PLUGIN_UPDATES ]; then
	ANALYTICS_CHECK_FOR_PLUGIN_UPDATES="false"
fi
if [ -z $SECURITY_ANGULAR_SUPPORT_ENABLED ]; then
	SECURITY_ANGULAR_SUPPORT_ENABLED="false"
fi
if [ -z $SERVER_ENABLE_GZIP ]; then
	SERVER_ENABLE_GZIP="true"
fi
if [ -z "$GRAFANA_ALLOW_EMBEDDING" ] && [ ! -z "$GF_SECURITY_ALLOW_EMBEDDING" ]; then
	GRAFANA_ALLOW_EMBEDDING="$GF_SECURITY_ALLOW_EMBEDDING"
fi
if [ -z "$GRAFANA_COOKIE_SECURE" ] && [ ! -z "$GF_SECURITY_COOKIE_SECURE" ]; then
	GRAFANA_COOKIE_SECURE="$GF_SECURITY_COOKIE_SECURE"
fi
if [ -z "$GRAFANA_COOKIE_SAMESITE" ] && [ ! -z "$GF_SECURITY_COOKIE_SAMESITE" ]; then
	GRAFANA_COOKIE_SAMESITE="$GF_SECURITY_COOKIE_SAMESITE"
fi
if [ -z "$GRAFANA_ALLOW_EMBEDDING" ]; then
	GRAFANA_ALLOW_EMBEDDING="false"
fi
if [ "$GRAFANA_ALLOW_EMBEDDING" = "true" ]; then
	if [ -z "$GRAFANA_COOKIE_SECURE" ]; then
		GRAFANA_COOKIE_SECURE="true"
	fi
	if [ -z "$GRAFANA_COOKIE_SAMESITE" ]; then
		GRAFANA_COOKIE_SAMESITE="none"
	fi
else
	if [ -z "$GRAFANA_COOKIE_SECURE" ]; then
		GRAFANA_COOKIE_SECURE="false"
	fi
	if [ -z "$GRAFANA_COOKIE_SAMESITE" ]; then
		GRAFANA_COOKIE_SAMESITE="lax"
	fi
fi

VERSION=$(echo $VERSIONS | cut -d',' -f1)
if [ "$VERSION" = "" ]; then
	echo "Scylla-version was not not found, add the -v command-line with a specific version (i.e. -v 2021.1)"
	exit 1
fi

if [ "$VERSION" = "latest" ]; then
	if [ -z "$BRANCH_VERSION" ] || [ "$BRANCH_VERSION" = "master" ]; then
		echo "Default versions (-v latest) is not supported on the master branch, use specific version instead"
		exit 1
	fi
	VERSION=${DEFAULT_VERSION[$BRANCH_VERSION]}
	echo "The use of -v latest is deprecated. Use a specific version instead."
fi
if [ -z $GRAFANA_NAME ]; then
	GRAFANA_NAME=agraf-$GRAFANA_PORT
fi

docker container inspect $GRAFANA_NAME >/dev/null 2>&1
if [ $? -eq 0 ]; then
	printf "\nSome of the monitoring docker instances ($GRAFANA_NAME) exist. Make sure all containers are killed and removed. You can use kill-all.sh for that\n"
	exit 1
fi

group_args=()
is_podman="$(docker --help | grep -o podman)"
if [ ! -z "$is_podman" ]; then
	group_args+=(--userns=keep-id)
fi
if [ "$(id -u)" -ne 0 ]; then
	GROUPID=$(id -g)
	USER_PERMISSIONS="-u $UID:$GROUPID"
fi

proxy_args=()
if [[ -n "$HTTP_PROXY" ]]; then
	proxy_args=(-e http_proxy="$HTTP_PROXY")
fi
if [[ ! -v GRAFANA_ENV_COMMAND ]]; then
    GRAFANA_ENV_COMMAND=()
fi

for val in "${GRAFANA_ENV_ARRAY[@]}"; do
	GRAFANA_ENV_COMMAND+=(-e "$val")
	if [[ $val == GF_USERS_DEFAULT_THEME=* ]]; then
		DEFAULT_THEME=""
	fi
done
# Every GF_* variable env.sh, or the environment, sets goes to Grafana, for
# example GF_PLUGINS_PREINSTALL_DISABLED=true, in place of this script's
# default for it. A -c value, or an -e/--env in -D or --limit grafana, that
# sets the same variable wins, as with compose. Each one goes by name, from
# the environment docker runs in, so a secret stays off the command line;
# the admin password goes by name below.
# env_set walks the arguments one by one, as docker reads them; case patterns
# only, so it works with any bash, on Linux and macOS.
env_set() {
	local name="$1" prev="" w
	# -D and --limit values are split into words, as on the docker run line
	# shellcheck disable=SC2086
	for w in "${GRAFANA_ENV_COMMAND[@]}" $DOCKER_PARAM ${DOCKER_LIMITS["grafana"]}; do
		case "$prev" in
		# -e, alone or last in a group of short options (-te), or --env
		-e | -[!-]*e | --env)
			case "$w" in
			"$name" | "$name"=*) return 0 ;;
			esac
			;;
		esac
		case "$w" in
		-e"$name" | -e"$name"=* | -e="$name" | -e="$name"=* | \
			-[!-]*e"$name" | -[!-]*e"$name"=* | -[!-]*e="$name" | -[!-]*e="$name"=* | \
			--env="$name" | --env="$name"=*)
			return 0
			;;
		esac
		prev="$w"
	done
	return 1
}
GF_FROM_ENV=()
for __gf in $(compgen -v GF_); do
	# exported in any case, for a name-only -e NAME in -D
	export "${__gf?}"
	case "$__gf" in
	# read above, where --allow-embedding and --disable-embedding win
	GF_SECURITY_ADMIN_PASSWORD | GF_SECURITY_ALLOW_EMBEDDING | GF_SECURITY_COOKIE_SECURE | GF_SECURITY_COOKIE_SAMESITE) ;;
	*) env_set "$__gf" || GF_FROM_ENV+=(-e "$__gf") ;;
	esac
done
GRAFANA_ENV_COMMAND=("${GF_FROM_ENV[@]}" "${GRAFANA_ENV_COMMAND[@]}")
# Prints the value Grafana gets for a variable: the last one on the docker run
# line, where the -D and --limit grafana values come before the -c ones, else
# env.sh's, or the environment's, when it goes to Grafana by name. It reads
# the same -e and --env forms as env_set.
grafana_env_value() {
	local name="$1" value="" prev="" w e
	# shellcheck disable=SC2086
	for w in $DOCKER_PARAM ${DOCKER_LIMITS["grafana"]} "${GRAFANA_ENV_COMMAND[@]}"; do
		# both forms are tried for every word, as in env_set: a whole
		# -eNAME=true ends in e too, and takes no value after it
		e=""
		case "$w" in
		--env=*) e="${w#--env=}" ;;
		-e?* | -[!-]*e?*)
			e="${w#-*e}"
			e="${e#=}"
			;;
		esac
		case "$prev" in
		-e | -[!-]*e | --env)
			case "$w" in
			"$name" | "$name"=*) e="$w" ;;
			esac
			;;
		esac
		case "$e" in
		"$name") value="${!name}" ;;
		"$name"=*) value="${e#*=}" ;;
		esac
		prev="$w"
	done
	echo "$value"
}
# this script's defaults, for what nothing above sets
if [[ $DEFAULT_THEME != "" ]] && ! env_set GF_USERS_DEFAULT_THEME; then
	GRAFANA_ENV_COMMAND+=(-e "GF_USERS_DEFAULT_THEME=$DEFAULT_THEME")
fi
FEATURE_TOGGLES=(-e "GF_FEATURE_TOGGLES_ENABLE=dashboardSectionVariables")
if env_set GF_FEATURE_TOGGLES_ENABLE; then
	FEATURE_TOGGLES=()
fi

for val in "${GRAFANA_DASHBOARD_ARRAY[@]}"; do
	GRAFANA_DASHBOARD_COMMAND="$GRAFANA_DASHBOARD_COMMAND -j $val"
done
./generate-dashboards.sh $VECTOR_SEARCH -t $SPECIFIC_SOLUTION -v $VERSIONS -M $MANAGER_VERSION $NO_MANAGER_CMD $STACK_CMD $GRAFANA_DASHBOARD_COMMAND
./grafana-datasource.sh $DATA_SOURCES $STACK_CMD $SCRAP_INTERVAL

if [[ ! $DOCKER_PARAM =~ (^|[[:space:]])--(net|network)(=|[[:space:]]+)(name=)?host($|[[:space:]]|,) ]]; then
	PORT_MAPPING="-p $BIND_ADDRESS$GRAFANA_PORT:3000"
fi

if [[ "$HOME_DASHBOARD" = "" ]]; then
	if [ "$RUN_ALTERNATOR" = "1" ]; then
		HOME_DASHBOARD="/var/lib/grafana/dashboards/ver_$VERSION/alternator.$VERSION.json"
	else
		HOME_DASHBOARD="/var/lib/grafana/dashboards/ver_$VERSION/scylla-overview.$VERSION.json"
	fi
fi

if [[ -z "${DOCKER_HOST}" ]]; then
	if [ ! -z "$is_podman" ]; then
		if [[ $(uname) == "Linux" ]]; then
			DOCKER_HOST=$(hostname -I | awk '{print $1}')
		elif [[ $(uname) == "Darwin" ]]; then
			DOCKER_HOST=$(ifconfig bridge0 | awk '/inet / {print $2}')
		fi
	else
		if [[ $(uname) == "Linux" ]]; then
			DOCKER_HOST=$(ip -4 addr show docker0 | grep -Po 'inet \K[\d.]+')
		elif [[ $(uname) == "Darwin" ]]; then
			DOCKER_HOST=$(ifconfig bridge0 | awk '/inet / {print $2}')
		fi
	fi
fi

if [ ! -z "$RUN_RENDERER" ] || [ ! -z "$GRAFANA_RENDERER_TOKEN_FILE" ]; then
	if [ "$GRAFANA_RENDERER_TOKEN" = "" ]; then
		GRAFANA_RENDERER_TOKEN="$(openssl rand -hex 16)"
	fi
fi

if [ ! -z "$GRAFANA_RENDERER_TOKEN_FILE" ]; then
	mkdir -p "$(dirname "$GRAFANA_RENDERER_TOKEN_FILE")"
	if ! (umask 077 && printf '%s\n' "$GRAFANA_RENDERER_TOKEN" > "$GRAFANA_RENDERER_TOKEN_FILE"); then
		echo "Failed to write Grafana renderer token to $GRAFANA_RENDERER_TOKEN_FILE"
		exit 1
	fi
fi

if [ ! -z $RUN_RENDERER ]; then
	# Determine the address to use for communication
	if stack_network >/dev/null; then
		# Using custom network - use container names and internal port for communication
		RENDERER_ADDRESS="agrafrender"
		GRAFANA_ADDRESS="$GRAFANA_NAME"
		GRAFANA_CALLBACK_PORT="3000"  # Container internal port
	else
		# Using host network or default bridge - use IP addresses
		if [ ! -z "$is_podman" ]; then
			HOST_ADDRESS=$(hostname -I | awk '{print $1}')
		else
			HOST_ADDRESS=$(ip -4 addr show docker0 | grep -Po 'inet \K[\d.]+')
		fi
		RENDERER_ADDRESS="$HOST_ADDRESS"
		GRAFANA_ADDRESS="$HOST_ADDRESS"
		GRAFANA_CALLBACK_PORT="$GRAFANA_PORT"  # External/mapped port
	fi

	./start-grafana-renderer.sh $LIMITS $VOLUMES $PARAMS -D "$DOCKER_PARAM" ${BIND_ADDRESS:+-A ${BIND_ADDRESS%:}} -T "$GRAFANA_RENDERER_TOKEN"
	RENDERER_STATUS=$?

	if [ $RENDERER_STATUS -ne 0 ]; then
		# Pointing Grafana at a renderer that is not running turns every render
		# into a failure at use time, with nothing said at startup. Come up
		# without rendering instead, and say so.
		echo "Error: the Grafana renderer failed to start, starting Grafana without rendering support"
	else
		# The callback carries the path of the root URL only when Grafana serves
		# from it; see grafana_callback_path.
		SERVER_ROOT_PATH=$(grafana_callback_path "$(grafana_env_value GF_SERVER_ROOT_URL)" "$(grafana_env_value GF_SERVER_SERVE_FROM_SUB_PATH)")

		GRAFANA_ENV_COMMAND+=(-e GF_RENDERING_SERVER_URL=http://$RENDERER_ADDRESS:8081/render -e GF_RENDERING_CALLBACK_URL=http://$GRAFANA_ADDRESS:$GRAFANA_CALLBACK_PORT$SERVER_ROOT_PATH/ -e "GF_RENDERING_RENDERER_TOKEN=$GRAFANA_RENDERER_TOKEN" )
	fi
fi

if [ -z $STACK ]; then
	STACK=""
fi

# The password reaches docker and curl through the environment and stdin,
# out of the process list.
export GF_SECURITY_ADMIN_PASSWORD="$GRAFANA_ADMIN_PASSWORD"
curl_admin_auth() {
	local p=${GRAFANA_ADMIN_PASSWORD//\\/\\\\}
	printf 'user = "admin:%s"\n' "${p//\"/\\\"}"
}

docker run -d $DOCKER_PARAM ${DOCKER_LIMITS["grafana"]} -i $USER_PERMISSIONS $PORT_MAPPING \
	-e "GF_AUTH_BASIC_ENABLED=$GRAFANA_AUTH" \
	-e "GF_AUTH_ANONYMOUS_ENABLED=$GRAFANA_AUTH_ANONYMOUS" \
	-e "GF_AUTH_ANONYMOUS_ORG_ROLE=$ANONYMOUS_ROLE" \
	-e "GF_PANELS_DISABLE_SANITIZE_HTML=true" \
        -e "GF_RENDERING_DEFAULT_WIDTH=1920" \
        -e "GF_RENDERING_DEFAULT_HEIGHT=1080" \
	$LDAP_FILE \
	"${group_args[@]}" \
	-v $PWD/grafana/build:/var/lib/grafana/dashboards:z \
	-v $PWD/grafana/plugins:/var/lib/grafana/plugins:z \
	-v $PWD/grafana$STACK/provisioning:/var/lib/grafana/provisioning:z $EXTERNAL_VOLUME \
	-e "GF_PATHS_PROVISIONING=/var/lib/grafana/provisioning" \
	-e GF_SECURITY_ADMIN_PASSWORD \
	-e "GF_ANALYTICS_GOOGLE_ANALYTICS_UA_ID=$UA_ANALTYICS" \
	-e "GF_ANALYTICS_REPORTING_ENABLED=$ANALYTICS_REPORTING_ENABLED" \
	-e "GF_ANALYTICS_CHECK_FOR_UPDATES=$ANALYTICS_CHECK_FOR_UPDATES" \
	-e "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=$ANALYTICS_CHECK_FOR_PLUGIN_UPDATES" \
	-e "GF_SECURITY_ANGULAR_SUPPORT_ENABLED=$SECURITY_ANGULAR_SUPPORT_ENABLED" \
	-e "GF_DATABASE_WAL=true" \
	-e GF_AUTH_ANONYMOUS_ORG_NAME="Main Org." \
	-e "GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS=scylladb-scylla-datasource" \
	-e "GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=$HOME_DASHBOARD" \
	-e "GF_PROVISIONING_PERMITTED_PROVISIONED_PATHS=/var/lib/grafana/dashboards/" \
	-e "GF_SERVER_ENABLE_GZIP=$SERVER_ENABLE_GZIP" \
	-e "GF_SECURITY_ALLOW_EMBEDDING=$GRAFANA_ALLOW_EMBEDDING" \
	-e "GF_SECURITY_COOKIE_SECURE=$GRAFANA_COOKIE_SECURE" \
	-e "GF_SECURITY_COOKIE_SAMESITE=$GRAFANA_COOKIE_SAMESITE" \
	-e "GF_SECURITY_DISABLE_GRAVATAR=true" \
	-e "GF_AUTH_ANONYMOUS_HIDE_VERSION=true" \
	-e "GF_SNAPSHOTS_EXTERNAL_ENABLED=false" \
	"${GRAFANA_ENV_COMMAND[@]}" \
	"${FEATURE_TOGGLES[@]}" \
	"${proxy_args[@]}" \
	--name $GRAFANA_NAME docker.io/grafana/grafana:$GRAFANA_VERSION ${DOCKER_PARAMS["grafana"]}

if [ $? -ne 0 ]; then
	echo "Error: Grafana container failed to start"
	echo "For more information use: docker logs $GRAFANA_NAME"
	exit 1
fi

# Wait till Grafana API is available
printf "Wait for Grafana container to start."
RETRIES=60
TRIES=0
if [ ! "$QUICK_STARTUP" = "1" ]; then
    until $(curl --output /dev/null -f --silent http://localhost:$GRAFANA_PORT/api/health) || [ $TRIES -eq $RETRIES ]; do
    	printf '.'
    	((TRIES = TRIES + 1))
    	sleep 1
    done
fi
echo
if [ ! "$(docker ps -q -f name=$GRAFANA_NAME)" ]; then
	echo "Error: Grafana container failed to start"
	echo "For more information use: docker logs $GRAFANA_NAME"
	exit 1
fi
if [ -z "$BIND_ADDRESS" ]; then
	BIND_ADDRESS="localhost:"
fi

if [ ! -z "$SUPPORT_DASHBOARD" ]; then
    FOLDER_ID=`curl -s -K - "http://$BIND_ADDRESS$GRAFANA_PORT"'/api/search?/query=support&type=dash-folder' <<<"$(curl_admin_auth)" | jq . |& grep '"uid"'|cut -d'"' -f4`
    curl -s -K - -X POST -H "Content-Type: application/json" -d '{"items": [{ "role": "Editor", "permission": 2 }]}' "http://$BIND_ADDRESS$GRAFANA_PORT/api/folders/$FOLDER_ID/permissions" <<<"$(curl_admin_auth)" >& /dev/null
fi
printf "Start completed successfully, check http://$BIND_ADDRESS$GRAFANA_PORT\n"
