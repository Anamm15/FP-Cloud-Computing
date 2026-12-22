# Automatic recovery when a spoke loses the hub (`failover.py`)

This guide explains how guests are recovered when a host laptop (spoke) is cut off from the hub. Recovery is on by default for every tenant from onboarding, including tenants that already exist. The watcher uses the Cloud API, the Container API, and the IaC tools from `cloud2023/iac-lab` (`vdc.py`, Ansible, the PaaS `controller.py`).

## 1. The problem

Every guest depends on the hub and on the spoke that holds its disk:

```
campus PC ──▶ hub (campus port, gateway .1, DHCP, NAT, floating IP)
                 │  Geneve per tenant
                 ▼
             spoke hv102 (laptop) ──▶ guest web1  (its qcow2 disk is on this laptop)
```

If laptop hv102 is cut off from the hub, its guests are down for users too, even though the laptop is still on. This is because the tenant network, the gateway, and the guests' campus ports are on the hub. If the laptop is switched off or taken away, the guests stop completely and their disks go with it.

The kit has no *shared storage*, so *live migration* is not possible. Recovery means **rebuilding** the guest on another spoke with the same identity, then restoring its configuration and data. The pattern is the same as *evacuate* in OpenStack without shared storage, or Kubernetes rescheduling pods from a dead node. This takes time, so what is designed here is a safe sequence, not an instant move.

## 2. The mechanism

`failover.py watch` runs on the hub laptop and reads the node list from the Cloud API every `interval_seconds` (15 seconds by default).

| Stage | What happens | Reason |
|---|---|---|
| **1. Detection** | The hub marks a spoke `NotReady` after 3 missed heartbeats (±30 seconds, `POLL=10`). `failover.py` records the time in `state/nodes.json`. | The time is kept even if `failover.py` restarts. |
| **2. Grace period** | Nothing is changed for `grace_seconds` (300 seconds by default). If the spoke comes back, the original guests are live again with their disks. | A short Wi-Fi drop or a laptop reboot is far more common than a lost laptop. Rebuilding too early would throw data away. |
| **3. Safeguard** | If more than `max_down_fraction` (50% by default) of the spokes are cut off at the same time, evacuation is held. | That is more likely a problem with the hub or the underlay. A mass rebuild would only make it worse. |
| **4. Record the incident** | All guests on that spoke are recorded in `state/incidents/<ID>/incident.json`: tenant, flavor, image, IP address, campus ports, floating IP, and the containers on container hosts. | This is the *desired state* at the time of the incident and also the RTO evidence for the report. |
| **5. Rebuild** | The watcher takes the guest owner's identity from the Cloud API and requests a recovery token for that tenant. | VMs and ordinary containers use the `rebuild` policy by default. |
| **6. Fencing** | When the old spoke reconnects, stale copies of guests that were rebuilt are stopped (`hubctl exec NODE virsh destroy NAME`). Their disks are kept. | The old and the new guest have the same name and address. They must not both be running. |

The token is valid for one hour and gives consumer access to one tenant. Only a provider account can request it, and the Cloud API records its issue in the audit log. `recovery.yaml` only needs to contain policy changes or extra commands per tenant.

| Key | Value | What it does |
|---|---|---|
| `vms` | `rebuild` (default) | The provider releases the registration of the lost VM (`DELETE /provider/vms/NAME`), then `failover.py` writes an IaC manifest (`state/incidents/<ID>/<tenant>.yaml`) with the same name, flavor, image, IP address, campus ports, and floating IP. The manifest is applied with `vdc.py apply` using the tenant's recovery token. |
| | `manifest` | The registration is released in the same way, then `vdc.py apply` applies the tenant's own `tenant.yaml`. |
| | `wait` | The guest stays registered while waiting for the spoke to come back, and is recorded in the incident. |
| `containers` | `rebuild` (default) | The CaaS releases the registration of the lost container host and its containers, then creates a new host on a healthy spoke when the ordinary containers are run again. The managed PaaS is recovered automatically from the tenant's inventory, without `after:`. Compose hosts and unknown PaaS formats are still held; PostgreSQL requires a valid backup. |
| | `wait` | The container host stays registered. |
| `after` | list of commands | Run from the repository root after the rebuild, with tenant access through `VDC_TOKEN`. Examples are Ansible and restoring the data of ordinary VMs. Not needed for the managed PaaS. |

