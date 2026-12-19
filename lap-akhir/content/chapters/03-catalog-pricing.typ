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
    [IaaS VM], [`lab-container`], [2 vCPU, 1536 MiB, 15 GB disk], [Rp 110 / VM-hr], [Default Docker host with 1280 MiB available for containers.],
    [IaaS VM], [`lab-standard`], [2 vCPU, 2048 MiB, 20 GB disk], [Rp 150 / VM-hr], [More RAM and disk for larger VM workloads.],
    [CaaS], [`ctr-micro` to `ctr-large`], [0.25, 0.5, 0.75, or 1 vCPU and 128 MiB to 1 GiB], [Rp 25 / vCPU-hr], [Management fee based on the container CPU limit. The host VM is billed separately.],
    [Tunnel], [Public tunnel], [Open Cloudflare tunnel], [Rp 10 / tunnel-hr], [20% of `lab-micro` hourly rate for edge tunnel service.],
    [PaaS/SaaS], [App & customer], [App-hours, requests, notes], [#fill[Rate]], [#fill[Explain P5 PaaS/SaaS rate and margin over CaaS/VM cost.]],
  ),
) <tbl-catalog>

Default tenant quotas (`quotas.json`) allow one `lab-container` VM for *Student*, two for *Developer*, and three for *Project* when the tenant has no other VMs. The catalog launcher caps each tenant at four container hosts before VM quotas and available cluster capacity are considered.
