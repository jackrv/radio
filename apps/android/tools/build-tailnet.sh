#!/bin/bash
set -euo pipefail

ndk_dir="$1"
output_dir="$2"
shift 2
export PATH="/opt/homebrew/bin:/usr/local/go/bin:/usr/local/bin:$PATH"
go_bin="${RADIO345_GO:-go}"
if ! command -v "$go_bin" >/dev/null; then
    echo 'Для вбудованого Tailscale потрібен Go 1.27.1 або новіший. Встановіть Go або задайте RADIO345_GO.' >&2
    exit 1
fi

case "$(uname -s)" in
    Darwin) ndk_host=darwin-x86_64 ;;
    Linux) ndk_host=linux-x86_64 ;;
    *) echo 'Збирайте вбудований Tailscale на macOS або Linux.' >&2; exit 1 ;;
esac
export GOOS=android CGO_ENABLED=1 GOTOOLCHAIN=local
for abi in "$@"; do
    case "$abi" in
        arm64-v8a) export GOARCH=arm64; triple=aarch64-linux-android ;;
        armeabi-v7a) export GOARCH=arm GOARM=7; triple=armv7a-linux-androideabi ;;
        x86) export GOARCH=386; triple=i686-linux-android ;;
        x86_64) export GOARCH=amd64; triple=x86_64-linux-android ;;
    esac
    export CC="$ndk_dir/toolchains/llvm/prebuilt/$ndk_host/bin/${triple}26-clang"
    mkdir -p "$output_dir/$abi"
    "$go_bin" build -mod=readonly -trimpath -buildmode=c-shared \
        -ldflags '-s -w -linkmode=external -extldflags=-Wl,-z,max-page-size=16384' \
        -o "$output_dir/$abi/libradio345_tailnet.so" .
    rm -f "$output_dir/$abi/libradio345_tailnet.h"
done
