# VDC Notes — Multi-Tenant SaaS Application (Phase 7, P4)

A multi-tenant *notes* application based on **Next.js** (UI + API in one image) with a shared **PostgreSQL** database (`postgres:16-alpine` from the CaaS catalog). Each customer signs up for their own account and can only view, change, and delete their own notes.

```text
Browser ──> PaaS Router (Nginx, campus port) ──> notes replica A (spoke 1) ─┐
                                              └─> notes replica B (spoke 2) ─┴─> notes-db (postgres:16-alpine, CaaS)
```

---

## 1. Prerequisites

- **Node.js 22+** (preferably through `nvm`) and **pnpm** (`corepack enable`)
- **Docker** (for local PostgreSQL and for building/testing the container image)
- **`curl`**, **`jq`**, and **`openssl`** (for the deploy scripts, API tests, and generating secrets)

### Install Node.js 22 (if you do not have it)

```bash
# Install nvm (the Node.js version manager)
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash

# Load nvm into the current terminal session
source ~/.bashrc

# Install Node.js 22 LTS, enable pnpm through corepack, and verify
nvm install 22
corepack enable
node -v && pnpm -v
```

### Install Docker (if you do not have it)

```bash
# Install Docker Engine
sudo apt update && sudo apt install -y docker.io

# Add your user to the docker group so you do not need sudo
sudo usermod -aG docker "$USER"

# Activate the docker group in this terminal right away (or log out and back in)
newgrp docker
```

---

## 2. Running Locally (Development)

Run all the commands below from the `application/` folder.

### Step 1 — Start a local PostgreSQL

```bash
# Run a PostgreSQL 16 container on port 5432 for development
docker run -d --name notes-dev-db -p 5432:5432 \
  -e POSTGRES_USER=notes \
  -e POSTGRES_PASSWORD=notes-dev-password \
  -e POSTGRES_DB=notes \
  postgres:16-alpine
```

> If the `notes-dev-db` container was created earlier and is stopped, just run `docker start notes-dev-db`.

### Step 2 — Prepare the environment variables (`.env.local`)

```bash
# Copy the environment template to .env.local (this file is not in git)
cp .env.example .env.local

# Generate a random 64-character hex string for SESSION_SECRET and METRICS_TOKEN
openssl rand -hex 32
```

Open `.env.local`, then replace the values of `SESSION_SECRET` and `METRICS_TOKEN` with the output of `openssl rand -hex 32` (at least 32 characters). The default `DATABASE_URL` already matches the `notes-dev-db` container from Step 1:

```env
DATABASE_URL=postgres://notes:notes-dev-password@127.0.0.1:5432/notes
SESSION_SECRET=<output-of-openssl-rand-hex-32>
METRICS_TOKEN=<output-of-openssl-rand-hex-32>
COOKIE_SECURE=false
```

### Step 3 — Install the dependencies and start the server

```bash
# Download all the Node.js packages needed
pnpm install

# Run Next.js in development mode at http://localhost:8080
pnpm dev
```

The tables (`users`, `notes`, `usage_daily`) are created automatically when the application first connects to PostgreSQL, so no manual migration is needed.

### Step 4 — Verify by hand in the browser

1. Open `http://localhost:8080` → make sure the landing page appears (HTTP 200).
2. Check `http://localhost:8080/health` → it must show `ok`.
3. Click **Sign up**, register as customer A (e.g. `alice@customer-a.test`), then create, edit, and delete notes.
4. Click **Log out**, then register as customer B (e.g. `bob@customer-b.test`) → make sure customer A's notes **do not appear**.

---

## 3. Running the Tests & Build

These commands are exactly the ones the CI/CD pipeline runs:

```bash
# Check the code style rules (ESLint)
pnpm lint

# Check the TypeScript types without producing build files
pnpm typecheck

# Run all unit tests (tenant isolation, accounts, validation, P5 metering) with pg-mem (no running PostgreSQL needed)
pnpm test

# Build the Next.js application in production mode (output: standalone)
pnpm build
```

---

## 4. Building & Testing the Docker Image (Simulating the PaaS Limits)

The PaaS limits each replica to **0.25 vCPU** and **128 MB RAM** on port **8080**. You can test this locally before pushing to GHCR:

```bash
# Build the multi-stage Docker image (Next.js standalone)
docker build -t vdc-notes:local .

# Run the container with exactly the same resource limits as the PaaS (0.25 CPU, 128 MB RAM)
docker run --rm -p 8080:8080 --cpus=0.25 --memory=128m --network host \
  --env-file .env.local \
  vdc-notes:local
```

In another terminal, check the endpoints' responses and the memory usage:

