# Runbook: mengeluarkan laptop

Untuk laptop yang tiba-tiba putus atau hilang, gunakan [runbook pemulihan](recover-laptop.md). Contoh di bawah memakai spoke `hv102`.

## 1. Kosongkan spoke

1. Di PC utama, dari `cloud2023/vdc-cluster/`, simpan kondisi awal dan catat VM tamu pada spoke target.

   ```bash
   sudo ./cluster.sh hubctl vms
   sudo ./cluster.sh hubctl nodes
   ```

2. Siapkan kapasitas pada spoke lain yang berstatus `Ready` dan koordinasikan jadwal dengan tenant terdampak. Jadwalkan waktu pemeliharaan jika router tunggal atau layanan yang menyimpan state perlu dipindahkan.
3. Pindahkan beban kerja. Tidak ada live migration di kit ini.
   - **Tanpa state:** deploy ulang lewat mekanisme deklaratifnya dan verifikasi trafik pada pengganti.
   - **VM dengan state:** cadangkan dan pulihkan data pada VM pengganti sebelum menghapus VM lama.
   - **Container:** hapus beban kerja lama melalui CaaS, lalu biarkan [scale-down](../scale-down/README.md) menghapus container host yang kosong.
4. Lanjutkan setelah spoke tidak memiliki VM tamu.

## 2a. Keluarkan sementara

Jalankan dari PC tempat spoke berjalan.

```bash
sudo ./cluster.sh ssh hv102 lab-agent leave
sudo ./cluster.sh stop hv102
```

### Gabungkan kembali

Nyalakan **VM yang sama**. Setelah `leave`, agen tidak bergabung otomatis sampai diperintah.

```bash
sudo ./cluster.sh start hv102
sudo ./cluster.sh ssh hv102 lab-agent join
```

`start` bisa melaporkan batas waktu penggabungan terlampaui pada spoke yang sengaja dikeluarkan. Setelah VM menyala, jalankan `join` secara eksplisit. Jika alamatnya belum tersedia dalam mode DHCP, buka `sudo ./cluster.sh console hv102` dan jalankan `lab-agent join` dari dalam spoke. Terakhir, pastikan `hubctl nodes` di PC utama menunjukkan nama yang sama dengan status `Ready`.

## 2b. Keluarkan permanen

1. Pastikan jumlah VM tamu nol dan periksa cadangan. Perintah berikut **menghapus disk VM spoke**. Jalankan di PC tempat spoke berjalan dan ulangi untuk setiap spoke di laptop itu.

   ```bash
   sudo ./cluster.sh rm hv102
   ```

   Jika hub terjangkau, perintah ini menolak spoke yang masih memiliki VM tamu dan melepas keanggotaannya dari hub.
2. Jika autostart aktif di laptop itu, matikan dengan `sudo ./cluster.sh autostart off`.
3. Untuk laptop WireGuard, cabut peer-nya dari PC utama setelah semua spoke di laptop itu kosong. Contoh ini memakai ID host 3.

   ```bash
   sudo ./cluster.sh host remote del 3
   ```

4. Jika spoke masih muncul di `hubctl nodes`, hapus dengan `sudo ./cluster.sh hubctl node del hv102`.

## Verifikasi

Spoke tidak lagi muncul di `hubctl nodes`, semua VM tenant ada di spoke lain, dan URL layanan tetap merespons.
