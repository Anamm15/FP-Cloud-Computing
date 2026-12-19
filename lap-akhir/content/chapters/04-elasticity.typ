#import "../../template/lib.typ": evidence-box, fill

= Elasticity

*Scaling Rule:* Our PaaS autoscaler polls request rate (RPS) at each application's Nginx router every #fill[N s]. It scales replicas up when RPS exceeds #fill[X req/s] (spreading across distinct physical hosts) and scales down when RPS stays below #fill[Y req/s] for #fill[cooldown s]. When a container host becomes empty, `services/catalog/scale-down.sh` verifies zero Docker containers/volumes and deletes the idle container-host VM.

#figure(
  kind: image,
  supplement: [Figure],
  evidence-box(
    height: 4.5cm,
    "Insert Load-Test Graph PNG via #image(\"../../assets/elasticity-graph.png\")\nplotting Request Rate (RPS), Replica Count, and Container-Host Count over time (scale up & down)",
  ),
  caption: [Load-Test Graph Showing Scale-Up and Scale-Down Under Campus Traffic],
) <fig-elasticity>

*What Limited Our Elasticity:*
- *Spoke RAM:* Each `lab-container` VM needs `1536 MiB` of spoke RAM in addition to the spoke's `512 MiB` reserve. The VM keeps `256 MiB` for Alpine and Docker and offers `1280 MiB` to containers. #fill[Add observed RAM ceiling during test.]
- *Container Hosts:* The catalog caps each tenant at four hosts, subject to VM quotas. Each PaaS replica uses `128 MiB` and `0.25 vCPU`, and cold-booting a new Alpine Docker host adds provisioning latency. #fill[Add provisioning time measured.]
- *The Hub:* All campus port forwarding, Geneve routing, and tenant NAT pass through `<hub>` (`2 vCPU`, `2048 MB` RAM) and WireGuard/underlay links. #fill[Add hub CPU/network bottleneck observed.]
