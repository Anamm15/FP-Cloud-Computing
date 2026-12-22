#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VM_CATALOG="$DIR/../vm"
API="${API:-http://127.0.0.1:36100}"

if [[ $# -gt 1 || ( $# -eq 1 && $1 != --with-container-host ) ]]; then
    echo "usage: $0 [--with-container-host]" >&2
    exit 2
fi

: "${TOKEN:?Provider token is required}"

request() {
    curl -fsS \
        -H "Authorization: Bearer $TOKEN" \
        -H "Content-Type: application/json" \
        "$@"
}

# Register custom flavors
jq -c '.[]' "$VM_CATALOG/flavors.json" |
while read -r flavor; do
    name=$(jq -r '.name' <<< "$flavor")

    echo "Registering flavor: $name"

    request -X PUT \
        "$API/provider/flavors/$name" \
        -d "$flavor" | jq
done

# Register custom images
jq -c '.[]' "$VM_CATALOG/images.json" |
while read -r image; do
    name=$(jq -r '.name' <<< "$image")

    if request "$API/provider/images" |
        jq -e --arg name "$name" \
        'any(.[]; .name == $name)' > /dev/null; then

        echo "Image $name already exists"
        continue
    fi

    echo "Importing image: $name"

    job=$(request -X POST \
        "$API/provider/images" \
        -d "$image" | jq -er '.job')

    deadline=$((SECONDS + 1800))

    while (( SECONDS < deadline )); do
        result=$(request "$API/provider/jobs/$job")
        state=$(jq -r '.state' <<< "$result")

        case "$state" in
            finished)
                echo "Image $name imported"
                break
                ;;
            queued|started)
                sleep 5
                ;;
            *)
                echo "$result" | jq
                exit 1
                ;;
        esac
    done

    if [[ "$state" != "finished" ]]; then
        echo "Import timeout: $name"
        exit 1
    fi
done

if [[ $# -eq 1 ]]; then
    env -u TOKEN "$DIR/prepare-container-host.sh"
fi

echo "Custom catalog applied successfully."
