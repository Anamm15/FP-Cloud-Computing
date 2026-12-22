# Runbook: adding a laptop or a spoke

Commands on the main PC are run from `cloud2023/vdc-cluster/`. Commands on the new laptop are run from the folder where the bundle was extracted.

## Adding a spoke on a host that is already registered

```bash
sudo ./cluster.sh spoke add 1
```

The main PC can run several spoke VMs.

## Adding a new laptop

The laptop needs nested KVM. Choose a host ID that is not in use (2–254).

### Over WireGuard (Wi-Fi or the campus network)

The new laptop must be able to reach UDP `45820` on the main PC and have `wireguard-tools`.

1. **Main PC.** Make a bundle just for that laptop. This example uses ID 3.

   ```bash
   sudo ./cluster.sh host export vdc-host-pc3.tar --remote 3
   ```

2. Copy the bundle privately. It contains the join token, the lab SSH key, and the WireGuard key. Do not commit it to Git.
3. **New laptop.** Extract it, initialize, and start the spoke.

   ```bash
   mkdir vdc-cluster && tar xf vdc-host-pc3.tar -C vdc-cluster && cd vdc-cluster
   sudo ./cluster.sh host init 3 --wg <hub_ip>
   sudo ./cluster.sh net-up
   sudo ./cluster.sh mtu-check
   sudo ./cluster.sh spoke add 1
   sudo ./cluster.sh autostart on     # optional: the spoke comes back after a laptop reboot
   ```

[Remote host guide](../../cloud2023/vdc-cluster/README-remote-autostart.md)

### By cable

Use a switch or VLAN dedicated to the cluster, and an uplink interface without an IP address. On the main PC run `sudo ./cluster.sh host export`, copy `vdc-host-bundle.tar` securely, then extract it into an empty directory on the new laptop. This example uses ID 2 and `enp2s0`.

```bash
sudo ./cluster.sh host init 2 enp2s0
sudo ./cluster.sh net-up
sudo ./cluster.sh mtu-check
sudo ./cluster.sh spoke add 1
```

[Setups with more than one PC](../../cloud2023/vdc-cluster/README.md#more-than-one-pc)

## Verification

From the main PC:

```bash
sudo ./cluster.sh host remote list     # WireGuard only: latest handshake
sudo ./cluster.sh hubctl nodes         # the new spoke must be Ready
```

Check the free RAM. If you need to prove placement and tenant connectivity, create a test guest VM through the portal or the Cloud API, then delete it the same way once the check passes.

If there is no handshake, check the main PC's address, client isolation on the access point, and the firewall for UDP `45820`. If there is a handshake but `mtu-check` fails, check the VXLAN path and the MTU before you create a spoke.
