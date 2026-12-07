# -*- coding: utf-8 -*-
"""LT04 收口门闩 · 三服务共享内核（浸酸编排 / 转鼓登记 / 中和标尺）。

工程形态（本题择定）：**甲为写口硬门闩，乙为候场切流读模型**，两层严格分离。

- 甲（权威写口）：未收口浸酸槽上的转鼓登记在 ``drums_svc.create_item`` 整段挡回，
  拒绝与“拒因码回写浸酸详情卡 + 占用针 + 候场心愿 + 影子凭证”在同一个
  ``BEGIN IMMEDIATE`` 事务内落库；``tan_drum`` 主表零增鼓档。并发抢槽由
  SQLite 立即写锁 + ``slot_pin`` 每槽唯一针串行仲裁。
- 乙（候场/侧栏投影）：被挡的抢鼓心愿进 ``drum_wait_wish`` 队列并物化
  ``drum_shadow`` 影子草稿凭证（号段 ``SD-*``，绝不进 ``tan_drum``）；
  浸酸收口后影子转 ``layer='history' / 历史只读``，中和/染色只允许改绑
  “已收口槽位血缘集合（hide_lot 血缘 + close_stamp）”内的**正式**鼓引用。
  任何读模型都不得把 wish/shadow 引用与 formal tan_drum 引用混在同一列表。

三红分服务救绿：酸槽占灯在 pickles_svc，转鼓候场在 drums_svc，
中和渗透标尺在 neuts_svc；跨表对账在 tan_gate。
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from typing import Any

import db
from db import now_iso

# ---- 拒因码 / 问题码（测试与前端按此契约断言） ----
REFUSE_UNCLOSED = "LT04-PICKLE-UNCLOSED"          # 浸酸批次未收口，禁止占转鼓写口
REFUSE_SLOT_CONTENDED = "LT04-SLOT-CONTENDED"     # 同一占槽争用仲裁（预留）
ISSUE_UNCLOSED_FORMAL_DRUM = "LT04-UNCLOSED-FORMAL-DRUM"  # 未收口槽竟有正式鼓（偷登漏网）
ISSUE_NO_CLOSE_STAMP = "LT04-CLOSED-WITHOUT-STAMP"        # 标记收口却无收口戳

CLOSE_PREFIX = "LT04-CLOSE"
CLOSED_STATUSES = ("已收口", "已封", "已完成", "已签发")

WISH_ACTIVE = "候场"
WISH_CLOSED = "已收口"
SHADOW_DRAFT = "影子草稿"
SHADOW_HISTORY = "历史只读"
LAYER_SHADOW = "shadow"
LAYER_HISTORY = "history"

REFUSE_REASON_UNCLOSED = "未收口的浸酸批次禁止占用转鼓写口（酸槽结案灯仍红）"


class GateRefused(ValueError):
    """门闩拒绝。code 为结构化拒因码；detail 为回写/投影上下文。

    继承 ValueError：http_core 通用 POST 分支至少按 400 处理；
    LT04 专用路由按 409 + refuse_code 返回。
    """

    def __init__(self, code: str, message: str, detail: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.detail = detail or {}


def is_closed_pickle(pickle: dict[str, Any] | None) -> bool:
    """收口判定：收口戳是权威标记，状态在收口态集合内为冗余兜底。"""
    if not pickle:
        return False
    if str(pickle.get("close_stamp") or "").strip():
        return True
    return str(pickle.get("status") or "").strip() in CLOSED_STATUSES


def slot_key_of(pickle: dict[str, Any]) -> str:
    return str(pickle.get("pickle_no") or f"pickle#{pickle.get('id')}")


def lamp_of(pickle: dict[str, Any] | None) -> tuple[str, str]:
    if is_closed_pickle(pickle):
        return "green", "已收口·绿灯（收口戳离槽前有效）"
    return "red", "占槽未收口·红灯（禁止正式鼓次）"


def immediate_conn() -> sqlite3.Connection:
    """开一个 autocommit 连接，由调用方显式 BEGIN IMMEDIATE 抢写锁。

    每次调用都在调用时读取 db.DB_PATH，保证测试切换 LEATHERTAN_DATA 后不串库。
    """
    conn = sqlite3.connect(str(db.DB_PATH), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def resolve_pickle(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any] | None:
    """按 pickle_no/slot_key 精确解析槽位，缺省回退到同 hide_lot 最新浸酸槽。"""
    key = str(payload.get("pickle_no") or payload.get("slot_key") or "").strip()
    if key:
        row = conn.execute(
            "SELECT * FROM pickle_bath WHERE pickle_no=? ORDER BY id DESC LIMIT 1", (key,)
        ).fetchone()
        if row:
            return dict(row)
    hide_lot = str(payload.get("hide_lot") or "").strip()
    if hide_lot:
        row = conn.execute(
            "SELECT * FROM pickle_bath WHERE hide_lot=? ORDER BY id DESC LIMIT 1", (hide_lot,)
        ).fetchone()
        if row:
            return dict(row)
    return None


def closed_lineage(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """已收口槽位血缘集合：lineage_key(hide_lot) -> 槽位（含收口戳）。

    中和/染色标尺只允许绑定这个集合内、且在 tan_drum 中的正式鼓引用。
    同一 hide_lot 多槽时取最新一条已收口槽。
    """
    out: dict[str, dict[str, Any]] = {}
    rows = conn.execute("SELECT * FROM pickle_bath ORDER BY id ASC").fetchall()
    for r in rows:
        p = dict(r)
        if is_closed_pickle(p) and p.get("hide_lot"):
            out[str(p["hide_lot"])] = p
    return out


def sink_unclosed_refusal(
    conn: sqlite3.Connection,
    pickle: dict[str, Any],
    payload: dict[str, Any],
    actor: str,
    now: str | None = None,
) -> dict[str, Any]:
    """在已持 BEGIN IMMEDIATE 写锁的事务内完成甲形态拒登落账（乙切流）。

    写：slot_pin 唯一占用针 upsert、refuse_log 流水、pickle_bath 详情卡
    拒因码回写、drum_wait_wish 心愿、drum_shadow 影子凭证。
    绝不写 tan_drum。返回供异常 detail / 看板使用的上下文。
    """
    now = now or now_iso()
    key = slot_key_of(pickle)
    hide_lot = pickle.get("hide_lot")
    try:
        chrome = float(payload.get("chrome_pct") or 0.0)
    except (TypeError, ValueError):
        chrome = 0.0
    requested_no = str(payload.get("drum_no") or "").strip()

    # 1) 槽位占用针：每槽一行，重复抢登只更新同一针（争用仲裁点）
    conn.execute(
        """
        INSERT INTO slot_pin(slot_key, pickle_id, pickle_no, state, holder, updated_at)
        VALUES (?, ?, ?, 'occupied', ?, ?)
        ON CONFLICT(slot_key) DO UPDATE SET
            pickle_id=excluded.pickle_id,
            pickle_no=excluded.pickle_no,
            state='occupied',
            holder=excluded.holder,
            updated_at=excluded.updated_at
        """,
        (key, pickle.get("id"), pickle.get("pickle_no"), actor, now),
    )

    # 2) 拒因流水
    conn.execute(
        """
        INSERT INTO refuse_log(slot_key, pickle_id, refuse_code, reason, actor, context, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            key,
            pickle.get("id"),
            REFUSE_UNCLOSED,
            REFUSE_REASON_UNCLOSED,
            actor,
            json.dumps(
                {"drum_no_requested": requested_no, "hide_lot": payload.get("hide_lot")},
                ensure_ascii=False,
            ),
            now,
        ),
    )

    # 3) 拒因码回写浸酸详情卡（不触碰 status / close_stamp —— 收口戳不离槽）
    conn.execute(
        "UPDATE pickle_bath SET last_refuse_code=?, last_refuse_at=?, updated_at=? WHERE id=?",
        (REFUSE_UNCLOSED, now, now, pickle["id"]),
    )

    # 4) 候场心愿（切流队列）
    pending_wish_no = f"WISH-PENDING-{secrets.token_hex(4)}"
    cur = conn.execute(
        """
        INSERT INTO drum_wait_wish(
            wish_no, seq, slot_key, pickle_id, pickle_no, hide_lot, lineage_key,
            drum_no_requested, chrome_pct, actor, status, refuse_code, created_at, updated_at
        ) VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            pending_wish_no, key, pickle.get("id"), pickle.get("pickle_no"),
            hide_lot, hide_lot, requested_no, chrome, actor,
            WISH_ACTIVE, REFUSE_UNCLOSED, now, now,
        ),
    )
    wish_id = int(cur.lastrowid)
    wish_no = f"WISH-LT04-{wish_id:06d}"
    conn.execute("UPDATE drum_wait_wish SET wish_no=?, seq=? WHERE id=?", (wish_no, wish_id, wish_id))

    # 5) 影子草稿鼓凭证（独立层；SD- 号段明示非正规鼓次号）
    draft_drum_no = f"SD-{wish_no}"
    pending_shadow_no = f"SHADOW-PENDING-{secrets.token_hex(4)}"
    cur2 = conn.execute(
        """
        INSERT INTO drum_shadow(
            shadow_no, draft_drum_no, wish_id, slot_key, pickle_no, hide_lot, lineage_key,
            chrome_pct, actor, layer, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            pending_shadow_no, draft_drum_no, wish_id, key, pickle.get("pickle_no"),
            hide_lot, hide_lot, chrome, actor, LAYER_SHADOW, SHADOW_DRAFT, now,
        ),
    )
    shadow_id = int(cur2.lastrowid)
    shadow_no = f"SHADOW-LT04-{shadow_id:06d}"
    conn.execute("UPDATE drum_shadow SET shadow_no=? WHERE id=?", (shadow_no, shadow_id))
    conn.execute("UPDATE drum_wait_wish SET shadow_id=? WHERE id=?", (shadow_id, wish_id))

    return {
        "slot_key": key,
        "pickle_id": pickle.get("id"),
        "pickle_no": pickle.get("pickle_no"),
        "hide_lot": hide_lot,
        "refuse_code": REFUSE_UNCLOSED,
        "wish_id": wish_id,
        "wish_no": wish_no,
        "shadow_id": shadow_id,
        "shadow_no": shadow_no,
        "draft_drum_no": draft_drum_no,
        "drum_no_requested": requested_no,
    }


