#!/usr/bin/env bash
# Creates the shared PostgreSQL container for the notes app through the CaaS API
# (tenant token, catalog image postgres:16-alpine, internal exposure only).
# Idempotent: an existing container is left untouched.
#
#   VDC_PORTAL=... VDC_USER=... VDC_PASS=... ./deploy/setup-database.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need openssl

TOKEN=$(tenant_token) || die "tenant login failed"
export TOKEN

if caas GET "/$DB_CONTAINER" >/dev/null 2>&1; then
    echo "Database container $DB_CONTAINER already exists."
    caas GET "/$DB_CONTAINER?state=true" | jq '{name,image,host,address,state,ports}'
    exit 0
fi

mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"
if [[ ! -s $SECRETS_DIR/db-password ]]; then
    openssl rand -hex 24 >"$SECRETS_DIR/db-password"
    chmod 600 "$SECRETS_DIR/db-password"
fi
env_file=$(mktemp)
trap 'rm -f "$env_file"' EXIT
jq -n --arg user "$DB_USER" --arg db "$DB_NAME" --rawfile pass "$SECRETS_DIR/db-password" \
    '{POSTGRES_USER: $user, POSTGRES_DB: $db, POSTGRES_PASSWORD: ($pass | rtrimstr("\n"))}' >"$env_file"

payload=$(jq -c --arg name "$DB_CONTAINER" '{
    name: $name, image: "postgres:16-alpine", flavor: "ctr-large",
    expose: "internal", ports: [{port: 5432, protocol: "tcp"}], env: ., command: []
}' "$env_file")

job=$(printf '%s' "$payload" | caas POST "" --data-binary @- | jq -er '.job')
echo "CaaS job $job: creating $DB_CONTAINER (can take several minutes on a new container host)"
deadline=$((SECONDS + 2400))
while (( SECONDS < deadline )); do
    state=$(caas GET "/jobs/$job" | jq -r '.state')
    case $state in
        finished) break ;;
        queued|started) sleep 5 ;;
        *) caas GET "/jobs/$job" | jq '{state,error,log}' >&2; die "database job $state" ;;
    esac
done
(( SECONDS < deadline )) || die "timed out waiting for $job"

caas GET "/$DB_CONTAINER?state=true" | jq '{name,image,host,address,state,ports}'
echo "Database ready. Password stored in deploy/.secrets/db-password (keep it out of git)."