```bash
# Check the landing page (must be 200) and the DB health check (must be 200 ok)
curl -i http://127.0.0.1:8080/
curl -i http://127.0.0.1:8080/health

# Check the container's actual RAM usage
docker stats --no-stream
```

---

## 5. Evidence of Data Isolation Between 2 Customers & Metering (P4 & P5)

This can be run against a local server (`url=http://127.0.0.1:8080`) or the campus URL after deployment (`url=$(paas list saas | jq -r '.[0].url')`):

```bash
# Set the application's target URL
url="http://127.0.0.1:8080"

# Customers A and B sign up with separate cookies
curl -s -c /tmp/a.txt -H 'Content-Type: application/json' \
  -d '{"email":"a@customer-a.test","password":"password-a"}' "$url/api/auth/signup"
curl -s -c /tmp/b.txt -H 'Content-Type: application/json' \
  -d '{"email":"b@customer-b.test","password":"password-b"}' "$url/api/auth/signup"

# Customer A creates 1 note and stores its ID
id=$(curl -s -b /tmp/a.txt -H 'Content-Type: application/json' \
  -d '{"title":"Secret A","body":"Belongs to customer A only"}' "$url/api/notes" | jq -r '.note.id')

# Customer B tries to list notes, read A's note directly by ID, and delete it
curl -s -b /tmp/b.txt "$url/api/notes"                                     # Must be {"notes":[]}
curl -s -o /dev/null -w '%{http_code}\n' -b /tmp/b.txt "$url/api/notes/$id" # Must be 404
curl -s -o /dev/null -w '%{http_code}\n' -b /tmp/b.txt -X DELETE "$url/api/notes/$id" # Must be 404

# Customer A can still read their own note
curl -s -b /tmp/a.txt "$url/api/notes/$id"                                  # Must be 200 + the contents of A's note
```

### Check the Per-Customer Metering Endpoint (for P5 / `vdc_meter.py`)

```bash
# Get the number of notes, storage size (bytes), and number of API requests per customer
curl -s -H "Authorization: Bearer <METRICS_TOKEN>" "$url/api/metrics/usage" | jq .
```

---

## 6. Deploying from an Empty Tenant (Phase 7 Point 1)

Run this from a checkout of the VDC Notes repository on a computer that can reach the portal and the campus URLs. Use a **consumer** account of the tenant where the SaaS will be deployed. The accounts of customers A and B are created after the deployment, on the VDC Notes `/signup` page.

You need Bash, Python 3, `curl`, `jq`, and `openssl`. The tenant needs access to the image registry, quota for container hosts with room for PostgreSQL, the router, and one replica, and one campus port for the router.

### 1. Download the CLI and log in as a consumer

Use the same portal URL as in the phase 6 Nginx demo.

```bash
read -rp 'PaaS portal URL: ' VDC_PORTAL
VDC_PORTAL="${VDC_PORTAL%/}"
curl -fsS "$VDC_PORTAL/addon/paas/health"

mkdir -p "$HOME/.local/bin"
curl -fsS "$VDC_PORTAL/addon/paas/client" -o "$HOME/.local/bin/paas" &&
  chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"

paas login "$VDC_PORTAL"
paas list
```

Enter the consumer username and password when asked. For a tenant without applications, `paas list` returns `[]`. If the portal's health endpoint reports that the PaaS add-on is not available, ask the provider to start the phase 6 PaaS service before you continue.

### 2. Prepare the application image

If a VDC Notes image is already available, enter its full reference including the tag or digest.

```bash
read -rp 'VDC Notes image reference: ' notes_image
```

If there is no image yet, run the following block from the root of the VDC Notes repository on a machine with Docker and write access to a registry. This example uses the GitHub Container Registry. Choose a new tag for each build.

Run `docker info --format '{{.ServerVersion}}'` before building. If the socket belongs to the `docker` group and `getent group docker` already lists your account, open a shell with `newgrp docker` in a Linux terminal, or log out and back in. Enter the image name and tag again after opening the new shell.

```bash
read -rp 'Image name (e.g. ghcr.io/owner/vdc-notes): ' image_repo
read -rp 'Release tag (e.g. phase7-v1): ' image_tag
notes_image="$image_repo:$image_tag"
docker build -t "$notes_image" . &&
  docker login ghcr.io &&
  docker push "$notes_image"
```

The container hosts must be able to pull the image without the Docker login on the customer's computer. For a demo image on GHCR that may be shared, set the package's visibility to public. If the Docker CLI is available, check the manifest with an empty registry configuration so that the check does not use local credentials.

```bash
(
  registry_config=$(mktemp -d) || exit
  trap 'rmdir -- "$registry_config"' EXIT
  docker --config "$registry_config" manifest inspect "$notes_image" >/dev/null
)
```

