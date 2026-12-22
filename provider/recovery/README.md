# Pemulihan otomatis saat spoke kehilangan hub (`failover.py`)

Panduan ini menjelaskan mekanisme pemulihan guest ketika laptop host (spoke) putus dari hub. Pemulihan aktif secara bawaan untuk setiap tenant sejak onboarding, termasuk tenant yang sudah ada. Pengawas memakai Cloud API, Container API, dan alat IaC dari `cloud2023/iac-lab` (`vdc.py`, Ansible, `controller.py` PaaS).

## 1. Masalahnya

Setiap guest bergantung pada hub dan pada spoke tempat disknya berada:

```
PC kampus ──▶ hub (campus port, gateway .1, DHCP, NAT, floating IP)
                 │  Geneve per tenant
                 ▼
             spoke hv102 (laptop) ──▶ guest web1  (disk qcow2 ada di laptop ini)
```

Jika laptop hv102 putus dari hub, guest di dalamnya ikut mati dari sisi pengguna, walaupun laptopnya masih menyala. Penyebabnya, jaringan tenant, gateway, dan campus port guest berada di hub. Jika laptopnya mati atau dibawa pergi, guest berhenti total dan disknya ikut pergi.

Kit tidak punya *shared storage*, sehingga *live migration* tidak bisa dilakukan. Pemulihan berarti **membangun ulang (rebuild)** guest di spoke lain dengan identitas yang sama, lalu memulihkan konfigurasi dan datanya. Polanya sama dengan *evacuate* di OpenStack tanpa shared storage, atau Kubernetes yang menjadwalkan ulang pod dari node yang mati. Proses ini butuh waktu. Karena itu yang dirancang adalah urutan yang aman, bukan perpindahan instan.

## 2. Mekanismenya

`failover.py watch` berjalan di laptop hub dan membaca daftar node dari Cloud API setiap `interval_seconds` (bawaan 15 detik).

| Tahap | Yang terjadi | Alasan |
|---|---|---|
| **1. Deteksi** | Hub menandai spoke `NotReady` setelah 3 heartbeat hilang (±30 detik, `POLL=10`). `failover.py` mencatat waktunya di `state/nodes.json`. | Waktu tetap tersimpan walaupun `failover.py` di-restart. |
| **2. Masa tunggu** | Selama `grace_seconds` (bawaan 300 detik) tidak ada yang diubah. Jika spoke kembali, guest aslinya hidup lagi beserta disknya. | Wi-Fi putus sebentar atau laptop reboot jauh lebih sering terjadi daripada laptop hilang. Rebuild terlalu cepat justru membuang data. |
| **3. Pengaman** | Jika lebih dari `max_down_fraction` (bawaan 50%) spoke putus bersamaan, evakuasi ditahan. | Kondisi itu lebih mungkin masalah di hub atau underlay. Rebuild massal di sana hanya memperparah keadaan. |
| **4. Catat insiden** | Semua guest di spoke itu dicatat di `state/incidents/<ID>/incident.json`: tenant, flavor, image, alamat IP, campus port, floating IP, dan container di container host. | Ini *desired state* saat kejadian sekaligus bukti RTO untuk laporan. |
| **5. Rebuild** | Pengawas memakai identitas pemilik guest dari Cloud API dan meminta token pemulihan untuk tenant tersebut. | VM dan container biasa memakai kebijakan `rebuild` secara bawaan. |
| **6. Fencing** | Saat spoke lama tersambung lagi, salinan basi dari guest yang sudah di-rebuild dihentikan (`hubctl exec NODE virsh destroy NAMA`). Disknya tetap disimpan. | Guest lama dan guest baru punya nama dan alamat yang sama. Keduanya tidak boleh hidup bersamaan. |

Token berlaku satu jam dan memberi akses consumer di satu tenant. Hanya akun provider yang bisa memintanya, dan Cloud API mencatat penerbitannya di audit log. `recovery.yaml` cukup memuat perubahan kebijakan atau perintah tambahan per tenant.

