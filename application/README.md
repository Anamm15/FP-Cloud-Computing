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

## 6. Tutorial Deploy ke Cloud Sendiri (VDC PaaS)

Jalankan dari folder `application/` menggunakan **akun tenant SaaS** (bukan akun provider).

### Langkah 1 — Pasang CLI `paas`

```bash
# Set kredensial tenant dan URL portal provider
export VDC_PORTAL="http://<lab-pc>:8080"
export VDC_USER="<tenant-user>"
export VDC_PASS="<tenant-password>"

# Unduh executable CLI paas dari portal provider
mkdir -p "$HOME/.local/bin"
curl -fsS "$VDC_PORTAL/addon/paas/client" -o "$HOME/.local/bin/paas"
chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"
```

### Langkah 2 — Buat storage PostgreSQL via PaaS CLI

```bash
# Wrapper untuk login tenant dan menjalankan paas storage create notes.
bash deploy/setup-database.sh
```

### Langkah 3 — Deploy manual untuk penerimaan fase 7 poin 1

```bash
# Deploy router + satu replika dan hubungkan dengan storage notes
bash deploy/deploy.sh saas ghcr.io/<owner>/<repo>/saas:<commit-sha>

# Verifikasi lewat URL aplikasi dengan dua akun baru
python3 tests/check_isolation.py "$(paas list saas | jq -er '.[0].url')"
```

PaaS mengisi `DATABASE_URL` dari storage internal. Skrip menyimpan secret sesi dan metering di `deploy/.secrets/` (git-ignored). Simpan salinannya untuk deploy dari mesin lain. Untuk memilih storage lain, set `PAAS_STORAGE` sebelum menjalankan kedua skrip. Perubahan koneksi storage membatalkan cookie sesi yang lama.

### Pipeline CI/CD fase 7 poin 2

[Workflow Notes SaaS](../.github/workflows/notes-saas.yml) berjalan pada setiap push ke `main`. Pull request ke `main` menjalankan verifikasi kode sebelum merge. Setelah pipeline diaktifkan, rilis produksi dan rollback berjalan melalui workflow ini.

1. **Test.** Job memasang dependensi dari lockfile, lalu menjalankan lint, type check, dan unit test. Jika salah satunya gagal, job publish terhenti.
2. **Publish.** Runner kampus membangun folder `application/` menggunakan Dockerfile standalone dan mendorong `ghcr.io/<owner>/<repo>/saas:<commit-sha>`. Rerun memakai tag yang sudah terbit. Akun registry memakai `GITHUB_TOKEN` dengan hak `packages: write` pada job ini.
3. **Staging.** Pipeline login ke PaaS sebagai akun tenant, deploy ke `saas-staging`, lalu memeriksa bahwa revisi baru `running` dan `/health` serta halaman `/login` merespons HTTP 200.
4. **Produksi.** Setelah staging lulus, pipeline merekam image aktif dan deploy image SHA yang sama ke `saas` lewat rolling update PaaS. Smoke test juga memeriksa URL tetap, image tiap replika, dan `physical_host_id` berbeda jika replikanya lebih dari satu.
5. **Rollback.** Jika rollout atau smoke test produksi gagal, pipeline menerapkan kembali image sebelumnya dan mengulangi verifikasi. Run tetap berstatus gagal supaya rilis bermasalah terlihat. Pada rilis perdana, log melaporkan jika belum ada revisi untuk dipulihkan.

#### Setup sekali di GitHub dan host provider

