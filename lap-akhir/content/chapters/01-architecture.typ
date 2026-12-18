#import "../../template/lib.typ": fill, header-gray

= Architecture

Our cloud separates four layers across five physical laptops. Each layer calls only the API of the layer immediately below it using a tenant account and bearer token; higher layers never invoke `hubctl` or host Docker daemons directly. @fig-architecture shows which laptop hosts each component and which API connects adjacent layers.

#figure(
  kind: image,
  supplement: [Figure],
  block(width: 100%, inset: 7pt, stroke: 0.6pt + black, fill: white, breakable: false)[
    #set text(size: 8.5pt)
    #show raw.where(block: false): set text(size: 8pt)
    #set par(justify: false, leading: 0.5em, spacing: 0.5em)
    #let layer-box(title, body) = block(
      width: 100%, fill: luma(250), stroke: 0.75pt + black, inset: 6pt,
    )[
      #text(weight: "bold", size: 9pt)[#title]
      #block(above: 3pt, below: 0pt)[#body]
    ]
    #let api-arrow(label) = align(center, block(above: 2pt, below: 2pt)[
      #text(size: 8pt, weight: "bold")[↓  #label]
    ])

    #grid(
      columns: (1fr, 1fr),
      gutter: 8pt,
      block(width: 100%, fill: header-gray, stroke: 0.5pt + black, inset: 5pt)[
        *Campus Client (Non-Cluster PC)* \
        Browser / `curl` / `hey` -> `<lab-pc>` campus ports & `/docs`
      ],
      block(width: 100%, fill: header-gray, stroke: 0.5pt + black, inset: 5pt)[
        *CI/CD Self-Hosted Runner (Outside Cluster)* \
        GitHub Actions + Docker -> GHCR, `vdc.py`, Ansible, `paas` CLI
      ],
    )
    #v(3pt)
    #layer-box("LAYER 4 - SaaS Application (VDC Notes)  |  Owner: P4 (Alvin)")[
      #grid(columns: (1fr, 1fr, 1fr), gutter: 6pt,
        [*Next.js App (`saas`)* \ 2+ replicas, `/health`, `/api/metrics/usage`],
        [*Shared DB (`notes-db`)* \ `postgres:16-alpine`, `backup.sh`/`restore.sh`],
        [*Data Isolation & CI/CD* \ `user_id` scoping, staging -> prod -> rollback],
      )
    ]
    #api-arrow("Calls Layer 3 API: PaaS CLI / HTTP API (paas deploy, scale, env)  [Tenant Token]")
    #layer-box("LAYER 3 - Platform as a Service (PaaS)  |  Owners: P1 (Iqy), P2 (Hafizh), P3 (Anam), P5 (Alif)")[
      #grid(columns: (1fr, 1fr, 1fr), gutter: 6pt,
        [*PaaS Controller & CLI* \ `deploy`, `scale`, `logs`, `env`, `delete`, rolling update],
        [*Nginx Router & Autoscaler* \ 1 campus URL/app, physical host placement, RPS loop],
        [*Declarative IaC & Metering* \ `vdc.py` + `site.yml`, app-hours & requests],
      )
    ]
    #api-arrow("Calls Layer 2 API: Container Service REST (/addon/containers) + Cloud API  [Tenant Token]")
    #layer-box("LAYER 2 - Provider Services: Portal, CaaS & Metering  |  Owners: R2 (Iqy), R3 (Anam), R4 (Hafizh), R5 (Alvin)")[
      #grid(columns: (1fr, 1fr, 1fr), gutter: 6pt,
        [*vdc-portal & Edge Access* \ Auth, quotas, flavors, campus ports],
        [*vdc-containers (CaaS)* \ Alpine Docker hosts, `--max-hosts 2`, `scale-down.sh`],
        [*vdc_meter.py & IDR Billing* \ VM-hr, container vCPU-hr, tunnel-hr],
      )
    ]
    #api-arrow("Calls Layer 1 API: Cloud API REST (/docs, /tenant/vms, /tenant/ports, /provider/*)")
    #layer-box("LAYER 1 - IaaS Cluster & Physical Laptops (vdc-cluster)  |  Owners: R1 (Alif), R2 (Iqy), R5 (Alvin)")[
      #grid(columns: (1.2fr, 1fr, 1fr, 1fr, 1fr), gutter: 5pt,
        block(fill: header-gray, stroke: 0.9pt + black, inset: 4pt)[*`<laptop-1>` (`<hub>`)* \ Hub VM, Portal, API, Edge, Scheduler],
        block(fill: white, stroke: 0.5pt + black, inset: 4pt)[*`<laptop-2>`* \ `hv201` \ #fill[LAN/WG]],
        block(fill: white, stroke: 0.5pt + black, inset: 4pt)[*`<laptop-3>`* \ `hv301` \ #fill[LAN/WG]],
        block(fill: white, stroke: 0.5pt + black, inset: 4pt)[*`<laptop-4>`* \ `hv401`, `hv402` \ WireGuard],
        block(fill: white, stroke: 0.5pt + black, inset: 4pt)[*`<laptop-5>`* \ `hv501` \ #fill[LAN/WG]],
      )
      #block(above: 4pt, below: 0pt, width: 100%)[
        #align(center)[_Underlay: `br-under` + WireGuard/VXLAN (MTU 1600)  |  Overlay: Per-tenant Geneve tunnels (isolated VNI)_]
      ]
    ]
  ],
  caption: [Four-Layer Cloud Architecture Across Five Laptops and Inter-Layer API Calls],
) <fig-architecture>
