# Panduan operasional provider Fase 4

Gunakan PC utama untuk mengelola hub dan layanan provider. Kelola daya VM spoke dari PC tempat VM tersebut berjalan. Saat melakukan pemeliharaan, catat tenant, spoke, nama VM tamu, ID job, dan waktu tindakan. Nama pada perintah di bawah adalah contoh.

## 1. Menambahkan spoke atau laptop

Untuk menambah satu VM spoke pada host fisik yang sudah terdaftar, jalankan perintah berikut dari direktori `vdc-cluster/`. PC utama dapat menjalankan beberapa VM spoke.

```bash
sudo ./cluster.sh spoke add 1
```

Untuk laptop baru, pilih ID host yang belum dipakai. Jika memakai koneksi kabel, ekspor bundel dari PC utama, salin secara aman ke laptop baru, lalu ekstrak ke direktori cluster yang kosong. Dari direktori tersebut, inisialisasi host dengan ID dan antarmuka jaringan uplink yang dikhususkan untuk cluster. Contoh ini memakai ID 2 dan `enp2s0`.

```bash
sudo ./cluster.sh host init 2 enp2s0
sudo ./cluster.sh net-up
sudo ./cluster.sh mtu-check
sudo ./cluster.sh spoke add 1
```

Untuk laptop jarak jauh, ekspor bundel WireGuard khusus host dari PC utama. Inisialisasi laptop baru dengan ID yang ditetapkan dan opsi `--wg`. Ikuti langkah pendaftaran dan pemeriksaan pada [panduan host jarak jauh](../vdc-cluster/README-remote-autostart.md). Untuk koneksi kabel, lihat [Konfigurasi dengan beberapa PC](../vdc-cluster/README.md#more-than-one-pc).

Dari PC utama, jalankan `sudo ./cluster.sh hubctl nodes` dan tunggu spoke baru berstatus `Ready`. Periksa sisa RAM. Jika perlu membuktikan penempatan dan konektivitas tenant, buat VM tamu uji sementara lewat portal atau Cloud API. Hapus VM uji melalui jalur yang sama setelah pemeriksaan lulus.

## 2. Menyiapkan tenant baru

1. Buat tenant dan akun consumer awal melalui portal provider. Tetapkan kuota sesuai dokumentasi. Dua host `lab-container` membutuhkan RAM 3 GiB, 4 vCPU, penyimpanan 30 GB, dan dua slot VM kosong. PaaS juga membutuhkan kuota port kampus dan satu spoke berstatus `Ready` pada host fisik berbeda untuk setiap replika.
2. Pastikan tenant dapat mengakses internet atau cache image provider tersedia untuk pemasangan Docker dan penarikan image pertama. Berikan URL portal dan kredensial kepada pelanggan melalui kanal yang disepakati di lab.
3. Minta pelanggan login, menyiapkan layanan uji yang disepakati, dan memeriksa pemakaian di portal. Jika pemakaian belum muncul, periksa job `vdc_meter.py` dan laporan tagihan.

<a id="3-scale-down-an-empty-container-host"></a>

## 3. Scale-down otomatis container host kosong

### Menjalankan add-on

Gunakan Cloud API serta skrip hub dan spoke yang mendukung penghapusan VM terverifikasi. Jika cluster masih memakai versi lama, jalankan `sudo ./cluster.sh update all` dari direktori `vdc-cluster/`. Setelah memperbarui kode Cloud API, restart Cloud API, lalu jalankan add-on dari root repo di PC utama:

```bash
sudo ./vdc-cluster/cluster.sh cloud restart
./services/catalog/start-containers.sh
```

Automatic scale-down aktif secara bawaan tanpa username/password provider. CaaS membuat `vdc-containers/state/.scale-down-worker.key` (mode 0600) saat startup. Cloud API membaca identitas layanan yang sama untuk endpoint internal khusus penghapusan terverifikasi host CaaS yang sudah direservasi dan kosong. Kunci ini tidak memberi akses ke endpoint provider atau tenant biasa. Jangan commit atau bagikan kunci. Jika memakai direktori state khusus, set `VDC_CONTAINERS_STATE` pada kedua layanan; lokasi kunci khusus dapat diatur melalui `VDC_CAAS_SCALE_DOWN_KEY_FILE` pada keduanya. Pada instalasi standar keduanya berjalan di PC hub, dengan URL Cloud API loopback atau HTTPS.

Pemeriksa berjalan selama add-on aktif dan mencakup semua tenant. `GET /addon/containers/config` menampilkan `automatic_scale_down`, `idle_seconds`, dan `scale_down_interval`. Gunakan `--idle-seconds 0` untuk menonaktifkan pemeriksa, misalnya saat perlu mempertahankan host kosong yang sudah disiapkan.

### Cara kerja

1. Setiap 30 detik, CaaS mencari host `ready` tanpa container atau stack terdaftar. Saat pertama terlihat kosong, CaaS mencatat waktu mulai idle. Host harus kosong setidaknya 30 detik sejak pertama kali teramati kosong (total normal sekitar 30–60 detik sebelum permintaan penghapusan). Penempatan workload baru mereset waktu tersebut. Operator bisa mengubah keduanya lewat `--scale-down-interval` dan `--idle-seconds`.
2. Setelah waktunya lewat, CaaS memeriksa ulang inventaris di bawah kunci penempatan tenant dan menandai host `deleting`. Job memeriksa seluruh container Docker, termasuk yang berhenti atau dibuat langsung, dan semua volume Docker melalui SSH. Job kemudian mencocokkan nama, tenant, dan IP host dengan VM aktif di Cloud API.
3. CaaS meminta penghapusan VM **terverifikasi**. Job CaaS berstatus `finished` setelah spoke mengonfirmasi penghapusan domain libvirt dan disk, job Cloud selesai, dan catatan host terhapus. Gunakan tab **Container hosts**, inventaris VM, dan log job `host-delete-…` untuk memeriksa hasilnya.

Scale-down host mengikuti siklus hidup workload. Kurangi replika via CLI, manifest, atau autoscaler PaaS. Router, container yang berhenti, dan stack yang masih tercatat tetap menahan host. Gunakan penyimpanan persisten untuk data yang dibutuhkan di luar masa pakai host karena penghapusan terverifikasi menghapus seluruh disk VM.

### Gangguan dan tindakan manual

- Jika SSH atau pemeriksaan Docker gagal, host kembali `ready` dan bisa diperiksa lagi setelah masa idle. Untuk volume Docker, konfirmasi isinya dengan tenant sebelum mencadangkan atau menghapusnya.
- Jika penghapusan VM sudah diminta tetapi job gagal, CaaS mempertahankan catatan host berstatus `error`. Periksa log job CaaS, job Cloud API, dan kondisi spoke sebelum menindaklanjuti.
- Untuk pemeliharaan terencana yang perlu segera membebaskan host, pakai token provider atau tenant di `TOKEN` dan jalankan `./services/catalog/scale-down.sh --tenant tenant-a --apply ctr-tenant-a-2`. Hilangkan `--apply ctr-tenant-a-2` untuk memeriksa daftar kandidat. Kedua jalur penghapusan memakai verifikasi yang sama.

## 4. Mengeluarkan dan menggabungkan kembali spoke secara terencana

1. Pada PC utama, simpan keluaran `sudo ./cluster.sh hubctl vms` dan `sudo ./cluster.sh hubctl nodes`. Identifikasi semua VM tamu pada spoke target dan siapkan kapasitas pada spoke lain yang berstatus `Ready`.
2. Koordinasikan perubahan beban kerja dengan tenant terdampak. Deploy ulang beban kerja tanpa state melalui mekanisme deklaratifnya dan verifikasi trafik pada pengganti. Untuk VM yang menyimpan state, cadangkan dan pulihkan datanya pada VM pengganti sebelum menghapus instans lama. Untuk container, hapus beban kerja lama melalui CaaS, lalu ikuti bagian 3 untuk menghapus container host kosong. Jadwalkan waktu pemeliharaan jika router tunggal atau layanan yang menyimpan state perlu dipindahkan.
3. Tunggu sampai spoke tidak memiliki VM tamu. Untuk pengeluaran sementara, jalankan prosedur keluar secara tertib dari PC tempat spoke berjalan, lalu hentikan VM. Contoh ini memakai spoke `hv102`.

   ```bash
   sudo ./cluster.sh ssh hv102 lab-agent leave
   sudo ./cluster.sh stop hv102
   ```

4. Untuk menggabungkannya kembali, nyalakan **VM yang sama**. Prosedur keluar secara tertib menonaktifkan penggabungan otomatis sampai agen diperintahkan bergabung kembali. Jalankan perintah berikut dari PC tempat spoke berjalan, lalu periksa `hubctl nodes` di PC utama untuk memastikan nama spoke tetap sama dan statusnya `Ready`.

   ```bash
   sudo ./cluster.sh start hv102
   sudo ./cluster.sh ssh hv102 lab-agent join
   ```

   Pada spoke yang sengaja dikeluarkan, perintah `start` bisa melaporkan batas waktu penggabungan terlampaui. Setelah VM menyala, jalankan perintah penggabungan secara eksplisit. Jika alamatnya belum tersedia dalam mode DHCP, buka `sudo ./cluster.sh console hv102` dan jalankan `lab-agent join` dari dalam spoke.
5. Untuk menonaktifkan spoke secara permanen, pastikan jumlah VM tamu nol dan periksa cadangan sebelum menjalankan `sudo ./cluster.sh rm hv102` di PC tempatnya berjalan. Perintah ini menghapus disk VM spoke. Ulangi untuk setiap spoke pada laptop yang sama. Jika laptop memakai WireGuard, hapus peer-nya dari PC utama setelah semua spoke di laptop tersebut dikosongkan.

<a id="5-unplanned-loss-and-recovery"></a>

## 5. Gangguan tak terencana dan pemulihan

[`iac-lab/recovery/failover.py`](../iac-lab/recovery/README.md) mengotomatiskan langkah pemulihan berikut. Skrip menunggu masa tenggang, mencatat insiden, lalu membuat ulang VM tamu yang hilang pada spoke berstatus `Ready` untuk tenant yang terdaftar dalam `recovery.yaml`. Nama, alamat, port kampus, dan floating IP dipertahankan. Saat spoke lama kembali, skrip mengisolasi salinan VM yang sudah digantikan. Gunakan langkah manual di bawah jika tenant belum memiliki kebijakan pemulihan atau proses pemantau sedang berhenti.

### Spoke lama masih bisa dipulihkan

1. Di PC utama, periksa `sudo ./cluster.sh hubctl nodes` dan `sudo ./cluster.sh hubctl vms`. Jika sinyal heartbeat terlewat, spoke bisa berstatus `NotReady` sementara VM tamunya tetap terdaftar. Catat router dan replika yang bergantung pada spoke tersebut. Uji URL terdampak dari jaringan kampus.
2. Pertahankan disk spoke dan registrasi VM tamu jika gangguan mungkin bersifat sementara. Di PC tempat spoke berjalan, periksa koneksi uplink atau handshake WireGuard dengan `sudo ./cluster.sh host show`, pulihkan jaringan dengan `sudo ./cluster.sh net-up`, lalu jalankan `sudo ./cluster.sh mtu-check`. Gunakan `sudo ./cluster.sh list` untuk melihat apakah VM spoke masih menyala. Jika berhenti, jalankan `sudo ./cluster.sh start hv102` dengan nama dan disk yang sama. Agen akan bergabung kembali secara otomatis kecuali spoke sebelumnya dikeluarkan secara eksplisit.
3. Tunggu status `Ready`, periksa kondisi VM tamu dengan `sudo ./cluster.sh hubctl vms`, lalu verifikasi container host dan aplikasi di portal. VM tamu yang dikonfigurasi untuk berjalan akan menyala kembali setelah spoke dimulai ulang. Jika VM tamu sebelumnya sengaja dihentikan, nyalakan melalui Cloud API atau portal jika tenant membutuhkannya. Dari klien, periksa URL kampus dan penempatan replika.

### Spoke atau disknya hilang permanen

1. Isolasi spoke lama sebelum membersihkan registrasi. Pastikan VM tetap mati atau laptop terputus dari jaringan underlay. Jika laptop WireGuard hilang, cabut akses peer dari PC utama dengan `sudo ./cluster.sh host remote del HOST_ID`. Catat layanan terdampak, alamat, dan cadangan yang tersedia.
2. Tambahkan spoke pengganti sesuai bagian 1 dan pastikan kapasitasnya cukup. Jika router PaaS masih berjalan di spoke lain, periksa apakah trafik mencapai replika yang tersisa. Jika router ikut berhenti, rencanakan deploy ulang router dan konfirmasi URL kampus yang baru.
3. Dengan persetujuan tenant terdampak, hapus catatan container atau stack yang hilang melalui portal CaaS. Kemudian hapus catatan container host melalui menu **Container hosts**. Lakukan penonaktifan akibat insiden setelah spoke diisolasi dan cadangan diperiksa. Skrip scale-down terverifikasi membutuhkan host yang masih dapat dijangkau. Untuk VM IaaS biasa, hapus registrasi VM yang hilang lewat Cloud API atau portal provider saat siap melakukan pemulihan. Pastikan job Cloud selesai. Menghapus VM tamu yang tidak dapat dijangkau dapat menghapus registrasinya sementara disknya masih tertinggal pada spoke lama.
4. Terapkan ulang manifest deklaratif tenant dan pulihkan data persisten dari cadangan. Jika router PaaS masih berjalan, jalankan `paas scale APP COUNT` atau terapkan manifest aplikasi yang tersimpan untuk mengganti replika yang hilang. Jika router hilang, deploy dari image dan konfigurasi yang tersimpan, lalu verifikasi URL baru. Disk VM tamu disimpan pada spoke asal. Pembuatan ulang menghasilkan VM baru, dan datanya dipulihkan dari cadangan.
5. Setelah jumlah VM tamu yang terdaftar pada spoke lama mencapai nol, hapus keanggotaannya dari PC utama jika masih muncul.

   ```bash
   sudo ./cluster.sh hubctl node del hv102
   ```

6. Jika laptop lama kembali, pertahankan isolasi VM spoke lama sampai VM tersebut dibangun ulang atau disk VM tamu lama selesai ditangani. Gunakan identitas spoke yang belum terpakai untuk bergabung kembali selama pengganti masih aktif. Peer WireGuard yang sudah dicabut memerlukan bundel ekspor baru untuk tersambung kembali.
7. Pastikan pengganti berstatus `Ready`, jumlah VM tamu dan container sesuai harapan, replika PaaS berjalan pada spoke berbeda, dan endpoint kampus berfungsi. Catat waktu pemulihan dan URL akhir.

## 6. Menguji panduan operasional

- **Simulasi scale-down.** Pada tenant uji sementara, buat dua host dan jalankan workload di salah satunya. Tunggu masa idle dan cek bahwa job `host-delete` berjalan otomatis untuk host kosong. VM host kosong harus hilang dan URL workload harus tetap berfungsi. Tambahkan volume Docker pada host uji kosong lain dan cek bahwa job menolak menghapusnya.
- **Simulasi penggabungan kembali.** Buat VM tamu uji sementara pada spoke uji, lalu hentikan spoke dari PC tempatnya berjalan. Dari PC utama, tunggu status `NotReady`. Nyalakan spoke yang sama dan pastikan VM tamu serta endpoint semula kembali tersedia. Catat kondisi sebelum dan sesudah uji. Biarkan hub tetap berjalan.
- **Simulasi penggantian.** Gunakan data yang boleh dihapus pada spoke uji terpisah. Praktikkan pemulihan kehilangan permanen dengan spoke cadangan. Verifikasi aplikasi hasil deploy ulang dan data yang dipulihkan sebelum menonaktifkan sumber daya uji yang lama.
