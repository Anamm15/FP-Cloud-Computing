#import "../../template/lib.typ": fill, styled-table, th

= Contribution Ledger

@tbl-ledger compares the compute capacity each laptop contributed to the cluster (`VM-Hours Hosted` on its spokes) against the `VM-Hours Used` by workloads belonging to that laptop owner's roles, queried from Cloud API usage and `vdc_meter.py`.

#figure(
  kind: table,
  supplement: [Table],
  caption: [Contribution Ledger of VM-Hours Hosted Versus Used per Laptop],
  styled-table(
    columns: (1.1fr, 0.9fr, 0.8fr, 0.9fr, 0.9fr, 1.0fr),
    size: 9pt,
    table.header(th[Laptop], th[Owner], th[Roles], th[VM-Hours Hosted], th[VM-Hours Used], th[Net (Hosted - Used)]),
    [`<laptop-1>` (`<hub>`)], [Alif], [R1 / P5], [#fill[0.0]], [#fill[0.0]], [#fill[+0.0]],
    [`<laptop-2>`], [Iqy], [R2 / P1], [#fill[0.0]], [#fill[0.0]], [#fill[+0.0]],
    [`<laptop-3>`], [Anam], [R3 / P3], [#fill[0.0]], [#fill[0.0]], [#fill[+0.0]],
    [`<laptop-4>`], [Alvin], [R5 / P4], [#fill[0.0]], [#fill[0.0]], [#fill[+0.0]],
    [`<laptop-5>`], [Hafizh], [R4 / P2], [#fill[0.0]], [#fill[0.0]], [#fill[+0.0]],
    [*Total*], [-], [-], [#fill[0.0]], [#fill[0.0]], [*0.0*],
  ),
) <tbl-ledger>

*Is the Sharing Fair?* #fill[Evaluate fairness based on the numbers above: e.g., `<laptop-1>` carried permanent `<hub>` control-plane duty, laptops with more RAM or longer online sessions hosted more spoke hours under `spread`, while PaaS/SaaS roles consumed more multi-replica container-host hours on behalf of the whole team.]
