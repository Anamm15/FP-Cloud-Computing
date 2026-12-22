# VDC PaaS

VDC PaaS runs HTTP applications from container images inside a tenant. Each application has one Nginx router and one URL that can be reached from the campus network. The router forwards traffic to the replicas through the tenant's internal ports.

## Folder layout

| Folder | Contents |
| --- | --- |
| [`api/`](api) | `server.py`, the PaaS API that customers call through the portal, and `customer-command.yml`, the playbook it runs for every request |
| [`controller/`](controller) | `controller.py` for deployment, scaling, and rolling updates, `router.py` for the Nginx configuration, and `storage.py` for PostgreSQL |
| [`autoscaler/`](autoscaler) | `autoscaler.py` for scaling decisions, `managed_autoscale.py` for the worker that serves all tenants, and `autoscale.json` for its policy |
| [`client/`](client) | The `paas` CLI for customers |
| [`deploy/`](deploy) | Declarative configuration: `tenant.yaml` (IaaS), `apps.yml` (applications), and `site.yml` (playbook) |
| [`customer/`](customer) | A sample customer application repository with its pipeline |
| [`tests/`](tests) | Automated tests |

`requirements.txt` and the runtime files `.venv/` and `.autoscale-*` are directly in `paas/`. Run the tests from the repository root with this command.

```bash
paas/.venv/bin/python -m unittest discover -s paas/tests -v
```

## The CLIs

| CLI | Users | Purpose |
| --- | --- | --- |
| [`paas`](client/paas) | Customers and application pipelines | Python CLI that sends application operations to the PaaS API through the provider portal. |
| [`controller.py`](controller/controller.py) | Provider and Ansible | Internal CLI that manages applications through the CaaS API. The `request` mode handles customer operations. The `plan` and `apply` modes reconcile the applications in [`apps.yml`](deploy/apps.yml). |
| [`vdc.py`](../cloud2023/iac-lab/vdc.py) | Provider and infrastructure pipeline | IaC CLI that compares and applies the tenant's basic IaaS configuration from [`tenant.yaml`](deploy/tenant.yaml). |

The customer CLI provides these operations.

| Command | Purpose |
| --- | --- |
| `login`, `logout` | Gets a tenant token from the Cloud API through the portal and stores it in a local file that only the user can access. Logout deletes the local session file. |
| `deploy` | Creates an application from an image, or updates an existing one while keeping its URL. |
| `storage create` | Prepares one PostgreSQL container on the tenant's internal network. Using the same name again reuses the container and its credentials. |
| `scale` | Changes the number of replicas within the physical host capacity and the tenant's quota. |
| `autoscale status/events` | Shows the active policy, the RPS, and the history of replicas and container hosts. |
| `autoscale disable/enable` | Pauses autoscaling, or turns it back on with the provider's policy. |
| `env` | Changes one environment variable and applies the change to the replicas. |
| `list`, `logs` | Shows the status, URL, image, and replica placement as JSON, or reads the logs of the router and the active replicas. |
| `delete` | Deletes the application's containers and releases its campus port. The container host VMs can be reused. |

## How a deployment works

1. **Customer request.** The CLI sends the operation and the tenant token to the PaaS API. The API validates the tenant's identity, creates an asynchronous job, then runs the fixed playbook [`customer-command.yml`](api/customer-command.yml). The CLI follows the job's status until the result is available.
2. **Replica placement.** The controller uses the customer's token to ask the CaaS for the container hosts it needs. The hub automatically picks spokes on different physical hosts. The controller checks `physical_host_id` before it starts a replica. The hosts must be able to pull the image, and the image must serve HTTP on the path `/`. The default container port is 80.
3. **Traffic forwarding.** The application gets one campus port through the Nginx router. A new replica enters the router configuration only after it passes the HTTP check. Changing the number of replicas or the application's revision keeps the same URL.
4. **Rolling update.** If a physical host is not yet running a replica of the application, the controller prepares and checks the replacement before it deletes the old replica. If all physical hosts are in use, the controller replaces one replica at a time while the other healthy replicas keep serving traffic. If a replacement on the same physical host fails, the controller tries to restore the previous replica. An application with one replica needs one spare physical host for a rolling update.

