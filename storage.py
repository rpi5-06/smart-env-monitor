"""SQLite 本地資料儲存：每筆量測 + 事件紀錄。網路斷線時資料也不會遺失。"""
import os
import sqlite3
import threading
from datetime import datetime


class Storage:
    def __init__(self, db_path):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.db_path = db_path
        self._lock = threading.Lock()
        self.con = sqlite3.connect(db_path, check_same_thread=False)
        self.con.executescript("""
        CREATE TABLE IF NOT EXISTS readings (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_iso    TEXT NOT NULL,
            ts_epoch  REAL NOT NULL,
            temp      REAL,
            humi      REAL,
            heat_idx  REAL,
            alarm     INTEGER,
            reason    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts_epoch);

        CREATE TABLE IF NOT EXISTS events (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_iso    TEXT NOT NULL,
            ts_epoch  REAL NOT NULL,
            type      TEXT NOT NULL,     -- ALARM_ON / ALARM_OFF / MUTE / SENSOR_FAULT / CMD / LINE / START / STOP
            detail    TEXT,
            value     REAL               -- 例如 LINE 推播耗時、指令延遲 (秒)
        );
        CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_epoch);
        """)
        self.con.commit()

    @staticmethod
    def _now(ts):
        return datetime.fromtimestamp(ts).isoformat(timespec="seconds")

    def add_reading(self, ts, temp, humi, heat_idx, alarm, reason=""):
        with self._lock:
            self.con.execute(
                "INSERT INTO readings (ts_iso, ts_epoch, temp, humi, heat_idx, alarm, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (self._now(ts), ts, temp, humi, heat_idx, int(alarm), reason))
            self.con.commit()

    def add_event(self, ts, type_, detail="", value=None):
        with self._lock:
            self.con.execute(
                "INSERT INTO events (ts_iso, ts_epoch, type, detail, value) VALUES (?, ?, ?, ?, ?)",
                (self._now(ts), ts, type_, detail, value))
            self.con.commit()

    def latest(self):
        with self._lock:
            return self.con.execute(
                "SELECT ts_iso, temp, humi, heat_idx, alarm, reason FROM readings "
                "ORDER BY id DESC LIMIT 1").fetchone()

    def stats_since(self, since_epoch):
        with self._lock:
            return self.con.execute(
                "SELECT COUNT(*), MIN(temp), MAX(temp), AVG(temp), MIN(humi), MAX(humi), AVG(humi) "
                "FROM readings WHERE ts_epoch >= ?", (since_epoch,)).fetchone()
