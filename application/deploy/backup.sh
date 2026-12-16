#!/usr/bin/env bash
# Backs up the notes database through the CaaS exec API into deploy/backups/.
# Run it periodically (cron) so the data survives the loss of the spoke that hosts
# the database container.
#
#   VDC_PORTAL=... VDC_USER=... VDC_PASS=... ./deploy/backup.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need base64
need gzip

TOKEN=$(tenant_token) || die "tenant login failed"
export TOKEN

mkdir -p "$DEPLOY_DIR/backups"
out="$DEPLOY_DIR/backups/notes-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"

# The exec API returns at most 64 KiB of output, so the dump travels gzipped + base64.
result=$(db_exec "pg_dump --clean --if-exists -U $DB_USER $DB_NAME | gzip -9 | base64 | tr -d '\n'")
[[ $(jq -r '.exit_code' <<<"$result") == 0 ]] || die "pg_dump failed: $(jq -r '.output' <<<"$result")"
payload=$(jq -r '.output' <<<"$result")
(( ${#payload} < 65000 )) || die "backup reached the 64 KiB exec output limit; use a larger transfer method"

base64 -d <<<"$payload" >"$out"
gzip -t "$out" || die "backup archive is corrupt"
echo "Backup written to $out ($(stat -c %s "$out") bytes)"
