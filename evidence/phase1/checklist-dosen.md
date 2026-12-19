# Checklist kesiapan host — laptop Alif (<laptop-1>, hub host sementara)

Pemegang: Alif (R1 — DC Operations, karakteristik NIST: *resource pooling*)
Perangkat: Lenovo ThinkPad T14 Gen 1, Ubuntu 24.04.5 LTS
Diambil: 2026-12-11, setelah instalasi paket host dan **sebelum** VM hub/spoke dinyalakan
(jadi angka RAM di bawah masih kondisi laptop "kosong").

## Ringkasan

| Item | Hasil | Syarat dari README vdc-cluster | Status |
|---|---|---|---|
| CPU | Intel Core i7-10510U, 4 core / 8 thread, VT-x | dukungan virtualisasi | OK |
| Nested KVM | `Y` | `/sys/module/kvm_intel/parameters/nested` = `Y` | OK |
| `/dev/kvm` | ada (grup `kvm`) | QEMU butuh akselerasi KVM | OK |
| RAM | 19 GiB total, ±15 GiB tersedia | ±2 GB per VM | OK: hub + 3 spoke = 8 GB |
| Disk `~` | 71 GB, 49 GB kosong | disk VM *sparse* 20G, image kecil | OK |
| Paket host | qemu-system-x86, qemu-utils, socat, iproute2, tcpdump, python3, python3-venv, make, gcc, git, curl | `What you need` | OK |
| Packer | v1.16.3 (repo apt resmi HashiCorp) | `packer` | OK |
| Suspend saat lid ditutup | `HandleLidSwitch=ignore` (aktif setelah reboot) | host harus tetap menyala | OK* |

\* sleep/suspend otomatis & screen blank sudah dimatikan lewat Settings.

## `lscpu`

```
Architecture:                            x86_64
CPU op-mode(s):                          32-bit, 64-bit
Address sizes:                           39 bits physical, 48 bits virtual
Byte Order:                              Little Endian
CPU(s):                                  8
On-line CPU(s) list:                     0-7
Vendor ID:                               GenuineIntel
Model name:                              Intel(R) Core(TM) i7-10510U CPU @ 1.80GHz
CPU family:                              6
Model:                                   142
Thread(s) per core:                      2
Core(s) per socket:                      4
Socket(s):                               1
Stepping:                                12
CPU(s) scaling MHz:                      81%
CPU max MHz:                             4900.0000
CPU min MHz:                             400.0000
BogoMIPS:                                4599.93
Flags:                                   fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush dts acpi mmx fxsr sse sse2 ss ht tm pbe syscall nx pdpe1gb rdtscp lm constant_tsc art arch_perfmon pebs bts rep_good nopl xtopology nonstop_tsc cpuid aperfmperf pni pclmulqdq dtes64 monitor ds_cpl vmx est tm2 ssse3 sdbg fma cx16 xtpr pdcm pcid sse4_1 sse4_2 x2apic movbe popcnt tsc_deadline_timer aes xsave avx f16c rdrand lahf_lm abm 3dnowprefetch cpuid_fault epb ssbd ibrs ibpb stibp ibrs_enhanced tpr_shadow flexpriority ept vpid ept_ad fsgsbase tsc_adjust sgx bmi1 avx2 smep bmi2 erms invpcid mpx rdseed adx smap clflushopt intel_pt xsaveopt xsavec xgetbv1 xsaves dtherm ida arat pln pts hwp hwp_notify hwp_act_window hwp_epp vnmi md_clear flush_l1d arch_capabilities
Virtualization:                          VT-x
L1d cache:                               128 KiB (4 instances)
L1i cache:                               128 KiB (4 instances)
L2 cache:                                1 MiB (4 instances)
L3 cache:                                8 MiB (1 instance)
NUMA node(s):                            1
NUMA node0 CPU(s):                       0-7
```

(Baris `Vulnerability ...` dipotong supaya ringkas; tidak relevan untuk kesiapan.)

## `free -h`

```
               total        used        free      shared  buff/cache   available
Mem:            19Gi       4.1Gi        10Gi       726Mi       5.2Gi        15Gi
Swap:          8.0Gi          0B       8.0Gi
```

## `df -h ~`

```
Filesystem      Size  Used Avail Use% Mounted on
/dev/nvme0n1p6   71G   19G   49G  28% /
```

## Cek nested KVM

```
$ cat /sys/module/kvm_intel/parameters/nested
Y
$ ls -l /dev/kvm
crw-rw----+ 1 root kvm 10, 232 Dec 11 10:41 /dev/kvm
$ grep -c -E 'vmx|svm' /proc/cpuinfo      # jumlah thread yang punya flag VT-x
16
```

`Y` berarti VM di dalam laptop ini (hub dan spoke) boleh menjalankan VM lagi (guest tenant)
dengan akselerasi KVM. Tanpa ini, guest berjalan sangat lambat (emulasi murni).
