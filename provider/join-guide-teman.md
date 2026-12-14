# Join guide — menyiapkan laptopmu sebagai spoke

Untuk anggota tim selain pemegang hub. Disusun oleh Alif (R1) dari `vdc-cluster/README.md`
(*More than one PC*) dan `README-remote-autostart.md`.

Hasil akhirnya: laptopmu menjalankan 1–3 VM **spoke** (`hv<n>01`, …) yang otomatis join ke hub
di `<laptop-1>` (`<hub>`). Tenant bisa menaruh guest di spoke-mu, dan inilah wujud
*resource pooling*: RAM/CPU semua laptop jadi satu kolam.

> Aturan tim: jangan ubah `cluster.sh`, `hubctl`, atau cloud API. Jangan tulis IP asli di
> dokumen/chat tim (pakai `<hub>`, `<laptop-n>`). Catat setiap perubahan cluster di
> `team-log.md`: `tanggal | nama | perintah | alasan`.

## Yang perlu kamu siapkan

- Linux (disarankan Ubuntu 22.04/24.04), CPU Intel VT-x atau AMD-V, akses `sudo`.
- RAM: ±2 GB per spoke + sisa untuk laptopmu sendiri (8 GB → 1 spoke, 16 GB → 2 spoke).
- Disk kosong ≥ 15 GB.
- Host ID-mu dari Alif (lihat [host-id-address-plan.md](host-id-address-plan.md)): `<laptop-2>`
  = 2, `<laptop-3>` = 3, dst. **Jangan pakai host ID 1** (itu hub).

---

## Langkah 1 — Instal paket host

```bash
sudo apt update
sudo apt install -y qemu-system-x86 qemu-utils socat iproute2 tcpdump python3 python3-venv make gcc git curl
```

Packer **tidak wajib** di laptop worker, karena image spoke sudah ada di dalam bundle dari hub.
Untuk cara B (WireGuard), tambahkan:

```bash
sudo apt install -y wireguard-tools
```

> Kalau `apt`/`curl` ke situs tertentu macet dengan *connection reset* di Wi-Fi/hotspot yang
> IPv6-nya bermasalah, coba `sudo apt -o Acquire::ForceIPv4=true update` dan `curl -4`.

## Langkah 2 — Cek nested KVM

```bash
grep -c -E 'vmx|svm' /proc/cpuinfo                  # > 0: CPU mendukung virtualisasi
cat /sys/module/kvm_intel/parameters/nested         # Intel: harus Y
cat /sys/module/kvm_amd/parameters/nested           # AMD: harus 1 atau Y
ls -l /dev/kvm                                      # harus ada
```

Kalau nested **bukan** `Y`:

```bash
echo 'options kvm_intel nested=1' | sudo tee /etc/modprobe.d/kvm-nested.conf   # AMD: kvm_amd
sudo modprobe -r kvm_intel && sudo modprobe kvm_intel                          # atau reboot
cat /sys/module/kvm_intel/parameters/nested
```

Kalau `/dev/kvm` tidak ada, aktifkan **Intel Virtualization Technology / VT-x** (atau SVM) di BIOS.
Tanpa nested KVM, guest tenant berjalan sangat lambat.

## Langkah 3 — Supaya laptop tidak tidur

Settings → Power: matikan *Automatic Suspend* dan *Screen Blank*. Untuk tutup layar:

```bash
sudo mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\n' | \
  sudo tee /etc/systemd/logind.conf.d/50-fp-cloud-lid.conf
```

Aktif setelah reboot. Saat laptop tidur, spoke-mu akan `NotReady` dan guest di dalamnya mati.

## Langkah 4 — Pilih cara sambung, tentukan `UPLINK_NIC`

Sepakati dengan Alif; satu laptop hanya memakai **satu** cara.

**Cara A — kabel LAN ke switch lab (`UPLINK_NIC`)**

Port Ethernet laptopmu dicolok ke switch yang sama dengan `<laptop-1>`. Switch ini harus
terpisah dari LAN kampus dan meneruskan frame 1600 byte. Cari nama NIC-nya:

```bash
ip -br link            # contoh: enp0s31f6 (Ethernet), wlp0s20f3 (Wi-Fi)
ip -br addr            # NIC uplink TIDAK BOLEH punya alamat IPv4
```

