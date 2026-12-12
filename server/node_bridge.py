"""Бік бази: панельні пауза, прослуховування й налаштування → control.json; стан вузла → монітор приймача."""
import logging
import sqlite3
import threading
import time
import uuid

from server.node_control import NODE_KEYS, STATES, VAD_KEYS, read_json, write_json
from shared.receiver_control import ensure_table
from server.receiver_status import init_receiver_db, record_heartbeat
from shared.diagnostics import runtime
from shared.sqlite_connection import get_db

FRESH_S = 10.0


class NodeBridge:
    def __init__(self, db_path, folder, config, log=None, clock=time.time):
        self.db_path, self.folder, self.config, self.clock = db_path, folder, config, clock
        self.log = log or logging.getLogger("radio")
        self.instance, self._last, self._settings_at, self._settings = uuid.uuid4().hex, None, float("-inf"), {}
        self._heartbeat_at = 0.0

    def _read(self):
        with get_db(self.db_path) as db:
            ensure_table(db)
            pause = db.execute("SELECT pause_until FROM receiver_control WHERE id=1").fetchone()
        return {"pause_until": float(pause[0]) if pause else 0.0}

    def _startup(self):
        from server.management.settings import read_settings
        vad = read_settings(self.db_path)["values"]
        from shared.runtime_settings import read_runtime_settings
        values = read_runtime_settings(self.db_path)["values"]
        return {**{k: vad[k] for k in VAD_KEYS}, "LIVE_MIN_RMS": values["LIVE_MIN_RMS"],
                **{k: values[k] for k in NODE_KEYS}}

    def step(self):
        now = time.monotonic()
        if now - self._settings_at >= 5:
            self._settings, self._settings_at = self._startup(), now
        data = {**self._read(), **self._settings}
        if data != self._last:
            write_json(self.folder / "control.json", data)
            self._last = data
        state = read_json(self.folder / "state.json") or {}
        at = state.get("at")
        if (state.get("state") in STATES and type(at) in (int, float) and at != self._heartbeat_at
                and -5 <= self.clock() - at <= FRESH_S):
            dropped = state.get("dropped")
            for key in ("frames", "segments"):   # лічильники ефіру — в діагностику панелі
                value = dropped.get(key) if isinstance(dropped, dict) else None
                if type(value) in (int, float):
                    runtime.gauge(f"audio.{key}_dropped", value)
            record_heartbeat(self.db_path, self.instance, now=at, state=state["state"])
            self._heartbeat_at = at

    def run(self, stop, interval=0.5):
        failing = False
        while not stop.wait(interval):
            try:
                self.step()
                failing = False
            except (sqlite3.Error, OSError, ValueError, KeyError):
                if not failing:
                    self.log.exception("Керування вузлом тимчасово недоступне; повторюю")
                failing = True

    def start(self, stop):
        init_receiver_db(self.db_path)
        thread = threading.Thread(target=self.run, args=(stop,), name="node-bridge", daemon=True)
        thread.start()
        return thread


def push_settings(db_path, folder, config):
    """Одразу після збереження звуку в панелі: control.json уже з новими значеннями,
    щоб перезапуск ефіру, натиснутий услід, їх підхопив (міст оновлює раз на 5 с)."""
    bridge = NodeBridge(db_path, folder, config)
    data = {**(read_json(folder / "control.json") or {}), **bridge._startup()}
    write_json(folder / "control.json", data)
