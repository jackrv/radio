"""Збережені мережі Wi-Fi сторінки «Система» (nmcli підмінено)."""
import subprocess

import pytest

from server import wifi_known

SHOW = "Дім-1:802-11-wireless:yes\nradio345-setup:802-11-wireless:no\nnetplan-wlan0-Дача:802-11-wireless:no\nWired:802-3-ethernet:yes\n"
SCAN = "Сусіди:70:WPA3\nДача:40:WPA2\n"


class Nmcli:
    def __init__(self, add_rc=0, add_err=""):
        self.calls, self.add_rc, self.add_err = [], add_rc, add_err

    def __call__(self, args, **kw):
        self.calls.append(args)
        if args[-2:] == ["connection", "show"]:
            return subprocess.CompletedProcess(args, 0, SHOW, "")
        if "-g" in args:
            return subprocess.CompletedProcess(args, 0, args[-1].removeprefix("netplan-wlan0-") + "\n", "")
        if "wifi" in args and "list" in args:
            return subprocess.CompletedProcess(args, 0, SCAN, "")
        if args[1:3] == ["connection", "add"]:
            return subprocess.CompletedProcess(args, self.add_rc, "", self.add_err)
        return subprocess.CompletedProcess(args, 0, "", "")


def test_saved_skips_setup_ap_and_cable_current_first():
    assert wifi_known.saved(Nmcli()) == [{"name": "Дім-1", "ssid": "Дім-1", "active": True},
                                         {"name": "netplan-wlan0-Дача", "ssid": "Дача", "active": False}]


def test_add_uses_scan_security_and_autoconnect():
    run = Nmcli()
    wifi_known.add("Сусіди", "пароль-1234", run=run)
    add = next(a for a in run.calls if a[1:3] == ["connection", "add"])
    assert add[add.index("wifi-sec.key-mgmt") + 1] == "sae"
    assert add[add.index("connection.autoconnect") + 1] == "yes"
    assert not any(a[1:3] == ["connection", "up"] for a in run.calls)     # поточну мережу не перемикає


def test_add_refuses_duplicates_bad_password_and_explains_polkit():
    with pytest.raises(wifi_known.WifiError, match="вже збережена"):
        wifi_known.add("Дача", "пароль-1234", run=Nmcli())
    with pytest.raises(wifi_known.WifiError, match="від 8 до 63"):
        wifi_known.add("Нова", "123", run=Nmcli())
    with pytest.raises(wifi_known.WifiError, match="control.sh"):
        wifi_known.add("Нова", "", run=Nmcli(add_rc=4, add_err="Error: Insufficient privileges."))


def test_remove_keeps_current_network():
    run = Nmcli()
    with pytest.raises(wifi_known.WifiError, match="поточна"):
        wifi_known.remove("Дім-1", run=run)
    wifi_known.remove("netplan-wlan0-Дача", run=run)
    assert ["nmcli", "connection", "delete", "id", "netplan-wlan0-Дача"] in run.calls


def test_polkit_allows_only_network_profiles():
    from pathlib import Path
    rules = (Path(__file__).resolve().parents[1] / "deploy/hub/control.sh").read_text(encoding="utf-8")
    assert 'action.id == "org.freedesktop.NetworkManager.settings.modify.system"' in rules
    assert "network-control" not in rules
