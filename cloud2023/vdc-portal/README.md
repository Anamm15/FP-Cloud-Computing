# vdc-portal: a web console for vdc-cluster

A web console in the style of a public cloud's, for the cloud API of vdc-cluster (the kit's
`cloud/` folder). Tenants create and run VMs and follow their bill; the provider onboards
tenants, sets quotas and prices and watches the nodes; the auditor reads the audit log and the
metering.

It is separate from the kit and changes nothing in it: it uses the API's endpoints as they are.

| File | What it is |
|---|---|
| `index.html` | the console: one page, HTML and JavaScript, no build step, nothing loaded from the internet |
| `portal.py` | serves the page and passes its API calls on to the cloud API (Python 3.8+, standard library only) |
| `test_portal.py` | tests for `portal.py` against a stand-in API: `python3 test_portal.py` |
| `vdc-passwd.sh` | sets the password of any API account, the provider's own included (main PC, root) |

The add-on meter (`vdc_meter.py`, `metrics.json`, its examples and tests) is in
[`provider/meter`](../../provider/meter/README.md). `portal.py` imports it from there to show the charges.

## Running it

The cloud API must be running (`sudo ./cluster.sh cloud start` in the kit). Then, on any machine
that reaches the API, for example the main PC:

```sh
python3 portal.py --api http://10.20.1.1:36100
# vdc-portal on http://0.0.0.0:8080/  ->  API http://10.20.1.1:36100
```

Open `http://<that machine>:8080/` and log in with an API account: the provider (`admin` and the
password from `sudo ./cluster.sh cloud admin`), a tenant user, or an auditor.

| Option | Default | |
|---|---|---|
| `--api` | `$VDC_API`, else `http://127.0.0.1:36100` | the cloud API, as this machine reaches it |
| `--public-api` | `$VDC_API_PUBLIC`, else `--api` | the cloud API as browsers reach it |
| `--bind` | `0.0.0.0` | address to listen on |
| `--port` | `8080` | port to listen on |
| `--meter-config` | `$VDC_METER_CONFIG` | `metrics.json` of `vdc_meter.py`: show its charges in the console |
| `--addon NAME=URL` | `$VDC_PORTAL_ADDONS` (comma-separated) | an add-on service, e.g. `containers=http://127.0.0.1:8091` (vdc-containers) or `k8s=http://127.0.0.1:8092` (vdc-k8s): `/addon/NAME/...` is passed on to it; repeat for more |
| `--quiet` | | no request log |

Why a small server and not just the file: the API sends no CORS headers, so a browser lets a page
call it only from the API's own origin. `portal.py` gives the page and the API one origin by
passing `/auth/`, `/tenant/`, `/provider/`, `/audit/` and `/carrier/` on to the API, headers and
answers unchanged (`502` when the API doesn't answer).

Two things are not passed through and open on the API's own address instead: web consoles (ttyd
needs a WebSocket) and `/docs`. The page learns that address from `/config.json`. When the portal
runs on the main PC with `--api http://127.0.0.1:36100`, set `--public-api` to the address
students use, e.g. `--public-api http://<lab-pc>:36100`, so their consoles open.

To keep it running, start it from a systemd unit, `tmux`, or `nohup python3 portal.py ... &`.

## Service catalog

When the portal runs from this repository, it reads `provider/catalog/vm/{quotas,flavors,images}.json`
and the container catalog in `provider/catalog/containers/`.
Tenant onboarding defaults to the Student quota plan. Providers can select a different plan
or apply one to an existing tenant from its Quota dialog. The API stores the resulting limits.

The instance form offers catalog machine types and images that are registered in the Cloud API.
It uses live specifications and prices, checks remaining tenant quota, and pairs images with
machine types that meet their RAM and disk requirements. Use the catalog's `scripts/apply.sh` to
register missing entries. A standalone portal without the catalog uses the API's full inventory.

Consumers can compare VM types, VM images, container sizes, container images, quota plans,
and configured metered rates under **Billing → Pricing**. The pricing page shows every
catalog VM type and image, with an availability column for registration in the Cloud API.
The catalog shows the IDR rate for each VM type. Container sizes show the per-hour service rate when
the container vCPU meter is configured. Container host VMs appear separately as VM charges.

## Pages

