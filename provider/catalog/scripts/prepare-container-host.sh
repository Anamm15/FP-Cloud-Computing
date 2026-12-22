#!/usr/bin/env bash
# Build the catalog's Docker host on the lab PC, then register it with the hub.
set -euo pipefail
umask 077

catalog_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# The kit folders; the recipe below hashes paths relative to it, so an image built before stays valid.
kit_dir=$(cd "$catalog_dir/../../cloud2023" && pwd)
builder="$kit_dir/vdc-containers/image/build.sh"
state="$kit_dir/vdc-containers/state/image"

if [[ $# -gt 1 || ( $# -eq 1 && $1 != --build-only ) ]]; then
    echo "usage: $0 [--build-only]" >&2
    exit 2
fi

host_image=$(jq -er '.host_image' "$catalog_dir/containers/container-host.json")
base_image=$(jq -er '.host_base_image' "$catalog_dir/containers/container-host.json")
if [[ ! $host_image =~ ^[a-z][a-z0-9-]{0,15}$ || ! $base_image =~ ^[a-z][a-z0-9-]{0,15}$ ]]; then
    echo "Invalid host_image or host_base_image in container-host.json (lowercase letters, digits, hyphens, max 16, starts with a letter)." >&2
    exit 2
fi
base_url=$(jq -er --arg name "$base_image" '.[] | select(.name == $name) | .url' "$catalog_dir/vm/images.json")
preload_list=$(jq -er '.[].image' "$catalog_dir/containers/container-images.json")
mapfile -t preload <<< "$preload_list"

mkdir -p "$state"
exec 9>"$state/catalog.lock"
flock 9

cluster=(sudo "$kit_dir/vdc-cluster/cluster.sh")
if [[ $# -eq 0 ]]; then
    registered=$("${cluster[@]}" images)
    if awk -v name="$host_image" '$1 == name { found = 1 } END { exit !found }' <<< "$registered"; then
        echo "Container host image $host_image is already registered."
        exit 0
    fi
fi

base="$state/$base_image.qcow2"
built="$state/$host_image.qcow2"
recipe=$(cd "$kit_dir" && {
    printf '%s\n' "$base_url" "${preload[@]}"
    sha256sum vdc-containers/image/{build.sh,docker-host.pkr.hcl} vdc-containers/host/{host-setup.sh,vdc-host}
} | sha256sum | cut -d ' ' -f 1)

if [[ ! -s $built || ! -f $state/catalog-recipe || $(<"$state/catalog-recipe") != "$recipe" ]]; then
    if [[ ! -s $base || ! -f $state/base-url || $(<"$state/base-url") != "$base_url" ]]; then
        download=$(mktemp "$state/.base-download.XXXXXX")
        trap 'if [[ -e $download ]]; then unlink "$download"; fi' EXIT
        echo "Downloading $base_image on the lab PC."
        curl --fail --silent --show-error --location --connect-timeout 10 --max-time 180 --retry 2 \
            --output "$download" "$base_url"
        qemu-img check -q -f qcow2 "$download"
        mv -T "$download" "$base"
        printf '%s\n' "$base_url" > "$state/base-url"
        trap - EXIT
    fi
    VDC_CONTAINER_HOST_OUTPUT="$built" "$builder" "$base" "${preload[@]}"
    printf '%s\n' "$recipe" > "$state/catalog-recipe"
else
    echo "Using the locally built container host image."
fi

if [[ $# -eq 0 ]]; then
    "${cluster[@]}" image add "$host_image" "$built" --type cloud-init --user alpine --mem 512 --disk 8G
fi
