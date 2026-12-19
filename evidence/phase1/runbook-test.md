# Uji nyata node-runbook — 2026-12-14

Pelaksana: Alif (R1). Cluster latihan di `<laptop-1>` (= `<hub>`, host ID 1): hub + hv101–hv103,
tenant uji `r1-test` (VNI 250). Runbook yang diuji: [provider/node-runbook.md](../../provider/node-runbook.md).
Semua perintah: `sudo ./cluster.sh ...` di `~/cloud2023/vdc-cluster`. Alamat 10.20.x dan 10.250.x adalah
alamat internal lab; password image bawaan diganti `<password-default-image>`.

Persiapan: cluster dalam keadaan mati, dinyalakan dengan `boot` (13 detik sampai `boot done`).
Setelah `boot`, guest lama `t1` tetap `shut off`; dinyalakan dengan `hubctl vm start t1` (lihat temuan 4).

## Ringkasan hasil

| Skenario | Hasil | Waktu terukur |
|---|---|---|
| 1. Laptop hilang (stop hv102) lalu kembali | Sesuai runbook | `NotReady` setelah 26 dtk; `Ready` lagi 4–6 dtk setelah `start` |
| 2. Recovery guest dari hv102 yang mati | Berhasil, **runbook diperbaiki** | `NotReady` 22 dtk; guest `t2` hidup lagi di hv103 |
| 3. Tambah lalu lepas spoke hv104 | Sesuai runbook | `Ready` 8 dtk setelah `spoke add 1`; `rm` bersih |
| 4. Guest di spoke lain saat hv102 mati | **Klaim terbukti** | ping t1 (hv101) dan t2 (hv103): 60/60, 0% loss |

## Temuan yang mengubah runbook

1. **Hub ikut menerima guest.** `hubctl vm add` tanpa nama node menaruh `t2` di **hub** (skor hub = hv103,
   hub menang). Runbook sekarang meminta spoke tujuan disebut (`hubctl vm add <tenant> <guest> hv<m>NN`).
2. **Sisa guest di spoke yang kembali.** `vm del` pada node `NotReady` hanya menghapus dari daftar hub;
   setelah hv102 menyala, domain `t2` (shut off) + disknya masih ada. Runbook 3b langkah 5: bersihkan
   dengan `virsh undefine` + hapus disk. (`--remove-all-storage` tidak bisa: disk tidak dikelola libvirt.)
3. **`rm` menolak spoke yang masih punya guest**: terbukti (`error: hv104 still runs 1 guest(s)`).
4. **Guest bisa tetap mati setelah `boot`**: `t1` `shut off` walau hv101 `Ready`. Runbook 4a sekarang
   menambahkan cek `hubctl vms` + `hubctl vm start <guest>`.
5. `stop NAME` mengubah kolom BOOT jadi `off` (dianggap dimatikan sengaja). Untuk simulasi ini tidak masalah
   karena langsung di-`start` lagi.

Belum diuji (butuh laptop kedua): `host export`, cara A/B, `host remote del`, `hubctl node del`, pindah hub.

---

## Skenario 1 — simulasi laptop hilang (hv102)

Apa yang terjadi:
- `stop hv102` mematikan spoke. Hub **tidak langsung tahu**: hv102 masih `Ready` selama ±23 detik,
  karena hub menunggu 3 poll agen yang terlewat (`POLL=10`). Pada t+26 dtk statusnya `NotReady`.
- `list` menunjukkan `STATE stopped`, `BOOT off`. Hub dan spoke lain tetap `Ready`.
- `start hv102`: spoke boot, join lagi dengan nama lama, tunnel tenant naik → `Ready` dalam ±4–6 dtk.

