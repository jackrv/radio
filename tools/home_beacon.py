"""Пробний iBeacon для режиму «Вдома» на Raspberry Pi."""

import argparse
import signal
import struct
from uuid import UUID


def ibeacon_payload(uuid, major, minor, measured_power):
    return struct.pack(">2B16sHHb", 0x02, 0x15, uuid.bytes, major, minor, measured_power)


def bounded_int(minimum, maximum):
    def parse(value):
        number = int(value)
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"Потрібне число від {minimum} до {maximum}")
        return number

    return parse


def advertising_power(properties):
    features = properties.get("SupportedFeatures", ())
    if "CanSetTxPower" not in features:
        raise RuntimeError("Цей адаптер BlueZ не підтримує налаштування потужності маячка.")
    capabilities = properties.get("SupportedCapabilities", {})
    return capabilities.get("MinTxPower"), capabilities.get("MaxTxPower")


def broadcast(args, payload, publish=None):
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    bluez = "org.bluez"
    advertising_manager = bluez + ".LEAdvertisingManager1"
    advertisement_interface = bluez + ".LEAdvertisement1"
    path = "/ua/radio345/HomeBeacon"
    loop = GLib.MainLoop()

    class Advertisement(dbus.service.Object):
        @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface):
            if interface != advertisement_interface:
                raise dbus.exceptions.DBusException(
                    "Невідомий інтерфейс", name="org.freedesktop.DBus.Error.UnknownInterface"
                )
            properties = {
                "Type": "broadcast",
                "ManufacturerData": dbus.Dictionary({0x004C: dbus.ByteArray(payload)}, signature="qv"),
            }
            if args.tx_power is not None:
                properties["TxPower"] = dbus.Int16(args.tx_power)
            return properties

        @dbus.service.method(advertisement_interface, in_signature="", out_signature="")
        def Release(self):
            # BlueZ зупиняється (напр., оновлення пакета): вийти з помилкою, щоб systemd підняв службу знову.
            failed(RuntimeError("Служба Bluetooth зняла маячок."))

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus(private=True)
    try:
        adapter_path = "/org/bluez/" + args.adapter
        adapter = bus.get_object(bluez, adapter_path)
        manager = dbus.Interface(adapter, advertising_manager)
        if args.power_range or args.tx_power is not None:
            properties = dbus.Interface(adapter, dbus.PROPERTIES_IFACE).GetAll(advertising_manager)
            minimum, maximum = advertising_power(properties)
            if args.power_range:
                if minimum is None or maximum is None:
                    print(f"Адаптер {args.adapter} підтримує запит потужності, але не повідомив діапазон.")
                else:
                    print(f"Потужність маячка на {args.adapter}: від {minimum} до {maximum} дБм.")
                return
            if minimum is not None and args.tx_power < minimum:
                raise RuntimeError(f"Мінімальна потужність на {args.adapter}: {minimum} дБм.")
            if maximum is not None and args.tx_power > maximum:
                raise RuntimeError(f"Максимальна потужність на {args.adapter}: {maximum} дБм.")
        Advertisement(bus, path)
        errors = []

        def registered():
            if publish is not None:
                try:
                    publish()
                except OSError as error:
                    failed(error)
                    return
            power = f" Запитана потужність: {args.tx_power} дБм." if args.tx_power is not None else ""
            print(f"Маячок передається через {args.adapter}.{power}", flush=True)

        def failed(error):
            errors.append(error)
            loop.quit()

        def stop():
            loop.quit()
            return GLib.SOURCE_REMOVE

        def bluez_changed(_name, old_owner, new_owner):
            if old_owner and old_owner != new_owner:
                failed(RuntimeError("Служба Bluetooth перезапустилася або зупинилася."))

        bus.add_signal_receiver(
            bluez_changed, signal_name="NameOwnerChanged", dbus_interface="org.freedesktop.DBus",
            bus_name="org.freedesktop.DBus", arg0=bluez,
        )
        for signum in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, stop)
        manager.RegisterAdvertisement(
            dbus.ObjectPath(path), dbus.Dictionary({}, signature="sv"),
            reply_handler=registered, error_handler=failed,
        )
        loop.run()
        if errors:
            raise errors[0]
    except dbus.DBusException as error:
        raise RuntimeError(str(error)) from error
    finally:
        # BlueZ знімає оголошення, коли його власник від'єднується від D-Bus.
        bus.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uuid", nargs="?", type=UUID, help="UUID, який треба ввести в телефоні")
    parser.add_argument("--adapter", default="hci0", help="Ім’я Bluetooth-адаптера (типово hci0)")
    parser.add_argument("--major", type=bounded_int(0, 65535), default=1)
    parser.add_argument("--minor", type=bounded_int(0, 65535), default=1)
    parser.add_argument("--measured-power", type=bounded_int(-128, 127), default=-59,
                        help="RSSI на відстані 1 м у дБм (типове значення для проби: -59)")
    power = parser.add_mutually_exclusive_group()
    power.add_argument("--power-range", action="store_true", help="Показати доступний діапазон потужності")
    power.add_argument("--tx-power", type=bounded_int(-127, 20), help="Запитана потужність передавача у дБм")
    parser.add_argument("--managed", action="store_true", help="Запустити службу зі збереженим UUID")
    args = parser.parse_args()
    if args.managed and (args.uuid is not None or args.power_range):
        parser.error("Служба бере збережений UUID автоматично.")
    if args.uuid is None and not (args.power_range or args.managed):
        parser.error("Укажіть UUID маячка.")

    marker = None
    try:
        publish = None
        if args.managed:
            from pathlib import Path
            from shared.home_beacon import managed_uuid, published_path, write_uuid

            marker = published_path()
            args.uuid = managed_uuid(Path.cwd())

            def publish():
                write_uuid(marker, args.uuid)

        payload = None if args.power_range else ibeacon_payload(
            args.uuid, args.major, args.minor, args.measured_power,
        )
        broadcast(args, payload, publish)
    except ImportError:
        parser.exit(1, "Потрібні системний Python і пакети python3-dbus та python3-gi.\n")
    except (RuntimeError, OSError) as error:
        parser.exit(1, f"Маячок не запущено: {error}\n")
    finally:
        if marker is not None:
            marker.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
