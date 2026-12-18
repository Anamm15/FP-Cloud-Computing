#!/usr/bin/env bash
# Restores a backup into the (new) database container, e.g. after the spoke that hosted
# the old one was lost:
#   1. ./deploy/setup-database.sh        (recreate paasdb-notes on a surviving spoke)
#   2. ./deploy/restore.sh deploy/backups/notes-<timestamp>.sql.gz
#   3. ./deploy/deploy.sh saas <current image>   (points DATABASE_URL at the new container)
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
need base64

backup=${1:?usage: restore.sh BACKUP.sql.gz}
[[ -s $backup ]] || die "backup file not found: $backup"
gzip -t "$backup" || die "backup archive is corrupt"

TOKEN=$(tenant_token) || die "tenant login failed"
export TOKEN

encoded=$(base64 -w0 "$backup")
(( ${#encoded} < 100000 )) || die "backup too large to send through the exec API"
result=$(db_exec "echo '$encoded' | base64 -d | gunzip | psql -v ON_ERROR_STOP=1 -q -U $DB_USER $DB_NAME")
[[ $(jq -r '.exit_code' <<<"$result") == 0 ]] || die "restore failed: $(jq -r '.output' <<<"$result")"

counts=$(db_exec "psql -At -U $DB_USER $DB_NAME -c 'SELECT (SELECT count(*) FROM users) || \" users, \" || (SELECT count(*) FROM notes) || \" notes\"'")
echo "Restored: $(jq -r '.output' <<<"$counts")"
