import subprocess
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from server import wifi_setup as ws


class FakeNm:
    """Синтетичний nmcli: стан мережі й результат під'єднання задає тест."""

    def __init__(self, online=False, connect_ok=True, clients=False):
        self.online, self.connect_ok, self.clients = online, connect_ok, clients
        self.calls: list[list[str]] = []
        self.uuids = {"u-old"}

    def __call__(self, args, timeout=30):
        self.calls.append(args)
        out, code = "", 0
        if args[:2] == ["nmcli", "-t"] and "device" in args and "TYPE,STATE,CONNECTION" in args:
            out = "wifi:connected:HomeNet\n" if self.online else "wifi:disconnected:\nethernet:unavailable:\n"
        elif "list" in args:
            out = "TestNet:70:WPA2\nOpen\\:Cafe:40:\nTestNet:30:WPA2\n" + ws.AP_SSID + ":99:WPA2\n"
        elif args[:2] == ["iw", "dev"]:
            out = "Station 00:00:00:00:00:01\n" if self.clients else ""
        elif "UUID" in args:
            out = "\n".join(sorted(self.uuids))
        elif args[:3] == ["nmcli", "connection", "add"] and ws.AP_NAME not in args:
            self.uuids.add("u-new")
        elif args[-4:-2] == ["uuid", "u-new"] and "up" in args:
            if self.connect_ok:
                self.online = True
            else:
                code = 4
                out = "Error: Secrets were required, but not provided."
        return subprocess.CompletedProcess(args, code, out, "")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(nm, tmp_path, password="synthetic-pass"):
    clock = Clock()
    file = tmp_path / "ap-password"
    if password:
        file.write_text(password + "\n")
    return ws.WifiSetup(file, run=nm, clock=clock, sleep=lambda s: None), clock


def test_terse_parsing_and_scan_order():
    assert ws.split_terse(r"a\:b:c\\d:") == ["a:b", "c\\d", ""]
    nets = ws.parse_scan("TestNet:70:WPA2\nOpen\\:Cafe:40:\nTestNet:30:WPA2\n:50:WPA2\n" + ws.AP_SSID + ":99:\n")
    assert nets == [ws.Network("TestNet", 70, "WPA2"), ws.Network("Open:Cafe", 40, "")]
    assert nets[0].secure and not nets[1].secure


def test_key_mgmt():
    assert ws.key_mgmt("WPA2") == "wpa-psk" and ws.key_mgmt("WPA2 WPA3") == "wpa-psk"
    assert ws.key_mgmt("WPA3") == "sae" and ws.key_mgmt("") == "wpa-psk"


def test_online_ignores_own_hotspot():
    assert ws.is_online("ethernet:connected:Wired\n")
    assert not ws.is_online(f"wifi:connected:{ws.AP_NAME}\n")
    assert not ws.is_online("wifi:disconnected:\nloopback:connected (externally):lo\n")


def test_validate():
    assert ws.validate("", "") and ws.validate("x" * 33, "") and ws.validate("TestNet", "short")
    assert ws.validate("TestNet", "") is None and ws.validate("TestNet", "12345678") is None


def test_hotspot_only_after_grace_and_not_when_online(tmp_path):
    nm = FakeNm(online=True)
    setup, clock = make(nm, tmp_path)
    clock.t += ws.BOOT_GRACE + 1
    setup.step()
    assert not setup.ap_active

    nm.online = False
    setup.step()                       # обрив щойно: ще чекаємо
    assert not setup.ap_active
    clock.t += ws.OFFLINE_GRACE + 1
    setup.step()
    assert setup.ap_active
    add = next(c for c in nm.calls if c[:3] == ["nmcli", "connection", "add"])
    assert "wpa-psk" in add and "synthetic-pass" in add
    assert setup.networks[0].ssid == "TestNet"


def test_open_hotspot_without_password(tmp_path):
    nm = FakeNm()
    setup, clock = make(nm, tmp_path, password="")
    clock.t += ws.BOOT_GRACE + 1
    setup.step()
    add = next(c for c in nm.calls if c[:3] == ["nmcli", "connection", "add"])
    assert setup.ap_active and "wpa-psk" not in add


