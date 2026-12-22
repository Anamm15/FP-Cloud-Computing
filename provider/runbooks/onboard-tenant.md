# Runbook: onboarding tenant

## 1. Pilih kuota

Paket kuota ada di [`catalog/vm/quotas.json`](../catalog/vm/quotas.json).

| Paket | VM | vCPU | RAM | Disk | Tunnel | Port kampus | Container host `lab-container` yang muat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `student` | 2 | 2 | 2 GiB | 15 GB | 0 | 2 | 1 |
| `developer` | 3 | 4 | 4 GiB | 40 GB | 1 | 4 | 2 |
| `project` | 5 | 6 | 6 GiB | 60 GB | 2 | 8 | 3 |

Angka container host berlaku jika tenant tidak memakai VM lain. Setiap host membutuhkan 1,5 GiB RAM, 2 vCPU, 15 GB disk, dan satu slot VM. PaaS juga memerlukan satu port kampus per aplikasi dan satu spoke `Ready` pada host fisik berbeda untuk setiap replika.

## 2. Buat tenant dan akun consumer

**Lewat portal (disarankan).** Masuk sebagai provider, buka **Tenants → Onboard tenant**, lalu isi nama, akun admin, dan paket kuota. Paket bawaannya Student.

**Lewat Cloud API.** Dari root repo di PC utama, dengan token provider dari `POST /auth/token`:

```bash
export API=http://127.0.0.1:36100
read -rsp 'Token provider: ' TOKEN; printf '\n'; export TOKEN
read -rsp 'Password admin tenant (min. 8 karakter): ' TENANT_PASS; printf '\n'; export TENANT_PASS

jq -n '{name: "tenant-a", display_name: "Tenant A", admin_username: "alice", admin_password: env.TENANT_PASS}' |
  curl -fsS -X POST "$API/provider/tenants" \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' --data-binary @- | jq

./provider/catalog/scripts/set-quota.sh tenant-a developer
unset TOKEN TENANT_PASS
```

Cloud API memilih VNI dan subnet dari pool, membuat jaringan tenant di hub, dan mengaktifkan akses internet kecuali `internet` diisi `false`. Tanpa `set-quota.sh`, tenant yang dibuat lewat API memakai kuota bawaan Cloud API, bukan salah satu paket di atas.

## 3. Siapkan layanan

- Pastikan tenant dapat mengakses internet, atau image `dock-alpine-322` dan cache image provider tersedia. [Katalog layanan](../catalog/README.md)
- Tidak ada pendaftaran untuk pemulihan otomatis. Kebijakan bawaan `failover.py` berlaku sejak tenant dibuat. [Pemulihan](../recovery/README.md)
- Kebijakan penempatan mengikuti `SCHED_DEFAULT`. [Scheduler](../scheduler/README.md#konfigurasi-saat-ini)

## 4. Serah terima dan verifikasi

1. Berikan URL portal dan kredensial kepada pelanggan melalui kanal yang disepakati.
2. Minta pelanggan login, menjalankan layanan uji, dan memeriksa aksesnya.
3. Periksa pemakaian tenant di **Billing**. Jika belum muncul, ikuti [runbook metering](metering-billing.md#jika-pemakaian-tidak-muncul).
