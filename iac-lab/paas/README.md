# VDC PaaS

Customers install one executable and receive one provider URL. The CLI signs in through the Cloud API and sends application commands to the provider. The provider runs a fixed Ansible playbook using the customer's tenant token. Each application has one Nginx container and one campus port. The replicas use internal tenant ports.

## Customer setup

You need Python 3, `curl`, a customer account, and the provider's portal URL. Run these commands from any directory on your own computer. Replace the example URL with the one given by the provider.

```bash
provider_url=https://paas.example.edu
mkdir -p "$HOME/.local/bin"
curl -fsS "$provider_url/addon/paas/client" -o "$HOME/.local/bin/paas"
chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"
paas login
```

`paas login` prompts for the provider URL, username, and password. The terminal hides the password as you type. The CLI stores the provider-issued token in a user-only file under `~/.config/vdc-paas/` or `XDG_CONFIG_HOME`. Sign in again when the token expires. Add `$HOME/.local/bin` to your shell's PATH if it is missing in a new session.

| Command | What it does |
| --- | --- |
| `paas login [URL] [USERNAME]` | Sign in. Omitted values are prompted for. The `--password-stdin` option is for CI. |
| `paas logout` | Remove the local session file. |
| `paas deploy APP IMAGE [--port PORT]` | Deploy an HTTP image and return its campus URL. The default container port is 80. Deploying a different tag or digest to the same app performs a rolling update and keeps its URL. |
| `paas scale APP COUNT` | Set the replica count. Counts above the available spoke capacity are rejected. |
| `paas logs APP` | Show recent output from the Nginx router and the active replicas. |
| `paas env APP KEY=VALUE` | Set one application environment variable and roll out the change. Quote assignments containing spaces. |
| `paas delete APP` | Delete the app's containers and release its campus port. The tenant's container-host VMs are available for subsequent deploys. |
| `paas list [APP]` | Show app URLs, images, replica health, and verified spoke placement as JSON. |

Application names use up to 12 lowercase letters, digits, or hyphens and start with a letter. Use an image that the container hosts can pull and that responds successfully to HTTP on `/`. Publish a unique tag or digest for each revision.

## Customer acceptance test

Run the commands below from a client on the campus network. Start with a fresh test app and keep the URL for the whole test.

1. Deploy and check the campus URL.

   ```bash
   paas deploy demo nginx:alpine &&
   url=$(paas list demo | jq -er '.[0].url | strings | select(startswith("http://"))') &&
   curl -fsS "$url/"
   ```

2. Scale to two replicas. Confirm both are running and their `spoke` values differ. Each request uses the same URL. Repeat the requests and expect two names in the `X-PaaS-Replica` response header.

   ```bash
   paas scale demo 2
   paas list demo | jq -e '
     .[0].replicas | length == 2 and
     all(.[]; .state == "running" and (.spoke | type == "string")) and
     ([.[].spoke] | unique | length == 2)
   '
   for request in 1 2 3 4 5 6; do
     curl -fsS -D - -o /dev/null "$url/"
   done | awk 'tolower($1) == "x-paas-replica:" {print $2}' | sort -u
   ```

3. Run `paas logs demo` and `paas env demo DEMO_GREETING=phase6`. Verify that traffic still reaches both spokes. To check the value directly, run `printenv DEMO_GREETING` from each replica's Exec panel in the tenant portal.
4. Send repeated requests to the URL in a second terminal while running `paas deploy demo httpd:alpine`. Expect HTTP 200 during the rollout and two replicas on the new image afterward. Try `paas deploy demo alpine:3.22` to exercise failure recovery. That image never serves HTTP and the previous revision should continue serving.
5. Run `paas scale demo 1`, check the URL again, then run `paas delete demo`. Expect an empty result from `paas list demo` and a released campus port.

The test needs two Ready spokes and sufficient tenant quota, typically a Developer or Project tenant. When all spokes are occupied by replicas of one app, the router drains a single replica and sends requests to the other spokes while the provider replaces it. A single-replica app needs a spare spoke for a rolling update so the old replica can serve until the new one is healthy.

## Provider installation

1. Bring up the Cloud API and the campus edge. Provide at least two Ready spokes, each able to run a `lab-standard` container-host VM. Use `sudo ./cluster.sh hubctl nodes` from `vdc-cluster/` to verify capacity. Two spokes can run on one physical computer. Use spokes on different computers when collecting evidence for the assignment's cross-laptop requirement.
2. Install the placement plug-in from the provider checkout. Assign the policy to each PaaS tenant during onboarding.

   ```bash
   cd vdc-cluster
   sudo ./cluster.sh sched install ../iac-lab/paas/paas-spread.sh
   sudo ./cluster.sh sched mode active
   sudo ./cluster.sh hubctl tenant set 'tenant-name' policy paas-spread
   ```

   The scheduler excludes the hub and occupied spokes for PaaS host requests. CaaS checks the actual VM placement before marking the container host ready. If an old host lacks verified placement or two old hosts share a spoke, use a fresh test tenant or migrate the apps and replace the affected empty hosts in the portal. A failed empty host consumes a host slot until it is cleared.
