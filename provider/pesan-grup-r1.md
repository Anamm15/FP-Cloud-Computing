# Pesan grup — update R1 (siap copas ke WhatsApp)

```
Halo tim 👋 update R1 (DC Ops) dari Alif

📌 PR #1: https://github.com/Anamm15/FP-awan-petir/pull/1
Tolong di-review ya, kalau oke langsung merge ke main 🙏

✅ Yang udah beres di Phase 1:
- Cluster latihan jalan di laptopku: hub + 3 spoke, guest uji bisa di-ping
- node-runbook (tambah/lepas laptop, recovery, hub fallback) udah DIUJI BENERAN:
  • laptop "hilang" → kedeteksi NotReady ±25 dtk
  • guest di laptop lain tetap aman (ping 0% loss)
  • guest yang kena bisa dipulihin di spoke lain
- Bukti ada di evidence/phase1/, semua perubahan cluster dicatat di team-log
- Checklist sesi lab + rencana cadangan kalau PC lab gagal (hub pindah ke laptopku)

📝 Yang perlu kalian siapin SEBELUM sesi lab:
1. Ubuntu 22.04/24.04 langsung di laptop (dual boot boleh, VM di Windows GA BISA)
2. Install paket:
   sudo apt install -y qemu-system-x86 qemu-utils socat iproute2 tcpdump python3 python3-venv make gcc git curl
3. Cek nested KVM harus Y:
   cat /sys/module/kvm_intel/parameters/nested
4. Isi tabel di provider/data-laptop-anggota.md (nama, NIC LAN, RAM, nested Y/N, status Ubuntu)
   — perintahnya udah ada di file itu. Bisa kirim ke aku aja kalau males edit
5. Bawa kabel LAN + charger pas sesi lab. Ga punya port LAN? bilang ya, perlu adapter USB-Ethernet

⚠️ Ga perlu build image & ga perlu install packer, image-nya nanti aku kasih lewat flashdisk.
Jangan kirim IP/password apa pun ke grup ya 🙏

Makasih! 🙌
```
