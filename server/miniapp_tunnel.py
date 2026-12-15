"""Публічна HTTPS-адреса API для Mini App: Tailscale Funnel цього пристрою, окремий процес.

`tailscale funnel 8765` у передньому плані: процес живе — адреса відкрита, зупинився — закрита.
Адреса своя в кожного пристрою (https://<ім'я>.<мережа>.ts.net), бот передає її в посиланні Mini App,
тож два пристрої не змагаються за один домен. Окремого облікового запису й токена не треба.

Публічно — лише явно: на Pi служба radio345-tunnel стартує тільки з позначкою ENABLED (її ставить
кнопка майстра), на Mac — ``./r345 up --only api tunnel``. Стан (адреса, посилання на дозвіл Funnel
у мережі Tailscale) — у STATE для майстра панелі.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_PORT = 8765
TAILSCALE_CLI = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
APPROVE = re.compile(r"https://login\.tailscale\.com/\S+")
ENV = {**os.environ, "TAILSCALE_BE_CLI": "1"}   # застосунок macOS інакше пробує відкрити GUI


def node_dir(root=ROOT):
    from shared.paths import place
    return Path(place(root, ".local-node"))


def enabled_flag(root=ROOT):
    """Позначка «Mini App увімкнено» для служби radio345-tunnel (ExecCondition)."""
    return node_dir(root) / "miniapp-on"


def state_path(root=ROOT):
    return node_dir(root) / "funnel.json"


def cli():
    return shutil.which("tailscale") or (TAILSCALE_CLI if os.path.exists(TAILSCALE_CLI) else None)


def tailscale_json(*args, run=subprocess.run):
    executable = cli()
    if not executable:
        return {}
    try:
        out = run([executable, *args, "--json"], capture_output=True, text=True, timeout=5, env=ENV).stdout
        return json.loads(out or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def public_url(status=None):
    """https://<ім'я>.<мережа>.ts.net цього пристрою або None (Tailscale не під'єднано)."""
    status = tailscale_json("status") if status is None else status
    name = ((status or {}).get("Self") or {}).get("DNSName") or ""
    name = name.rstrip(".").lower()
    return f"https://{name}" if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name) else None


def funnel_open(url, serve=None):
    """Чи відкрита адреса в інтернет: `tailscale funnel status --json` → AllowFunnel["<ім'я>:443"]."""
    serve = tailscale_json("funnel", "status") if serve is None else serve
    host = (url or "").removeprefix("https://")
    # `tailscale funnel 8765` у передньому плані кладе налаштування в Foreground.<сесія>, `--bg` — нагору.
    configs = [serve or {}, *((serve or {}).get("Foreground") or {}).values()]
    return bool(host and any((c.get("AllowFunnel") or {}).get(f"{host}:443") for c in configs if isinstance(c, dict)))


def read_state(root=ROOT):
    try:
        return json.loads(state_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(root=ROOT, **state):
    path = state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({**state, "at": int(time.time())}, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def api_reachable(port=API_PORT):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.0) as response:
            return response.status == 200
    except urllib.error.HTTPError as exc:
        return exc.code in (401, 403)   # без initData — норма
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def run(executable, stop, say, *, root=ROOT, reachable=api_reachable, url_fn=public_url, open_fn=funnel_open,
        sleep=None):
    """Код завершення: 0 — штатна зупинка, інше — перезапуск із паузою."""
    wait = sleep or stop.wait
    reported = False
    while not reachable():
        if not reported:
            say("Чекаю API на 127.0.0.1:8765")
            write_state(root, phase="api")
            reported = True
        if wait(1.0) or stop.is_set():
            write_state(root, phase="off")
            return 0
    url = url_fn()
    if not url:
        say("Tailscale не під'єднано: публічної адреси немає")
        write_state(root, phase="tailscale")
        return 1
    process = subprocess.Popen([executable, "funnel", str(API_PORT)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", env=ENV)
    approve = []

    def pump():
        for line in process.stdout:
            found = APPROVE.search(line)
            if found and not approve:
                approve.append(found.group(0))
                say("Funnel не дозволено в мережі Tailscale: відкрийте посилання з майстра панелі")
                write_state(root, phase="approve", url=url, approve=found.group(0))
            elif line.strip() and not found:
                say("tailscale: " + line.strip()[:300])

    pumping = threading.Thread(target=pump, daemon=True)
    pumping.start()
    try:
        opened = False
        while not stop.is_set():
            if process.poll() is not None:
                pumping.join(2)
                say(f"tailscale funnel завершився (код {process.returncode})")
                write_state(root, phase="failed", url=url)
                return 1
            if not opened and open_fn(url):
                opened = True
                say(f"Публічна адреса API: {url}")
                write_state(root, phase="open", url=url)
            wait(1.0)
        return 0
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(5)
        if stop.is_set():
            write_state(root, phase="off")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    executable = cli()
    if not executable:
        raise SystemExit("Не знайдено tailscale")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *a: stop.set())
    raise SystemExit(run(executable, stop, lambda text: print(text, flush=True)))


if __name__ == "__main__":
    sys.exit(main())
