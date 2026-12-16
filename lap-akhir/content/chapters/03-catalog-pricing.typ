#import "../../template/lib.typ": fill, styled-table, th

= Service Catalog and Pricing

@tbl-catalog lists what our provider sells (`services/catalog/`), at what IDR rate (`flavors.json`, `vdc-portal/metrics.json`), and why each tier is sized and priced that way for 4 GB laptop spokes.

#figure(
  kind: table,
  supplement: [Table],
  caption: [Service Catalog Offerings, IDR Prices, and Pricing Rationale],
  styled-table(
    columns: (0.8fr, 1.1fr, 1.3fr, 0.9fr, 1.9fr),
    size: 9pt,
    table.header(th[Service], th[Flavor / Item], th[What We Sell (Specs)], th[Price (IDR)], th[Why This Size and Price]),
    [IaaS VM], [`lab-micro`], [1 vCPU, 512 MB, 5 GB disk], [Rp 50 / VM-hr], [Entry tier for CLI/jump guests; multiple fit on one spoke.],
    [IaaS VM], [`lab-basic`], [1 vCPU, 1024 MB, 10 GB disk], [Rp 75 / VM-hr], [General Linux VM; 1.5x micro price for 2x RAM footprint.],
    [IaaS VM], [`lab-standard`], [2 vCPU, 2048 MB, 20 GB disk], [Rp 150 / VM-hr], [CaaS Docker host VM (256 MB reserved); 1 fits cleanly per 4 GB spoke.],
    [CaaS], [`ctr-micro`..`large`], [0.25-1 vCPU, 128 MB-1 GB], [Rp 25 / vCPU-hr], [Management fee = 1/3 of `lab-standard` CPU rate; host VM billed separately.],
    [Tunnel], [Public tunnel], [Open Cloudflare tunnel], [Rp 10 / tunnel-hr], [20% of `lab-micro` hourly rate for edge tunnel service.],
    [PaaS/SaaS], [App & customer], [App-hours, requests, notes], [#fill[Rate]], [#fill[Explain P5 PaaS/SaaS rate and margin over CaaS/VM cost.]],
  ),
) <tbl-catalog>

Default tenant quotas (`quotas.json`) protect cluster RAM: *Student* (`1536 MB`, 2 VMs, 2 ports) blocks 2 GB container hosts; *Developer* (`4096 MB`, 3 VMs, 4 ports) and *Project* (`6144 MB`, 5 VMs, 8 ports) allow up to `--max-hosts 2` container hosts per tenant.
