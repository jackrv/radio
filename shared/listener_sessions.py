"""Активні аудіоз'єднання: один пристрій на адресу, без SQLite й історії."""
import threading
import time
import uuid


class ListenerSessions:
    def __init__(self, clock=time.monotonic, wall=time.time):
        self.clock, self.wall = clock, wall
        self.lock = threading.Lock()
        self.sessions = {}
        self.devices = {}

    def add(self, address, channel):
        token = uuid.uuid4().hex
        with self.lock:
            self.sessions[token] = (address, channel, self.clock(), self.wall())
            self.devices.setdefault(address, (self.clock(), self.wall()))
        return token

    def drop(self, token):
        with self.lock:
            item = self.sessions.pop(token, None)
            if item and not any(s[0] == item[0] for s in self.sessions.values()):
                self.devices.pop(item[0], None)

    def snapshot(self):
        with self.lock:
            groups = {}
            for address, channel, started, at in self.sessions.values():
                started, at = self.devices[address]
                row = groups.setdefault(address, {"address": address, "started_at": at,
                    "duration_s": 0, "connections": 0, "channels": set()})
                row["started_at"] = min(row["started_at"], at)
                row["duration_s"] = max(row["duration_s"], max(0, self.clock() - started))
                row["connections"] += 1
                row["channels"].add(channel)
            return [{**row, "duration_s": int(row["duration_s"]), "channels": sorted(row["channels"])}
                    for row in groups.values()]
