#!/usr/bin/env bash
# Shared helpers for the deploy scripts. Sourced, not executed.
#
# Required environment (customer tenant, never the provider account):
#   VDC_PORTAL   customer-facing portal URL, e.g. http://<lab-pc>:8080
#   VDC_USER     tenant username
#   VDC_PASS     tenant password
set -euo pipefail

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "$1 is required"; }
need curl
need jq

: "${VDC_PORTAL:?set VDC_PORTAL to the provider portal URL}"
: "${VDC_USER:?set VDC_USER to the tenant username}"
: "${VDC_PASS:?set VDC_PASS to the tenant password}"
VDC_PORTAL=${VDC_PORTAL%/}
CONTAINER_API="$VDC_PORTAL/addon/containers"

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SECRETS_DIR="$DEPLOY_DIR/.secrets"          # git-ignored
PAAS_STORAGE=${PAAS_STORAGE:-notes}
DB_CONTAINER=${DB_CONTAINER:-paasdb-$PAAS_STORAGE}
DB_NAME=${DB_NAME:-app}
DB_USER=${DB_USER:-app}

paas_login() {
    need paas
    printf '%s\n' "$VDC_PASS" | paas login "$VDC_PORTAL" "$VDC_USER" --password-stdin
}

# Tenant bearer token from the Cloud API (the portal forwards POST /auth/token).
tenant_token() {
    curl --silent --show-error --fail-with-body --max-time 30 \
        --data-urlencode "username=$VDC_USER" --data-urlencode "password=$VDC_PASS" \
        "$VDC_PORTAL/auth/token" | jq -er '.access_token'
}

caas() {   # METHOD PATH [JSON]
    local method=$1 path=$2
    shift 2
    curl --silent --show-error --fail-with-body --connect-timeout 10 --max-time 130 \
        -X "$method" \
        --header @<(printf 'Authorization: Bearer %s\n' "$TOKEN") \
        --header 'Content-Type: application/json' \
        "$@" "$CONTAINER_API$path"
}

# Runs a command inside the database container through the CaaS exec API.
db_exec() {   # SHELL_COMMAND
    jq -cn --arg cmd "$1" '{command: ["sh", "-c", $cmd]}' |
        caas POST "/$DB_CONTAINER/exec" --data-binary @-
}