| Kunci | Nilai | Yang dilakukan |
|---|---|---|
| `vms` | `rebuild` (bawaan) | Provider melepas registrasi VM yang hilang (`DELETE /provider/vms/NAMA`), lalu `failover.py` menulis manifest IaC (`state/incidents/<ID>/<tenant>.yaml`) berisi nama, flavor, image, alamat IP, campus port, dan floating IP yang sama. Manifest diterapkan dengan `vdc.py apply` memakai token pemulihan tenant. |
| | `manifest` | Registrasi dilepas dengan cara yang sama, lalu `vdc.py apply` menerapkan `tenant.yaml` milik tenant sendiri. |
| | `wait` | Guest tetap terdaftar sambil menunggu spoke kembali dan dicatat di insiden. |
| `containers` | `rebuild` (bawaan) | CaaS melepas registrasi container host yang hilang beserta containernya, lalu membuat host baru di spoke yang sehat saat container biasa dijalankan ulang. PaaS terkelola dipulihkan otomatis dari inventaris tenant, tanpa `after:`. Host Compose dan format PaaS tidak dikenal tetap ditahan; PostgreSQL memerlukan backup yang valid. |
| | `wait` | Container host tetap terdaftar. |
| `after` | daftar perintah | Dijalankan dari root repo setelah rebuild dengan akses tenant melalui `VDC_TOKEN`. Contohnya Ansible dan restore data VM biasa. Tidak diperlukan untuk PaaS terkelola. |

Scheduler hub hanya menempatkan guest di node `Ready`, jadi guest baru otomatis jatuh di spoke yang sehat.

### Yang kembali sama dan yang tidak

| Bagian | Setelah rebuild |
|---|---|
| Nama VM, flavor, image | sama |
| Alamat IP privat | sama (diminta lewat `ip:` saat create) |
| Campus port VM | sama jika port belum dipakai orang lain. Jika sudah, diambil port bebas berikutnya dan dicatat dengan tanda `!` di insiden. |
| Floating IP | sama (tetap dipesan tenant, ditempel lagi) |
| Campus SSH port (`ssh -p PORT`) | bisa berubah: dipilih ulang oleh hub. Lihat `vdc.py show`. |
| **Isi disk** | **tidak ikut**. Disk lama ada di laptop yang hilang. Data dipulihkan dari backup di `after:`. |
| Container biasa | jalan lagi dengan spec yang sama, campus port baru |
| Aplikasi PaaS | Replika dan router dipulihkan melalui PaaS controller; replika yang selamat dipertahankan jika sehat. Jika router hilang, URL aplikasi dapat berubah ke campus port baru. |
| PostgreSQL PaaS | Dump terakhir yang valid dipulihkan; koneksi database aplikasi (DATABASE_URL) diperbarui. Tanpa dump, host database tidak dilepas. |
| Stack (Compose) | host tetap terdaftar untuk pemulihan dan deploy ulang secara manual |

### Waktu pemulihan (RTO) dan data (RPO)

- **RTO** ≈ 30 detik deteksi + `grace_seconds` + waktu rebuild. Rebuild VM Alpine biasanya 1–3 menit. Container host baru bisa lebih lama karena VM `lab-container` harus boot dan Docker siap. `incident.json` mencatat `recovery_seconds`, dihitung dari spoke putus sampai pemulihan selesai.
- **RPO** = umur backup terakhir. Data yang ditulis setelah backup terakhir hilang bersama laptopnya, kecuali laptop kembali (lihat bagian 7).

## 3. Persiapan (sekali, di laptop hub, dari root repo)

1. **Siapkan environment Python iac-lab** (sama seperti contoh iac-lab yang lain):

   ```bash
   python3 -m venv cloud2023/iac-lab/.venv
   cloud2023/iac-lab/.venv/bin/pip install -r cloud2023/iac-lab/requirements.txt
   ```

2. **Siapkan kapasitas cadangan.** Rebuild hanya berhasil jika spoke yang tersisa punya RAM, vCPU, dan disk cukup untuk guest dari spoke yang hilang (N+1). Cek dengan `sudo ./cloud2023/vdc-cluster/cluster.sh hubctl nodes`.

3. **Perbarui Cloud API di hub** jika layanan sudah berjalan saat kode ini diperbarui.

   ```bash
   sudo ./cloud2023/vdc-cluster/cluster.sh cloud restart
   ```

