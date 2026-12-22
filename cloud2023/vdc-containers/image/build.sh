#!/usr/bin/env bash
# build.sh BASE.qcow2 [IMAGE ...] - bake state/image/docker-alpine.qcow2: Alpine with Docker,
# Docker Compose and vdc-host, plus the container images named (pulled now, so hosts need no
# internet to start them). Needs packer, qemu-system-x86_64, xorriso (or mkisofs), internet.
# Packer keeps its plugins and cache in state/packer, not in your home folder.
#
#   image/build.sh ~/images/alpine-3.22-cloudinit.qcow2 nginx:alpine alpine:3.20
#   sudo ./cluster.sh image add docker-alpine state/image/docker-alpine.qcow2 --user alpine   (in the kit)
#   python3 vdc_containers.py --host-image docker-alpine ...
set -euo pipefail
umask 077
here=$(dirname "$(readlink -f "$0")")
[ $# -ge 1 ] && [ -f "$1" ] || { echo "usage: $0 BASE.qcow2 [CONTAINER-IMAGE ...]"; exit 1; }
base=$(readlink -f "$1"); shift
for image in "$@"; do
  [[ $image =~ ^[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,199}$ ]] || { echo "invalid container image: $image" >&2; exit 1; }
done
command -v packer >/dev/null || { echo "error: packer is not installed"; exit 1; }
if ! command -v xorriso >/dev/null && ! command -v mkisofs >/dev/null &&
   ! command -v hdiutil >/dev/null && ! command -v oscdimg >/dev/null; then
  echo "error: Packer needs an ISO tool for the cloud-init CD (xorriso, mkisofs, hdiutil, or oscdimg)." >&2
  echo "On Ubuntu or Debian, install xorriso with: sudo apt install xorriso" >&2
  exit 1
fi
st=$(readlink -f "$here/..")/state
PK=$st/packer
output=${VDC_CONTAINER_HOST_OUTPUT:-$st/image/docker-alpine.qcow2}
mkdir -p "$PK/plugins" "$PK/cache" "$st/image"
exec 9>"$PK/build.lock"
flock 9
work=$(mktemp -d "$st/image/.build.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
# Packer places its plugin Unix sockets under TMPDIR, which must keep paths short.
export PACKER_PLUGIN_PATH=$PK/plugins PACKER_CACHE_DIR=$PK/cache PACKER_CONFIG_DIR=$PK TMPDIR=/tmp CHECKPOINT_DISABLE=1

# a key for this build only, installed for the image's default cloud-init user
seed=$work/seed
mkdir "$seed"
ssh-keygen -q -t ed25519 -N "" -C vdc-containers-build -f "$work/build_key"
printf '{"instance-id": "docker-host-build", "local-hostname": "docker-host"}\n' >"$seed/meta-data"
cat >"$seed/user-data" <<UD
#cloud-config
ssh_authorized_keys:
  - "$(cat "$work/build_key.pub")"
UD

accel=kvm
[ -w /dev/kvm ] || { accel=tcg; echo "warning: no /dev/kvm, building with TCG (slow)"; }
cd "$here"
packer init docker-host.pkr.hcl
packer build -var "base=$base" -var "ssh_key=$work/build_key" -var "seed_dir=$seed" \
  -var "out_dir=$work" -var "accel=$accel" -var "preload=$*" docker-host.pkr.hcl
mv -T "$work/build/docker-alpine.qcow2" "$output"
echo "Container host image built at $output"
