#!/bin/bash -e
# Проєкт в образі: git-копія GitHub (лише файли профілю pi) з готовим .venv і стандартна whisper-tiny.
# У домашню теку користувача їх переносить radio345-firstboot під час першого ввімкнення.
REPO=https://github.com/jackrv/radio.git

on_chroot << EOF
set -e
seed=/usr/local/share/radio345
rm -rf "\$seed"
mkdir -p "\$seed/hub"
cd "\$seed/hub"
git init -q -b main
git remote add origin "$REPO"
git fetch -q origin main
git config core.sparseCheckout true
git show FETCH_HEAD:deploy/profiles/pi.files | grep -v '^#' > .git/info/sparse-checkout
git checkout -q -f -B main FETCH_HEAD
git branch -q -u origin/main 2>/dev/null || true
echo "radio345: код \$(git rev-parse --short HEAD)"
# Пакети ставимо тут: на Pi з повільною карткою встановлення тривало понад 5 хв.
python3 -m venv .venv
.venv/bin/pip install -q --no-cache-dir --upgrade pip
.venv/bin/pip install -q --no-cache-dir -r deploy/requirements/hub.txt
EOF

install -d -m 755 "${ROOTFS_DIR}/usr/local/share/radio345/whisper-tiny"
install -m 644 files/whisper-tiny/* "${ROOTFS_DIR}/usr/local/share/radio345/whisper-tiny/"

# Клієнт Google Drive з Mac, якщо є: у майстрі лишається сама кнопка входу.
if [ -f files/google-client.json ]; then
	install -d -m 700 "${ROOTFS_DIR}/usr/local/share/radio345/hub/.local-data"
	install -m 600 files/google-client.json "${ROOTFS_DIR}/usr/local/share/radio345/hub/.local-data/google-client.json"
fi
install -m 755 files/radio345-wait "${ROOTFS_DIR}/usr/local/sbin/radio345-wait"
install -m 644 files/radio345-wait.service "${ROOTFS_DIR}/etc/systemd/system/radio345-wait.service"
install -m 755 files/radio345-firstboot "${ROOTFS_DIR}/usr/local/sbin/radio345-firstboot"
install -m 644 files/radio345-firstboot.service "${ROOTFS_DIR}/etc/systemd/system/radio345-firstboot.service"
on_chroot << EOF
chown -R 1000:1000 /usr/local/share/radio345/hub /usr/local/share/radio345/whisper-tiny
systemctl enable radio345-firstboot.service radio345-wait.service
EOF
