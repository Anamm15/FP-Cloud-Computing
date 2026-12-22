# Cloud Computing Final Project Guide

Start with a two-laptop cluster, then set up the IaaS, the container service, provider operations, the PaaS, and the VDC Notes SaaS application. Run the commands from the repository root unless a step names another directory. Replace `<hub_ip>` with the hub laptop's Wi-Fi address, and use accounts and tenant names meant for testing.

## Phase 1 — Hub and Spoke 1 over Wi-Fi

WireGuard uses UDP `45820` on the hub laptop. VXLAN inside the tunnel connects the `br-under` bridges of both laptops. The Wi-Fi interface remains an ordinary IP connection.

| Laptop | Host ID | Example Wi-Fi IP | `br-under` | WireGuard | VM |
| --- | ---: | --- | --- | --- | --- |
| Hub | 1 | `<hub_ip>` | `10.20.1.1` | `10.19.0.1` | `hub` · `10.20.0.2` |
| Spoke 1 | 2 | `10.8.76.206` | `10.20.2.1` | `10.19.0.2` | `hv201` · `10.20.2.101` |

Use two Ubuntu/Debian x86-64 laptops on a private Wi-Fi network that allows clients to communicate with each other. Make sure `/dev/kvm` is available and nested KVM is on (`Y` or `1` in `/sys/module/kvm_intel/parameters/nested`, or its equivalent in `kvm_amd`). Packer must be available through `sudo` on the hub laptop. Use `ip route` to check that networks already in use do not overlap with `10.20.0.0/16` or `10.19.0.0/24`.

On both laptops, install the dependencies and check the Wi-Fi IP.

```bash
sudo apt update
sudo apt install -y qemu-system-x86 qemu-utils socat iproute2 tcpdump \
  iptables iputils-ping wireguard-tools openssh-client
ip -4 -br addr
ls -l /dev/kvm
```

**Hub laptop.** For a new installation, open [`provider/cluster.conf`](provider/cluster.conf) and set `HUB_SCHEDULABLE=no` before the build so that guests run on the spokes. Keep the existing address and MTU settings (`UNDERLAY_MTU=1500` and `TENANT_MTU=1450`). Run the following from the repository root.

```bash
cd cloud2023/vdc-cluster
sudo ./cluster.sh host init 1
sudo ./cluster.sh init
sudo ./cluster.sh build
sudo ./cluster.sh up
```

```bash
sudo ./cluster.sh host export vdc-host-pc2.tar --remote 2
sudo ./cluster.sh host export vdc-host-pc3.tar --remote 3
sudo ./cluster.sh host export vdc-host-pc4.tar --remote 4
sudo ./cluster.sh host export vdc-host-pc5.tar --remote 5

sudo chown "$USER:$(id -gn)" vdc-host-pc2.tar
sudo chown "$USER:$(id -gn)" vdc-host-pc3.tar
sudo chown "$USER:$(id -gn)" vdc-host-pc4.tar
sudo chown "$USER:$(id -gn)" vdc-host-pc5.tar
chmod 600 vdc-host-pc2.tar
chmod 600 vdc-host-pc3.tar
chmod 600 vdc-host-pc4.tar
chmod 600 vdc-host-pc5.tar

sudo ./cluster.sh net-up
```

Copy the bundle privately to the user's home directory on the Spoke 1 laptop. The bundle contains the spoke image, the join token, the lab SSH key, and the WireGuard key. Store it with permission `600` and do not commit it to Git.

**Spoke 1 laptop.** Extract the bundle into a new directory. `host init` uses the hub laptop's Wi-Fi IP as the endpoint.

```bash
sudo ./cluster.sh host init 2 --wg <hub_ip>
sudo ./cluster.sh net-up
sudo ./cluster.sh mtu-check
sudo ./cluster.sh spoke add 1
```

**Check from the hub laptop** in `cloud2023/vdc-cluster/`.

```bash
sudo ./cluster.sh host remote list
sudo ./cluster.sh hubctl nodes
```

Host `2` must have a recent handshake. `hub` and `hv201` must be `Ready`. If there is no handshake, check the hub's Wi-Fi IP, client isolation on the access point, and UDP `45820`. If there is a handshake but `mtu-check` fails, check the VXLAN path and the MTU before you create a spoke. In later sessions, use `sudo ./cluster.sh shutdown` before you switch off a laptop and `sudo ./cluster.sh boot` to start the cluster again. [WireGuard and autostart guide](cloud2023/vdc-cluster/README-remote-autostart.md)

