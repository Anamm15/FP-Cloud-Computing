# Node runbook — tambah laptop, lepas laptop, recovery

Pemilik: Alif (R1 — DC Operations). Berdasarkan `vdc-cluster/README.md`,
`README-remote-autostart.md`, dan `README-scheduler.md` dari kit `rm77/cloud2023`.
Rencana host ID ada di [host-id-address-plan.md](host-id-address-plan.md).

Semua perintah dijalankan dari folder kit (`~/cloud2023/vdc-cluster` di `<laptop-1>`), dengan `sudo`.
**Setiap perintah yang mengubah cluster dicatat** di [team-log.md](team-log.md):
`tanggal | nama | perintah | alasan`.

Istilah:
- **main PC** = `<laptop-1>` = `<hub>`, host ID 1, tempat VM hub.
- **worker** = laptop lain (host ID 2–5) yang hanya menjalankan spoke.
- **spoke** = VM hypervisor (`hv<n>NN`). Laptop worker sendiri **bukan** node; spoke-nya yang jadi node.

---

## 0. Cek kesehatan rutin (sebelum dan sesudah tiap prosedur)

| Di mana | Perintah | Yang diharapkan |
|---|---|---|
| main PC | `sudo ./cluster.sh list` | hub dan spoke lokal `running`, semua node `Ready` |
| main PC | `sudo ./cluster.sh hubctl nodes` | semua spoke `Ready` |
| main PC | `sudo ./cluster.sh hubctl vms` | guest dan node tempatnya berjalan |
| main PC | `sudo ./cluster.sh host remote list` | (cara B) handshake tiap laptop < 2 menit |
| worker | `sudo ./cluster.sh host show` | uplink/handshake benar |
| worker | `sudo ./cluster.sh mtu-check` | frame 1600 byte sampai ke hub |

Spoke yang melewatkan 3 poll (±30 detik, `POLL=10`) tampil `NotReady`. Diuji 2026-12-14: 22–26 detik
setelah spoke mati (lihat `evidence/phase1/runbook-test.md`).

> **Penting saat membuat/memindah guest:** hub sendiri juga menerima guest (`HUB_SCHEDULABLE=yes`).
> Tanpa nama node, `hubctl vm add` bisa menaruh guest **di hub** (terjadi saat uji skenario 2).
> Saat memindah guest, **sebutkan spoke tujuan**: `hubctl vm add <tenant> <guest> hv<m>NN --image ...`,
> pilih spoke `Ready` dengan RAM bebas terbanyak dari `hubctl nodes`. Cek pilihan hub dengan
> `hubctl vm placement <guest>`.

---

## 1. Menambah laptop (worker baru, host ID *n*)

Anggota yang punya laptop mengikuti [join-guide-teman.md](join-guide-teman.md). Bagian R1 di main PC:

1. **Tentukan host ID dan cara sambung** (A kabel / B WireGuard) sesuai
   [host-id-address-plan.md](host-id-address-plan.md). Host ID tidak boleh dipakai dua laptop.
2. **Pastikan cluster sehat**: `list`, `hubctl nodes` (bagian 0).
3. **Buat bundle** untuk laptop itu:
   - Cara A (kabel/switch):
     ```bash
     sudo ./cluster.sh host export vdc-host-pc<n>.tar
     ```
     Main PC sendiri harus sudah `host init 1 <NIC>` dengan NIC uplink ke switch yang sama.
   - Cara B (WireGuard):
     ```bash
     sudo ./cluster.sh host export vdc-host-pc<n>.tar --remote <n>
     ```
     Ini membuat kunci WireGuard khusus laptop *n* dan mendaftarkannya sebagai peer. Perintah
     ini mencetak baris `host init` yang harus dijalankan di laptop itu.
4. **Serahkan bundle secara privat** (flashdisk, atau `scp` langsung ke laptop itu).
   Bundle berisi **join token dan SSH key lab**. Jangan kirim lewat grup chat, jangan masukkan
   ke git, dan jangan kirim ke laptop di luar tim.
