#import "../../template/lib.typ": fill, styled-table, th

= The Five Characteristics x the Layers

@tbl-nist-matrix maps each of the five NIST essential characteristics across the three service layers (`IaaS/CaaS Provider`, `PaaS`, and `SaaS`), summarizing our implementation and referencing the evidence files in `evidence/`.

#figure(
  kind: table,
  supplement: [Table],
  caption: [Five NIST Characteristics Across the Provider, PaaS, and SaaS Layers],
  styled-table(
    columns: (0.9fr, 1.4fr, 1.4fr, 1.4fr),
    size: 8.8pt,
    table.header(th[Characteristic], th[IaaS/CaaS Provider], th[PaaS], th[SaaS]),
    [*On-demand self-service*],
    [Tenants sign in to `vdc-portal` or Cloud API to create VMs and containers from catalog flavors/images without operator help. \ Evidence: #fill[evidence/phase3/...]],
    [Users deploy, scale, inspect logs, and set env vars via `paas` CLI and idempotent IaC (`vdc.py` + `site.yml`). \ Evidence: #fill[evidence/phase6/...]],
    [Customers self-register at `/api/auth/signup` and manage isolated notes via web UI or REST API. \ Evidence: #fill[evidence/phase7/...]],
    [*Broad network access*],
    [Hub `edge up` exposes campus ports, SSH guest ports, jump host, and `/docs` within `EDGE_ALLOW`, verified from an external campus PC. \ Evidence: #fill[evidence/phase2/...]],
    [Each PaaS app gets one campus URL fronted by an Nginx router container reachable from non-cluster PCs. \ Evidence: #fill[evidence/phase6/...]],
    [VDC Notes is reachable from any campus browser, mobile client, or `curl` on its PaaS campus URL. \ Evidence: #fill[evidence/phase7/...]],
    [*Resource pooling*],
    [Five laptops pool RAM and vCPUs as KVM spoke nodes managed by `<hub>`, isolated per tenant via Geneve VNIs. \ Evidence: #fill[evidence/phase1/...]],
    [PaaS spreads app replicas across pooled container hosts on distinct spokes via `paas-spread`. \ Evidence: #fill[evidence/phase6/...]],
    [Stateless Next.js replicas share pooled compute and a PostgreSQL container while isolating rows by `user_id`. \ Evidence: #fill[evidence/phase7/...]],
    [*Rapid elasticity*],
    [Managed via `spread` scheduler, `--max-hosts 2` cap, spoke add/rm, and verified empty-host deletion (`scale-down.sh`). \ Evidence: #fill[evidence/phase4/...]],
    [Autoscaler samples router RPS, scales replicas up/down across spokes, and triggers `scale-down.sh` when hosts empty. \ Evidence: #fill[evidence/phase7/...]],
    [Rolling updates swap replicas one at a time with zero downtime; stateless signed JWT cookies work on any replica. \ Evidence: #fill[evidence/phase7/...]],
    [*Measured service*],
    [`vdc_meter.py` and Cloud API meter sample VM-hours, container vCPU-hours, and tunnel-hours into IDR invoices. \ Evidence: #fill[evidence/phase4/...]],
    [Command metrics measure app-hours and request counts per PaaS app, reconciled with provider usage. \ Evidence: #fill[evidence/phase7/...]],
    [`GET /api/metrics/usage` tracks note count, byte storage, and daily API requests per SaaS customer. \ Evidence: #fill[evidence/phase7/...]],
  ),
) <tbl-nist-matrix>
