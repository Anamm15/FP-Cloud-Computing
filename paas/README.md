# VDC PaaS

VDC PaaS menjalankan aplikasi HTTP dari image container di dalam tenant. Setiap aplikasi memiliki satu router Nginx dan satu URL yang dapat diakses dari jaringan kampus. Router meneruskan trafik ke replika melalui port internal tenant.

## Susunan folder

| Folder | Isi |
| --- | --- |
| [`api/`](api) | `server.py`, API PaaS yang dipanggil pelanggan lewat portal, dan `customer-command.yml`, playbook yang dijalankannya untuk setiap permintaan |
| [`controller/`](controller) | `controller.py` untuk deploy, scale, dan rolling update, `router.py` untuk konfigurasi Nginx, dan `storage.py` untuk PostgreSQL |
| [`autoscaler/`](autoscaler) | `autoscaler.py` untuk keputusan scaling, `managed_autoscale.py` untuk worker semua tenant, dan `autoscale.json` untuk kebijakannya |
| [`client/`](client) | CLI `paas` untuk pelanggan |
| [`deploy/`](deploy) | Konfigurasi deklaratif: `tenant.yaml` (IaaS), `apps.yml` (aplikasi), dan `site.yml` (playbook) |
| [`customer/`](customer) | Contoh repo aplikasi pelanggan beserta pipeline-nya |
| [`tests/`](tests) | Tes otomatis |

`requirements.txt` serta berkas runtime `.venv/` dan `.autoscale-*` berada langsung di `paas/`. Jalankan tes dari root repo dengan perintah berikut.

```bash
paas/.venv/bin/python -m unittest discover -s paas/tests -v
```

## Jenis CLI

| CLI | Pengguna | Fungsi |
| --- | --- | --- |
| [`paas`](client/paas) | Pelanggan dan pipeline aplikasi | CLI Python yang mengirim operasi aplikasi ke API PaaS melalui portal provider. |
| [`controller.py`](controller/controller.py) | Provider dan Ansible | CLI internal yang mengelola aplikasi lewat API CaaS. Mode `request` menangani operasi pelanggan. Mode `plan` dan `apply` merekonsiliasi aplikasi dari [`apps.yml`](deploy/apps.yml). |
| [`vdc.py`](../cloud2023/iac-lab/vdc.py) | Provider dan pipeline infrastruktur | CLI IaC untuk membandingkan dan menerapkan konfigurasi dasar IaaS tenant dari [`tenant.yaml`](deploy/tenant.yaml). |

CLI pelanggan menyediakan operasi berikut.

| Perintah | Fungsi |
| --- | --- |
| `login`, `logout` | Memperoleh token tenant dari Cloud API melalui portal dan menyimpannya dalam berkas lokal yang hanya dapat diakses pengguna. Logout menghapus berkas sesi lokal. |
| `deploy` | Membuat aplikasi dari image atau memperbarui aplikasi yang sudah ada dengan tetap mempertahankan URL-nya. |
| `storage create` | Menyiapkan satu container PostgreSQL di jaringan internal tenant. Nama yang sama memakai kembali container dan kredensialnya. |
| `scale` | Mengubah jumlah replika sesuai kapasitas host fisik dan kuota tenant. |
| `autoscale status/events` | Melihat kebijakan yang aktif, RPS, serta riwayat replika dan container host. |
| `autoscale disable/enable` | Menjeda atau mengaktifkan kembali autoscaling dengan kebijakan provider. |
| `env` | Mengubah satu variabel lingkungan dan menerapkan perubahan ke replika. |
| `list`, `logs` | Menampilkan status, URL, image, dan penempatan replika dalam JSON, atau membaca log router dan replika aktif. |
| `delete` | Menghapus container aplikasi dan membebaskan port kampus. VM container host dapat dipakai kembali. |

## Mekanisme deploy

1. **Permintaan pelanggan.** CLI mengirim operasi beserta token tenant ke API PaaS. API memvalidasi identitas tenant, membuat job asinkron, lalu menjalankan playbook tetap [`customer-command.yml`](api/customer-command.yml). CLI memantau status job sampai hasil tersedia.
2. **Penempatan replika.** Controller menggunakan token pelanggan untuk meminta CaaS menyiapkan container host sesuai kebutuhan. Hub memilih spoke pada host fisik yang berbeda secara otomatis. Controller memeriksa `physical_host_id` sebelum menjalankan replika. Image perlu dapat ditarik oleh host dan melayani HTTP pada path `/`. Port container default adalah 80.
3. **Penerusan trafik.** Aplikasi memperoleh satu port kampus melalui router Nginx. Replika baru masuk ke konfigurasi router setelah lolos pemeriksaan HTTP. Perubahan jumlah replika dan revisi aplikasi mempertahankan URL yang sama.
4. **Rolling update.** Jika ada host fisik yang belum menjalankan replika aplikasi, controller menyiapkan dan memeriksa replika pengganti sebelum menghapus replika lama. Jika semua host fisik terpakai, controller mengganti satu replika pada satu waktu selama replika lain yang sehat masih melayani trafik. Jika pengganti gagal pada host fisik yang sama, controller mencoba memulihkan replika sebelumnya. Aplikasi dengan satu replika memerlukan satu host fisik cadangan untuk rolling update.

