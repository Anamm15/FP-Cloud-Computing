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
