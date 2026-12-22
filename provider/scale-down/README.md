# Mekanisme scale-down

Scale-down membebaskan sumber daya dari workload sampai VM container host. Kode tidak menghapus spoke atau laptop secara otomatis. Langkah itu manual, lihat [runbook mengeluarkan laptop](../runbooks/remove-laptop.md).

```text
RPS turun ──▶ replika PaaS dikurangi ──▶ container host kosong ──▶ VM container host dihapus
             (autoscaler PaaS)            (worker CaaS mengamati)    (Cloud API + konfirmasi spoke)
```

| Tingkat | Kode | Pemicu |
| --- | --- | --- |
| Replika | [`paas/autoscaler/autoscaler.py`](../../paas/autoscaler/autoscaler.py), [`autoscale.json`](../../paas/autoscaler/autoscale.json) | RPS rendah |
| Container host, otomatis | `scale_down_once` dan `job_delete_host` di [`vdc_containers.py`](../../cloud2023/vdc-containers/vdc_containers.py) | host kosong melewati masa idle |
| Container host, manual | [`scale-down.sh`](scale-down.sh) | operator |
| Penghapusan terverifikasi | [`routers/caas.py`](../../cloud2023/vdc-cluster/cloud/app/routers/caas.py) di Cloud API | permintaan dari dua jalur di atas |

## 1. Replika PaaS

Konfigurasi saat ini di `autoscale.json`:

| Parameter | Nilai | Arti untuk scale-down |
| --- | --- | --- |
| `min_replicas` / `max_replicas` | 1 / 3 | replika tidak turun di bawah 1 |
| `down_rps` | 5 | dihitung rendah saat RPS di bawah nilai ini |
| `interval` × `down_windows` | 10 detik × 3 | harus rendah pada tiga sampel berturut-turut |
| `cooldown` | 60 detik | jeda antarperubahan replika |

Autoscaler memeriksa kesehatan replika yang dipertahankan, lalu menunggu router menyelesaikan koneksi lama sebelum menghapus replika. Jika scale-down otomatis CaaS aktif, penghapusan host diserahkan ke CaaS. Jika tidak, autoscaler sendiri meminta penghapusan terverifikasi untuk host yang ditinggalkan.

## 2. Container host kosong, otomatis

1. Setiap 30 detik, CaaS mencari host `ready` tanpa container atau stack terdaftar. Saat pertama terlihat kosong, CaaS mencatat waktu mulai idle. Host harus kosong setidaknya 30 detik sejak saat itu, jadi biasanya 30–60 detik sebelum permintaan penghapusan. Penempatan workload baru mereset waktu tersebut.
2. Setelah waktunya lewat, CaaS memeriksa ulang inventaris di bawah kunci penempatan tenant dan menandai host `deleting`. Job memeriksa seluruh container Docker, termasuk yang berhenti atau dibuat langsung, dan semua volume Docker melalui SSH. Cloud API kemudian mencocokkan nama, tenant, IP, dan flavor host dengan registry CaaS dan VM aktif.
3. CaaS meminta penghapusan VM **terverifikasi**. Job berstatus `finished` setelah spoke mengonfirmasi penghapusan domain libvirt dan disk, job Cloud selesai, dan catatan host terhapus. Periksa hasilnya di tab **Container hosts**, inventaris VM, dan log job `host-delete-…`.

Router, container yang berhenti, dan stack yang masih tercatat tetap menahan host. Penghapusan terverifikasi menghapus seluruh disk VM, jadi gunakan penyimpanan persisten untuk data yang dibutuhkan di luar masa pakai host.

### Mengaktifkan dan mengatur

Scale-down otomatis aktif secara bawaan selama Container API berjalan dan mencakup semua tenant:

```bash
./provider/catalog/scripts/start-containers.sh
```

| Opsi | Bawaan | Fungsi |
| --- | --- | --- |
| `--idle-seconds` | 30 | masa kosong minimum; `0` menonaktifkan worker, misalnya untuk mempertahankan host kosong yang sudah disiapkan |
| `--scale-down-interval` | 30 | jeda antarpemeriksaan, dalam detik |

`GET /addon/containers/config` menampilkan `automatic_scale_down`, `idle_seconds`, dan `scale_down_interval` yang berlaku.

Cloud API serta skrip hub dan spoke harus mendukung penghapusan terverifikasi. Pada cluster yang masih memakai versi lama, jalankan `sudo ./cluster.sh update all` dari `cloud2023/vdc-cluster/`, lalu `sudo ./cluster.sh cloud restart`.

### Identitas worker

Worker tidak memerlukan username atau password provider. CaaS membuat `cloud2023/vdc-containers/state/.scale-down-worker.key` (mode 0600) saat startup, dan Cloud API membaca berkas yang sama untuk endpoint internal khusus penghapusan host CaaS yang sudah direservasi dan kosong. Kunci ini tidak memberi akses ke endpoint provider atau tenant. Jangan commit atau bagikan kunci.

Pada instalasi standar kedua layanan berjalan di PC hub, dengan URL Cloud API loopback atau HTTPS. Jika memakai direktori state khusus, set `VDC_CONTAINERS_STATE` pada kedua layanan. Lokasi kunci khusus dapat diatur melalui `VDC_CAAS_SCALE_DOWN_KEY_FILE`, juga pada keduanya.

## 3. Container host, manual

Untuk pemeliharaan yang perlu segera membebaskan host, isi `TOKEN` dengan token provider atau tenant, lalu dari root repo:

```bash
./provider/scale-down/scale-down.sh --tenant tenant-a                          # daftar host dan kandidat
./provider/scale-down/scale-down.sh --tenant tenant-a --apply ctr-tenant-a-2   # verifikasi, lalu hapus VM
```

Skrip hanya menerima host `ready` tanpa container dan stack, memakai verifikasi yang sama dengan jalur otomatis, dan menunggu job selesai. `CONTAINER_API` mengganti alamat Container API, dan `CONTAINER_WAIT_SECONDS` mengatur batas tunggu (bawaan 1200 detik).

## Gangguan

| Kondisi | Yang terjadi dan tindakan |
| --- | --- |
| SSH atau pemeriksaan Docker gagal | Host kembali `ready` dan diperiksa lagi setelah masa idle. |
| Masih ada container atau volume Docker | Penghapusan ditolak. Konfirmasi isi volume dengan tenant sebelum mencadangkan atau menghapusnya. |
| Penghapusan sudah diminta tetapi job gagal | Catatan host berstatus `error`. Periksa log job CaaS, job Cloud API, dan kondisi spoke sebelum menindaklanjuti. |
| Host berada di spoke yang hilang | Scale-down tidak berlaku. Ikuti [runbook pemulihan](../runbooks/recover-laptop.md). |

## Menguji

Pada tenant uji sementara, buat dua host dan jalankan workload di salah satunya. Tunggu masa idle dan cek bahwa job `host-delete` berjalan otomatis untuk host kosong. VM host kosong harus hilang dan URL workload harus tetap berfungsi. Tambahkan volume Docker pada host uji kosong lain dan cek bahwa job menolak menghapusnya.

Tes tanpa cluster:

```bash
(cd cloud2023/vdc-containers && python3 -B test_containers.py && python3 -B -m unittest test_scale_down_worker)
```
