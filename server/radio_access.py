"""Приватний Unix-сокет між радіовузлом і службою, що володіє SQLite."""

import json
import os
import re
import socketserver
import sqlite3
import stat
import threading
from contextlib import contextmanager

from shared.android_enrollment import active_nodes, bind, configuration
from shared.radio_access import TOKEN
from shared.user_store import read_tailscale_listener_overrides
from shared.user_radio_permissions import rights_snapshot


def _handle(db_path, request):
    op = request.get("op")
    if op == "snapshot":
        overrides = read_tailscale_listener_overrides(db_path)
        for tid, rule in rights_snapshot(db_path)["users"].items():
            if not rule["listen"]:
                overrides[tid] = False
        return overrides, sorted(active_nodes(db_path))
    if op == "rights":
        return rights_snapshot(db_path)
    if op == "bind" and configuration(db_path) is not None:
        token, node = request.get("token"), request.get("node")
        if (isinstance(token, str) and TOKEN.fullmatch(token)
                and isinstance(node, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", node)):
            return bind(db_path, token, node)
    return False


@contextmanager
def serve(path, db_path):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(1)
            try:
                line = self.rfile.readline(1024)
                if not line.endswith(b"\n"):
                    return
                request = json.loads(line)
                if not isinstance(request, dict):
                    return
                result = _handle(db_path, request)
                self.wfile.write(json.dumps({"result": result}).encode() + b"\n")
            except (OSError, ValueError, sqlite3.Error):
                return

    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    path.parent.mkdir(mode=0o700, exist_ok=True)
    directory = path.parent.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or directory.st_mode & 0o077:
        raise OSError("Каталог сокета дозволів радіоефіру має бути приватним")
    # Служба розпізнавання тримає спільний замок власника до закриття сокета.
    try:
        stale = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISSOCK(stale.st_mode) or stale.st_uid != os.getuid():
            raise OSError("Шлях сокета дозволів радіоефіру зайнятий")
        path.unlink()

    with Server(str(path), Handler) as server:
        try:
            path.chmod(0o600)
            worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                                      name="radio-access", daemon=True)
            worker.start()
            try:
                yield
            finally:
                server.shutdown()
                worker.join()
        finally:
            path.unlink(missing_ok=True)
