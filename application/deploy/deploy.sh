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
replicas=${3:-1}

paas_login

# Keep session and metering credentials stable across releases.
umask 077
mkdir -p "$SECRETS_DIR"
for name in session-secret metrics-token; do
    if [[ ! -s $SECRETS_DIR/$name ]]; then
        openssl rand -hex 32 >"$SECRETS_DIR/$name"
    fi
done
env_file=$(mktemp "$SECRETS_DIR/deploy-env.XXXXXX")
trap 'rm -f "$env_file"' EXIT
jq -n --rawfile session "$SECRETS_DIR/session-secret" --rawfile metrics "$SECRETS_DIR/metrics-token" \
    '{SESSION_SECRET: ($session | rtrimstr("\n")), METRICS_TOKEN: ($metrics | rtrimstr("\n"))}' >"$env_file"

echo "== deploy $app $image"
paas deploy "$app" "$image" --port 8080 --replicas "$replicas" --storage "$PAAS_STORAGE" --env-file "$env_file"

url=$(paas list "$app" | jq -er '.[0].url | strings | select(startswith("http://"))')
echo "== smoke test $url"
for path in health ""; do
    status=$(curl --silent --max-time 15 -o /dev/null -w '%{http_code}' "$url/$path")
    printf '  /%-7s %s\n' "$path" "$status"
    [[ $status == 200 ]] || die "smoke test failed on /$path"
done
paas list "$app" | jq '.[0] | {app, url, replicas: [.replicas[] | {name, spoke, physical_host_id, state, image}]}'
echo "Deployed $app at $url"
