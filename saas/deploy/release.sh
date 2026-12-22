#!/usr/bin/env bash
# release.sh APP IMAGE - release one image of VDC Notes to one PaaS app, through the PaaS CLI only.
#
#   APP    saas-staging (staging) or saas (production)
#   IMAGE  ghcr.io/<owner>/<repo>/saas:<commit-sha>
#
# Run by the application pipeline (.github/workflows/ci-cd.yml) on the campus runner, as a
# tenant account (never the provider). It can also be run by hand from a tenant shell.
#
#   empty tenant   creates the PostgreSQL storage, deploys with SESSION_SECRET and METRICS_TOKEN,
#                  smoke-tests. Rerunning with the same image changes nothing.
#   existing app   `paas deploy` with the new image and the current number of replicas: the PaaS
#                  replaces the replicas one at a time (rolling update), keeping storage and env.
#   smoke test     every replica runs IMAGE, the URL did not change, then GET /health and one real
#                  page (/login) answer HTTP 200, retried for a short while.
#   rollback       production only: if the rollout or the smoke test fails, the previous image is
#                  deployed again and checked. The script still exits non-zero.
#
# Environment:
#   VDC_PORTAL, VDC_USER, VDC_PASS   portal URL and the pipeline's tenant account
#   SESSION_SECRET, METRICS_TOKEN    first deploy only (kept by the PaaS afterwards)
#   STAGING_REPLICAS (1)  PRODUCTION_REPLICAS (2)    replicas of a first deploy
#   REQUIRE_SPREAD (true)            production replicas must sit on different physical hosts
#   SMOKE_PATHS ("health login")     paths that must answer 200
#   PRODUCTION_EXTRA_SMOKE_PATH      extra production-only path: a rollback drill sets a path that
#                                    does not exist, so the new release fails and is rolled back
#   SMOKE_TRIES (12) SMOKE_WAIT (5)  smoke-test retries and seconds between them
set -euo pipefail

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
for tool in curl jq; do command -v "$tool" >/dev/null 2>&1 || die "$tool is required"; done
: "${VDC_PORTAL:?set VDC_PORTAL to the provider portal URL}"
: "${VDC_USER:?set VDC_USER to the pipeline tenant account}"
: "${VDC_PASS:?set VDC_PASS to the pipeline tenant password}"
VDC_PORTAL=${VDC_PORTAL%/}
paas_login() {
    command -v paas >/dev/null 2>&1 || die "paas CLI not found"
    printf '%s\n' "$VDC_PASS" | paas login "$VDC_PORTAL" "$VDC_USER" --password-stdin
}

app=${1:?usage: release.sh APP IMAGE}
image=${2:?usage: release.sh APP IMAGE}
case "$app" in
    saas-staging) storage=${STAGING_STORAGE:-notes-stage}; initial_replicas=${STAGING_REPLICAS:-1}; production=false ;;
    saas) storage=${PRODUCTION_STORAGE:-notes}; initial_replicas=${PRODUCTION_REPLICAS:-2}; production=true ;;
    *) die "Unknown release target: $app (saas-staging or saas)" ;;
