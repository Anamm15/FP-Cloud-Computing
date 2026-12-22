#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    printf 'Usage: %s APP IMAGE [STORAGE]\n' "$0" >&2
    exit 2
fi

app=$1
image=$2
storage=${3:-notes}
if [[ ! $app =~ ^[a-z][a-z0-9-]{0,11}$ || ! $storage =~ ^[a-z][a-z0-9-]{0,11}$ ]]; then
    printf 'App and storage names must start with a lowercase letter and contain up to 12 lowercase letters, digits or hyphens.\n' >&2
    exit 2
fi
if [[ ! $image =~ ^[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,199}$ ]]; then
    printf 'Provide a valid container image reference.\n' >&2
    exit 2
fi

for tool in paas jq openssl curl; do
    if ! command -v "$tool" >/dev/null; then
        printf 'Required command not found: %s\n' "$tool" >&2
        exit 1
    fi
done

current=$(paas list "$app")
replicas=$(jq -er 'if length == 0 then 0 else .[0].replicas | length end' <<<"$current")
args=(deploy "$app" "$image" --port 8080 --storage "$storage")
if [[ $replicas == 0 ]]; then
    # PaaS retains the environment of an active deployment on subsequent runs.
    # METRICS_TOKEN turns on /api/metrics/usage for the SaaS meter (P5). It is kept in
    # deploy/.secrets/metrics-token (git-ignored) unless METRICS_TOKEN is already set.
    umask 077
    env_file=$(mktemp)
    trap 'rm -f -- "$env_file"' EXIT
    secrets="$(dirname "${BASH_SOURCE[0]}")/.secrets"
    mkdir -p "$secrets"
    if [[ -z ${METRICS_TOKEN:-} ]]; then
        [[ -s $secrets/metrics-token ]] || openssl rand -hex 32 >"$secrets/metrics-token"
        METRICS_TOKEN=$(<"$secrets/metrics-token")
    fi
    session_secret=${SESSION_SECRET:-$(openssl rand -hex 32)}
    jq -n --arg s "$session_secret" --arg m "$METRICS_TOKEN" '{SESSION_SECRET: $s, METRICS_TOKEN: $m}' >"$env_file"
    args+=(--env-file "$env_file")
fi

paas storage create "$storage" >&2
deployed=$(paas "${args[@]}")
if ! url=$(jq -er --arg app "$app" '
    .[] | select(.app == $app and (.replicas | length > 0))
    | select(all(.replicas[]; .state == "running"))
    | .url | strings | select(test("^https?://[^/]+/?$"))
' <<<"$deployed"); then
    printf 'PaaS did not return a running deployment with a campus URL. Check paas list %s.\n' "$app" >&2
    exit 1
fi
for path in / /health; do
    status=$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' -- "${url%/}$path")
    if [[ $status != 200 ]]; then
        printf '%s%s returned HTTP %s. Check paas logs %s.\n' "${url%/}" "$path" "$status" "$app" >&2
        exit 1
    fi
    printf '%s HTTP %s\n' "$path" "$status" >&2
done
printf '%s\n' "${url%/}"
