# Service catalog

What the provider sells and the scripts that register and run it.

| Folder | Contents |
| --- | --- |
| [`vm/`](vm) | VM catalog: `flavors.json` (sizes and IDR rates), `images.json` (base images), `quotas.json` (Student, Developer, Project plans) |
| [`containers/`](containers) | container service: `container-flavors.json`, `container-images.json`, `container-host.json` |
| [`scripts/`](scripts) | `apply.sh` (register the VM catalog), `prepare-container-host.sh` (build the Docker host image), `start-containers.sh` (run the Container API), `set-quota.sh`, `run-container.sh`, `tunnel.sh` |

Rates of the add-on meter, invoices and the billing smoke test are in [`provider/meter`](../meter/README.md).

## Run the Container API and portal

The Cloud API must be running on the lab PC with the VM catalog applied. The container service
uses a `lab-container` VM with `dock-alpine-322` for each new host. Each host needs 1536 MiB of
RAM, 2 vCPUs, 15 GB of disk, and one VM slot. The service reserves 256 MiB for Alpine and
Docker, leaving 1280 MiB for containers. That fits a `ctr-large` database and a `ctr-basic`
container together. The service allows up to four hosts per tenant, subject to tenant quota
and cluster capacity. With no other VMs, Student has quota for one host, Developer for two,
and Project for three.

For a fresh deployment, run `./provider/catalog/scripts/apply.sh --with-container-host` with a provider
token. The installer uses Packer, QEMU, and `xorriso` (or `mkisofs`) on the lab PC to build the
VM image from the catalog's `alpine-322` base. The build installs Docker and Compose and pulls
the images listed in `container-images.json`. It needs internet access during the build and
uses `sudo` to register the completed image with the hub. Run the installer as your lab user.
On an existing deployment that already has the `lab-container` flavor, run
`./provider/catalog/scripts/prepare-container-host.sh` directly, then restart the catalog launcher.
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
./provider/catalog/scripts/start-containers.sh --check
./provider/catalog/scripts/start-containers.sh
python3 cloud2023/vdc-portal/portal.py --meter-config provider/meter/metrics.json --addon containers=http://127.0.0.1:8091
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
worker. [Scale-down mechanism](../scale-down/README.md)

### Local cache

`cache_dir` in `container-host.json` is relative to the folder of that file (`containers/`). The add-on copies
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
./provider/catalog/scripts/run-container.sh web nginx:alpine --port 80
./provider/catalog/scripts/run-container.sh test-shell alpine:3.22 ctr-basic -- sleep 3600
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

The rates are in [`provider/meter/metrics.json`](../meter/metrics.json) (`paas-app-hours`, `paas-requests`).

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
The rates are in [`provider/meter/saas-billing.json`](../meter/saas-billing.json), a separate meter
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

## Tests

```bash
(cd cloud2023/vdc-containers && python3 -B test_containers.py)
(cd cloud2023/vdc-portal && python3 -B -m unittest test_portal)
(cd provider/meter && python3 -B -m unittest test_meter)
```

For a live smoke test, run the Nginx command as a Developer or Project tenant. Confirm that
the job finishes, the container reports `running` with 0.25 vCPU and 128 MB, and the internal address
and host port return the Nginx welcome page from the tenant network or the lab PC.
