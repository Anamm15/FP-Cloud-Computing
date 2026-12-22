# Runbook: memulihkan laptop

[`failover.py`](../recovery/README.md) mengotomatiskan pemulihan. Skrip menunggu masa tenggang, mencatat insiden, lalu membuat ulang VM tamu yang hilang pada spoke berstatus `Ready` dengan nama, alamat, port kampus, dan floating IP yang sama. Kebijakan bawaan berlaku untuk semua tenant. `provider/recovery/recovery.yaml` harus ada (salin dari [`recovery.example.yaml`](../recovery/recovery.example.yaml)), dan entri `tenants:` di dalamnya hanya diperlukan untuk pengecualian. Saat spoke lama kembali, skrip menghentikan salinan VM yang sudah digantikan.

Gunakan langkah manual di bawah jika pengawas tidak berjalan, guest memakai kebijakan `wait`, atau insiden berakhir `held/partial`. Perintah `./cluster.sh` dijalankan dari `cloud2023/vdc-cluster/` di PC utama, atau dari folder bundel di laptop spoke.

## Tentukan kondisinya

```bash
sudo ./cluster.sh hubctl nodes
sudo ./cluster.sh hubctl vms
```

Spoke bisa berstatus `NotReady` sementara VM tamunya tetap terdaftar. Catat router dan replika yang bergantung pada spoke itu, lalu uji URL terdampak dari jaringan kampus.

## Laptop masih bisa dipulihkan

1. Pertahankan disk spoke dan registrasi VM tamu.
2. Di laptop tempat spoke berjalan, periksa dan pulihkan jaringan, lalu lihat apakah VM spoke menyala.

   ```bash
   sudo ./cluster.sh host show        # uplink atau handshake WireGuard
   sudo ./cluster.sh net-up
   sudo ./cluster.sh mtu-check
   sudo ./cluster.sh list
   sudo ./cluster.sh start hv102      # hanya jika spoke berhenti
   ```

   Agen bergabung kembali secara otomatis kecuali spoke sebelumnya dikeluarkan dengan `lab-agent leave`.
3. Tunggu status `Ready`, periksa `hubctl vms`, lalu verifikasi container host dan aplikasi di portal. VM tamu yang dikonfigurasi untuk berjalan akan menyala kembali. VM yang sengaja dihentikan perlu dinyalakan lewat portal atau Cloud API.
4. Jika guest sempat dibangun ulang di spoke lain dan pengawas tidak berjalan, hentikan salinan lamanya dari root repo.

   ```bash
   sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
     cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py fence hv102
   ```

## Laptop atau disknya hilang permanen

1. **Isolasi spoke lama** sebelum membersihkan registrasi. Pastikan VM tetap mati atau laptop terputus dari jaringan underlay. Untuk laptop WireGuard, cabut peer dengan `sudo ./cluster.sh host remote del HOST_ID`. Catat layanan terdampak, alamat, dan cadangan yang tersedia.
2. **Siapkan kapasitas.** [Tambahkan spoke pengganti](add-laptop.md). Jika router PaaS masih berjalan di spoke lain, periksa apakah trafik mencapai replika yang tersisa.
3. **Bangun ulang otomatis bila memungkinkan.** Dari root repo, perintah ini menampilkan daftar guest dan meminta konfirmasi. Tambahkan `--dry-run` untuk hanya melihat rencananya.

   ```bash
   cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py evacuate hv102
   ```

4. **Atau bangun ulang manual**, dengan persetujuan tenant terdampak.
   - Hapus catatan container atau stack yang hilang melalui portal CaaS, lalu catatan container host melalui menu **Container hosts**. `scale-down.sh` tidak bisa dipakai karena membutuhkan host yang masih terjangkau.
   - Untuk VM IaaS, hapus registrasi VM yang hilang lewat Cloud API atau portal dan pastikan job selesai. Disknya bisa masih tertinggal pada spoke lama.
   - Terapkan ulang manifest tenant dan pulihkan data dari cadangan. Jika router PaaS masih berjalan, jalankan `paas scale APP COUNT` atau terapkan manifest aplikasi. Jika router hilang, deploy ulang dari image dan konfigurasi tersimpan, lalu verifikasi URL baru.
5. **Lepas keanggotaan** setelah jumlah VM tamu terdaftar pada spoke lama nol.

   ```bash
   sudo ./cluster.sh hubctl node del hv102
   ```

6. **Jika laptop lama kembali,** pertahankan isolasinya sampai VM spoke dibangun ulang atau disk VM tamu lama selesai ditangani. Gunakan identitas spoke yang belum terpakai selama pengganti masih aktif. Peer WireGuard yang sudah dicabut memerlukan bundel baru.

## Verifikasi

Pengganti berstatus `Ready`, jumlah VM tamu dan container sesuai, replika PaaS berada pada spoke berbeda, dan endpoint kampus berfungsi. Catat waktu pemulihan dan URL akhir. Untuk pemulihan otomatis, `recovery_seconds` ada di `provider/recovery/state/incidents/<ID>/incident.json`.

## Simulasi

- **Penggabungan kembali.** Buat VM tamu uji pada spoke uji, lalu hentikan spoke dari PC tempatnya berjalan. Tunggu `NotReady`, nyalakan spoke yang sama, dan pastikan VM tamu serta endpoint semula tersedia. Jika pengawas aktif, sambungkan kembali sebelum masa tunggu habis. Biarkan hub tetap berjalan.
- **Penggantian.** Gunakan data yang boleh dihapus pada spoke uji terpisah. Praktikkan pemulihan kehilangan permanen dengan spoke cadangan, lalu verifikasi aplikasi dan data sebelum menonaktifkan sumber daya uji yang lama. [Langkah uji failover](../recovery/README.md#6-uji-rehearsal-di-cluster)
