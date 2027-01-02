"""Маячок після перезапуску BlueZ: служба має вийти з помилкою, щоб systemd її підняв."""

import signal
import sys
from types import ModuleType, SimpleNamespace

import pytest

from tools import home_beacon


def fake_bluez(monkeypatch, during_loop):
    """Підставні dbus і GLib; during_loop(advertisement, signals) виконується замість циклу подій."""
    made, signals, closed = [], {}, []

    class DBusObject:
        def __init__(self, *_args):
            made.append(self)

    def method(*_args, **_kwargs):
        return lambda function: function

    bus = SimpleNamespace(get_object=lambda *_: None, add_signal_receiver=lambda *_a, **_k: None,
                          close=lambda: closed.append(True))
    manager = SimpleNamespace(RegisterAdvertisement=lambda *_a, reply_handler, error_handler: reply_handler())
    dbus = ModuleType("dbus")
    dbus.PROPERTIES_IFACE = "properties"
    dbus.DBusException = type("DBusException", (Exception,), {})
    dbus.SystemBus = lambda private: bus
    dbus.Interface = lambda *_: manager
    dbus.ObjectPath = str
    dbus.Dictionary = lambda value, signature: value
    dbus.service = ModuleType("dbus.service")
    dbus.service.Object, dbus.service.method = DBusObject, method
    mainloop, glib_loop = ModuleType("dbus.mainloop"), ModuleType("dbus.mainloop.glib")
    glib_loop.DBusGMainLoop = lambda set_as_default: None
    repository = ModuleType("gi.repository")
    repository.GLib = SimpleNamespace(
        MainLoop=lambda: SimpleNamespace(run=lambda: during_loop(made[0], signals), quit=lambda: None),
        PRIORITY_DEFAULT=0, SOURCE_REMOVE=False,
        unix_signal_add=lambda _priority, number, handler: signals.__setitem__(number, handler),
    )
    for name, module in {"dbus": dbus, "dbus.service": dbus.service, "dbus.mainloop": mainloop,
                         "dbus.mainloop.glib": glib_loop, "gi": ModuleType("gi"),
                         "gi.repository": repository}.items():
        monkeypatch.setitem(sys.modules, name, module)
    return closed


ARGS = SimpleNamespace(adapter="hci0", power_range=False, tx_power=None)


def test_release_by_bluez_is_a_failure(monkeypatch):
    closed = fake_bluez(monkeypatch, lambda advertisement, _signals: advertisement.Release())
    with pytest.raises(RuntimeError):
        home_beacon.broadcast(ARGS, b"")
    assert closed


def test_requested_stop_is_clean(monkeypatch):
    closed = fake_bluez(monkeypatch, lambda _advertisement, signals: signals[signal.SIGTERM]())
    home_beacon.broadcast(ARGS, b"")
    assert closed
