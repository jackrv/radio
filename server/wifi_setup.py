"""Налаштування Wi-Fi на Pi без мережі: власна точка доступу й сторінка вибору мережі.

Служба radio345-wifi (root, лише stdlib і nmcli). Якщо після ввімкнення чи обриву
немає жодного з'єднання (Ethernet чи Wi-Fi), Pi піднімає точку доступу
`Radio345-Setup` (типово відкриту; пароль задається на сторінці); будь-яка адреса в ній веде на сторінку http://10.42.0.1/ —
список знайдених мереж, поле прихованої мережі й пароль. Без клієнтів точка
періодично гасне, щоб NetworkManager спробував знайомі мережі.
"""
from __future__ import annotations

import html
import logging
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

LOG = logging.getLogger("radio345.wifi")

IFACE = os.environ.get("RADIO_SETUP_WIFI_IFACE", "wlan0")
AP_NAME = "radio345-setup"              # профіль NetworkManager
AP_SSID = "Radio345-Setup"
AP_ADDR = "10.42.0.1"
PASSWORD_FILE = Path("/var/lib/radio345-wifi/ap-password")   # StateDirectory служби
DNSMASQ_CONF = Path("/etc/NetworkManager/dnsmasq-shared.d/radio345-portal.conf")

BOOT_GRACE = 60          # с після старту: NetworkManager сам під'єднує знайомі мережі
OFFLINE_GRACE = 120      # с без мережі, коли вона вже була
AP_IDLE_RETRY = 300      # с точки без клієнтів → спроба знайомих мереж
KNOWN_RETRY = 60         # с на ту спробу
CONNECT_WAIT = 45        # с на під'єднання до обраної мережі
TICK = 5


def split_terse(line: str) -> list[str]:
    """Поля `nmcli -t`: роздільник ':', екранування '\\:' і '\\\\'."""
    fields, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


@dataclass(frozen=True)
class Network:
    ssid: str
    signal: int
    secure: bool


def parse_scan(text: str) -> list[Network]:
    """`nmcli -t -f SSID,SIGNAL,SECURITY device wifi list` → мережі без повторів, найсильніші першими."""
    best: dict[str, Network] = {}
    for line in text.splitlines():
        parts = split_terse(line)
        if len(parts) < 3 or not parts[0] or parts[0] == AP_SSID:
            continue
        try:
            signal = int(parts[1])
        except ValueError:
            signal = 0
        net = Network(parts[0], signal, parts[2] not in ("", "--"))
        if net.ssid not in best or best[net.ssid].signal < signal:
            best[net.ssid] = net
    return sorted(best.values(), key=lambda n: (-n.signal, n.ssid.lower()))


def is_online(device_text: str) -> bool:
    """`nmcli -t -f TYPE,STATE,CONNECTION device`: є під'єднаний Ethernet чи Wi-Fi, крім власної точки."""
    for line in device_text.splitlines():
        parts = split_terse(line)
        if len(parts) >= 3 and parts[0] in ("ethernet", "wifi") and parts[1] == "connected" and parts[2] != AP_NAME:
            return True
    return False


def validate(ssid: str, password: str) -> str | None:
    if not ssid or len(ssid.encode()) > 32:
        return "Назва мережі — від 1 до 32 байтів."
    if password and not 8 <= len(password) <= 63:
        return "Пароль Wi-Fi — від 8 до 63 символів або порожній для відкритої мережі."
    return None


