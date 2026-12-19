# Panduan Final Project Cloud Computing

Mulai dari cluster dua laptop, lalu siapkan IaaS, layanan container, operasi provider, PaaS, dan aplikasi SaaS VDC Notes. Jalankan perintah dari root repo kecuali jika langkahnya menyebut direktori lain. Ganti `<ip_hub>` dengan alamat Wi-Fi laptop hub, dan gunakan akun serta nama tenant khusus pengujian.

## Fase 1 — Hub dan Spoke 1 via Wi-Fi

WireGuard memakai UDP `45820` pada laptop hub. VXLAN di dalam tunnel menghubungkan bridge `br-under` kedua laptop. Interface Wi-Fi tetap menjadi koneksi IP biasa.

| Laptop | Host ID | IP Wi-Fi contoh | `br-under` | WireGuard | VM |
| --- | ---: | --- | --- | --- | --- |
| Hub | 1 | `<ip_hub>` | `10.20.1.1` | `10.19.0.1` | `hub` · `10.20.0.2` |
| Spoke 1 | 2 | `10.8.76.206` | `10.20.2.1` | `10.19.0.2` | `hv201` · `10.20.2.101` |

Gunakan dua laptop Ubuntu/Debian x86-64 pada Wi-Fi privat yang mengizinkan komunikasi antarklien. Pastikan `/dev/kvm` tersedia dan nested KVM aktif (`Y` atau `1` di `/sys/module/kvm_intel/parameters/nested` atau padanannya di `kvm_amd`). Packer harus tersedia melalui `sudo` pada laptop hub. Periksa dengan `ip route` bahwa jaringan yang sudah dipakai tidak bertabrakan dengan `10.20.0.0/16` atau `10.19.0.0/24`.

Pada kedua laptop, pasang dependensi dan cek IP Wi-Fi.

```bash
sudo apt update
sudo apt install -y qemu-system-x86 qemu-utils socat iproute2 tcpdump \
  iptables iputils-ping wireguard-tools openssh-client
ip -4 -br addr
ls -l /dev/kvm
```

**Laptop hub.** Untuk instalasi baru, buka `vdc-cluster/cluster.conf` dan atur `HUB_SCHEDULABLE=no` sebelum build agar guest berjalan di spoke. Pertahankan pengaturan alamat dan MTU bawaan (`UNDERLAY_MTU=1600`). Dari root repo jalankan berikut.

```bash
cd vdc-cluster
sudo ./cluster.sh host init 1
sudo ./cluster.sh init
sudo ./cluster.sh build
sudo ./cluster.sh up
```

```bash
sudo ./cluster.sh host export vdc-host-pc2.tar --remote 2
sudo ./cluster.sh host export vdc-host-pc3.tar --remote 3
sudo ./cluster.sh host export vdc-host-pc4.tar --remote 4
sudo ./cluster.sh host export vdc-host-pc5.tar --remote 5

sudo chown "$USER:$(id -gn)" vdc-host-pc2.tar
sudo chown "$USER:$(id -gn)" vdc-host-pc3.tar
sudo chown "$USER:$(id -gn)" vdc-host-pc4.tar
sudo chown "$USER:$(id -gn)" vdc-host-pc5.tar
chmod 600 vdc-host-pc2.tar
chmod 600 vdc-host-pc3.tar
chmod 600 vdc-host-pc4.tar
chmod 600 vdc-host-pc5.tar

sudo ./cluster.sh net-up
```

Salin bundle secara privat ke direktori home pengguna di laptop Spoke 1. Bundle memuat image spoke, join token, kunci SSH lab, dan kunci WireGuard. Simpan dengan izin `600` dan jangan commit ke Git.

**Laptop Spoke 1.** Ekstrak bundle ke direktori baru. `host init` memakai IP Wi-Fi laptop hub sebagai endpoint.

```bash
sudo ./cluster.sh host init 2 --wg <ip_hub>
sudo ./cluster.sh net-up
sudo ./cluster.sh mtu-check
sudo ./cluster.sh spoke add 1
```

