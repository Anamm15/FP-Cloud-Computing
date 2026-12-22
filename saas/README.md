# VDC Notes — Aplikasi SaaS Multi-Tenant (Phase 7, P4)

Aplikasi catatan (*notes*) multi-tenant berbasis **Next.js** (UI + API dalam satu image) dengan database bersama **PostgreSQL** (`postgres:16-alpine` dari katalog CaaS). Setiap pelanggan mendaftar akun sendiri dan hanya bisa melihat, mengubah, serta menghapus catatannya sendiri.

```text
Browser ──> PaaS Router (Nginx, campus port) ──> notes replica A (spoke 1) ─┐
                                              └─> notes replica B (spoke 2) ─┴─> notes-db (postgres:16-alpine, CaaS)
```

---

## 1. Prasyarat

- **Node.js 22+** (disarankan via `nvm`) dan **pnpm** (`corepack enable`)
- **Docker** (untuk PostgreSQL lokal dan build/uji image container)
- **`curl`**, **`jq`**, dan **`openssl`** (untuk skrip deploy, uji API, dan generate secret)

### Install Node.js 22 (jika belum ada)

```bash
# Install nvm (pengelola versi Node.js)
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash

# Muat nvm ke sesi terminal saat ini
source ~/.bashrc

# Install Node.js 22 LTS, aktifkan pnpm via corepack, dan verifikasi
nvm install 22
corepack enable
node -v && pnpm -v
```

### Install Docker (jika belum ada)

```bash
# Install Docker Engine
sudo apt update && sudo apt install -y docker.io

# Tambahkan user ke grup docker agar tidak perlu sudo
sudo usermod -aG docker "$USER"

# Aktifkan grup docker langsung di terminal sekarang (atau logout/login ulang)
newgrp docker
```

---

## 2. Tutorial Menjalankan di Lokal (Development)

Semua perintah di bawah ini dijalankan dari folder `application/`.

### Langkah 1 — Jalankan PostgreSQL lokal

```bash
# Menjalankan container PostgreSQL 16 di port 5432 untuk development
docker run -d --name notes-dev-db -p 5432:5432 \
  -e POSTGRES_USER=notes \
  -e POSTGRES_PASSWORD=notes-dev-password \
  -e POSTGRES_DB=notes \
  postgres:16-alpine
```

> Jika container `notes-dev-db` sudah pernah dibuat sebelumnya dan sedang mati, cukup jalankan `docker start notes-dev-db`.

### Langkah 2 — Siapkan environment variable (`.env.local`)

```bash
# Menyalin template environment ke .env.local (file ini tidak masuk git)
cp .env.example .env.local

# Menghasilkan string acak 64 karakter hex untuk SESSION_SECRET dan METRICS_TOKEN
openssl rand -hex 32
```

Buka `.env.local`, lalu ganti nilai `SESSION_SECRET` dan `METRICS_TOKEN` dengan hasil `openssl rand -hex 32` (minimal 32 karakter). Nilai default `DATABASE_URL` sudah cocok dengan container `notes-dev-db` di Langkah 1:

```env
DATABASE_URL=postgres://notes:notes-dev-password@127.0.0.1:5432/notes
SESSION_SECRET=<isi-hasil-openssl-rand-hex-32>
METRICS_TOKEN=<isi-hasil-openssl-rand-hex-32>
COOKIE_SECURE=false
```

### Langkah 3 — Install dependency dan jalankan server

```bash
# Mengunduh semua package Node.js yang dibutuhkan
pnpm install

# Menjalankan Next.js dalam mode development di http://localhost:8080
pnpm dev
```

Skema tabel (`users`, `notes`, `usage_daily`) dibuat otomatis saat aplikasi pertama kali terhubung ke PostgreSQL, sehingga tidak perlu migrasi manual.

### Langkah 4 — Verifikasi manual di browser

1. Buka `http://localhost:8080` → pastikan halaman landing muncul (HTTP 200).
2. Cek `http://localhost:8080/health` → harus menampilkan `ok`.
3. Klik **Sign up**, daftar sebagai pelanggan A (mis. `alice@customer-a.test`), lalu buat, edit, dan hapus catatan.
4. Klik **Log out**, lalu daftar sebagai pelanggan B (mis. `bob@customer-b.test`) → pastikan catatan milik pelanggan A **tidak muncul**.

