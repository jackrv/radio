#!/bin/bash
set -euo pipefail

# Xcode та launchd не успадковують інтерактивний PATH.
export PATH="/opt/homebrew/bin:/usr/local/go/bin:/usr/local/bin:$PATH"
go_bin="${RADIO345_GO:-go}"
if ! command -v "$go_bin" >/dev/null; then
    echo 'error: Для вбудованого Tailscale потрібен Go 1.27.4 або новіший. Встановіть Go або задайте RADIO345_GO.' >&2
    exit 1
fi

cd "$SRCROOT/../tailnet"
export CGO_ENABLED=1 GOOS=ios GOTOOLCHAIN=local
export CC="$(xcrun --sdk "$PLATFORM_NAME" --find clang)"
export GOCACHE="${GOCACHE:-$PROJECT_TEMP_DIR/tailnet-go-cache}"
export GOMODCACHE="${GOMODCACHE:-$PROJECT_TEMP_DIR/tailnet-go-modules}"
mkdir -p "$TARGET_TEMP_DIR"

archives=()
for arch in $ARCHS; do
    case "$PLATFORM_NAME:$arch" in
        iphoneos:arm64) export GOARCH=arm64; triple="arm64-apple-ios$IPHONEOS_DEPLOYMENT_TARGET" ;;
        iphonesimulator:arm64) export GOARCH=arm64; triple="arm64-apple-ios$IPHONEOS_DEPLOYMENT_TARGET-simulator" ;;
        iphonesimulator:x86_64) export GOARCH=amd64; triple="x86_64-apple-ios$IPHONEOS_DEPLOYMENT_TARGET-simulator" ;;
        *) echo "error: Непідтримувана платформа Tailscale: $PLATFORM_NAME/$arch" >&2; exit 1 ;;
    esac
    export CGO_CFLAGS="-target $triple -isysroot $SDKROOT"
    export CGO_LDFLAGS="$CGO_CFLAGS"
    archive="$TARGET_TEMP_DIR/libRadio345Tailnet-$arch.a"
    "$go_bin" build -mod=readonly -trimpath -buildmode=c-archive -ldflags=-w -o "$archive" .
    archives+=("$archive")
done
xcrun lipo -create "${archives[@]}" -output "$SCRIPT_OUTPUT_FILE_0"