```
### 10:52:12 stop hv102
  hv102  stopped
t+1s hv102=Ready
t+4s hv102=Ready
t+7s hv102=Ready
t+10s hv102=Ready
t+13s hv102=Ready
t+17s hv102=Ready
t+20s hv102=Ready
t+23s hv102=Ready
t+26s hv102=NotReady
### 10:52:42 cluster.sh list
host 1 (main), underlay 10.20.1.1, uplink none, addressing static
VM       ROLE   MAC                IP             STATE    BOOT
hub      hub    52:54:00:20:00:02  10.20.0.2      running  start
hv101    spoke  52:54:00:21:01:01  10.20.1.101    running  start
hv102    spoke  52:54:00:21:01:02  10.20.1.102    stopped  off
hv103    spoke  52:54:00:21:01:03  10.20.1.103    running  start

NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 NotReady  0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
### hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 NotReady  0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
### 10:52:48 start hv102
  hv102  start  QEMU pid 12683, tap-hv102, 52:54:00:21:01:02, 10.20.1.102
following hv102 (serial logs: logs/vm/<name>.console.log; Ctrl-C only stops watching)
   0:03  hv102   [#......] 1/7  booting (OpenRC)
   0:04  hv102   [##.....] 2/7  underlay 10.20.1.102/16 on eth0 (static, gateway 10.20.0.2)
   0:04  hv102   [###....] 3/7  agent started
   0:04  hv102   [####...] 4/7  join request -> hub 
   0:04  hv102   [#####..] 5/7  joined as 
   0:04  hv102   [######.] 6/7  tunnels + libvirt networks up: hv102 (10.20.1.102), 1 tenant(s)
   0:04  hv102   [#######] 7/7  Ready in hubctl nodes

  VM       NODE     RESULT   TIME
  hv102    hv102    ok       0:04
t+6s hv102=Ready
### hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
VM       ROLE   MAC                IP             STATE    BOOT
hub      hub    52:54:00:20:00:02  10.20.0.2      running  start
hv101    spoke  52:54:00:21:01:01  10.20.1.101    running  start
hv102    spoke  52:54:00:21:01:02  10.20.1.102    running  start
hv103    spoke  52:54:00:21:01:03  10.20.1.103    running  start
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
```

## Skenario 2 — recovery guest dari spoke yang mati

Apa yang terjadi:
1. Guest uji `t2` dibuat di hv102 (`10.250.20.11`), ping OK, RAM bebas hv102 turun 512 MB.
2. `stop hv102` → 22 dtk kemudian `NotReady`; `t2` berstatus `unknown`, ping 100% loss.
3. Runbook 3c langkah 2: `hubctl vm del t2` → berhasil walau hv102 tak terjangkau (hanya dihapus dari registry).
4. `hubctl vm add r1-test t2` **tanpa node** → hub menaruh `t2` di hub sendiri (lihat `vm placement`).
5. hv102 dinyalakan lagi: `t2` lama masih tertinggal di hv102 (`shut off` + disk).
6. Perbaikan: `t2` dipindah ke spoke hv103 dengan menyebut node; sisa di hv102 dibersihkan. Ping `t2` OK,
   alamat sama (`10.250.20.11`) dan port SSH sama (46001). Data di disk `t2` lama hilang (tidak ada live migration).