5. Catat di team log: `host export ... (--remote <n>)` dan alasannya.
6. Setelah anggota menjalankan join guide, **verifikasi dari main PC**:
   ```bash
   sudo ./cluster.sh hubctl nodes            # hv<n>01, hv<n>02 Ready
   sudo ./cluster.sh host remote list        # (cara B) PC <n> dengan handshake baru
   sudo ./cluster.sh hubctl tenants          # tiap tenant punya tunnel ke spoke baru
   ```
   Tenant yang sudah ada otomatis menjangkau spoke baru; tidak ada yang perlu diubah di hub.

---

## 2. Melepas laptop secara terencana (misalnya laptop dibawa pulang)

Kit **tidak punya live migration**: guest di spoke yang dilepas harus dihapus (dan dibuat ulang
di tempat lain jika masih perlu). Data di disk guest itu ikut hilang.

1. **Lihat guest di spoke laptop itu**:
   ```bash
   sudo ./cluster.sh hubctl vms              # kolom node: hv<n>01, hv<n>02
   ```
2. **Kosongkan spoke**: beri tahu pemilik tenant, lalu untuk tiap guest di spoke itu:
   ```bash
   sudo ./cluster.sh hubctl vm del <guest>
   sudo ./cluster.sh hubctl vm add <tenant> <guest> hv<m>NN --image <image>   # opsional: buat ulang di spoke lain (sebut node-nya)
   ```
3. **Hapus spoke** (dijalankan **di laptop worker itu**, karena `rm` menghapus disk lokal):
   ```bash
   sudo ./cluster.sh stop hv<n>01            # opsional; rm juga mematikan VM yang masih jalan
   sudo ./cluster.sh rm hv<n>01              # keluar dari hub + hapus disk; ditolak jika masih ada guest
   sudo ./cluster.sh rm hv<n>02
   sudo ./cluster.sh autostart off           # kalau sebelumnya autostart on
   sudo ./cluster.sh net-down                # bongkar br-under, WireGuard, aturan iptables
   ```
   `rm` menolak spoke yang masih punya guest (`error: hv<n>01 still runs 1 guest(s)`), jadi langkah 2
   wajib selesai dulu. Setelah `rm`, tunnel tenant ke spoke itu (`g<VNI>-hv<n>01`) ikut hilang.
4. **Di main PC** (khusus cara B), cabut kunci WireGuard laptop itu:
   ```bash
   sudo ./cluster.sh host remote del <n>
   ```
5. Verifikasi: `hubctl nodes` tidak lagi menampilkan `hv<n>NN`. Catat semua di team log.

**Lepas sementara** (laptop dimatikan, akan kembali): cukup di laptop worker
`sudo ./cluster.sh shutdown` (mematikan spoke dengan rapi tanpa menghapus tanda "start").
Guest di spoke itu mati; saat laptop kembali, `boot` (atau `autostart on`) menyalakan spoke dan
guest-nya lagi. Bedanya dengan `stop all`: setelah `stop all`, tidak ada yang menyala saat `boot`.

---

## 3. Recovery: laptop worker hilang tiba-tiba

"Hilang" = mati baterai, keluar jangkauan Wi-Fi, kabel tercabut, dibawa pergi, atau dicuri.

### 3a. Gejala

- `hubctl nodes`: `hv<n>NN` → `NotReady` setelah ±30 detik.
- `hubctl vms`: guest di node itu berstatus `unknown` dan tidak bisa di-ping.
- (cara B) `host remote list`: handshake PC *n* lebih dari ±2 menit yang lalu, atau `never`.
- Guest di spoke lain **tidak terganggu**; hub tidak menaruh guest baru di node `NotReady`.
  Diuji 2026-12-14: selama hv102 mati, ping ke guest di hv101 dan hv103 tetap 0% loss.

### 3b. Laptop akan kembali (sementara)

1. Tunggu, atau hubungi pemiliknya. Jangan hapus apa pun dulu.
2. Saat laptop kembali: di laptop itu `sudo ./cluster.sh boot` (otomatis jika `autostart on`).
   Spoke bergabung lagi dengan **nama lamanya** (diuji: `Ready` ±5 detik setelah `start`), lalu
   guest-nya menyala sendiri.
3. Jika alamat `<hub>` berubah (cara B), di laptop worker:
   `sudo ./cluster.sh host init <n> --wg <hub-baru>` lalu `sudo ./cluster.sh net-up`.
