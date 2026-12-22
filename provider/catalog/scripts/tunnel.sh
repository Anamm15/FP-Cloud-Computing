#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: tunnel.sh open VM [PORT [HOURS]]
       tunnel.sh list
       tunnel.sh close ID

Set TOKEN to a consumer's Cloud API bearer token.
VDC_API defaults to http://127.0.0.1:36100.
Open publishes an HTTP port (default 80) for 1 hour by default.
HELP
}

die() { printf '%s\n' "$*" >&2; exit 1; }
bad_usage() { usage >&2; exit 2; }

if [[ ${1:-} == --help || ${1:-} == -h ]]; then usage; exit 0; fi
api=${VDC_API:-http://127.0.0.1:36100}
api=${api%/}

request() {
    : "${TOKEN:?A consumer Cloud API token is required}"
    local response
    if ! response=$(curl --silent --show-error --fail-with-body --connect-timeout 10 --max-time 90 \
        --header @<(printf 'Authorization: Bearer %s\n' "$TOKEN") "$@"); then
        [[ -z $response ]] || printf '%s\n' "$response" >&2
        return 1
    fi
    [[ -z $response ]] || printf '%s\n' "$response" | jq .
}

case ${1:-} in
    open)
        (( $# >= 2 && $# <= 4 )) || bad_usage
        vm=$2 port=${3:-80} hours=${4:-1}
        [[ $vm =~ ^[a-z][a-z0-9-]{0,15}$ ]] || die "Invalid VM name."
        if [[ ! $port =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
            die "Port must be 1–65535."
        fi
        if [[ ! $hours =~ ^[1-9][0-9]?$ ]] || (( hours > 72 )); then
            die "Hours must be 1–72."
        fi
        body=$(jq -cn --argjson port "$port" --argjson hours "$hours" '{protocol: "http", $port, $hours}')
        request --header 'Content-Type: application/json' --data-binary "$body" "$api/tenant/vms/$vm/tunnels"
        ;;
    list)
        (( $# == 1 )) || bad_usage
        request "$api/tenant/tunnels"
        ;;
    close)
        (( $# == 2 )) || bad_usage
        [[ $2 =~ ^[0-9a-f]{12}$ ]] || die "Use the tunnel ID from tunnel.sh list."
        request --request DELETE "$api/tenant/tunnels/$2"
        ;;
    *) bad_usage ;;
esac