Deploy deklaratif memakai [`site.yml`](deploy/site.yml) untuk membaca image, port, dan jumlah replika dari `apps.yml`. Dalam mode pemeriksaan, playbook melaporkan rencana perubahan. Dalam mode apply, playbook menyesuaikan kondisi aktual dengan manifest. `tenant.yaml` mendeskripsikan sumber daya dasar IaaS, sedangkan CaaS menyediakan VM container host sesuai kebutuhan aplikasi.

<a id="customer-acceptance-test"></a>

### Kriteria penerimaan deploy

Untuk aplikasi demo dengan dua replika, URL kampus harus merespons HTTP 200 dan kedua replika harus berstatus `running` dengan dua nilai `physical_host_id` yang berbeda. URL tetap sama setelah aplikasi diperbarui atau jumlah replika diubah.

## Storage PostgreSQL

```bash
paas storage create notes
paas deploy saas <image-saas> --port 8080 --storage notes --env-file app-env.json
```

`app-env.json` adalah objek JSON dengan nilai string. Untuk VDC Notes, isi `SESSION_SECRET` dan `METRICS_TOKEN` dengan secret aplikasi. PaaS menemukan PostgreSQL milik tenant yang sedang login dan menyuntikkan `DATABASE_URL` ke replika. Deploy berikutnya memakai storage yang sama secara otomatis. Opsi `--replicas` mengatur jumlah replika saat deploy. CLI menampilkan nama database container dan statusnya tanpa mencetak kredensial.

Port PostgreSQL tersedia melalui alamat internal tenant. Rollout, scale, atau penghapusan aplikasi mempertahankan container PostgreSQL. Data bertahan saat PostgreSQL di-restart pada container yang sama. Simpan backup untuk pemulihan jika container atau host hilang.

## Autoscaling berbasis RPS

Autoscaling aktif secara bawaan setelah `paas deploy` berhasil, termasuk jika deploy pertama dilakukan akun customer biasa. Worker PaaS memperoleh token Cloud berumur pendek yang hanya berlaku untuk tenant aplikasi. Tenant tidak perlu membuat akun worker atau mengaktifkan autoscaling lebih dulu. Worker tetap berjalan setelah pelanggan logout. Aplikasi lama yang belum terdaftar akan masuk pada deploy berikutnya.

### Konfigurasi provider

[`autoscale.json`](autoscaler/autoscale.json) menentukan satu kebijakan untuk semua aplikasi yang ikut autoscaling. Ubah file ini dan restart API PaaS untuk menerapkan kebijakan baru, atau pilih file lain dengan `--autoscale-config`.

| Parameter | Bawaan | Fungsi |
| --- | --- | --- |
| `min_replicas`, `max_replicas` | `1`, `3` | Batas bawah dan atas jumlah replika. |
| `up_rps`, `down_rps` | `10`, `5` | Tambah replika saat RPS di atas ambang naik, kurangi saat di bawah ambang turun. |
| `up_windows`, `down_windows` | `2`, `3` | Jumlah sampel berturut-turut untuk memicu perubahan. |
| `interval` | `10` detik | Jeda antara sampel router. |
| `cooldown` | `60` detik | Jeda sebelum autoscaler boleh mengubah replika lagi setelah percobaan scaling. |

Scale-up memakai penempatan PaaS lintas host fisik. Scale-down menunggu router menyelesaikan koneksi lama sebelum menghapus replika. Jika scale-down otomatis CaaS aktif, add-on mengambil alih penghapusan host kosong setelah masa idle. Jika fitur itu nonaktif, autoscaler PaaS tetap memakai operasi `verify_empty=true` pada host yang ditinggalkan. [Mekanisme scale-down](../provider/scale-down/README.md)

### Autentikasi worker di sisi provider

Jalankan versi terbaru Cloud API dan PaaS. Pada instalasi standar dengan satu checkout, PaaS membuat `paas/.autoscale-worker.key` dengan mode `0600` saat startup, dan Cloud API membaca file yang sama. Jika proses memakai path berbeda, set `VDC_PAAS_AUTOSCALE_KEY_FILE` pada kedua layanan ke lokasi kunci yang sama. Token worker tidak memiliki izin admin tenant.

PaaS menyimpan status aktif/nonaktif setiap aplikasi pada `paas/.autoscale-state.json`. Gunakan `--autoscale-state /path/ke/state.json` untuk memilih lokasi persisten lain. Riwayat sampling menyimpan sampai 720 event per aplikasi di memori. Ekspor bukti uji sebelum restart atau sebelum kebijakan dinonaktifkan.

Provider juga bisa memakai akun worker yang telah disiapkan melalui `--autoscale-accounts /path/ke/accounts.json` atau `PAAS_AUTOSCALE_ACCOUNTS`. Simpan password pada file mode `0600`. Path `password_file` dihitung dari direktori JSON.

```json
{
  "tenant-paas": {
    "username": "autoscale-tenant-paas",
    "password_file": "tenant-paas.password"
  }
}
```

