# Runbook: removing a laptop

For a laptop that suddenly disconnected or was lost, use the [recovery runbook](recover-laptop.md). The examples below use the spoke `hv102`.

## 1. Empty the spoke

1. On the main PC, from `cloud2023/vdc-cluster/`, save the initial state and note the guest VMs on the target spoke.

   ```bash
   sudo ./cluster.sh hubctl vms
   sudo ./cluster.sh hubctl nodes
   ```

2. Provide capacity on another `Ready` spoke and agree on a schedule with the affected tenants. Schedule a maintenance window if a single router or a stateful service has to be moved.
3. Move the workloads. This kit has no live migration.
   - **Stateless:** redeploy through their declarative mechanism and verify the traffic on the replacement.
   - **Stateful VMs:** back up the data and restore it on a replacement VM before you delete the old VM.
   - **Containers:** delete the old workloads through the CaaS, then let [scale-down](../scale-down/README.md) delete the empty container hosts.
4. Continue once the spoke has no guest VMs.

## 2a. Take it out temporarily

Run this on the PC where the spoke runs.

```bash
sudo ./cluster.sh ssh hv102 lab-agent leave
sudo ./cluster.sh stop hv102
```

### Rejoin

Start **the same VM**. After `leave`, the agent does not join automatically until it is told to.

```bash
sudo ./cluster.sh start hv102
sudo ./cluster.sh ssh hv102 lab-agent join
```

`start` may report that the join timed out on a spoke that was taken out on purpose. Once the VM is on, run `join` explicitly. If its address is not available yet in DHCP mode, open `sudo ./cluster.sh console hv102` and run `lab-agent join` inside the spoke. Finally, make sure `hubctl nodes` on the main PC shows the same name with status `Ready`.

## 2b. Remove it permanently

1. Make sure there are no guest VMs and check the backups. The following command **deletes the spoke VM's disk**. Run it on the PC where the spoke runs, and repeat it for every spoke on that laptop.

   ```bash
   sudo ./cluster.sh rm hv102
   ```

   If the hub can be reached, this command refuses a spoke that still has guest VMs and removes its membership from the hub.
2. If autostart is on for that laptop, turn it off with `sudo ./cluster.sh autostart off`.
3. For a WireGuard laptop, remove its peer from the main PC once all spokes on that laptop are empty. This example uses host ID 3.

   ```bash
   sudo ./cluster.sh host remote del 3
   ```

4. If the spoke still appears in `hubctl nodes`, delete it with `sudo ./cluster.sh hubctl node del hv102`.

## Verification

The spoke no longer appears in `hubctl nodes`, all tenant VMs are on other spokes, and the service URLs keep responding.
