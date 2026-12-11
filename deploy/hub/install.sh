#!/bin/sh
# Встановлення служб на Pi: sudo sh deploy/hub/install.sh (повторювати можна).
# --wifi — лише служба точки доступу Wi-Fi. --updates — лише служби оновлення системи (таймер перевірки). --units — лише оновити файли встановлених служб. --miniapp — лише увімкнути API Mini App і публічний тунель; --no-miniapp — закрити їх. Інші служби не чіпає.
set -eu
[ "$(id -u)" = 0 ] || { echo "Потрібен sudo"; exit 1; }
[ "$(uname -s)" = Linux ] || { echo "Лише для Raspberry Pi (Linux)"; exit 1; }
root=$(cd "$(dirname "$0")/../.." && pwd)
user=${SUDO_USER:?запускайте через sudo від звичайного користувача}
[ "$user" != root ] && [ -x "$root/.venv/bin/python" ] || { echo "Немає $root/.venv або користувача"; exit 1; }
case "${1:-}" in
    "") units="radio345-node radio345-panel radio345-asr radio345-bot radio345-wifi radio345-setup" ;;
    --miniapp)
        units="radio345-api radio345-tunnel"
        [ -s "$root/events.db" ] || { echo "Немає бази events.db"; exit 1; }
        for key in TELEGRAM_BOT_TOKEN RADIO345_NGROK_URL; do
            grep -q "^$key=..*" "$root/.env" 2>/dev/null || { echo "У .env бракує $key"; exit 1; }
        done
        command -v ngrok >/dev/null || { echo "Не знайдено ngrok"; exit 1; }
        sudo -u "$user" -H ngrok config check >/dev/null 2>&1 || { echo "ngrok не налаштовано: ngrok config add-authtoken …"; exit 1; } ;;
    --wifi) units="radio345-wifi" ;;   # лише точка доступу для налаштування Wi-Fi
    --updates) units="" ;;              # лише служби оновлення системи нижче
    --units)   # лише файли вже встановлених служб, без запуску й увімкнення; бот, винесений з розпізнавання, — ставиться
        bot=""
        [ -f /etc/systemd/system/radio345-asr.service ] && [ ! -f /etc/systemd/system/radio345-bot.service ] && bot=1
        [ -z "$bot" ] || cp "$root/deploy/hub/radio345-bot.service" /etc/systemd/system/radio345-bot.service
        for unit in node panel asr bot api tunnel wifi setup upgrade upgrade-check; do
            [ -f "/etc/systemd/system/radio345-$unit.service" ] || continue
            sed "s|@USER@|$user|g; s|@ROOT@|$root|g" "$root/deploy/hub/radio345-$unit.service" > "/etc/systemd/system/radio345-$unit.service"
        done
        systemctl daemon-reload
        [ -z "$bot" ] || { systemctl enable --now radio345-bot; echo "Бот тепер окрема служба radio345-bot: запущено"; }
        echo "Файли служб оновлено; перезапустіть потрібні"; exit 0 ;;
    --no-miniapp)
        systemctl disable --now radio345-tunnel radio345-api 2>/dev/null || true
        echo "Mini App на Pi закрито"; exit 0 ;;
    *) echo "Невідомий параметр: $1"; exit 2 ;;
esac
case " $units " in *" radio345-setup "*)   # майстер до Tailscale: «tailscale up» без root
    ! command -v tailscale >/dev/null || tailscale set --operator="$user" 2>/dev/null || true ;;
esac
case " $units " in *" radio345-wifi "*)   # точка доступу, коли мережі немає
    command -v nmcli >/dev/null || { echo "Не знайдено nmcli (NetworkManager)"; exit 1; } ;;
esac
# Оновлення системи за кнопкою панелі: oneshot-служби не запускаються тут, лише таймер перевірки.
case "${1:-}" in ""|--updates)
    for unit in radio345-upgrade.service radio345-upgrade-check.service radio345-upgrade-check.timer; do
        sed "s|@ROOT@|$root|g" "$root/deploy/hub/$unit" > "/etc/systemd/system/$unit"
    done
    systemctl daemon-reload
    systemctl enable --now radio345-upgrade-check.timer
    echo "Оновлення системи: перевірка раз на добу, оновлення — кнопкою панелі Pi" ;;
esac
[ -n "$units" ] || exit 0
for unit in $units; do
    sed "s|@USER@|$user|g; s|@ROOT@|$root|g" "$root/deploy/hub/$unit.service" > "/etc/systemd/system/$unit.service"
done
systemctl daemon-reload
systemctl enable $units
systemctl restart $units
systemctl --no-pager --lines=3 status $units || true
