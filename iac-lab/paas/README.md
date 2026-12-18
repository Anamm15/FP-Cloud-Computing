# VDC PaaS

VDC PaaS menjalankan aplikasi HTTP dari image container di dalam tenant. Setiap aplikasi memiliki satu router Nginx dan satu URL yang dapat diakses dari jaringan kampus. Router meneruskan trafik ke replika melalui port internal tenant.

## Jenis CLI

| CLI | Pengguna | Fungsi |
| --- | --- | --- |
| [`paas`](client/paas) | Pelanggan dan pipeline aplikasi | CLI Python yang mengirim operasi aplikasi ke API PaaS melalui portal provider. |
| [`controller.py`](controller.py) | Provider dan Ansible | CLI internal yang mengelola aplikasi lewat API CaaS. Mode `request` menangani operasi pelanggan. Mode `plan` dan `apply` merekonsiliasi aplikasi dari [`apps.yml`](apps.yml). |
| [`vdc.py`](../vdc.py) | Provider dan pipeline infrastruktur | CLI IaC untuk membandingkan dan menerapkan konfigurasi dasar IaaS tenant dari [`tenant.yaml`](tenant.yaml). |

CLI pelanggan menyediakan operasi berikut.

| Perintah | Fungsi |
| --- | --- |
| `login`, `logout` | Memperoleh token tenant dari Cloud API melalui portal dan menyimpannya dalam berkas lokal yang hanya dapat diakses pengguna. Logout menghapus berkas sesi lokal. |
| `deploy` | Membuat aplikasi dari image atau memperbarui aplikasi yang sudah ada dengan tetap mempertahankan URL-nya. |
| `storage create` | Menyiapkan satu container PostgreSQL di jaringan internal tenant. Nama yang sama memakai kembali container dan kredensialnya. |
| `scale` | Mengubah jumlah replika sesuai kapasitas host fisik dan kuota tenant. |
| `env` | Mengubah satu variabel lingkungan dan menerapkan perubahan ke replika. |
| `list`, `logs` | Menampilkan status, URL, image, dan penempatan replika dalam JSON, atau membaca log router dan replika aktif. |
| `delete` | Menghapus container aplikasi dan membebaskan port kampus. VM container host dapat dipakai kembali. |

## Mekanisme deploy

1. **Permintaan pelanggan.** CLI mengirim operasi beserta token tenant ke API PaaS. API memvalidasi identitas tenant, membuat job asinkron, lalu menjalankan playbook tetap [`customer-command.yml`](customer-command.yml). CLI memantau status job sampai hasil tersedia.
2. **Penempatan replika.** Controller menggunakan token pelanggan untuk meminta CaaS menyiapkan container host sesuai kebutuhan. Hub memilih spoke pada host fisik yang berbeda secara otomatis. Controller memeriksa `physical_host_id` sebelum menjalankan replika. Image perlu dapat ditarik oleh host dan melayani HTTP pada path `/`. Port container default adalah 80.
3. **Penerusan trafik.** Aplikasi memperoleh satu port kampus melalui router Nginx. Replika baru masuk ke konfigurasi router setelah lolos pemeriksaan HTTP. Perubahan jumlah replika dan revisi aplikasi mempertahankan URL yang sama.
4. **Rolling update.** Jika ada host fisik yang belum menjalankan replika aplikasi, controller menyiapkan dan memeriksa replika pengganti sebelum menghapus replika lama. Jika semua host fisik terpakai, controller mengganti satu replika pada satu waktu selama replika lain yang sehat masih melayani trafik. Jika pengganti gagal pada host fisik yang sama, controller mencoba memulihkan replika sebelumnya. Aplikasi dengan satu replika memerlukan satu host fisik cadangan untuk rolling update.

Deploy deklaratif memakai [`site.yml`](site.yml) untuk membaca image, port, dan jumlah replika dari `apps.yml`. Dalam mode pemeriksaan, playbook melaporkan rencana perubahan. Dalam mode apply, playbook menyesuaikan kondisi aktual dengan manifest. `tenant.yaml` mendeskripsikan sumber daya dasar IaaS, sedangkan CaaS menyediakan VM container host sesuai kebutuhan aplikasi.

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

