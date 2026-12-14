# P5 — Metering PaaS & SaaS (DRAFT desain)

Status: **DRAFT** untuk dibahas dengan tim PaaS (P1–P3) dan SaaS (P4). Belum ada kode; harga masih usulan.
Pemilik: Alif (P5). Dasar: `vdc-portal/vdc_meter.py` dan `vdc-portal/metrics.json` di repo ini (versi IDR).

## 1. Tujuan

Tagihan tenant di portal (Billing → Reports/Invoices) sekarang berisi VM-hour (meter cloud API),
disk, tunnel, internet, dan container vCPU-hour. P5 menambahkan:

| Metric | Untuk | Satuan | Jenis |
|---|---|---|---|
| `paas-app-hours` | tiap aplikasi PaaS yang berjalan | app-hour (instance-hour) | gauge per jam |
| `paas-requests` | request HTTP yang dilayani tiap aplikasi PaaS | 1000 request | amount |
| `saas-seats` | pengguna aktif per pelanggan SaaS | seat-month | gauge per bulan |
| `saas-calls` | transaksi/panggilan API per pelanggan SaaS | 1000 call | amount |

Tidak ada perubahan pada `vdc-cluster/`, cloud API, atau `vdc_meter.py`. Semua lewat metric
`"source": "command"`, sama seperti `container-vcpu` yang sudah ada.

## 2. Cara kerja `vdc_meter.py` (yang dipakai desain ini)

1. Tiap ronde (`interval_minutes`, default 5) meter login ke cloud API sebagai akun **provider**,
   mengambil snapshot VM, tunnel, dan tenant, lalu mengukur setiap metric yang `enabled`.
2. Metric `command` menjalankan perintah shell (cwd = folder `vdc-portal/`, timeout default 120 dtk,
   bisa diubah dengan `"timeout"`). Env yang diberikan: `VDC_API`, `VDC_TOKEN` (login provider meter),
   `VDC_METRIC`, `VDC_INTERVAL_MINUTES`.
3. Perintah mencetak **satu baris per nilai**: `TENANT RESOURCE VALUE`, dipisah spasi
   (`-` sebagai RESOURCE untuk nilai seluruh tenant). Baris kosong dan baris `#` diabaikan.
   Baris dengan jumlah kolom ≠ 3 menggagalkan metric itu untuk ronde tersebut.
4. Biaya per baris (`charge()`):
   - `gauge`: `quantity = VALUE × menit_ronde / 60` (`per: hour`) atau `… / 60 / 730` (`per: month`).
   - `amount`: `quantity = VALUE` (pemakaian sejak ronde sebelumnya).
   - `cost = quantity × price`. Harga tersimpan di tiap sampel, jadi perubahan harga berlaku ke depan.
5. Hasil disimpan di SQLite (`state/meter-idr.db`, tabel `round` + `sample`). Portal membaca
   `--meter-config metrics.json` dan menampilkan baris ini di laporan dan invoice (kolom RESOURCE).
6. Exit code ≠ 0 → metric dilewati ronde itu (di-log); stderr dicatat walau sukses. Metric lain tetap jalan.
7. Batasan: meter hanya melihat yang terjadi **saat ronde**. Meter mati = tidak ada tagihan;
   aktivitas singkat di antara dua ronde bisa tidak terhitung (untuk gauge).

## 3. Rancangan metric

### 3a. `paas-app-hours` (gauge, per hour)

- Script: `paas-saas-metering/paas_apps.py hours`.
- Sumber: daftar aplikasi dari **API/CLI platform PaaS** milik P1–P3 (atau `docker ps` / `kubectl get
  pods` dengan label di bagian 4).
- Output per ronde: `TENANT app:<app> <jumlah instance running>`. Aplikasi yang berhenti tidak
  dicetak (tidak ditagih). 2 replika selama 1 jam = 2 app-hour.
- Usulan harga: **Rp10 / app-hour** (biaya layanan platform, di luar VM/container tempat app berjalan).

### 3b. `paas-requests` (amount)

