# Checklist sesi lab R1 — cluster multi-PC

Pemilik: Alif (R1 — DC Operations). Sumber: `vdc-cluster/README.md` bagian *More than one PC*,
*Addresses*, *What stays in the folder*. Data laptop: [data-laptop-anggota.md](data-laptop-anggota.md).
Rencana host ID: [host-id-address-plan.md](host-id-address-plan.md). Kalau PC lab gagal:
[node-runbook.md](node-runbook.md) bagian 4c *Hub fallback*.

> Placeholder: `<lab-pc>` = PC lab (hub, host ID 1), `<laptop-N>` = laptop anggota, `<NIC>` = nama NIC
> LAN dari `ip -br link`. Alamat asli kampus/PC lab tidak ditulis di repo.

## 1. Barang yang dibawa

| Barang | Jumlah | Untuk apa | Penanggung jawab |
|---|---|---|---|
| Switch Ethernet (unmanaged cukup, **terpisah dari LAN kampus**, mendukung frame 1600 byte / jumbo) | 1 | underlay `br-under` bersama | Alif |
| Kabel LAN (RJ45) | 1 per laptop + 1 untuk PC lab (+1 cadangan) = 7 | laptop/PC lab → switch | tiap anggota bawa 1 |
| Adapter USB-Ethernet | 1 (+1 cadangan) | NIC kedua PC lab: NIC bawaan tetap ke LAN kampus, adapter ke switch lab | Alif |
| Adapter USB-Ethernet untuk laptop tanpa port LAN | sesuai [data-laptop-anggota.md](data-laptop-anggota.md) | uplink laptop itu | pemilik laptop |
| Terminal listrik / colokan | 1–2 | laptop tidak boleh mati baterai (spoke `NotReady`) | siapa pun |
| Flashdisk (≥ 1 GB) | 1 | menyalin bundle (±142 MB) tanpa lewat chat/Drive | Alif |
| Charger tiap laptop | 1 per laptop | — | tiap anggota |

Aturan: NIC uplink **tidak boleh punya alamat IP**; underlay membawa join token tanpa enkripsi,
jadi switch ini tidak disambung ke LAN kampus.

## 2. Bundle `host export` — apakah anggota perlu `build` sendiri?

Diuji 2026-12-14 di cluster latihan (`sudo ./cluster.sh host export <file>`, lalu `tar tf`):

- Ukuran bundle **142 MB**, 64 file, dibuat dalam < 1 detik.
- Isi: kit (`cluster.sh`, `cluster.conf`, `common/`, `hub/`, `spoke/`, `image/`, README),
  **`images/spoke.qcow2`** (image spoke siap pakai), `state/token` (join token), dan
  `state/id_lab` + `id_lab.pub` (SSH key lab). **Tidak** berisi `images/hub.qcow2`.
- File bundle langsung dihapus setelah dicek; tidak di-commit.

**Kesimpulan:**
- Laptop anggota **tidak perlu `build`** dan tidak perlu Packer: image spoke ikut di bundle.
- Laptop anggota **jangan** `init`/`build` sendiri sebelum hari H. Join token dan SSH key ada di
  `state/` hub dan tertanam di image; image yang di-build di laptop lain memakai token/key lain dan
  ditolak hub (`join refused: ERROR bad-token`).
- Bundle baru bisa dibuat **setelah** hub selesai `init` + `build` di hari H. Kalau hub di-`init`
  atau di-`build` ulang, semua bundle lama tidak berlaku: buat dan bagikan ulang.
- Yang disiapkan anggota sebelum hari H hanya: Ubuntu, paket host, nested KVM, laptop tidak tidur,
  dan data di [data-laptop-anggota.md](data-laptop-anggota.md).

## 3. Urutan langkah di hari H

### 3a. Hub — PC lab (`<lab-pc>`, host ID 1), dikerjakan Alif

| # | Perintah / tindakan | Target waktu | Cek berhasil |
|---|---|---|---|
| H1 | Pasang adapter USB-Ethernet, colok ke switch. `ip -br link` → catat `<NIC>`; pastikan `ip -br addr` tidak memberi IP ke NIC itu | 5 mnt | NIC terlihat, tanpa IPv4 |
| H2 | Cek host: `cat /sys/module/kvm_intel/parameters/nested` (= `Y`), `ls /dev/kvm`, `free -h`, paket host + `packer` | 5 mnt | semua OK; kalau gagal → runbook 4c |
| H3 | Salin kit `vdc-cluster` ke PC lab (`git clone` repo kit) | 5 mnt | folder ada |
| H4 | `sudo ./cluster.sh host init 1 <NIC>` | 1 mnt | `host show`: host 1, uplink `<NIC>` |
| H5 | `sudo ./cluster.sh init` | 1 mnt | `state/token`, `state/id_lab` ada |
| H6 | `sudo ./cluster.sh build` | **±10 mnt** (bisa lebih lama di unduhan pertama) | `images/hub.qcow2`, `images/spoke.qcow2` |
| H7 | `sudo ./cluster.sh up` | 2 mnt | `list`: hub `Ready` |
| H8 | (opsional) `sudo ./cluster.sh spoke add 1` | 1 mnt | hv101 `Ready` |
| H9 | `sudo ./cluster.sh host export vdc-host-bundle.tar` | < 1 mnt | bundle ±142 MB |
| H10 | Salin bundle ke flashdisk, berikan langsung ke tiap anggota | 2 mnt / laptop | — |
| H11 | Catat H4–H9 di [team-log.md](team-log.md) | 2 mnt | — |

