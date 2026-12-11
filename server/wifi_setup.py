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
import socket
import subprocess
import sys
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
    security: str = ""                # SECURITY з nmcli, напр. "WPA2", "WPA2 WPA3", "WPA3"

    @property
    def secure(self) -> bool:
        return self.security not in ("", "--")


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
        net = Network(parts[0], signal, parts[2])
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


def nmcli_error(text: str) -> str:
    """Рядок «Error: …» з відповіді nmcli; підказки «Hint: …» пропускаються."""
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("Hint:")]
    return next((l for l in lines if l.startswith("Error:")), lines[-1] if lines else "немає відповіді")


def explain(reason: str) -> str:
    low = reason.lower()
    if "secrets were required" in low or "802-1x supplicant" in low or "psk" in low and "invalid" in low:
        return "схоже, невірний пароль."
    if "no network with ssid" in low or "not found" in low:
        return "мережу не знайдено — Pi далеко від роутера чи назва з помилкою."
    if "timeout" in low or "timed out" in low:
        return "роутер не відповів вчасно — спробуйте ще раз ближче до нього."
    return "перевірте пароль і відстань до роутера."


class QuietServer(ThreadingHTTPServer):
    """Телефон часто рве з'єднання (перевірки captive portal, зникнення точки): без трасування в журналі."""

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def key_mgmt(security: str) -> str:
    """Лише WPA3 → sae; WPA2, змішаний режим чи невідомо (прихована мережа) → wpa-psk."""
    words = security.split()
    return "sae" if "WPA3" in words and not {"WPA1", "WPA2"} & set(words) else "wpa-psk"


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

    def uuids(self) -> set[str]:
        return set(self.run(["nmcli", "-t", "-f", "UUID", "connection", "show"]).stdout.split())

    def connect(self, ssid: str, password: str, hidden: bool) -> bool:
        """Гасить точку, пробує мережу; при невдачі прибирає новий профіль і піднімає точку знову.

        Профіль створюється явно з типом захисту зі скану: `nmcli device wifi connect`
        без мережі у свіжому скані лишає профіль без key-mgmt (перевірено на Pi 10.12).
        """
        before = self.uuids()
        self.stop_ap()
        self.run(["nmcli", "device", "wifi", "rescan", "ifname", IFACE])
        self.sleep(5)
        add = ["nmcli", "connection", "add", "type", "wifi", "ifname", IFACE, "con-name", ssid, "ssid", ssid]
        if hidden:
            add += ["802-11-wireless.hidden", "yes"]
        if password:
            add += ["wifi-sec.key-mgmt", key_mgmt(self.security_of(ssid)), "wifi-sec.psk", password]
        result = self.run(add)
        new = self.uuids() - before
        if result.returncode == 0 and new:
            result = self.run(["nmcli", "--wait", str(CONNECT_WAIT), "connection", "up", "uuid", sorted(new)[0],
                               "ifname", IFACE], timeout=CONNECT_WAIT + 15)
        if result.returncode == 0 and self.online():
            LOG.info("Під'єднано до Wi-Fi «%s»", ssid)
            self.message = f"Під'єднано до «{ssid}»."
            self.offline_since = None
            return True
        for uuid in self.uuids() - before:
            self.run(["nmcli", "connection", "delete", "uuid", uuid])
        reason = nmcli_error(result.stderr + "\n" + result.stdout)
        LOG.warning("Не вдалося під'єднатися до «%s»: %s", ssid, reason)
        self.message = f"Не вдалося під'єднатися до «{ssid}»: {explain(reason)}"
        self.start_ap()
        return False

    def security_of(self, ssid: str) -> str:
        return next((n.security for n in self.networks if n.ssid == ssid), "")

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


