#!/bin/bash -e
# Підготовка системи Radio 345 поверх Raspberry Pi OS Lite (pi-gen stage2).

# Зайве: віддалений доступ дає Tailscale, Bluetooth не потрібен. cloud-init лишається:
# він застосовує налаштування Raspberry Pi Imager (користувач, ключ SSH, Wi-Fi), поки немає майстра.
on_chroot << EOF
apt-get purge -y --autoremove rpi-connect-lite \
	bluez bluez-firmware \
	build-essential gdb strace mkvtoolnix ntfs-3g cifs-utils p7zip-full rpicam-apps-lite
EOF

# Bluetooth вимкнено й апаратно.
cat >> "${ROOTFS_DIR}/boot/firmware/config.txt" << EOF

# Radio 345: без Bluetooth
[pi5]
dtoverlay=disable-bt-pi5
[all]
dtoverlay=disable-bt
EOF

# Tailscale і ngrok — зі своїх репозиторіїв apt.
install -d -m 755 "${ROOTFS_DIR}/usr/share/keyrings"
curl -fsSL "https://pkgs.tailscale.com/stable/debian/${RELEASE}.noarmor.gpg" \
	-o "${ROOTFS_DIR}/usr/share/keyrings/tailscale-archive-keyring.gpg"
curl -fsSL "https://pkgs.tailscale.com/stable/debian/${RELEASE}.tailscale-keyring.list" \
	-o "${ROOTFS_DIR}/etc/apt/sources.list.d/tailscale.list"
curl -fsSL https://ngrok-agent.s3.amazonaws.com/ngrok.asc \
	-o "${ROOTFS_DIR}/usr/share/keyrings/ngrok.asc"
echo "deb [signed-by=/usr/share/keyrings/ngrok.asc] https://ngrok-agent.s3.amazonaws.com bookworm main" \
	> "${ROOTFS_DIR}/etc/apt/sources.list.d/ngrok.list"
on_chroot << EOF
apt-get update
apt-get install -y tailscale ngrok
EOF

# Цілодобова робота: підкачка лише в пам'яті, обмежений журнал, Wi-Fi без енергозбереження
# й нескінченні спроби перепідключення.
install -D -m 644 files/80-zram-only.conf "${ROOTFS_DIR}/etc/rpi/swap.conf.d/80-zram-only.conf"
install -D -m 644 files/journald-radio345.conf "${ROOTFS_DIR}/etc/systemd/journald.conf.d/90-radio345.conf"
install -D -m 644 files/networkmanager-radio345.conf "${ROOTFS_DIR}/etc/NetworkManager/conf.d/90-radio345.conf"