4. **Buat `recovery.yaml`** dari contoh.

   ```bash
   cp provider/recovery/recovery.example.yaml provider/recovery/recovery.yaml
   ```

   Isi `portal:` dengan URL portal yang menjalankan add-on containers. Tanpa Container API, `failover.py` tidak bisa membedakan container host dari VM biasa, jadi evakuasi ditunda dan dicoba lagi di putaran berikutnya.

   Biarkan `tenants: {}` untuk memakai kebijakan bawaan. Isi entri tenant hanya jika perlu mengubah kebijakan, memakai manifest sendiri, atau menambah perintah `after:`. Jika memperbarui konfigurasi lama, hapus entri `credentials:` agar pengawas memakai token pemulihan.

   `recovery.yaml` dan folder `state/` sudah ada di `.gitignore`, jadi tidak ikut ter-commit.

5. **Siapkan backup untuk guest yang punya data.** Contohnya `deploy/backup.sh` untuk PaaS storage, atau `mysqldump` terjadwal untuk contoh ex3. Restore VM dan database non-PaaS masukkan ke `after:`. PostgreSQL PaaS memiliki backup otomatis saat watcher aktif.

## 4. Menjalankan

Semua perintah dijalankan dari root repo di laptop hub. Akun yang dipakai adalah akun **provider**:

```bash
export VDC_API=http://127.0.0.1:36100
export VDC_USER=admin
read -rsp 'Password provider: ' VDC_PASS; printf '\n'; export VDC_PASS
```

**Lihat keadaan dan rencana**, tanpa mengubah apa pun:

```bash
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py status
```

```
NODE       STATUS    GUESTS    DOWN  PLAN
hub        Ready     0            -
hv101      Ready     2            -
hv102      NotReady  3          95s  rebuild elsewhere in 205s
           - web1           tenant-a     10.199.20.30    vms: rebuild
           - ctr-a1         tenant-a     10.199.20.40    containers: rebuild
           - b1             tenant-b     10.199.30.10    vms: rebuild
```

**Latihan tanpa efek.** Jalankan satu putaran dry run dulu:

```bash
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch --once --dry-run
```

**Jalankan pengawas** di terminal tersendiri (atau `tmux`), dan biarkan aktif selama cluster dipakai. Fencing memanggil `cluster.sh hubctl` yang butuh root, jadi jalankan dengan `sudo`:

```bash
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch
```

Jika dijalankan tanpa `sudo`, `failover.py` mencoba `sudo -n`. Kalau gagal, fencing dicatat `failed` dan bisa diulang dengan perintah manual di bawah.

**Evakuasi manual** tanpa masa tunggu, misalnya kalau sudah pasti laptopnya tidak akan kembali:

```bash
cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py evacuate hv102      # menampilkan daftar dan minta konfirmasi
```

**Fencing manual**, kalau spoke lama kembali saat pengawas tidak berjalan:

```bash
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py fence hv102
```

Log ada di `provider/recovery/state/failover.log`. Detail setiap insiden ada di `provider/recovery/state/incidents/<ID>/incident.json`.

## 5. Manifest IaC: field baru di `vdc.py`

Supaya VM yang di-rebuild kembali dengan cara akses yang sama, `vdc.py` sekarang menerima tiga field tambahan per VM:

```yaml
vms:
  - name: web1
    flavor: lab-micro
    image: alpine-322
    ip: 10.199.20.30                       # alamat tetap
    ports: [{port: 80, campus_port: 47010}]  # campus port tetap (protocol: tcp bawaan)
    floating_ip: 10.21.0.40                # floating IP yang sudah dipesan tenant
```

- `plan` menampilkan `+ port` dan `+ fip` jika campus port atau floating IP yang dideklarasikan belum ada. `apply` membuatnya setelah VM selesai dibuat.
- VM yang node-nya `unreachable` tidak disentuh oleh `vdc.py`. Plan menampilkan `(node unreachable, left alone: ...)`. Keputusan melepas registrasi diambil `failover.py` setelah masa tunggu, bukan setiap kali `vdc.py` dijalankan.
- File tanpa field baru tetap bekerja seperti sebelumnya.

## 6. Uji (rehearsal) di cluster

Lakukan di tenant uji dengan data yang boleh hilang, dan catat hasilnya di team log.

