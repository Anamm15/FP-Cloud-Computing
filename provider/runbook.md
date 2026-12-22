# Provider node runbook

Use the main PC to manage the hub and the provider services. Control the power of a spoke VM from the PC it runs on. During maintenance, record the tenant, spoke, guest VM names, job IDs, and the time of each action. The names in the commands below are examples.

`./cluster.sh` commands are run from `cloud2023/vdc-cluster/` on the main PC, or from the folder where the bundle was extracted on the other laptops. All other commands are run from the repository root.

## Procedures

| Situation | Runbook |
| --- | --- |
| Adding a laptop or a spoke | [Add a laptop](runbooks/add-laptop.md) |
| Taking a laptop out, temporarily or permanently | [Remove a laptop](runbooks/remove-laptop.md) |
| A laptop is off, disconnected, or lost | [Recover a laptop](runbooks/recover-laptop.md) |
| A new customer | [Onboard a tenant](runbooks/onboard-tenant.md) |
| Recording usage and checking invoices | [Metering and billing](runbooks/metering-billing.md) |

<a id="3-scale-down-an-empty-container-host"></a>

## Main mechanism: scale-down

Scale-down works in stages, from the workload to the machine.

1. **Replicas.** The PaaS autoscaler removes replicas when RPS is low. For other workloads, the tenant deletes the containers or stacks.
2. **Container hosts.** A worker in the Container API deletes a container host VM that has been empty for 30 seconds. It first checks every Docker container and volume over SSH, then waits for the spoke to confirm that the VM and its disk are gone.
3. **Spokes or laptops.** Done by hand by the operator once no guest VMs are left.

To release one container host right away, with a provider or tenant token in `TOKEN`:

```bash
./provider/scale-down/scale-down.sh --tenant tenant-a                          # show the candidates
./provider/scale-down/scale-down.sh --tenant tenant-a --apply ctr-tenant-a-2   # verify, then delete the VM
```

Rules that must not be skipped:

- Routers, stopped containers, stacks, and Docker volumes keep the host alive. Confirm a volume's contents with the tenant before backing it up or deleting it.
- A verified deletion removes the whole VM disk.
- A host with status `error` means the deletion was requested but not confirmed. Check the CaaS job, the Cloud API job, and the spoke before trying again.

[Mechanism, parameters, problems, and how to test it](scale-down/README.md)

<a id="5-unplanned-loss-and-recovery"></a>

## Main mechanism: recovery

A guest VM's disk is stored on its own spoke and the cluster has no shared storage. Recovery means rebuilding the VM on another spoke with the same identity, then restoring the data from a backup.

1. **Detection.** The hub marks a spoke `NotReady` after three missed heartbeats (about 30 seconds).
2. **Grace period.** `failover.py` waits for `grace_seconds` (300 seconds if not set, 60 seconds in `recovery.example.yaml`). If the spoke comes back, the original guest VMs are live again with their disks.
3. **Safeguard.** Evacuation is held if too many spokes are cut off at the same time, because the cause is more likely the hub or the network.
4. **Rebuild.** The VMs are recreated on a `Ready` spoke with the same name, address, campus ports, and floating IP. The PaaS and its PostgreSQL are recovered from the inventory and the latest valid dump.
5. **Fencing.** When the old spoke comes back, copies of VMs that have been replaced are stopped. Their disks are kept.

Prepare `recovery.yaml` once, following the [preparation steps](recovery/README.md#3-preparation-once-on-the-hub-laptop-from-the-repository-root). Run the watcher on the main PC and leave it on while the cluster is in use:

```bash
export VDC_API=http://127.0.0.1:36100 VDC_USER=admin
read -rsp 'Provider password: ' VDC_PASS; printf '\n'; export VDC_PASS
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py status        # read only
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch
```

| Condition | Action |
| --- | --- |
| A short loss of connection | Keep the disks and registrations. [Recover the same spoke](runbooks/recover-laptop.md#the-laptop-can-still-be-recovered). |
| The laptop or its disk is permanently lost | [Isolate the old spoke, then rebuild](runbooks/recover-laptop.md#the-laptop-or-its-disk-is-permanently-lost). |
| The watcher is off, or the tenant uses the `wait` policy | Follow the manual steps in the [recovery runbook](runbooks/recover-laptop.md). |

[Preparation, policies per tenant, RTO and RPO, and limitations](recovery/README.md)
