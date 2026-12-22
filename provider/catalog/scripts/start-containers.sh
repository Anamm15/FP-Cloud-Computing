#!/usr/bin/env bash
set -euo pipefail
umask 077

catalog_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../containers" && pwd)"
repo_dir="$(cd "$catalog_dir/../../.." && pwd)"
config="$catalog_dir/container-host.json"
settings="$(jq -er '
  [.host_flavor,.host_image,.max_hosts,.reserve_mb,.host_ports,.bind,.port]
  | if any(.[]; . == null or . == "") then error("incomplete container-host.json") else @tsv end
' "$config")"
IFS=$'\t' read -r flavor image max_hosts reserve_mb host_ports bind port <<< "$settings"
cache=$(jq -r '.cache_dir // empty' "$config")
cache_args=()
if [[ $cache ]]; then
    if [[ $cache != /* ]]; then cache="$catalog_dir/$cache"; fi
    cache_args=(--cache-dir "$cache")
fi

exec python3 "$repo_dir/cloud2023/vdc-containers/vdc_containers.py" \
    --catalog-dir "$catalog_dir" \
    "${cache_args[@]}" \
    --host-flavor "$flavor" \
    --host-image "$image" \
    --max-hosts "$max_hosts" \
    --reserve-mb "$reserve_mb" \
    --host-ports "$host_ports" \
    --bind "$bind" \
    --port "$port" \
    "$@"