1. Buat dua spoke `Ready` di dua laptop berbeda. Di tenant uji, buat `web1` lewat manifest yang memakai `ip:` dan `ports:`, lalu jalankan Ansible ex2. Cek `curl http://<ip_hub>:47010/` dari PC kampus.
2. Tambahkan `after:` berisi pembuatan inventory dan playbook ex2 untuk tenant uji. Jalankan `failover.py watch` dengan `grace_seconds: 60` supaya latihannya cepat.
3. **Putuskan laptop yang menampung `web1`**: cabut Wi-Fi atau WireGuard-nya, atau dari laptop pemiliknya `sudo ./cloud2023/vdc-cluster/cluster.sh stop hv102`. Catat jamnya.
4. Amati log: `NotReady` → menunggu 60 detik → `declared lost` → `release lost registration web1` → `vdc.py apply` → `after` → `done, N s after the spoke went down`.
5. Verifikasi: `hubctl vms` menunjukkan `web1` di spoke lain dengan alamat yang sama, dan `curl` ke campus port yang sama berhasil. Catat `recovery_seconds` dari `incident.json` sebagai RTO.
6. **Sambungkan laptop lama lagi**, atau jalankan `sudo ./cloud2023/vdc-cluster/cluster.sh start hv102`. Dalam satu putaran, log harus menunjukkan `fenced stale web1 on hv102: ok`. Cek `hubctl exec hv102 virsh list --all`: `web1` lama berstatus `shut off`, dan `curl` tetap dilayani VM baru.
7. **Ulangi dengan putus singkat** (sambungkan lagi sebelum 60 detik). Log harus berisi `Ready again after Ns` tanpa rebuild, dan `web1` asli tetap berjalan dengan datanya.

Uji perangkat lunaknya tanpa cluster (API palsu):

```bash
cloud2023/iac-lab/.venv/bin/python -m unittest provider/recovery/test_failover.py
```

## 7. Setelah insiden

- **Laptop kembali dan datanya dibutuhkan.** Disk VM lama masih ada di spoke itu dalam keadaan `shut off`. Salin data yang diperlukan dari disk itu (misalnya lewat `hubctl vm console` setelah `virsh start` dengan jaringan dilepas), lalu buang salinan basinya:
  `sudo ./cloud2023/vdc-cluster/cluster.sh hubctl exec hv102 virsh undefine web1 --remove-all-storage`