STYLE = """:root{--bg:#0b111a;--surface:#121c29;--surface2:#192737;--border:#273544;--text:#f4f7fb;--muted:#91a0b1;
--lime:#b8ef86;--warn:#f0c46c;--tint:linear-gradient(160deg,rgba(184,239,134,.15),rgba(184,239,134,.04) 70%)}
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(120% 60% at 50% -10%,#16263a,var(--bg) 60%);
color:var(--text);font:16px/1.45 -apple-system,system-ui,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:440px;margin:0 auto;padding:28px 18px 40px}
header{display:flex;align-items:center;gap:12px;margin-bottom:18px}
.mark{width:44px;height:44px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:14px;color:var(--bg);
background:var(--lime);box-shadow:0 0 18px rgba(184,239,134,.35)}
h1{font-size:20px;margin:0;line-height:1.2}.sub{color:var(--muted);font-size:14px}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--muted);border:1px solid var(--border);
border-radius:99px;padding:3px 10px;margin-bottom:16px}.pill i{width:7px;height:7px;border-radius:50%;background:var(--warn)}
.msg{border:1px solid rgba(240,196,108,.45);background:rgba(240,196,108,.08);border-radius:12px;padding:10px 12px;margin-bottom:14px;font-size:14px}
.msg.ok{border-color:rgba(184,239,134,.45);background:var(--tint)}
.label{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:0 2px 6px;display:flex;justify-content:space-between}
.label a{color:var(--lime);text-decoration:none;text-transform:none;letter-spacing:0;font-size:13px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:14px;overflow:hidden}
.net{display:flex;align-items:center;gap:12px;padding:13px 14px;border-top:1px solid var(--border);cursor:pointer;
border-left:3px solid transparent;transition:background .15s}
.net:first-child{border-top:0}.net input{position:absolute;opacity:0;pointer-events:none}
.net:has(input:checked){background:var(--tint);border-left-color:var(--lime)}
.net:has(input:focus-visible){outline:2px solid var(--lime);outline-offset:-2px}
.name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.lock{color:var(--muted);font-size:12px}
.sig{display:inline-flex;align-items:flex-end;gap:2px;height:14px}.sig b{width:4px;border-radius:1px;background:var(--border)}
.sig b:nth-child(1){height:5px}.sig b:nth-child(2){height:8px}.sig b:nth-child(3){height:11px}.sig b:nth-child(4){height:14px}
.s1 b:nth-child(-n+1),.s2 b:nth-child(-n+2),.s3 b:nth-child(-n+3),.s4 b{background:var(--lime)}
.empty{padding:16px 14px;color:var(--muted);font-size:14px}
.fields{margin-top:14px;display:grid;gap:10px}
input[type=text],input[type=password]{width:100%;font:inherit;color:var(--text);background:var(--surface2);border:1px solid var(--border);
border-radius:12px;padding:12px 14px;outline:none}input::placeholder{color:#6c7e8e}
input[type=text]:focus,input[type=password]:focus{border-color:var(--lime)}
.pw{position:relative}.pw input{padding-right:84px}
.pw button{position:absolute;right:6px;top:6px;bottom:6px;width:auto;margin:0;padding:0 10px;background:none;color:var(--muted);
font-size:13px;border:0;box-shadow:none}
button{width:100%;margin-top:4px;font:inherit;font-weight:700;padding:14px;border:0;border-radius:12px;cursor:pointer;
background:var(--lime);color:var(--bg);box-shadow:0 0 14px rgba(184,239,134,.22)}
details{margin-top:22px;border:1px dashed var(--border);border-radius:12px;padding:0 14px}
summary{cursor:pointer;padding:12px 0;color:var(--muted);font-size:14px;list-style:none}summary::-webkit-details-marker{display:none}
summary:before{content:'›';display:inline-block;margin-right:8px;transition:transform .15s}details[open] summary:before{transform:rotate(90deg)}
details p{margin:0 0 10px;font-size:13px;color:var(--muted)}details form{padding-bottom:14px;display:grid;gap:10px}
details button{background:var(--surface2);color:var(--text);border:1px solid var(--border);box-shadow:none}
.wait{text-align:center;padding-top:40px}.ring{width:64px;height:64px;margin:0 auto 22px;border-radius:50%;
border:3px solid var(--border);border-top-color:var(--lime);animation:spin 1s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.steps{text-align:left;margin-top:24px;display:grid;gap:10px}
.step{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:12px 14px;font-size:14px;color:var(--muted)}
.step b{color:var(--text)}"""


