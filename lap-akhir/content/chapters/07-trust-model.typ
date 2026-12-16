#import "../../template/lib.typ": fill, styled-table, th

= Trust Model

In `vdc-cluster`, every worker laptop receives a host bundle carrying the cluster's join token (`state/token`) and shared lab SSH private key (`state/id_lab`), and the laptop owner has `root` over the host OS running its spoke VMs. @tbl-trust analyzes what this means for tenant confidentiality/integrity and what a real cloud provider deploys instead.

#figure(
  kind: table,
  supplement: [Table],
  caption: [Cluster Trust Exposure and Real Cloud Provider Controls],
  styled-table(
    columns: (1.3fr, 1.8fr, 1.9fr),
    size: 9pt,
    table.header(th[Mechanism in Our Lab], th[What It Means (Security Exposure)], th[What a Real Provider Does Instead]),
    [Every laptop holds the cluster join token & `id_lab` SSH key],
    [Any laptop owner (or attacker compromising one laptop) can register rogue spokes or SSH as `root` into the hub and other spokes, breaking cluster-wide isolation.],
    [Unique per-node hardware identity (TPM/mTLS certificates), short-lived bootstrap tokens, and zero-SSH control planes where compute nodes cannot access control-plane keys.],
    [`root` on a laptop sees spoke memory, disks, and Geneve/tap traffic],
    [A spoke host administrator can `tcpdump` tenant overlay packets, inspect `qcow2` disk images, or dump guest RAM (session secrets, DB credentials) for any VM scheduled there.],
    [Physical data-center access controls, confidential computing (AMD SEV-SNP / Intel TDX encrypted VM memory), KMS-encrypted guest disks, and mTLS/IPsec inside tenant overlays.],
  ),
) <tbl-trust>

#fill[Add 1-2 sentences connecting this trust model to your team's operational rules, e.g., distributing host bundles privately out-of-band and keeping `vdc-host-pc*/` and `.secrets/` git-ignored.]