```
### 10:53:02 hubctl vm add r1-test t2 hv102 --image alpine
placing t2 (tenant r1-test, image alpine) on hv102: 10.250.20.11/24, 52:54:01:7b:5f:10, 512 MB, 10G, SSH port 46001
fetching image alpine from the hub (once per node) ...

guest t2 (tenant r1-test, alpine, 10.250.20.11/24) started on hv102 [kvm]
login on the console: alpine / <password-default-image>   (hubctl vm console t2)
ssh from campus: ssh -p 46001 alpine@<lab-pc>
### 10:53:25 hubctl vms
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
t2             r1-test      hv102    alpine     10.250.20.11     512    running
### hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     1      953/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
### ping t2
PING 10.250.20.11 (10.250.20.11) 56(84) bytes of data.
64 bytes from 10.250.20.11: icmp_seq=1 ttl=63 time=0.920 ms
64 bytes from 10.250.20.11: icmp_seq=2 ttl=63 time=0.900 ms
64 bytes from 10.250.20.11: icmp_seq=3 ttl=63 time=0.836 ms

--- 10.250.20.11 ping statistics ---
3 packets transmitted, 3 received, 0% packet loss, time 2032ms
rtt min/avg/max/mdev = 0.836/0.885/0.920/0.035 ms
### 10:53:38 stop hv102
  hv102  stopped
NotReady after t+22s
### hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 NotReady  1      953/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
### hubctl vms
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
t2             r1-test      hv102    alpine     10.250.20.11     512    unknown
### ping t2 (expected to fail)
3 packets transmitted, 0 received, 100% packet loss, time 2037ms

### 10:54:14 hubctl vm del t2
ssh: connect to host 10.20.1.102 port 22: Host is unreachable
warning: hv102 unreachable, removing from registry
exit=0
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
### 10:54:26 hubctl vm add r1-test t2 --image alpine
placing t2 (tenant r1-test, image alpine) on hub: 10.250.20.11/24, 52:54:01:56:55:f9, 512 MB, 10G, SSH port 46001

guest t2 (tenant r1-test, alpine, 10.250.20.11/24) started on hub [kvm]
login on the console: alpine / <password-default-image>   (hubctl vm console t2)
ssh from campus: ssh -p 46001 alpine@<lab-pc>
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
t2             r1-test      hub      alpine     10.250.20.11     512    running
### ping t2 10.250.20.11
3 packets transmitted, 3 received, 0% packet loss, time 2034ms
rtt min/avg/max/mdev = 0.446/0.482/0.509/0.026 ms
### 10:54:55 start hv102 (laptop returns)

  VM       NODE     RESULT   TIME
  hv102    hv102    ok       0:04
### hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     1      953/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
### hubctl vms
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
t2             r1-test      hub      alpine     10.250.20.11     512    running
### virsh list on hv102 (leftover old t2?)
 Id   Name   State
-----------------------
 -    t2     shut off

base
t2-seed.iso
t2.qcow2
### 10:55:28 hubctl vm placement t2
GUEST t2 tenant=r1-test mem=512 time=2026-12-14 03:54:26
POLICY spread
MODE shadow
BUILTIN hub
PLUGIN /etc/lab/scheduler.d/spread.sh
CHOICE hub
RANK hub 66.1 mem=48 cpu=50 steal=85 psi=90 spread=66
RANK hv103 66.1 mem=48 cpu=50 steal=85 psi=90 spread=66
RANK hv101 55.7 mem=22 cpu=50 steal=85 psi=90 spread=40
SKIP hv102 kit: not_ready_seen_54s_ago
PLACE hub builtin
### 10:55:28 move t2 to a spoke: vm del t2 + vm add r1-test t2 hv103
guest t2 removed from hub
placing t2 (tenant r1-test, image alpine) on hv103: 10.250.20.11/24, 52:54:01:eb:86:8c, 512 MB, 10G, SSH port 46001
guest t2 (tenant r1-test, alpine, 10.250.20.11/24) started on hv103 [kvm]
### 10:55:32 still leftover on hv102 after 30s+?
 Id   Name   State
-----------------------
 -    t2     shut off

### cleanup leftover: virsh undefine t2 --remove-all-storage on hv102
error: Storage volume 'vda'(/var/lib/libvirt/images/t2.qcow2) is not managed by libvirt. Remove it manually.
error: Storage volume 'hdc'(/var/lib/libvirt/images/t2-seed.iso) is not managed by libvirt. Remove it manually.
Domain 't2' has been undefined

 Id   Name   State
--------------------

base
t2.qcow2
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    shut off
t2             r1-test      hv103    alpine     10.250.20.11     512    running
### ping t2
3 packets transmitted, 3 received, 0% packet loss, time 2030ms
rtt min/avg/max/mdev = 0.837/0.987/1.140/0.123 ms
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
base
```

## Skenario 3 — tambah dan lepas spoke (hv104)

Apa yang terjadi:
1. RAM host cukup (13 GiB available). `spoke add 1` → hv104 (`10.20.1.104`) `Ready` dalam 8 dtk, dan
   tenant `r1-test` otomatis mendapat tunnel `g250-hv104`: kapasitas baru langsung masuk kolam.
2. Uji pengaman: guest `t3` ditaruh di hv104, lalu `rm hv104` → **ditolak** karena masih ada guest.
3. Pelepasan rapi sesuai runbook bagian 2: `hubctl vms` → `vm del t3` → `stop hv104` → `rm hv104`.
4. Verifikasi: hv104 hilang dari `list` dan `hubctl nodes`, tunnel `g250-hv104` hilang, disk
   `hv104.qcow2` terhapus dari `state/vms/`.

