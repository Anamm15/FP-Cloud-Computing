#!/usr/bin/env bash
# Exercise the real edge sync function with simulated network commands; no root needed.
set -euo pipefail
cd "$(dirname "$0")"
source <(awk '/^cmd_edge\(\) \{/ { found=1 } found { print } found && /^}$/ { exit }' cluster.sh)

ST=$(mktemp -d)
trap 'rm -rf "$ST"' EXIT
echo 1 >"$ST/edge.ip_forward"
HOST_ROLE=main
EDGE_ALLOW=192.168.0.0/24
UNDERLAY_BR=br-under
LABPC_IP=10.20.1.1
CAMPUS_ADDRESS=192.168.0.155
edge_routes() { :; }
edge_if() { echo eth0; }
edge_addr() { printf '%s\n' "$CAMPUS_ADDRESS"; }
edge_on() { return 0; }
edge_rules() { echo '0 1 0'; }
sysctl() { :; }
iptables() { :; }
edge_ipt() { printf '%s\n' "$*"; }
die() { echo "$*" >&2; exit 1; }

rules=$(cmd_edge sync)
grep -Fxq 'nat PREROUTING -i eth0 -d 192.168.0.155 -s 192.168.0.0/24 -m comment --comment vdc-edge -j VDC-EDGE' <<<"$rules"
grep -Fxq 'nat OUTPUT -d 192.168.0.155 -s 192.168.0.0/24 -m addrtype --dst-type LOCAL -m comment --comment vdc-edge -j VDC-EDGE' <<<"$rules"
grep -Fxq 'nat POSTROUTING -o br-under -m conntrack --ctstate DNAT -m comment --comment vdc-edge -j SNAT --to-source 10.20.1.1' <<<"$rules"

CAMPUS_ADDRESS=
rules=$(cmd_edge sync)
if grep -q '^nat OUTPUT' <<<"$rules"; then
  echo 'unexpected local DNAT when the campus address is unknown' >&2
  exit 1
fi
echo 'edge local forwarding tests passed'