3. From the repository root, install the provider's Python dependencies and run the new PaaS API.

   ```bash
   python3 -m venv iac-lab/paas/.venv
   iac-lab/paas/.venv/bin/pip install -r iac-lab/paas/requirements.txt
   iac-lab/paas/.venv/bin/python iac-lab/paas/server.py --public-url 'https://paas.example.edu'
   ```

   The PaaS API listens on localhost port 8093. Its default Cloud API and CaaS origins are `http://127.0.0.1:36100` and `http://127.0.0.1:8091`. Use `--api` and `--caas` to override them. Run the API under your service supervisor and give customers the HTTPS portal origin used by your reverse proxy.
4. Restart CaaS with the updated code using its existing state directory. Start the portal with both add-ons and retain any arguments used by your deployment.

   ```bash
   ./services/catalog/start-containers.sh
   ```

   Run the portal separately.

   ```bash
   python3 vdc-portal/portal.py --api http://127.0.0.1:36100 \
     --meter-config vdc-portal/metrics.json \
     --addon containers=http://127.0.0.1:8091 \
     --addon paas=http://127.0.0.1:8093
   ```

   Check `GET /addon/paas/health` through the customer-facing portal URL. The public portal also forwards `POST /auth/token` to the Cloud API.

## Declarative infrastructure and its pipeline

Use an empty PaaS-enabled tenant to test the provider's IaC. From the repository root with the provider virtual environment active, supply `VDC_API`, `VDC_PORTAL`, `VDC_USER`, and `VDC_PASS` for the dedicated infrastructure tenant. Run the following commands.

```bash
python iac-lab/vdc.py plan -f iac-lab/paas/tenant.yaml
ansible-playbook iac-lab/paas/site.yml --check --diff
python iac-lab/vdc.py apply -y -f iac-lab/paas/tenant.yaml &&
  ansible-playbook iac-lab/paas/site.yml
python iac-lab/vdc.py plan -f iac-lab/paas/tenant.yaml
ansible-playbook iac-lab/paas/site.yml
```

The first plan shows the CaaS resources needed by `apps.yml`. The first apply creates two container-host VMs on distinct spokes, the demo router, and two replicas. The final plan should report no IaaS changes and the second playbook run should report `changed=0`. `tenant.yaml` handles optional baseline IaaS resources. The playbook uses the CaaS API to provision the container hosts.

In the provider repository, set `VDC_API` and `VDC_PORTAL` as Actions variables and `VDC_USER` and `VDC_PASS` as secrets. Open a same-repository PR and check the plan comment. Merging to `main` runs apply, fails on a non-idempotent second run, and verifies the two spokes and the campus URL. [Infrastructure workflow](../../.github/workflows/paas-infra.yml)

## Customer application CI/CD

Copy the contents of [customer/](customer/) including its hidden `.github` directory to a separate customer application repository. The included app provides `/` and `/health` to exercise the pipeline. For your own app, keep those endpoints or update the smoke tests and the Docker build.

Set `PAAS_ENDPOINT` as an Actions variable and `VDC_USER` and `VDC_PASS` as secrets for a dedicated customer tenant account. Enable tenant internet access. The pipeline pushes `ghcr.io/<owner>/<repo>/saas:<commit-sha>` using the repository's Actions token. Configure the GHCR package for public pulls so the tenant VMs can fetch it. On the first release, open the package settings after the image has been published, make it public, and rerun the release if staging could not pull the new image. [GitHub package visibility](https://docs.github.com/en/packages/learn-github-packages/about-permissions-for-github-packages)

Every push to customer `main` runs lint and unit tests before Docker build and publish. The release installs the public `paas` executable, logs in, deploys `saas-staging`, and checks both HTTP endpoints. It then rolls out `saas`, verifies two production replicas, and checks both endpoints again. If production fails after an earlier successful revision, the workflow redeploys that earlier image and fails the release job so the rollback is visible. [Customer workflow](customer/.github/workflows/application.yml)

### Runner setup and verification

Use a Linux campus PC outside the cluster with Python, `venv`, Docker, `curl`, and `jq`. Give the runner account access to Docker. The runner needs network access to the provider, campus URLs, GitHub, and GHCR. Register a runner labeled `vdc` for both repositories through your GitHub organization runner group, or register two repository runners on the same campus PC using distinct installation directories.

Obtain each short-lived registration token in **Settings → Actions → Runners → New self-hosted runner**. On a Debian or Ubuntu runner PC, the existing IaC lab setup script can register each runner.

```bash
iac-lab/ex4-cicd/runner/setup-runner.sh '<provider-repo-url>' '<provider-runner-token>' vdc-infra
VDC_RUNNER_DIR="$HOME/actions-runner-customer" \
  iac-lab/ex4-cicd/runner/setup-runner.sh '<customer-repo-url>' '<customer-runner-token>' vdc-customer
```

Verify the application pipeline with two commits. Push a passing change to the sample page and confirm the staging and production runs reach HTTP 200 with the new image. Then push a commit with a failing unit test and confirm the release job is skipped. To test rollback, push a version whose `/health` check fails in production only, for example by reading a production-specific environment variable set on the `saas` app. The staging check should pass, the release job should fail, and `paas list saas` should show the previous image.

For D3, have a teammate install and run the public CLI from campus and record the campus response, the two spoke names, the PR plan, and the second apply's `changed=0` recap.