Declarative deployment uses [`site.yml`](deploy/site.yml) to read the image, port, and number of replicas from `apps.yml`. In check mode, the playbook reports the planned changes. In apply mode, it brings the actual state in line with the manifest. `tenant.yaml` describes the basic IaaS resources, while the CaaS provides container host VMs as the applications need them.

<a id="customer-acceptance-test"></a>

### Deployment acceptance criteria

For the demo application with two replicas, the campus URL must respond with HTTP 200 and both replicas must be `running` with two different `physical_host_id` values. The URL stays the same after the application is updated or its number of replicas changes.

## PostgreSQL storage

```bash
paas storage create notes
paas deploy saas <saas-image> --port 8080 --storage notes --env-file app-env.json
```

`app-env.json` is a JSON object with string values. For VDC Notes, set `SESSION_SECRET` and `METRICS_TOKEN` to the application's secrets. The PaaS finds the PostgreSQL instance of the logged-in tenant and injects `DATABASE_URL` into the replicas. Later deployments use the same storage automatically. The `--replicas` option sets the number of replicas at deployment. The CLI shows the database container's name and status without printing its credentials.

The PostgreSQL port is available on the tenant's internal address. Rolling out, scaling, or deleting the application keeps the PostgreSQL container. The data survives a PostgreSQL restart in the same container. Keep backups for recovery in case the container or its host is lost.

## RPS-based autoscaling

Autoscaling is on by default after a successful `paas deploy`, even when an ordinary customer account makes the first deployment. The PaaS worker gets a short-lived Cloud token that is valid only for the application's tenant. The tenant does not need to create a worker account or turn autoscaling on first. The worker keeps running after the customer logs out. Older applications that are not registered yet join at their next deployment.

### Provider configuration

[`autoscale.json`](autoscaler/autoscale.json) sets one policy for all autoscaled applications. Edit this file and restart the PaaS API to apply a new policy, or choose another file with `--autoscale-config`.

| Parameter | Default | Purpose |
| --- | --- | --- |
| `min_replicas`, `max_replicas` | `1`, `3` | Lower and upper limit on the number of replicas. |
| `up_rps`, `down_rps` | `10`, `5` | Add a replica when RPS is above the upper threshold, remove one when it is below the lower threshold. |
| `up_windows`, `down_windows` | `2`, `3` | Number of consecutive samples that triggers a change. |
| `interval` | `10` seconds | Time between router samples. |
| `cooldown` | `60` seconds | Time after a scaling attempt before the autoscaler may change the replicas again. |

Scale-up uses the PaaS placement across physical hosts. Scale-down waits for the router to finish old connections before it deletes a replica. If automatic CaaS scale-down is on, the add-on takes over the deletion of empty hosts after the idle time. If it is off, the PaaS autoscaler still uses the `verify_empty=true` operation on the host it vacated. [How scale-down works](../provider/scale-down/README.md)

### Worker authentication on the provider side

Run the latest versions of the Cloud API and the PaaS. In a standard installation with one checkout, the PaaS creates `paas/.autoscale-worker.key` with mode `0600` at startup, and the Cloud API reads the same file. If the processes use different paths, set `VDC_PAAS_AUTOSCALE_KEY_FILE` on both services to the same key location. The worker token has no tenant admin rights.

The PaaS stores whether autoscaling is on for each application in `paas/.autoscale-state.json`. Use `--autoscale-state /path/to/state.json` to choose another persistent location. The sampling history keeps up to 720 events per application in memory. Export your test evidence before a restart or before the policy is disabled.

The provider can also use prepared worker accounts with `--autoscale-accounts /path/to/accounts.json` or `PAAS_AUTOSCALE_ACCOUNTS`. Store the password in a file with mode `0600`. The `password_file` path is relative to the directory of the JSON file.

```json
{
  "tenant-paas": {
    "username": "autoscale-tenant-paas",
    "password_file": "tenant-paas.password"
  }
}
```

