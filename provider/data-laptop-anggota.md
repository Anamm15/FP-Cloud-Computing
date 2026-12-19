# Data laptop anggota — isi sebelum sesi lab

Dipakai Alif (R1) untuk menentukan host ID, jumlah spoke, dan cara sambung tiap laptop
(lihat [host-id-address-plan.md](host-id-address-plan.md) dan [lab-session-checklist.md](lab-session-checklist.md)).

> **Jangan tulis** alamat IP, password, atau isi `~/.ssh` di sini. Cukup nama NIC dan angka di bawah.

## Tabel isian

| Laptop | Nama | Host ID | NIC LAN (`ip -br link`) | RAM total (`free -h`) | Nested KVM (Y/N) | Status Ubuntu |
|---|---|---|---|---|---|---|
| `<laptop-1>` | | | | | | |
| `<laptop-2>` | | | | | | |
| `<laptop-3>` | | | | | | |
| `<laptop-4>` | | | | | | |
| `<laptop-5>` | | | | | | |

Keterangan kolom:
- **Host ID**: diisi Alif setelah semua data masuk. Host ID 1 = hub (PC lab).
- **NIC LAN**: nama port Ethernet, misalnya `enp0s31f6` atau `eno1` (bukan Wi-Fi `wl...`).
  Kalau laptop tidak punya port LAN, tulis `tidak ada` → perlu adapter USB-Ethernet; colok adapter
  dulu lalu ulangi perintahnya (biasanya bernama `enx...`).
- **Nested KVM**: `Y` kalau perintah cek nested mencetak `Y` atau `1`.
- **Status Ubuntu**: misalnya `24.04 dual boot`, `22.04 native`, `belum terpasang`, atau `VM` (VM di
  Windows **tidak bisa** dipakai: perlu Ubuntu langsung di hardware).

## Perintah untuk mengisi tabel

Jalankan di Ubuntu laptopmu, lalu salin hasilnya ke tabel:

```bash
# NIC LAN: cari baris en... (Ethernet). Abaikan lo, wl... (Wi-Fi), docker0, virbr0, br-...
ip -br link

# RAM total: angka di kolom "total" baris Mem
free -h

# Nested KVM (Intel): harus Y. Kalau AMD, pakai baris kedua (harus 1 atau Y)
cat /sys/module/kvm_intel/parameters/nested
cat /sys/module/kvm_amd/parameters/nested

# CPU mendukung virtualisasi (> 0) dan /dev/kvm ada
grep -c -E 'vmx|svm' /proc/cpuinfo
ls -l /dev/kvm

# Versi Ubuntu
lsb_release -ds
```

Kalau nested bukan `Y`, atau `/dev/kvm` tidak ada, ikuti [join-guide-teman.md](join-guide-teman.md)
langkah 2 (aktifkan VT-x/SVM di BIOS, `options kvm_intel nested=1`).

## Disiapkan sebelum hari H (bukan di lab)

1. Ubuntu 22.04/24.04 terpasang langsung (dual boot boleh), bisa `sudo`.
2. Paket host: `sudo apt install -y qemu-system-x86 qemu-utils socat iproute2 tcpdump python3 python3-venv make gcc git curl`
3. Nested KVM `Y`.
4. Suspend dan screen blank dimatikan ([join-guide-teman.md](join-guide-teman.md) langkah 3).
5. Disk kosong ≥ 15 GB.
6. **Tidak perlu** Packer dan **tidak perlu** `build`: image spoke datang di bundle dari hub.