**Cek dari laptop hub** di `vdc-cluster/`.

```bash
sudo ./cluster.sh host remote list
sudo ./cluster.sh hubctl nodes
```

Host `2` harus punya handshake terbaru. `hub` dan `hv201` harus `Ready`. Jika handshake belum muncul, cek IP Wi-Fi hub, isolasi klien pada access point, dan UDP `45820`. Jika handshake ada tetapi `mtu-check` gagal, cek jalur VXLAN dan MTU sebelum membuat spoke. Untuk sesi berikutnya gunakan `sudo ./cluster.sh shutdown` sebelum mematikan laptop dan `sudo ./cluster.sh boot` untuk menyalakan kembali cluster. [Panduan WireGuard dan autostart](vdc-cluster/README-remote-autostart.md)

## Fase 2 — Cloud API dan portal IaaS

### Pasang dan jalankan Cloud API

Jalankan API pada laptop hub setelah `hv201` siap. Pastikan `CLOUD_TUNNELS=yes` di `vdc-cluster/cluster.conf` agar fitur Quick Tunnel tersedia.

```bash
sudo apt install -y python3-venv redis-server curl jq xorriso
(cd vdc-cluster && sudo ./cluster.sh cloud install)
(cd vdc-cluster && sudo ./cluster.sh cloud start)
(cd vdc-cluster && sudo ./cluster.sh cloud status)
(cd vdc-cluster && sudo ./cluster.sh cloud admin)
```

### Siapkan cloudflared

