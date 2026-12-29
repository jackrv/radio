#!/bin/bash
# Рація 345 · перезібрати застосунок. Двічі клацніть у Finder — відкриється Термінал.
#
#   1 — iPhone: зібрати, підписати й поставити по Wi‑Fi (продовжує підпис на 7 днів)
#   2 — Android: підняти версію, зібрати й викласти на Pi (телефони оновляться самі)
#
# Можна й без меню: apps/rebuild.command iphone | android
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1

pause() {
  # Вікно Терміналу не закривається одразу: видно результат.
  [[ -t 0 ]] && read -r -p "Натисніть Enter, щоб закрити…" _
}

iphone() {
  echo "── iPhone ──"
  echo "Айфон: розблокований і в тій самій Wi‑Fi, що й Mac."
  local log
  log="$(mktemp)"
  tools/ios_reinstall.sh --force 2>&1 | tee "$log"
  local status=${PIPESTATUS[0]}
  if (( status != 0 )) || ! grep -q "Готово" "$log"; then
    echo
    if grep -qiE "Invalid credentials|Apple ID|Accounts" "$log"; then
      echo "✗ Вхід в Apple ID у Xcode злетів: Xcode → Settings → Accounts → увійдіть знову."
      open -a Xcode 2>/dev/null
    elif grep -qiE "unlock|Connecting to|Timed out waiting|недоступний" "$log"; then
      echo "✗ Mac не бачить айфон: розблокуйте його, перевірте Wi‑Fi і повторіть."
    else
      echo "✗ Не вдалося — див. повідомлення вище."
    fi
    rm -f "$log"
    return 1
  fi
  rm -f "$log"
  echo "✓ Готово. $(tools/ios_reinstall.sh --status 2>/dev/null | grep 'Підпис діє до')"
}

find_go() {
  local candidate
  for candidate in "${RADIO345_GO:-}" "$(command -v go 2>/dev/null)" /opt/homebrew/bin/go /usr/local/go/bin/go \
                   /private/tmp/r345-go*/go/bin/go; do
    [[ -n "$candidate" && -x "$candidate" ]] && { echo "$candidate"; return 0; }
  done
  return 1
}

# Домен посилання «Підключити Android»: свій (змінна чи local.properties) або адреса Funnel, яку знає Pi.
android_host() {
  [[ -n "${RADIO345_ANDROID_HOST:-}" ]] && { echo "$RADIO345_ANDROID_HOST"; return; }
  local own
  own="$(sed -n 's/^radio345\.androidHost *= *//p' apps/android/local.properties 2>/dev/null)"
  [[ -n "$own" ]] && { echo "$own"; return; }
  ssh -o ConnectTimeout=8 "${RADIO345_PI:-radio345}" tailscale status --json 2>/dev/null | python3 -c '
import json, sys
try: print(json.load(sys.stdin)["Self"]["DNSName"].rstrip(".").lower())
except (ValueError, KeyError, TypeError, AttributeError): pass'
}

android() {
  echo "── Android ──"
  local gradle="apps/android/app/build.gradle.kts"
  local go
  if ! go="$(find_go)"; then
    echo "✗ Немає Go для вбудованого Tailscale: brew install go"
    return 1
  fi
  local host
  host="$(android_host)"
  if [[ -z "$host" ]]; then
    echo "✗ Pi не назвала адресу Tailscale (вимкнена чи не під'єднана?). Без неї посилання «Підключити Android» не працюватиме."
    echo "  Свій домен: RADIO345_ANDROID_HOST=домен apps/rebuild.command android"
    return 1
  fi
  export RADIO345_ANDROID_HOST="$host"
  echo "Адреса підключення: $host"
  # versionCode +1, остання цифра назви +1 (0.6.1 → 0.6.2): інакше телефони не побачать оновлення.
  local code name next
  code="$(sed -n 's/^ *versionCode = \([0-9]*\)$/\1/p' "$gradle")"
  name="$(sed -n 's/^ *versionName = "\(.*\)"$/\1/p' "$gradle")"
  next="$(python3 -c 'import sys; p=sys.argv[1].split("."); p[-1]=str(int(p[-1])+1); print(".".join(p))' "$name")"
  sed -i '' "s/^\( *versionCode = \)$code\$/\1$((code + 1))/; s/^\( *versionName = \)\"$name\"\$/\1\"$next\"/" "$gradle"
  echo "Версія $name → $next"
  export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17}"
  export ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
  export RADIO345_GO="$go"
  if ! (cd apps/android && ./gradlew -q testReleaseUnitTest assembleRelease); then
    echo "✗ Збірка не вдалася; версію повернено до $name"
    sed -i '' "s/^\( *versionCode = \)$((code + 1))\$/\1$code/; s/^\( *versionName = \)\"$next\"\$/\1\"$name\"/" "$gradle"
    return 1
  fi
  if ! tools/publish_android.sh; then
    echo "✗ Не вдалося викласти на Pi (Pi вимкнена чи поза Tailscale?). APK зібрано: повторіть tools/publish_android.sh"
    return 1
  fi
  echo "✓ Готово: $next на Pi. Закомітьте $gradle, щоб версія не повторилась."
}

choice="${1:-}"
if [[ -z "$choice" ]]; then
  echo "Рація 345 — перезібрати:"
  echo "  1) iPhone — продовжити підпис і поставити"
  echo "  2) Android — нова версія на Pi"
  read -r -p "Вибір [1/2]: " choice
fi
case "$choice" in
  1|iphone) iphone ;;
  2|android) android ;;
  *) echo "Невідомий вибір: $choice" ;;
esac
status=$?
pause
# Запуск із Finder (меню, Термінал macOS): закрити своє вікно, щойно скрипт завершиться.
# Термінал типово лишає вікно з «[Процес завершено]». Інші термінали й запуск з аргументом не чіпаємо.
if [[ -z "${1:-}" && "${TERM_PROGRAM:-}" == "Apple_Terminal" && -t 0 ]]; then
  tty="$(tty)"
  nohup osascript -e "delay 0.5" \
    -e "tell application \"Terminal\" to close (every window whose tty of selected tab is \"$tty\")" \
    >/dev/null 2>&1 &
  disown
fi
exit $status
