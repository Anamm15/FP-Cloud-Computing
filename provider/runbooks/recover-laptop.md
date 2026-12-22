# Runbook: recovering a laptop

[`failover.py`](../recovery/README.md) automates recovery. The script waits for the grace period, records the incident, then recreates the lost guest VMs on a `Ready` spoke with the same name, address, campus ports, and floating IP. The default policy applies to all tenants. `provider/recovery/recovery.yaml` must exist (copy it from [`recovery.example.yaml`](../recovery/recovery.example.yaml)), and its `tenants:` entries are only needed for exceptions. When the old spoke comes back, the script stops the copies of VMs that have been replaced.

Use the manual steps below if the watcher is not running, a guest uses the `wait` policy, or an incident ends as `held/partial`. `./cluster.sh` commands are run from `cloud2023/vdc-cluster/` on the main PC, or from the bundle folder on the spoke's laptop.

## Determine the situation

```bash
sudo ./cluster.sh hubctl nodes
sudo ./cluster.sh hubctl vms
```

A spoke can be `NotReady` while its guest VMs are still registered. Note the routers and replicas that depend on that spoke, then test the affected URLs from the campus network.

## The laptop can still be recovered

1. Keep the spoke's disk and the guest VM registrations.
2. On the laptop where the spoke runs, check and restore the network, then see whether the spoke VM is on.

   ```bash
   sudo ./cluster.sh host show        # uplink or WireGuard handshake
   sudo ./cluster.sh net-up
   sudo ./cluster.sh mtu-check
   sudo ./cluster.sh list
   sudo ./cluster.sh start hv102      # only if the spoke is stopped
   ```

   The agent rejoins automatically unless the spoke was taken out earlier with `lab-agent leave`.
3. Wait for the `Ready` status, check `hubctl vms`, then verify the container hosts and applications in the portal. Guest VMs that are configured to run start again. VMs that were stopped on purpose have to be started through the portal or the Cloud API.
4. If guests were rebuilt on another spoke in the meantime and the watcher is not running, stop their old copies from the repository root.

   ```bash
   sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
     cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py fence hv102
   ```

## The laptop or its disk is permanently lost

1. **Isolate the old spoke** before you clean up registrations. Make sure the VM stays off or the laptop is disconnected from the underlay network. For a WireGuard laptop, remove the peer with `sudo ./cluster.sh host remote del HOST_ID`. Record the affected services, the addresses, and the available backups.
2. **Provide capacity.** [Add a replacement spoke](add-laptop.md). If the PaaS router still runs on another spoke, check whether traffic reaches the remaining replicas.
3. **Rebuild automatically where possible.** From the repository root, this command shows the list of guests and asks for confirmation. Add `--dry-run` to only see the plan.

   ```bash
   cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py evacuate hv102
   ```

4. **Or rebuild by hand**, with the agreement of the affected tenants.
   - Delete the records of the lost containers or stacks through the CaaS portal, then the container host records in the **Container hosts** menu. `scale-down.sh` cannot be used because it needs a host that can still be reached.
   - For IaaS VMs, delete the registration of the lost VM through the Cloud API or the portal and make sure the job finishes. Its disk may still be on the old spoke.
   - Apply the tenant's manifest again and restore the data from a backup. If the PaaS router is still running, run `paas scale APP COUNT` or apply the application manifest. If the router is lost, redeploy from the image and the saved configuration, then verify the new URL.
5. **Remove the membership** once no guest VMs are registered on the old spoke.

   ```bash
   sudo ./cluster.sh hubctl node del hv102
   ```

6. **If the old laptop comes back,** keep it isolated until the spoke VM has been rebuilt or the disks of the old guest VMs have been dealt with. Use an unused spoke identity while the replacement is still active. A WireGuard peer that was removed needs a new bundle.

## Verification

The replacement is `Ready`, the number of guest VMs and containers is correct, the PaaS replicas are on different spokes, and the campus endpoints work. Record the recovery time and the final URLs. For automatic recovery, `recovery_seconds` is in `provider/recovery/state/incidents/<ID>/incident.json`.

## Drills

- **Rejoining.** Create a test guest VM on a test spoke, then stop the spoke from the PC it runs on. Wait for `NotReady`, start the same spoke, and make sure the guest VM and its original endpoint are available. If the watcher is on, reconnect before the grace period ends. Keep the hub running.
- **Replacement.** Use disposable data on a separate test spoke. Practice recovery from a permanent loss with a spare spoke, then verify the applications and data before you shut down the old test resources. [Failover rehearsal steps](../recovery/README.md#6-rehearsal-on-the-cluster)
