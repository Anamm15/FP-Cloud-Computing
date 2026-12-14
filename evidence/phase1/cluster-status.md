# Status cluster & bukti test guest — 2026-12-11 10:48

Hub host sementara: `<laptop-1>` = `<hub>` (host ID 1). Lihat [host-id-address-plan.md](host-id-address-plan.md).

## `sudo ./cluster.sh list`

```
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
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
```

## `sudo ./cluster.sh hubctl nodes`

```
NAME     IP             MAC               STATUS    GUESTS RAM FREE/TOTAL
hub      10.20.0.2      52:54:00:20:00:02 Ready     0      1465/1977 MB
hv101    10.20.1.101    52:54:00:21:01:01 Ready     1      953/1977 MB
hv102    10.20.1.102    52:54:00:21:01:02 Ready     0      1465/1977 MB
hv103    10.20.1.103    52:54:00:21:01:03 Ready     0      1465/1977 MB
```

## `sudo ./cluster.sh images`

```
IMAGE          TYPE       RAM      DISK   LOGIN    FILE      SHA256
cirros         cirros     192MB    1G     cirros   20MB      07e44a73e54c
alpine         cloud-init 512MB    10G    alpine   154MB     5c937ea2b027
```

## `sudo ./cluster.sh hubctl tenants`

```
TENANT           VNI    SUBNET             GATEWAY         INTERNET GUESTS HUB-TUNNELS
r1-test          250    10.250.20.0/24     10.250.20.1     on       1      g250-hv101 g250-hv102 g250-hv103 
```

## `sudo ./cluster.sh hubctl vms`

```
GUEST          TENANT       NODE     IMAGE      ADDRESS          RAM    STATE
t1             r1-test      hv101    alpine     10.250.20.10     512    running
```

## `sudo ./cluster.sh hubctl vm info t1`

```
guest    t1
tenant   r1-test  (VNI 250, subnet 10.250.20.0/24)
node     hv101  (10.20.1.101)
image    alpine  (cloud-init)
address  10.250.20.10/24   MAC 52:54:01:39:a1:09
size     512 MB RAM, 1 vCPU
gateway  10.250.20.1  (DNS too), internet on
login    alpine / <password-default-image>   (hubctl vm console t1)
ssh      ssh -p 46000 alpine@<lab-pc>   (campus port 46000)
jump     ssh -J t-r1-test@<lab-pc>:45222 alpine@10.250.20.10
```

## Ping ke guest dari `<laptop-1>`

```
PING 10.250.20.10 (10.250.20.10) 56(84) bytes of data.
64 bytes from 10.250.20.10: icmp_seq=1 ttl=63 time=0.704 ms
64 bytes from 10.250.20.10: icmp_seq=2 ttl=63 time=2.00 ms
64 bytes from 10.250.20.10: icmp_seq=3 ttl=63 time=0.859 ms

--- 10.250.20.10 ping statistics ---
3 packets transmitted, 3 received, 0% packet loss, time 2008ms
rtt min/avg/max/mdev = 0.704/1.186/1.996/0.576 ms
```

## Penjelasan singkat (untuk demo)

- `t1` adalah guest Alpine milik tenant `r1-test` (VNI 250, subnet 10.250.20.0/24), berjalan di spoke **hv101** dengan akselerasi KVM (nested).
- RAM bebas hv101 turun 512 MB: kapasitas semua node dikumpulkan dalam satu kolam dan dibagikan ke tenant (*resource pooling*, NIST).
- Ping dari laptop sampai ke guest karena main PC punya route ke subnet tenant lewat hub (router tenant di `.1`).
- Alamat 10.20.x / 10.250.x adalah alamat internal lab, bukan alamat jaringan kampus.