### Uji autoscaling di vdc-cluster dari klien

Siapkan tenant uji yang mempunyai kuota dua container host. Untuk membuktikan penambahan dan penghapusan host, mulai ketika tenant baru memakai satu host. Dari PC kampus, gunakan CLI terbaru yang diunduh dari portal dan login dengan akun customer di tenant uji.

```bash
paas deploy scale-demo nginx:alpine --replicas 1
paas autoscale status scale-demo
url=$(paas list scale-demo | jq -er '.[0].url')
curl -fsS "$url/"
```

Jika VDC Notes sudah berjalan pada tenant uji, gunakan nama aplikasinya sebagai pengganti `scale-demo`. Tunggu beberapa sampel idle, lalu beri beban ke URL aplikasi.

```bash
ab -t 180 -n 1000000 -c 8 -l "$url/" | tee ab-test.txt
```

Dari terminal klien lain, pantau `paas autoscale status scale-demo` dan lihat riwayat lewat `paas autoscale events scale-demo`. Dengan konfigurasi bawaan, cari event `scaled` dengan dua replika setelah dua sampel di atas 10 RPS. Setelah beban berhenti, tunggu cooldown dan tiga sampel di bawah 5 RPS. Cari event `scaled` dengan satu replika dan, jika host kedua kosong dan lolos verifikasi CaaS, `host-removal-complete` dengan satu host. URL harus tetap merespons HTTP 200. Simpan ringkasan ApacheBench dan data berikut untuk grafik. [Dokumentasi ApacheBench](https://httpd.apache.org/docs/2.4/programs/ab.html)

```bash
paas autoscale events scale-demo > autoscale-test.json
{
  printf 'time,rps,replicas,container_hosts\n'
  jq -r '.[] | select(.event == "sample") |
    [.time, .rps, .replicas, .container_hosts] | @csv' autoscale-test.json
} > autoscale-test.csv
curl -fsS "$url/"
```

Gunakan `paas autoscale disable scale-demo` untuk kembali mengatur replika secara manual. Pilihan ini bertahan saat redeploy dan restart, dan dapat diaktifkan kembali dengan `paas autoscale enable scale-demo`. `paas delete` menghapus status autoscaling aplikasi.

## Metering PaaS dan SaaS

`vdc_meter.py` mencatat app-hours, request router per aplikasi, dan pemakaian per pelanggan VDC Notes. [Konfigurasi dan panduan uji metering](../provider/meter/README.md#uji-metering-paas-dan-saas)

## CI/CD

### Infrastruktur provider

[Workflow infrastruktur PaaS](../.github/workflows/paas-infra.yml) berada di repo provider. Job infrastruktur berjalan pada runner GitHub Actions self-hosted berlabel `vdc`, dengan variabel `VDC_API` dan `VDC_PORTAL` serta secret `VDC_USER` dan `VDC_PASS` milik tenant infrastruktur.

- **Pull request dari repo yang sama.** Workflow memeriksa sintaks Ansible, membuat plan IaaS dengan `vdc.py`, dan meminta plan aplikasi lewat mode pemeriksaan Ansible. Hasil plan diunggah sebagai artefak dan diringkas dalam komentar PR.
- **Push ke `main` atau pemicu manual pada `main`.** Workflow menerapkan konfigurasi IaaS lalu manifest aplikasi. Setelah apply, plan IaaS harus menunjukkan bahwa tidak ada perubahan dan apply Ansible kedua harus menghasilkan `changed=0`. Smoke test memeriksa dua replika demo yang berjalan pada host fisik berbeda dan menguji akses HTTP ke URL kampus.

### Aplikasi pelanggan

[Workflow aplikasi pelanggan](customer/.github/workflows/application.yml) disiapkan untuk repo aplikasi terpisah dan dipicu oleh setiap push ke `main`. Runner self-hosted berlabel `vdc` memerlukan akses ke portal PaaS, URL kampus, GitHub, dan GHCR, serta akses ke Docker. Workflow memakai variabel `PAAS_ENDPOINT` dan secret `VDC_USER` serta `VDC_PASS` milik tenant pelanggan.

1. **CI.** Job pengujian menjalankan lint dan unit test. Job rilis berjalan setelah keduanya lulus, lalu membangun dan memublikasikan image ke GHCR dengan tag SHA commit. Image harus dapat ditarik oleh container host tenant.
2. **Staging.** Job rilis menggunakan CLI `paas` untuk deploy image ke `saas-staging`. Endpoint `/` dan `/health` harus mengembalikan HTTP 200 sebelum rilis berlanjut.
3. **Produksi.** Workflow memakai image yang sama untuk `saas`, menetapkan dua replika, lalu memeriksa bahwa keduanya berjalan pada host fisik berbeda dan kedua endpoint mengembalikan HTTP 200.
4. **Rollback.** Jika deploy atau verifikasi produksi gagal dan image produksi sebelumnya tersedia, workflow mencoba menerapkan kembali image tersebut dan memverifikasinya. Job rilis tetap berstatus gagal agar kegagalan revisi baru terlihat.
