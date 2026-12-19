# R1 saat demo — cara menjelaskan (maks 1 halaman)

Pembicara: Alif (R1 — DC Operations). Karakteristik NIST yang dibawakan: **resource pooling**.
Bukti: `evidence/phase1/cluster-status.md` dan `evidence/phase1/runbook-test.md`.

## 1. Apa itu resource pooling di cluster kita (±1 menit)

- Setiap laptop anggota menjalankan beberapa **spoke** (VM hypervisor `hv<n>NN`, ±2 GB RAM per spoke).
  Satu **hub** (`10.20.0.2`) adalah *control plane*: mencatat semua node, tenant, dan guest.
- RAM/CPU semua spoke dari semua laptop dilihat hub sebagai **satu kolam**. Tenant tidak memilih laptop;
  ia cukup `hubctl vm add <tenant> <guest>` dan hub menaruh guest di node `Ready` dengan RAM bebas terbanyak.
- Tunjukkan: `hubctl nodes` (kolom `RAM FREE/TOTAL`) → buat guest → RAM bebas node itu turun 512 MB.
- Tambah kapasitas = tambah spoke: `spoke add 1` → `Ready` dalam ±8 detik, dan tenant yang sudah ada
  otomatis mendapat tunnel ke spoke baru (`hubctl tenants`). Tidak ada konfigurasi tenant yang diubah.
- Antar tenant terpisah (VNI/VXLAN sendiri, subnet sendiri), walau berbagi spoke yang sama: *multi-tenant*.

## 2. Apa yang terjadi saat laptop dicabut (±1 menit)

- Hub tidak langsung tahu. Agen di spoke melapor tiap 10 detik; setelah 3 laporan terlewat
  (diukur **22–26 detik**), spoke tampil `NotReady` di `hubctl nodes`.
- Guest di spoke itu ikut mati (`hubctl vms` → `unknown`, ping gagal). **Guest di spoke lain tidak
  terganggu** (diuji: ping ke guest di hv101 dan hv103 tetap 0% loss selama hv102 mati), dan hub berhenti menaruh guest baru di node `NotReady`.
- Kit **tidak punya live migration dan tidak memindah guest otomatis**. Ini batasan yang jujur kita
  sampaikan: ketersediaan guest bergantung pada laptop tempat ia berjalan.
- Jika hub yang mati: guest yang sudah jalan tetap jalan, tetapi tidak bisa buat/hapus guest dan spoke
  baru tidak bisa join. Rencana hub: PC lab; cadangan: laptop Alif (runbook bagian 4c).

## 3. Langkah recovery (±1–2 menit, bisa didemokan langsung)

| Situasi | Langkah | Hasil uji |
|---|---|---|
| Laptop kembali | `boot` (atau `autostart on`) → spoke join dengan nama lama | `Ready` ±5 dtk |
| Laptop tidak kembali | `hubctl vm del <guest>` → `hubctl vm add <tenant> <guest> hv<m>NN` (sebut spoke) | guest hidup lagi di hv103, IP sama, data lama hilang |
| Laptop kembali setelah guest dipindah | bersihkan sisa: `ssh hv<n>NN 'virsh undefine <guest>'` + hapus disk | mencegah bentrok IP |
| Laptop dilepas terencana | kosongkan guest → `stop` → `rm hv<n>NN` (ditolak kalau masih ada guest) | hv104 dilepas bersih |
| Laptop hilang/dicuri | `host remote del <n>` → `hubctl node del` → catat; token tertanam di image | — |

Kalimat penutup: *"Kolam sumber daya kita bisa tumbuh dan menyusut sesuai laptop yang hadir. Saat satu
laptop hilang, hanya guest di laptop itu yang terdampak, dan runbook kita, yang sudah diuji nyata,
mengembalikannya dalam hitungan menit."*

Setiap perubahan cluster dicatat di `provider/team-log.md` (tanggal | nama | perintah | alasan).
