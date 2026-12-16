#import "../../template/lib.typ": fill

= Single Points of Failure

Three components in our cluster are single points of failure: *the hub* (VM), *the hub host* (`<laptop-1>`), and *the switch* (or underlay gateway).

- *The Hub Host (`<laptop-1>`):* Runs the hub VM, Cloud API (`:36100`), `vdc-portal`, `vdc_containers`, and campus `edge` port forwarding. Hardware, power, or OS failure on `<laptop-1>` brings down both the control plane and all external/tenant network routing.
- *The Hub (VM):* Single guest acting as cluster state store, scheduler, DNS/DHCP server, jump host, and default Geneve router/NAT gateway for every tenant subnet.
- *The Switch / Underlay Uplink:* Connects physical hosts on `br-under` (or routes WireGuard UDP `:45820` traffic); failure partitions every worker spoke from `<hub>`.

*Which One We Would Fix First, and How:* We would fix *the hub host (`<laptop-1>`)* first (coupled with state replication for the hub VM), because a laptop power, battery, Wi-Fi, or kernel crash immediately takes down 100% of control and data-plane traffic with no self-healing path. *How:* #fill[Describe concrete steps, e.g., moving `<hub>` off a student laptop onto dual redundant server hosts with UPS, replicating `state/` and Cloud API DB continuously to a warm standby host, and using VRRP/keepalived so a secondary host takes over `<lab-pc>` edge routing and restarts the hub VM automatically.]