The hub's scheduler only places guests on `Ready` nodes, so new guests automatically land on a healthy spoke.

### What comes back the same and what does not

| Part | After the rebuild |
|---|---|
| VM name, flavor, image | the same |
| Private IP address | the same (requested with `ip:` at creation) |
| VM campus port | the same if nobody else has taken the port. Otherwise the next free port is used and marked with `!` in the incident. |
| Floating IP | the same (still reserved by the tenant, attached again) |
| Campus SSH port (`ssh -p PORT`) | may change: the hub picks it again. See `vdc.py show`. |
| **Disk contents** | **not included**. The old disk is on the lost laptop. Data is restored from a backup in `after:`. |
| Ordinary containers | run again with the same spec, on a new campus port |
| PaaS applications | Replicas and routers are recovered through the PaaS controller; surviving replicas are kept if healthy. If the router is lost, the application's URL may move to a new campus port. |
| PaaS PostgreSQL | The latest valid dump is restored; the application's database connection (DATABASE_URL) is updated. Without a dump, the database host is not released. |
| Stacks (Compose) | the host stays registered for manual recovery and redeployment |

### Recovery time (RTO) and data (RPO)

- **RTO** ≈ 30 seconds of detection + `grace_seconds` + the rebuild time. Rebuilding an Alpine VM usually takes 1–3 minutes. A new container host can take longer because the `lab-container` VM has to boot and Docker has to be ready. `incident.json` records `recovery_seconds`, counted from the moment the spoke went down until recovery is complete.
- **RPO** = the age of the latest backup. Data written after the latest backup is lost with the laptop, unless the laptop comes back (see section 7).

## 3. Preparation (once, on the hub laptop, from the repository root)

1. **Set up the iac-lab Python environment** (the same as for the other iac-lab examples):

   ```bash
   python3 -m venv cloud2023/iac-lab/.venv
   cloud2023/iac-lab/.venv/bin/pip install -r cloud2023/iac-lab/requirements.txt
   ```

2. **Provide spare capacity.** A rebuild only succeeds if the remaining spokes have enough RAM, vCPUs, and disk for the guests of the lost spoke (N+1). Check with `sudo ./cloud2023/vdc-cluster/cluster.sh hubctl nodes`.

3. **Update the Cloud API on the hub** if the service was already running when this code was updated.

   ```bash
   sudo ./cloud2023/vdc-cluster/cluster.sh cloud restart
   ```

4. **Create `recovery.yaml`** from the example.

   ```bash
   cp provider/recovery/recovery.example.yaml provider/recovery/recovery.yaml
   ```

   Set `portal:` to the URL of the portal that runs the containers add-on. Without the Container API, `failover.py` cannot tell container hosts from ordinary VMs, so the evacuation is postponed and tried again in the next round.

   Leave `tenants: {}` to use the default policies. Fill in a tenant's entry only to change a policy, use its own manifest, or add `after:` commands. If you are updating an old configuration, remove the `credentials:` entries so that the watcher uses recovery tokens.

   `recovery.yaml` and the `state/` folder are already in `.gitignore`, so they are not committed.

5. **Prepare backups for guests that hold data.** Examples are `deploy/backup.sh` for PaaS storage, or a scheduled `mysqldump` for example ex3. Put the restore of VMs and non-PaaS databases in `after:`. PaaS PostgreSQL is backed up automatically while the watcher runs.

## 4. Running it

All commands are run from the repository root on the hub laptop. The account used is a **provider** account:

```bash
export VDC_API=http://127.0.0.1:36100
export VDC_USER=admin
read -rsp 'Provider password: ' VDC_PASS; printf '\n'; export VDC_PASS
```

**Show the state and the plan** without changing anything:

```bash
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py status
```

```
NODE       STATUS    GUESTS    DOWN  PLAN
hub        Ready     0            -
hv101      Ready     2            -
hv102      NotReady  3          95s  rebuild elsewhere in 205s
           - web1           tenant-a     10.199.20.30    vms: rebuild
           - ctr-a1         tenant-a     10.199.20.40    containers: rebuild
           - b1             tenant-b     10.199.30.10    vms: rebuild
```

**Practice without effect.** Run one dry-run round first:

```bash
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch --once --dry-run
```

