# Metering

Add-on meter and rates of the provider. VM running hours are metered by the Cloud API itself; everything
else is measured by `vdc_meter.py` from this folder. The portal combines both on the invoices.

| File | What it is |
| --- | --- |
| [`vdc_meter.py`](vdc_meter.py) | the add-on meter: collects metrics through the API, prices them, keeps its own database |
| [`metrics.json`](metrics.json) | provider metrics and IDR rates (also read by the portal) |
| [`saas-billing.json`](saas-billing.json) | separate rates of the VDC Notes owner for its own customers |
| [`examples/paas_saas.py`](examples/paas_saas.py) | command metrics for PaaS applications and VDC Notes customers (used by `metrics.json`) |
| [`examples/accounts.py`](examples/accounts.py) | sample metric: user accounts per tenant |
| [`examples/traffic.sh`](examples/traffic.sh) | sample metric: network traffic per VM |
| [`test_meter.py`](test_meter.py) | tests: `cd provider/meter && python3 -B -m unittest test_meter` |
| `state/` | meter databases, created at run time and ignored by Git |

Two parts of metering stay in the services they belong to, because they run inside them:
[`cloud/app/metering.py`](../../cloud2023/vdc-cluster/cloud/app/metering.py) (VM hours, a process of the Cloud API) and
[`examples/containers.py`](../../cloud2023/vdc-containers/examples/containers.py) (container vCPU seconds, called by `metrics.json`).

## Billing and metering

For the operating steps, see the [metering and billing runbook](../runbooks/metering-billing.md).

