# Provider

Semua yang dipakai penyedia layanan untuk menjual, mengukur, menempatkan, mengurangi, dan memulihkan sumber daya cluster. Cluster dan layanannya sendiri (hub, spoke, Cloud API, Container API, portal) ada di [`cloud2023/`](../cloud2023).

| Folder / berkas | Isi |
| --- | --- |
| [`runbook.md`](runbook.md) | **Runbook node provider**: mekanisme utama (scale-down dan recovery) dan daftar semua prosedur |
| [`cluster.conf`](cluster.conf) | Konfigurasi cluster yang sedang dipakai: jaringan, MTU, ukuran VM, akses edge, scheduler, dan Cloud API. Dibaca oleh `cluster.sh` dan proses build image. |
| [`runbooks/`](runbooks) | Prosedur langkah demi langkah: tambah laptop, keluarkan laptop, onboarding tenant, pulihkan laptop, metering dan billing |
| [`catalog/`](catalog/README.md) | Katalog layanan: `vm/` (flavor, image, kuota), `containers/` (flavor, image, host), `scripts/` (pendaftaran dan operasi) |
| [`meter/`](meter/README.md) | Meter tambahan `vdc_meter.py`, tarif `metrics.json` dan `saas-billing.json`, metrik contoh, dan tesnya |
| [`scale-down/`](scale-down/README.md) | Penjelasan mekanisme scale-down dan `scale-down.sh` untuk menghapus container host kosong secara manual |
| [`scheduler/`](scheduler/README.md) | Kebijakan penempatan guest: plug-in, template, simulator, pemeriksa, dan [cara cluster memakainya](scheduler/README-scheduler.md) |
| [`recovery/`](recovery/README.md) | Pengawas `failover.py` yang membangun ulang guest dari laptop yang hilang, beserta pemulihan PaaS |

## Bagian yang tetap berada di layanannya

Beberapa mekanisme provider berjalan di dalam proses layanan di `cloud2023/`, sehingga kodenya tidak bisa dipisah tanpa memutus layanan tersebut.

| Mekanisme | Lokasi |
| --- | --- |
| Meter jam VM (proses Cloud API) | [`cloud/app/metering.py`](../cloud2023/vdc-cluster/cloud/app/metering.py) |
| Metrik vCPU container | [`vdc-containers/examples/containers.py`](../cloud2023/vdc-containers/examples/containers.py) |
| Worker scale-down otomatis | [`vdc-containers/vdc_containers.py`](../cloud2023/vdc-containers/vdc_containers.py) |
| Penghapusan VM terverifikasi | [`cloud/app/routers/caas.py`](../cloud2023/vdc-cluster/cloud/app/routers/caas.py) |
| Plug-in scheduler yang terpasang di hub | [`hub/rootfs/etc/lab/scheduler.d/`](../cloud2023/vdc-cluster/hub/rootfs/etc/lab/scheduler.d) |
