#!/bin/sh
# Окрема користувацька служба Pi. Тільки модель і Python для tiny мають бути підготовлені.
set -eu
umask 077
cd "$(dirname "$0")/../.."
root=$(pwd)
shadow=$(.venv/bin/python -c 'import config; from shared.paths import place; print(place(config.BASE_DIR, ".local-experiments") / "shadow-tiny")')
if [ ! -s "$shadow/model/model.bin" ] || [ ! -x "$shadow/venv/bin/python" ]; then
    echo "Підготуйте модель tiny та окреме Python-середовище в $shadow" >&2
    exit 1
fi
user_units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$user_units"
escape() { printf '%s' "$1" | sed 's/[&|\\]/\\&/g'; }
unit=$(mktemp "$user_units/.radio345-shadow.XXXXXX")
trap 'rm -f "$unit"' EXIT
sed "s|@ROOT@|$(escape "$root")|g; s|@SHADOW@|$(escape "$shadow")|g" deploy/hub/user/radio345-shadow.service > "$unit"
mv "$unit" "$user_units/radio345-shadow.service"
install -m 0600 server/shadow_asr.py "$shadow/shadow_asr.py"
loginctl --no-ask-password enable-linger "$(id -un)"
systemctl --user daemon-reload
systemctl --user enable radio345-shadow.service
systemctl --user restart radio345-shadow.service
systemctl --user is-active radio345-shadow.service
