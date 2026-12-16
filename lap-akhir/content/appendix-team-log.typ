// Appendix: The Team Log (excluded from the 15-page main report limit).

#import "../template/lib.typ": fill, headz, header-gray

#pagebreak()

#headz[Appendix: The Team Log]

One line per change to the cluster (Rule 7: date, who, command, why; no real IP addresses).

#show table: set text(size: 9.5pt)
#show table: set par(justify: false)
#set table(stroke: 0.5pt + black, inset: 5pt)

#table(
  columns: (0.9fr, 0.8fr, 2.3fr, 2.0fr),
  fill: (_, row) => if row == 0 { header-gray } else { none },
  [*Date*], [*Who*], [*Command*], [*Why*],
  [`2026-12-14`], [Alif (R1)], [`sudo ./cluster.sh init && build && up`], [Initialize fixed `<hub>` on `<laptop-1>`],
  [`2026-12-16`], [Alvin (R5)], [`sudo ./cluster.sh host init 4 --wg <hub>; net-up; spoke add`], [Join `<laptop-4>` via WireGuard (`hv401`, `hv402` Ready)],
  [`2026-12-16`], [Alvin (R5)], [`sudo ./cluster.sh hubctl tenant add tenant-alvin 150 ...`], [Create test tenant overlay across 5 spokes],
  [#fill[YYYY-MM-DD]], [#fill[Who]], [#fill[Command]], [#fill[Why]],
)
