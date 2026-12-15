#!/bin/sh
# Опис образу для Raspberry Pi Imager 2: без нього Imager не пропонує свої налаштування (користувач,
# пароль, SSH, Wi-Fi) для власного образу. Пише <образ>.json поруч з образом.
#   sh deploy/image/imager-json.sh ~/Documents/Radio345-образи/<образ>.img.xz
# В Imager: App Options → Content Repository → Use custom file → цей .json; далі Raspberry Pi 5 (чи 4) → Radio 345.
set -eu
image=$1
[ -f "$image" ] || { echo "Немає файла образу: $image"; exit 1; }
case "$image" in *.img.xz) ;; *) echo "Потрібен .img.xz"; exit 1 ;; esac

echo "Рахую розмір і SHA-256 розпакованого образу…"
extract_size=$(xz --robot --list "$image" | awk '$1 == "totals" {print $5}')
extract_sha256=$(xz -dc "$image" | shasum -a 256 | cut -d' ' -f1)
download_sha256=$(shasum -a 256 "$image" | cut -d' ' -f1)
download_size=$(stat -f %z "$image")

python3 - "$image" "$extract_size" "$extract_sha256" "$download_size" "$download_sha256" <<'EOF'
import json, re, sys
from pathlib import Path
image, extract_size, extract_sha256, download_size, download_sha256 = sys.argv[1:]
path = Path(image).resolve()
date = re.search(r"\d{4}-\d{2}-\d{2}", path.name)
pi5 = {"name": "Raspberry Pi 5", "tags": ["pi5-64bit"], "default": True, "description": "Raspberry Pi 5, 500, CM5",
       "matching_type": "exclusive"}
pi4 = {"name": "Raspberry Pi 4", "tags": ["pi4-64bit"], "description": "Raspberry Pi 4, 400, CM4", "matching_type": "inclusive"}
entry = {
    "name": "Radio 345",
    "description": "Raspberry Pi OS Lite + Radio 345; проєкт ставиться під час першого ввімкнення",
    "url": path.as_uri(),
    "extract_size": int(extract_size),
    "extract_sha256": extract_sha256,
    "image_download_size": int(download_size),
    "image_download_sha256": download_sha256,
    "release_date": date.group() if date else "",
    "init_format": "cloudinit-rpi",
    "devices": ["pi5-64bit", "pi4-64bit"],
}
out = path.with_name(path.name[:-len(".img.xz")] + ".json")
out.write_text(json.dumps({"imager": {"devices": [pi5, pi4]}, "os_list": [entry]}, ensure_ascii=False, indent=2) + "\n",
               encoding="utf-8")
print(f"Готово: {out}")
EOF
