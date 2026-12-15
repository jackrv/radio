#!/bin/sh
# Встановлення служб на Pi: sudo sh deploy/hub/install.sh (повторювати можна).
# --wifi — лише служба точки доступу Wi-Fi. --updates — лише служби оновлення системи (таймер перевірки). --units — лише оновити файли встановлених служб. --miniapp — увімкнути публічну адресу Mini App (те саме, що кнопка майстра); --no-miniapp — закрити її. Інші служби не чіпає.
set -eu
[ "$(id -u)" = 0 ] || { echo "Потрібен sudo"; exit 1; }
[ "$(uname -s)" = Linux ] || { echo "Лише для Raspberry Pi (Linux)"; exit 1; }
root=$(cd "$(dirname "$0")/../.." && pwd)
user=${SUDO_USER:?запускайте через sudo від звичайного користувача}
[ "$user" != root ] && [ -x "$root/.venv/bin/python" ] || { echo "Немає $root/.venv або користувача"; exit 1; }
case "${1:-}" in
    # API Mini App слухає лише 127.0.0.1; публічною адресою (Tailscale Funnel) керує radio345-tunnel —
    # лише з позначкою miniapp-on, яку ставить кнопка майстра панелі.
    "") units="radio345-node radio345-panel radio345-asr radio345-bot radio345-api radio345-tunnel radio345-wifi radio345-setup" ;;
    --miniapp)
        units="radio345-api radio345-tunnel"
        sudo -u "$user" mkdir -p "$root/.local-data/node"
        sudo -u "$user" touch "$root/.local-data/node/miniapp-on" ;;
    --wifi) units="radio345-wifi" ;;   # лише точка доступу для налаштування Wi-Fi
    --updates) units="" ;;              # лише служби оновлення системи нижче
    --units)   # лише файли вже встановлених служб, без запуску й увімкнення; бот, винесений з розпізнавання, — ставиться
        bot=""
        [ -f /etc/systemd/system/radio345-asr.service ] && [ ! -f /etc/systemd/system/radio345-bot.service ] && bot=1
        [ -z "$bot" ] || cp "$root/deploy/hub/radio345-bot.service" /etc/systemd/system/radio345-bot.service
        # API й тунель Mini App (Funnel) — тепер на кожній Pi: публічна адреса лише з кнопки майстра.
        added=""
        for unit in api tunnel; do
            [ -f "/etc/systemd/system/radio345-$unit.service" ] || { cp "$root/deploy/hub/radio345-$unit.service" "/etc/systemd/system/"; added="$added radio345-$unit"; }
        done
        # Сама ця дія як root-служба (запускає оновлення коду) і правило polkit — завжди свіжі.
        cp "$root/deploy/hub/radio345-units.service" /etc/systemd/system/
        sh "$root/deploy/hub/control.sh" >/dev/null || echo "Правило polkit не оновлено"
        ! command -v tailscale >/dev/null || tailscale set --operator="$user" 2>/dev/null || true
        for unit in node panel asr bot api tunnel wifi setup upgrade upgrade-check units; do
            [ -f "/etc/systemd/system/radio345-$unit.service" ] || continue
            sed "s|@USER@|$user|g; s|@ROOT@|$root|g" "$root/deploy/hub/radio345-$unit.service" > "/etc/systemd/system/radio345-$unit.service"
        done
        systemctl daemon-reload
        [ -z "$bot" ] || { systemctl enable --now radio345-bot; echo "Бот тепер окрема служба radio345-bot: запущено"; }
        [ -z "$added" ] || { systemctl enable $added; systemctl start radio345-api; echo "Додано служби:$added"; }
        echo "Файли служб оновлено; перезапустіть потрібні"; exit 0 ;;
    --no-miniapp)
        rm -f "$root/.local-data/node/miniapp-on"
        systemctl stop radio345-tunnel 2>/dev/null || true
        echo "Публічну адресу Mini App закрито"; exit 0 ;;
    *) echo "Невідомий параметр: $1"; exit 2 ;;
esac
case " $units " in *" radio345-setup "*|*" radio345-tunnel "*)   # «tailscale up» і «tailscale funnel» без root
    ! command -v tailscale >/dev/null || tailscale set --operator="$user" 2>/dev/null || true ;;
esac
case " $units " in *" radio345-wifi "*)   # точка доступу, коли мережі немає
    command -v nmcli >/dev/null || { echo "Не знайдено nmcli (NetworkManager)"; exit 1; } ;;
esac
# Оновлення системи за кнопкою панелі: oneshot-служби не запускаються тут, лише таймер перевірки.
case "${1:-}" in ""|--updates)
    for unit in radio345-upgrade.service radio345-upgrade-check.service radio345-upgrade-check.timer radio345-units.service; do
        sed "s|@USER@|$user|g; s|@ROOT@|$root|g" "$root/deploy/hub/$unit" > "/etc/systemd/system/$unit"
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
