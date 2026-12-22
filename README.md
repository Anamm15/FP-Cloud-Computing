# Final Project Cloud Computing

Repo ini berisi cloud kampus yang dibangun dari beberapa laptop: IaaS, layanan container, operasi provider, PaaS, dan aplikasi SaaS VDC Notes. Untuk memasang dan mengujinya dari awal, ikuti [panduan per fase](PANDUAN.md).

## Isi setiap folder

| Folder | Isi | Mulai dari |
| --- | --- | --- |
| [`cloud2023/`](cloud2023) | Kit cluster dan materi lab, dengan susunan folder seperti [rm77/cloud2023](https://github.com/rm77/cloud2023) dan perubahan milik proyek ini | [Tabel di bawah](#cloud2023) |
| [`provider/`](provider) | Operasi penyedia layanan: konfigurasi cluster, katalog, metering, scale-down, scheduler, recovery, dan runbook | [`provider/README.md`](provider/README.md), [`provider/runbook.md`](provider/runbook.md) |
| [`paas/`](paas) | Platform aplikasi: API dan CLI `paas`, controller, router, autoscaler, storage PostgreSQL, manifest, dan contoh pipeline pelanggan | [`paas/README.md`](paas/README.md) |
| [`saas/`](saas) | Aplikasi VDC Notes (Next.js), salinan dari [Anamm15/vdc-notes](https://github.com/Anamm15/vdc-notes) | [`saas/README.md`](saas/README.md), [`saas/deploy/README.md`](saas/deploy/README.md) |
| [`evidence/`](evidence) | Tempat bukti pengujian, satu folder untuk setiap fase (`Fase 1` sampai `Fase 8`). Masih kosong. | |
| [`.github/workflows/`](.github/workflows) | Pipeline infrastruktur PaaS. GitHub hanya membaca workflow dari lokasi ini. | [`paas-infra.yml`](.github/workflows/paas-infra.yml) |

### cloud2023

| Folder | Isi |
| --- | --- |
| [`vdc-cluster/`](cloud2023/vdc-cluster/README.md) | Hub, spoke, jaringan tenant, `cluster.sh`, dan [Cloud API](cloud2023/vdc-cluster/cloud/README.md) |
| [`vdc-containers/`](cloud2023/vdc-containers/README.md) | Container as a Service di atas VM tenant, termasuk worker scale-down otomatis |
| [`vdc-k8s/`](cloud2023/vdc-k8s/README.md) | Layanan Kubernetes (k3s) untuk tenant |
| [`vdc-portal/`](cloud2023/vdc-portal/README.md) | Konsol web untuk consumer, provider, dan auditor |
| [`iac-lab/`](cloud2023/iac-lab/README.md) | Infrastructure as Code: `vdc.py`, klien API, dan latihan Ansible serta CI/CD |
| [`vm01/`](cloud2023/vm01/README.md) | Lab dasar VM QEMU/KVM |
| [`containers/`](cloud2023/containers) | Materi lab runc, Docker, dan Compose |
| [`kubernetes/`](cloud2023/kubernetes) | Materi lab Kubernetes dan eksperimen riset |

Dibandingkan dengan repo asal, `vdc-cluster/scheduler` dipindah ke `provider/scheduler` dan `vdc-cluster/cluster.conf` ke `provider/cluster.conf`, sedangkan `vdc_meter.py`, `metrics.json`, dan contoh metrik di `vdc-portal` dipindah ke `provider/meter`.

### provider

| Folder / berkas | Isi |
| --- | --- |
| [`cluster.conf`](provider/cluster.conf) | Konfigurasi cluster yang sedang dipakai, dibaca `cluster.sh` dan proses build image |
| [`catalog/`](provider/catalog/README.md) | Flavor, image, kuota, konfigurasi container host, dan skrip pendaftarannya |
| [`meter/`](provider/meter/README.md) | Meter tambahan, tarif, dan panduan billing |
| [`scale-down/`](provider/scale-down/README.md) | Mekanisme scale-down dan skrip manualnya |
| [`scheduler/`](provider/scheduler/README.md) | Kebijakan penempatan guest dan alat ujinya |
| [`recovery/`](provider/recovery/README.md) | Pemulihan otomatis saat laptop hilang |
| [`runbooks/`](provider/runbooks) | [Tambah laptop](provider/runbooks/add-laptop.md) · [Keluarkan laptop](provider/runbooks/remove-laptop.md) · [Pulihkan laptop](provider/runbooks/recover-laptop.md) · [Onboarding tenant](provider/runbooks/onboard-tenant.md) · [Metering dan billing](provider/runbooks/metering-billing.md) |

### paas

| Folder | Isi |
| --- | --- |
| [`api/`](paas/api) | API PaaS dan playbook untuk permintaan pelanggan |
| [`controller/`](paas/controller) | Deploy dan scaling aplikasi, router Nginx, dan storage PostgreSQL |
| [`autoscaler/`](paas/autoscaler) | Autoscaler berbasis RPS, worker, dan kebijakannya |
| [`client/`](paas/client) | CLI `paas` untuk pelanggan |
| [`deploy/`](paas/deploy) | Manifest tenant, manifest aplikasi, dan playbook |
| [`customer/`](paas/customer) | Contoh repo aplikasi pelanggan |
| [`tests/`](paas/tests) | Tes otomatis |

## Hubungan antarbagian

```text
saas/ ──deploy──▶ paas/ ──▶ cloud2023/vdc-containers ──▶ cloud2023/vdc-cluster (Cloud API, hub, spoke)
                                                              ▲
provider/ (katalog, meter, scale-down, scheduler, recovery) ──┘        cloud2023/vdc-portal: pintu masuk pengguna
```

Folder-folder ini saling merujuk lewat path relatif, jadi pertahankan susunannya dalam satu checkout. Misalnya, `cluster.sh` membaca `provider/cluster.conf`, portal membaca `provider/catalog` dan `provider/meter`, PaaS dan recovery memakai `cloud2023/iac-lab/vdc_api.py`, dan Cloud API membaca kunci worker di `paas/`.

## Memperbarui salinan saas/

`saas/` disalin dari `Anamm15/vdc-notes` pada commit `7127e1f` tanpa riwayat Git-nya, supaya isinya ikut tersimpan di repo ini. Perubahan aplikasi dan pipeline CI/CD tetap dilakukan di repo tersebut. Workflow di `saas/.github/` tidak berjalan dari sini. Setelah ada perubahan di sana, ganti isi `saas/` dengan versi baru dan perbarui commit di atas.

## Memindahkan deployment yang sudah berjalan

Berkas runtime tidak ikut Git. Jika deployment dengan susunan lama akan memakai susunan ini, matikan layanan dan cluster dulu, lalu pindahkan berkas berikut.

| Lokasi lama | Lokasi baru |
| --- | --- |
| `vdc-cluster/{state,images,logs,host.conf}` | `cloud2023/vdc-cluster/` |
| `vdc-cluster/cluster.conf` | `provider/cluster.conf` |
| `vdc-containers/state/` | `cloud2023/vdc-containers/state/` |
| `vdc-portal/state/` | `provider/meter/state/` |
| `iac-lab/paas/.autoscale-*` | `paas/` |
| `iac-lab/recovery/{recovery.yaml,state}` | `provider/recovery/`, lalu ubah `hubctl:` menjadi `./cloud2023/vdc-cluster/cluster.sh hubctl` |

Beberapa berkas menyimpan path absolut dan tidak cukup hanya dipindah: disk VM dengan `CLONE=linked` (merujuk ke `images/*.qcow2`), virtual environment Python, dan unit systemd dari `cluster.sh autostart on` atau `cloud enable`. Prosedur ini belum diuji pada cluster yang berjalan, jadi cadangkan `state/` terlebih dahulu.
