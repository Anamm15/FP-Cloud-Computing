# Runbook: menambah laptop atau spoke

Perintah di PC utama dijalankan dari `cloud2023/vdc-cluster/`. Perintah di laptop baru dijalankan dari folder hasil ekstrak bundel.

## Menambah spoke pada host yang sudah terdaftar

```bash
sudo ./cluster.sh spoke add 1
```

PC utama dapat menjalankan beberapa VM spoke.

## Menambah laptop baru

Laptop memerlukan nested KVM. Pilih ID host yang belum dipakai (2–254).

### Lewat WireGuard (Wi-Fi atau jaringan kampus)

Laptop baru harus bisa menjangkau UDP `45820` di PC utama dan memiliki `wireguard-tools`.

1. **PC utama.** Buat bundel khusus untuk laptop itu. Contoh ini memakai ID 3.

   ```bash
   sudo ./cluster.sh host export vdc-host-pc3.tar --remote 3
   ```

2. Salin bundel secara privat. Isinya join token, kunci SSH lab, dan kunci WireGuard. Jangan commit ke Git.
3. **Laptop baru.** Ekstrak, inisialisasi, dan jalankan spoke.

   ```bash
   mkdir vdc-cluster && tar xf vdc-host-pc3.tar -C vdc-cluster && cd vdc-cluster
   sudo ./cluster.sh host init 3 --wg <ip_hub>
   sudo ./cluster.sh net-up
   sudo ./cluster.sh mtu-check
   sudo ./cluster.sh spoke add 1
   sudo ./cluster.sh autostart on     # opsional: spoke kembali setelah laptop reboot
   ```

[Panduan host jarak jauh](../../cloud2023/vdc-cluster/README-remote-autostart.md)

### Lewat kabel

Gunakan switch atau VLAN khusus cluster dan antarmuka uplink tanpa alamat IP. Di PC utama jalankan `sudo ./cluster.sh host export`, salin `vdc-host-bundle.tar` secara aman, lalu ekstrak ke direktori kosong di laptop baru. Contoh ini memakai ID 2 dan `enp2s0`.

```bash
sudo ./cluster.sh host init 2 enp2s0
sudo ./cluster.sh net-up
sudo ./cluster.sh mtu-check
sudo ./cluster.sh spoke add 1
```

[Konfigurasi dengan beberapa PC](../../cloud2023/vdc-cluster/README.md#more-than-one-pc)

## Verifikasi

Dari PC utama:

```bash
sudo ./cluster.sh host remote list     # khusus WireGuard: handshake terbaru
sudo ./cluster.sh hubctl nodes         # spoke baru harus Ready
```

Periksa sisa RAM. Jika perlu membuktikan penempatan dan konektivitas tenant, buat VM tamu uji lewat portal atau Cloud API, lalu hapus melalui jalur yang sama setelah pemeriksaan lulus.

Jika handshake tidak muncul, periksa alamat PC utama, isolasi klien pada access point, dan firewall UDP `45820`. Jika handshake ada tetapi `mtu-check` gagal, periksa jalur VXLAN dan MTU sebelum membuat spoke.