---

## 3. Tutorial Menjalankan Tes & Build

Perintah ini sama persis dengan yang dijalankan oleh pipeline CI/CD:

```bash
# Mengecek aturan gaya kode (ESLint)
pnpm lint

# Mengecek tipe TypeScript tanpa menghasilkan file build
pnpm typecheck

# Menjalankan seluruh unit test (isolasi tenant, akun, validasi, metering P5) dengan pg-mem (tanpa perlu PostgreSQL aktif)
pnpm test

# Membangun aplikasi Next.js mode production (output: standalone)
pnpm build
```

---

## 4. Tutorial Build & Uji Image Docker (Simulasi Batas PaaS)

PaaS membatasi setiap replika sebesar **0.25 vCPU** dan **128 MB RAM** di port **8080**. Kamu bisa mengujinya secara lokal sebelum push ke GHCR:

```bash
# Membangun image Docker multi-stage (Next.js standalone)
docker build -t vdc-notes:local .

# Menjalankan container dengan batas resource yang sama persis seperti PaaS (0.25 CPU, 128 MB RAM)
docker run --rm -p 8080:8080 --cpus=0.25 --memory=128m --network host \
  --env-file .env.local \
  vdc-notes:local
```

Di terminal lain, cek respons endpoint dan pemakaian memori:

```bash
# Cek landing page (harus 200) dan health check DB (harus 200 ok)
curl -i http://127.0.0.1:8080/
curl -i http://127.0.0.1:8080/health

# Cek pemakaian RAM aktual container
docker stats --no-stream
```

---

## 5. Bukti Isolasi Data 2 Pelanggan & Metering (P4 & P5)

Bisa dijalankan ke server lokal (`url=http://127.0.0.1:8080`) atau ke URL kampus setelah deploy (`url=$(paas list saas | jq -r '.[0].url')`):

```bash
# Tentukan target URL aplikasi
url="http://127.0.0.1:8080"

# Pelanggan A dan B mendaftar dengan cookie terpisah
curl -s -c /tmp/a.txt -H 'Content-Type: application/json' \
  -d '{"email":"a@customer-a.test","password":"password-a"}' "$url/api/auth/signup"
curl -s -c /tmp/b.txt -H 'Content-Type: application/json' \
  -d '{"email":"b@customer-b.test","password":"password-b"}' "$url/api/auth/signup"

# Pelanggan A membuat 1 catatan dan menyimpan ID-nya
id=$(curl -s -b /tmp/a.txt -H 'Content-Type: application/json' \
  -d '{"title":"Rahasia A","body":"Hanya milik pelanggan A"}' "$url/api/notes" | jq -r '.note.id')

# Pelanggan B mencoba melihat daftar, membaca langsung by ID, dan menghapus catatan A
curl -s -b /tmp/b.txt "$url/api/notes"                                     # Harus {"notes":[]}
curl -s -o /dev/null -w '%{http_code}\n' -b /tmp/b.txt "$url/api/notes/$id" # Harus 404
curl -s -o /dev/null -w '%{http_code}\n' -b /tmp/b.txt -X DELETE "$url/api/notes/$id" # Harus 404

# Pelanggan A masih bisa membaca catatannya sendiri
curl -s -b /tmp/a.txt "$url/api/notes/$id"                                  # Harus 200 + isi catatan A
```

### Cek Endpoint Metering Per Pelanggan (untuk P5 / `vdc_meter.py`)

```bash
# Mengambil jumlah notes, ukuran storage (byte), dan jumlah API request per pelanggan
curl -s -H "Authorization: Bearer <METRICS_TOKEN>" "$url/api/metrics/usage" | jq .
```

---

## 6. Deploy dari Tenant Kosong (Fase 7 Poin 1)

Jalankan dari checkout repo VDC Notes di komputer yang bisa menjangkau portal dan URL kampus. Gunakan akun **consumer** dari tenant tempat SaaS akan di-deploy. Akun pelanggan A dan B dibuat setelah deploy melalui halaman `/signup` VDC Notes.

