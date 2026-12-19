# Team log — perubahan ke cluster

Format: tanggal | nama | perintah | alasan

| Tanggal | Nama | Perintah | Alasan |
|---|---|---|---|
| 2026-12-11 | Alif | `sudo ./cluster.sh init` | Buat SSH key lab + join token di state/ dan bridge br-under (hub host sementara: laptop Alif) |
| 2026-12-11 | Alif | `sudo ./cluster.sh build` | Build image hub.qcow2 + spoke.qcow2 (plugin Packer QEMU v1.1.8 dipasang manual ke state/packer via IPv4 karena IPv6 jaringan me-reset koneksi ke GitHub) |
| 2026-12-11 | Alif | `sudo ./cluster.sh up` | Nyalakan VM hub (10.20.0.2) + edge forward default di <hub> |
| 2026-12-11 | Alif | `sudo ./cluster.sh spoke add 3` | Tambah hv101–hv103 di <laptop-1>: RAM 19 GiB → hub 2 GB + 3×2 GB, sisa ±7 GB untuk host |
| 2026-12-11 | Alif | `sudo ./cluster.sh image add alpine <URL alpine-3.22.8 cloudinit> --user alpine --mem 512` | Image guest ringan (154 MB, min 512 MB RAM) untuk uji guest |
| 2026-12-11 | Alif | `sudo ./cluster.sh hubctl tenant add r1-test 250 10.250.20.0/24` | Tenant uji R1 untuk test guest |
| 2026-12-11 | Alif | `sudo ./cluster.sh hubctl vm add r1-test t1 --image alpine` | Test guest pertama tanpa nama node; scheduler bawaan menaruhnya di hub |
| 2026-12-11 | Alif | `sudo ./cluster.sh hubctl vm del t1` | t1 ditempatkan di hub (HUB_SCHEDULABLE=yes); dibuat ulang di spoke |
| 2026-12-11 | Alif | `sudo ./cluster.sh hubctl vm add r1-test t1 hv101 --image alpine` | Test guest di spoke hv101 (bukti tahap 4) |
| 2026-12-14 | Alif | `sudo ./cluster.sh boot` | Nyalakan cluster latihan (hub + hv101–hv103) untuk uji runbook |
| 2026-12-14 | Alif | `sudo ./cluster.sh stop hv102` | Uji runbook skenario 1: simulasi laptop hilang, ukur waktu sampai NotReady (26 dtk) |
| 2026-12-14 | Alif | `sudo ./cluster.sh start hv102` | Skenario 1: laptop kembali, Ready dalam ±5 dtk |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm add r1-test t2 hv102 --image alpine` | Skenario 2: test guest di hv102 |
| 2026-12-14 | Alif | `sudo ./cluster.sh stop hv102` | Skenario 2: matikan spoke yang memuat t2 |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm del t2` | Skenario 2: hapus guest yang terjebak di hv102 (NotReady) |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm add r1-test t2 --image alpine` | Skenario 2: buat ulang t2; hub menaruhnya di hub (temuan, runbook diperbaiki) |
| 2026-12-14 | Alif | `sudo ./cluster.sh start hv102` | Skenario 2: laptop kembali; ternyata sisa t2 lama tertinggal di hv102 |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm del t2` + `hubctl vm add r1-test t2 hv103 --image alpine` | Skenario 2: pindahkan t2 dari hub ke spoke hv103 |
| 2026-12-14 | Alif | `sudo ./cluster.sh ssh hv102 'virsh undefine t2; rm -f .../t2.qcow2 .../t2-seed.iso'` | Skenario 2: bersihkan sisa domain + disk t2 lama di hv102 |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm start t1` | t1 tetap shut off setelah boot; dinyalakan lagi |
| 2026-12-14 | Alif | `sudo ./cluster.sh spoke add 1` | Skenario 3: tambah spoke hv104 |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm add r1-test t3 hv104 --image alpine` | Skenario 3: uji `rm` ditolak saat masih ada guest |
| 2026-12-14 | Alif | `sudo ./cluster.sh rm hv104` (ditolak) | Skenario 3: terbukti ditolak, "still runs 1 guest(s)" |
| 2026-12-14 | Alif | `sudo ./cluster.sh hubctl vm del t3` | Skenario 3: kosongkan hv104 |
| 2026-12-14 | Alif | `sudo ./cluster.sh stop hv104` + `rm hv104` | Skenario 3: lepas spoke dengan rapi; cluster kembali hub + hv101–hv103 |
| 2026-12-14 | Alif | `sudo ./cluster.sh stop hv102` | Skenario 4: uji guest di spoke lain (t1@hv101, t2@hv103) tetap jalan; ping 0% loss |
| 2026-12-14 | Alif | `sudo ./cluster.sh start hv102` | Skenario 4 selesai; cluster kembali hub + hv101–hv103 Ready |
| 2026-12-14 | Alif | `sudo ./cluster.sh host export <scratch>/vdc-host-bundle.tar` | Cek isi bundle (`tar tf`): membawa `images/spoke.qcow2` + token + SSH key → anggota tidak perlu build. File bundle langsung dihapus, tidak di-commit |
