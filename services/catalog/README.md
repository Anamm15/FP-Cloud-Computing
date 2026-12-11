# Service catalog

`flavors.json`, `images.json`, and `quotas.json` define the VM catalog. The container service
uses `container-flavors.json`, `container-images.json`, and `container-host.json`.

## Run the Container API and portal

The Cloud API must be running on the lab PC with the VM catalog applied. The container service
uses a `lab-standard` VM with `alpine-322` for each new host. It keeps 256 MB for the host and
can create up to two hosts per tenant within the tenant's VM quota. A tenant needs at least
2 GB of free VM RAM quota, 2 vCPUs, 20 GB disk, and a VM slot for a new host. Developer and
Project can fit a fresh host. The current Student plan has 1536 MB of total VM RAM.

Run these commands from the repository root, in separate terminals:

```bash
./services/catalog/start-containers.sh --check
./services/catalog/start-containers.sh
python3 vdc-portal/portal.py --addon containers=http://127.0.0.1:8091
```

The add-on listens on loopback. Users reach it through the portal and sign in with their
Cloud API tenant account. In **Containers → Run a container**, the image selector groups
images by category and selects the recommended flavor. Tenants can choose another flavor.
The host uses tenant internet access to install Docker and pull images when they are absent
from the local cache.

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

## Tests

```bash
(cd vdc-containers && python3 -B test_containers.py)
(cd vdc-portal && python3 -B -m unittest test_portal test_meter)
```

For a live smoke test, run the Nginx command as a Developer or Project tenant. Confirm that
the job finishes, the container reports `running` with 0.25 vCPU and 128 MB, and the internal address
and host port return the Nginx welcome page from the tenant network or the lab PC.
