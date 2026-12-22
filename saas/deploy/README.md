# VDC Notes SaaS CI/CD Guide

This guide explains the VDC Notes application pipeline: from `git push` until the application runs in production, without anyone typing a deploy command. The pipeline meets the **CI/CD → Application pipeline** part of the final project document. It uses the same tools as the `iac-lab` examples, in the same way: as a **tenant**, through the `paas` CLI that calls the PaaS API on the portal.

This pipeline belongs to the SaaS repository **vdc-notes** (`github.com/Anamm15/vdc-notes`), separate from the provider repository `FP-awan-petir`. The FP document calls it the *SaaS repo*.

| File | Contents |
| --- | --- |
| [`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml) | the GitHub Actions pipeline definition |
| [`deploy/release.sh`](release.sh) | one release to one PaaS application: bootstrap, rolling update, smoke test, rollback |
| [`deploy/test_release.py`](test_release.py) | tests of `release.sh` with a fake `paas` and `curl` (also run by the pipeline) |
| [`deploy/deploy.sh`](deploy.sh) | the first manual deployment (Phase 7 point 1 acceptance), before the pipeline is active |

## 1. Pipeline flow

```
push to main
  │
  ├─ 1. test        GitHub-hosted: lint, type check, unit tests, release.sh tests ── failure → stop, production unchanged
  │
  ├─ 2. publish     campus runner: docker build . → ghcr.io/<owner>/vdc-notes/saas:<commit-sha>
  │                 check that the image can be pulled without a login (like the container hosts do)
  │
  ├─ 3. staging     release.sh saas-staging <image>   → paas deploy saas-staging, smoke test /health and /login
  │
  └─ 4. production  release.sh saas <image>           → paas deploy saas (rolling update), smoke test
                    smoke test fails → deploy the previous image again (rollback), the run stays red
```

How it maps to the requirements of the FP document:

| FP requirement | Implementation |
| --- | --- |
| Test: lint and unit tests, a failure stops the pipeline | the `test` job: `pnpm lint`, `pnpm typecheck`, `pnpm test` (16 tests: tenant isolation, accounts, validation, metering), and the `release.sh` tests. The other jobs depend on it (`needs`). |
| Build and push the image `saas:<commit-sha>` | the `publish` job on the campus runner pushes to GHCR with `GITHUB_TOKEN` (`packages: write`). A rerun uses the existing tag. |
| Deploy to staging (`deploy saas-staging saas:<sha>`) + smoke test of health and one real page | the `staging` job: `paas deploy saas-staging …`, then `GET /health` and `GET /login` must return HTTP 200. |
| Deploy to production (`deploy saas saas:<sha>`) as a rolling update | the `production` job: `paas deploy saas …` with the number of replicas currently active. The PaaS replaces the replicas one by one, so the application keeps serving. |
| Production smoke test fails → deploy the previous tag (rollback) | `release.sh` records the active image before the rollout. If the rollout or the smoke test fails, that image is deployed again and checked again. |
| Secrets: a tenant account just for the pipeline, a login on every run | the secrets `VDC_USER`/`VDC_PASS` in GitHub Environments. `release.sh` downloads the `paas` CLI and logs in again in every job, because a token is only valid for 8 hours. |
| Container hosts pull the image over the tenant's internet | the `publish` job fails if the GHCR package cannot be pulled anonymously. |

### What the smoke test checks

The smoke test retries up to `SMOKE_TRIES` times (12 × 5 seconds by default), because the router needs a moment after a rollout. It passes when all of these conditions are met:

1. `paas list APP`: **every** replica is `running` with the released image, the application's URL has not changed, and in production the replicas are on different physical hosts (`REQUIRE_SPREAD`).
2. `GET <url>/health` → 200. This endpoint runs a query on PostgreSQL, so the database connection is tested too.
3. `GET <url>/login` → 200, as a real page rendered by Next.js.

### The first release from an empty tenant

If the application does not exist yet, `release.sh` creates the PostgreSQL storage (`notes-stage` for staging, `notes` for production) with `paas storage create`, then deploys with `SESSION_SECRET` and `METRICS_TOKEN` from the GitHub secrets, including the initial number of replicas. Later releases use the storage, env, and number of replicas that are currently active. Releasing the same image again means **no change** (`nothing to do`).

This way the SaaS can be rebuilt from an empty tenant with **one command**, as FP rule 3 requires:

```bash
VDC_PORTAL=http://<lab-pc>:8080 VDC_USER=... VDC_PASS=... \
SESSION_SECRET=... METRICS_TOKEN=... \
  bash deploy/release.sh saas ghcr.io/<owner>/vdc-notes/saas:<sha>
```

## 2. One-time setup

### 2.1 A self-hosted runner on a campus PC

Use a campus PC **outside the cluster** that can reach the portal (`http://<lab-pc>:8080`), the application URLs on their campus ports, GitHub, and GHCR.

GitHub runners are registered **per repository**. A `vdc` runner that already serves `FP-awan-petir` (the PaaS or iac-lab pipeline) does not automatically serve `vdc-notes`. Register a second runner on the same PC. The iac-lab script supports this through `VDC_RUNNER_DIR`.

1. On GitHub, open **vdc-notes → Settings → Actions → Runners → New self-hosted runner**, then copy the token (valid for 1 hour). This needs admin access to the `vdc-notes` repository.
2. Install the runner with the script from the provider repository. The script gives it the label `vdc` and runs it as a service. The example below is run from the root of a `vdc-notes` clone, with a clone of `FP-awan-petir` next to it (`../FP-awan-petir`). If it is somewhere else, only change the path of the script. `VDC_RUNNER_DIR` is the runner's installation folder, which can be anywhere as long as it differs from the `FP-awan-petir` runner's folder:

   ```bash
   export VDC_RUNNER_DIR="$HOME/actions-runner-vdc-notes"
   bash ../FP-awan-petir/iac-lab/ex4-cicd/runner/setup-runner.sh https://github.com/Anamm15/vdc-notes <TOKEN> vdc-notes-runner
   ```

3. Install Docker for the runner's account, then restart the runner service so that it picks up the new group:

   ```bash
   sudo apt-get install -y docker.io jq curl python3
   sudo usermod -aG docker "$USER"
   (cd "$VDC_RUNNER_DIR" && sudo ./svc.sh stop && sudo ./svc.sh start)   # the runner folder from step 2
   docker info --format '{{.ServerVersion}}'      # in a new login session: must print a version, not "permission denied"
   ```

### 2.2 The tenant and the pipeline account

- Use the SaaS tenant, for example `tenant-paas`, and create a **consumer account just for the pipeline** in the portal (**Members**). Do not use a provider account or a personal account.
- Capacity needed: production with two replicas on two physical hosts (two `lab-container` VMs), staging with one replica, two PostgreSQL instances (`paasdb-notes`, `paasdb-notes-stage`), and two campus ports for the routers. If the quota is too small, staging may use another tenant with a separate environment.
- The tenant's internet must be **on**, so that the container hosts can pull images from GHCR.

### 2.3 GitHub Environments, secrets, and variables

Create two environments in **Settings → Environments**: `notes-staging` and `notes-production`. Restrict both to the `main` branch (**Deployment branches → Selected branches → main**). Do not turn on *required reviewers*, because the FP asks for a push to reach production without intervention.

| Type | Name | Contents | Where |
| --- | --- | --- | --- |
| Variable | `PAAS_ENDPOINT` | the portal URL the runner can reach, e.g. `http://<lab-pc>:8080` | the repository or each environment |
| Secret | `VDC_USER`, `VDC_PASS` | the pipeline's consumer account | each environment |
| Secret | `SESSION_SECRET` | `openssl rand -hex 32` (at least 32 characters, fixed) | each environment |
| Secret | `METRICS_TOKEN` | `openssl rand -hex 32` (also used by the P5 SaaS meter) | each environment |
| Variable (optional) | `PRODUCTION_REPLICAS` | production replicas at the first release, `2` by default | `notes-production` |
| Variable (optional) | `STAGING_REPLICAS` | staging replicas at the first release, `1` by default | `notes-staging` |
| Variable (optional) | `REQUIRE_SPREAD` | `false` if there is only one physical host, `true` by default | `notes-production` |
| Variable (optional) | `ROLLBACK_DRILL_PATH` | only for the rollback drill (section 4) | `notes-production` |

The values on GitHub are only used at the first release (bootstrap). Later releases keep the env that is already active in the application.

**If `saas` was deployed by hand before the pipeline was active:** the old version of `deploy/deploy.sh` only set `SESSION_SECRET`, so the `/api/metrics/usage` endpoint for the SaaS meter (P5) is off (HTTP 404). Set `METRICS_TOKEN` once, with the same value as the GitHub secret:

```bash
metrics_token=$(openssl rand -hex 32); printf '%s\n' "$metrics_token"   # also store it in the METRICS_TOKEN secret
paas env saas METRICS_TOKEN="$metrics_token"                           # rolling restart, the data stays
```

The current version of `deploy/deploy.sh` also sets `METRICS_TOKEN` at the first deployment and stores it in `deploy/.secrets/metrics-token`.

### 2.4 The GHCR package must be public

The container hosts pull the image **without a login**. The first push creates the `vdc-notes/saas` package with private visibility, so the `publish` job stops with the message `Container hosts need anonymous pull access`. Open **GitHub → profile/organization → Packages → saas → Package settings → Change visibility → Public**, then click **Re-run failed jobs**.

## 3. Running it

**A normal release.** Change something in the application, then commit and push to `main` from the root of the `vdc-notes` clone:

```bash
git add src/app/page.tsx
git commit -m "SaaS: change the landing page text"
git push origin main
```

Open **vdc-notes → Actions → CI/CD**. A successful run shows four green jobs: `test` → `publish` → `staging` → `production`. The run's **Summary** lists the released image, the application URL, and the smoke test results.

To check production from a campus client:

```bash
paas list saas | jq '.[0] | {url, replicas: [.replicas[] | {image, state, physical_host_id}]}'
```

The image tag on every replica must match the SHA of the commit you just pushed (`git rev-parse HEAD`).

**Pull requests** to `main` only run the `test` job, with no build and no deployment. Code that fails the tests is therefore caught before it is merged.

**Once the pipeline is active, do not run `paas deploy saas …` from a laptop.** Production changes only through the pipeline. Keep the pipeline account's credentials in GitHub Environments only.

## 4. Rollback

**Automatic.** If the production rollout or its smoke test fails, `release.sh` deploys the image that was active before the release, then checks it again. The log shows `release <new-sha> failed, rolling back to <old-sha>`, and the run stays **red** so that the faulty release is visible. Staging is not rolled back: a staging failure stops the pipeline before production is touched.

**A rollback drill without breaking the code.** Set the `ROLLBACK_DRILL_PATH` variable in the `notes-production` environment to a path that does not exist, for example `/rollback-drill`. The production smoke test will get a 404 for that path, so the new release counts as failed and is rolled back, while staging still passes. Push a small commit, watch the rollback log, then **delete the variable** again.

**Manual, to a specific tag.** Open **Actions → CI/CD → Run workflow**, choose the `main` branch, then set `image` to a tag that still works, for example `ghcr.io/anamm15/vdc-notes/saas:<old-sha>`. The `redeploy` job deploys that image to production with the same rolling update and smoke test. Leave `image` empty to build and release the latest commit from scratch.

## 5. Evidence for D4 and the demo

D4 asks for *pipeline runs for one commit that reached production and one stopped by a failing test*.

1. **A commit that reached production.** Push a one-line change, for example a text in `src/app/page.tsx`. Save the URL of the run with four green jobs, the output of `paas list saas` showing that SHA tag, and a screenshot of the changed page.
2. **A commit stopped by a failing test.** Make a test wrong on purpose, then push to `main`:

   ```bash
   sed -i 's/email: "alice@example.test",/email: "wrong@example.test",/' tests/validation.test.ts
   git diff --stat                     # must be: 1 file, 1 line changed
   git commit -am "SaaS: deliberately failing test (D4 evidence)"
   git push origin main
   ```

   Save the run's URL: `test` is red, while `publish`, `staging`, and `production` are *skipped*. Make sure `paas list saas` still shows the previous SHA. Then restore the test with `git revert --no-edit HEAD && git push origin main`. This revert is a release that passes again.
3. (Optional) **Rollback**: the run from the drill in section 4, with the log line `rolling back to …`.

Save everything in the `evidence/` folder of the provider repository `FP-awan-petir` (run URLs, logs downloaded from each job, `paas list` output).

**During the demo (the PaaS part, 5 minutes):** push a one-line change as in step 1, then show the Actions page until the `production` job is green. After that, reload the application's URL. With a runner that is ready, a release takes a few minutes (an image build, then two rollouts and smoke tests), so push early in the demo session.

## 6. Local tests

Run these from the root of the `vdc-notes` repository. The commands are the same as in the `test` job:

```bash
pnpm install --frozen-lockfile
pnpm lint && pnpm typecheck && pnpm test
python3 -m unittest discover -s deploy -p 'test_*.py' -v
```

`test_release.py` tests `release.sh` without a cluster: the bootstrap from an empty tenant, a rolling update that keeps the URL, env, and replicas, the same image changing nothing, the rollback when the smoke test fails, the rollback drill, staging not being rolled back, and the rejection of wrong secrets and image references.

## 7. How it relates to the other pipelines

- **The PaaS infrastructure pipeline** ([`paas-infra.yml` in the FP-awan-petir repository](https://github.com/Anamm15/FP-awan-petir/blob/main/.github/workflows/paas-infra.yml)) manages the tenant and its PaaS declaratively: `vdc.py plan` and `ansible-playbook --check` on pull requests, apply on merge, and an idempotence check (`changed=0`). This SaaS pipeline runs on top of that PaaS and does not touch the infrastructure.
- **The customer repository template** ([`iac-lab/paas/customer`](https://github.com/Anamm15/FP-awan-petir/tree/main/iac-lab/paas/customer)) is a simpler example for other customer applications. This pipeline follows the same pattern, with a separate staging job, repeated smoke tests, and the rollback in `release.sh` added.

## 8. Troubleshooting

| Symptom | Cause | Action |
| --- | --- | --- |
| No run appears after a push | the commit only changed `.md` files | this is intended (the `paths-ignore` filter). Use **Run workflow** if needed. |
| `publish` keeps waiting (*queued*) | no `vdc` runner is online **for the vdc-notes repository** | check **vdc-notes → Settings → Actions → Runners**, then run `cd <runner-folder> && sudo ./svc.sh status` on the runner PC (the `VDC_RUNNER_DIR` folder from section 2.1) |
| `permission denied … docker.sock` | the runner's account is not in the `docker` group yet | section 2.1 step 3, restart the runner service |
| `Container hosts need anonymous pull access` | the GHCR package is private | section 2.4 |
| `needs SESSION_SECRET … for its first deploy` | the secret has not been set in the environment | section 2.3 |
| Smoke test: `is not yet fully on <sha>` until it gives up | a replica fails to start (the image cannot be pulled, a crash, 128 MB RAM is not enough) or there are too few physical hosts for `REQUIRE_SPREAD` | `paas logs saas`, `paas list saas`. Check the tenant's internet. With one physical host, set `REQUIRE_SPREAD=false`. |
| Smoke test `/health` 503 | the PostgreSQL instance `paasdb-notes` is down | CaaS portal → Containers → `paasdb-notes`, or `paas storage create notes`. See [README section 7](../README.md#7-storage-persistence). |
| `The active deployment has mixed revisions` | the previous rollout stopped halfway | use **Run workflow** with the correct image so that all replicas are the same |
| Login fails (`401`) | the pipeline account's password changed | update the `VDC_PASS` secret in both environments |
