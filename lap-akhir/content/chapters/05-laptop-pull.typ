#import "../../template/lib.typ": fill, styled-table, th

= The Laptop Pull

During live SaaS traffic, `<laptop-X>` (running spoke #fill[hvX01]) was unplugged without warning while `<hub>` remained up. @tbl-laptop-pull documents all five required aspects of the failure and recovery.

#figure(
  kind: table,
  supplement: [Table],
  caption: [Failure Analysis and Recovery Timeline for the Unplugged Spoke Laptop],
  styled-table(
    columns: (1.2fr, 3.8fr),
    size: 9pt,
    table.header(th[Question], th[What Happened in Our Cluster]),
    [*What broke*], [#fill[State exact spoke, container host, SaaS replica, or `notes-db` / router container lost on `<laptop-X>`, and immediate impact on active requests.]],
    [*How we noticed*], [#fill[`hubctl nodes` flipped to `NotReady` after 3 missed 10s polls (~25-30s); Nginx upstream failover / `paas list` / `/health` status observed.]],
    [*How we recovered*], [#fill[Exact steps executed from `provider/runbook.md` / `paas scale saas 2` / `setup-database.sh` + `restore.sh` / re-running IaC.]],
    [*How long it took*], [Detection: #fill[Xs] | Total recovery to healthy 2-replica state: #fill[Xm Ys] (target `<= 5 min`) | Data loss window: #fill[Xs].],
    [*What we would change*], [#fill[Concrete architectural improvements, e.g., primary-replica PostgreSQL across two spokes, automated dead-host fencing, and pre-warmed spare container hosts.]],
  ),
) <tbl-laptop-pull>
