#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
API="${API:-http://127.0.0.1:36100}"

: "${TOKEN:?Provider token is required}"

TENANT="${1:?Tenant name is required}"
PLAN="${2:?Plan name is required}"

QUOTA=$(jq -ce --arg plan "$PLAN" \
    '.[$plan] // error("Unknown quota plan")' \
    "$DIR/../vm/quotas.json")

curl -fsS -X PUT \
    "$API/provider/tenants/$TENANT/quota" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -d "$QUOTA" | jq