4. Cek: `hubctl nodes` Ready lagi, `host show` menampilkan handshake baru.
5. **Bersihkan sisa guest** jika selama laptop hilang guest-nya sudah dihapus/dibuat ulang di tempat
   lain (3c langkah 2). `vm del` pada node yang `NotReady` hanya menghapus guest dari daftar hub
   (`warning: hv<n>NN unreachable, removing from registry`); domain dan disk lama **tetap ada** di
   spoke itu dalam keadaan `shut off`. Hapus supaya tidak dinyalakan lagi (bentrok IP) dan tidak
   memakan disk:
   ```bash
   sudo ./cluster.sh ssh hv<n>NN 'virsh list --all'
   sudo ./cluster.sh ssh hv<n>NN 'virsh undefine <guest>; rm -f /var/lib/libvirt/images/<guest>.qcow2 /var/lib/libvirt/images/<guest>-seed.iso'
   ```
   Pastikan dulu `<guest>` itu sudah tidak terdaftar di node tersebut menurut `hubctl vms`.

### 3c. Laptop tidak kembali (rusak/hilang/dicuri)

1. **Cabut akses dulu** (cara B): `sudo ./cluster.sh host remote del <n>`. Kunci WireGuard
   laptop itu langsung tidak berlaku, walau bundle-nya masih ada di tangan orang lain.
2. **Hapus guest yang terjebak** di spoke itu: `hubctl vm del <guest>`; disk guest tersimpan
   di laptop yang hilang, jadi datanya tidak bisa diselamatkan. `vm del` tetap berhasil walau
   node-nya `NotReady`. Buat ulang guest jika perlu **dengan menyebut spoke tujuan**
   (`hubctl vm add <tenant> <guest> hv<m>NN --image ...`); tanpa nama node, hub bisa
   menaruhnya di hub sendiri. Alamat IP dan port SSH guest biasanya didapat kembali.
3. **Hapus spoke dari daftar hub**:
   ```bash
   sudo ./cluster.sh hubctl node del hv<n>01
   sudo ./cluster.sh hubctl node del hv<n>02
   ```
4. **Jika laptop dicuri**: bundle di dalamnya memuat **join token dan SSH key lab**. Orang lain
   yang tersambung ke underlay (switch lab, cara A) bisa mencoba join dengan token itu. Kit tidak
   punya perintah ganti token; mengganti token berarti `init` ulang dan **rebuild semua image**
   (token lama tertanam di image). Ini keputusan tim dan dosen: catat kejadiannya dan diskusikan.
5. Kembalikan kapasitas: tambah spoke di laptop lain (`spoke add 1`) jika RAM cukup.
6. Catat semuanya di team log, termasuk guest yang hilang.

---

## 4. Recovery: main PC (`<laptop-1>`, hub) bermasalah

Hub adalah *control plane*. Jika hub mati:
- Spoke tetap menyimpan tunnel-nya; guest di **spoke yang sama** masih bisa saling bicara.
- Tidak bisa membuat/menghapus guest, spoke baru tidak bisa join, cloud API tidak menjawab (502).

### 4a. Laptop reboot / mati sebentar

```bash
cd ~/cloud2023/vdc-cluster
sudo ./cluster.sh boot          # br-under, hub, spoke lokal, edge, cloud API (jika sebelumnya jalan)
sudo ./cluster.sh list
sudo ./cluster.sh hubctl nodes
sudo ./cluster.sh hubctl vms     # guest yang tidak sengaja "shut off" -> hubctl vm start <guest>
```

Diuji 2026-12-14: setelah `boot`, guest `t1` tetap `shut off` walau spoke-nya sudah `Ready`
(penyebab belum pasti; dugaan: laptop sebelumnya dimatikan tanpa `shutdown`). `hubctl vm start t1`
menyalakannya lagi. Selalu cek `hubctl vms` setelah `boot`.

Agar ini otomatis: `sudo ./cluster.sh autostart on` (sekali). Sebelum mematikan laptop dengan sengaja:
`sudo ./cluster.sh shutdown`.

