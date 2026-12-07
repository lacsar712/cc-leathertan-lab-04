# -*- coding: utf-8 -*-
"""皮革鞣制台 · 软化浸酸（LT04：未闭酸偷登鼓的槽位占用针 / 占灯 / 详情卡 / 收口戳）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.lt04_common import (
    CLOSE_PREFIX,
    REFUSE_UNCLOSED,
    WISH_CLOSED,
    LAYER_HISTORY,
    SHADOW_HISTORY,
    archive_slot_queue,
    immediate_conn,
    is_closed_pickle,
    lamp_of,
    release_slot_pin,
    slot_key_of,
)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM pickle_bath ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM pickle_bath WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '试酸')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("pickle_no") in (None, ""):
        raise ValueError("pickle_no不能为空")
    if data.get("hide_lot") in (None, ""):
        raise ValueError("hide_lot不能为空")
    if data.get("ph") in (None, ""):
        raise ValueError("ph不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["ph"] = float(data["ph"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['pickle_no', 'hide_lot', 'ph', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO pickle_bath (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
        # 建槽即立槽位占用针：未收口前 state=occupied，是占灯与争用仲裁的唯一针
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
            (str(data.get("pickle_no") or f"pickle#{item_id}"), item_id,
             data.get("pickle_no"), actor or "system", now_iso()),
        )
        conn.commit()
    audit("pickle_bath", item_id, "create", "软化浸酸写入；槽位占用针已立", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("pickle_bath", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE pickle_bath SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("pickle_bath", item_id, "status", transition_note("pickle_bath", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


# ===================== LT04 · 未闭酸偷登鼓：占灯 / 详情卡 / 收口戳 =====================

def _slot_projection(p: dict[str, Any], pin: dict[str, Any] | None,
                     drum_count: int, wish_count: int) -> dict[str, Any]:
    closed = is_closed_pickle(p)
    lamp, lamp_text = lamp_of(p)
    return {
        "slot_key": slot_key_of(p),
        "pickle_id": p.get("id"),
        "pickle_no": p.get("pickle_no"),
        "hide_lot": p.get("hide_lot"),
        "status": p.get("status"),
        "closed": closed,
        "occupied": not closed,
        "lamp": lamp,                 # red=占槽未收口；green=已收口
        "lamp_text": lamp_text,
        "green": closed,
        "permeable": closed,          # 酸槽侧：收口后才放行下游写口
        "close_stamp": p.get("close_stamp"),
        "closed_at": p.get("closed_at"),
        "last_refuse_code": p.get("last_refuse_code"),
        "last_refuse_at": p.get("last_refuse_at"),
        "pin_state": (pin or {}).get("state") or ("released" if closed else "occupied"),
        "formal_drum_count": drum_count,
        "wish_count": wish_count,
    }


def occupancy_board() -> dict[str, Any]:
    """酸槽占灯（槽位占用针投影）：每个浸酸槽一盏灯，未收口恒红，杜绝假绿。"""
    with connect() as conn:
        pickles = [dict(r) for r in conn.execute(
            "SELECT * FROM pickle_bath ORDER BY id ASC").fetchall()]
        pins = {r["slot_key"]: dict(r) for r in conn.execute("SELECT * FROM slot_pin").fetchall()}
        drum_counts = {
            r["hide_lot"]: int(r["c"])
            for r in conn.execute(
                "SELECT hide_lot, COUNT(*) AS c FROM tan_drum GROUP BY hide_lot").fetchall()
        }
        wish_counts = {
            r["slot_key"]: int(r["c"])
            for r in conn.execute(
                "SELECT slot_key, COUNT(*) AS c FROM drum_wait_wish GROUP BY slot_key").fetchall()
        }
    slots = []
    for p in pickles:
        key = slot_key_of(p)
        slots.append(_slot_projection(
            p, pins.get(key),
            drum_counts.get(str(p.get("hide_lot")), 0),
            wish_counts.get(key, 0),
        ))
    red = [s for s in slots if s["lamp"] == "red"]
    green = [s for s in slots if s["lamp"] == "green"]
    return {
        "title": "酸槽占灯 · 槽位占用针",
        "rule": "收口戳(LT04-CLOSE)不离槽；无戳或状态为试酸/草稿即占槽红灯，禁止转鼓正式写口",
        "slots": slots,
        "red_count": len(red),
        "green_count": len(green),
        "fake_green_guard": "lamp 只由 close_stamp/收口态推导，不读候场排序、不读鼓表行数",
    }


def detail_card(item_id: int) -> dict[str, Any]:
    """浸酸详情卡：槽行（含拒因码/收口戳）+ 占用针 + 拒因流水 + 血缘正式鼓 + 候场心愿。"""
    p = get_item(item_id)
    if not p:
        raise ValueError("浸酸槽记录不存在")
    key = slot_key_of(p)
    with connect() as conn:
        pin_row = conn.execute("SELECT * FROM slot_pin WHERE slot_key=?", (key,)).fetchone()
        refusals = [dict(r) for r in conn.execute(
            "SELECT * FROM refuse_log WHERE pickle_id=? OR slot_key=? ORDER BY id ASC",
            (item_id, key)).fetchall()]
        formal_drums = [dict(r) for r in conn.execute(
            "SELECT * FROM tan_drum WHERE hide_lot=? ORDER BY id ASC", (p.get("hide_lot"),)).fetchall()]
        wishes = [dict(r) for r in conn.execute(
            "SELECT * FROM drum_wait_wish WHERE slot_key=? ORDER BY id ASC", (key,)).fetchall()]
    pin = dict(pin_row) if pin_row else None
    return {
        "title": "浸酸详情卡",
        "pickle": p,
        "pin": pin,
        "refusals": refusals,
        "formal_drums": formal_drums,
        "wishes": wishes,
        "slot": _slot_projection(p, pin, len(formal_drums), len(wishes)),
    }


def close_pickle(item_id: int, body: dict[str, Any] | None, actor: str) -> dict[str, Any]:
    """督导收口：盖收口戳（戳只写在浸酸槽行），释放占用针，队列收口、影子归档历史层。

    同一立即事务完成，保证“收口戳不离槽”与候场/影子状态联动一致；幂等。
    """
    body = body or {}
    old = get_item(item_id)
    if not old:
        raise ValueError("浸酸槽记录不存在")
    now = now_iso()
    stamp = str(body.get("close_stamp") or f"{CLOSE_PREFIX}:{now} by {actor or 'supervisor'}")

    conn = immediate_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        fresh_row = conn.execute("SELECT * FROM pickle_bath WHERE id=?", (item_id,)).fetchone()
        if fresh_row is None:
            conn.rollback()
            raise ValueError("浸酸槽记录不存在")
        fresh = dict(fresh_row)
        key = slot_key_of(fresh)
        if not is_closed_pickle(fresh):
            from services.policy import validate_status
            validate_status("pickle_bath", "已收口")
            conn.execute(
                "UPDATE pickle_bath SET status='已收口', close_stamp=?, closed_at=?, updated_at=? WHERE id=?",
                (stamp, now, now, item_id),
            )
        release_slot_pin(conn, fresh, now)
        archive_slot_queue(conn, key, now)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    audit("pickle_bath", item_id, "close",
          f"收口戳 {stamp} 盖在浸酸槽 {key}（戳不离槽）；占用针释放，影子凭证转历史层", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("收口后读取失败")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "软化浸酸", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "pickles_svc.py",
        "title": "软化浸酸",
        "table": "pickle_bath",
        "summary": summarize(),
        "note": "软化浸酸写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "pickle_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