| Usage | What the meter counts | Rate in this repository |
| --- | --- | --- |
| VM-hour | A VM with a catalog flavor observed running by the Cloud API meter | `lab-micro` Rp50, `lab-basic` Rp75, `lab-container` Rp110, and `lab-standard` Rp150. The meter reads the IDR rates from `flavors.json`. |
| Container vCPU-hour | The configured CPU limit of each managed container observed running in Docker | Rp25 per allocated vCPU-hour. This is a service fee equal to one third of `lab-standard`'s Rp150 ÷ 2 vCPUs. The host VM's running hours appear separately. The rate is close to the Rp26 per vCPU-hour CPU component in the [PAAS.ID Standard tier](https://www.paas.id/pricing). |
| Tunnel-hour | Each open Cloudflare tunnel observed through `GET /provider/tunnels` | Rp10 per tunnel-hour, 20% of `lab-micro`'s hourly price. This covers the VDC tunnel service. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/workers/wrangler/commands/tunnel/#tunnel-quick-start) are free. |
| GB-month | Allocated VM disk, including when the VM is stopped, prorated over 730 hours | Rp100 per GB-month. |
| Tenant-hour | Each tenant with internet access enabled | Rp2 per tenant-hour. |
| App-hour | A PaaS app whose router and at least one replica are running | Rp5 per app-hour. See [Platform and application services](../catalog/README.md#platform-and-application-services). |
| PaaS request | HTTP requests received by the app's public router | Rp1 per 1,000 requests (Rp0.001 per request). |

### Run the meters

Start the Cloud API with `sudo ./cluster.sh cloud start` from `cloud2023/vdc-cluster`. This starts the VM meter
with the API. Start the Container API as described above. Set the config's `api` and pass `--api`
to the portal if the Cloud API uses a different address. Set
`VDC_CONTAINERS` on the add-on meter if the Container API uses a different address. Run the
following from the repository root with a provider account for the meter and its password in
`VDC_METER_PASSWORD` or a `--password-file`:

```bash
python3 provider/meter/vdc_meter.py --user meter --check --tenant test
python3 provider/meter/vdc_meter.py --user meter
python3 cloud2023/vdc-portal/portal.py --meter-config provider/meter/metrics.json --addon containers=http://127.0.0.1:8091
```

Run the last two commands in separate terminals or as supervised services. For an interactive
launch, `--user meter` prompts for the password if no environment variable or password file is set.
Use one instance of each meter. VM compute, allocated disk, and other sampled metrics use
five-minute rounds by default. Container vCPU-hours and tunnel-hours use lifecycle timestamps,
collected every 15 seconds by default. The collector saves each completed time range once.
The first start sets a baseline and preserves past charges. The portal's `disk` and `internet` metrics are also enabled by default;
disable them in the validation config if the test invoice should include only VM, container, and tunnel charges.

For the switch to IDR, the portal and meter both read `provider/meter/state/meter-idr.db` by default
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
`GET /addon/usage` or `python3 provider/meter/vdc_meter.py --report --since <start> --until <end> --tenant <name>`.
In the portal, use **Billing → Reports** and **Invoices** to compare the same tenant and UTC period.
Monitor the logs for the last successful collection and errors per source, including unknown Docker
state. Check for missing or repeated intervals and compare the quantities with recorded start and
stop times before using invoices for payment.

### Billing smoke test

Use a fresh Developer or Project test tenant `tenant-b` on a test cluster. Run a `lab-basic` VM
named `b1` with a harmless test HTTP page and open one public HTTP tunnel to it using the
[Phase 4 tunnel guide](../../GUIDE.md#42-public-web-access-with-cloudflare-quick-tunnel). Run one container
named `web` with flavor `ctr-basic` on its automatically created `lab-container` host. Make sure the
VMs and container are running and the tunnel is open. Keep the same resources active for six
five-minute samples of each meter within the same UTC month.

Use a separate portal meter database with only container and tunnel metrics. From the repository
root, set `BILLING_API` to the Cloud API URL and use a provider meter account for `--check`:

```bash
BILLING_API=http://127.0.0.1:36100
mkdir -p provider/meter/state
BILLING_CONFIG=$(mktemp "$PWD/provider/meter/state/billing-check.XXXXXX")
jq --arg api "$BILLING_API" --arg db "$BILLING_CONFIG.db" '
  .api = $api | .db = $db | .metrics |= map(select(.name == "tunnels" or .name == "container-vcpu"))
' provider/meter/metrics.json > "$BILLING_CONFIG"
python3 provider/meter/vdc_meter.py -c "$BILLING_CONFIG" --user meter --check --tenant tenant-b
```

The preview only reads the live state. It should show the following add-on rows and leave the test
database empty or absent:

```text
METRIC         TENANT         RESOURCE          VALUE     QUANTITY UNIT             COST (IDR)
tunnels        tenant-b       b1                1.000     0.083333 tunnel-hour        0.833333
container-vcpu tenant-b       ctr:web           0.500     0.041667 vCPU-hour           1.041667
one round of 5 min: 1.875000 IDR
```

Start `python3 provider/meter/vdc_meter.py -c "$BILLING_CONFIG" --user meter` and, in a separate
terminal using the same config path, start the test portal:

```bash
python3 cloud2023/vdc-portal/portal.py --api "$BILLING_API" --meter-config "$BILLING_CONFIG" \
  --bind 127.0.0.1 --port 8085 --addon containers=http://127.0.0.1:8091
```

After six successful samples in the test window, query the add-on totals and the VM usage for that
tenant. Set `BILLING_SINCE` to the UTC start of the window and `BILLING_TOKEN` to a provider token:

```bash
python3 provider/meter/vdc_meter.py -c "$BILLING_CONFIG" --report --since "$BILLING_SINCE" --tenant tenant-b |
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

## Additional metrics: vdc_meter.py

In a catalog deployment, the kit charges running VM hours for the flavors in
[`provider/catalog/vm/flavors.json`](../catalog/vm/flavors.json) at their listed IDR prices. `vdc_meter.py` adds charges for
other things, defined in `metrics.json`, each with its own price. It gets its data from the cloud
API and keeps its own database (`state/meter-idr.db`). The console shows
the charges in the billing pages, on invoices and in the price lists, next to the VM hours.
The tenant invoice list shows container vCPU-hours and tunnel-hours by month. The detail and
CSV include the measured quantity, effective unit price, and cost from the stored samples.

The kit's own reports (`/tenant/usage`, `/provider/usage`, `/audit/metering`) still show VM hours
only; the additional metrics are in the console and in `vdc_meter.py --report`.

### Running it

The commands in this section run from `provider/meter/`.

The meter logs in as a provider account, because only the provider sees every VM through the
API. Create one for it in the console (Accounts → Create account, role provider), then:

```sh
export VDC_METER_USER=meter VDC_METER_PASSWORD='<its password>'
python3 vdc_meter.py --check --tenant tenant-a  # preview one round in IDR without saving
python3 vdc_meter.py                  # collect sampled and lifecycle usage until stopped
python3 ../../cloud2023/vdc-portal/portal.py --api http://<lab-pc>:36100 --meter-config metrics.json
```

`--once` takes one round and exits, for cron or a systemd timer. `--password-file FILE` reads the
password from a file instead of the environment. `--report --since 2026-11-01 --tenant tenant-a`
prints the totals as JSON with `currency: IDR`. See the [billing smoke test](#billing-smoke-test)
for expected amounts and a comparison with the portal.

Sampled metrics use `interval_minutes`. Lifecycle metrics use the actual seconds between
start and stop, collected every `duration_interval_seconds` (15 by default). Container usage
multiplies running seconds by allocated vCPUs, and tunnel usage is capped at closure or expiry.
A saved cursor per metric avoids billing the same time twice. The first run starts at the
current time. Catch-up for containers depends on the Docker history still available.

### metrics.json

```json
{
  "api": "http://127.0.0.1:36100",
  "interval_minutes": 5,
  "db": "state/meter-idr.db",
  "metrics": [
    {"name": "disk", "label": "Disk, allocated", "source": "vm", "value": "disk_gb",
     "when": "always", "kind": "gauge", "per": "month", "unit": "GB-month", "price": 100}
  ]
}
```

| Field | Values | Meaning |
|---|---|---|
| `name` | letters, digits, `-`, `_` | the metric's id, unique |
| `label`, `unit`, `description` | text | what the console and invoices show |
| `source` | `vm`, `tunnels`, `tenant`, `command` | where the value comes from (below) |
| `value` | see below | which number of the source |
| `when` | `running`, `stopped`, `always` | for `vm` and `tenant`: which VMs count (default `running`) |
| `kind` | `gauge`, `amount` | `gauge`: a level held over time (value × time); `amount`: used since the last round |
| `per` | `hour`, `month` | for a gauge: the price is per unit-hour or per unit-month (730 h) |
| `price` | number | IDR per unit (per `unit`) |
| `enabled` | `true`, `false` | off without deleting it |

| `source` | `value` | gives |
|---|---|---|
| `vm` | `count`, `vcpus`, `mem_gb`, `disk_gb` | one value per VM (from `/provider/vms` and the machine type) |
| `tunnels` | | the open tunnels of each VM (`/provider/tunnels`); `"protocol": "http"` counts one protocol only |
| `tenant` | `count`, `internet`, `vms`, `vcpus`, `mem_gb`, `disk_gb` | one value per tenant (`/provider/tenants`), e.g. 1 while internet access is on |
| `command` | | whatever a command prints (below) |

Examples of what this covers: disk while a VM exists (stopped included), a price per vCPU-hour
or per GB of RAM, public tunnels, internet access, a flat fee per tenant or per VM.

### Your own metric: source command

A `command` metric runs a command on every round and reads one line per value:
`TENANT VM VALUE`, with `-` as VM for a value of the whole tenant. The command gets the meter's
login in `VDC_API` and `VDC_TOKEN`, so it can ask the API for anything the provider sees.
`examples/accounts.py` counts each tenant's user accounts (`/provider/users`) and is in
`metrics.json` as the metric `accounts` (switched off; set `"enabled": true`).

A command can also take its numbers from the cluster's command line, outside the API. With
`"kind": "amount"`, VALUE is what was used since the last round (GB, say), charged at `price`
per unit. `examples/traffic.sh` does this for network traffic, as the metric `traffic` in
`metrics.json` (switched off):

- it asks the hub `hubctl vms` (which guest is on which node, for which tenant), then each node
  `virsh domstats --interface` (the guests' byte counters, through `hubctl exec NODE`);
- it reaches the hub with SSH and the kit's own key (`state/id_lab`, `HUB_IP` from
  `cluster.conf`), so the meter has to run as root on the main PC;
- it keeps the counters of the last round in `state/traffic.last` and prints the difference:
  the first round only records them, a counter that went down (the guest restarted) counts from
  zero, and a node that does not answer is charged once it answers again.

To use it, set the kit folder in its command and switch it on:
`"command": "sh examples/traffic.sh /home/<you>/<repo>/cloud2023/vdc-cluster", "enabled": true`. The same way
works for any other number a node can give: `virsh domstats --block` for the disk space a guest
really uses, `--vcpu` for CPU time.

A command that fails is logged and that round skips it; the other metrics are still metered.

Prices: each sample keeps the price it was charged at, so a new price in `metrics.json` applies
from the meter's next start, and past charges stay as they were.

## Testing PaaS and SaaS metering

The definitions in [metrics.json](metrics.json) charge the PaaS to the tenant that owns the application: `paas-app-hours` at Rp5 per app-hour and `paas-requests` at Rp0.001 per request. The `saas-customer-*` metrics stay at Rp0 because SaaS customers are billed by the application's owner, not by the provider. The rates and the reasons for them are in the [service catalog](../catalog/README.md#platform-and-application-services).

| Metric | Source and unit in the report |
|---|---|
| `paas-app-hours` | One application is active if its router and at least one replica are found running. One 5-minute sample adds 5/60 app-hour, whatever the number of replicas. |
| `paas-requests` | The increase of the HTTP counter on the public router, including error responses and calls that reach public routes such as the SaaS metrics endpoint. Probes on the private listener are subtracted. |
| `saas-customer-requests` | The increase in authenticated notes activity per customer ID, from the `/notes` page and the notes API. |
| `saas-customer-notes` | The number of notes per customer at sampling time, reported as note-hours. |
| `saas-customer-storage` | The UTF-8 bytes in the titles and bodies of notes per customer at sampling time, reported as byte-hours. |

The first counter value of each resource sets a baseline. After that, the meter saves the increase and the new baseline in one transaction. A router that restarts or is replaced sets a new baseline. Requests that were not sampled before a restart cannot be recovered from the router's counter. `--check` shows the values and quantities that would be recorded without moving the baseline. The `vm` column in the JSON report contains the resource key, for example `paas:saas` or `saas:saas/customer:1`.

### Prepare the metric sources

1. Run the latest versions of the CaaS and the PaaS. Deploy or redeploy [VDC Notes](../../saas/README.md#6-deploying-from-an-empty-tenant-phase-7-point-1) from the latest image, so that the router gets the counter configuration and the SaaS endpoint returns customer IDs. Make sure the application can be reached from the meter's host.
2. From the repository root on the provider host, prepare a provider Cloud API account for the meter. Set `VDC_CONTAINERS` if the CaaS add-on uses an address other than `http://127.0.0.1:8091`. The Cloud API URL comes from the meter's configuration.
3. Save the SaaS source configuration as JSON on the meter's host. The URL is the application's public URL without a path. Use the same `METRICS_TOKEN` secret file as the application, for example `deploy/.secrets/metrics-token` in a checkout of the `vdc-notes` repository (or `saas/deploy/.secrets/metrics-token` in this repository) if `deploy/deploy.sh` ran on that host, or the value of the `METRICS_TOKEN` secret in the GitHub Environment if the application was released through the pipeline. A relative `token_file` path is resolved from the directory of this configuration file. Add one entry for each SaaS application to be metered.

```json
[
  {
    "tenant": "tenant-paas",
    "app": "saas",
    "url": "http://lab-pc:47000",
    "token_file": "/path/to/saas/deploy/.secrets/metrics-token"
  }
]
```

```bash
export VDC_SAAS_METER_CONFIG=/path/to/saas-meter.json
export VDC_METER_USER=meter
read -rsp 'Meter provider password: ' VDC_METER_PASSWORD; printf '\n'
export VDC_METER_PASSWORD

tenant=tenant-paas
test_dir=$(mktemp -d)
meter_cfg="$test_dir/metrics.json"
jq --arg db "$test_dir/meter.db" '
  .db = $db
  | .interval_minutes = 1
  | .metrics |= map(select(.name | startswith("paas-") or startswith("saas-")))
' provider/meter/metrics.json > "$meter_cfg"

python3 provider/meter/vdc_meter.py -c "$meter_cfg" --check --tenant "$tenant"
```

### Record a baseline, create activity, and read the report

1. Register two test customers in the SaaS UI. To verify a controlled number of requests, log in through the API or save the signup cookies with `curl -c` in two separate cookie jars. Run the baseline after both accounts exist.

   ```bash
   python3 provider/meter/vdc_meter.py -c "$meter_cfg" --once
   ```

2. Create a few notes in one account and a different number in the other. For a precise test, use each account's cookie jar to send four and two requests to the notes API. `POST /api/notes` with the JSON `{"title":"Test","body":"metering"}` creates a note, while `GET /api/notes` reads the list. Close the UI tabs during the precise test so that extra page requests are not mixed in.
3. After about a minute, take the second sample. In a window without other traffic, the API activity above adds 4 and 2 to the two customer keys. The PaaS counter covers both accounts and any other HTTP requests that reach the public URL. `--check` shows a snapshot of the raw notes and bytes, while the report shows their usage multiplied by the interval.

   ```bash
   python3 provider/meter/vdc_meter.py -c "$meter_cfg" --check --tenant "$tenant"
   python3 provider/meter/vdc_meter.py -c "$meter_cfg" --once
   python3 provider/meter/vdc_meter.py -c "$meter_cfg" --report --tenant "$tenant" \
     | jq '.lines[] | {metric, resource: .vm, quantity, unit, cost}'
   ```

   Two one-minute samples with an active application give about 0.0333 app-hour. Repeat with two replicas to confirm that each sample still contributes 1/60 app-hour. Without new notes activity, the next sample adds zero SaaS requests. For regular use, run the meter with the provider configuration and without `--once` so that the sampling interval stays consistent.

### Billing SaaS customers

[saas-billing.json](saas-billing.json) uses the same three SaaS metrics with the rates of the VDC Notes owner: Rp0.5 per request, Rp30 per note per month, and Rp0.005 per byte per month. This config uses its own database (`state/saas-billing.db`) and is not used by the portal. Run it as a second meter process with the same `VDC_SAAS_METER_CONFIG` and meter account as above. The first sample only sets the request baseline.

```bash
python3 provider/meter/vdc_meter.py -c provider/meter/saas-billing.json --check --tenant "$tenant"
python3 provider/meter/vdc_meter.py -c provider/meter/saas-billing.json
python3 provider/meter/vdc_meter.py -c provider/meter/saas-billing.json --report --tenant "$tenant" \
  | jq '.lines[] | {metric, resource: .vm, quantity, unit, cost}'
```