Siapkan Bash, Python 3, `curl`, `jq`, dan `openssl`. Tenant memerlukan akses ke registry image, kuota untuk container host dengan kapasitas PostgreSQL, router dan satu replika, serta satu port kampus untuk router.

### 1. Unduh CLI dan login sebagai consumer

Gunakan URL portal yang sama dengan demo Nginx fase 6.

```bash
read -rp 'URL portal PaaS: ' VDC_PORTAL
VDC_PORTAL="${VDC_PORTAL%/}"
curl -fsS "$VDC_PORTAL/addon/paas/health"

mkdir -p "$HOME/.local/bin"
curl -fsS "$VDC_PORTAL/addon/paas/client" -o "$HOME/.local/bin/paas" &&
  chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"

paas login "$VDC_PORTAL"
paas list
```

Masukkan username dan password consumer saat diminta. Untuk tenant yang belum memiliki aplikasi, `paas list` mengembalikan `[]`. Jika endpoint kesehatan portal melaporkan add-on PaaS tidak tersedia, minta provider mengaktifkan layanan PaaS fase 6 sebelum lanjut.

### 2. Siapkan image aplikasi

Jika image VDC Notes sudah tersedia, masukkan referensi lengkap beserta tag atau digest.

```bash
read -rp 'Referensi image VDC Notes: ' notes_image
```

Jika image belum tersedia, jalankan blok berikut dari root repo VDC Notes pada mesin yang memiliki Docker dan akses tulis ke registry. Contoh ini memakai GitHub Container Registry. Pilih tag baru untuk setiap build.

Jalankan `docker info --format '{{.ServerVersion}}'` sebelum build. Jika socket dimiliki grup `docker` dan `getent group docker` sudah mencantumkan akunmu, buka shell dengan `newgrp docker` di terminal Linux atau logout dan login kembali. Masukkan kembali nama image dan tag setelah membuka shell baru.

```bash
read -rp 'Nama image (contoh ghcr.io/owner/vdc-notes): ' image_repo
read -rp 'Tag rilis (contoh phase7-v1): ' image_tag
notes_image="$image_repo:$image_tag"
docker build -t "$notes_image" . &&
  docker login ghcr.io &&
  docker push "$notes_image"
```

Container host perlu bisa menarik image tanpa login Docker dari komputer customer. Untuk image demo di GHCR yang boleh dibagikan, atur visibilitas package ke publik. Jika Docker CLI tersedia, periksa manifest dengan konfigurasi registry kosong agar pemeriksaan tidak memakai kredensial lokal.

```bash
(
  registry_config=$(mktemp -d) || exit
  trap 'rmdir -- "$registry_config"' EXIT
  docker --config "$registry_config" manifest inspect "$notes_image" >/dev/null
)
```

### 3. Buat storage, lalu deploy SaaS

```bash
notes_url=$(bash deploy/deploy.sh saas "$notes_image" notes) &&
  printf '%s\n' "$notes_url"
```

Skrip memakai sesi `paas` dari langkah 1 dan menjalankan urutan berikut.

1. `paas storage create notes` menyiapkan `paasdb-notes` di jaringan internal tenant. Tunggu hasil dengan `state: running`. Jalankan perintah tersebut sendiri terlebih dahulu jika ingin memeriksa hasil storage sebelum deploy. Skrip akan memakai kembali storage dengan nama yang sama.
2. `paas deploy saas IMAGE --port 8080 --storage notes` menjalankan aplikasi. Pada deploy pertama, skrip meneruskan `SESSION_SECRET` acak melalui `--env-file` sementara. Tenant kosong mendapat satu replika. Deploy ulang aplikasi aktif mempertahankan secret dan jumlah replika.
3. Skrip memastikan replika `running` serta `/` dan `/health` mengembalikan HTTP 200. URL kampus ditulis ke stdout.

`notes` adalah nama binding storage untuk tenant cloud yang sedang login. PaaS memasang `PAAS_STORAGE=notes` dan `DATABASE_URL` berisi endpoint serta kredensial PostgreSQL pada server aplikasi. Saat daftar, setiap pelanggan SaaS mendapat ID sendiri. Aplikasi mengambil ID tersebut dari sesi dan memakai `user_id` pada setiap operasi catatan. Sesi juga terikat ke koneksi storage, sehingga pergantian koneksi membatalkan sesi lama. Untuk deploy ulang yang harus memakai data yang sama, gunakan nama storage yang sama.