### Testing autoscaling on vdc-cluster from a client

Prepare a test tenant with a quota of two container hosts. To show a host being added and removed, start while the tenant uses only one host. On a campus PC, use the latest CLI downloaded from the portal and log in with a customer account of the test tenant.

```bash
paas deploy scale-demo nginx:alpine --replicas 1
paas autoscale status scale-demo
url=$(paas list scale-demo | jq -er '.[0].url')
curl -fsS "$url/"
```

If VDC Notes already runs in the test tenant, use its application name instead of `scale-demo`. Wait for a few idle samples, then put load on the application's URL.

```bash
ab -t 180 -n 1000000 -c 8 -l "$url/" | tee ab-test.txt
```

From another client terminal, watch `paas autoscale status scale-demo` and read the history with `paas autoscale events scale-demo`. With the default configuration, look for a `scaled` event with two replicas after two samples above 10 RPS. When the load stops, wait for the cooldown and three samples below 5 RPS. Look for a `scaled` event with one replica and, if the second host is empty and passes the CaaS verification, `host-removal-complete` with one host. The URL must keep responding with HTTP 200. Save the ApacheBench summary and the following data for the graph. [ApacheBench documentation](https://httpd.apache.org/docs/2.4/programs/ab.html)

```bash
paas autoscale events scale-demo > autoscale-test.json
{
  printf 'time,rps,replicas,container_hosts\n'
  jq -r '.[] | select(.event == "sample") |
    [.time, .rps, .replicas, .container_hosts] | @csv' autoscale-test.json
} > autoscale-test.csv
curl -fsS "$url/"
```

Use `paas autoscale disable scale-demo` to go back to setting the replicas by hand. This choice survives redeployments and restarts, and can be reversed with `paas autoscale enable scale-demo`. `paas delete` removes the application's autoscaling state.

## PaaS and SaaS metering

`vdc_meter.py` records app-hours, router requests per application, and usage per VDC Notes customer. [Metering configuration and test guide](../provider/meter/README.md#testing-paas-and-saas-metering)

## CI/CD

### Provider infrastructure

The [PaaS infrastructure workflow](../.github/workflows/paas-infra.yml) is in the provider repository. The infrastructure job runs on a self-hosted GitHub Actions runner with the label `vdc`, using the variables `VDC_API` and `VDC_PORTAL` and the secrets `VDC_USER` and `VDC_PASS` of the infrastructure tenant.

- **Pull requests from the same repository.** The workflow checks the Ansible syntax, makes an IaaS plan with `vdc.py`, and requests an application plan through Ansible's check mode. The plan is uploaded as an artifact and summarized in a PR comment.
- **Pushes to `main`, or a manual run on `main`.** The workflow applies the IaaS configuration, then the application manifest. After the apply, the IaaS plan must show no changes and a second Ansible apply must report `changed=0`. The smoke test checks that two demo replicas run on different physical hosts and tests HTTP access to the campus URL.

### Customer applications

The [customer application workflow](customer/.github/workflows/application.yml) is meant for a separate application repository and is triggered by every push to `main`. The self-hosted runner with the label `vdc` needs access to the PaaS portal, the campus URLs, GitHub, and GHCR, as well as to Docker. The workflow uses the variable `PAAS_ENDPOINT` and the secrets `VDC_USER` and `VDC_PASS` of the customer's tenant.

1. **CI.** The test job runs lint and unit tests. The release job runs after both pass, then builds the image and publishes it to GHCR with the commit SHA as its tag. The tenant's container hosts must be able to pull the image.
2. **Staging.** The release job uses the `paas` CLI to deploy the image to `saas-staging`. The `/` and `/health` endpoints must return HTTP 200 before the release continues.
3. **Production.** The workflow uses the same image for `saas`, sets two replicas, then checks that both run on different physical hosts and that both endpoints return HTTP 200.
4. **Rollback.** If the production deployment or its verification fails and the previous production image is available, the workflow tries to deploy that image again and verifies it. The release job still ends as failed so that the failure of the new revision is visible.
