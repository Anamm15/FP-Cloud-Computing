# Rencana host ID & alamat — 5 laptop tim

> **DRAFT – menunggu data laptop anggota.** Kolom pemegang, RAM, dan cara sambung untuk
> `<laptop-2>` … `<laptop-5>` belum final sampai tiap anggota mengirim data laptopnya (`free -h`, NIC, cara A/B).

Pemilik dokumen: Alif (R1 — DC Operations). Sumber skema: `vdc-cluster/README.md` bagian
*More than one PC* dan *Addresses*, serta `README-remote-autostart.md`.

> Aturan penulisan: alamat **asli** laptop di jaringan kampus/Wi-Fi tidak ditulis. Pakai
> placeholder `<hub>`, `<laptop-1>` … `<laptop-5>`. Alamat `10.20.x.x` dan `10.19.0.x` di
> bawah adalah alamat **internal lab** (underlay buatan kit), bukan alamat jaringan kampus.

## Prinsip skema (dari README)

- Setiap laptop punya **host ID** *n* (1–254). Host ID 1 = **main PC**, tempat VM **hub** berjalan.
- Laptop dengan host ID *n* mendapat alamat underlay `10.20.n.1` di bridge `br-under`.
- Spoke di laptop *n* diberi nama `hv` + *n* + nomor urut dua digit: `hv<n>01`, `hv<n>02`, …
  Alamatnya `10.20.n.(100 + NN)` → `hv101` = 10.20.1.101, `hv203` = 10.20.2.103.
- Hub selalu `10.20.0.2`. Tidak ada DHCP di underlay; alamat mengikuti nama mesin.
- Laptop yang terhubung lewat **WireGuard** (beda subnet/Wi-Fi) memakai alamat tunnel
  `10.19.0.n` (main PC `10.19.0.1`).

## Tabel laptop → host ID → spoke

| Laptop | Pemegang | Host ID | Peran | `br-under` | Alamat WireGuard (jika `--wg`) | Spoke (rencana) | Alamat spoke |
|---|---|---|---|---|---|---|---|
| `<laptop-1>` = `<hub>` | Alif (R1) | **1** | **main PC: hub** + spoke | 10.20.1.1 | 10.19.0.1 (server) | hv101, hv102, hv103 | 10.20.1.101–103 |
| `<laptop-2>` | (diisi tim) | 2 | worker | 10.20.2.1 | 10.19.0.2 | hv201, hv202 | 10.20.2.101–102 |
| `<laptop-3>` | (diisi tim) | 3 | worker | 10.20.3.1 | 10.19.0.3 | hv301, hv302 | 10.20.3.101–102 |
| `<laptop-4>` | (diisi tim) | 4 | worker | 10.20.4.1 | 10.19.0.4 | hv401, hv402 | 10.20.4.101–102 |
| `<laptop-5>` | (diisi tim) | 5 | worker | 10.20.5.1 | 10.19.0.5 | hv501, hv502 | 10.20.5.101–102 |

Alamat tetap dari kit (tidak berubah):

| Mesin | Alamat underlay |
|---|---|
| hub (VM di `<laptop-1>`) | 10.20.0.2 |
| bare-metal spoke (tidak dipakai) | 10.20.0.3–10.20.0.99 |

## Jumlah spoke per laptop

Aturannya **±2 GB RAM per VM** (`SPOKE_MEM=2048`), dan sisakan RAM untuk desktop laptop itu sendiri.

| RAM laptop | Spoke aman |
|---|---|
| 8 GB | 1 |
| 16 GB | 2–3 |
| 20 GB+ | 3–4 |

`<laptop-1>` (19 GiB) menjalankan hub (2 GB) + 3 spoke (6 GB) = 8 GB untuk VM. Laptop lain
direncanakan 2 spoke; sesuaikan setelah tiap anggota mengirim `free -h`.

## Cara laptop tersambung ke underlay

Pilih **satu** cara per laptop. Ini keputusan tim; tulis pilihannya di kolom di bawah.

| Cara | Syarat | Perintah di laptop worker | Catatan |
|---|---|---|---|
| A. Kabel LAN + switch (`UPLINK_NIC`) | port Ethernet bebas (di T14: `enp0s31f6`), switch/VLAN terpisah, NIC **tanpa IP**, frame 1600 byte | `host init <n> <NIC>` | Paling cepat. Main PC juga perlu `host init 1 <NIC>`. Jangan pakai LAN kampus biasa. |
| B. WireGuard lewat Wi-Fi (`--wg`) | `wireguard-tools` di kedua laptop, worker bisa menjangkau `<hub>` UDP 45820 | `host init <n> --wg <hub>` | Tanpa switch. Wi-Fi kampus bisa memblokir antar-klien; alamat `<hub>` bisa berubah (DHCP). |

| Laptop | Cara (A/B) | NIC uplink | Disepakati tanggal |
|---|---|---|---|
| `<laptop-1>` | | | |
| `<laptop-2>` | | | |
| `<laptop-3>` | | | |
| `<laptop-4>` | | | |
| `<laptop-5>` | | | |

## Port di hub (`<hub>`) untuk akses dari luar

Dari README *Reaching guests*: 36100 cloud API, 45022 SSH hub, 45222 jump host,
45300–45399 web console, 46000–46999 SSH per guest, 47000–47999 port tenant,
45820/udp WireGuard (cara B).