## Phase 2 — Cloud API and IaaS portal

### Install and start the Cloud API

Run the API on the hub laptop once `hv201` is ready. Make sure `CLOUD_TUNNELS=yes` is set in `provider/cluster.conf` so that the Quick Tunnel feature is available.

```bash
sudo apt install -y python3-venv redis-server curl jq xorriso
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud install)
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud start)
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud status)
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud admin)
```

### Set up cloudflared

`cloud install` sets up `cloud2023/vdc-cluster/state/cloud/bin/cloudflared` for the Cloud API. If that binary is available, continue with registering the catalog. To install the system package by hand on Debian or Ubuntu, run the following commands on the hub laptop. The Cloud API looks for `cloudflared` in `PATH` if the cluster's copy is not available. [Cloudflare's official package repository](https://pkg.cloudflare.com/index.html#any-debian-based-distribution-recommended)

```bash
sudo apt-get update
sudo apt-get install -y curl ca-certificates
sudo install -d -m 0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg \
  | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
printf '%s\n' 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' \
  | sudo tee /etc/apt/sources.list.d/cloudflared.list >/dev/null
sudo apt-get update
sudo apt-get install -y cloudflared
cloudflared --version
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud restart && sudo ./cluster.sh cloud status)
```

### Register the catalog and start the portal

Open Swagger at `http://<hub_ip>:36100/docs`. Get the `access_token` of a provider account from `POST /auth/token`, then enter the token when asked. The `--with-container-host` option also builds and registers `dock-alpine-322`, a VM image that already contains Docker, Docker Compose, and all container images in the catalog. The first build needs internet on the hub laptop and `sudo` access to register the image with the hub. Run this command as an ordinary user.

```bash
read -rsp 'Provider token: ' TOKEN
printf '\n'
TOKEN="$TOKEN" ./provider/catalog/scripts/apply.sh --with-container-host
unset TOKEN
```

Start the portal in a separate terminal on the hub laptop, from the repository root.

```bash
read -rp 'Hub laptop Wi-Fi IP: ' hub_ip
python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api "http://$hub_ip:36100"
```

Open `http://<hub_ip>:8080/`. Sign in as the provider to see the nodes and create a test tenant. Sign in as a consumer of that tenant, then create a VM `demo-iaas` with flavor `lab-micro` and image `alpine-322`. Wait until the VM is `running`, then check the inventory with `(cd cloud2023/vdc-cluster && sudo ./cluster.sh hubctl vms)`. [Cloud API](cloud2023/vdc-cluster/cloud/README.md) · [Portal](cloud2023/vdc-portal/README.md)

## Phase 3 — Service catalog and Container as a Service

Make sure the `dock-alpine-322` image was registered in Phase 2. If it was not, run the following commands from the repository root on the hub laptop. Packer uses `xorriso` to make the cloud-init CD while it builds the image. The preparation script is run as an ordinary user and calls `sudo` when it needs to reach the hub.

```bash
sudo apt install -y xorriso
./provider/catalog/scripts/prepare-container-host.sh
```

Run the Container API on the hub laptop, from the repository root, in its own terminal. The `--check` command below checks the connection to the Cloud API and prepares the add-on's SSH key. The second command runs the service at `127.0.0.1:8091`.

```bash
./provider/catalog/scripts/start-containers.sh --api http://127.0.0.1:36100 --check
./provider/catalog/scripts/start-containers.sh --api http://127.0.0.1:36100
```

From another terminal on the hub laptop, check the Container API. Continue once this command returns HTTP 200 with the body `{"ok": true}`.

```bash
curl -fsS http://127.0.0.1:8091/health
```

Stop the Phase 2 portal in its terminal, then start it again with the meter configuration and the containers add-on.

```bash
python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api http://<hub_ip>:36100 \
  --meter-config provider/meter/metrics.json \
  --addon containers=http://127.0.0.1:8091
```

Before you create a container, check that the portal can forward requests to the Container API. Run this from another terminal on the hub laptop.

```bash
curl -i http://127.0.0.1:8080/addon/containers
```

In the provider portal, choose the **Student** quota to test one container host, or **Developer** or **Project** to test several. One `lab-container` container host needs a free quota of 1.5 GiB RAM, 2 vCPUs, 15 GB of disk, and one VM slot. The host leaves 1,280 MiB of RAM for containers after reserving 256 MiB for Alpine and Docker. Images outside the catalog need registry access from the VM, or an image archive in the add-on's cache.

In the consumer portal, open **Containers → Run a container** and choose `nginx:alpine`, flavor `ctr-micro`, and container port `80`. Choose campus access if you want to test from another laptop and port quota is available. Make sure the job finishes, the container is `running`, and the Nginx page opens from the network that matches its access mode. [Service catalog](provider/catalog/README.md) · [Container API](cloud2023/vdc-containers/README.md)

## Phase 4 — Metering and provider operations

### 4.1 Metering and invoices

The Cloud API charges for the hours of VMs that use a flavor in `provider/catalog/vm/flavors.json`. The add-on meter records Rp25 per vCPU-hour allocated to running containers and Rp10 per open tunnel-hour. With the Cloud API, Container API, and portal from Phase 3 running, run the following from the repository root. Prepare a provider account for the meter and enter the name of the account you use.

```bash
read -rp 'Provider account for the meter: ' VDC_METER_USER
read -rsp 'Meter password: ' VDC_METER_PASSWORD
printf '\n'
export VDC_METER_USER VDC_METER_PASSWORD


python3 provider/meter/vdc_meter.py --check --tenant test
python3 provider/meter/vdc_meter.py
```

To turn on duration metering for a deployment that is already running, restart the Cloud API with `(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud restart)`, then restart the Container API and the portal with the Phase 3 commands. Run the meter with the provider account as above and keep one meter process running.

Container vCPU-hours are the running seconds according to Docker multiplied by the allocated vCPUs. Tunnel-hours are the seconds from the moment a tunnel is opened until it is closed or expires. Both are recorded every 15 seconds by default. For example, a 0.5 vCPU container that runs for 30 seconds gives 0.004167 vCPU-hour, and one tunnel that is open for 30 seconds gives 0.008333 tunnel-hour. `--check` shows the duration usage that has not been recorded yet and an interval preview for metrics such as disk. Only the meter process saves add-on samples for invoices. The portal and the meter must use the same configuration file. In the tenant portal, open **Billing → Overview** to see the quantity, rate, and cost of each add-on metric for the current month, or **Billing → Reports** to choose another period. **Billing → Invoices** shows the VM costs and a summary of all add-on metrics recorded per month. Open an invoice's details to see the usage, rate, and cost of each resource, and the CSV in `IDR`. Disk and other sampled metrics still use a five-minute interval by default. Billing periods use UTC. [Metering and the billing smoke test](provider/meter/README.md#billing-and-metering)

### 4.2 Public web access with Cloudflare Quick Tunnel

Use a Quick Tunnel to demonstrate one HTTP service from a tenant VM to a device outside the campus network. The Cloud API runs `cloudflared` on the hub laptop and forwards requests from a temporary HTTPS URL to the guest's private IP. Use a test page without sensitive data, because anyone who gets the URL can open it. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

1. **Prepare a test tenant.** Make sure the Cloud API and [cloudflared from Phase 2](#set-up-cloudflared) are ready. In the provider portal, give the test tenant at least one tunnel slot. The **Developer** profile provides one slot and **Project** provides two.
2. **Run a test page.** In the consumer portal, register an SSH key before you create the VM `demo-tunnel` with flavor `lab-basic` and image `debian-12`. Once the VM is `running`, log in with the SSH command from the **Connect** page. Run this **inside the VM** and leave the process running during the test.

   ```bash
   mkdir -p ~/tunnel-demo
   printf 'VDC Phase 4 tunnel OK\n' > ~/tunnel-demo/index.html
   python3 -m http.server 8080 --bind 0.0.0.0 --directory ~/tunnel-demo
   ```

3. **Open the tunnel.** In the consumer portal, choose **Tunnels → Publish a port**, then select `demo-tunnel`, protocol `http`, port `8080`, and a duration of `1` hour. Alternatively, from the repository root on the hub laptop, use a consumer token from `POST /auth/token` and run the following commands.

   ```bash
   export VDC_API=http://127.0.0.1:36100
   read -rsp 'Consumer token: ' TOKEN
   printf '\n'
   export TOKEN
   ./provider/catalog/scripts/tunnel.sh open demo-tunnel 8080 1
   ```

4. **Test it and check the meter.** Copy the `url` value from the result of opening the tunnel. Open the URL on a device that uses mobile data. The page must show `VDC Phase 4 tunnel OK`. In the portal, open **Tunnels** to see the port, the expiry time, and the hourly rate. Let the Phase 4.1 meter record its duration. In the tenant portal, open **Billing → Invoices** and choose the current month. A tunnel that is really open for 30 seconds adds about 0.0083 tunnel-hour and Rp0.0833 to the **Public tunnels** line.
5. **Close the tunnel.** Use the **Close tunnel** button in the portal, or run `./provider/catalog/scripts/tunnel.sh list` to find the `id` and then `./provider/catalog/scripts/tunnel.sh close ID`. Make sure the ID is gone from the list and the public URL stops serving the page. Then stop the HTTP process in the VM with `Ctrl+C` and run `unset TOKEN` in the hub laptop's terminal.

If the URL does not respond yet, run `curl -fsS http://VM_PRIVATE_IP:8080/` on the hub laptop to make sure the page can be reached. If the origin responds but the tunnel fails, check the logs in `cloud2023/vdc-cluster/state/cloud/tunnels/`. Cloudflared needs outbound access to Cloudflare on UDP `7844` for QUIC or TCP `7844` for HTTP/2. If the network only allows TCP on that port, set `CLOUD_TUNNEL_PROTOCOL=http2` and restart the Cloud API. [Cloudflare firewall guide](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/)

### 4.3–4.4 Scale-down and spoke recovery

1. Use the runbooks for [adding a laptop](provider/runbooks/add-laptop.md) and [onboarding a tenant](provider/runbooks/onboard-tenant.md). Verify the `Ready` status, the capacity, and access to the services from a tenant account.
2. Reduce the workload's replicas first. With a suitable provider or consumer `TOKEN` in the environment, run `./provider/scale-down/scale-down.sh --tenant tenant-a` from the repository root to see the candidates. Once you are sure a host is empty and healthy, run the `--apply HOST_NAME` mode on it. Confirm that the job is `finished`, the VM is gone from the inventory, and the remaining applications still respond.
3. For planned maintenance, move or rebuild the guests on another spoke after you have prepared capacity and backups. Once there are no guests left, run `lab-agent leave` and then stop the spoke from its own laptop. When it returns, start the same VM, run `lab-agent join`, then check for `Ready` from the hub laptop.
4. During a temporary loss of connection, keep the disks and the guest registrations. Check the handshake and recover the same spoke. If the disk is permanently lost, isolate the old spoke, restore the workloads from manifests and backups on a replacement spoke, then verify the service URLs. Follow the order for cleaning up registrations and recovering in the [laptop recovery runbook](provider/runbooks/recover-laptop.md).
5. **Automatic recovery.** Run the `failover.py` watcher on the hub laptop so that guests of a spoke that stays disconnected past the grace period are rebuilt on another spoke with the same name, address, campus ports, and floating IP. The watcher also stops stale copies when the old spoke reconnects. The rebuild uses the lab's IaC: `vdc.py apply` for VMs, the CaaS for containers, and automatic PaaS reconciliation from the tenant's inventory. The PaaS PostgreSQL is restored from the latest valid backup; a recreated CaaS router may get a new campus port. Prepare `recovery.yaml`, then see the plan with `cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py status`. [Automatic recovery guide](provider/recovery/README.md)

## Phase 5 — Acceptance test

## Phase 6 — PaaS and application pipelines

Use the Cloud API and Container API from the earlier phases. For the two-replica demo, prepare two `Ready` spokes on two different physical hosts. Two `lab-container` VMs need a free quota of 3 GiB RAM, 4 vCPUs, 30 GB of disk, and two VM slots. Leave one campus port free for the application router.

### Start the PaaS API and the portal

**PaaS terminal on the hub laptop.** Create the Python environment and install the dependencies once.

```bash
python3 -m venv paas/.venv
paas/.venv/bin/python -m pip install -r paas/requirements.txt
```

Enter the portal URL that consumers use, for example `http://<hub_ip>:8080` or the HTTPS URL of a reverse proxy. Leave the PaaS API running in this terminal.

```bash
read -rp 'Consumer portal URL: ' portal_url
paas/.venv/bin/python paas/api/server.py --public-url "$portal_url"
```

PaaS deployments from a customer account use autoscaling right away, following the provider's configuration. The Cloud API issues a worker token that is only valid in the application's tenant, and customers get the load test results through the CLI. [Autoscaling guide for clients](paas/README.md#rps-based-autoscaling)

**Portal terminal on the hub laptop.** Stop the Phase 3 portal with `Ctrl+C`, then start it again with the PaaS add-on and the same meter configuration.

```bash
read -rp 'Hub laptop Wi-Fi IP: ' hub_ip
python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api "http://$hub_ip:36100" \
  --meter-config provider/meter/metrics.json \
  --addon containers=http://127.0.0.1:8091 \
  --addon paas=http://127.0.0.1:8093
```

### Install the consumer CLI

On a client that can reach the portal and the campus application URLs, you need Python 3, `curl`, and `jq`. Enter the same portal URL as in the PaaS terminal. Check the health endpoint before you download the CLI, then log in with a consumer account of the test tenant.

```bash
read -rp 'Consumer portal URL: ' portal_url
portal_url="${portal_url%/}"
curl -fsS "$portal_url/addon/paas/health"
mkdir -p "$HOME/.local/bin"
curl -fsS "$portal_url/addon/paas/client" -o "$HOME/.local/bin/paas"
chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"
paas login "$portal_url"
```

### Deploy and check two replicas

In the same client terminal, deploy Nginx, increase the number of replicas, then show where they were placed.

```bash
paas deploy demo nginx:alpine
paas scale demo 2
paas list demo | jq '.[0] | {url, replicas}'
```

Make sure both replicas are `running` with different `physical_host_id` values. Test the URL that is shown, and save the HTTP 200 result together with that JSON.

```bash
demo_url=$(paas list demo | jq -er '.[0].url')
curl -fsS --max-time 15 -o /dev/null -w 'HTTP %{http_code}\n' "$demo_url/"
```

Use separate tenants for the CLI demo and for each pipeline. If capacity is limited, run the demos one after another. After testing, delete the test application with `paas delete demo` and release the empty container hosts as described in Phase 4. [PaaS acceptance test](paas/README.md#customer-acceptance-test)

### Verify the pipelines

| Pipeline | Configuration | Results to check |
| --- | --- | --- |
| [Provider infrastructure](.github/workflows/paas-infra.yml) | Runner `vdc`, variables `VDC_API` and `VDC_PORTAL`, secrets `VDC_USER` and `VDC_PASS` for the infrastructure tenant | A PR from the same repository shows the plan. Merging to `main` runs the apply and checks for `changed=0` on the second apply. The campus URL answers and the replicas are spread over two physical hosts. |
| [Customer application](paas/customer/.github/workflows/application.yml) | A separate application repository, runner `vdc`, variable `PAAS_ENDPOINT`, secrets `VDC_USER` and `VDC_PASS` for the customer tenant, and a GHCR image that the container hosts can pull | A push to `main` runs lint and unit tests, publishes an image tagged with the commit, then deploys to staging and production. `/` and `/health` must respond. If the production rollout fails and there is an earlier release, the workflow restores the previous image. |
| [VDC Notes SaaS application](https://github.com/Anamm15/vdc-notes/blob/main/.github/workflows/ci-cd.yml) | The separate SaaS repository `Anamm15/vdc-notes`, a `vdc` runner that is registered in that repository and has Docker, and the environments `notes-staging` and `notes-production` with `PAAS_ENDPOINT`, `VDC_USER`, `VDC_PASS`, `SESSION_SECRET`, and `METRICS_TOKEN` | A push to `main` runs the tests, publishes `saas:<commit-sha>`, deploys `saas-staging` with a smoke test of `/health` and `/login`, then does a rolling update of `saas`. A failed production smoke test triggers a rollback to the previous image. [SaaS CI/CD guide](saas/deploy/README.md) |

Record the HTTP results from a campus client, the two `physical_host_id` values, the pull request plan, and the recap of the second apply as verification evidence. [PaaS pipeline guide](paas/README.md#cicd)

The lab guide has IaC exercises for [planning and applying three VMs](cloud2023/iac-lab/README.md#the-declarative-way-say-what), [MySQL, a website, and phpMyAdmin](cloud2023/iac-lab/README.md#example-3-a-database-and-a-website-bash-vs-ansible), and [IaaS CI/CD](cloud2023/iac-lab/README.md#example-4-cicd-for-example-3).

## Phase 7 — VDC Notes SaaS

VDC Notes is a Next.js application with its own customer accounts. Customers sign up through VDC Notes, while the deployment operator logs in to the CLI with a PaaS consumer account. The Nginx router forwards campus traffic to replicas of the image built from [`saas/`](saas/README.md) on port 8080. A PostgreSQL 16 container stores the account and notes data for all application replicas.

### Verification status

Lint, type checking, the Next.js build, and the 16 unit tests of VDC Notes pass on Node.js 22. The local portal returns HTTP 200 for the PaaS health check and the CLI download. Twelve PaaS tests and a CLI → PaaS → Ansible simulation pass with a fake Cloud API and CaaS. The simulation covers repeated storage creation, injecting `DATABASE_URL`, scaling, and deleting an application while keeping its database.

End-to-end deployment in a campus tenant still has to be verified. The local consumer session was refused, and an anonymous GHCR manifest check for commit `b895a1c` got a `denied` response. Use a valid consumer session and an image that the container hosts can pull to run the acceptance test below.

### 1. Prepare the PaaS and log in as a consumer

On the hub laptop, make sure the Cloud API, Container API, portal, and PaaS add-on from Phases 3 and 6 are running. For the first test, use a test tenant with one `Ready` spoke, quota for one `lab-container` VM if it has no host yet, capacity for the router, a replica, and PostgreSQL, and one free campus port. For two replicas, prepare two spokes on different physical hosts and quota for two `lab-container` VMs. The container hosts need access to the image registry.

On a client that can reach the portal and the campus URLs, you need Python 3, `curl`, `jq`, and `openssl`. Run the following steps from the repository root.

```bash
read -rp 'Consumer portal URL: ' VDC_PORTAL
VDC_PORTAL="${VDC_PORTAL%/}"
curl -fsS "$VDC_PORTAL/addon/paas/health"
mkdir -p "$HOME/.local/bin"
curl -fsS "$VDC_PORTAL/addon/paas/client" -o "$HOME/.local/bin/paas"
chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"

read -rp 'SaaS tenant username: ' VDC_USER
read -rsp 'SaaS tenant password: ' VDC_PASS
printf '\n'
export VDC_PORTAL VDC_USER VDC_PASS
printf '%s\n' "$VDC_PASS" | paas login "$VDC_PORTAL" "$VDC_USER" --password-stdin
paas list
```

`paas list` must succeed. The response `[]` means the tenant has no applications yet.

### 2. Prepare the VDC Notes image

For a manual deployment, **choose A or B**, then run the check in C. Both options set `notes_image` to an image address in the GitHub Container Registry (GHCR). The deploy command in step 4 uses this variable to decide which image the PaaS will run.

#### A. Use an image that is already published

On GitHub, open **Actions → Notes SaaS** and choose a run whose `publish` job succeeded. Use the format `ghcr.io/owner/repo/saas:COMMIT_SHA`, where `owner/repo` is the repository that ran the workflow, in lowercase, and `COMMIT_SHA` is the full SHA of that run's commit.

Run the following command in the Bash terminal that you will use for the deployment in step 4. When the prompt appears, paste the full image address and press Enter. `read -rp` shows a prompt and stores the answer in the `notes_image` variable of that terminal. The image is already on GHCR, so go straight to C.

```bash
read -rp 'VDC Notes image reference: ' notes_image
```

#### B. Build and publish your own image

Use this option if the image for the commit you want to deploy is not on GHCR yet. Run the following block from the root of a checkout of the `Anamm15/vdc-notes` repository at that commit (not from the copy in `saas/`, because the image tag uses that repository's SHA), on a machine with Docker access. When the prompt appears, enter `owner/repo` in lowercase, for example `anamm15/vdc-notes`.

The block builds `notes_image` with the SHA from `git rev-parse HEAD`, checks the access to Docker, then builds the image from the root of that repository. After that, `docker login ghcr.io` authenticates a GitHub account that may publish, and `docker push` uploads the image to the address stored in `notes_image`. When Docker asks for a password, enter a classic PAT with the `write:packages` scope. [GitHub Container Registry guide](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

```bash
read -rp 'GitHub repository (e.g. anamm15/vdc-notes): ' ghcr_repo
if [[ $ghcr_repo =~ ^[a-z0-9-]+/[a-z0-9._-]+$ ]]; then
  notes_image="ghcr.io/$ghcr_repo/saas:$(git rev-parse HEAD)"
  docker info --format '{{.ServerVersion}}' &&
    docker build --label "org.opencontainers.image.source=https://github.com/$ghcr_repo" \
      -t "$notes_image" . &&
    docker login ghcr.io &&
    docker push "$notes_image"
else
  printf '%s\n' 'Enter owner/repo in lowercase, for example anamm15/vdc-notes.' >&2
fi
```

If `docker info` gets `permission denied` on `/var/run/docker.sock`, use an account that already has Docker access. On a Linux lab machine whose socket belongs to the `docker` group, the machine's admin can add the account with `sudo usermod -aG docker "$USER"`. Log out of the Linux session and back in, then repeat `docker info` before the build.

#### C. Check access to the image before deploying

After A or B, run the following block in a terminal that has the Docker CLI and `notes_image` set. The block checks whether GHCR serves the manifest of that tag anonymously. Docker uses an empty temporary configuration so that the check runs without credentials. A successful check ends without output, because the manifest is sent to `/dev/null`. If GHCR returns `denied`, check the tag and the package's visibility. The container hosts must be able to pull the image anonymously. [Access to GHCR packages](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#about-the-container-registry)

```bash
(
  registry_config=$(mktemp -d)
  trap 'rmdir "$registry_config"' EXIT
  docker --config "$registry_config" manifest inspect "$notes_image" >/dev/null
)
```

Once the check succeeds, continue with step 3. If you switch to another machine or open a new Bash terminal for step 4, run the `read -rp` command from option A again and enter the same image address.

### 3. Create the PostgreSQL storage container

```bash
export PAAS_STORAGE=notes
paas storage create "$PAAS_STORAGE"
```

Wait until the job finishes and the output shows `engine: postgresql`, `container: paasdb-notes`, and `state: running`. The PaaS creates a container from `postgres:16-alpine` with 0.5 vCPU and 256 MB RAM. The CaaS maps container port 5432 to a host port on the tenant's internal network. Running the same command again reuses the existing container and credentials. The script `bash saas/deploy/setup-database.sh` can also do this step together with the login. [PaaS PostgreSQL storage](paas/README.md#postgresql-storage)

### 4. Deploy the application with a storage binding

```bash
bash saas/deploy/deploy.sh saas "$notes_image" "$PAAS_STORAGE"
```

The script creates the storage if needed, then runs `paas deploy saas IMAGE --port 8080 --storage notes`. On the first deployment it also passes a temporary JSON file through `--env-file` with `SESSION_SECRET` and `METRICS_TOKEN`; later deployments keep the values that are already active. `METRICS_TOKEN` is stored in `saas/deploy/.secrets/metrics-token` for metering. `SESSION_SECRET` is random unless you set it in the environment first, and it is not saved. The PaaS picks the storage of the logged-in tenant and injects `DATABASE_URL` into every replica. [VDC Notes deployment guide](saas/README.md#6-deploying-from-an-empty-tenant-phase-7-point-1)

### 5. Verify the application, customer isolation, and persistence

On a campus client, check that one replica is `running` and that the image shown matches the tag you chose. The `/` endpoint tests access to the application. The `/health` endpoint must answer HTTP 200 with the body `ok` after a successful query to PostgreSQL.

```bash
paas list saas | jq '.[0] | {url, replicas}'
notes_url=$(paas list saas | jq -er '.[0].url')
curl -fsS --max-time 15 -o /dev/null -w 'HTTP %{http_code}\n' "$notes_url/"
curl -fsS --max-time 15 "$notes_url/health"
python3 saas/tests/check_isolation.py "$notes_url"
```

The result `PASS` proves that the two test accounts can only see their own notes. Requests to read, change, or delete another account's note must get HTTP 404. If the application fails, use `paas logs saas`. If `/health` returns 503, check the status and logs of `paasdb-notes` in the CaaS portal.

To prove persistence, create a note with a test account in the browser. With two physical hosts available, add a replica and check that the URL stays the same, both replicas are `running`, and the `physical_host_id` values differ.

```bash
paas scale saas 2
paas list saas | jq -e --arg url "$notes_url" '
  .[0] | .url == $url and (.replicas | length) == 2
  and all(.replicas[]; .state == "running" and .physical_host_id != null)
  and ([.replicas[].physical_host_id] | unique | length) == 2
'
```

Open the note again. To test a storage restart in the test tenant, choose **Containers → Restart** on `paasdb-notes`. Once `/health` returns HTTP 200 again, log back in and make sure the same note can still be read. Rolling out, scaling, and deleting the application keep PostgreSQL. The storage is on the database host and still needs backups for recovery if the container, disk, or spoke is lost.