def page(body: str) -> bytes:
    return ("<!doctype html><html lang=uk><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'><meta name=color-scheme content=dark>"
            f"<title>Radio 345 — Wi-Fi</title><style>{STYLE}</style><main>{body}</main></html>").encode()


def level(signal: int) -> int:
    return max(1, min(4, signal // 25 + 1))


def header(subtitle: str) -> str:
    return (f"<header><div class=mark>345</div><div><h1>Radio 345</h1><div class=sub>{subtitle}</div></div></header>")


SHOW_PASSWORD = ("<script>document.querySelectorAll('.pw button').forEach(b=>b.onclick=()=>{"
                 "const i=b.previousElementSibling;i.type=i.type=='password'?'text':'password';"
                 "b.textContent=i.type=='password'?'показати':'сховати'})</script>")


def password_field(name: str, placeholder: str, auto: str) -> str:
    return (f"<div class=pw><input type=password name={name} placeholder='{placeholder}' autocomplete={auto}>"
            "<button type=button>показати</button></div>")


def form_page(setup) -> bytes:
    esc = html.escape
    rows = "".join(
        f"<label class=net><input type=radio name=ssid value='{esc(n.ssid, True)}'{' checked' if i == 0 else ''}>"
        f"<span class=name>{esc(n.ssid)}</span>{'<span class=lock>🔒</span>' if n.secure else ''}"
        f"<span class='sig s{level(n.signal)}'><b></b><b></b><b></b><b></b></span></label>"
        for i, n in enumerate(setup.networks))
    nets = rows or "<div class=empty>Мереж не знайдено — впишіть назву нижче.</div>"
    ok = setup.message.startswith(("Пароль точки збережено", "Точка доступу буде", "Під'єднано"))
    msg = f"<div class='msg{' ok' if ok else ''}'>{esc(setup.message)}</div>" if setup.message else ""
    ap = "з паролем" if setup.password else "відкрита"
    return page(
        header("Налаштування Wi-Fi") +
        f"<div class=pill><i></i>Pi без мережі · точка {ap}</div>{msg}"
        "<form method=post action=/connect>"
        "<div class=label>Мережі поруч<a href='/?rescan=1'>↻ Оновити</a></div>"
        f"<div class=card>{nets}</div><div class=fields>"
        "<input type=text name=other placeholder='Інша чи прихована мережа' autocapitalize=off autocorrect=off>"
        + password_field("password", "Пароль Wi-Fi", "current-password") +
        "<button>Під'єднати</button></div></form>"
        "<details><summary>Пароль точки Radio345-Setup</summary>"
        f"<p>Зараз точка {ap}. Новий пароль діє з наступного ввімкнення точки; порожнє поле — відкрита.</p>"
        "<form method=post action=/ap-password>"
        + password_field("ap_password", "Новий пароль точки", "new-password") +
        "<button>Зберегти</button></form></details>" + SHOW_PASSWORD)


def waiting_page(ssid: str) -> bytes:
    return page(
        header("Налаштування Wi-Fi") +
        f"<div class=wait><div class=ring></div><h1>Під'єднуюся до «{html.escape(ssid)}»</h1>"
        "<div class=sub>Точка Radio345-Setup зараз зникне</div></div>"
        "<div class=steps>"
        "<div class=step><b>Точка не з'явилася знову</b> — Pi уже в мережі: поверніть телефон на свій Wi-Fi "
        f"і відкрийте <b>http://{html.escape(socket.gethostname())}.local:8766</b> — там наступний крок майстра.</div>"
        "<div class=step><b>З'явилася за хвилину</b> — під'єднатися не вдалося: зайдіть у неї ще раз, причина буде вгорі сторінки.</div>"
        "</div>")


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
                server = QuietServer((AP_ADDR, 80), make_handler(setup))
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