- Pasang self-hosted runner GitHub Actions Linux berlabel `vdc` pada PC kampus di luar cluster. Runner memerlukan Docker yang dapat diakses akun runner, Python 3, Bash, curl, jq, dan akses ke GitHub, GHCR, portal, serta URL aplikasi kampus. Untuk runner yang juga menjalankan workflow IaC, pasang tool dan collection Ansible sesuai playbook infrastruktur.
- Pastikan Cloud API, CaaS, portal dan PaaS aktif dengan kode terbaru. Produksi dengan dua replika memerlukan spoke `Ready` pada dua host fisik. Aktifkan akses internet tenant agar container host dapat menarik image.
- Buat GitHub Environments `notes-staging` dan `notes-production`, batasi deployment keduanya ke `main`, dan isi tabel berikut di setiap environment. Gunakan akun consumer khusus pipeline. Kedua environment dapat menunjuk tenant yang sama jika kuotanya mencukupi.

  | Jenis | Nama | Isi |
  | --- | --- | --- |
  | Variable | `PAAS_ENDPOINT` | Origin portal yang dapat dijangkau runner, misalnya `http://lab-pc:8080`. Bisa diatur di tingkat repo jika sama. |
  | Secret | `VDC_USER`, `VDC_PASS` | Kredensial consumer tenant tujuan. |
  | Secret | `SESSION_SECRET` | Secret stabil minimal 32 karakter. Gunakan `openssl rand -hex 32` saat membuatnya. |
  | Secret | `METRICS_TOKEN` | Token stabil untuk meter SaaS, juga dapat dibuat dengan `openssl rand -hex 32`. |

- Untuk membatasi rilis produksi ke pipeline, gunakan tenant produksi terpisah dan simpan kredensial deploy-nya di environment `notes-production`. PaaS tetap memberi akses deploy pada akun consumer lain yang memiliki akses ke tenant yang sama.
- Pastikan package GHCR dapat di-pull container host tanpa login. Bila package baru masih privat, push pertama membuat package, lalu job berhenti pada pemeriksaan pull. Ubah visibility package ke publik bila diizinkan untuk image demo, lalu rerun job. [Dokumentasi GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- Deploy pertama dapat berjalan dari tenant kosong. Pipeline membuat storage `notes-stage` dan `notes` serta memasang secret aplikasi melalui file sementara. CaaS menyimpan kredensial PostgreSQL dan PaaS menyuntikkan `DATABASE_URL`. Rilis selanjutnya memakai binding, env, dan jumlah replika yang sedang aktif. Jika mengaktifkan pipeline pada deploy manual, pastikan staging sudah memakai storage sendiri dan salin secret yang sudah aktif ke GitHub. Perubahan GitHub Secrets pada aplikasi yang sudah aktif memerlukan rotasi env terencana.

#### Bukti pengujian CI/CD

- Push perubahan kecil VDC Notes yang lulus tes ke `main`. Simpan URL run yang menunjukkan keempat job berhasil. Periksa `paas list saas` dengan akun tenant dan cocokkan tag image aktif dengan SHA commit.
- Untuk bukti tes gagal, gunakan PR dengan assertion yang sengaja salah, atau gunakan repo uji untuk membuktikan bahwa push ke `main` berhenti di job `test`. Simpan log kegagalan dan cek bahwa image aktif tetap pada SHA sebelumnya.
- Uji rollback di tenant uji yang sudah punya rilis sehat. Buat revisi yang gagal pada smoke test produksi, misalnya gangguan terkontrol pada respons `/health` produksi di lingkungan uji. Pastikan run gagal dengan log pemulihan, dan `paas list saas` serta `/health` menunjukkan image lama kembali sehat.

---

## 7. Backup & Recovery Saat Spoke Hilang

Replika Next.js bersifat *stateless*. Data disimpan oleh container `paasdb-notes` pada host yang menjalankannya:

```bash
# Ambil backup database berkala (mis. lewat cron) ke deploy/backups/
bash deploy/backup.sh
```

Jika spoke yang menjalankan `paasdb-notes` hilang:
1. Hapus container `paasdb-notes` yang mati lewat portal CaaS.
2. Buat ulang database, pulihkan backup terbaru, lalu arahkan ulang `DATABASE_URL`:

```bash
# 1. Buat ulang storage notes di spoke yang masih aktif
bash deploy/setup-database.sh

# 2. Restore file backup terbaru
bash deploy/restore.sh deploy/backups/notes-<timestamp>.sql.gz

# 3. Jalankan ulang job produksi dari workflow Notes SaaS untuk SHA aktif.
# PaaS membaca kembali binding storage dan memperbarui alamat DATABASE_URL.
```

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