- Script: `paas-saas-metering/paas_apps.py requests`.
- Sumber: **counter kumulatif** request per aplikasi dari reverse proxy/ingress PaaS (misalnya metric
  Prometheus `traefik_service_requests_total` atau `nginx` per-vhost), bukan parsing log penuh.
- Script menyimpan counter ronde lalu di `paas-saas-metering/state/requests.last` (pola sama dengan
  `vdc-portal/examples/traffic.sh`) dan mencetak selisihnya dalam ribuan:
  `TENANT app:<app> <(counter_sekarang - counter_lalu) / 1000>`.
  - Ronde pertama hanya mencatat (tidak mencetak).
  - Counter turun (proxy restart) → hitung dari nol.
  - Sumber tidak menjawab → exit ≠ 0; selisih ikut ditagih saat sumber menjawab lagi.
- Usulan harga: **Rp5 / 1000 request**.

### 3c. `saas-seats` (gauge, per month)

- Script: `paas-saas-metering/saas_usage.py seats`.
- Sumber: endpoint internal aplikasi SaaS P4, misalnya `GET /internal/usage` (lihat bagian 4b).
- Output: `TENANT cust:<customer> <jumlah pengguna aktif>`.
- Usulan harga: **Rp5.000 / seat-month** (dihitung proporsional per ronde: 730 jam = 1 bulan).

### 3d. `saas-calls` (amount)

- Script: `paas-saas-metering/saas_usage.py calls`, counter kumulatif per pelanggan, selisih per ronde
  seperti 3b (state di `state/saas-calls.last`).
- Output: `TENANT cust:<customer> <panggilan baru / 1000>`.
- Usulan harga: **Rp2 / 1000 call**.

## 4. Label identitas yang dibutuhkan

Aturan umum (karena meter memecah baris dengan spasi):
- Semua nama **tanpa spasi**: `[a-z0-9-]`, maks 32 karakter.
- `tenant` = **nama tenant di cloud API persis** (`GET /provider/tenants`), bukan nama tim/tampilan.
  Kalau tidak cocok, tagihan tidak muncul di invoice tenant yang benar.
- RESOURCE diberi awalan agar tidak bentrok dengan VM/container di laporan: `app:`, `cust:`
  (container sudah memakai `ctr:`).

### 4a. Dari tim PaaS (P1–P3)

| Label / data | Contoh | Wajib | Untuk metric |
|---|---|---|---|
| `vdc.tenant` | `tenant-a` | ya | semua PaaS |
| `vdc.app` | `todo-api` (unik per tenant) | ya | semua PaaS |
| `vdc.instance` / replica id | `todo-api-1` | ya (hitung instance) | `paas-app-hours` |
| status running/stopped | `running` | ya | `paas-app-hours` |
| `vdc.plan` | `free`, `basic` | opsional (harga per plan nanti) | — |
| counter request kumulatif per app | `traefik_service_requests_total{service="todo-api@tenant-a"}` | ya | `paas-requests` |
| cara akses read-only (URL + token) | `PAAS_API=http://…`, token di file `state/` (tidak di-commit) | ya | semua PaaS |

Bentuk label yang diusulkan:
- Docker / Compose: `labels: { vdc.tenant: tenant-a, vdc.app: todo-api }`.
- Kubernetes: `metadata.labels: { vdc.io/tenant: tenant-a, vdc.io/app: todo-api }`.
- Router/service ingress dinamai `<app>@<tenant>` agar counter request bisa dipetakan balik.

### 4b. Dari tim SaaS (P4)

| Data | Contoh | Wajib |
|---|---|---|
| `customer_id` | `cust-017` | ya |
| tenant VDC yang ditagih untuk pelanggan itu | `tenant-a` | ya (lihat keputusan di bagian 6) |
| pengguna aktif saat ini per pelanggan | `12` | ya (`saas-seats`) |
| counter kumulatif panggilan/transaksi per pelanggan | `48213` | ya (`saas-calls`) |
| plan pelanggan | `starter` | opsional |
| endpoint read-only + token | `GET /internal/usage`, header `Authorization: Bearer …` | ya |