**Run the watcher** in its own terminal (or `tmux`), and leave it on while the cluster is in use. Fencing calls `cluster.sh hubctl`, which needs root, so run it with `sudo`:

```bash
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch
```

When run without `sudo`, `failover.py` tries `sudo -n`. If that fails, the fencing is recorded as `failed` and can be repeated with the manual command below.

**Manual evacuation** without the grace period, for example when it is certain that the laptop will not come back:

```bash
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py evacuate hv102      # shows the list and asks for confirmation
```

**Manual fencing**, if the old spoke came back while the watcher was not running:

```bash
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py fence hv102
```

The log is in `provider/recovery/state/failover.log`. The details of each incident are in `provider/recovery/state/incidents/<ID>/incident.json`.

## 5. The IaC manifest: new fields in `vdc.py`

So that rebuilt VMs come back with the same means of access, `vdc.py` now accepts three more fields per VM:

```yaml
vms:
  - name: web1
    flavor: lab-micro
    image: alpine-322
    ip: 10.199.20.30                       # fixed address
    ports: [{port: 80, campus_port: 47010}]  # fixed campus port (protocol: tcp by default)
    floating_ip: 10.21.0.40                # a floating IP the tenant has already reserved
```

- `plan` shows `+ port` and `+ fip` if a declared campus port or floating IP does not exist yet. `apply` creates them after the VM has been created.
- `vdc.py` does not touch a VM whose node is `unreachable`. The plan shows `(node unreachable, left alone: ...)`. The decision to release a registration is made by `failover.py` after the grace period, not every time `vdc.py` runs.
- Files without the new fields work as before.

## 6. Rehearsal on the cluster

Do this in a test tenant with data you can afford to lose, and record the results in the team log.

1. Bring up two `Ready` spokes on two different laptops. In the test tenant, create `web1` with a manifest that uses `ip:` and `ports:`, then run the ex2 Ansible playbook. Check `curl http://<hub_ip>:47010/` from a campus PC.
2. Add an `after:` that creates the inventory and runs the ex2 playbook for the test tenant. Run `failover.py watch` with `grace_seconds: 60` to keep the rehearsal short.
3. **Cut off the laptop that hosts `web1`**: disconnect its Wi-Fi or WireGuard, or on that laptop run `sudo ./cloud2023/vdc-cluster/cluster.sh stop hv102`. Note the time.
4. Watch the log: `NotReady` → a 60-second wait → `declared lost` → `release lost registration web1` → `vdc.py apply` → `after` → `done, N s after the spoke went down`.
5. Verify: `hubctl vms` shows `web1` on another spoke with the same address, and `curl` to the same campus port works. Record `recovery_seconds` from `incident.json` as the RTO.
6. **Reconnect the old laptop**, or run `sudo ./cloud2023/vdc-cluster/cluster.sh start hv102`. Within one round, the log must show `fenced stale web1 on hv102: ok`. Check `hubctl exec hv102 virsh list --all`: the old `web1` is `shut off`, and `curl` is still served by the new VM.
7. **Repeat with a short interruption** (reconnect before 60 seconds). The log must contain `Ready again after Ns` without a rebuild, and the original `web1` keeps running with its data.

Test the software without a cluster (with a fake API):

```bash
cloud2023/iac-lab/.venv/bin/python -m unittest provider/recovery/test_failover.py
```

## 7. After an incident

- **The laptop came back and its data is needed.** The old VM's disk is still on that spoke, in the `shut off` state. Copy the data you need from that disk (for example with `hubctl vm console` after a `virsh start` with the network detached), then discard the stale copy:
  `sudo ./cloud2023/vdc-cluster/cluster.sh hubctl exec hv102 virsh undefine web1 --remove-all-storage`
