#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'USAGE'
Usage: run-container.sh NAME IMAGE [FLAVOR] [--port PORT[/tcp|/udp]] [--expose internal|ports|floating]
                        [--env-file FILE] [-- COMMAND ARG ...]
Set TOKEN to a tenant's Cloud API bearer token.
CONTAINER_API defaults to http://127.0.0.1:8091/addon/containers.
Without FLAVOR the script selects the image's recommended flavor.
--port can be repeated. --env-file takes a JSON object of string values.
USAGE
}

die() { printf '%s\n' "$*" >&2; exit 1; }
if [[ ${1:-} == -h || ${1:-} == --help ]]; then usage; exit 0; fi
if (( $# < 2 )); then usage >&2; exit 2; fi
: "${TOKEN:?A tenant Cloud API token is required}"

catalog_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../containers" && pwd)"
api="${CONTAINER_API:-http://127.0.0.1:8091/addon/containers}"
api="${api%/}"
wait_seconds="${CONTAINER_WAIT_SECONDS:-2400}"
[[ $wait_seconds =~ ^[1-9][0-9]{0,5}$ ]] || die "CONTAINER_WAIT_SECONDS must be a positive integer."
name=$1 image=$2 flavor="" expose=internal port_specs=() env_json='{}'
shift 2
[[ $name =~ ^[a-z][a-z0-9-]{0,30}$ ]] || die "Invalid container name."
if [[ ${1:-} && $1 != -* ]]; then flavor=$1; shift; fi

while (( $# )); do
    case "$1" in
        --port) port_specs+=("${2:?--port requires PORT[/tcp|/udp]}"); shift 2 ;;
        --expose) expose="${2:?--expose requires a mode}"; shift 2 ;;
        --env-file)
            env_json=$(jq -ce '
              if type == "object" and all(.[]; type == "string")
              then . else error("expected a JSON object of strings") end
            ' "${2:?--env-file requires a path}")
            shift 2 ;;
        --) shift; break ;;
        *) die "Unknown option: $1" ;;
    esac
done

recommended=$(jq -er --arg image "$image" '
  first(.[] | select(.image == $image) | .recommended_flavor) // error("image is outside the catalog")
' "$catalog_dir/container-images.json")
flavor="${flavor:-$recommended}"
jq -e --arg flavor "$flavor" 'any(.[]; .name == $flavor)' "$catalog_dir/container-flavors.json" >/dev/null \
    || die "Unknown container flavor: $flavor"

ports=$(jq -cen --args '
  $ARGS.positional | map(
    split("/") as $p
    | if ($p[0] | test("^[0-9]{1,5}$")) and ($p | length) <= 2
      then {port: ($p[0] | tonumber), protocol: ($p[1] // "tcp")}
      else error("invalid port; expected PORT[/tcp|/udp]") end
    | if .port >= 1 and .port <= 65535 and (.protocol == "tcp" or .protocol == "udp")
      then . else error("invalid port number or protocol") end
  )
' -- "${port_specs[@]}")
command_json=$(jq -cn --args '$ARGS.positional' -- "$@")
payload=$(printf '%s' "$env_json" | jq -c --arg name "$name" --arg image "$image" --arg flavor "$flavor" --arg expose "$expose" \
    --argjson ports "$ports" --argjson command "$command_json" '
  {$name,$image,$flavor,$expose,$ports,env:.,$command}
')

request() {
    curl --silent --show-error --fail-with-body --connect-timeout 10 --max-time 130 \
        --header @<(printf 'Authorization: Bearer %s\n' "$TOKEN") \
        --header 'Content-Type: application/json' "$@"
}

accepted=$(printf '%s' "$payload" | request --data-binary @- "$api") || die "$accepted"
job=$(jq -er '.job | select(test("^container-create-[a-zA-Z0-9-]+$"))' <<< "$accepted")
printf 'Container job %s\n' "$job" >&2
deadline=$((SECONDS + wait_seconds))
while (( SECONDS < deadline )); do
    result=$(request "$api/jobs/$job") || die "$result"
    case "$(jq -r '.state' <<< "$result")" in
        finished)
            request "$api/$name?state=true" |
                jq '{name,image,flavor,cpus,mem_mb,host,address,status,state,ports}'
            exit ;;
        queued|started) sleep 3 ;;
        *) jq '{state,error,log}' <<< "$result" >&2; exit 1 ;;
    esac
done
die "Timed out waiting for $job. The job may still be running."
