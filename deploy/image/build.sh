#!/bin/sh
# Збирає образ Raspberry Pi OS Lite для Radio 345 через pi-gen у Docker на Mac.
# Результат — у ~/Documents/Radio345-образи: образ і .json для Imager. Ключів і паролів в образі немає: користувача,
# SSH і Wi-Fi задає Raspberry Pi Imager під час запису карти через цей .json (застосовує cloud-init).
#   sh deploy/image/build.sh
# Змінні: R345_IMAGE_OUT (тека результату), R345_IMAGE_WORK (копія pi-gen).
set -eu

PIGEN_REPO=https://github.com/RPi-Distro/pi-gen
PIGEN_COMMIT=ac7da68984dee90bee0e581a3dd2af067ec824bd   # гілка arm64, trixie
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${R345_IMAGE_OUT:-$HOME/Documents/Radio345-образи}
WORK=${R345_IMAGE_WORK:-$HOME/Library/Caches/radio345-image}
PATH="$HOME/.docker/bin:$PATH"

command -v docker >/dev/null || { echo "Немає Docker: встановіть Docker Desktop і запустіть його"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker не запущено: відкрийте Docker Desktop"; exit 1; }
free=$(df -g "$HOME" | awk 'NR==2{print $4}')
[ "$free" -ge 20 ] || { echo "Замало місця: вільно ${free} ГБ, потрібно щонайменше 20"; exit 1; }

# Своя копія pi-gen на зафіксованому коміті: наш етап і налаштування кладемо в неї.
if [ ! -d "$WORK/pi-gen/.git" ]; then
	mkdir -p "$WORK"
	git clone -q -b arm64 "$PIGEN_REPO" "$WORK/pi-gen"
fi
cd "$WORK/pi-gen"
git fetch -q origin arm64
git checkout -q -f "$PIGEN_COMMIT"
git clean -q -fdx -e work -e deploy
rm -rf deploy
rm -f stage2/EXPORT_IMAGE
for stage in stage3 stage4 stage5; do touch "$stage/SKIP" "$stage/SKIP_IMAGES"; done
cp -R "$HERE/stage-radio345" ./stage2-radio345

{
	echo "IMG_NAME=radio345"
	echo "RELEASE=trixie"
	echo "TARGET_HOSTNAME=radio345"
	echo "LOCALE_DEFAULT=en_GB.UTF-8"
	echo "KEYBOARD_KEYMAP=us"
	echo "KEYBOARD_LAYOUT=\"English (US)\""
	echo "TIMEZONE_DEFAULT=Europe/Kyiv"
	echo "WPA_COUNTRY=UA"
	echo "ENABLE_SSH=1"
	echo "ENABLE_CLOUD_INIT=1"
	echo "DEPLOY_COMPRESSION=xz"
	echo "STAGE_LIST=\"stage0 stage1 stage2 stage2-radio345\""
} > config

./build-docker.sh

mkdir -p "$OUT"
image=$(ls deploy/*.img.xz)
name=$(basename "$image" .img.xz)
mv "$image" "$OUT/$name.img.xz"
mv deploy/*.info "$OUT/$name.info"
rm -f config
sh "$HERE/imager-json.sh" "$OUT/$name.img.xz"
echo "Готово: $OUT/$name.img.xz. Raspberry Pi Imager: App Options → Content Repository → Use custom file → $name.json,"
echo "далі Raspberry Pi 5 → Radio 345 — Imager запитає користувача, пароль, SSH і Wi-Fi."
