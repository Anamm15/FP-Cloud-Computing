# Runbook: onboarding a tenant

## 1. Choose a quota

The quota packages are in [`catalog/vm/quotas.json`](../catalog/vm/quotas.json).

| Package | VMs | vCPUs | RAM | Disk | Tunnels | Campus ports | `lab-container` container hosts that fit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `student` | 2 | 2 | 2 GiB | 15 GB | 0 | 2 | 1 |
| `developer` | 3 | 4 | 4 GiB | 40 GB | 1 | 4 | 2 |
| `project` | 5 | 6 | 6 GiB | 60 GB | 2 | 8 | 3 |

The number of container hosts applies if the tenant uses no other VMs. Each host needs 1.5 GiB RAM, 2 vCPUs, 15 GB of disk, and one VM slot. The PaaS also needs one campus port per application, and one `Ready` spoke on a different physical host for each replica.

## 2. Create the tenant and its consumer account

**In the portal (recommended).** Sign in as the provider, open **Tenants → Onboard tenant**, then fill in the name, the admin account, and the quota package. The default package is Student.

**Through the Cloud API.** From the repository root on the main PC, with a provider token from `POST /auth/token`:

```bash
export API=http://127.0.0.1:36100
read -rsp 'Provider token: ' TOKEN; printf '\n'; export TOKEN
read -rsp 'Tenant admin password (at least 8 characters): ' TENANT_PASS; printf '\n'; export TENANT_PASS

jq -n '{name: "tenant-a", display_name: "Tenant A", admin_username: "alice", admin_password: env.TENANT_PASS}' |
  curl -fsS -X POST "$API/provider/tenants" \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' --data-binary @- | jq

./provider/catalog/scripts/set-quota.sh tenant-a developer
unset TOKEN TENANT_PASS
```

The Cloud API picks a VNI and subnet from the pool, creates the tenant network on the hub, and turns internet access on unless `internet` is set to `false`. Without `set-quota.sh`, a tenant created through the API gets the Cloud API's default quota, not one of the packages above.

## 3. Prepare the services

- Make sure the tenant can reach the internet, or that the `dock-alpine-322` image and the provider's image cache are available. [Service catalog](../catalog/README.md)
- There is nothing to register for automatic recovery. The default policy of `failover.py` applies from the moment the tenant is created. [Recovery](../recovery/README.md)
- The placement policy follows `SCHED_DEFAULT`. [Scheduler](../scheduler/README.md#current-configuration)

## 4. Handover and verification

1. Give the portal URL and the credentials to the customer through the agreed channel.
2. Ask the customer to log in, run a test service, and check that they can reach it.
3. Check the tenant's usage under **Billing**. If it does not appear yet, follow the [metering runbook](metering-billing.md#if-usage-does-not-appear).
