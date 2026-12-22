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

**Laptop hub.** Untuk instalasi baru, buka [`provider/cluster.conf`](provider/cluster.conf) dan atur `HUB_SCHEDULABLE=no` sebelum build agar guest berjalan di spoke. Pertahankan pengaturan alamat dan MTU bawaan (`UNDERLAY_MTU=1500` dan `TENANT_MTU=1450`). Dari root repo jalankan berikut.

```bash
cd cloud2023/vdc-cluster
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

**Cek dari laptop hub** di `cloud2023/vdc-cluster/`.

```bash
sudo ./cluster.sh host remote list
sudo ./cluster.sh hubctl nodes
```

Host `2` harus punya handshake terbaru. `hub` dan `hv201` harus `Ready`. Jika handshake belum muncul, cek IP Wi-Fi hub, isolasi klien pada access point, dan UDP `45820`. Jika handshake ada tetapi `mtu-check` gagal, cek jalur VXLAN dan MTU sebelum membuat spoke. Untuk sesi berikutnya gunakan `sudo ./cluster.sh shutdown` sebelum mematikan laptop dan `sudo ./cluster.sh boot` untuk menyalakan kembali cluster. [Panduan WireGuard dan autostart](cloud2023/vdc-cluster/README-remote-autostart.md)

## Fase 2 — Cloud API dan portal IaaS

### Pasang dan jalankan Cloud API

Jalankan API pada laptop hub setelah `hv201` siap. Pastikan `CLOUD_TUNNELS=yes` di `provider/cluster.conf` agar fitur Quick Tunnel tersedia.

```bash
sudo apt install -y python3-venv redis-server curl jq xorriso
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud install)
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud start)
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud status)
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud admin)
```

### Siapkan cloudflared

`cloud install` menyiapkan `cloud2023/vdc-cluster/state/cloud/bin/cloudflared` untuk Cloud API. Jika biner itu tersedia, lanjutkan ke pendaftaran katalog. Untuk memasang paket sistem secara manual di Debian atau Ubuntu, jalankan perintah berikut pada laptop hub. Cloud API mencari `cloudflared` di `PATH` jika salinan cluster belum tersedia. [Repositori paket resmi Cloudflare](https://pkg.cloudflare.com/index.html#any-debian-based-distribution-recommended)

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
(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud restart && sudo ./cluster.sh cloud status)
```

### Daftarkan katalog dan jalankan portal

Buka Swagger di `http://<ip_hub>:36100/docs`. Ambil `access_token` akun provider dari `POST /auth/token`, lalu masukkan token saat diminta. Opsi `--with-container-host` juga membangun dan mendaftarkan `dock-alpine-322`, image VM yang sudah berisi Docker, Docker Compose, dan semua image container dalam katalog. Build pertama memerlukan internet di laptop hub dan akses `sudo` untuk mendaftarkan image ke hub. Jalankan perintah ini sebagai pengguna biasa.

```bash
read -rsp 'Token provider: ' TOKEN
printf '\n'
TOKEN="$TOKEN" ./provider/catalog/scripts/apply.sh --with-container-host
unset TOKEN
```

Jalankan portal di terminal terpisah pada laptop hub dari root repo.

```bash
read -rp 'IP Wi-Fi laptop hub: ' hub_ip
python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api "http://$hub_ip:36100"
```

Buka `http://<ip_hub>:8080/`. Masuk sebagai provider untuk melihat node dan membuat tenant uji. Masuk sebagai consumer tenant itu, lalu buat VM `demo-iaas` dengan flavor `lab-micro` dan image `alpine-322`. Tunggu sampai VM berstatus `running`, lalu cek inventaris dengan `(cd cloud2023/vdc-cluster && sudo ./cluster.sh hubctl vms)`. [Cloud API](cloud2023/vdc-cluster/cloud/README.md) · [Portal](cloud2023/vdc-portal/README.md)

## Fase 3 — Katalog layanan dan Container as a Service

Pastikan image `dock-alpine-322` sudah terdaftar dari Fase 2. Jika image belum terdaftar, jalankan perintah berikut dari root repo di laptop hub. Packer memakai `xorriso` untuk membuat CD cloud-init saat membangun image. Skrip persiapan dijalankan sebagai pengguna biasa dan memanggil `sudo` saat perlu mengakses hub.

