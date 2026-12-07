# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("LEATHERTAN_DATA") or "/data")
DB_PATH = DATA / "leathertan.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_hide(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hide_lot TEXT NOT NULL,
  species TEXT NOT NULL,
  wet_kg REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS lime_unhair(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lime_no TEXT NOT NULL,
  hide_lot TEXT NOT NULL,
  lime_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS pickle_bath(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pickle_no TEXT NOT NULL,
  hide_lot TEXT NOT NULL,
  ph REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS tan_drum(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drum_no TEXT NOT NULL,
  hide_lot TEXT NOT NULL,
  chrome_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS neutral_retan(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  neut_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  retan_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS dye_fatliquor(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dye_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  fat_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS dry_set(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dry_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  moisture_pct REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS tan_cert(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cert_no TEXT NOT NULL,
  drum_no TEXT NOT NULL,
  grade REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- LT04 槽位占用针：每个浸酸槽(slot_key=pickle_no)唯一一针，抢登仲裁/占灯投影
CREATE TABLE IF NOT EXISTS slot_pin(
  slot_key TEXT PRIMARY KEY,
  pickle_id INTEGER,
  pickle_no TEXT,
  state TEXT NOT NULL DEFAULT 'occupied',
  holder TEXT,
  updated_at TEXT
);
-- LT04 拒因流水：拒因码回写浸酸详情卡的留痕
CREATE TABLE IF NOT EXISTS refuse_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slot_key TEXT NOT NULL,
  pickle_id INTEGER,
  refuse_code TEXT NOT NULL,
  reason TEXT,
  actor TEXT,
  context TEXT,
  created_at TEXT
);
-- LT04 转鼓候场心愿切流队列（乙形态）：未收口抢鼓心愿沉此，绝不写 tan_drum
CREATE TABLE IF NOT EXISTS drum_wait_wish(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  wish_no TEXT UNIQUE NOT NULL,
  seq INTEGER NOT NULL DEFAULT 0,
  slot_key TEXT NOT NULL,
  pickle_id INTEGER,
  pickle_no TEXT,
  hide_lot TEXT,
  lineage_key TEXT,
  drum_no_requested TEXT,
  chrome_pct REAL,
  actor TEXT,
  status TEXT NOT NULL DEFAULT '候场',
  refuse_code TEXT,
  shadow_id INTEGER,
  created_at TEXT,
  updated_at TEXT
);
-- LT04 影子草稿鼓凭证（乙形态）：独立分层；收口后 layer=history 进只读历史层
CREATE TABLE IF NOT EXISTS drum_shadow(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shadow_no TEXT UNIQUE NOT NULL,
  draft_drum_no TEXT NOT NULL,
  wish_id INTEGER,
  slot_key TEXT NOT NULL,
  pickle_no TEXT,
  hide_lot TEXT,
  lineage_key TEXT,
  chrome_pct REAL,
  actor TEXT,
  layer TEXT NOT NULL DEFAULT 'shadow',
  status TEXT NOT NULL DEFAULT '影子草稿',
  promoted_drum_id INTEGER,
  created_at TEXT,
  archived_at TEXT
);
"""

# LT04：pickle_bath 详情卡上的收口戳与拒因码列（旧库平滑迁移）
_PICKLE_EXTRA_COLUMNS = {
    "close_stamp": "TEXT",
    "closed_at": "TEXT",
    "last_refuse_code": "TEXT",
    "last_refuse_at": "TEXT",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(pickle_bath)").fetchall()}
        for name, coltype in _PICKLE_EXTRA_COLUMNS.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE pickle_bath ADD COLUMN {name} {coltype}")
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
