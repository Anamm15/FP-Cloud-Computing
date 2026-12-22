# Panduan CI/CD SaaS VDC Notes

Panduan ini menjelaskan pipeline aplikasi VDC Notes: dari `git push` sampai aplikasi berjalan di produksi, tanpa ada orang yang mengetik perintah deploy. Pipeline memenuhi bagian **CI/CD → Application pipeline** di dokumen final project. Ia memakai alat yang sama dengan contoh `iac-lab`, dengan cara yang sama: sebagai **tenant**, lewat CLI `paas` yang memanggil API PaaS di portal.

Pipeline ini milik repo SaaS **vdc-notes** (`github.com/Anamm15/vdc-notes`), terpisah dari repo provider `FP-awan-petir`. Dokumen FP memang menyebutnya *SaaS repo*.

| File | Isi |
| --- | --- |
| [`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml) | definisi pipeline GitHub Actions |
| [`deploy/release.sh`](release.sh) | satu rilis ke satu aplikasi PaaS: bootstrap, rolling update, smoke test, rollback |
| [`deploy/test_release.py`](test_release.py) | tes `release.sh` dengan `paas` dan `curl` tiruan (ikut dijalankan pipeline) |
| [`deploy/deploy.sh`](deploy.sh) | deploy manual pertama (penerimaan Fase 7 poin 1), sebelum pipeline aktif |

## 1. Alur pipeline

```
push ke main
  │
  ├─ 1. test        GitHub-hosted: lint, type check, unit test, tes release.sh ── gagal → berhenti, produksi tidak berubah
  │
  ├─ 2. publish     runner kampus: docker build . → ghcr.io/<owner>/vdc-notes/saas:<commit-sha>
  │                 cek image bisa di-pull tanpa login (seperti container host)
  │
  ├─ 3. staging     release.sh saas-staging <image>   → paas deploy saas-staging, smoke test /health dan /login
  │
  └─ 4. production  release.sh saas <image>           → paas deploy saas (rolling update), smoke test
                    smoke test gagal → deploy image sebelumnya lagi (rollback), run tetap merah
```

Pemetaan ke persyaratan dokumen FP:

| Persyaratan FP | Implementasi |
| --- | --- |
| Test: lint dan unit test, kegagalan menghentikan pipeline | job `test`: `pnpm lint`, `pnpm typecheck`, `pnpm test` (16 tes: isolasi tenant, akun, validasi, metering), tes `release.sh`. Job lain bergantung padanya (`needs`). |
| Build dan push image `saas:<commit-sha>` | job `publish` di runner kampus, push ke GHCR memakai `GITHUB_TOKEN` (`packages: write`). Rerun memakai tag yang sudah ada. |
| Deploy ke staging (`deploy saas-staging saas:<sha>`) + smoke test health dan satu halaman nyata | job `staging`: `paas deploy saas-staging …`, lalu `GET /health` dan `GET /login` harus HTTP 200. |
| Deploy ke produksi (`deploy saas saas:<sha>`) sebagai rolling update | job `production`: `paas deploy saas …` dengan jumlah replika yang sedang aktif. PaaS mengganti replika satu per satu, jadi aplikasi tetap melayani. |
| Smoke test produksi gagal → deploy tag sebelumnya (rollback) | `release.sh` mencatat image aktif sebelum rollout. Jika rollout atau smoke test gagal, image itu di-deploy lagi dan dicek ulang. |
| Secret: akun tenant khusus pipeline, login setiap run | secret `VDC_USER`/`VDC_PASS` di GitHub Environments. `release.sh` mengunduh CLI `paas` dan login ulang di setiap job, karena token hanya berlaku 8 jam. |
| Image di-pull container host lewat internet tenant | job `publish` gagal jika package GHCR tidak bisa di-pull secara anonim. |

### Apa yang dicek smoke test

Smoke test mengulang sampai `SMOKE_TRIES` kali (bawaan 12 × 5 detik), karena router butuh waktu sebentar setelah rollout. Smoke test lulus jika semua syarat ini terpenuhi:

1. `paas list APP`: **setiap** replika `running` dengan image yang dirilis, URL aplikasi tidak berubah, dan di produksi replika berada di host fisik berbeda (`REQUIRE_SPREAD`).
2. `GET <url>/health` → 200. Endpoint ini menjalankan query ke PostgreSQL, jadi koneksi database ikut teruji.
3. `GET <url>/login` → 200, sebagai halaman nyata yang dirender Next.js.

### Rilis pertama dari tenant kosong

Jika aplikasi belum ada, `release.sh` membuat storage PostgreSQL (`notes-stage` untuk staging, `notes` untuk produksi) lewat `paas storage create`, lalu deploy dengan `SESSION_SECRET` dan `METRICS_TOKEN` dari secret GitHub, lengkap dengan jumlah replika awal. Rilis berikutnya memakai storage, env, dan jumlah replika yang sedang aktif. Image yang sama dirilis lagi berarti **tidak ada perubahan** (`nothing to do`).

Dengan begitu, SaaS bisa dibangun ulang dari tenant kosong dengan **satu perintah**, sesuai aturan 3 FP:

```bash
VDC_PORTAL=http://<lab-pc>:8080 VDC_USER=... VDC_PASS=... \
SESSION_SECRET=... METRICS_TOKEN=... \
  bash deploy/release.sh saas ghcr.io/<owner>/vdc-notes/saas:<sha>
```

## 2. Setup sekali

### 2.1 Runner self-hosted di PC kampus

Pakai PC kampus **di luar cluster** yang bisa menjangkau portal (`http://<lab-pc>:8080`), URL aplikasi di campus port, GitHub, dan GHCR.

Runner GitHub terdaftar **per repo**. Runner `vdc` yang sudah melayani `FP-awan-petir` (pipeline PaaS atau iac-lab) tidak otomatis melayani `vdc-notes`. Daftarkan runner kedua di PC yang sama. Skrip iac-lab mendukung ini lewat `VDC_RUNNER_DIR`.

1. Di GitHub, buka **vdc-notes → Settings → Actions → Runners → New self-hosted runner**, lalu salin token-nya (berlaku 1 jam). Perlu akses admin ke repo `vdc-notes`.
2. Pasang runner dengan skrip dari repo provider. Skrip ini memberi label `vdc` dan menjalankan runner sebagai service. Contoh di bawah dijalankan dari root clone `vdc-notes`, dengan clone `FP-awan-petir` berada di sebelahnya (`../FP-awan-petir`). Jika letaknya lain, sesuaikan path skripnya saja. `VDC_RUNNER_DIR` adalah folder instalasi runner, boleh di mana saja selama berbeda dari folder runner `FP-awan-petir`:

   ```bash
   export VDC_RUNNER_DIR="$HOME/actions-runner-vdc-notes"
   bash ../FP-awan-petir/iac-lab/ex4-cicd/runner/setup-runner.sh https://github.com/Anamm15/vdc-notes <TOKEN> vdc-notes-runner
   ```

3. Pasang Docker untuk akun runner, lalu restart service runner supaya grup barunya terbaca:

   ```bash
   sudo apt-get install -y docker.io jq curl python3
   sudo usermod -aG docker "$USER"
   (cd "$VDC_RUNNER_DIR" && sudo ./svc.sh stop && sudo ./svc.sh start)   # folder runner dari langkah 2
   docker info --format '{{.ServerVersion}}'      # di sesi login baru: harus mencetak versi, bukan "permission denied"
   ```

### 2.2 Tenant dan akun pipeline

- Pakai tenant SaaS, misalnya `tenant-paas`, dan buat **akun consumer khusus pipeline** di portal (**Members**). Jangan memakai akun provider atau akun pribadi.
- Kapasitas yang dibutuhkan: produksi dua replika di dua host fisik (dua VM `lab-container`), staging satu replika, dua PostgreSQL (`paasdb-notes`, `paasdb-notes-stage`), dan dua campus port untuk router. Jika kuota tidak cukup, staging boleh memakai tenant lain dengan environment terpisah.
- Internet tenant harus **on**, supaya container host bisa menarik image dari GHCR.

### 2.3 GitHub Environments, secrets, dan variables

Buat dua environment di **Settings → Environments**: `notes-staging` dan `notes-production`. Batasi keduanya ke branch `main` (**Deployment branches → Selected branches → main**). Jangan aktifkan *required reviewers*, karena FP meminta push sampai ke produksi tanpa campur tangan.

| Jenis | Nama | Isi | Di mana |
| --- | --- | --- | --- |
| Variable | `PAAS_ENDPOINT` | URL portal yang dijangkau runner, mis. `http://<lab-pc>:8080` | repo atau tiap environment |
| Secret | `VDC_USER`, `VDC_PASS` | akun consumer pipeline | tiap environment |
| Secret | `SESSION_SECRET` | `openssl rand -hex 32` (min. 32 karakter, tetap) | tiap environment |
| Secret | `METRICS_TOKEN` | `openssl rand -hex 32` (dipakai juga oleh meter SaaS P5) | tiap environment |
| Variable (opsional) | `PRODUCTION_REPLICAS` | replika produksi pada rilis pertama, bawaan `2` | `notes-production` |
| Variable (opsional) | `STAGING_REPLICAS` | replika staging pada rilis pertama, bawaan `1` | `notes-staging` |
| Variable (opsional) | `REQUIRE_SPREAD` | `false` jika hanya ada satu host fisik, bawaan `true` | `notes-production` |
| Variable (opsional) | `ROLLBACK_DRILL_PATH` | hanya untuk latihan rollback (bagian 4) | `notes-production` |

Nilai di GitHub hanya dipakai saat rilis pertama (bootstrap). Rilis berikutnya mempertahankan env yang sudah aktif di aplikasi.

**Jika `saas` sudah di-deploy manual sebelum pipeline aktif:** versi lama `deploy/deploy.sh` hanya memasang `SESSION_SECRET`, sehingga endpoint `/api/metrics/usage` untuk meter SaaS (P5) mati (HTTP 404). Pasang `METRICS_TOKEN` sekali dengan nilai yang sama seperti secret GitHub:

```bash
metrics_token=$(openssl rand -hex 32); printf '%s\n' "$metrics_token"   # simpan juga ke secret METRICS_TOKEN
paas env saas METRICS_TOKEN="$metrics_token"                           # rolling restart, data tetap
```

`deploy/deploy.sh` versi sekarang sudah ikut memasang `METRICS_TOKEN` pada deploy pertama dan menyimpannya di `deploy/.secrets/metrics-token`.

### 2.4 Package GHCR harus publik

Container host menarik image **tanpa login**. Push pertama membuat package `vdc-notes/saas` dengan visibilitas privat, sehingga job `publish` berhenti dengan pesan `Container hosts need anonymous pull access`. Buka **GitHub → profil/organisasi → Packages → saas → Package settings → Change visibility → Public**, lalu klik **Re-run failed jobs**.

## 3. Menjalankan

**Rilis normal.** Ubah sesuatu di aplikasi, lalu commit dan push ke `main` dari root clone `vdc-notes`:

```bash
git add src/app/page.tsx
git commit -m "SaaS: ubah teks halaman depan"
git push origin main
```

Buka **vdc-notes → Actions → CI/CD**. Run yang berhasil menampilkan empat job hijau: `test` → `publish` → `staging` → `production`. Ringkasan run (**Summary**) mencantumkan image yang dirilis, URL aplikasi, dan hasil smoke test.

Untuk memeriksa produksi dari klien kampus:

```bash
paas list saas | jq '.[0] | {url, replicas: [.replicas[] | {image, state, physical_host_id}]}'
```

Tag image di setiap replika harus sama dengan SHA commit yang baru di-push (`git rev-parse HEAD`).

**Pull request** ke `main` hanya menjalankan job `test`, tanpa build dan tanpa deploy. Jadi kode yang gagal tes ketahuan sebelum di-merge.

**Setelah pipeline aktif, jangan menjalankan `paas deploy saas …` dari laptop.** Produksi hanya berubah lewat pipeline. Simpan kredensial akun pipeline hanya di GitHub Environments.

## 4. Rollback

**Otomatis.** Jika rollout produksi atau smoke test-nya gagal, `release.sh` men-deploy image yang aktif sebelum rilis, lalu memeriksanya lagi. Log menampilkan `release <sha-baru> failed, rolling back to <sha-lama>`, dan run tetap **merah** supaya rilis yang bermasalah terlihat. Staging tidak di-rollback: kegagalan staging menghentikan pipeline sebelum produksi tersentuh.

**Latihan rollback tanpa merusak kode.** Isi variable `ROLLBACK_DRILL_PATH` di environment `notes-production` dengan path yang tidak ada, misalnya `/rollback-drill`. Smoke test produksi akan mendapat 404 untuk path itu, sehingga rilis baru dianggap gagal dan di-rollback, sementara staging tetap lulus. Push satu commit kecil, amati log rollback, lalu **hapus variable itu** lagi.

**Manual ke tag tertentu.** Buka **Actions → CI/CD → Run workflow**, pilih branch `main`, lalu isi `image` dengan tag yang masih sehat, misalnya `ghcr.io/anamm15/vdc-notes/saas:<sha-lama>`. Job `redeploy` men-deploy image itu ke produksi dengan rolling update dan smoke test yang sama. Biarkan `image` kosong untuk membangun dan merilis commit terbaru dari awal.

## 5. Bukti untuk D4 dan demo

D4 meminta *pipeline runs for one commit that reached production and one stopped by a failing test*.

1. **Commit yang sampai produksi.** Push perubahan satu baris, misalnya teks di `src/app/page.tsx`. Simpan URL run dengan empat job hijau, output `paas list saas` yang menunjukkan tag SHA tersebut, dan screenshot halaman yang sudah berubah.
2. **Commit yang dihentikan tes gagal.** Buat tes yang sengaja salah, lalu push ke `main`:

   ```bash
   sed -i 's/email: "alice@example.test",/email: "salah@example.test",/' tests/validation.test.ts
   git diff --stat                     # harus: 1 file, 1 baris diubah
   git commit -am "SaaS: tes sengaja gagal (bukti D4)"
   git push origin main
   ```

   Simpan URL run: `test` merah, sedangkan `publish`, `staging`, dan `production` dilewati (*skipped*). Pastikan `paas list saas` masih menunjukkan SHA sebelumnya. Setelah itu pulihkan dengan `git revert --no-edit HEAD && git push origin main`. Revert ini adalah rilis yang lulus lagi.
3. (Opsional) **Rollback**: run dari latihan di bagian 4, dengan log `rolling back to …`.

Simpan semuanya di folder `evidence/` repo provider `FP-awan-petir` (URL run, log yang diunduh dari tiap job, output `paas list`).

**Saat demo (bagian PaaS, 5 menit):** push perubahan satu baris seperti langkah 1, lalu tampilkan halaman Actions sampai job `production` hijau. Setelah itu muat ulang URL aplikasi. Dengan runner yang sudah siap, rilis memakan waktu beberapa menit (build image, lalu dua rollout dan smoke test), jadi mulai push lebih awal dalam sesi demo.

## 6. Tes lokal

Jalankan dari root repo `vdc-notes`. Perintahnya sama dengan job `test`:

```bash
pnpm install --frozen-lockfile
pnpm lint && pnpm typecheck && pnpm test
python3 -m unittest discover -s deploy -p 'test_*.py' -v
```

`test_release.py` menguji `release.sh` tanpa cluster: bootstrap dari tenant kosong, rolling update yang mempertahankan URL, env, dan replika, image yang sama tidak mengubah apa pun, rollback saat smoke test gagal, latihan rollback, staging yang tidak di-rollback, serta penolakan secret dan referensi image yang salah.

## 7. Hubungan dengan pipeline lain

- **Pipeline infrastruktur PaaS** ([`paas-infra.yml` di repo FP-awan-petir](https://github.com/Anamm15/FP-awan-petir/blob/main/.github/workflows/paas-infra.yml)) mengelola tenant dan PaaS-nya secara deklaratif: `vdc.py plan` dan `ansible-playbook --check` di pull request, apply saat merge, dan cek idempoten (`changed=0`). Pipeline SaaS ini berjalan di atas PaaS tersebut dan tidak menyentuh infrastruktur.
- **Template repo pelanggan** ([`iac-lab/paas/customer`](https://github.com/Anamm15/FP-awan-petir/tree/main/iac-lab/paas/customer)) adalah contoh yang lebih sederhana untuk aplikasi pelanggan lain. Pipeline ini mengikuti pola yang sama, ditambah job staging terpisah, smoke test berulang, dan rollback di `release.sh`.

## 8. Troubleshooting

| Gejala | Penyebab | Tindakan |
| --- | --- | --- |
| Run tidak muncul setelah push | commit hanya mengubah file `.md` | memang begitu (filter `paths-ignore`). Pakai **Run workflow** jika perlu. |
| `publish` menunggu terus (*queued*) | tidak ada runner `vdc` yang online **untuk repo vdc-notes** | cek **vdc-notes → Settings → Actions → Runners**, lalu `cd <folder-runner> && sudo ./svc.sh status` di PC runner (folder `VDC_RUNNER_DIR` dari bagian 2.1) |
| `permission denied … docker.sock` | akun runner belum masuk grup `docker` | bagian 2.1 langkah 3, restart service runner |
| `Container hosts need anonymous pull access` | package GHCR privat | bagian 2.4 |
| `needs SESSION_SECRET … for its first deploy` | secret belum diisi di environment | bagian 2.3 |
| Smoke test: `is not yet fully on <sha>` sampai habis | replika gagal start (image tidak bisa di-pull, crash, RAM 128 MB tidak cukup) atau host fisik kurang untuk `REQUIRE_SPREAD` | `paas logs saas`, `paas list saas`. Cek internet tenant. Dengan satu host fisik, set `REQUIRE_SPREAD=false`. |
| Smoke test `/health` 503 | PostgreSQL `paasdb-notes` mati | portal CaaS → Containers → `paasdb-notes`, atau `paas storage create notes`. Lihat [README bagian 7](../README.md#7-persistensi-storage). |
| `The active deployment has mixed revisions` | rollout sebelumnya terhenti di tengah | jalankan **Run workflow** dengan image yang benar supaya semua replika seragam |
| Login gagal (`401`) | password akun pipeline berubah | perbarui secret `VDC_PASS` di kedua environment |