Sambil H6 berjalan (±10 mnt), anggota mengerjakan L1–L3 di bawah.

### 3b. Laptop anggota (`<laptop-N>`, host ID 2–5), dikerjakan pemilik laptop, didampingi Alif

| # | Perintah / tindakan | Target waktu | Cek berhasil |
|---|---|---|---|
| L1 | Colok kabel LAN ke switch; `ip -br link` → `<NIC>`; matikan IPv4 NIC itu (Settings → Wired → IPv4 *Disabled*) | 5 mnt | `ip -br addr`: `<NIC>` tanpa IPv4 |
| L2 | Cek ulang nested KVM dan RAM (perintah di [data-laptop-anggota.md](data-laptop-anggota.md)) | 2 mnt | `Y`, RAM sesuai tabel |
| L3 | Matikan suspend/screen blank (lihat [join-guide-teman.md](join-guide-teman.md) langkah 3) | 2 mnt | — |
| L4 | Terima bundle → `mkdir ~/vdc-cluster && tar xf vdc-host-bundle.tar -C ~/vdc-cluster && cd ~/vdc-cluster` | 2 mnt | `cluster.sh`, `images/spoke.qcow2` ada |
| L5 | `sudo ./cluster.sh host init <N> <NIC>` (N = host ID dari tabel) | 1 mnt | `host show`: host N, uplink `<NIC>` |
| L6 | `sudo ./cluster.sh net-up` | 1 mnt | `br-under` = 10.20.N.1 |
| L7 | `sudo ./cluster.sh mtu-check` | 1 mnt | frame 1600 byte sampai ke hub. Gagal → lihat bawah |
| L8 | `sudo ./cluster.sh spoke add <jumlah>` (1 spoke per ±2 GB RAM bebas; lihat tabel data) | 10–20 dtk / spoke (diuji: 8 dtk) | `list`: `hv<N>01…` `Ready` |
| L9 | Catat L5–L8 di team log | 2 mnt | — |

Target total: hub siap ±35 menit setelah datang; tiap laptop join ±15 menit setelah menerima bundle.

### 3c. Verifikasi bersama (Alif, di `<lab-pc>`)

```bash
sudo ./cluster.sh hubctl nodes        # semua hv<N>NN Ready
sudo ./cluster.sh hubctl tenants      # tenant punya tunnel ke semua spoke
sudo ./cluster.sh hubctl vm add r1-test t1 hv201 --image alpine   # uji guest di laptop anggota
```

Simpan output ke `evidence/` (ganti IP kampus/PC lab dengan placeholder).

## 4. Siapa mengerjakan apa

| Peran | Orang | Tugas di sesi lab |
|---|---|---|
| R1 — DC Operations (hub) | Alif | H1–H11, membagikan bundle, verifikasi 3c, team log, bukti |
| Pemilik `<laptop-2>` … `<laptop-5>` | anggota sesuai [data-laptop-anggota.md](data-laptop-anggota.md) | L1–L9 di laptop sendiri; mencatat perintahnya di team log |
| Pencatat/dokumentasi | (disepakati tim) | foto setup, screenshot `hubctl nodes`, catat waktu tiap langkah |
| Cadangan hub | Alif (laptop `<laptop-1>`) | kalau PC lab gagal di H1–H7 → runbook 4c |

## 5. Kalau ada masalah

| Masalah | Tindakan |
|---|---|
| PC lab tidak punya nested KVM / tidak bisa `sudo` / tidak ada port | pindah ke laptop Alif sebagai hub: [node-runbook.md](node-runbook.md) bagian 4c |
| `mtu-check` gagal total | kabel, port switch, `<NIC>` benar, NIC tanpa IP |
| `mtu-check` gagal hanya 1600 byte | switch tidak meneruskan frame besar → ganti switch; atau `UNDERLAY_MTU=1500` + `TENANT_MTU=1450` di semua PC + rebuild (keputusan tim, catat) |
| `join refused: ERROR bad-token` | bundle dari hub lama: minta bundle baru |
| `join refused: ERROR ip-in-use` | host ID dobel: cek tabel host ID |
| 10.20.x sudah dipakai jaringan kampus (`ip route`) | ganti `UNDERLAY_NET`/`HUB_IP`/`LABPC_IP` di `cluster.conf` **sebelum** `build` (keputusan tim) |
