# Runbook: metering and billing

A tenant's invoice comes from two meters. Run exactly one process of each.

| Meter | What it records | Rates | Database |
| --- | --- | --- | --- |
| Cloud API (`app.metering`) | hours of running VMs | `price_per_hour` in [`catalog/vm/flavors.json`](../catalog/vm/flavors.json) | `cloud2023/vdc-cluster/state/cloud/cloud.db` |
| [`vdc_meter.py`](../meter/vdc_meter.py) | disk, tunnels, container vCPUs, PaaS, internet | [`meter/metrics.json`](../meter/metrics.json) | `provider/meter/state/meter-idr.db` |

The portal combines both on the **Billing** page. Billing periods use UTC. Each rate is explained in the [meter documentation](../meter/README.md#billing-and-metering).

## Running the meters

Run the commands from the repository root on the main PC.

1. **The VM meter** runs together with the Cloud API.

   ```bash
   (cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud start && sudo ./cluster.sh cloud status)
   ```

2. **The portal** must use the same meter configuration.

   ```bash
   python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
     --public-api http://<hub_ip>:36100 \
     --meter-config provider/meter/metrics.json \
     --addon containers=http://127.0.0.1:8091 \
     --addon paas=http://127.0.0.1:8093
   ```

3. **The add-on meter.** Create a dedicated account with the provider role under **Accounts → Create account**, for example `meter`. Look at the preview first, then keep the meter running in a separate terminal.

   ```bash
   export VDC_METER_USER=meter
   read -rsp 'Meter password: ' VDC_METER_PASSWORD; printf '\n'; export VDC_METER_PASSWORD
   python3 provider/meter/vdc_meter.py --check --tenant tenant-a   # saves nothing
   python3 provider/meter/vdc_meter.py
   ```

   Run it while the resources are active. The first start only sets a starting point and does not charge for earlier usage.

## Checking an invoice

1. **Portal.** Open **Billing → Reports** and **Invoices** for the same tenant and period.
2. **Add-on meter.**

   ```bash
   python3 provider/meter/vdc_meter.py --report --since 2026-12-01 --until 2027-01-01 --tenant tenant-a
   ```

3. **VM meter.** Compare with `GET /provider/usage?tenant=tenant-a&since=...` on the Cloud API.
4. Compare the quantities with the start and stop times of the resources, and check the meter's log for missing intervals, before the invoice is used for billing.

An acceptance test with the expected amounts is in the [billing smoke test](../meter/README.md#billing-smoke-test).

## Changing rates

- **VMs:** change `price_per_hour` in `flavors.json`. The VM meter reads that file every round. Run `./provider/catalog/scripts/apply.sh` with a provider token so that the price registered in the Cloud API changes too.
- **Add-on meter:** change `price` in `metrics.json`, then restart the portal **and** `vdc_meter.py`.

Usage that has already been recorded keeps the old price.

## Billing SaaS customers

The provider records usage per VDC Notes customer at a rate of Rp0. The SaaS owner bills their customers through a separate meter process with `provider/meter/saas-billing.json`. [PaaS and SaaS metering guide](../meter/README.md#testing-paas-and-saas-metering)

## If usage does not appear

| Symptom | Check |
| --- | --- |
| No VM hours | `cluster.sh cloud status`, and whether the VM's flavor is in `flavors.json` |
| No add-on metrics | the `vdc_meter.py` process is running, and the portal uses the same `--meter-config` |
| `login ... refused` or `needs a provider account` | the meter account's name, password, and role |
| Only container vCPUs are missing | the Container API at `127.0.0.1:8091`, or set `VDC_CONTAINERS` |
| Only SaaS customers are missing | `VDC_SAAS_METER_CONFIG` and the `METRICS_TOKEN` file |
