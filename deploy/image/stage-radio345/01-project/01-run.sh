#!/bin/bash -e
# Проєкт в образі: git-копія GitHub (лише файли профілю pi), пакети Python для .venv і стандартна whisper-tiny.
# У домашню теку користувача її переносить radio345-firstboot під час першого ввімкнення.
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
python3 -m venv /tmp/radio345-venv
/tmp/radio345-venv/bin/pip install -q --upgrade pip
/tmp/radio345-venv/bin/pip wheel -q -w "\$seed/wheels" -r deploy/requirements/hub.txt
rm -rf /tmp/radio345-venv
EOF

install -d -m 755 "${ROOTFS_DIR}/usr/local/share/radio345/whisper-tiny"
install -m 644 files/whisper-tiny/* "${ROOTFS_DIR}/usr/local/share/radio345/whisper-tiny/"

install -m 755 files/radio345-firstboot "${ROOTFS_DIR}/usr/local/sbin/radio345-firstboot"
install -m 644 files/radio345-firstboot.service "${ROOTFS_DIR}/etc/systemd/system/radio345-firstboot.service"
on_chroot << EOF
systemctl enable radio345-firstboot.service
EOF
