#import "../../../template/lib.typ": fill, member-section

#member-section(
  name: "Alvin Zanua Putra",
  role-summary: "R5 (Capacity and Placement) & P4 (SaaS Application - VDC Notes)",
  built: [
    #fill[Edit with final live results] For *R5*, I evaluated `spread.sh` vs `binpack.py` placement policies using `test-plugin.sh` and `simulate.py`, tested shadow and active scheduler modes, configured `--max-hosts 2` container-host limits, and validated empty container-host detection and deletion (`services/catalog/scale-down.sh` and `provider/runbook.md`). For *P4*, I built the multi-tenant *VDC Notes* SaaS (`application/`) in Next.js standalone + PostgreSQL (`postgres:16-alpine`) featuring customer sign-up, strict `user_id` query isolation, stateless JWT session cookies across replicas, `/health` and `/api/metrics/usage` endpoints, 16 Vitest unit tests (`tests/isolation.test.ts`), PaaS CLI deployment scripts, and `backup.sh`/`restore.sh` database recovery scripts.
  ],
  wrong: [
    #fill[Edit as needed] Joining `<laptop-4>` over WireGuard hit Ubuntu 26.04 AppArmor denials (`fopen: Permission denied`) when `/usr/bin/wg` read `state/wg/pc4.key` inside a mode-`0750` home directory; I diagnosed the missing path rule and `dac_read_search` capability and resolved it via `/etc/apparmor.d/local/wg`. On the SaaS side, the PaaS fixed replica quota (`0.25 vCPU`, `128 MB RAM`) ruled out heavy runtimes and local SQLite across 2 replicas, requiring Next.js `standalone` output, `NODE_OPTIONS=--max-old-space-size=80`, and a shared CaaS PostgreSQL container. #fill[Add any live deployment or laptop-pull issues.]
  ],
  learned: [
    #fill[Summarize key takeaways on balancing `spread` anti-affinity against spoke RAM fragmentation, engineering stateless 12-factor SaaS apps within strict memory caps, and managing RPO/RTO trade-offs for stateful databases when a spoke disappears.]
  ],
)