- **Laptop tidak kembali.** Ikuti [runbook pemulihan laptop](../runbooks/recover-laptop.md#laptop-atau-disknya-hilang-permanen): tambah spoke pengganti, cabut peer WireGuard laptop yang hilang, lalu `hubctl node del hv102` setelah tidak ada guest yang terdaftar.
- Guest dengan kebijakan `wait` tetap terdaftar di spoke asal. Pulihkan guest tersebut dengan runbook.

## 8. Batasan

- **Disk tidak ikut.** Tanpa shared storage, RPO sama dengan umur backup terakhir. Backup PostgreSQL PaaS bukan backup volume Docker umum.
- **Jendela tabrakan saat spoke kembali.** Spoke yang hanya putus jaringan tetap menjalankan salinan lama dengan nama dan IP yang sama dengan VM baru. Saat tersambung lagi, trafik dapat kembali sebelum heartbeat hub melaporkan `Ready`. Pengawas melakukan fencing pada putaran berikutnya setelah `Ready`: nonaktifkan autostart pada spoke lama, hentikan domain, dan verifikasi domain tidak lagi aktif. Jika SSH/virsh gagal, fencing belum selesai dan akan diulang. Fencing ini bukan isolasi jaringan sebelum reconnect; durasi tabrakan tidak dijamin satu `interval_seconds`. Jika terjadi `REMOTE HOST IDENTIFICATION HAS CHANGED`, jangan lewati verifikasi SSH atau langsung hapus `known_hosts`: selesaikan fencing, periksa penempatan VM di hub, dan verifikasi key melalui konsol VM pengganti. Jika laptop sempat mati, salinan lama tidak di-autostart oleh agent karena hub tidak lagi mendaftarkannya.
- **Sumber daya yang dibuat di luar manifest** (misalnya extra IP atau port ke alamat yang bukan milik VM) tidak dibuat ulang otomatis. Masukkan ke `after:`.
- **Pengawas berjalan di laptop hub.** Jika laptop hub yang mati, tidak ada yang bisa dipulihkan, karena hub sendiri adalah titik tunggal (*single point of failure*) di kit ini.


## 9. Recovery otomatis PaaS (tenant hafiz/rifqy dan tenant baru)

Tidak perlu membuat manifest aplikasi atau memasukkan password setiap tenant ke
`recovery.yaml`. Biarkan `tenants: {}`. Recovery menggunakan token tenant sementara
yang diterbitkan Cloud API dan registry CaaS sebagai sumber spesifikasi.

1. Deteksi spoke NotReady dan tunggu grace period. Simpan inventaris guest.
2. Identifikasi router `paas-APP-router`, replika `paas-APP-rNN-REVISION`, dan storage
   `paasdb-NAME`. Ambil spesifikasi image, port, environment dan jumlah replika, termasuk
   replika yang masih sehat di spoke lain. Jika router masih dapat diakses, gunakan daftar
   backend aktifnya. Jika router hilang, registry harus berisi satu revisi yang konsisten.
3. Validasi backup database sebelum melepas host yang mengandung storage. Lepas registrasi
   yang hilang, bukan guest yang sudah ditempatkan kembali pada spoke sehat.
4. Pulihkan PostgreSQL terlebih dahulu dari dump terakhir. Buat router jika hilang,
   buat replika yang hilang pada host fisik yang berbeda, perbarui DATABASE_URL jika
   database pindah, dan muat ulang Nginx. Verifikasi HTTP tiap replika.
5. Simpan checkpoint di incident.json. Status `pending` berarti belum selesai dan akan
   dicoba lagi dari snapshot yang sama. `held/partial` berarti ada guest yang sengaja
   tidak dipulihkan; hanya `done` berarti semua pekerjaan yang dipilih selesai.
   Jika spoke asli kembali sebelum registrasi dilepas, pembatalan lebih aman daripada
   menghapus guest yang sudah kembali. Pada insiden parsial, guest asli yang sudah
   kembali tidak dilepas otomatis.

### Backup PostgreSQL

`backup_interval_seconds: 300` adalah default (0 menonaktifkan pengambilan backup baru).
Pada putaran sehat pertama, watcher mengambil dump dari setiap storage PostgreSQL
PaaS; kemudian mengulangnya berkala. Backup disimpan di `state/backups/` pada hub,
dengan permission 0600, fingerprint konfigurasi, waktu backup dan checksum SHA-256.
Dump dibatasi 8 MiB untuk jalur exec CaaS lab; backup yang gagal atau terlalu
besar tidak menimpa backup sebelumnya. Salinan dump yang dipilih disimpan bersama
insiden sehingga retry memakai data yang sama.

**Sebelum melepas spoke untuk menguji database**, tunggu log
`database backup paasdb-NAME: ok`. Tanpa backup yang valid watcher tidak akan
menginisialisasi PostgreSQL kosong atau menghapus registrasi host database.
Jika dump gagal karena ukuran/waktu, gunakan strategi backup eksternal yang sesuai.
RPO aktual adalah usia dump terakhir yang berhasil, bukan jaminan tepat 300 detik.
Backup berisi data dan konfigurasi sensitif; jangan commit atau membagikan state.
Backup ini tersimpan di hub, bukan di lokasi off-site.

### Uji dengan data nonproduksi

Dari root repository, setelah Cloud API dan portal/CaaS aktif:

```bash
sudo --preserve-env=VDC_API,VDC_USER,VDC_PASS \
  cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py watch
```

Pastikan semua spoke Ready dan backup database berhasil sebelum memutus satu spoke.
Lihat log `recover PaaS app APP: ok`, `restore database NAME: ok` jika relevan,
dan `incident ... done`. Pastikan API publik/portal menampilkan router yang baru
(jika router hilang, campus port dapat berubah), hitung replika dan cek data.
Sambungkan spoke lama lagi dan pastikan fencing berhasil. Jangan jalankan dua
watcher atau lakukan deploy/scale manual bersamaan dengan recovery; koordinasi
mutasi lintas proses dengan PaaS server belum merupakan transaksi atomik.

Tes tanpa membuka socket lokal:

```bash
cloud2023/iac-lab/.venv/bin/python -m unittest discover -s provider/recovery -p test_paas_recovery.py -v
```