```
### free -h (host)
               total        used        free      shared  buff/cache   available
Mem:            19Gi       5.9Gi       8.3Gi       556Mi       5.6Gi        13Gi
Swap:          8.0Gi          0B       8.0Gi
### 10:56:16 spoke add 1
   0:04  hv104   [####...] 4/7  join request -> hub 10.20.0.2
   0:04  hv104   [#####..] 5/7  joined as hv104 (10.20.1.104)
   0:07  hv104   [######.] 6/7  tunnels + libvirt networks up: hv104 (10.20.1.104), 1 tenant(s)
   0:08  hv104   [#######] 7/7  Ready in hubctl nodes
  VM       NODE     RESULT   TIME
  hv104    hv104    ok       0:08
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
hv104    10.20.1.104    52:54:00:21:01:04 Ready     0      1465/1977 MB
took 9s
### hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
hv104    10.20.1.104    52:54:00:21:01:04 Ready     0      1465/1977 MB
### hubctl tenants
TENANT           VNI    SUBNET             GATEWAY         INTERNET GUESTS HUB-TUNNELS
r1-test          250    10.250.20.0/24     10.250.20.1     on       2      g250-hv101 g250-hv102 g250-hv103 g250-hv104 
### 10:56:31 test: guest t3 on hv104, then rm hv104 (expect refusal)
placing t3 (tenant r1-test, image alpine) on hv104: 10.250.20.12/24, 52:54:01:77:63:81, 512 MB, 10G, SSH port 46002
guest t3 (tenant r1-test, alpine, 10.250.20.12/24) started on hv104 [kvm]
error: hv104 still runs 1 guest(s): ./cluster.sh hubctl vms
exit=1
VM       ROLE   MAC                IP             STATE    BOOT
hub      hub    52:54:00:20:00:02  10.20.0.2      running  start
hv101    spoke  52:54:00:21:01:01  10.20.1.101    running  start
hv102    spoke  52:54:00:21:01:02  10.20.1.102    running  start
hv103    spoke  52:54:00:21:01:03  10.20.1.103    running  start
hv104    spoke  52:54:00:21:01:04  10.20.1.104    running  start
### 10:56:40 runbook 2.1 hubctl vms
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    running
t2             r1-test      hv103    alpine     10.250.20.11     512    running
t3             r1-test      hv104    alpine     10.250.20.12     512    running
### 2.2 hubctl vm del t3
guest t3 removed from hv104
### 10:56:42 2.3 stop hv104
  hv104  stopped
### 10:56:46 rm hv104
  hv104  not running
  hv104  deleted (its logs stay in logs/vm/)
### 2.5 verify
host 1 (main), underlay 10.20.1.1, uplink none, addressing static
VM       ROLE   MAC                IP             STATE    BOOT
hub      hub    52:54:00:20:00:02  10.20.0.2      running  start
hv101    spoke  52:54:00:21:01:01  10.20.1.101    running  start
hv102    spoke  52:54:00:21:01:02  10.20.1.102    running  start
hv103    spoke  52:54:00:21:01:03  10.20.1.103    running  start

NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
TENANT           VNI    SUBNET             GATEWAY         INTERNET GUESTS HUB-TUNNELS
r1-test          250    10.250.20.0/24     10.250.20.1     on       2      g250-hv101 g250-hv102 g250-hv103 
hub.env
hub.mon
hub.pid
hub.qcow2
hub.serial
hv101.env
hv101.mon
hv101.pid
hv101.qcow2
hv101.serial
hv102.env
hv102.mon
hv102.pid
hv102.qcow2
hv102.serial
hv103.env
hv103.mon
hv103.pid
hv103.qcow2
hv103.serial
```

## Skenario 4 — klaim "guest di spoke lain tidak terganggu"

Apa yang terjadi:
1. Kondisi awal: `t1` running di hv101 (`10.250.20.10`), `t2` running di hv103 (`10.250.20.11`).
2. Dari `<laptop-1>`, ping ke kedua guest berjalan terus tiap 1 detik (lewat hub, router tenant).
3. `stop hv102` → `NotReady` setelah 25 dtk; hv101 dan hv103 tetap `Ready`, `t1` dan `t2` tetap `running`.
4. ±15 dtk kemudian `start hv102` → `Ready` lagi (0:04).
5. Selama seluruh uji (±60 dtk: sebelum, saat, dan sesudah hv102 mati) ping ke `t1` dan `t2`
   **60/60 terkirim, 0% loss**. Klaim di runbook 3a terbukti dan dipertahankan.

```
### 11:20:22 kondisi awal
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    running
t2             r1-test      hv103    alpine     10.250.20.11     512    running
### 11:20:28 stop hv102 (ping t1@hv101 dan t2@hv103 berjalan terus tiap 1 dtk)
  hv102  stopped
hv102 NotReady setelah t+25s
### 11:21:12 selama hv102 mati: hubctl nodes
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 NotReady  0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
### hubctl vms
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    running
t2             r1-test      hv103    alpine     10.250.20.11     512    running
### 11:21:13 start hv102
  VM       NODE     RESULT   TIME
  hv102    hv102    ok       0:04
### ping t1 (hv101) selama seluruh uji
--- 10.250.20.10 ping statistics ---
60 packets transmitted, 60 received, 0% packet loss, time 60194ms
rtt min/avg/max/mdev = 0.540/0.919/2.192/0.265 ms
### ping t2 (hv103) selama seluruh uji
--- 10.250.20.11 ping statistics ---
60 packets transmitted, 60 received, 0% packet loss, time 60020ms
rtt min/avg/max/mdev = 0.519/0.933/2.337/0.272 ms
### 11:21:25 kondisi akhir
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     1      953/1977 MB
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    running
t2             r1-test      hv103    alpine     10.250.20.11     512    running
```