| Role | Pages |
|---|---|
| consumer | dashboard; VM instances (create with a cost estimate and the equivalent REST request; start, stop, reboot, delete, web console, tunnels); images; VPC network; connect (ssh commands, `~/.ssh/config`); SSH keys; web consoles; jobs; billing; members |
| provider | dashboard (health, capacity, revenue); tenants (onboard, quota, internet, members, keys, off-board); accounts; import from hub; every tenant's VMs; images (import); machine types and prices; nodes (add spokes, evict); physical hosts; underlay; tunnels; jobs; billing; audit |
| auditor | dashboard; audit log (filters, CSV); tenant reports; command journal; underlay; metering (the billing pages, read only) |

More pages appear when what they need is there:

| Pages | Shown when | Consumer | Provider | Auditor |
|---|---|---|---|---|
| External access / Edge addresses | the kit has campus ports, extra addresses and floating IPs | book, attach, detach and give back floating IPs; open and close campus ports; reserve and release extra addresses; quota bars on the dashboard | every tenant's, the free pool; take any back; the three limits in a tenant's quota | the floating IP pool |
| Containers, Compose stacks, Container hosts | `--addon containers=...` (vdc-containers) | run a container (form with the equivalent REST request), logs, a command in it, start, stop, restart, delete; deploy and delete stacks; delete empty hosts | every tenant's; stop, start, delete | read only |
| Kubernetes clusters | `--addon k8s=...` (vdc-k8s) | create, scale, delete; nodes and their Kubernetes state; kubeconfig (tunnel, inside, floating IP); run kubectl with a manifest; Services and what is reachable from campus; sync | every tenant's; sync, delete | read only |

Each add-on page has the add-on's recent operations; a click on one shows its log: every
command it ran, and on which host.

Passwords: the API keeps only a hash, so nobody can look a password up. The provider resets one
under Accounts (or a tenant's Members) with the key icon: the console deletes the account and
creates it again with the same name, role, tenant and admin flag and the new password, and shows
the password once. The tenant's VMs and keys are not touched. A login the user already has keeps
working until it expires (8 hours).

Long operations (create, delete, power, image import, adding spokes) answer `202`. The console
follows each job under the bell icon and reloads the page when the job ends.

## Changing a password from the shell: vdc-passwd.sh

The console's reset works for every account but the provider's own, because the API does not let
an account delete itself. `vdc-passwd.sh` works for all of them, admin included. Run it on the
main PC, as root. `-k` names the kit folder; without it the script uses `$VDC_KIT`, else the
folder you are in:

```sh
sudo ./vdc-passwd.sh -k <kit> -l               # the accounts: user, role, tenant, admin
sudo ./vdc-passwd.sh -k <kit> alice            # asks for the new password twice
sudo ./vdc-passwd.sh -k <kit> -r tari          # a random password, printed once
sudo ./vdc-passwd.sh -k <kit> admin            # the provider's own account
```

It writes a new hash, in the API's own format, into `state/cloud/cloud.db`, so the account keeps
its role, tenant, admin flag and creation date, and it adds a `user.password` event to the audit
log. For `admin` it also updates `state/cloud/admin-password`, so `sudo ./cluster.sh cloud admin`
shows the new password. The API can keep running. It needs only `python3`, which the kit's cloud
API needs anyway; nothing in the kit is changed.

A login the user already has stays valid until it expires (8 hours).

## Billing

- **Overview:** cost this month so far, a forecast for the month (so far, plus the VMs running
  now at their price for the hours left), last month, cost per day over 30 days, cost per VM (or
  tenant) and per machine type. A monthly budget can be set as a reminder; it is kept in the
  browser and stops nothing (quotas do that).
- **Reports:** a period (this month, last month, 7, 30 or 90 days, or from–to), grouped by VM,
  machine type or tenant, with a CSV export. Periods over 45 days are charted per week.
- **Invoices:** one per tenant and calendar month (UTC); print it (or save as PDF) or export CSV.
  The current month shows as open.
- **Pricing:** the machine types and their price per hour.

The API's usage report covers "since a date until now". The console gets a closed period, such
as last month, as *usage since its start minus usage since its end*, line by line, and the cost
per day the same way, one report per day boundary. The result is the same as summing the
metering samples of that period.

Enter prices in rupiah. The API stores numeric amounts and the portal formats them as `Rp`.
Billing reports and invoice CSV exports include an `IDR` currency code. The login token stays
in the browser tab, so closing the tab logs out.

Additional metrics (disk, tunnels, containers, PaaS, SaaS) and their prices:
[`provider/meter`](../../provider/meter/README.md).