### 4. Buktikan isolasi dua pelanggan

```bash
paas list saas | jq '.[0] | {url, replicas}'
python3 tests/check_isolation.py "$notes_url"
```

Hasil `PASS` berarti dua akun baru berhasil mendaftar dan menyimpan catatan masing-masing. Daftar hanya memuat catatan milik akun yang sedang login. Permintaan baca, ubah, dan hapus catatan akun lain mendapat HTTP 404 pada kedua arah. Skrip menghapus catatan yang dibuatnya setelah pengujian. Simpan output untuk bukti fase 7 poin 1.

Untuk memperagakan hasil lewat UI, buka `$notes_url/signup` dalam dua profil browser terpisah, daftar dengan email berbeda, lalu buat satu catatan di masing-masing profil. Buka halaman **Notes** pada kedua profil dan tunjukkan catatan yang dapat dilihat masing-masing akun.

Jika perlu mendiagnosis deploy, jalankan `paas logs saas`. Untuk gangguan koneksi PostgreSQL, `paas storage create notes` memeriksa atau menyalakan storage yang sama.

### 5. Rilis berikutnya lewat pipeline CI/CD

Deploy manual di atas hanya untuk penerimaan awal. Setelah [pipeline CI/CD](.github/workflows/ci-cd.yml) aktif, produksi **hanya** berubah lewat push ke `main`: test → image `saas:<commit-sha>` di GHCR → staging `saas-staging` → produksi `saas` (rolling update) → rollback otomatis jika smoke test produksi gagal. Rollback manual ke tag lama juga lewat pipeline (**Run workflow** dengan input `image`).

Setup runner, secret, environment GitHub, latihan rollback, dan bukti D4 ada di [Panduan CI/CD](deploy/README.md).

---

## 7. Persistensi Storage

Rollout, scaling, atau penghapusan aplikasi mempertahankan storage. Data juga bertahan ketika PostgreSQL di-restart pada container yang sama. Kehilangan container PostgreSQL, disk, atau spoke yang menampungnya memerlukan pemulihan dari backup.

---

## 8. Ringkasan Endpoint API

| Method & Path | Autentikasi | Fungsi |
| --- | --- | --- |
| `GET /` | Tanpa login | Halaman landing (selalu 200, tanpa DB, untuk probe PaaS) |
| `GET /health` | Tanpa login | 200 `ok` jika koneksi DB sehat, selain itu 503 |
| `POST /api/auth/signup` | Tanpa login | Daftar akun baru `{email, password}` + set cookie sesi |
| `POST /api/auth/login` | Tanpa login | Login `{email, password}` + set cookie `notes_session` |
| `POST /api/auth/logout` | Tanpa login | Menghapus cookie sesi |
| `GET /api/auth/me` | Cookie sesi | Mengembalikan identitas user yang sedang login |
| `GET /api/notes` | Cookie sesi | Daftar seluruh catatan milik user yang sedang login |
| `POST /api/notes` | Cookie sesi | Membuat catatan baru `{title, body}` |
| `GET/PATCH/DELETE /api/notes/:id` | Cookie sesi | Baca/ubah/hapus catatan milik sendiri (milik orang lain → 404) |
| `GET /api/metrics/usage?since=YYYY-MM-DD` | Bearer `METRICS_TOKEN` | Laporan pemakaian per pelanggan untuk metering P5 |

---

## 9. Troubleshooting Singkat

- **`permission denied while trying to connect to the docker API`** → Jalankan `newgrp docker` di terminal saat ini (atau logout/login ulang Ubuntu), atau sementara awali perintah dengan `sudo docker ...`.
- **`/health` mengembalikan `503 database unavailable`** → Pastikan container `notes-dev-db` berjalan (`docker ps`) dan `DATABASE_URL` di `.env.local` sudah sesuai.
- **Replika di PaaS mati karena OOM (128 MB)** → Image sudah membatasi heap Node dengan `NODE_OPTIONS=--max-old-space-size=80`. Jika masih kurang, minta pemilik PaaS (P1) agar flavor replika bisa dikonfigurasi lebih besar.
