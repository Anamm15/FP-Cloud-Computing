# Provider

Everything the service provider uses to sell, measure, place, reduce, and recover cluster resources. The cluster and its services (hub, spokes, Cloud API, Container API, portal) are in [`cloud2023/`](../cloud2023).

| Folder / file | Contents |
| --- | --- |
| [`runbook.md`](runbook.md) | **Provider node runbook**: the main mechanisms (scale-down and recovery) and a list of all procedures |
| [`cluster.conf`](cluster.conf) | The cluster configuration in use: network, MTU, VM sizes, edge access, scheduler, and Cloud API. Read by `cluster.sh` and the image build. |
| [`runbooks/`](runbooks) | Step-by-step procedures: add a laptop, remove a laptop, onboard a tenant, recover a laptop, metering and billing |
| [`catalog/`](catalog/README.md) | The service catalog: `vm/` (flavors, images, quotas), `containers/` (flavors, images, hosts), `scripts/` (registration and operations) |
| [`meter/`](meter/README.md) | The add-on meter `vdc_meter.py`, the rates in `metrics.json` and `saas-billing.json`, sample metrics, and their tests |
| [`scale-down/`](scale-down/README.md) | How scale-down works, and `scale-down.sh` for removing empty container hosts by hand |
| [`scheduler/`](scheduler/README.md) | Guest placement policies: plug-ins, templates, simulator, checker, and [how the cluster uses them](scheduler/README-scheduler.md) |
| [`recovery/`](recovery/README.md) | The `failover.py` watcher that rebuilds guests from a lost laptop, including PaaS recovery |

## Parts that stay in their services

Some provider mechanisms run inside the service processes in `cloud2023/`, so their code cannot be separated without breaking those services.

| Mechanism | Location |
| --- | --- |
| VM-hour meter (a Cloud API process) | [`cloud/app/metering.py`](../cloud2023/vdc-cluster/cloud/app/metering.py) |
| Container vCPU metric | [`vdc-containers/examples/containers.py`](../cloud2023/vdc-containers/examples/containers.py) |
| Automatic scale-down worker | [`vdc-containers/vdc_containers.py`](../cloud2023/vdc-containers/vdc_containers.py) |
| Verified VM deletion | [`cloud/app/routers/caas.py`](../cloud2023/vdc-cluster/cloud/app/routers/caas.py) |
| Scheduler plug-ins installed on the hub | [`hub/rootfs/etc/lab/scheduler.d/`](../cloud2023/vdc-cluster/hub/rootfs/etc/lab/scheduler.d) |