Kalau NIC Ethernet mendapat IP otomatis dari NetworkManager, matikan IPv4-nya untuk koneksi itu
(Settings → Network → Wired → IPv4: *Disabled*). Ingat nama NIC ini sebagai `<NIC>`.

**Cara B — WireGuard lewat Wi-Fi (`--wg`)**

Tidak perlu kabel. Laptopmu harus bisa menjangkau `<hub>` di **UDP 45820**. Wi-Fi kampus kadang
memblokir koneksi antar-klien; kalau `HANDSHAKE never`, coba hotspot yang sama.

## Langkah 5 — Terima bundle dari Alif

Kirim ke Alif: host ID-mu, cara A/B, dan output `free -h`. Alif membuat bundle di hub:

- cara A: `host export vdc-host-pc<n>.tar`
- cara B: `host export vdc-host-pc<n>.tar --remote <n>`

Bundle berisi kit, image spoke, **join token, dan SSH key lab**. Simpan hanya di laptopmu.
Jangan unggah ke git/Drive/grup chat.

```bash
mkdir ~/vdc-cluster && tar xf vdc-host-pc<n>.tar -C ~/vdc-cluster && cd ~/vdc-cluster
```

## Langkah 6 — Set host ID dan join

Semua perintah dijalankan di `~/vdc-cluster`:

```bash
# Cara A:
sudo ./cluster.sh host init <n> <NIC>          # contoh: host init 2 enp0s31f6
# Cara B:
sudo ./cluster.sh host init <n> --wg <hub>     # <hub> = alamat laptop Alif yang dia berikan

sudo ./cluster.sh host show                    # cek: host ID, uplink / WireGuard
sudo ./cluster.sh net-up                       # br-under (10.20.<n>.1) + uplink atau tunnel
sudo ./cluster.sh mtu-check                    # frame 1600 byte sampai ke hub?
sudo ./cluster.sh spoke add 2                  # hv<n>01, hv<n>02: clone, boot, join (10–20 dtk/spoke)
sudo ./cluster.sh list                         # spoke-mu running dan Ready
sudo ./cluster.sh autostart on                 # opsional: kembali sendiri setelah reboot
```

Catat di team log, satu baris per perintah yang mengubah cluster (`host init`, `net-up`,
`spoke add`, `autostart on`).

## Langkah 7 — Verifikasi bersama Alif

Di `<laptop-1>`, Alif menjalankan:

```bash
sudo ./cluster.sh hubctl nodes          # hv<n>01, hv<n>02 Ready
sudo ./cluster.sh host remote list      # (cara B) PC <n> dengan handshake beberapa detik lalu
```

## Sehari-hari

| Situasi | Perintah di laptopmu |
|---|---|
| mau mematikan laptop | `sudo ./cluster.sh shutdown` |
| setelah menyalakan laptop | `sudo ./cluster.sh boot` (otomatis jika `autostart on`) |
| alamat `<hub>` berubah (cara B) | `sudo ./cluster.sh host init <n> --wg <hub-baru>` lalu `net-up` |
| keluar dari tim/cluster | ikuti *node-runbook.md* bagian 2 bersama Alif |

## Kalau gagal

| Gejala | Cek |
|---|---|
| `mtu-check` gagal total | cara A: kabel, switch, `UPLINK_NIC` benar, NIC tanpa IP. Cara B: `host show` (handshake?), UDP 45820 terblokir? |
| `mtu-check` gagal hanya 1600 byte | switch tidak meneruskan frame besar; diskusikan `UNDERLAY_MTU=1500` (perubahan `cluster.conf` + rebuild, keputusan tim) |
| spoke diam di "booting" | `sudo ./cluster.sh logs tail hv<n>01`; nested KVM aktif? |
| `join refused: ERROR bad-token` | bundle lama: minta bundle baru dari Alif |
| `join refused: ERROR ip-in-use` | host ID-mu dipakai laptop lain |
| `HANDSHAKE never` | `WG_ENDPOINT` di `host show`, firewall, client isolation Wi-Fi |
| `this kernel has no WireGuard module` | `sudo apt install wireguard-go` |
| bridged traffic terblokir (Docker/ufw) | `sudo ./cluster.sh net-up` menambah aturan FORWARD; jalankan ulang setelah firewall naik |