Contoh jawaban endpoint yang diharapkan:

```json
[
  {"customer_id": "cust-017", "tenant": "tenant-a", "active_users": 12, "calls_total": 48213, "plan": "starter"},
  {"customer_id": "cust-018", "tenant": "tenant-b", "active_users": 3,  "calls_total": 912,   "plan": "starter"}
]
```

## 5. Contoh konfigurasi (`vdc-portal/metrics.json`, ditambahkan ke daftar `metrics`)

Path relatif terhadap `vdc-portal/` (cwd meter). Semua `enabled: false` sampai script dan label siap.

```json
{
  "name": "paas-app-hours",
  "label": "PaaS app",
  "description": "each running instance of a PaaS application (labels vdc.tenant, vdc.app)",
  "source": "command",
  "command": "python3 ../paas-saas-metering/paas_apps.py hours",
  "kind": "gauge",
  "per": "hour",
  "unit": "app-hour",
  "price": 10,
  "enabled": false
},
{
  "name": "paas-requests",
  "label": "PaaS requests",
  "description": "HTTP requests served per PaaS application, in thousands, since the last round",
  "source": "command",
  "command": "python3 ../paas-saas-metering/paas_apps.py requests",
  "kind": "amount",
  "unit": "1k requests",
  "price": 5,
  "timeout": 60,
  "enabled": false
},
{
  "name": "saas-seats",
  "label": "SaaS seats",
  "description": "active users per SaaS customer",
  "source": "command",
  "command": "python3 ../paas-saas-metering/saas_usage.py seats",
  "kind": "gauge",
  "per": "month",
  "unit": "seat-month",
  "price": 5000,
  "enabled": false
},
{
  "name": "saas-calls",
  "label": "SaaS API calls",
  "description": "API calls per SaaS customer, in thousands, since the last round",
  "source": "command",
  "command": "python3 ../paas-saas-metering/saas_usage.py calls",
  "kind": "amount",
  "unit": "1k calls",
  "price": 2,
  "enabled": false
}
```

Contoh keluaran script yang valid:

```
# paas_apps.py hours
tenant-a app:todo-api 2
tenant-b app:blog 1
# paas_apps.py requests
tenant-a app:todo-api 1.284
# saas_usage.py seats
tenant-a cust:cust-017 12
```

Uji tanpa menyimpan: `python3 vdc-portal/vdc_meter.py --user meter --check --tenant tenant-a`.

## 6. Keputusan yang perlu disepakati

1. **Pelanggan SaaS = tenant VDC?** Pilihan: (a) tiap pelanggan SaaS punya tenant sendiri di cloud API
   (invoice terpisah per pelanggan), atau (b) semua ditagih ke tenant milik tim SaaS dengan RESOURCE
   `cust:<id>` (invoice satu, dirinci per pelanggan). Usulan: **(b)** untuk FP, lebih sederhana.
2. **Tagihan ganda.** Aplikasi PaaS berjalan di container/VM yang sudah ditagih (`container-vcpu`,
   VM-hour). `paas-app-hours` diperlakukan sebagai **biaya layanan platform** di atasnya; atau tenant
   platform PaaS yang membayar infrastruktur dan pelanggan PaaS hanya membayar app-hour + request.
3. **Harga** (usulan di atas) dan apakah ada kuota gratis per plan.
4. **Interval**: 5 menit (default) cukup untuk demo; aplikasi yang hidup < 5 menit bisa tidak tertagih.

## 7. Langkah berikutnya

1. Bahas bagian 4 dan 6 dengan P1–P4; catat jawaban di dokumen ini.
2. Tulis `paas_apps.py` dan `saas_usage.py` + uji unit dengan keluaran palsu (pola `test_meter.py`).
3. Tambahkan metric ke `metrics.json` dengan `enabled: false`, jalankan `--check`, lalu aktifkan.
4. Bukti: `vdc_meter.py --report --since … --tenant …` dan screenshot invoice portal.
