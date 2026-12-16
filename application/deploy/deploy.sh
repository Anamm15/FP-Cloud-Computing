#!/usr/bin/env bash
# First (manual) deployment of the notes SaaS through the PaaS CLI only.
# After the application pipeline exists, production releases go through the pipeline.
#
#   VDC_PORTAL=... VDC_USER=... VDC_PASS=... ./deploy/deploy.sh APP IMAGE [REPLICAS]
#   e.g. ./deploy/deploy.sh saas ghcr.io/<owner>/<repo>/saas:<sha> 2
#
# Requires: the `paas` CLI on PATH (curl "$VDC_PORTAL/addon/paas/client" -o ~/.local/bin/paas)
# and the database from setup-database.sh.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need paas
need openssl

app=${1:?usage: deploy.sh APP IMAGE [REPLICAS]}
image=${2:?usage: deploy.sh APP IMAGE [REPLICAS]}
replicas=${3:-2}

TOKEN=$(tenant_token) || die "tenant login failed"
export TOKEN

# Shared secrets: every replica (and staging/production) must agree on them.
mkdir -p "$SECRETS_DIR" && chmod 700 "$SECRETS_DIR"
for name in session-secret metrics-token; do
    if [[ ! -s $SECRETS_DIR/$name ]]; then
        openssl rand -hex 32 >"$SECRETS_DIR/$name"
        chmod 600 "$SECRETS_DIR/$name"
    fi
done
db_url=$(database_url)

printf '%s\n' "$VDC_PASS" | paas login "$VDC_PORTAL" "$VDC_USER" --password-stdin

echo "== deploy $app $image"
paas deploy "$app" "$image" --port 8080

# Each `paas env` rolls the replicas, and the values persist across later deploys.
# `paas list` does not show env values, so a local fingerprint skips unchanged ones.
set_env() {   # KEY VALUE
    local stamp="$SECRETS_DIR/applied-$app-$1" digest
    digest=$(printf '%s' "$2" | sha256sum | cut -d' ' -f1)
    if [[ $(cat "$stamp" 2>/dev/null) != "$digest" ]]; then
        paas env "$app" "$1=$2"
        printf '%s\n' "$digest" >"$stamp"
    fi
}
set_env DATABASE_URL "$db_url"
set_env SESSION_SECRET "$(cat "$SECRETS_DIR/session-secret")"
set_env METRICS_TOKEN "$(cat "$SECRETS_DIR/metrics-token")"

echo "== scale $app to $replicas"
paas scale "$app" "$replicas"

url=$(paas list "$app" | jq -er '.[0].url | strings | select(startswith("http://"))')
echo "== smoke test $url"
for path in health ""; do
    status=$(curl --silent --max-time 15 -o /dev/null -w '%{http_code}' "$url/$path")
    printf '  /%-7s %s\n' "$path" "$status"
    [[ $status == 200 ]] || die "smoke test failed on /$path"
done
paas list "$app" | jq '.[0] | {app, url, replicas: [.replicas[] | {name, spoke, state, image}]}'
echo "Deployed $app at $url"
