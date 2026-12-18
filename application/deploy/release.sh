#!/usr/bin/env bash
# Runs on the campus release runner. All workload changes go through the PaaS CLI.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
app=${1:?usage: release.sh APP IMAGE}
image=${2:?usage: release.sh APP IMAGE}
case "$app" in
    saas-staging) storage=notes-stage; initial_replicas=1 ;;
    saas) storage=notes; initial_replicas=2 ;;
    *) die "Unknown release target: $app" ;;
esac

umask 077
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/notes-release.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
export XDG_CONFIG_HOME="$work/config"
export PATH="$work:$PATH"
curl -fsS --max-time 30 "$VDC_PORTAL/addon/paas/client" -o "$work/paas"
chmod 700 "$work/paas"
paas_login

smoke() {
    local target_image=$1 expected_count=$2 expected_url=$3 view url path status
    view=$(paas list "$app") || return 1
    url=$(jq -er --arg image "$target_image" --argjson replicas "$expected_count" '
        .[0] | select(
            (.replicas | length) == $replicas
            and all(.replicas[]; .state == "running" and .image == $image and
                (.physical_host_id | type == "number" and . >= 1 and . <= 254))
            and ([.replicas[].physical_host_id] | unique | length) == $replicas
        ) | .url | strings | select(test("^https?://[^/]+$"))
    ' <<<"$view") || { echo "$app did not reach the expected healthy revision" >&2; return 1; }
    if [[ -n $expected_url && $url != "$expected_url" ]]; then
        echo "$app URL changed during deployment" >&2
        return 1
    fi
    for path in health login; do
        status=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$url/$path") || return 1
        printf '%s /%s HTTP %s\n' "$app" "$path" "$status"
        [[ $status == 200 ]] || return 1
    done
}

deploy() {
    paas deploy "$app" "$1" --port 8080 --replicas "$2" "${@:3}" >/dev/null
}

view=$(paas list "$app")
previous=$(jq -er '
    [.[0].replicas[]?.image] | unique
    | if length > 1 then error("The active deployment has mixed revisions") else .[0] // "" end
' <<<"$view")
previous_url=$(jq -r '.[0].url // ""' <<<"$view")
replicas=$(jq -er '.[0].replicas // [] | length' <<<"$view")
if [[ -z $previous ]]; then
    replicas=$initial_replicas
    session_secret=${SESSION_SECRET:-}
    [[ ${#session_secret} -ge 32 && -n ${METRICS_TOKEN:-} ]] ||
        die "$app needs SESSION_SECRET (at least 32 characters) and METRICS_TOKEN for its first deploy"
    jq -n '{SESSION_SECRET: env.SESSION_SECRET, METRICS_TOKEN: env.METRICS_TOKEN}' >"$work/app-env.json"
    paas storage create "$storage"
    echo "Bootstrapping $app at $image"
    if deploy "$image" "$replicas" --storage "$storage" --env-file "$work/app-env.json" &&
        smoke "$image" "$replicas" "$previous_url"; then
        exit 0
    fi
    die "Initial rollout of $app failed and has no previous revision"
fi

echo "Rolling out $app from $previous to $image"
if deploy "$image" "$replicas" && smoke "$image" "$replicas" "$previous_url"; then
    exit 0
fi
if [[ $app == saas && $previous != "$image" ]]; then
    echo "Production rollout failed; restoring $previous"
    if deploy "$previous" "$replicas" && smoke "$previous" "$replicas" "$previous_url"; then
        die "Production was restored to $previous; the new release failed"
    fi
    die "Rollback did not pass verification; inspect the PaaS jobs and active replicas"
fi
die "Release of $app failed"
