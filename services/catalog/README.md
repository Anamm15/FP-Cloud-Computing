# Service catalog

`flavors.json`, `images.json`, and `quotas.json` define the VM catalog. The container service
uses `container-flavors.json`, `container-images.json`, and `container-host.json`.

## Run the Container API and portal

The Cloud API must be running on the lab PC with the VM catalog applied. The container service
uses a `lab-container` VM with `dock-alpine-322` for each new host. Each host needs 1536 MiB of
RAM, 2 vCPUs, 15 GB of disk, and one VM slot. The service reserves 256 MiB for Alpine and
Docker, leaving 1280 MiB for containers. That fits a `ctr-large` database and a `ctr-basic`
container together. The service allows up to four hosts per tenant, subject to tenant quota
and cluster capacity. With no other VMs, Student has quota for one host, Developer for two,
and Project for three.

For a fresh deployment, run `./services/catalog/apply.sh --with-container-host` with a provider
token. The installer uses Packer, QEMU, and `xorriso` (or `mkisofs`) on the lab PC to build the
VM image from the catalog's `alpine-322` base. The build installs Docker and Compose and pulls
the images listed in `container-images.json`. It needs internet access during the build and
uses `sudo` to register the completed image with the hub. Run the installer as your lab user.
On an existing deployment that already has the `lab-container` flavor, run
`./services/catalog/prepare-container-host.sh` directly, then restart the catalog launcher.
Rerunning preparation reuses the registered image, or a matching local build after a hub reset.

| VM flavor | vCPU | RAM (MiB) | Disk (GB) | Typical use |
| --- | ---: | ---: | ---: | --- |
| `lab-micro` | 1 | 512 | 5 | Alpine utilities and lightweight VM labs |
| `lab-basic` | 1 | 1024 | 10 | Debian cloud guests and general VM labs |
| `lab-container` | 2 | 1536 | 15 | Default Alpine Docker host |
| `lab-standard` | 2 | 2048 | 20 | VM workloads that need more RAM and disk |

| Container flavor | vCPU limit | RAM (MiB) | Typical use |
| --- | ---: | ---: | --- |
| `ctr-micro` | 0.25 | 128 | Nginx and lightweight test containers |
| `ctr-basic` | 0.5 | 256 | HTTP servers and small caches |
| `ctr-standard` | 0.75 | 512 | Python and Node runtimes |
| `ctr-large` | 1 | 1024 | PostgreSQL and other memory-heavy containers |

Run these commands from the repository root, in separate terminals:

```bash
./services/catalog/start-containers.sh --check
./services/catalog/start-containers.sh
python3 vdc-portal/portal.py --meter-config vdc-portal/metrics.json --addon containers=http://127.0.0.1:8091
```

The add-on listens on loopback. Users reach it through the portal and sign in with their
Cloud API tenant account. In **Containers → Run a container**, the image selector groups
images by category and selects the recommended flavor. Tenants can choose another flavor.
New hosts created from `dock-alpine-322` can start the preloaded catalog images without
tenant internet access. Other images use the cache below or are pulled from their registry.