```bash
sudo apt install -y xorriso
./provider/catalog/scripts/prepare-container-host.sh
```

Jalankan Container API di laptop hub dari root repo pada terminal tersendiri. Perintah `--check` di bawah memeriksa koneksi ke Cloud API dan menyiapkan kunci SSH add-on. Perintah kedua menjalankan layanan di `127.0.0.1:8091`.

```bash
./provider/catalog/scripts/start-containers.sh --api http://127.0.0.1:36100 --check
./provider/catalog/scripts/start-containers.sh --api http://127.0.0.1:36100
```

Dari terminal lain di laptop hub, cek Container API. Lanjutkan setelah perintah ini mengembalikan HTTP 200 dengan isi `{"ok": true}`.

```bash
curl -fsS http://127.0.0.1:8091/health
```

Hentikan portal Fase 2 di terminal portal, lalu jalankan kembali dengan konfigurasi meter dan add-on container.

```bash
python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api http://<ip_hub>:36100 \
  --meter-config provider/meter/metrics.json \
  --addon containers=http://127.0.0.1:8091
```

Sebelum membuat container, cek bahwa portal bisa meneruskan request ke Container API. Jalankan dari terminal lain di laptop hub.

```bash
curl -i http://127.0.0.1:8080/addon/containers
```

Di portal provider, pilih kuota **Student** untuk menguji satu container host, atau **Developer** atau **Project** untuk menguji beberapa host. Satu container host `lab-container` memerlukan kuota kosong 1,5 GiB RAM, 2 vCPU, 15 GB disk, dan satu slot VM. Host menyisakan 1.280 MiB RAM untuk container setelah mencadangkan 256 MiB bagi Alpine dan Docker. Image di luar katalog memerlukan akses registry dari VM atau arsip image di cache add-on.

Di portal consumer, buka **Containers → Run a container** dan pilih `nginx:alpine`, flavor `ctr-micro`, serta container port `80`. Pilih akses kampus jika ingin menguji dari laptop lain dan kuota port tersedia. Pastikan job selesai, container berstatus `running`, dan halaman Nginx bisa dibuka dari jaringan yang sesuai dengan mode aksesnya. [Katalog layanan](provider/catalog/README.md) · [Container API](cloud2023/vdc-containers/README.md)

## Fase 4 — Metering dan operasi provider

### 4.1 Metering dan tagihan

Cloud API menagih jam VM yang memakai flavor di `provider/catalog/vm/flavors.json`. Meter tambahan mencatat Rp25 per vCPU-hour yang dialokasikan ke container berjalan dan Rp10 per tunnel-hour terbuka. Dengan Cloud API, Container API, dan portal dari Fase 3 aktif, jalankan perintah berikut dari root repo. Siapkan akun provider untuk meter dan masukkan nama akun yang dipakai.

```bash
read -rp 'Akun provider untuk meter: ' VDC_METER_USER
read -rsp 'Password meter: ' VDC_METER_PASSWORD
printf '\n'
export VDC_METER_USER VDC_METER_PASSWORD


python3 provider/meter/vdc_meter.py --check --tenant test
python3 provider/meter/vdc_meter.py
```

Untuk mengaktifkan metering durasi pada deployment yang sudah berjalan, restart Cloud API dengan `(cd cloud2023/vdc-cluster && sudo ./cluster.sh cloud restart)`, lalu restart Container API dan portal dengan perintah Fase 3. Jalankan meter dengan akun provider seperti di atas dan biarkan satu proses meter aktif.