esac
[[ $image =~ ^[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+:[A-Za-z0-9._-]+$ ]] || die "IMAGE must be REGISTRY/NAME:TAG, got $image"
read -r -a smoke_paths <<<"${SMOKE_PATHS:-health login}"
if [[ $production == true && -n ${PRODUCTION_EXTRA_SMOKE_PATH:-} ]]; then
    smoke_paths+=("${PRODUCTION_EXTRA_SMOKE_PATH#/}")
fi
require_spread=${REQUIRE_SPREAD:-true}
[[ $production == true ]] || require_spread=false
tries=${SMOKE_TRIES:-12}
wait_s=${SMOKE_WAIT:-5}

summary() {   # a line for the job summary of the pipeline run, and the log
    printf '%s\n' "$*"
    if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then printf -- '- %s\n' "$*" >>"$GITHUB_STEP_SUMMARY"; fi
}

umask 077
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/notes-release.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
if ! command -v paas >/dev/null 2>&1 || [[ ${PAAS_CLI_DOWNLOAD:-true} == true ]]; then
    export XDG_CONFIG_HOME="$work/config"
    export PATH="$work:$PATH"
    curl -fsS --max-time 30 "$VDC_PORTAL/addon/paas/client" -o "$work/paas"
    chmod 700 "$work/paas"
fi
paas_login

# check_revision TARGET_IMAGE EXPECTED_URL -> prints the app URL when every replica runs TARGET_IMAGE
check_revision() {
    local view
    view=$(paas list "$app") || return 1
    jq -er --arg image "$1" --arg url "$2" --argjson spread "$require_spread" '
        .[0] | select(
            (.replicas | length) >= 1
            and all(.replicas[]; .state == "running" and .image == $image)
            and (if $spread then
                    all(.replicas[]; .physical_host_id | type == "number")
                    and ([.replicas[].physical_host_id] | unique | length) == (.replicas | length)
                 else true end)
            and ($url == "" or .url == $url)
        ) | .url | strings | select(test("^https?://[^/]+$"))
    ' <<<"$view"
}

smoke() {   # smoke TARGET_IMAGE EXPECTED_URL
    local target=$1 expected_url=$2 url path status attempt
    for ((attempt = 1; attempt <= tries; attempt++)); do
        if url=$(check_revision "$target" "$expected_url"); then
            local ok=true
            for path in "${smoke_paths[@]}"; do
                status=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$url/$path" 2>/dev/null) || status=000
                printf '  try %d: %s /%s HTTP %s\n' "$attempt" "$app" "$path" "$status"
                [[ $status == 200 ]] || { ok=false; break; }
            done
            if [[ $ok == true ]]; then
                summary "$app smoke test passed at $url on ${target##*:}"
                return 0
            fi
        else
            printf '  try %d: %s is not yet fully on %s\n' "$attempt" "$app" "${target##*:}"
        fi
        ((attempt < tries)) && sleep "$wait_s"
    done
    summary "$app smoke test FAILED on ${target##*:}"
    return 1
}

deploy() {   # deploy IMAGE [extra paas deploy flags...]
    paas deploy "$app" "$1" --port 8080 "${@:2}"
}

view=$(paas list "$app")
previous=$(jq -er '
    [.[0].replicas[]?.image] | unique
    | if length > 1 then error("The active deployment has mixed revisions") else .[0] // "" end
' <<<"$view")
previous_url=$(jq -r '.[0].url // ""' <<<"$view")
replicas=$(jq -er '.[0].replicas // [] | length' <<<"$view")

# ---------------------------------------------------------------- first release on an empty tenant
if [[ -z $previous ]]; then
    session_secret=${SESSION_SECRET:-}
    [[ ${#session_secret} -ge 32 && -n ${METRICS_TOKEN:-} ]] ||
        die "$app needs SESSION_SECRET (at least 32 characters) and METRICS_TOKEN for its first deploy"
    jq -n '{SESSION_SECRET: env.SESSION_SECRET, METRICS_TOKEN: env.METRICS_TOKEN}' >"$work/app-env.json"
    summary "$app: first release of ${image##*:} with storage $storage and $initial_replicas replica(s)"
    paas storage create "$storage"
    if deploy "$image" --replicas "$initial_replicas" --storage "$storage" --env-file "$work/app-env.json" &&
        smoke "$image" ""; then
        exit 0
    fi
    die "Initial rollout of $app failed and has no previous revision"
fi

# ---------------------------------------------------------------- the same image again: no change
if [[ $previous == "$image" ]] && smoke "$image" "$previous_url"; then
    summary "$app already runs ${image##*:}: nothing to do"
    exit 0
fi

# ---------------------------------------------------------------- rolling update
summary "$app: rolling update ${previous##*:} -> ${image##*:}"
if deploy "$image" --replicas "$replicas" && smoke "$image" "$previous_url"; then
    exit 0
fi

# ---------------------------------------------------------------- rollback (production)
if [[ $production == true && $previous != "$image" ]]; then
    summary "$app: release ${image##*:} failed, rolling back to ${previous##*:}"
    read -r -a smoke_paths <<<"${SMOKE_PATHS:-health login}"   # the drill path is not part of this check
    if deploy "$previous" --replicas "$replicas" && smoke "$previous" "$previous_url"; then
        die "Production was restored to ${previous##*:}; the new release ${image##*:} failed"
    fi
    die "Rollback to ${previous##*:} did not pass verification; inspect paas list/logs $app"
fi
die "Release of $app failed"
