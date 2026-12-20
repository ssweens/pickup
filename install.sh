#!/bin/bash
# Install the latest Pickup release on macOS. Compatible with Apple's Bash 3.2.
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin

fail() { echo "Pickup: $*" >&2; exit 1; }

download() {
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 "$1" -o "$2"
}

bundle_id() {
    plutil -extract CFBundleIdentifier raw -o - "$1/Contents/Info.plist"
}

cleanup() {
    if [[ -d "$stage/previous.app" && ! -e "$app" ]]; then
        mv "$stage/previous.app" "$app" || fail "Restore the previous copy from $stage/previous.app"
    fi
    rm -rf -- "$stage"
}

main() {
    [[ $(uname -s) == Darwin && $(sysctl -n hw.optional.arm64) == 1 ]] ||
        fail 'Requires an Apple silicon Mac.'
    local os dir releases hash file version
    os=$(sw_vers -productVersion)
    [[ ${os%%.*} -ge 14 ]] || fail 'Requires macOS 14 or later.'

    dir=${PICKUP_INSTALL_DIR:-/Applications}
    mkdir -p "$dir"
    dir=$(cd "$dir" && pwd -P)
    [[ -w "$dir" ]] || fail "Cannot write to $dir. Set PICKUP_INSTALL_DIR to a writable folder."
    app="$dir/Pickup.app"
    [[ ! -L "$app" ]] || fail "Refusing to replace a symbolic link at $app."
    if [[ -e "$app" ]]; then
        [[ $(bundle_id "$app") == local.pickup.sessions ]] || fail "Unrecognized app at $app."
        if ps -axww -o comm= | grep -Fx -e "$app/Contents/MacOS/Pickup" \
                -e "$app/Contents/Resources/Python/bin/python3" >/dev/null; then
            fail 'Quit Pickup and stop its MCP server before updating.'
        fi
    fi

    stage=$(mktemp -d "$dir/.pickup.XXXXXXXX")
    trap cleanup EXIT
    releases=https://github.com/ssweens/pickup/releases
    download "$releases/latest/download/SHA256SUMS.txt" "$stage/SHA256SUMS.txt"
    read -r hash file < "$stage/SHA256SUMS.txt"
    [[ $hash =~ ^[0-9a-f]{64}$ && $file =~ ^Pickup-([0-9]+\.[0-9]+\.[0-9]+)-macOS-arm64\.zip$ ]] ||
        fail 'Unexpected release checksum format.'
    version=${BASH_REMATCH[1]}
    echo "Downloading Pickup $version..."
    download "$releases/download/v$version/$file" "$stage/$file"
    (cd "$stage" && printf '%s  %s\n' "$hash" "$file" | shasum -a 256 -c -)
    unzip -q "$stage/$file" -d "$stage"
    codesign --verify --deep --strict "$stage/Pickup.app"
    [[ $(bundle_id "$stage/Pickup.app") == local.pickup.sessions ]] || fail 'Unexpected app identifier.'

    # Keep the old bundle intact until the verified replacement is ready.
    if [[ -e "$app" ]]; then mv "$app" "$stage/previous.app"; fi
    mv "$stage/Pickup.app" "$app"
    echo "Installed Pickup $version at $app"
}

main
