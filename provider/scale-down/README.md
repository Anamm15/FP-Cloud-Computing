# Scale-down mechanism

Scale-down releases resources from the workload up to the container host VM. The code never removes a spoke or a laptop automatically. That step is manual, see the [remove-laptop runbook](../runbooks/remove-laptop.md).

```text
RPS drops ──▶ fewer PaaS replicas ──▶ empty container host ──▶ container host VM deleted
              (PaaS autoscaler)        (watched by the CaaS worker)  (Cloud API + spoke confirmation)
```

| Level | Code | Trigger |
| --- | --- | --- |
| Replicas | [`paas/autoscaler/autoscaler.py`](../../paas/autoscaler/autoscaler.py), [`autoscale.json`](../../paas/autoscaler/autoscale.json) | low RPS |
| Container host, automatic | `scale_down_once` and `job_delete_host` in [`vdc_containers.py`](../../cloud2023/vdc-containers/vdc_containers.py) | a host stays empty past the idle time |
| Container host, manual | [`scale-down.sh`](scale-down.sh) | the operator |
| Verified deletion | [`routers/caas.py`](../../cloud2023/vdc-cluster/cloud/app/routers/caas.py) in the Cloud API | a request from either of the two paths above |

## 1. PaaS replicas

The current configuration in `autoscale.json`:

| Parameter | Value | Meaning for scale-down |
| --- | --- | --- |
| `min_replicas` / `max_replicas` | 1 / 3 | replicas never go below 1 |
| `down_rps` | 5 | load counts as low when RPS is below this value |
| `interval` × `down_windows` | 10 seconds × 3 | load must be low for three samples in a row |
| `cooldown` | 60 seconds | pause between replica changes |

The autoscaler checks the health of the replicas it keeps, then waits for the router to finish old connections before it deletes a replica. If automatic CaaS scale-down is on, removing the host is left to the CaaS. Otherwise the autoscaler itself requests a verified deletion of the host it vacated.

## 2. Empty container hosts, automatic

1. Every 30 seconds, the CaaS looks for `ready` hosts with no registered container or stack. When it first sees a host empty, it records the start of the idle time. The host must stay empty for at least 30 seconds from then on, so deletion is usually requested after 30–60 seconds. Placing a new workload resets this time.
2. When the time is up, the CaaS checks the inventory again under the tenant's placement lock and marks the host `deleting`. Over SSH, the job checks every Docker container, including stopped ones and ones created directly, and every Docker volume. The Cloud API then matches the host's name, tenant, IP, and flavor against the CaaS registry and the active VMs.
3. The CaaS requests a **verified** VM deletion. The job becomes `finished` after the spoke confirms that the libvirt domain and disk are gone, the Cloud job is complete, and the host record is deleted. Check the result in the **Container hosts** tab, the VM inventory, and the `host-delete-…` job log.

Routers, stopped containers, and stacks that are still registered keep the host alive. A verified deletion removes the whole VM disk, so use persistent storage for data that must outlive the host.

### Turning it on and tuning it

Automatic scale-down is on by default while the Container API runs, and covers every tenant:

```bash
./provider/catalog/scripts/start-containers.sh
```

| Option | Default | Purpose |
| --- | --- | --- |
| `--idle-seconds` | 30 | minimum empty time; `0` turns the worker off, for example to keep empty hosts that were prepared in advance |
| `--scale-down-interval` | 30 | time between checks, in seconds |

`GET /addon/containers/config` shows the `automatic_scale_down`, `idle_seconds`, and `scale_down_interval` in effect.

The Cloud API and the hub and spoke scripts must support verified deletion. On a cluster that still runs an older version, run `sudo ./cluster.sh update all` from `cloud2023/vdc-cluster/`, then `sudo ./cluster.sh cloud restart`.

### Worker identity

The worker needs no provider username or password. At startup the CaaS creates `cloud2023/vdc-containers/state/.scale-down-worker.key` (mode 0600), and the Cloud API reads the same file for an internal endpoint that only deletes CaaS hosts that are already reserved and empty. The key gives no access to provider or tenant endpoints. Do not commit or share it.

In a standard installation both services run on the hub PC, with a loopback or HTTPS Cloud API URL. If you use a custom state directory, set `VDC_CONTAINERS_STATE` on both services. A custom key location can be set with `VDC_CAAS_SCALE_DOWN_KEY_FILE`, also on both.

## 3. Container hosts, manual

For maintenance that needs a host released right away, set `TOKEN` to a provider or tenant token, then from the repository root:

```bash
./provider/scale-down/scale-down.sh --tenant tenant-a                          # list hosts and candidates
./provider/scale-down/scale-down.sh --tenant tenant-a --apply ctr-tenant-a-2   # verify, then delete the VM
```

The script only accepts `ready` hosts without containers or stacks, uses the same verification as the automatic path, and waits for the job to finish. `CONTAINER_API` changes the Container API address, and `CONTAINER_WAIT_SECONDS` sets the time limit (1200 seconds by default).

## Problems

| Condition | What happens and what to do |
| --- | --- |
| SSH or the Docker check fails | The host returns to `ready` and is checked again after the idle time. |
| A container or Docker volume is still there | The deletion is refused. Confirm the volume's contents with the tenant before backing it up or deleting it. |
| The deletion was requested but the job failed | The host record has status `error`. Check the CaaS job log, the Cloud API job, and the spoke before taking action. |
| The host is on a lost spoke | Scale-down does not apply. Follow the [recovery runbook](../runbooks/recover-laptop.md). |

## Testing

In a temporary test tenant, create two hosts and run a workload on one of them. Wait for the idle time and check that a `host-delete` job starts automatically for the empty host. The empty host's VM must disappear and the workload's URL must keep working. Add a Docker volume to another empty test host and check that the job refuses to delete it.

Tests without a cluster:

```bash
(cd cloud2023/vdc-containers && python3 -B test_containers.py && python3 -B -m unittest test_scale_down_worker)
```
