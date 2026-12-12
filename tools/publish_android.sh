#!/bin/bash
# Рація 345 · викласти зібраний APK на Pi: застосунок сам побачить нову версію.
#
#   tools/publish_android.sh          — перевірити підпис і покласти APK з versionCode на Pi
#
# Спершу зберіть: cd apps/android && ./gradlew testReleaseUnitTest assembleRelease
# (versionCode у app/build.gradle.kts має бути більшим за встановлений на телефонах).
# Pi: RADIO345_PI (типово radio345, як у ssh), каталог RADIO345_PI_DIR (типово radio345-hub).
# Той самий файл віддає й кнопка «Завантажити або оновити APK» у Telegram.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/apps/android/app/build/outputs/apk/release"
APK="$OUT/app-release.apk"
PI="${RADIO345_PI:-radio345}"
DIR="${RADIO345_PI_DIR:-radio345-hub}/.local-data"

[ -f "$APK" ] && [ -f "$OUT/output-metadata.json" ] || { echo "Немає $APK — спершу assembleRelease" >&2; exit 1; }
META="$(python3 -c 'import json,sys
e = json.load(open(sys.argv[1]))["elements"][0]
print(json.dumps({"versionCode": e["versionCode"], "versionName": e["versionName"]}))' "$OUT/output-metadata.json")"

SIGNER="$(ls -d /opt/homebrew/share/android-commandlinetools/build-tools/*/apksigner 2>/dev/null | tail -1 || true)"
SIGNER="${APKSIGNER:-$SIGNER}"
if [ -z "${JAVA_HOME:-}" ] && [ -d /opt/homebrew/opt/openjdk@17 ]; then
  export JAVA_HOME=/opt/homebrew/opt/openjdk@17   # apksigner — Java-програма
fi
if [ -n "$SIGNER" ]; then
  "$SIGNER" verify "$APK" || { echo "Підпис APK не перевірено (див. вище)" >&2; exit 1; }
else
  echo "apksigner не знайдено — підпис не перевірено (APKSIGNER=шлях)" >&2
fi

# Спершу тимчасові файли, потім mv: застосунок ніколи не бачить половину APK.
ssh "$PI" "mkdir -p '$DIR' && chmod 700 '$DIR'"
scp -q "$APK" "$PI:$DIR/radio345.apk.part"
printf '%s\n' "$META" | ssh "$PI" "cat > '$DIR/radio345.apk.json.part' \
  && mv '$DIR/radio345.apk.part' '$DIR/radio345.apk' && mv '$DIR/radio345.apk.json.part' '$DIR/radio345.apk.json'"
echo "На Pi: $META"