Spoke di laptop worker menunggu dan join lagi sendiri begitu hub menjawab; urutan nyala laptop
tidak penting.

### 4b. Laptop hub rusak/hilang

README menyatakan semua buatan kit ada di dalam foldernya (`state/`, `images/`, `logs/`,
`host.conf`), jadi folder itu bisa disalin. Karena itu:

- **Sebelum** ada masalah, backup folder `~/cloud2023/vdc-cluster/state/` secara berkala ke
  media privat yang terenkripsi. **Jangan** ke repo git: isinya SSH key, join token, kunci
  WireGuard, dan database cloud API. Tanpa `state/`, image harus di-build ulang dan semua spoke
  harus join ulang.
- Prosedur pindah hub ke laptop lain (**belum diuji, uji dulu sebelum demo**): salin seluruh
  folder `vdc-cluster` (dengan `state/` dan `images/`) ke laptop pengganti, `host init 1 ...`,
  lalu `boot`. Worker cara B perlu `host init <n> --wg <hub-baru>` + `net-up`.

---

## 4c. Hub fallback

**Rencana utama:** hub (host ID 1, main PC) berjalan di **PC lab** (`<lab-pc>`), karena PC lab
selalu menyala, tidak dibawa pulang, dan tersambung ke switch lab.

**Cadangan:** jika PC lab gagal (tidak bisa dipakai, tidak punya nested KVM, akses `sudo`
ditolak, port/switch lab tidak tersedia, atau mati saat demo), **laptop Alif (`<laptop-1>`)
menjadi hub**. Laptop ini sudah terbukti menjalankan hub + 3 spoke (lihat
`evidence/phase1/cluster-status.md`).

| Situasi | Tindakan |
|---|---|
| PC lab siap | `host init 1 ...` di `<lab-pc>`, hub di sana; `<laptop-1>` jadi worker (host ID lain sesuai [host-id-address-plan.md](host-id-address-plan.md)) |
| PC lab gagal sebelum cluster jalan | `<laptop-1>` tetap host ID 1 (kondisi sekarang); `<hub>` = `<laptop-1>` |
| PC lab gagal setelah cluster jalan | ikuti bagian 4b: salin folder `vdc-cluster` (dengan `state/` dan `images/`) dari backup ke `<laptop-1>`, `host init 1 ...`, `boot`; worker cara B menjalankan `host init <n> --wg <hub-baru>` + `net-up` |

### Langkah konkret: memindahkan hub ke laptop Alif di hari H

Laptop Alif sudah punya cluster latihan lengkap di `~/cloud2023/vdc-cluster` (`state/` berisi
token + SSH key, `images/hub.qcow2` + `spoke.qcow2` sudah di-build). Jadi pindah hub **tidak perlu
`init` dan `build`**, cukup ganti uplink ke switch lab. **Jangan jalankan `init`**: itu membuat SSH
key baru sehingga semua image harus di-build ulang.

**Kapan memutuskan pindah:** PC lab tidak punya nested KVM / `/dev/kvm`, tidak ada akses `sudo`,
tidak ada NIC kedua untuk switch, atau langkah H1–H7 di
[lab-session-checklist.md](lab-session-checklist.md) macet lebih dari **30 menit**. Alif memutuskan,
diumumkan ke tim, dicatat di team log.

**H-1 (sehari sebelum sesi lab)** di `<laptop-1>`:
```bash
cd ~/cloud2023/vdc-cluster
sudo ./cluster.sh boot && sudo ./cluster.sh list     # hub + spoke Ready: cadangan siap
sudo ./cluster.sh hubctl vms                          # guest uji running
sudo ./cluster.sh shutdown                            # matikan rapi; tanda "start" tetap ada
```
Bawa charger dan 1 kabel LAN khusus untuk laptop ini.

**Hari H, PC lab gagal sebelum ada laptop anggota yang join** (target ±15 menit):

