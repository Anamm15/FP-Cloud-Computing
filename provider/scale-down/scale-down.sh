#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: scale-down.sh --tenant TENANT [--apply HOST]
List tracked workloads and ready hosts eligible for a scale-down check.
Pass --apply HOST to verify the selected host's Docker inventory and delete its VM.
Set TOKEN to a Cloud API bearer token. CONTAINER_API defaults to the local CaaS add-on.
HELP
}

die() { printf '%s\n' "$*" >&2; exit 1; }
if [[ ${1:-} == --help || ${1:-} == -h ]]; then usage; exit 0; fi
if [[ $# != 2 && $# != 4 ]] || [[ ${1:-} != --tenant ]]; then
    usage >&2
    exit 2
fi

tenant=$2
host=""
if [[ $# == 4 ]]; then
    [[ $3 == --apply && $4 =~ ^[a-z][a-z0-9-]{0,30}$ ]] || die "Expected --apply HOST."
    host=$4
fi
[[ $tenant =~ ^[a-z][a-z0-9-]{0,30}$ ]] || die "Invalid tenant name."
: "${TOKEN:?A provider or tenant Cloud API token is required}"
api="${CONTAINER_API:-http://127.0.0.1:8091/addon/containers}"
api="${api%/}"
wait_seconds="${CONTAINER_WAIT_SECONDS:-1200}"
[[ $wait_seconds =~ ^[1-9][0-9]{0,5}$ ]] || die "CONTAINER_WAIT_SECONDS must be a positive integer."

request() {
    curl --silent --show-error --fail-with-body --connect-timeout 10 --max-time 65 \
        --header @<(printf 'Authorization: Bearer %s\n' "$TOKEN") "$@"
}

hosts=$(request "$api/hosts?tenant=$tenant") || die "$hosts"
inventory=$(jq -ce --arg tenant "$tenant" '
    if type != "array" then error("expected a host inventory")
    else map(select(.tenant == $tenant) | {
        name, spoke, status, containers, stacks,
        candidate: (.status == "ready" and .containers == [] and .stacks == [])
    }) end
' <<< "$hosts")
if [[ -z $host ]]; then
    jq . <<< "$inventory"
    exit
fi

jq -e --arg host "$host" 'any(.[]; .name == $host and .candidate)' <<< "$inventory" >/dev/null \
    || die "$host is not a ready, empty candidate in $tenant."
config=$(request "$api/config") || die "$config"
jq -e '.verified_scale_down == true' <<< "$config" >/dev/null \
    || die "The CaaS add-on must support verified scale-down."

accepted=$(request -X DELETE "$api/hosts/$host?tenant=$tenant&verify_empty=true") || die "$accepted"
job=$(jq -er '.job | select(test("^host-delete-[a-zA-Z0-9-]+$"))' <<< "$accepted")
printf 'Scale-down job %s\n' "$job" >&2
deadline=$((SECONDS + wait_seconds))
while (( SECONDS < deadline )); do
    result=$(request "$api/jobs/$job?tenant=$tenant") || die "$result"
    case "$(jq -r '.state' <<< "$result")" in
        finished) jq '{id, state, target, log}' <<< "$result"; exit ;;
        queued|started) sleep 3 ;;
        *) jq '{id, state, target, error, log}' <<< "$result" >&2; exit 1 ;;
    esac
done
die "Timed out waiting for $job. Check the CaaS job and Cloud API job before retrying."