### 3. Create the storage, then deploy the SaaS

```bash
notes_url=$(bash deploy/deploy.sh saas "$notes_image" notes) &&
  printf '%s\n' "$notes_url"
```

The script uses the `paas` session from step 1 and runs this sequence.

1. `paas storage create notes` prepares `paasdb-notes` on the tenant's internal network. Wait for a result with `state: running`. Run this command on its own first if you want to check the storage before deploying. The script reuses storage with the same name.
2. `paas deploy saas IMAGE --port 8080 --storage notes` runs the application. On the first deployment, the script passes a random `SESSION_SECRET` through a temporary `--env-file`. An empty tenant gets one replica. Redeploying an active application keeps its secret and number of replicas.
3. The script makes sure the replicas are `running` and that `/` and `/health` return HTTP 200. The campus URL is written to stdout.

`notes` is the name of the storage binding for the cloud tenant that is logged in. The PaaS sets `PAAS_STORAGE=notes` and a `DATABASE_URL` with the PostgreSQL endpoint and credentials on the application server. At signup, each SaaS customer gets their own ID. The application takes that ID from the session and uses `user_id` in every notes operation. Sessions are also tied to the storage connection, so changing the connection invalidates old sessions. For a redeployment that must use the same data, use the same storage name.

### 4. Prove the isolation of two customers

```bash
paas list saas | jq '.[0] | {url, replicas}'
python3 tests/check_isolation.py "$notes_url"
```

The result `PASS` means that two new accounts signed up and saved their own notes. The list only contains notes of the logged-in account. Requests to read, change, and delete the other account's notes get HTTP 404 in both directions. The script deletes the notes it created after the test. Save the output as evidence for phase 7 point 1.

To demonstrate the result in the UI, open `$notes_url/signup` in two separate browser profiles, sign up with different email addresses, then create one note in each profile. Open the **Notes** page in both profiles and show which notes each account can see.

To diagnose a deployment, run `paas logs saas`. For PostgreSQL connection problems, `paas storage create notes` checks or starts the same storage.

### 5. Later releases through the CI/CD pipeline

The manual deployment above is only for the initial acceptance. Once the [CI/CD pipeline](.github/workflows/ci-cd.yml) is active, production changes **only** through a push to `main`: test → image `saas:<commit-sha>` on GHCR → staging `saas-staging` → production `saas` (rolling update) → automatic rollback if the production smoke test fails. A manual rollback to an old tag also goes through the pipeline (**Run workflow** with the `image` input).

Setting up the runner, secrets, and GitHub environments, the rollback drill, and the D4 evidence are covered in the [CI/CD guide](deploy/README.md).

---

## 7. Storage Persistence

Rolling out, scaling, or deleting the application keeps the storage. The data also survives when PostgreSQL is restarted in the same container. Losing the PostgreSQL container, its disk, or the spoke that hosts it requires recovery from a backup.

---

## 8. API Endpoint Summary

| Method & Path | Authentication | Purpose |
| --- | --- | --- |
| `GET /` | No login | Landing page (always 200, no DB, for the PaaS probe) |
| `GET /health` | No login | 200 `ok` if the DB connection is healthy, otherwise 503 |
| `POST /api/auth/signup` | No login | Register a new account `{email, password}` + set the session cookie |
| `POST /api/auth/login` | No login | Log in `{email, password}` + set the `notes_session` cookie |
| `POST /api/auth/logout` | No login | Clears the session cookie |
| `GET /api/auth/me` | Session cookie | Returns the identity of the logged-in user |
| `GET /api/notes` | Session cookie | Lists all notes of the logged-in user |
| `POST /api/notes` | Session cookie | Creates a new note `{title, body}` |
| `GET/PATCH/DELETE /api/notes/:id` | Session cookie | Read/change/delete your own note (someone else's → 404) |
| `GET /api/metrics/usage?since=YYYY-MM-DD` | Bearer `METRICS_TOKEN` | Per-customer usage report for P5 metering |

---

## 9. Quick Troubleshooting

- **`permission denied while trying to connect to the docker API`** → Run `newgrp docker` in the current terminal (or log out of Ubuntu and back in), or for now prefix the commands with `sudo docker ...`.
- **`/health` returns `503 database unavailable`** → Make sure the `notes-dev-db` container is running (`docker ps`) and that `DATABASE_URL` in `.env.local` is correct.
- **A replica on the PaaS dies from OOM (128 MB)** → The image already limits the Node heap with `NODE_OPTIONS=--max-old-space-size=80`. If that is not enough, ask the PaaS owner (P1) to make a larger replica flavor configurable.
