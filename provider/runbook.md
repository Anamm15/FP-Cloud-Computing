# Phase 4 provider runbook

Use the main PC for hub and provider operations. Use the PC that owns a spoke VM for its local power operations. Record the tenant, spoke, guest names, job IDs, and timestamps when performing maintenance. The commands use example names throughout.

## 1. Add a spoke or a laptop

On an existing physical host, run this from `vdc-cluster/` to add one spoke VM. The main PC can run multiple spoke VMs.

```bash
sudo ./cluster.sh spoke add 1
```

For a new laptop, assign an unused host ID. For a wired connection, export the bundle on the main PC, copy it securely to the new laptop, and extract it into an empty cluster directory there. From that directory on the new laptop, initialize the host with its assigned ID and dedicated uplink NIC. This example uses ID 2 and `enp2s0`.

```bash
sudo ./cluster.sh host init 2 enp2s0
sudo ./cluster.sh net-up
sudo ./cluster.sh mtu-check
sudo ./cluster.sh spoke add 1
```

For a remote laptop, export a per-host WireGuard bundle on the main PC and initialize the new laptop with the assigned ID and `--wg`. Use the steps for registering and checking a remote PC in the [remote-host guide](../vdc-cluster/README-remote-autostart.md). For wired setup, see [More than one PC](../vdc-cluster/README.md#more-than-one-pc).

On the main PC, run `sudo ./cluster.sh hubctl nodes`. Wait for the new spoke to show `Ready`. Check free RAM and use the portal or Cloud API to create a disposable guest if you need to prove placement and tenant connectivity. Remove the test guest through the same API when the check passes.

## 2. Onboard a tenant

1. In the provider portal, create a tenant and its initial consumer account. Assign the documented quotas. Two `lab-container` hosts require 3 GiB of RAM, 4 vCPUs, 30 GB of storage, and two free VM slots. PaaS also needs campus port quota and a Ready spoke on a separate physical host for each replica.
2. Confirm tenant internet access or the provider's image cache is available for initial Docker and image setup. Give the customer the portal URL and credentials through the lab's agreed channel.
3. Ask the customer to sign in, provision the agreed test service, and verify its usage in the portal. Check the `vdc_meter.py` job and billing report if usage is missing.

## 3. Scale down an empty container host

First scale down the **workload** through its own CLI or manifest and verify its remaining replicas. For PaaS, `paas scale demo 1` changes the replica count. A host that still runs the router or another app is still in use. A stopped container or a Compose stack also occupies its host.

From the repository root, with a provider or tenant Cloud API bearer token in `TOKEN`, list candidates for the selected tenant. Plan mode only reads the CaaS inventory.

```bash
./services/catalog/scale-down.sh --tenant tenant-a
```

Pick a ready host marked `candidate: true` after confirming it has no remaining service responsibilities. Quiesce direct Docker or SSH work on that VM during the procedure. Replace the example host name with the selected name and apply.

```bash
./services/catalog/scale-down.sh --tenant tenant-a --apply ctr-tenant-a-2
```

Run the updated CaaS add-on with its existing state directory before applying. The add-on blocks new placement on the selected host while checking it. It rejects tracked containers and stacks, then checks live Docker for any container or local Docker volume. If the host is unreachable or the check fails, stop and inspect. If volumes remain, have the tenant confirm what they contain and back up or remove them explicitly before retrying. Keep the container-host VM until that work is complete.

After the job reports `finished`, confirm the host has disappeared from **Container hosts** and its VM has disappeared from the Cloud API inventory. Verify any remaining application URL from a campus client and check the VM meter on the next sampling interval. Historical usage still appears in the report. A job timeout calls for checking the CaaS and Cloud API job states before retrying.

## 4. Planned departure and rejoin

1. On the main PC, record `sudo ./cluster.sh hubctl vms` and `sudo ./cluster.sh hubctl nodes`. Identify all guests on the target spoke and prepare capacity on other Ready spokes.
2. Coordinate workload changes with the affected tenants. Recreate stateless workloads through their normal declarative deployment and verify traffic on the replacement. Back up stateful guests and restore their data on the replacement before deleting their old instances. For containers, remove the old workloads through CaaS, then use section 3 for the empty container host. Schedule a maintenance window if a single router or stateful service needs to move.
3. Wait until the spoke shows zero guests. For temporary planned removal, leave gracefully from the PC that owns the spoke and stop the VM. For this example, the spoke is `hv102`.

   ```bash
   sudo ./cluster.sh ssh hv102 lab-agent leave
   sudo ./cluster.sh stop hv102
   ```

4. To return that spoke, start the **same** VM. A graceful leave disables automatic joining until the agent explicitly rejoins. Run these commands on the owning PC, then check `hubctl nodes` on the main PC for the same name and `Ready` status.

   ```bash
   sudo ./cluster.sh start hv102
   sudo ./cluster.sh ssh hv102 lab-agent join
   ```

   A spoke that intentionally left may make `start` report a join timeout. Once the VM is running, run the explicit join command. If its address is unavailable in DHCP mode, open `sudo ./cluster.sh console hv102` and run `lab-agent join` inside the spoke instead.
5. For permanent planned retirement, run `sudo ./cluster.sh rm hv102` on its owning PC after confirming zero guests and checking the backups. This deletes the spoke VM disk. For a laptop with several spokes, repeat for each spoke. For a retired WireGuard laptop, remove its peer on the main PC only after draining its spokes.

## 5. Unplanned loss and recovery

The steps below are also automated by [`iac-lab/recovery/failover.py`](../iac-lab/recovery/README.md). It waits a grace period, records the incident, rebuilds the lost guests of the tenants listed in `recovery.yaml` on Ready spokes with their name, address, campus ports and floating IP, and fences the stale copies when the old spoke returns. Use the manual steps for tenants without a recovery policy, or when the watcher is not running.

### The original spoke can return

1. On the main PC, check `sudo ./cluster.sh hubctl nodes` and `sudo ./cluster.sh hubctl vms`. A missed heartbeat can leave the spoke `NotReady` with guests still registered. Record which routers and replicas depended on it. Test affected URLs from campus.
2. Keep the existing spoke disk and guest registrations if the loss may be temporary. On its owning PC, check the uplink or WireGuard handshake with `sudo ./cluster.sh host show`, restore networking with `sudo ./cluster.sh net-up`, and run `sudo ./cluster.sh mtu-check`. Use `sudo ./cluster.sh list` to see whether the spoke VM still runs. If it is stopped, run `sudo ./cluster.sh start hv102` using its existing name and disk. The agent will rejoin automatically unless the spoke previously left explicitly.
3. Wait for `Ready`, check guest state with `sudo ./cluster.sh hubctl vms`, then verify the container host and apps in the portal. Guests configured to run start again after a spoke reboot. Start an intentionally stopped guest through its normal Cloud API or portal control if the tenant expects it to run. Check the campus URL and its replica placement from a client.

### The spoke or its disk is permanently lost

1. Fence the old spoke before cleaning up registrations. Keep the VM powered off or the laptop disconnected from the underlay. For a lost WireGuard laptop, the main PC can revoke its peer with `sudo ./cluster.sh host remote del HOST_ID`. Record affected services, addresses, and available backups.
2. Add a replacement spoke using section 1 and confirm its capacity. If a PaaS router survived on another spoke, check whether traffic still reaches its surviving replicas. If a router went down with the spoke, plan a redeploy of the router and confirm its newly assigned campus URL.
3. With the affected tenant's approval, remove the lost container or stack records through the CaaS portal. Then remove the lost container host through **Container hosts**. This is an incident retirement after fencing and backup review. The verified scale-down script requires a reachable host. For ordinary IaaS VMs, use the Cloud API or provider portal to remove the lost registrations when you are ready to restore them. Check the Cloud jobs for completion. Deleting an unreachable guest can remove its registration without erasing a disk left on the old spoke.
4. Reapply the tenant's declarative manifests and restore persistent data from backup. For a surviving PaaS router, run `paas scale APP COUNT` or apply the saved application manifest to replace missing replicas. If the router was lost, deploy from the saved image and configuration and verify the new URL. The kit stores guest disks on their original spoke. Recreation provides a fresh guest, and the backup provides the data.
5. Once the old spoke has zero registered guests, remove its stale membership on the main PC if it still appears.

   ```bash
   sudo ./cluster.sh hubctl node del hv102
   ```

6. If the original laptop later returns, keep its old spoke VM fenced until it has been rebuilt or the retired guest disks have been handled. Rejoin with an unused spoke identity while the replacement is active. A WireGuard peer that was revoked needs a freshly exported bundle before it can reconnect.
7. Verify that the replacement is `Ready`, the expected guest and container counts match, each PaaS replica runs on a distinct spoke, and the campus endpoint works. Record the recovery time and the final URL.

## 6. Validate the runbook

- **Scale-down rehearsal.** In a disposable tenant, create two container hosts and put a workload on one. Verify plan mode lists only the empty host as a candidate. Apply to the empty host and verify that its VM is gone. Apply to the occupied host and verify that the command exits with an error. A volume on a test host should also prevent deletion.
- **Rejoin rehearsal.** With a disposable guest on a test spoke, stop that spoke from its owning PC. Wait for `NotReady` on the main PC. Start the same spoke and verify the original guest and endpoint return. Record the before and after state. Keep the hub running.
- **Replacement rehearsal.** Use expendable data on a separate test spoke and practice the permanently lost procedure with a spare spoke. Verify the rebuilt app and restored data before retiring the original test resources.