def archive_slot_queue(conn: sqlite3.Connection, slot_key: str, now: str | None = None) -> None:
    """收口联动：候场心愿标已收口，影子凭证整体转入只读历史层。"""
    now = now or now_iso()
    conn.execute(
        "UPDATE drum_wait_wish SET status=?, updated_at=? WHERE slot_key=? AND status=?",
        (WISH_CLOSED, now, slot_key, WISH_ACTIVE),
    )
    conn.execute(
        "UPDATE drum_shadow SET layer=?, status=?, archived_at=? WHERE slot_key=? AND layer=?",
        (LAYER_HISTORY, SHADOW_HISTORY, now, slot_key, LAYER_SHADOW),
    )


def release_slot_pin(conn: sqlite3.Connection, pickle: dict[str, Any], now: str | None = None) -> None:
    now = now or now_iso()
    key = slot_key_of(pickle)
    conn.execute(
        """
        INSERT INTO slot_pin(slot_key, pickle_id, pickle_no, state, holder, updated_at)
        VALUES (?, ?, ?, 'released', 'close', ?)
        ON CONFLICT(slot_key) DO UPDATE SET
            pickle_id=excluded.pickle_id,
            pickle_no=excluded.pickle_no,
            state='released',
            holder='close',
            updated_at=excluded.updated_at
        """,
        (key, pickle.get("id"), pickle.get("pickle_no"), now),
    )