Automatic scale-down starts by default (30 seconds idle, checks every 30 seconds).
No provider username/password is needed; the add-on creates a private local worker
identity and uses the Cloud API's scoped verified scale-down endpoint. Restart the
Cloud API after updating to this version. Use `--idle-seconds 0` to disable the
worker. [Provider runbook](../../provider/runbook.md#3-scale-down-an-empty-container-host)

### Local cache

`cache_dir` in `container-host.json` is relative to the catalog directory. The add-on copies
cached artifacts from the lab PC to each new VM over its provisioning SSH connection.
Keep the cache in the service's ignored `state/` directory.

- `apk/3.22-x86_64.tar` contains signed Alpine packages at the archive root. Build it for the
  configured host image using the matching Alpine repositories. Include Docker, Docker Compose,
  `docker-openrc`, `ca-certificates`, and dependencies missing from the base image.
- `images/<sha256>.tar` contains a Docker image archive. The filename is the SHA-256 of the
  literal catalog image reference with no trailing newline. To refresh a cached image on
  a machine with Docker, pull the tag and save it with its original tag, then copy the archive
  to the lab PC cache.

```bash
image=nginx:alpine
key=$(printf '%s' "$image" | sha256sum | cut -d ' ' -f1)
docker pull --platform linux/amd64 "$image"
docker save -o "$key.tar" "$image"
```

## Provision from the terminal

With `TOKEN` set to a tenant user's Cloud API token, run:

```bash
./services/catalog/run-container.sh web nginx:alpine --port 80
./services/catalog/run-container.sh test-shell alpine:3.22 ctr-basic -- sleep 3600
```

The first call uses `ctr-micro`, the recommendation for Nginx. Ports default to internal
tenant access. For campus access, add `--expose ports` and make sure quota is available.
The script waits for the job and prints the resulting container and port mappings.
Use `--env-file path/to/env.json` for a JSON object of environment variables, including
`POSTGRES_PASSWORD` when initializing the PostgreSQL image. Runtime and testing images can
take a command after `--`. Add `CONTAINER_API=http://127.0.0.1:8080/addon/containers`
to run through the portal proxy.

## Platform and application services

### PaaS: VDC PaaS

Tenants deploy an HTTP app from a container image with the `paas` CLI and get one campus URL.
Each app runs on the tenant's own container service, so its resources are billed as usual
(container-host VM-hours and container vCPU-hours). The PaaS adds a platform fee on top.

| Part | Size | Notes |
| --- | --- | --- |
| Router | `ctr-micro` (0.25 vCPU, 128 MiB) | one Nginx router per app, one campus port |
| Replica | 0.25 vCPU, 128 MiB | 1 to 99 per app, each on a different physical host; limited in practice by the tenant's container-host quota |
| Storage (optional) | PostgreSQL 16, 0.5 vCPU, 256 MiB | one per name, kept across deploys, scaling and app deletion |

| Usage | What the meter counts | Rate | Why |
| --- | --- | --- | --- |
| App-hour | an app whose router and at least one replica are running, regardless of replica count | Rp5 per app-hour | close to the router's own cost (`ctr-micro`, Rp6.25/hour); covers deploy, rolling update, routing and autoscaling |
| Request | HTTP requests received by the app's public router | Rp1 per 1,000 requests | a small usage fee so the platform cost follows traffic without dominating the bill |

The rates are in [`vdc-portal/metrics.json`](../../vdc-portal/metrics.json) (`paas-app-hours`, `paas-requests`).

### SaaS: VDC Notes

A multi-tenant notes app deployed on the PaaS. Customers sign up in the app, and each customer
sees only their own notes. The tenant that runs the SaaS pays the provider for the IaaS, CaaS
and PaaS lines. The provider meter also reports usage per customer
(`saas:<app>/customer:<id>`) at Rp0, so the SaaS owner can bill its own customers with this
price list:

| Customer usage | Meter unit | Rate |
| --- | --- | --- |
| Authenticated requests | request | Rp0.5 per request (Rp500 per 1,000) |
| Notes stored | note-month | Rp30 per note per month |
| Note storage | byte-month | Rp0.005 per byte per month (about Rp5 per KB) |

The SaaS owner's tenant pays about Rp102,200 a month for one container host, the router, one
replica, PostgreSQL and the app-hour fee. A typical customer (5,000 requests, 50 notes and
100 KB a month) pays about Rp4,512, so the SaaS breaks even at about 23 customers.
The rates are in [`vdc-portal/saas-billing.json`](../../vdc-portal/saas-billing.json), a separate meter
configuration with its own database. The provider portal does not use it.

### Example: one app for one hour

| Line | Quantity | Cost |
| --- | --- | ---: |
| Container host (`lab-container`) | 1 VM-hour | Rp110.00 |
| Router + 1 replica + PostgreSQL | 1 vCPU-hour | Rp25.00 |
| PaaS app-hour | 1 app-hour | Rp5.00 |
| PaaS requests | 10,000 requests | Rp10.00 |
| **Tenant invoice** | | **Rp150.00** |
| SaaS customers | e.g. 200 requests from one customer | Rp0 on the provider invoice; about Rp100 billed by the SaaS owner |

## Billing and metering

For container-host scale-down, tenant onboarding, and spoke maintenance, see the
[Phase 4 provider runbook](../../provider/runbook.md).

| Usage | What the meter counts | Rate in this repository |
| --- | --- | --- |
| VM-hour | A VM with a catalog flavor observed running by the Cloud API meter | `lab-micro` Rp50, `lab-basic` Rp75, `lab-container` Rp110, and `lab-standard` Rp150. The meter reads the IDR rates from `flavors.json`. |
| Container vCPU-hour | The configured CPU limit of each managed container observed running in Docker | Rp25 per allocated vCPU-hour. This is a service fee equal to one third of `lab-standard`'s Rp150 ÷ 2 vCPUs. The host VM's running hours appear separately. The rate is close to the Rp26 per vCPU-hour CPU component in the [PAAS.ID Standard tier](https://www.paas.id/pricing). |
| Tunnel-hour | Each open Cloudflare tunnel observed through `GET /provider/tunnels` | Rp10 per tunnel-hour, 20% of `lab-micro`'s hourly price. This covers the VDC tunnel service. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/workers/wrangler/commands/tunnel/#tunnel-quick-start) are free. |
| GB-month | Allocated VM disk, including when the VM is stopped, prorated over 730 hours | Rp100 per GB-month. |
| Tenant-hour | Each tenant with internet access enabled | Rp2 per tenant-hour. |
| App-hour | A PaaS app whose router and at least one replica are running | Rp5 per app-hour. See [Platform and application services](#platform-and-application-services). |
| PaaS request | HTTP requests received by the app's public router | Rp1 per 1,000 requests (Rp0.001 per request). |

### Run the meters

Start the Cloud API with `sudo ./cluster.sh cloud start` from `vdc-cluster`. This starts the VM meter
with the API. Start the Container API as described above. Set the config's `api` and pass `--api`
to the portal if the Cloud API uses a different address. Set
`VDC_CONTAINERS` on the add-on meter if the Container API uses a different address. Run the
following from the repository root with a provider account for the meter and its password in
`VDC_METER_PASSWORD` or a `--password-file`:

```bash
python3 vdc-portal/vdc_meter.py --user meter --check --tenant test
python3 vdc-portal/vdc_meter.py --user meter
python3 vdc-portal/portal.py --meter-config vdc-portal/metrics.json --addon containers=http://127.0.0.1:8091
```

Run the last two commands in separate terminals or as supervised services. For an interactive
launch, `--user meter` prompts for the password if no environment variable or password file is set.
Use one instance of each meter. VM compute, allocated disk, and other sampled metrics use
five-minute rounds by default. Container vCPU-hours and tunnel-hours use lifecycle timestamps,
collected every 15 seconds by default. The collector saves each completed time range once.
The first start sets a baseline and preserves past charges. The portal's `disk` and `internet` metrics are also enabled by default;
disable them in the validation config if the test invoice should include only VM, container, and tunnel charges.

For the switch to IDR, the portal and meter both read `vdc-portal/state/meter-idr.db` by default
when using `metrics.json`. If a deployment uses a custom config, copy over the new rates and use
a fresh database path before restarting the portal and meter. Keep the previous database for
historical records. New IDR reports start at the first sample in the new database.

New VM compute and allocated disk samples in a catalog deployment cover the flavors listed in
`flavors.json`. Container CPU and tunnel usage are metered separately, including on hosts with
older VM types. Existing usage keeps its recorded charge. Restart the portal and add-on meter
after changing `metrics.json` so both read the same rates. The Cloud API VM sampler reads the
catalog each round.

### Review the invoice

In `--check`, `VALUE` for a sampled metric is the observed level, such as 15 GB of allocated disk.
`QUANTITY` prorates that level over a sampling interval. For lifecycle metrics, `VALUE` is the
actual elapsed seconds since the last collection, weighted by CPU allocation for containers.
`QUANTITY` divides those seconds by 3600. `COST` applies the metric's unit rate.
The recorded month-to-date section shows the VM compute subtotal from the Cloud API plus the
saved add-on subtotal from the same database used by the portal. `--report` gives the saved add-on
breakdown for a tenant and period. Run the collector while the resources are active to capture their
usage. An open tunnel continues to count until it is closed or expires, even if its VM is stopped.
Run the collector continuously. Catch-up for containers depends on the Docker events and
container state still available on the host. After a Docker daemon restart, host loss, or
event log truncation, some past transitions may be unavailable. A tunnel process that crashes
is billed through its observed close time, capped at its expiration.

Multiply each quantity by its unit rate and add the line amounts. A running hour of `ctr-micro`
costs Rp6.25, `ctr-basic` costs Rp12.50, `ctr-standard` costs Rp18.75, and `ctr-large` costs Rp25. The portal
displays amounts in rupiah and includes `IDR` in billing CSV exports. Register numeric rates
already denominated in rupiah with both the Cloud API and the add-on meter.

Compare VM results from `GET /tenant/usage` or `GET /provider/usage` with add-on results from
`GET /addon/usage` or `python3 vdc-portal/vdc_meter.py --report --since <start> --until <end> --tenant <name>`.
In the portal, use **Billing → Reports** and **Invoices** to compare the same tenant and UTC period.
Monitor the logs for the last successful collection and errors per source, including unknown Docker
state. Check for missing or repeated intervals and compare the quantities with recorded start and
stop times before using invoices for payment.

## Tests

```bash
(cd vdc-containers && python3 -B test_containers.py)
(cd vdc-portal && python3 -B -m unittest test_portal test_meter)
```

For a live smoke test, run the Nginx command as a Developer or Project tenant. Confirm that
the job finishes, the container reports `running` with 0.25 vCPU and 128 MB, and the internal address
and host port return the Nginx welcome page from the tenant network or the lab PC.

### Billing smoke test

Use a fresh Developer or Project test tenant `tenant-b` on a test cluster. Run a `lab-basic` VM
named `b1` with a harmless test HTTP page and open one public HTTP tunnel to it using the
[Phase 4 tunnel guide](../../README.md#42-akses-web-publik-dengan-cloudflare-quick-tunnel). Run one container
named `web` with flavor `ctr-basic` on its automatically created `lab-container` host. Make sure the
VMs and container are running and the tunnel is open. Keep the same resources active for six
five-minute samples of each meter within the same UTC month.

Use a separate portal meter database with only container and tunnel metrics. From the repository
root, set `BILLING_API` to the Cloud API URL and use a provider meter account for `--check`:

```bash
BILLING_API=http://127.0.0.1:36100
mkdir -p vdc-portal/state
BILLING_CONFIG=$(mktemp "$PWD/vdc-portal/state/billing-check.XXXXXX")
jq --arg api "$BILLING_API" --arg db "$BILLING_CONFIG.db" '
  .api = $api | .db = $db | .metrics |= map(select(.name == "tunnels" or .name == "container-vcpu"))
' vdc-portal/metrics.json > "$BILLING_CONFIG"
python3 vdc-portal/vdc_meter.py -c "$BILLING_CONFIG" --user meter --check --tenant tenant-b
```

The preview only reads the live state. It should show the following add-on rows and leave the test
database empty or absent:

```text
METRIC         TENANT         RESOURCE          VALUE     QUANTITY UNIT             COST (IDR)
tunnels        tenant-b       b1                1.000     0.083333 tunnel-hour        0.833333
container-vcpu tenant-b       ctr:web           0.500     0.041667 vCPU-hour           1.041667
one round of 5 min: 1.875000 IDR
```

Start `python3 vdc-portal/vdc_meter.py -c "$BILLING_CONFIG" --user meter` and, in a separate
terminal using the same config path, start the test portal:

```bash
python3 vdc-portal/portal.py --api "$BILLING_API" --meter-config "$BILLING_CONFIG" \
  --bind 127.0.0.1 --port 8085 --addon containers=http://127.0.0.1:8091
```

After six successful samples in the test window, query the add-on totals and the VM usage for that
tenant. Set `BILLING_SINCE` to the UTC start of the window and `BILLING_TOKEN` to a provider token:

```bash
python3 vdc-portal/vdc_meter.py -c "$BILLING_CONFIG" --report --since "$BILLING_SINCE" --tenant tenant-b |
  jq '{currency, metrics: [.metrics[] | {metric, quantity, unit, cost}], total_cost}'
curl -fsSG -H "Authorization: Bearer $BILLING_TOKEN" \
  --data-urlencode 'tenant=tenant-b' --data-urlencode "since=$BILLING_SINCE" "$BILLING_API/provider/usage" |
  jq '{lines: [.lines[] | {vm, flavor, vm_hours, cost}], total_cost}'
```

In the test portal, sign in as the tenant and open **Billing → Pricing**. Confirm **Rp25 / vCPU-hour**
and **Rp10 / tunnel-hour**. Compare **Billing → Reports** and **Invoices** for the test period with
the CLI amounts below. The CSV export should have `IDR` in the `currency` column.

| Resource | Quantity after six samples | Cost (IDR) |
| --- | ---: | ---: |
| `b1` (`lab-basic`) | 0.5 VM-hour | 37.50 |
| Container host (`lab-container`) | 0.5 VM-hour | 55.00 |
| `ctr:web` (`ctr-basic`) | 0.25 vCPU-hour | 6.25 |
| One public tunnel to `b1` | 0.5 tunnel-hour | 5.00 |
| VM subtotal | | 92.50 |
| Add-on subtotal | | 11.25 |
| Portal total | | 103.75 |

Finally, stop the container and close the tunnel. A subsequent `--check --tenant tenant-b` should
show no meter rows and `0.000000 IDR` for that round. Confirm that the stored add-on subtotal stays
at Rp11.25 after another sample. Stop the test VMs and confirm their VM hours also stop increasing.
