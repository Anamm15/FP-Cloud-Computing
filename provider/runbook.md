# Runbook node provider

Gunakan PC utama untuk mengelola hub dan layanan provider. Kelola daya VM spoke dari PC tempat VM tersebut berjalan. Saat melakukan pemeliharaan, catat tenant, spoke, nama VM tamu, ID job, dan waktu tindakan. Nama pada perintah di bawah adalah contoh.

Perintah `./cluster.sh` dijalankan dari `cloud2023/vdc-cluster/` di PC utama, atau dari folder hasil ekstrak bundel di laptop lain. Perintah lain dijalankan dari root repo.

## Prosedur

| Situasi | Runbook |
| --- | --- |
| Menambah laptop atau spoke | [Tambah laptop](runbooks/add-laptop.md) |
| Mengeluarkan laptop, sementara atau permanen | [Keluarkan laptop](runbooks/remove-laptop.md) |
| Laptop mati, putus, atau hilang | [Pulihkan laptop](runbooks/recover-laptop.md) |
| Pelanggan baru | [Onboarding tenant](runbooks/onboard-tenant.md) |
| Mencatat pemakaian dan memeriksa tagihan | [Metering dan billing](runbooks/metering-billing.md) |

<a id="3-scale-down-an-empty-container-host"></a>

## Mekanisme utama: scale-down

Scale-down berjalan bertingkat, dari workload ke mesin.

1. **Replika.** Autoscaler PaaS mengurangi replika saat RPS rendah. Untuk workload lain, tenant menghapus container atau stack.
2. **Container host.** Worker di Container API menghapus VM container host yang kosong selama 30 detik. Ia lebih dulu memeriksa seluruh container dan volume Docker lewat SSH, lalu menunggu spoke mengonfirmasi VM dan disknya terhapus.
3. **Spoke atau laptop.** Dilakukan manual oleh operator setelah tidak ada VM tamu.

Untuk membebaskan satu container host segera, dengan token provider atau tenant di `TOKEN`:

```bash
./provider/scale-down/scale-down.sh --tenant tenant-a                          # lihat kandidat
./provider/scale-down/scale-down.sh --tenant tenant-a --apply ctr-tenant-a-2   # verifikasi, lalu hapus VM
```

Aturan yang tidak boleh dilewati:

- Router, container yang berhenti, stack, dan volume Docker tetap menahan host. Konfirmasi isi volume dengan tenant sebelum mencadangkan atau menghapusnya.
- Penghapusan terverifikasi menghapus seluruh disk VM.
- Host berstatus `error` berarti penghapusan sudah diminta tetapi tidak terkonfirmasi. Periksa job CaaS, job Cloud API, dan spoke sebelum mencoba lagi.

[Mekanisme, parameter, gangguan, dan cara mengujinya](scale-down/README.md)

<a id="5-unplanned-loss-and-recovery"></a>

## Mekanisme utama: recovery

Disk VM tamu tersimpan di spoke asalnya dan cluster tidak punya shared storage. Pemulihan berarti membangun ulang VM di spoke lain dengan identitas yang sama, lalu memulihkan data dari cadangan.

1. **Deteksi.** Hub menandai spoke `NotReady` setelah tiga heartbeat hilang (sekitar 30 detik).
2. **Masa tunggu.** `failover.py` menunggu `grace_seconds` (300 detik jika tidak diatur, 60 detik di `recovery.example.yaml`). Jika spoke kembali, VM tamu asli hidup lagi beserta disknya.
3. **Pengaman.** Evakuasi ditahan jika terlalu banyak spoke putus bersamaan, karena penyebabnya lebih mungkin hub atau jaringan.
4. **Rebuild.** VM dibuat ulang di spoke `Ready` dengan nama, alamat, campus port, dan floating IP yang sama. PaaS dan PostgreSQL-nya dipulihkan dari inventaris dan dump terakhir yang valid.
5. **Fencing.** Saat spoke lama kembali, salinan VM yang sudah digantikan dihentikan. Disknya disimpan.

Siapkan `recovery.yaml` sekali, sesuai [persiapan](recovery/README.md#3-persiapan-sekali-di-laptop-hub-dari-root-repo). Jalankan pengawas di PC utama dan biarkan aktif selama cluster dipakai:

```bash
export VDC_API=http://127.0.0.1:36100 VDC_USER=admin
read -rsp 'Password provider: ' VDC_PASS; printf '\n'; export VDC_PASS
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py status        # hanya membaca
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch
```

| Kondisi | Tindakan |
| --- | --- |
| Koneksi putus sebentar | Pertahankan disk dan registrasi. [Pulihkan spoke yang sama](runbooks/recover-laptop.md#laptop-masih-bisa-dipulihkan). |
| Laptop atau disk hilang permanen | [Isolasi spoke lama, lalu bangun ulang](runbooks/recover-laptop.md#laptop-atau-disknya-hilang-permanen). |
| Pengawas mati atau tenant memakai kebijakan `wait` | Ikuti langkah manual di [runbook pemulihan](runbooks/recover-laptop.md). |

[Persiapan, kebijakan per tenant, RTO dan RPO, serta batasan](recovery/README.md)