`cloud install` menyiapkan `vdc-cluster/state/cloud/bin/cloudflared` untuk Cloud API. Jika biner itu tersedia, lanjutkan ke pendaftaran katalog. Untuk memasang paket sistem secara manual di Debian atau Ubuntu, jalankan perintah berikut pada laptop hub. Cloud API mencari `cloudflared` di `PATH` jika salinan cluster belum tersedia. [Repositori paket resmi Cloudflare](https://pkg.cloudflare.com/index.html#any-debian-based-distribution-recommended)

```bash
sudo apt-get update
sudo apt-get install -y curl ca-certificates
sudo install -d -m 0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg \
  | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
printf '%s\n' 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' \
  | sudo tee /etc/apt/sources.list.d/cloudflared.list >/dev/null
sudo apt-get update
sudo apt-get install -y cloudflared
cloudflared --version
(cd vdc-cluster && sudo ./cluster.sh cloud restart && sudo ./cluster.sh cloud status)
```

### Daftarkan katalog dan jalankan portal

Buka Swagger di `http://<ip_hub>:36100/docs`. Ambil `access_token` akun provider dari `POST /auth/token`, lalu masukkan token saat diminta. Opsi `--with-container-host` juga membangun dan mendaftarkan `docker-alpine-322`, image VM yang sudah berisi Docker, Docker Compose, dan semua image container dalam katalog. Build pertama memerlukan internet di laptop hub dan akses `sudo` untuk mendaftarkan image ke hub. Jalankan perintah ini sebagai pengguna biasa.

```bash
read -rsp 'Token provider: ' TOKEN
printf '\n'
TOKEN="$TOKEN" ./services/catalog/apply.sh --with-container-host
unset TOKEN
```

Jalankan portal di terminal terpisah pada laptop hub dari root repo.

```bash
read -rp 'IP Wi-Fi laptop hub: ' hub_ip
python3 vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api "http://$hub_ip:36100"
```

Buka `http://<ip_hub>:8080/`. Masuk sebagai provider untuk melihat node dan membuat tenant uji. Masuk sebagai consumer tenant itu, lalu buat VM `demo-iaas` dengan flavor `lab-micro` dan image `alpine-322`. Tunggu sampai VM berstatus `running`, lalu cek inventaris dengan `(cd vdc-cluster && sudo ./cluster.sh hubctl vms)`. [Cloud API](vdc-cluster/cloud/README.md) · [Portal](vdc-portal/README.md)

## Fase 3 — Katalog layanan dan Container as a Service

Jalankan Container API di laptop hub dari root repo pada terminal tersendiri. Pastikan `docker-alpine-322` sudah terdaftar dari Fase 2. Untuk menyiapkannya pada cluster yang sudah berjalan, jalankan `./services/catalog/prepare-container-host.sh`. Perintah `--check` di bawah memeriksa koneksi ke Cloud API dan menyiapkan kunci SSH add-on. Perintah kedua menjalankan layanan di `127.0.0.1:8091`.

```bash
./services/catalog/start-containers.sh --api http://127.0.0.1:36100 --check
./services/catalog/start-containers.sh --api http://127.0.0.1:36100
```

Dari terminal lain di laptop hub, cek Container API. Lanjutkan setelah perintah ini mengembalikan HTTP 200 dengan isi `{"ok": true}`.

```bash
curl -fsS http://127.0.0.1:8091/health
```

Hentikan portal Fase 2 di terminal portal, lalu jalankan kembali dengan konfigurasi meter dan add-on container.

```bash
python3 vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api http://<ip_hub>:36100 \
  --meter-config vdc-portal/metrics.json \
  --addon containers=http://127.0.0.1:8091
```

Sebelum membuat container, cek bahwa portal bisa meneruskan request ke Container API. Jalankan dari terminal lain di laptop hub.

```bash
curl -i http://127.0.0.1:8080/addon/containers
```

Di portal provider, pilih kuota **Student** untuk menguji satu container host, atau **Developer** atau **Project** untuk menguji beberapa host. Satu container host `lab-container` memerlukan kuota kosong 1,5 GiB RAM, 2 vCPU, 15 GB disk, dan satu slot VM. Host menyisakan 1.280 MiB RAM untuk container setelah mencadangkan 256 MiB bagi Alpine dan Docker. Image di luar katalog memerlukan akses registry dari VM atau arsip image di cache add-on.

Di portal consumer, buka **Containers → Run a container** dan pilih `nginx:alpine`, flavor `ctr-micro`, serta container port `80`. Pilih akses kampus jika ingin menguji dari laptop lain dan kuota port tersedia. Pastikan job selesai, container berstatus `running`, dan halaman Nginx bisa dibuka dari jaringan yang sesuai dengan mode aksesnya. [Katalog layanan](services/catalog/README.md) · [Container API](vdc-containers/README.md)

## Fase 4 — Metering dan operasi provider

### 4.1 Metering dan tagihan

Cloud API menagih jam VM yang memakai flavor di `services/catalog/flavors.json`. Meter tambahan mencatat Rp25 per vCPU-hour yang dialokasikan ke container berjalan dan Rp10 per tunnel-hour terbuka. Dengan Cloud API, Container API, dan portal dari Fase 3 aktif, jalankan perintah berikut dari root repo. Siapkan akun provider untuk meter dan masukkan nama akun yang dipakai.

```bash
read -rp 'Akun provider untuk meter: ' VDC_METER_USER
read -rsp 'Password meter: ' VDC_METER_PASSWORD
printf '\n'
export VDC_METER_USER VDC_METER_PASSWORD


python3 vdc-portal/vdc_meter.py --check --tenant test
python3 vdc-portal/vdc_meter.py
```

Biarkan satu proses meter tambahan aktif. `--check` mengestimasi biaya untuk satu interval dari kondisi saat ini dan menampilkan total bulan berjalan yang sudah tercatat. Hanya proses meter yang menyimpan sampel tambahan untuk invoice. Portal dan meter harus memakai file konfigurasi yang sama. Di portal tenant, buka **Billing → Reports** untuk melihat pemakaian atau **Billing → Invoices** untuk melihat jumlah vCPU-hour container dan tunnel-hour per bulan. Buka detail invoice untuk melihat pemakaian, tarif, biaya setiap sumber daya, dan CSV dalam `IDR`. Sampel bawaan diambil setiap lima menit dan periode tagihan memakai UTC. [Metering dan billing smoke test](services/catalog/README.md#billing-and-metering)

### 4.2 Akses web publik dengan Cloudflare Quick Tunnel

Gunakan Quick Tunnel untuk mendemokan satu layanan HTTP dari VM tenant ke perangkat di luar jaringan kampus. Cloud API menjalankan `cloudflared` pada laptop hub dan meneruskan permintaan dari URL HTTPS sementara ke IP privat guest. Gunakan halaman uji tanpa data sensitif karena siapa pun yang memperoleh URL dapat membukanya. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

1. **Siapkan tenant uji.** Pastikan Cloud API dan [cloudflared dari Fase 2](#siapkan-cloudflared) siap. Di portal provider, beri tenant uji minimal satu slot tunnel. Profil **Developer** menyediakan satu slot dan **Project** menyediakan dua.
2. **Jalankan halaman uji.** Di portal consumer, daftarkan kunci SSH sebelum membuat VM `demo-tunnel` dengan flavor `lab-basic` dan image `debian-12`. Setelah VM `running`, masuk dengan perintah SSH dari halaman **Connect**. Jalankan ini **di dalam VM** dan biarkan proses aktif selama pengujian.

   ```bash
   mkdir -p ~/tunnel-demo
   printf 'VDC Phase 4 tunnel OK\n' > ~/tunnel-demo/index.html
   python3 -m http.server 8080 --bind 0.0.0.0 --directory ~/tunnel-demo
   ```

3. **Buka tunnel.** Di portal consumer, pilih **Tunnels → Publish a port**, pilih `demo-tunnel`, protokol `http`, port `8080`, dan durasi `1` jam. Sebagai cara lain, dari root repo pada laptop hub gunakan token consumer dari `POST /auth/token` dan jalankan perintah berikut.

   ```bash
   export VDC_API=http://127.0.0.1:36100
   read -rsp 'Token consumer: ' TOKEN
   printf '\n'
   export TOKEN
   ./services/catalog/tunnel.sh open demo-tunnel 8080 1
   ```

4. **Uji dan cek meter.** Salin nilai `url` dari hasil pembukaan tunnel. Buka URL di perangkat yang memakai data seluler. Halaman harus menampilkan `VDC Phase 4 tunnel OK`. Di portal, buka **Tunnels** untuk melihat port, masa berlaku, dan tarif per jam. Biarkan tunnel terbuka hingga meter Fase 4.1 mengambil sampel berikutnya. Di portal tenant, buka **Billing → Invoices** dan pilih bulan berjalan. Satu tunnel terbuka selama satu sampel lima menit menambah sekitar 0,0833 tunnel-hour dan Rp0,8333 pada baris **Public tunnels**.
5. **Tutup tunnel.** Gunakan tombol **Close tunnel** di portal, atau jalankan `./services/catalog/tunnel.sh list` untuk menemukan `id` lalu `./services/catalog/tunnel.sh close ID`. Pastikan ID hilang dari daftar dan URL publik berhenti menyajikan halaman. Setelah itu hentikan proses HTTP di VM dengan `Ctrl+C` dan jalankan `unset TOKEN` pada terminal laptop hub.

Jika URL belum merespons, periksa `curl -fsS http://IP_PRIVAT_VM:8080/` dari laptop hub untuk memastikan halaman dapat dijangkau. Jika origin merespons tetapi tunnel gagal, cek log di `vdc-cluster/state/cloud/tunnels/`. Cloudflared memerlukan akses keluar ke Cloudflare pada UDP `7844` untuk QUIC atau TCP `7844` untuk HTTP/2. Jika jaringan hanya mengizinkan TCP pada port tersebut, atur `CLOUD_TUNNEL_PROTOCOL=http2` lalu restart Cloud API. [Panduan firewall Cloudflare](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/)

### 4.3–4.4 Scale-down dan pemulihan spoke

1. Gunakan [runbook provider](provider/runbook.md) untuk menambah spoke dan onboarding tenant. Verifikasi status `Ready`, kapasitas, dan akses layanan dari akun tenant.
2. Kurangi replika workload dahulu. Dengan `TOKEN` provider atau consumer yang sesuai di environment, jalankan `./services/catalog/scale-down.sh --tenant tenant-a` dari root repo untuk melihat kandidat. Setelah memastikan host kosong dan sehat, jalankan mode `--apply NAMA_HOST` pada host tersebut. Konfirmasi job `finished`, VM hilang dari inventaris, dan aplikasi yang tersisa masih merespons.
3. Untuk pemeliharaan terencana, pindahkan atau bangun ulang guest di spoke lain setelah menyiapkan kapasitas dan cadangan. Setelah jumlah guest nol, lakukan `lab-agent leave` lalu hentikan spoke dari laptop pemiliknya. Saat kembali, nyalakan VM yang sama, jalankan `lab-agent join`, lalu cek `Ready` dari laptop hub.
4. Saat koneksi terputus sementara, pertahankan disk dan registrasi guest. Periksa handshake dan pulihkan spoke yang sama. Jika disk hilang permanen, isolasi spoke lama, pulihkan workload dari manifest dan cadangan ke spoke pengganti, lalu verifikasi URL layanan. Ikuti urutan pembersihan registrasi dan pemulihan pada [runbook provider](provider/runbook.md#5-unplanned-loss-and-recovery).

## Fase 5 — Test Acceptance

## Fase 6 — PaaS dan pipeline aplikasi

Gunakan Cloud API dan Container API dari fase sebelumnya. Untuk demo dua replika, siapkan dua spoke `Ready` pada dua host fisik berbeda. Dua VM `lab-container` memerlukan kuota kosong 3 GiB RAM, 4 vCPU, 30 GB disk, dan dua slot VM. Sisakan satu port kampus untuk router aplikasi.

### Jalankan API PaaS dan portal

**Terminal PaaS di laptop hub.** Siapkan environment Python dan pasang dependensi sekali.

```bash
python3 -m venv iac-lab/paas/.venv
iac-lab/paas/.venv/bin/python -m pip install -r iac-lab/paas/requirements.txt
```

Masukkan URL portal yang dipakai consumer, misalnya `http://<ip_hub>:8080` atau URL HTTPS reverse proxy. Biarkan API PaaS berjalan di terminal ini.

```bash
read -rp 'URL portal consumer: ' portal_url
iac-lab/paas/.venv/bin/python iac-lab/paas/server.py --public-url "$portal_url"
```

**Terminal portal di laptop hub.** Hentikan portal Fase 3 dengan `Ctrl+C`, lalu jalankan kembali dengan add-on PaaS dan konfigurasi meter yang sama.

```bash
read -rp 'IP Wi-Fi laptop hub: ' hub_ip
python3 vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api "http://$hub_ip:36100" \
  --meter-config vdc-portal/metrics.json \
  --addon containers=http://127.0.0.1:8091 \
  --addon paas=http://127.0.0.1:8093
```

### Pasang CLI consumer

Di klien yang bisa menjangkau portal dan URL aplikasi kampus, siapkan Python 3, `curl`, dan `jq`. Masukkan URL portal yang sama seperti di terminal PaaS. Cek endpoint kesehatan sebelum mengunduh CLI, lalu login dengan akun consumer tenant uji.

```bash
read -rp 'URL portal consumer: ' portal_url
portal_url="${portal_url%/}"
curl -fsS "$portal_url/addon/paas/health"
mkdir -p "$HOME/.local/bin"
curl -fsS "$portal_url/addon/paas/client" -o "$HOME/.local/bin/paas"
chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"
paas login "$portal_url"
```

### Deploy dan periksa dua replika

Di terminal klien yang sama, deploy Nginx, naikkan jumlah replika, lalu tampilkan penempatannya.

```bash
paas deploy demo nginx:alpine
paas scale demo 2
paas list demo | jq '.[0] | {url, replicas}'
```

Pastikan kedua replika `running` dengan `physical_host_id` berbeda. Uji URL yang ditampilkan dan simpan hasil HTTP 200 bersama JSON tadi.

```bash
demo_url=$(paas list demo | jq -er '.[0].url')
curl -fsS --max-time 15 -o /dev/null -w 'HTTP %{http_code}\n' "$demo_url/"
```

Gunakan tenant terpisah untuk demo CLI dan masing-masing pipeline. Jika kapasitas terbatas, jalankan demo secara bergantian. Setelah pengujian, hapus aplikasi uji dengan `paas delete demo` dan bebaskan container host kosong sesuai Fase 4. [Uji penerimaan PaaS](iac-lab/paas/README.md#customer-acceptance-test)

### Verifikasi dua pipeline

| Pipeline | Konfigurasi | Hasil yang dicek |
| --- | --- | --- |
| [Infrastruktur provider](.github/workflows/paas-infra.yml) | Runner `vdc`, variabel `VDC_API` dan `VDC_PORTAL`, secret `VDC_USER` dan `VDC_PASS` untuk tenant infrastruktur | PR dari repo yang sama menampilkan plan. Merge ke `main` menjalankan apply dan cek `changed=0` pada apply kedua. URL kampus menjawab dan replika tersebar pada dua host fisik. |
| [Aplikasi customer](iac-lab/paas/customer/.github/workflows/application.yml) | Repo aplikasi terpisah, runner `vdc`, variabel `PAAS_ENDPOINT`, secret `VDC_USER` dan `VDC_PASS` untuk tenant customer, serta image GHCR yang dapat di-pull oleh container host | Push ke `main` menjalankan lint, unit test, publikasi image bertag commit, lalu deploy staging dan produksi. `/` dan `/health` harus merespons. Bila rollout produksi gagal dan ada rilis sebelumnya, workflow mengembalikan image sebelumnya. |

Catat hasil HTTP dari klien kampus, dua `physical_host_id`, plan pull request, dan rekap apply kedua sebagai bukti verifikasi. [Panduan pipeline PaaS](iac-lab/paas/README.md#cicd)

Latihan IaC tersedia di panduan lab untuk [plan dan apply tiga VM](iac-lab/README.md#the-declarative-way-say-what), [MySQL, situs web, dan phpMyAdmin](iac-lab/README.md#example-3-a-database-and-a-website-bash-vs-ansible), serta [CI/CD IaaS](iac-lab/README.md#example-4-cicd-for-example-3).

## Fase 7 — SaaS VDC Notes

VDC Notes adalah aplikasi Next.js untuk mencatat dengan akun pelanggan yang terpisah. Router PaaS meneruskan trafik ke replika aplikasi, dan PostgreSQL 16 menyimpan akun serta catatan. Gunakan akun consumer tenant SaaS untuk deploy. Pelanggan membuat akun sendiri melalui aplikasi.

### Deploy awal melalui CLI

Gunakan klien dan CLI `paas` dari Fase 6. Siapkan `curl`, `jq`, dan `openssl`. Gunakan image VDC Notes bertag SHA commit dari tahap publish workflow di bawah. Tenant memerlukan akses internet agar container host bisa menarik image, serta satu port kampus untuk aplikasi. Dari root repo, masukkan URL portal dan kredensial consumer tenant SaaS.

```bash
export PATH="$HOME/.local/bin:$PATH"
read -rp 'URL portal consumer: ' VDC_PORTAL
read -rp 'Username tenant SaaS: ' VDC_USER
read -rsp 'Password tenant SaaS: ' VDC_PASS
printf '\n'
export VDC_PORTAL VDC_USER VDC_PASS
```

Buat storage internal `notes` melalui PaaS. Kemudian masukkan referensi image lengkap, misalnya `ghcr.io/<owner>/<repo>/saas:<commit-sha>`.

```bash
bash application/deploy/setup-database.sh
read -rp 'Image VDC Notes: ' notes_image
bash application/deploy/deploy.sh saas "$notes_image"
```

Skrip menyiapkan satu replika pada port 8080, meminta PaaS menyuntikkan `DATABASE_URL`, dan memeriksa `/` serta `/health`. Skrip menyimpan secret sesi dan token metering di `application/deploy/.secrets/`. Versi produksi yang dibuat pertama kali lewat pipeline memakai dua replika. Jika produksinya berawal dari deploy manual satu replika, jalankan `paas scale saas 2` saat tersedia dua host fisik agar rilis berikutnya mengikuti jumlah replika itu. [Panduan deploy VDC Notes](application/README.md#6-tutorial-deploy-ke-cloud-sendiri-vdc-paas)

### Verifikasi isolasi dua pelanggan

Di klien yang bisa mengakses URL kampus, jalankan pengujian dengan dua akun baru pada tenant uji.

```bash
notes_url=$(paas list saas | jq -er '.[0].url')
python3 application/tests/check_isolation.py "$notes_url"
```

Hasil `PASS` berarti PostgreSQL sehat, masing-masing akun hanya melihat catatannya, dan percobaan membaca, mengubah, atau menghapus catatan akun lain mendapat HTTP 404.

### Rilis staging dan produksi

Gunakan workflow [Notes SaaS](.github/workflows/notes-saas.yml) di repo ini. Siapkan runner Linux self-hosted berlabel `vdc` dengan Docker, akses ke GHCR, portal PaaS, dan URL kampus. Buat GitHub Environments `notes-staging` dan `notes-production`, lalu isi pengaturan berikut untuk masing-masing environment.

| Jenis | Nama | Isi |
| --- | --- | --- |
| Variable | `PAAS_ENDPOINT` | URL portal yang bisa dijangkau runner |
| Secret | `VDC_USER`, `VDC_PASS` | Kredensial consumer tenant tujuan |
| Secret | `SESSION_SECRET` | Secret sesi yang stabil, minimal 32 karakter |
| Secret | `METRICS_TOKEN` | Token tetap untuk meter SaaS |

1. Pull request ke `main` menjalankan lint, pengecekan tipe, dan unit test. Push ke `main` yang lulus tes memublikasikan image bertag SHA commit ke GHCR. Pastikan package bisa ditarik secara anonim oleh container host.
2. Staging menggunakan aplikasi `saas-staging` dan storage `notes-stage`. Pipeline memeriksa respons HTTP 200 pada `/health` dan `/login`.
3. Produksi menggunakan aplikasi `saas`, storage `notes`, dan image yang sama dengan staging. Pipeline memeriksa URL dan image tiap replika. Jika ada lebih dari satu replika, setiap replika harus berjalan di host fisik berbeda. Jika rollout atau verifikasi gagal dan ada revisi sebelumnya, pipeline mencoba memulihkan image sebelumnya.

Jika pipeline melanjutkan deploy manual pada tenant yang sama, gunakan secret yang sudah aktif dan pastikan staging memiliki storage sendiri. Simpan hasil workflow, SHA image produksi, dan hasil pengecekan `/health` sebagai bukti. [Konfigurasi dan verifikasi pipeline](application/README.md#pipeline-cicd-fase-7-poin-2)

### Cadangan dan metering

Dengan kredensial tenant SaaS yang sama, jalankan `bash application/deploy/backup.sh` dari root repo untuk menyimpan dump PostgreSQL ke `application/deploy/backups/`. Ikuti prosedur pemulihan jika spoke yang menampung database hilang. Untuk memantau jumlah request, catatan, dan pemakaian storage per pelanggan, hubungkan endpoint `/api/metrics/usage` ke meter dengan `METRICS_TOKEN`. [Prosedur backup dan pemulihan](application/README.md#7-backup--recovery-saat-spoke-hilang) · [Konfigurasi meter SaaS](vdc-portal/README.md#uji-metering-paas-dan-saas)