- **The laptop is not coming back.** Follow the [laptop recovery runbook](../runbooks/recover-laptop.md#the-laptop-or-its-disk-is-permanently-lost): add a replacement spoke, remove the lost laptop's WireGuard peer, then run `hubctl node del hv102` once no guests are registered there.
- Guests with the `wait` policy stay registered on their original spoke. Recover them with the runbook.

## 8. Limitations

- **Disks are not carried over.** Without shared storage, the RPO equals the age of the latest backup. The PaaS PostgreSQL backup is not a general backup of Docker volumes.
- **Conflict window when a spoke comes back.** A spoke that only lost its network keeps running the old copies, with the same name and IP as the new VMs. When it reconnects, traffic can return before the hub's heartbeat reports `Ready`. The watcher fences in the next round after `Ready`: it disables autostart on the old spoke, stops the domain, and verifies that the domain is no longer active. If SSH/virsh fails, the fencing is not complete and will be repeated. This fencing is not network isolation before the reconnect; the conflict is not guaranteed to last only one `interval_seconds`. If you see `REMOTE HOST IDENTIFICATION HAS CHANGED`, do not skip the SSH verification or simply clear `known_hosts`: complete the fencing, check the VM's placement on the hub, and verify the key through the replacement VM's console. If the laptop was switched off, the agent does not autostart the old copies because the hub no longer lists them.
- **Resources created outside the manifest** (for example extra IPs, or ports to addresses that do not belong to a VM) are not recreated automatically. Put them in `after:`.
- **The watcher runs on the hub laptop.** If the hub laptop is the one that dies, nothing can be recovered, because the hub itself is a *single point of failure* in this kit.


## 9. Automatic PaaS recovery (the hafiz/rifqy tenants and new tenants)

There is no need to write application manifests or to put each tenant's password in
`recovery.yaml`. Leave `tenants: {}`. Recovery uses temporary tenant tokens issued by
the Cloud API, and the CaaS registry as the source of the specifications.

1. Detect the NotReady spoke and wait for the grace period. Save the guest inventory.
2. Identify the router `paas-APP-router`, the replicas `paas-APP-rNN-REVISION`, and the storage
   `paasdb-NAME`. Read the image, port, environment, and number of replicas, including
   replicas that are still healthy on other spokes. If the router can still be reached, use its
   list of active backends. If the router is lost, the registry must contain one consistent revision.
3. Validate the database backup before releasing a host that holds storage. Release the lost
   registrations, not guests that have already been placed again on a healthy spoke.
4. Restore PostgreSQL first, from the latest dump. Create the router if it is lost,
   create the missing replicas on different physical hosts, update DATABASE_URL if the
   database moved, and reload Nginx. Verify HTTP on every replica.
5. Save a checkpoint in incident.json. The status `pending` means not finished yet; it is
   tried again from the same snapshot. `held/partial` means some guests were deliberately
   not recovered; only `done` means that all the selected work is complete.
   If the original spoke comes back before the registrations are released, cancelling is safer
   than deleting guests that have returned. In a partial incident, original guests that have
   returned are not released automatically.

### PostgreSQL backups

`backup_interval_seconds: 300` is the default (0 disables taking new backups).
In the first healthy round, the watcher dumps every PaaS PostgreSQL storage, then
repeats this periodically. Backups are kept in `state/backups/` on the hub, with
permission 0600, a configuration fingerprint, the backup time, and a SHA-256 checksum.
Dumps are limited to 8 MiB because of the lab's CaaS exec path; a backup that fails or is
too large does not overwrite the previous one. A copy of the selected dump is kept with
the incident, so that retries use the same data.

**Before disconnecting a spoke to test the database**, wait for the log line
`database backup paasdb-NAME: ok`. Without a valid backup the watcher will not
initialize an empty PostgreSQL or delete the database host's registration.
If a dump fails because of its size or duration, use a suitable external backup strategy.
The actual RPO is the age of the latest successful dump, not a guarantee of exactly 300 seconds.
Backups contain sensitive data and configuration; do not commit or share the state.
These backups are stored on the hub, not off-site.

### Testing with non-production data

From the repository root, once the Cloud API and the portal/CaaS are running:

```bash
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch
```

Make sure all spokes are Ready and the database backup succeeded before you disconnect a spoke.
Look for the log lines `recover PaaS app APP: ok`, `restore database NAME: ok` where relevant,
and `incident ... done`. Make sure the public API/portal shows the new router
(if the router was lost, the campus port may change), count the replicas, and check the data.
Reconnect the old spoke and make sure fencing succeeds. Do not run two watchers, and do not
deploy or scale by hand during a recovery; coordination of changes across processes with
the PaaS server is not yet an atomic transaction.

Tests that open no local sockets:

```bash
cloud2023/iac-lab/.venv/bin/python -m unittest discover -s provider/recovery -p test_paas_recovery.py -v
```