def run_cmd(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(args, 1, "", str(exc))


class WifiSetup:
    """Стан точки доступу. `run` і `clock` підмінюються в тестах."""

    def __init__(self, password_file: Path = PASSWORD_FILE, run=run_cmd, clock=time.monotonic, sleep=time.sleep):
        self.password_file = password_file
        self.sleep = sleep
        self.run = run
        self.clock = clock
        self.lock = threading.Lock()
        self.networks: list[Network] = []
        self.message = ""                 # результат останньої спроби, для сторінки
        self.ap_active = False
        self.connecting = False
        self.last_request = 0.0
        self.offline_since: float | None = clock()
        self.ap_since = 0.0
        self.retry_until: float | None = None
        self.grace = BOOT_GRACE
        self.was_online: bool | None = None

    # --- пароль точки ---
    @property
    def password(self) -> str:
        try:
            return self.password_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def save_password(self, password: str) -> str:
        """Порожній — відкрита точка. Діє з наступного підняття, щоб не обірвати телефон."""
        if password and not 8 <= len(password) <= 63:
            return "Пароль точки — від 8 до 63 символів."
        try:
            if not password:
                self.password_file.unlink(missing_ok=True)
                return "Точка доступу буде відкритою з наступного підняття."
            self.password_file.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.password_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(password + "\n")
        except OSError as exc:
            LOG.warning("Пароль точки не збережено: %s", exc)
            return "Не вдалося зберегти пароль точки."
        LOG.info("Пароль точки доступу змінено")
        return "Пароль точки збережено: діятиме з наступного підняття."

    # --- nmcli ---
    def online(self) -> bool:
        return is_online(self.run(["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device"]).stdout)

    def scan(self, rescan: bool = True) -> None:
        out = self.run(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                        "ifname", IFACE, "--rescan", "yes" if rescan else "no"], timeout=30)
        found = parse_scan(out.stdout) if out.returncode == 0 else []
        if found:                         # у режимі точки скан часто порожній: лишаємо попередній
            self.networks = found

    def has_clients(self) -> bool:
        out = self.run(["iw", "dev", IFACE, "station", "dump"])
        return "Station" in out.stdout

    def start_ap(self) -> bool:
        self.run(["nmcli", "radio", "wifi", "on"])
        self.scan()                       # поки радіо вільне
        self.run(["nmcli", "connection", "delete", AP_NAME])
        add = ["nmcli", "connection", "add", "type", "wifi", "ifname", IFACE, "con-name", AP_NAME,
               "autoconnect", "no", "ssid", AP_SSID,
               "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg", "802-11-wireless.channel", "6",
               "ipv4.method", "shared", "ipv4.addresses", f"{AP_ADDR}/24", "ipv6.method", "disabled"]
        password = self.password
        if password:
            add += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.proto", "rsn", "wifi-sec.pairwise", "ccmp",
                    "wifi-sec.group", "ccmp", "wifi-sec.pmf", "disable", "wifi-sec.psk", password]
        if self.run(add).returncode != 0 or self.run(["nmcli", "connection", "up", AP_NAME], timeout=40).returncode != 0:
            LOG.error("Не вдалося підняти точку доступу %s", AP_SSID)
            return False
        self.ap_active, self.ap_since = True, self.clock()
        LOG.info("Мережі немає: точка доступу %s (%s), сторінка http://%s/",
                 AP_SSID, "з паролем" if password else "відкрита", AP_ADDR)
        return True

    def stop_ap(self) -> None:
        self.run(["nmcli", "connection", "down", AP_NAME], timeout=20)
        self.ap_active = False

    def connect(self, ssid: str, password: str, hidden: bool) -> bool:
        """Гасить точку, пробує мережу; при невдачі прибирає новий профіль і піднімає точку знову."""
        before = set(self.run(["nmcli", "-t", "-f", "UUID", "connection", "show"]).stdout.split())
        self.stop_ap()
        self.run(["nmcli", "device", "wifi", "rescan", "ifname", IFACE])
        self.sleep(3)
        cmd = ["nmcli", "--wait", str(CONNECT_WAIT), "device", "wifi", "connect", ssid, "ifname", IFACE]
        if password:
            cmd += ["password", password]
        if hidden:
            cmd += ["hidden", "yes"]
        result = self.run(cmd, timeout=CONNECT_WAIT + 15)
        if result.returncode == 0 and self.online():
            LOG.info("Під'єднано до Wi-Fi «%s»", ssid)
            self.message = f"Під'єднано до «{ssid}»."
            self.offline_since = None
            return True
        for uuid in set(self.run(["nmcli", "-t", "-f", "UUID", "connection", "show"]).stdout.split()) - before:
            self.run(["nmcli", "connection", "delete", "uuid", uuid])
        reason = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["немає відповіді"]
        LOG.warning("Не вдалося під'єднатися до «%s»: %s", ssid, reason[0])
        self.message = f"Не вдалося під'єднатися до «{ssid}»: перевірте пароль і відстань до роутера."
        self.start_ap()
        return False

    def request_connect(self, ssid: str, password: str, hidden: bool) -> str | None:
        error = validate(ssid, password)
        if error:
            return error
        with self.lock:
            if self.connecting:
                return "Вже під'єднуюся, зачекайте."
            self.connecting = True

        def work():
            self.sleep(2)                 # дати сторінці дійти до телефона
            try:
                with self.lock:
                    self.connect(ssid, password, hidden)
            finally:
                self.connecting = False

        threading.Thread(target=work, daemon=True).start()
        return None

    # --- головний цикл ---
    def step(self) -> None:
        if self.connecting:
            return
        with self.lock:
            now = self.clock()
            if self.ap_active:
                busy = self.has_clients() or now - self.last_request < AP_IDLE_RETRY
                if not busy and now - self.ap_since >= AP_IDLE_RETRY:
                    LOG.info("Точка без клієнтів: пробую знайомі мережі")
                    self.stop_ap()
                    self.retry_until = now + KNOWN_RETRY
                return
            online = self.online()
            if online != self.was_online:
                if online:
                    LOG.info("Мережа є: точка доступу не потрібна")
                else:
                    LOG.info("Мережі немає: точка доступу через %d с, якщо не з'явиться", self.grace)
                self.was_online = online
            if online:
                self.offline_since, self.retry_until, self.grace = None, None, OFFLINE_GRACE
                return
            if self.retry_until is not None:
                if now < self.retry_until:
                    return
                self.retry_until = None
                self.start_ap()
                return
            if self.offline_since is None:
                self.offline_since = now
            if now - self.offline_since >= self.grace:
                self.start_ap()


