# Runbook: metering dan billing

Tagihan tenant berasal dari dua meter. Jalankan tepat satu proses untuk masing-masing.

| Meter | Yang dicatat | Tarif | Database |
| --- | --- | --- | --- |
| Cloud API (`app.metering`) | jam VM yang berjalan | `price_per_hour` di [`catalog/vm/flavors.json`](../catalog/vm/flavors.json) | `cloud2023/vdc-cluster/state/cloud/cloud.db` |
| [`vdc_meter.py`](../meter/vdc_meter.py) | disk, tunnel, vCPU container, PaaS, internet | [`meter/metrics.json`](../meter/metrics.json) | `provider/meter/state/meter-idr.db` |

Portal menggabungkan keduanya di halaman **Billing**. Periode tagihan memakai UTC. Rincian setiap tarif ada di [dokumentasi meter](../meter/README.md#billing-and-metering).

## Menjalankan meter

Perintah dijalankan dari root repo di PC utama.

1. **Meter VM** ikut berjalan bersama Cloud API.

   ```bash
   (cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud start && sudo ./cluster.sh cloud status)
   ```

2. **Portal** harus memakai konfigurasi meter yang sama.

   ```bash
   python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
     --public-api http://<ip_hub>:36100 \
     --meter-config provider/meter/metrics.json \
     --addon containers=http://127.0.0.1:8091 \
     --addon paas=http://127.0.0.1:8093
   ```

3. **Meter tambahan.** Buat akun khusus dengan role provider lewat **Accounts → Create account**, misalnya `meter`. Lihat pratinjau dulu, lalu jalankan terus di terminal terpisah.

   ```bash
   export VDC_METER_USER=meter
   read -rsp 'Password meter: ' VDC_METER_PASSWORD; printf '\n'; export VDC_METER_PASSWORD
   python3 provider/meter/vdc_meter.py --check --tenant tenant-a   # tidak menyimpan apa pun
   python3 provider/meter/vdc_meter.py
   ```

   Jalankan saat sumber daya aktif. Start pertama hanya membentuk titik awal dan tidak menagih pemakaian sebelumnya.

## Memeriksa tagihan

1. **Portal.** Buka **Billing → Reports** dan **Invoices** untuk tenant dan periode yang sama.
2. **Meter tambahan.**

   ```bash
   python3 provider/meter/vdc_meter.py --report --since 2026-12-01 --until 2027-01-01 --tenant tenant-a
   ```

3. **Meter VM.** Bandingkan dengan `GET /provider/usage?tenant=tenant-a&since=...` di Cloud API.
4. Cocokkan kuantitas dengan waktu mulai dan berhenti sumber daya, dan periksa log meter untuk interval yang hilang, sebelum invoice dipakai untuk penagihan.

Uji penerimaan dengan angka yang diharapkan ada di [billing smoke test](../meter/README.md#billing-smoke-test).

## Mengubah tarif

- **VM:** ubah `price_per_hour` di `flavors.json`. Meter VM membaca berkas itu setiap putaran. Jalankan `./provider/catalog/scripts/apply.sh` dengan token provider agar harga terdaftar di Cloud API ikut berubah.
- **Meter tambahan:** ubah `price` di `metrics.json`, lalu restart portal **dan** `vdc_meter.py`.

Pemakaian yang sudah tercatat tetap memakai harga lama.

## Tagihan pelanggan SaaS

Provider mencatat pemakaian per pelanggan VDC Notes dengan tarif Rp0. Pemilik SaaS menagih pelanggannya lewat proses meter terpisah dengan `provider/meter/saas-billing.json`. [Panduan metering PaaS dan SaaS](../meter/README.md#uji-metering-paas-dan-saas)

## Jika pemakaian tidak muncul

| Gejala | Periksa |
| --- | --- |
| Jam VM kosong | `cluster.sh cloud status`, dan apakah flavor VM ada di `flavors.json` |
| Metrik tambahan kosong | proses `vdc_meter.py` berjalan, dan portal memakai `--meter-config` yang sama |
| `login ... refused` atau `needs a provider account` | nama, password, dan role akun meter |
| Hanya vCPU container yang kosong | Container API di `127.0.0.1:8091`, atau set `VDC_CONTAINERS` |
| Hanya pelanggan SaaS yang kosong | `VDC_SAAS_METER_CONFIG` dan berkas `METRICS_TOKEN` |
