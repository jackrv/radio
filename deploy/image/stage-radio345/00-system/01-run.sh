#!/bin/bash -e
# Підготовка системи Radio 345 поверх Raspberry Pi OS Lite (pi-gen stage2).

# Зайве: віддалений доступ дає Tailscale. Bluetooth лишається (ідея «вдома» за маячком Pi).
# cloud-init лишається: він застосовує налаштування Raspberry Pi Imager (користувач, ключ SSH, Wi-Fi), поки немає майстра.
on_chroot << EOF
apt-get purge -y --autoremove rpi-connect-lite \
	build-essential gdb strace mkvtoolnix ntfs-3g cifs-utils p7zip-full rpicam-apps-lite
EOF

# Tailscale — зі свого репозиторію apt (Funnel дає й публічну адресу Mini App).
install -d -m 755 "${ROOTFS_DIR}/usr/share/keyrings"
curl -fsSL "https://pkgs.tailscale.com/stable/debian/${RELEASE}.noarmor.gpg" \
	-o "${ROOTFS_DIR}/usr/share/keyrings/tailscale-archive-keyring.gpg"
curl -fsSL "https://pkgs.tailscale.com/stable/debian/${RELEASE}.tailscale-keyring.list" \
	-o "${ROOTFS_DIR}/etc/apt/sources.list.d/tailscale.list"
on_chroot << EOF
apt-get update
apt-get install -y tailscale
EOF

# Цілодобова робота: підкачка лише в пам'яті, обмежений журнал, Wi-Fi без енергозбереження
# й нескінченні спроби перепідключення.
install -D -m 644 files/80-zram-only.conf "${ROOTFS_DIR}/etc/rpi/swap.conf.d/80-zram-only.conf"
install -D -m 644 files/journald-radio345.conf "${ROOTFS_DIR}/etc/systemd/journald.conf.d/90-radio345.conf"
install -D -m 644 files/networkmanager-radio345.conf "${ROOTFS_DIR}/etc/NetworkManager/conf.d/90-radio345.conf"

# Перше ввімкнення на повільній карті: без fstrim, з більшим часом на запуск і повтором avahi.
install -D -m 644 files/fstrim-radio345.conf "${ROOTFS_DIR}/etc/systemd/system/fstrim.service.d/90-radio345.conf"
install -D -m 644 files/avahi-radio345.conf "${ROOTFS_DIR}/etc/systemd/system/avahi-daemon.service.d/90-radio345.conf"
install -D -m 644 files/systemd-radio345.conf "${ROOTFS_DIR}/etc/systemd/system.conf.d/90-radio345.conf"