STYLE = """body{font:16px/1.4 -apple-system,system-ui,sans-serif;margin:0;background:#f4f4f2;color:#1d1d1b}
main{max-width:460px;margin:0 auto;padding:20px}h1{font-size:22px;margin:0 0 4px}p{margin:6px 0 14px;color:#555}
.box{background:#fff;border:1px solid #ddd;border-radius:10px;padding:4px 12px;margin-bottom:14px}
label.net{display:flex;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid #eee}
label.net:last-child{border:0}.net span{flex:1}.sig{color:#888;font-size:14px}
input[type=text],input[type=password]{width:100%;box-sizing:border-box;font:inherit;padding:10px;border:1px solid #ccc;border-radius:8px;margin:4px 0 12px}
button{width:100%;font:inherit;padding:12px;border:0;border-radius:8px;background:#1d1d1b;color:#fff}
.msg{background:#fff3d6;border-radius:8px;padding:10px;color:#1d1d1b}a{color:#555}"""


def page(body: str) -> bytes:
    return ("<!doctype html><html lang=uk><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Radio 345 — Wi-Fi</title><style>{STYLE}</style><main>{body}</main></html>").encode()


def bars(signal: int) -> str:
    return "▂▄▆█"[: max(1, min(4, signal // 25 + 1))]


def form_page(setup: WifiSetup) -> bytes:
    esc = html.escape
    rows = "".join(
        f"<label class=net><input type=radio name=ssid value='{esc(n.ssid, True)}'{' checked' if i == 0 else ''}>"
        f"<span>{esc(n.ssid)}{' 🔒' if n.secure else ''}</span><span class=sig>{bars(n.signal)}</span></label>"
        for i, n in enumerate(setup.networks))
    nets = f"<div class=box>{rows}</div>" if rows else "<p>Мереж не знайдено. Впишіть назву нижче.</p>"
    msg = f"<p class=msg>{esc(setup.message)}</p>" if setup.message else ""
    return page(
        "<h1>Wi-Fi для Radio 345</h1><p>Pi не знайшла мережу. Оберіть мережу й введіть пароль.</p>"
        f"{msg}<form method=post action=/connect>{nets}"
        "<input type=text name=other placeholder='Інша чи прихована мережа' autocapitalize=off autocorrect=off>"
        "<input type=password name=password placeholder='Пароль Wi-Fi'>"
        "<button>Під'єднати</button></form>"
        "<p><a href='/?rescan=1'>Оновити список</a></p>"
        "<details><summary>Пароль точки Radio345-Setup</summary>"
        f"<p>Зараз точка {'з паролем' if setup.password else 'відкрита'}. Порожнє поле — відкрита.</p>"
        "<form method=post action=/ap-password>"
        "<input type=password name=ap_password placeholder='Новий пароль точки' autocomplete=new-password>"
        "<button>Зберегти</button></form></details>")


def waiting_page(ssid: str) -> bytes:
    return page(
        f"<h1>Під'єднуюся до «{html.escape(ssid)}»</h1>"
        "<p>Точка доступу Radio345-Setup зараз зникне. Якщо за хвилину вона з'явиться знову — "
        "під'єднатися не вдалося: зайдіть у неї ще раз, причину буде на сторінці.</p>"
        "<p>Якщо не з'явиться — Pi уже в мережі.</p>")


def make_handler(setup: WifiSetup):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):   # без адрес і паролів у журналі
            pass

        def send(self, code: int, body: bytes = b"", location: str = "") -> None:
            self.send_response(code)
            if location:
                self.send_header("Location", location)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            setup.last_request = setup.clock()
            url = urlsplit(self.path)
            host = (self.headers.get("Host") or "").split(":")[0]
            if url.path != "/" or host not in ("", AP_ADDR):   # перевірки captive portal телефонів
                return self.send(302, location=f"http://{AP_ADDR}/")
            if "rescan" in parse_qs(url.query) and not setup.connecting:
                with setup.lock:
                    setup.scan()
            self.send(200, form_page(setup))

        def do_POST(self):
            setup.last_request = setup.clock()
            path = urlsplit(self.path).path
            if path not in ("/connect", "/ap-password"):
                return self.send(302, location=f"http://{AP_ADDR}/")
            size = min(int(self.headers.get("Content-Length") or 0), 4096)
            form = parse_qs(self.rfile.read(size).decode("utf-8", "replace"), keep_blank_values=True)
            if path == "/ap-password":
                setup.message = setup.save_password((form.get("ap_password") or [""])[0])
                return self.send(200, form_page(setup))
            other = (form.get("other") or [""])[0].strip()
            ssid = other or (form.get("ssid") or [""])[0]
            password = (form.get("password") or [""])[0]
            hidden = bool(other) and other not in {n.ssid for n in setup.networks}
            error = setup.request_connect(ssid, password, hidden)
            if error:
                setup.message = error
                return self.send(200, form_page(setup))
            self.send(200, waiting_page(ssid))

    return Handler


def ensure_dns_redirect() -> None:
    """dnsmasq точки доступу відповідає на будь-яке ім'я адресою Pi — телефон сам відкриє сторінку."""
    text = f"# Radio 345: сторінка налаштування Wi-Fi\naddress=/#/{AP_ADDR}\n"
    try:
        if not DNSMASQ_CONF.exists() or DNSMASQ_CONF.read_text() != text:
            DNSMASQ_CONF.parent.mkdir(parents=True, exist_ok=True)
            DNSMASQ_CONF.write_text(text)
    except OSError as exc:
        LOG.warning("Не вдалося записати %s: %s", DNSMASQ_CONF, exc)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    setup = WifiSetup()
    LOG.info("Служба Wi-Fi запущена: точка %s %s", AP_SSID, "з паролем" if setup.password else "без пароля")
    ensure_dns_redirect()
    server: ThreadingHTTPServer | None = None
    while True:
        setup.step()
        if setup.ap_active and server is None:
            try:
                server = ThreadingHTTPServer((AP_ADDR, 80), make_handler(setup))
                threading.Thread(target=server.serve_forever, daemon=True).start()
            except OSError as exc:
                LOG.error("Сторінка налаштування не стартувала: %s", exc)
        elif not setup.ap_active and not setup.connecting and server is not None:
            server.shutdown()
            server.server_close()
            server = None
        time.sleep(TICK)


if __name__ == "__main__":
    main()
