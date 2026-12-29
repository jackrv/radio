"""Збережені мережі Wi-Fi для «Налаштування → Система → Мережа» (панель, без root).

Нова мережа додається профілем NetworkManager з автопідключенням, але поточна не перемикається:
Pi під'єднається до неї сама, коли знайома мережа зникне (переїзд, інший роутер). Змінювати системні
профілі панелі дозволяє правило polkit з deploy/hub/control.sh.
"""
from __future__ import annotations

import shutil
import subprocess
import sys

from server.wifi_setup import AP_NAME, IFACE, key_mgmt, nmcli_error, parse_scan, split_terse, validate


class WifiError(Exception):
    pass


def available() -> bool:
    return sys.platform.startswith("linux") and bool(shutil.which("nmcli"))


def _run(args, run, timeout=30):
    try:
        return run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WifiError(f"NetworkManager не відповідає: {exc}") from None


def ssid_of(name: str, run=subprocess.run) -> str:
    """Назва мережі профілю: Raspberry Pi Imager називає профіль «netplan-wlan0-<мережа>»."""
    out = _run(["nmcli", "-g", "802-11-wireless.ssid", "connection", "show", "id", name], run).stdout
    return split_terse(out.strip())[0] or name


def saved(run=subprocess.run) -> list[dict]:
    """Збережені профілі Wi-Fi (без точки налаштування): профіль, назва мережі й чи активний зараз."""
    out = _run(["nmcli", "-t", "-f", "NAME,TYPE,ACTIVE", "connection", "show"], run).stdout
    rows = []
    for line in out.splitlines():
        name, kind, active = (split_terse(line) + ["", "", ""])[:3]
        if kind == "802-11-wireless" and name != AP_NAME:
            rows.append({"name": name, "ssid": ssid_of(name, run), "active": active == "yes"})
    return sorted(rows, key=lambda r: (not r["active"], r["ssid"].lower()))


def visible(run=subprocess.run) -> list[dict]:
    """Мережі з останнього скану (без нового сканування: воно рве поточне з'єднання на частині адаптерів)."""
    out = _run(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "no"], run).stdout
    return [{"ssid": n.ssid, "signal": n.signal, "secure": n.secure, "security": n.security} for n in parse_scan(out)]


def add(ssid: str, password: str, hidden: bool = False, run=subprocess.run) -> None:
    error = validate(ssid, password)
    if error:
        raise WifiError(error)
    if any(r["ssid"] == ssid for r in saved(run)):
        raise WifiError(f"Мережа «{ssid}» вже збережена")
    security = next((n["security"] for n in visible(run) if n["ssid"] == ssid), "")
    args = ["nmcli", "connection", "add", "type", "wifi", "ifname", IFACE, "con-name", ssid, "ssid", ssid,
            "connection.autoconnect", "yes"]
    if hidden:
        args += ["802-11-wireless.hidden", "yes"]
    if password:
        args += ["wifi-sec.key-mgmt", key_mgmt(security), "wifi-sec.psk", password]
    result = _run(args, run)
    if result.returncode != 0:
        raise WifiError(denied(result) or f"Не вдалося зберегти: {nmcli_error(result.stderr + chr(10) + result.stdout)}")


def remove(name: str, run=subprocess.run) -> None:
    row = next((r for r in saved(run) if r["name"] == name), None)
    if row is None:
        raise WifiError(f"Мережі «{name}» немає серед збережених")
    if row["active"]:
        raise WifiError("Це поточна мережа: прибрати її звідси не можна — Pi втратить зв'язок")
    result = _run(["nmcli", "connection", "delete", "id", name], run)
    if result.returncode != 0:
        raise WifiError(denied(result) or f"Не вдалося прибрати: {nmcli_error(result.stderr + chr(10) + result.stdout)}")


def denied(result) -> str:
    text = (result.stderr + result.stdout).lower()
    if "not authorized" in text or "insufficient privileges" in text or "permission denied" in text:
        return "NetworkManager не дозволяє панелі змінювати мережі: один раз на Pi — sudo sh deploy/hub/control.sh"
    return ""