Container vCPU-hour dihitung dari detik berjalan menurut Docker dikalikan alokasi vCPU. Tunnel-hour dihitung dari detik sejak tunnel dibuka sampai ditutup atau kedaluwarsa. Keduanya dicatat setiap 15 detik secara bawaan. Sebagai contoh, container 0,5 vCPU yang berjalan 30 detik menghasilkan 0,004167 vCPU-hour, dan satu tunnel yang terbuka 30 detik menghasilkan 0,008333 tunnel-hour. `--check` menampilkan pemakaian durasi yang belum dicatat dan pratinjau interval untuk metrik seperti disk. Hanya proses meter yang menyimpan sampel tambahan untuk invoice. Portal dan meter harus memakai file konfigurasi yang sama. Di portal tenant, buka **Billing → Overview** untuk melihat kuantitas, tarif, dan biaya setiap metrik tambahan bulan berjalan, atau **Billing → Reports** untuk memilih periode lain. **Billing → Invoices** menampilkan biaya VM dan ringkasan semua metrik tambahan yang tercatat per bulan. Buka detail invoice untuk melihat pemakaian, tarif, biaya setiap sumber daya, dan CSV dalam `IDR`. Disk dan metrik berbasis sampel tetap memakai interval lima menit secara bawaan. Periode tagihan memakai UTC. [Metering dan billing smoke test](provider/meter/README.md#billing-and-metering)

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
   ./provider/catalog/scripts/tunnel.sh open demo-tunnel 8080 1
   ```

4. **Uji dan cek meter.** Salin nilai `url` dari hasil pembukaan tunnel. Buka URL di perangkat yang memakai data seluler. Halaman harus menampilkan `VDC Phase 4 tunnel OK`. Di portal, buka **Tunnels** untuk melihat port, masa berlaku, dan tarif per jam. Biarkan meter Fase 4.1 mencatat durasinya. Di portal tenant, buka **Billing → Invoices** dan pilih bulan berjalan. Tunnel yang benar-benar terbuka selama 30 detik menambah sekitar 0,0083 tunnel-hour dan Rp0,0833 pada baris **Public tunnels**.
5. **Tutup tunnel.** Gunakan tombol **Close tunnel** di portal, atau jalankan `./provider/catalog/scripts/tunnel.sh list` untuk menemukan `id` lalu `./provider/catalog/scripts/tunnel.sh close ID`. Pastikan ID hilang dari daftar dan URL publik berhenti menyajikan halaman. Setelah itu hentikan proses HTTP di VM dengan `Ctrl+C` dan jalankan `unset TOKEN` pada terminal laptop hub.

Jika URL belum merespons, periksa `curl -fsS http://IP_PRIVAT_VM:8080/` dari laptop hub untuk memastikan halaman dapat dijangkau. Jika origin merespons tetapi tunnel gagal, cek log di `cloud2023/vdc-cluster/state/cloud/tunnels/`. Cloudflared memerlukan akses keluar ke Cloudflare pada UDP `7844` untuk QUIC atau TCP `7844` untuk HTTP/2. Jika jaringan hanya mengizinkan TCP pada port tersebut, atur `CLOUD_TUNNEL_PROTOCOL=http2` lalu restart Cloud API. [Panduan firewall Cloudflare](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/)

### 4.3–4.4 Scale-down dan pemulihan spoke

1. Gunakan runbook [menambah laptop](provider/runbooks/add-laptop.md) dan [onboarding tenant](provider/runbooks/onboard-tenant.md). Verifikasi status `Ready`, kapasitas, dan akses layanan dari akun tenant.
2. Kurangi replika workload dahulu. Dengan `TOKEN` provider atau consumer yang sesuai di environment, jalankan `./provider/scale-down/scale-down.sh --tenant tenant-a` dari root repo untuk melihat kandidat. Setelah memastikan host kosong dan sehat, jalankan mode `--apply NAMA_HOST` pada host tersebut. Konfirmasi job `finished`, VM hilang dari inventaris, dan aplikasi yang tersisa masih merespons.
3. Untuk pemeliharaan terencana, pindahkan atau bangun ulang guest di spoke lain setelah menyiapkan kapasitas dan cadangan. Setelah jumlah guest nol, lakukan `lab-agent leave` lalu hentikan spoke dari laptop pemiliknya. Saat kembali, nyalakan VM yang sama, jalankan `lab-agent join`, lalu cek `Ready` dari laptop hub.
4. Saat koneksi terputus sementara, pertahankan disk dan registrasi guest. Periksa handshake dan pulihkan spoke yang sama. Jika disk hilang permanen, isolasi spoke lama, pulihkan workload dari manifest dan cadangan ke spoke pengganti, lalu verifikasi URL layanan. Ikuti urutan pembersihan registrasi dan pemulihan pada [runbook pemulihan laptop](provider/runbooks/recover-laptop.md).
5. **Pemulihan otomatis.** Jalankan pengawas `failover.py` di laptop hub agar guest dari spoke yang putus melebihi masa tunggu dibangun ulang di spoke lain dengan nama, alamat, campus port, dan floating IP yang sama. Pengawas juga menghentikan salinan basi saat spoke lama tersambung lagi. Pembangunan ulang memakai IaC lab: `vdc.py apply` untuk VM, CaaS untuk container, dan rekonsiliasi PaaS otomatis dari inventaris tenant. PostgreSQL PaaS dipulihkan dari backup terakhir yang valid; router CaaS yang dibuat ulang dapat memperoleh campus port baru. Siapkan `recovery.yaml`, lalu lihat rencananya dengan `cloud2023/iac-lab/.venv/bin/python provider/recovery/failover.py status`. [Panduan pemulihan otomatis](provider/recovery/README.md)

## Fase 5 — Test Acceptance

## Fase 6 — PaaS dan pipeline aplikasi

Gunakan Cloud API dan Container API dari fase sebelumnya. Untuk demo dua replika, siapkan dua spoke `Ready` pada dua host fisik berbeda. Dua VM `lab-container` memerlukan kuota kosong 3 GiB RAM, 4 vCPU, 30 GB disk, dan dua slot VM. Sisakan satu port kampus untuk router aplikasi.

### Jalankan API PaaS dan portal

**Terminal PaaS di laptop hub.** Siapkan environment Python dan pasang dependensi sekali.

```bash
python3 -m venv paas/.venv
paas/.venv/bin/python -m pip install -r paas/requirements.txt
```

Masukkan URL portal yang dipakai consumer, misalnya `http://<ip_hub>:8080` atau URL HTTPS reverse proxy. Biarkan API PaaS berjalan di terminal ini.

```bash
read -rp 'URL portal consumer: ' portal_url
paas/.venv/bin/python paas/api/server.py --public-url "$portal_url"
```

Deploy PaaS dari akun customer langsung memakai autoscaling sesuai konfigurasi provider. Cloud API menerbitkan token worker yang hanya berlaku di tenant aplikasi, dan pelanggan mengambil hasil load test lewat CLI. [Panduan autoscaling dari klien](paas/README.md#autoscaling-berbasis-rps)

**Terminal portal di laptop hub.** Hentikan portal Fase 3 dengan `Ctrl+C`, lalu jalankan kembali dengan add-on PaaS dan konfigurasi meter yang sama.

```bash
read -rp 'IP Wi-Fi laptop hub: ' hub_ip
python3 cloud2023/vdc-portal/portal.py --api http://127.0.0.1:36100 \
  --public-api "http://$hub_ip:36100" \
  --meter-config provider/meter/metrics.json \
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

Gunakan tenant terpisah untuk demo CLI dan masing-masing pipeline. Jika kapasitas terbatas, jalankan demo secara bergantian. Setelah pengujian, hapus aplikasi uji dengan `paas delete demo` dan bebaskan container host kosong sesuai Fase 4. [Uji penerimaan PaaS](paas/README.md#customer-acceptance-test)

### Verifikasi dua pipeline

| Pipeline | Konfigurasi | Hasil yang dicek |
| --- | --- | --- |
| [Infrastruktur provider](.github/workflows/paas-infra.yml) | Runner `vdc`, variabel `VDC_API` dan `VDC_PORTAL`, secret `VDC_USER` dan `VDC_PASS` untuk tenant infrastruktur | PR dari repo yang sama menampilkan plan. Merge ke `main` menjalankan apply dan cek `changed=0` pada apply kedua. URL kampus menjawab dan replika tersebar pada dua host fisik. |
| [Aplikasi customer](paas/customer/.github/workflows/application.yml) | Repo aplikasi terpisah, runner `vdc`, variabel `PAAS_ENDPOINT`, secret `VDC_USER` dan `VDC_PASS` untuk tenant customer, serta image GHCR yang dapat di-pull oleh container host | Push ke `main` menjalankan lint, unit test, publikasi image bertag commit, lalu deploy staging dan produksi. `/` dan `/health` harus merespons. Bila rollout produksi gagal dan ada rilis sebelumnya, workflow mengembalikan image sebelumnya. |
| [Aplikasi SaaS VDC Notes](https://github.com/Anamm15/vdc-notes/blob/main/.github/workflows/ci-cd.yml) | Repo SaaS terpisah `Anamm15/vdc-notes`, runner `vdc` yang terdaftar di repo itu dan punya Docker, environment `notes-staging` dan `notes-production` berisi `PAAS_ENDPOINT`, `VDC_USER`, `VDC_PASS`, `SESSION_SECRET`, dan `METRICS_TOKEN` | Push ke `main` menjalankan test, publikasi `saas:<commit-sha>`, deploy `saas-staging` dengan smoke test `/health` dan `/login`, lalu rolling update `saas`. Smoke test produksi yang gagal memicu rollback ke image sebelumnya. [Panduan CI/CD SaaS](https://github.com/Anamm15/vdc-notes/blob/main/deploy/README.md) |

Catat hasil HTTP dari klien kampus, dua `physical_host_id`, plan pull request, dan rekap apply kedua sebagai bukti verifikasi. [Panduan pipeline PaaS](paas/README.md#cicd)

Latihan IaC tersedia di panduan lab untuk [plan dan apply tiga VM](cloud2023/iac-lab/README.md#the-declarative-way-say-what), [MySQL, situs web, dan phpMyAdmin](cloud2023/iac-lab/README.md#example-3-a-database-and-a-website-bash-vs-ansible), serta [CI/CD IaaS](cloud2023/iac-lab/README.md#example-4-cicd-for-example-3).

## Fase 7 — SaaS VDC Notes

VDC Notes adalah aplikasi Next.js dengan akun pelanggan yang terpisah. Pelanggan mendaftar melalui VDC Notes dan operator deploy masuk ke CLI dengan akun consumer PaaS. Router Nginx meneruskan trafik kampus ke replika image yang dibangun dari [`saas/`](saas/README.md) pada port 8080. Container PostgreSQL 16 menyimpan data akun dan catatan untuk semua replika aplikasi.

### Status verifikasi

Lint, pengecekan tipe, build Next.js, dan 16 unit test VDC Notes lulus di Node.js 22. Portal lokal mengembalikan HTTP 200 untuk health check PaaS dan unduhan CLI. Dua belas tes PaaS dan simulasi CLI → PaaS → Ansible lulus dengan Cloud API dan CaaS tiruan. Simulasi mencakup pembuatan storage berulang, penyuntikan `DATABASE_URL`, scaling, dan penghapusan aplikasi yang mempertahankan database.

Deploy end-to-end di tenant kampus masih perlu diverifikasi. Sesi consumer lokal ditolak dan pemeriksaan manifest GHCR secara anonim untuk commit `b895a1c` mendapat respons `denied`. Gunakan sesi consumer yang valid dan image yang bisa ditarik container host untuk menjalankan uji penerimaan di bawah.

### 1. Siapkan PaaS dan login sebagai consumer

Di laptop hub, pastikan Cloud API, Container API, portal, dan add-on PaaS dari Fase 3 dan 6 aktif. Untuk uji awal, gunakan tenant uji dengan satu spoke `Ready`, kuota untuk satu VM `lab-container` jika belum punya host, kapasitas untuk router, replika, dan PostgreSQL, serta satu port kampus kosong. Untuk dua replika, siapkan dua spoke pada host fisik berbeda dan kuota dua VM `lab-container`. Container host perlu akses ke registry image.

Di klien yang dapat menjangkau portal dan URL kampus, siapkan Python 3, `curl`, `jq`, dan `openssl`. Jalankan langkah berikut dari root repo.

```bash
read -rp 'URL portal consumer: ' VDC_PORTAL
VDC_PORTAL="${VDC_PORTAL%/}"
curl -fsS "$VDC_PORTAL/addon/paas/health"
mkdir -p "$HOME/.local/bin"
curl -fsS "$VDC_PORTAL/addon/paas/client" -o "$HOME/.local/bin/paas"
chmod 755 "$HOME/.local/bin/paas"
export PATH="$HOME/.local/bin:$PATH"

read -rp 'Username tenant SaaS: ' VDC_USER
read -rsp 'Password tenant SaaS: ' VDC_PASS
printf '\n'
export VDC_PORTAL VDC_USER VDC_PASS
printf '%s\n' "$VDC_PASS" | paas login "$VDC_PORTAL" "$VDC_USER" --password-stdin
paas list
```

`paas list` harus berhasil. Respons `[]` berarti tenant belum memiliki aplikasi.

### 2. Siapkan image VDC Notes

Untuk deploy manual, **pilih A atau B**, lalu jalankan pemeriksaan di C. Kedua opsi mengisi `notes_image` dengan alamat image di GitHub Container Registry (GHCR). Perintah deploy pada poin 4 memakai variabel ini untuk menentukan image yang akan dijalankan PaaS.

#### A. Pakai image yang sudah diterbitkan

Di GitHub, buka **Actions → Notes SaaS** dan pilih run yang job `publish`-nya berhasil. Gunakan format `ghcr.io/owner/repo/saas:SHA_COMMIT`, dengan `owner/repo` dari repo yang menjalankan workflow dalam huruf kecil dan `SHA_COMMIT` dari SHA lengkap commit run tersebut.

Jalankan perintah berikut di terminal Bash yang akan dipakai untuk deploy pada poin 4. Saat prompt muncul, tempel alamat image lengkap dan tekan Enter. `read -rp` menampilkan prompt dan menyimpan jawaban ke variabel `notes_image` di terminal itu. Image sudah tersedia di GHCR, jadi langsung lanjut ke C.

```bash
read -rp 'Referensi image VDC Notes: ' notes_image
```

#### B. Build dan terbitkan image sendiri

Pakai opsi ini jika image untuk commit yang ingin dideploy belum tersedia di GHCR. Jalankan blok berikut dari root checkout repo `Anamm15/vdc-notes` pada commit tersebut (bukan dari salinan di `saas/`, karena tag image memakai SHA repo itu), di mesin yang punya akses Docker. Saat prompt muncul, masukkan `owner/repo` dalam huruf kecil, misalnya `anamm15/vdc-notes`.

Blok ini menyusun `notes_image` memakai SHA dari `git rev-parse HEAD`, mengecek akses ke Docker, lalu membangun image dari root repo tersebut. Setelah itu, `docker login ghcr.io` mengautentikasi akun GitHub yang punya izin publikasi dan `docker push` mengunggah image ke alamat yang tersimpan di `notes_image`. Saat Docker meminta password, masukkan PAT klasik dengan scope `write:packages`. [Panduan GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

```bash
read -rp 'Repo GitHub (contoh anamm15/vdc-notes): ' ghcr_repo
if [[ $ghcr_repo =~ ^[a-z0-9-]+/[a-z0-9._-]+$ ]]; then
  notes_image="ghcr.io/$ghcr_repo/saas:$(git rev-parse HEAD)"
  docker info --format '{{.ServerVersion}}' &&
    docker build --label "org.opencontainers.image.source=https://github.com/$ghcr_repo" \
      -t "$notes_image" . &&
    docker login ghcr.io &&
    docker push "$notes_image"
else
  printf '%s\n' 'Masukkan owner/repo dalam huruf kecil, misalnya anamm15/vdc-notes.' >&2
fi
```

Jika `docker info` mendapat `permission denied` pada `/var/run/docker.sock`, gunakan akun yang sudah memiliki akses Docker. Pada Linux lab dengan socket milik grup `docker`, admin mesin dapat menambahkan akun lewat `sudo usermod -aG docker "$USER"`. Keluar lalu masuk kembali ke sesi Linux dan ulangi `docker info` sebelum build.

#### C. Cek akses image sebelum deploy

Setelah A atau B, jalankan blok berikut di terminal dengan Docker CLI dan `notes_image` yang sudah terisi. Blok ini memeriksa apakah GHCR menyediakan manifest untuk tag tersebut secara anonim. Docker memakai konfigurasi sementara yang kosong supaya pemeriksaan berjalan tanpa kredensial. Pemeriksaan yang berhasil selesai tanpa output karena manifest diarahkan ke `/dev/null`. Jika GHCR mengembalikan `denied`, periksa tag dan visibility package. Container host harus bisa menarik image secara anonim. [Akses package GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#about-the-container-registry)

```bash
(
  registry_config=$(mktemp -d)
  trap 'rmdir "$registry_config"' EXIT
  docker --config "$registry_config" manifest inspect "$notes_image" >/dev/null
)
```

Setelah pemeriksaan berhasil, lanjut ke poin 3. Jika berpindah mesin atau membuka terminal Bash baru untuk poin 4, jalankan kembali perintah `read -rp` dari opsi A dan masukkan alamat image yang sama.

### 3. Buat container storage PostgreSQL

```bash
export PAAS_STORAGE=notes
paas storage create "$PAAS_STORAGE"
```

Tunggu sampai job selesai dan output menunjukkan `engine: postgresql`, `container: paasdb-notes`, dan `state: running`. PaaS membuat container dari `postgres:16-alpine` dengan 0,5 vCPU dan 256 MB RAM. CaaS memetakan port container 5432 ke port host di jaringan internal tenant. Menjalankan perintah yang sama memakai kembali container dan kredensial yang sudah ada. Skrip `bash saas/deploy/setup-database.sh` juga dapat menjalankan langkah ini sekaligus login. [Storage PostgreSQL PaaS](paas/README.md#storage-postgresql)

### 4. Deploy aplikasi dengan binding storage

```bash
bash saas/deploy/deploy.sh saas "$notes_image" 1
```

Skrip menyiapkan `SESSION_SECRET` dan `METRICS_TOKEN` yang stabil di `saas/deploy/.secrets/`. Skrip membuat JSON sementara dengan kedua nilai itu dan menjalankan `paas deploy saas IMAGE --port 8080 --replicas 1 --storage notes --env-file FILE_JSON`. PaaS memilih storage milik tenant yang sedang login, lalu menyuntikkan `DATABASE_URL` ke setiap replika. Simpan salinan kedua secret untuk deploy dari mesin lain dan untuk metering. [Panduan deploy VDC Notes](saas/README.md#6-deploy-dari-tenant-kosong-fase-7-poin-1)

### 5. Verifikasi aplikasi, isolasi pelanggan, dan persistensi

Di klien kampus, periksa satu replika `running` dan pastikan image yang tampil sesuai dengan tag yang dipilih. Endpoint `/` menguji akses ke aplikasi. Endpoint `/health` harus menjawab HTTP 200 dengan isi `ok` setelah query ke PostgreSQL berhasil.

```bash
paas list saas | jq '.[0] | {url, replicas}'
notes_url=$(paas list saas | jq -er '.[0].url')
curl -fsS --max-time 15 -o /dev/null -w 'HTTP %{http_code}\n' "$notes_url/"
curl -fsS --max-time 15 "$notes_url/health"
python3 saas/tests/check_isolation.py "$notes_url"
```

Hasil `PASS` membuktikan bahwa dua akun uji hanya bisa melihat catatannya sendiri. Permintaan membaca, mengubah, atau menghapus catatan akun lain harus mendapat HTTP 404. Jika aplikasi gagal, gunakan `paas logs saas`. Jika `/health` mengembalikan 503, periksa status dan log `paasdb-notes` di portal CaaS.

Untuk membuktikan persistensi, buat satu catatan dengan akun uji melalui browser. Dengan dua host fisik tersedia, tambah replika dan periksa bahwa URL tetap sama, kedua replika `running`, dan `physical_host_id` berbeda.

```bash
paas scale saas 2
paas list saas | jq -e --arg url "$notes_url" '
  .[0] | .url == $url and (.replicas | length) == 2
  and all(.replicas[]; .state == "running" and .physical_host_id != null)
  and ([.replicas[].physical_host_id] | unique | length) == 2
'
```

Buka kembali catatan tadi. Untuk menguji restart storage di tenant uji, pilih **Containers → Restart** pada `paasdb-notes`. Setelah `/health` kembali HTTP 200, login kembali dan pastikan catatan yang sama masih dapat dibaca. Rollout, scaling, dan penghapusan aplikasi mempertahankan PostgreSQL. Storage berada pada host database dan tetap memerlukan backup untuk pemulihan jika container, disk, atau spoke hilang.