Provider menjalankan satu proses `autoscaler.py` per aplikasi dengan akun consumer tenant aplikasi. Loop membaca penghitung kumulatif `stub_status` dari port loopback di dalam router Nginx. RPS dihitung dari selisih jumlah request dan waktu antar-sampel. Loop mengurangi satu request scrape miliknya. Probe HTTP internal lain yang mengenai router juga tercatat pada penghitung Nginx. [Dokumentasi Nginx stub_status](https://nginx.org/en/docs/http/ngx_http_stub_status_module.html)

Secara default loop mengambil sampel setiap 10 detik, menambah satu replika setelah dua sampel berturut-turut di atas 30 RPS, dan mengurangi satu replika setelah tiga sampel di bawah 10 RPS. Batas default adalah 1–2 replika dan cooldown 60 detik setelah percobaan scaling. Sampel pertama dan sampel setelah router restart hanya menjadi pembanding. Jalankan `python iac-lab/paas/autoscaler.py --help` untuk melihat pengaturannya.

Scale-up memakai penempatan PaaS lintas host fisik dan menunggu replika baru lolos pemeriksaan HTTP sebelum memasukkannya ke router. Scale-down memeriksa replika yang akan dipertahankan, mengalihkan request baru, lalu menunggu koneksi lama selesai sebelum menghapus replika. Setelah itu loop hanya memeriksa host yang ditinggalkan replika tadi. Jika inventaris CaaS kosong, loop meminta penghapusan lewat operasi `verify_empty=true` yang sama dengan prosedur scale-down manual. CaaS memverifikasi container dan volume Docker sebelum menghapus VM. [Runbook scale-down](../../provider/runbook.md#3-scale-down-an-empty-container-host)

### Uji autoscaling di vdc-cluster

1. **Siapkan tenant uji.** Gunakan spoke `Ready` pada dua host fisik dan kuota dua VM container host. Jalankan provider PaaS dan CaaS versi terbaru. Dari CLI consumer, deploy aplikasi uji dengan satu replika. Gunakan tenant yang hanya punya satu host awal jika ingin membuktikan penambahan VM, karena PaaS akan menggunakan kembali host siap pakai yang sudah tersedia. Untuk menguji SaaS, gunakan [alur deploy VDC Notes](../../application/README.md#6-tutorial-deploy-ke-cloud-sendiri-vdc-paas) dengan satu replika dan ganti nama aplikasi pada langkah berikut. Jika aplikasinya sudah ada, jalankan deploy ulang dengan image aktif untuk memasang konfigurasi metrik pada router.

   ```bash
   paas deploy scale-demo nginx:alpine --replicas 1
   paas list scale-demo
   ```

2. **Jalankan loop di host provider dari root repo.** Gunakan kredensial tenant uji pada `VDC_USER` dan `VDC_PASS`. `VDC_PORTAL` menunjuk ke origin CaaS atau portal yang meneruskan add-on CaaS.

   ```bash
   export VDC_API=http://127.0.0.1:36100
   export VDC_PORTAL=http://127.0.0.1:8091
   export VDC_USER='<username-consumer>'
   read -rsp 'Password tenant: ' VDC_PASS; printf '\n'
   export VDC_PASS

   iac-lab/paas/.venv/bin/python iac-lab/paas/autoscaler.py scale-demo \
     --min-replicas 1 --max-replicas 2 --up-rps 20 --down-rps 5 \
     --interval 5 --up-windows 2 --down-windows 3 --cooldown 20 \
     | tee autoscale-test.jsonl
   ```

3. **Berikan beban dari PC kampus yang bisa membuka URL aplikasi.** Biarkan loop merekam beberapa sampel awal dengan satu replika terlebih dahulu. Jalankan `ab` pada URL aplikasi uji. Untuk VDC Notes, ganti `scale-demo` dengan nama aplikasi SaaS.

   ```bash
   url=$(paas list scale-demo | jq -er '.[0].url')
   ab -t 180 -n 1000000 -c 8 -l "$url/"
   paas list scale-demo | jq '.[0] | {url, replicas}'
   ```

   Cari dua sampel di atas 20 RPS dan event `scaled` dengan `replicas: 2`. `paas list` harus menunjukkan dua replika `running` pada host fisik berbeda dengan URL yang sama. Penyiapan host baru dapat memerlukan beberapa menit. [Dokumentasi ApacheBench](https://httpd.apache.org/docs/2.4/programs/ab.html)

4. **Hentikan beban dan verifikasi scale-down.** Biarkan loop berjalan hingga cooldown selesai dan tercatat tiga sampel di bawah 5 RPS. Event `scaled` berikutnya harus menunjukkan satu replika. Jika host yang ditinggalkan kosong dan lolos verifikasi, event `host-removal-complete` menunjukkan jumlah host yang berkurang. Konfirmasi perubahan pada inventaris *Container hosts* dan VM tenant, lalu cek `curl -fsS "$url/"`. Untuk SaaS, cek juga `curl -fsS "$url/health"`. Jika host masih menjalankan workload lain, jumlah host tetap. Jika tercatat `host-removal-failed`, periksa job CaaS dan ikuti prosedur pada runbook.

5. **Simpan hasil uji.** Setelah kedua transisi tercatat, hentikan loop dengan Ctrl+C. Log JSONL berisi waktu, RPS, replika, dan jumlah container host. Buat CSV untuk membandingkan ketiga metrik itu dari sampel yang sama.

   ```bash
   { printf 'time,rps,replicas,container_hosts\n'
     jq -r 'select(.event == "sample") | [.time, .rps, .replicas, .container_hosts] | @csv' autoscale-test.jsonl
   } > autoscale-test.csv
   ```

## Metering PaaS dan SaaS

`vdc_meter.py` mencatat app-hours, request router per aplikasi, dan pemakaian per pelanggan VDC Notes. [Konfigurasi dan panduan uji metering](../../vdc-portal/README.md#uji-metering-paas-dan-saas)

## CI/CD

### Infrastruktur provider

[Workflow infrastruktur PaaS](../../.github/workflows/paas-infra.yml) berada di repo provider. Job infrastruktur berjalan pada runner GitHub Actions self-hosted berlabel `vdc`, dengan variabel `VDC_API` dan `VDC_PORTAL` serta secret `VDC_USER` dan `VDC_PASS` milik tenant infrastruktur.

- **Pull request dari repo yang sama.** Workflow memeriksa sintaks Ansible, membuat plan IaaS dengan `vdc.py`, dan meminta plan aplikasi lewat mode pemeriksaan Ansible. Hasil plan diunggah sebagai artefak dan diringkas dalam komentar PR.
- **Push ke `main` atau pemicu manual pada `main`.** Workflow menerapkan konfigurasi IaaS lalu manifest aplikasi. Setelah apply, plan IaaS harus menunjukkan bahwa tidak ada perubahan dan apply Ansible kedua harus menghasilkan `changed=0`. Smoke test memeriksa dua replika demo yang berjalan pada host fisik berbeda dan menguji akses HTTP ke URL kampus.

### Aplikasi pelanggan

[Workflow aplikasi pelanggan](customer/.github/workflows/application.yml) disiapkan untuk repo aplikasi terpisah dan dipicu oleh setiap push ke `main`. Runner self-hosted berlabel `vdc` memerlukan akses ke portal PaaS, URL kampus, GitHub, dan GHCR, serta akses ke Docker. Workflow memakai variabel `PAAS_ENDPOINT` dan secret `VDC_USER` serta `VDC_PASS` milik tenant pelanggan.

1. **CI.** Job pengujian menjalankan lint dan unit test. Job rilis berjalan setelah keduanya lulus, lalu membangun dan memublikasikan image ke GHCR dengan tag SHA commit. Image harus dapat ditarik oleh container host tenant.
2. **Staging.** Job rilis menggunakan CLI `paas` untuk deploy image ke `saas-staging`. Endpoint `/` dan `/health` harus mengembalikan HTTP 200 sebelum rilis berlanjut.
3. **Produksi.** Workflow memakai image yang sama untuk `saas`, menetapkan dua replika, lalu memeriksa bahwa keduanya berjalan pada host fisik berbeda dan kedua endpoint mengembalikan HTTP 200.
4. **Rollback.** Jika deploy atau verifikasi produksi gagal dan image produksi sebelumnya tersedia, workflow mencoba menerapkan kembali image tersebut dan memverifikasinya. Job rilis tetap berstatus gagal agar kegagalan revisi baru terlihat.