| # | Di mana | Perintah / tindakan | Cek |
|---|---|---|---|
| F1 | `<laptop-1>` | Colok kabel LAN laptop (port bawaan T14: `enp0s31f6`) ke switch lab; IPv4 kabel itu *Disabled*. Wi-Fi tetap untuk internet/jaringan kampus | `ip -br addr`: `enp0s31f6` tanpa IPv4 |
| F2 | `<laptop-1>` | `sudo ./cluster.sh shutdown` (kalau cluster latihan sedang jalan) | `list`: semua `stopped` |
| F3 | `<laptop-1>` | `sudo ./cluster.sh host init 1 enp0s31f6` | `host show`: host 1, uplink `enp0s31f6` |
| F4 | `<laptop-1>` | `sudo ./cluster.sh boot` | `list`: hub + hv101–hv103 `Ready` |
| F5 | `<laptop-1>` | (opsional) kurangi spoke lokal agar RAM laptop lega: kosongkan dulu guest-nya, lalu `rm hv103` | `free -h` available ≥ 4 GB |
| F6 | `<laptop-1>` | `sudo ./cluster.sh host export vdc-host-bundle.tar` → flashdisk | bundle ±142 MB |
| F7 | laptop anggota | langkah L1–L9 di [lab-session-checklist.md](lab-session-checklist.md) dengan bundle **dari laptop Alif** | `hubctl nodes` di `<laptop-1>`: `hv<N>NN` Ready |
| F8 | `<laptop-1>` | `hubctl nodes`, `hubctl tenants`, uji guest di spoke anggota; catat F1–F7 di team log | — |

**Hari H, PC lab gagal setelah anggota sudah join ke hub PC lab:** spoke anggota memakai token
hub PC lab dan akan ditolak hub baru (`bad-token`). Selain F1–F6 di atas, di **tiap laptop anggota**:
```bash
cd ~/vdc-cluster
sudo ./cluster.sh stop all                 # matikan spoke lama (hub lama tidak terjangkau)
sudo ./cluster.sh rm hv<N>01               # hapus clone lama (ulangi untuk tiap spoke)
sudo ./cluster.sh net-down
cd ~ && mv ~/vdc-cluster ~/vdc-cluster-pclab   # simpan, jangan dicampur dengan bundle baru
```
lalu ulangi L4–L9 dengan bundle dari laptop Alif. Guest yang sudah dibuat di hub PC lab hilang
dan dibuat ulang di hub baru (`hubctl vm add ... hv<m>NN`). Jika `state/` PC lab masih bisa
disalin, pakai baris ketiga tabel di atas (salin folder `vdc-cluster` PC lab ke `<laptop-1>`)
supaya spoke anggota tidak perlu join ulang.

Catatan uji: `host init` hanya menulis ulang `host.conf` (dicek di kode `cluster.sh`, aman untuk
cluster yang sudah ada); NIC baru dipasang ke `br-under` saat `net-up`/`boot`. F3–F4 dengan kabel ke
switch lab dan `rm` saat hub tidak terjangkau **belum diuji**: uji di sesi lab sebelum demo. Jangan
uji F1–F4 dengan kabel ke LAN kampus (underlay akan ikut ke jaringan kampus).

Syarat agar cadangan bisa dipakai cepat:
- Backup `state/` dari hub aktif disimpan berkala di media privat terenkripsi (bukan git).
- `<laptop-1>` disiapkan dengan RAM cukup (hub 2 GB + spoke) dan `HandleLidSwitch=ignore`.
- Uji perpindahan hub minimal sekali sebelum demo, dan catat hasilnya di team log.

Setiap keputusan pindah hub dicatat di [team-log.md](team-log.md) dan diberitahukan ke tim,
karena alamat `<hub>` yang dipakai worker ikut berubah.

---

## 5. Kapasitas (resource pooling)

- Hub menempatkan guest di node Ready dengan RAM bebas terbanyak (aturan bawaan). Kebijakan
  `spread` berjalan dalam mode `shadow` (hanya dicatat): `hubctl sched log`.
- Lihat RAM tiap node: `sudo ./cluster.sh list` (kolom `RAM FREE/TOTAL`).
- `no Ready node has N MB RAM free` → tambah spoke, pakai `--mem` lebih kecil, atau naikkan
  `SPOKE_MEM` (perubahan `cluster.conf` → keputusan tim + rebuild + catat di team log).
- `GUEST_HOST_RESERVE=512`: 512 MB tiap node tidak pernah dipakai guest.