def test_idle_hotspot_retries_known_networks_then_returns(tmp_path):
    nm = FakeNm()
    setup, clock = make(nm, tmp_path)
    clock.t += ws.BOOT_GRACE + 1
    setup.step()
    clock.t += ws.AP_IDLE_RETRY + 1
    nm.clients = True
    setup.step()
    assert setup.ap_active, "з клієнтом точка лишається"
    nm.clients = False
    setup.step()
    assert not setup.ap_active
    clock.t += ws.KNOWN_RETRY - 1
    setup.step()
    assert not setup.ap_active
    clock.t += 2
    setup.step()
    assert setup.ap_active


def test_connect_success_and_failure_cleanup(tmp_path):
    nm = FakeNm()
    setup, _ = make(nm, tmp_path)
    setup.networks = [ws.Network("TestNet", 70, "WPA3")]
    assert setup.connect("TestNet", "12345678", hidden=False)
    add = next(c for c in nm.calls if c[:3] == ["nmcli", "connection", "add"] and ws.AP_NAME not in c)
    assert add[add.index("ssid") + 1] == "TestNet" and "802-11-wireless.hidden" not in add
    assert add[add.index("wifi-sec.key-mgmt") + 1] == "sae"

    nm = FakeNm(connect_ok=False)
    setup, _ = make(nm, tmp_path)
    assert not setup.connect("TestNet", "wrongpass", hidden=True)
    assert ["nmcli", "connection", "delete", "uuid", "u-new"] in nm.calls
    assert ["nmcli", "connection", "delete", "uuid", "u-old"] not in nm.calls
    assert setup.ap_active and "TestNet" in setup.message
    add = next(c for c in nm.calls if c[:3] == ["nmcli", "connection", "add"] and ws.AP_NAME not in c)
    assert "802-11-wireless.hidden" in add and add[add.index("wifi-sec.key-mgmt") + 1] == "wpa-psk"


def test_open_network_has_no_security():
    nm = FakeNm()
    setup = ws.WifiSetup(run=nm, sleep=lambda s: None)
    assert setup.connect("Open:Cafe", "", hidden=False)
    add = next(c for c in nm.calls if c[:3] == ["nmcli", "connection", "add"] and ws.AP_NAME not in c)
    assert not any(a.startswith("wifi-sec") for a in add)


def test_portal_redirects_and_form(tmp_path):
    nm = FakeNm()
    setup, _ = make(nm, tmp_path)
    setup.networks = [ws.Network("Test<Net>", 80, "WPA2")]
    started = []
    setup.request_connect = lambda ssid, pw, hidden: started.append((ssid, pw, hidden))
    server = ThreadingHTTPServer(("127.0.0.1", 0), ws.make_handler(setup))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        def call(method, path, body=None, host=ws.AP_ADDR):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            headers = {"Host": host}
            if body is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(method, path, body, headers)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Location"), resp.read().decode()

        status, location, _ = call("GET", "/hotspot-detect.html", host="captive.apple.com")
        assert status == 302 and location == f"http://{ws.AP_ADDR}/"
        assert call("GET", "/generate_204")[0] == 302
        status, _, body = call("GET", "/")
        assert status == 200 and "Test&lt;Net&gt;" in body and "<Net>" not in body

        status, _, body = call("POST", "/connect", "ssid=Test%3CNet%3E&password=12345678&other=")
        assert status == 200 and started[-1] == ("Test<Net>", "12345678", False)
        call("POST", "/connect", "ssid=Test%3CNet%3E&password=&other=HiddenNet")
        assert started[-1] == ("HiddenNet", "", True)
        status, _, body = call("POST", "/ap-password", "ap_password=synthetic-pass")
        assert status == 200 and setup.password == "synthetic-pass" and "з паролем" in body
    finally:
        server.shutdown()
        server.server_close()


def test_save_password(tmp_path):
    setup, _ = make(FakeNm(), tmp_path, password="")
    assert "8" in setup.save_password("short") and setup.password == ""
    setup.save_password("synthetic-pass")
    assert setup.password == "synthetic-pass"
    assert (tmp_path / "ap-password").stat().st_mode & 0o777 == 0o600
    setup.save_password("")
    assert setup.password == "" and not (tmp_path / "ap-password").exists()


def test_nmcli_error_skips_hint_and_explains():
    text = "Error: Connection activation failed: Secrets were required, but not provided.\nHint: use 'journalctl -xe'\n"
    reason = ws.nmcli_error(text)
    assert reason.startswith("Error:") and "пароль" in ws.explain(reason)
    assert "не знайдено" in ws.explain(ws.nmcli_error("Error: No network with SSID 'TestNet' found."))
    assert ws.nmcli_error("") == "немає відповіді"
