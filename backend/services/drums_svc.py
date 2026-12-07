# -*- coding: utf-8 -*-
"""皮革鞣制台 · 鞣制转鼓（LT04：未闭酸禁占转鼓写口；候场分镜与影子凭证分层）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.lt04_common import (
    REFUSE_UNCLOSED,
    GateRefused,
    immediate_conn,
    is_closed_pickle,
    resolve_pickle,
    sink_unclosed_refusal,
    slot_key_of,
)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM tan_drum ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM tan_drum WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _insert_drum(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """正式鼓档低层写入（只写 tan_drum 主表；过门闩后才允许调用）。"""
    data = dict(payload or {})
    data.setdefault("status", '待开')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("drum_no") in (None, ""):
        raise ValueError("drum_no不能为空")
    if data.get("hide_lot") in (None, ""):
        raise ValueError("hide_lot不能为空")
    if data.get("chrome_pct") in (None, ""):
        raise ValueError("chrome_pct不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["chrome_pct"] = float(data["chrome_pct"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['drum_no', 'hide_lot', 'chrome_pct', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tan_drum (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("tan_drum", item_id, "create", "鞣制转鼓正式写入（已过浸酸收口门闩）", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """转鼓写口唯一入口（LT04 甲门闩）。

    解析登记所挂的浸酸槽（pickle_no/slot_key，缺省按 hide_lot 血缘）：
      - 解析不到上游槽：视为无槽位关联的遗留写口，按原逻辑落正式鼓档；
      - 槽已收口（有收口戳/收口态）：放行，写 tan_drum；
      - 槽未收口（占槽红灯）：在 BEGIN IMMEDIATE 同事务内回写拒因码到浸酸
        详情卡、立/更新槽位占用针、沉候场心愿、物化影子草稿凭证，**零增 tan_drum**，
        随后抛 GateRefused(LT04-PICKLE-UNCLOSED)。
    并发抢同一占槽时，立即写锁 + 每槽唯一 pin 串行化，正式鼓档至多一笔（本门下为零）。
    """
    data = dict(payload or {})
    with connect() as ro:
        slot = resolve_pickle(ro, data)
    if slot is None:
        return _insert_drum(data, actor)

    key = slot_key_of(slot)
    conn = immediate_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        fresh_row = conn.execute("SELECT * FROM pickle_bath WHERE id=?", (slot["id"],)).fetchone()
        if fresh_row is None:
            conn.rollback()
            return _insert_drum(data, actor)
        fresh = dict(fresh_row)
        if is_closed_pickle(fresh):
            conn.commit()
            return _insert_drum(data, actor)
        detail = sink_unclosed_refusal(conn, fresh, data, actor)
        conn.commit()
    except GateRefused:
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    audit("pickle_bath", slot["id"], "refuse",
          f"转鼓登记被未收口门闩挡回 {detail.get('wish_no')}；拒因码 {REFUSE_UNCLOSED} 已回写详情卡",
          actor)
    raise GateRefused(
        REFUSE_UNCLOSED,
        f"浸酸槽 {key} 未收口（结案灯仍红、槽位仍占），禁止登记正式鼓次；"
        f"拒因码 {REFUSE_UNCLOSED} 已回写浸酸详情卡，抢鼓心愿入候场队列 {detail.get('wish_no')}",
        detail,
    )


# 语义别名：/api/drums/register 与详情点“登记转鼓”都走同一道写口
register_drum = create_item


# ===================== LT04 · 转鼓候场分镜（乙切流读模型） =====================

def _wish_item(row: dict[str, Any], pickle_map: dict[str, dict[str, Any]],
               shadow_map: dict[int, dict[str, Any]], drum_counts: dict[str, int]) -> dict[str, Any]:
    w = dict(row)
    p = pickle_map.get(str(w.get("slot_key")))
    closed = is_closed_pickle(p) if p else False
    lamp, _text = ("green", "已收口·绿灯") if closed else ("red", "占槽未收口·红灯")
    sh = shadow_map.get(int(w["shadow_id"])) if w.get("shadow_id") else None
    hide_lot = w.get("hide_lot")
    return {
        **w,
        "seq": int(w.get("seq") or w["id"]),
        "ref_class": "wish",  # 候场心愿引用，永远不是 formal drum 引用
        "lamp": lamp,
        "green": closed,
        "permeable": closed,
        "closed": closed,
        "formal_drum_count": int(drum_counts.get(str(hide_lot), 0)),
        "draft_drum_no": (sh or {}).get("draft_drum_no"),
        "shadow_no": (sh or {}).get("shadow_no"),
        "shadow_layer": (sh or {}).get("layer"),
    }


def waiting_board(sort: str = "seq") -> dict[str, Any]:
    """转鼓候场分镜：未收口抢鼓心愿队列 + 影子凭证投影。

    排序仅改变分镜顺序（seq/seq_desc），不参与收口判定；渗透绿/红只由槽位
    收口戳决定 —— 因此“只改候场排序”的半修不可能救中和侧栏的渗透绿。
    """
    order_sql = "seq ASC, id ASC" if sort != "seq_desc" else "seq DESC, id DESC"
    with connect() as conn:
        wish_rows = conn.execute(
            f"SELECT * FROM drum_wait_wish ORDER BY {order_sql}"
        ).fetchall()
        pickles = [dict(r) for r in conn.execute("SELECT * FROM pickle_bath").fetchall()]
        shadow_rows = [dict(r) for r in conn.execute("SELECT * FROM drum_shadow").fetchall()]
        drum_counts = {
            r["hide_lot"]: int(r["c"])
            for r in conn.execute(
                "SELECT hide_lot, COUNT(*) AS c FROM tan_drum GROUP BY hide_lot").fetchall()
        }
    # slot_key 即 pickle_no（夹具/登记均以 pickle_no 为槽键）
    pickle_map = {str(p.get("pickle_no")): p for p in pickles}
    shadow_map = {int(s["id"]): s for s in shadow_rows}
    items = [_wish_item(r, pickle_map, shadow_map, drum_counts) for r in wish_rows]
    active = sum(1 for i in items if i.get("status") == "候场")
    return {
        "title": "转鼓候场分镜",
        "sort": sort if sort in ("seq", "seq_desc") else "seq",
        "total": len(items),
        "active": active,
        "items": items,
        "rule": "候场只记心愿与 SD- 影子凭证，不占 tan_drum 正式计数；正式鼓次号不抬头",
    }


def shadow_drafts() -> dict[str, Any]:
    """活动影子草稿层（未收口槽的影子凭证；收口后转历史层）。"""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM drum_shadow WHERE layer='shadow' ORDER BY id ASC").fetchall()]
    return {"title": "影子草稿鼓凭证（切流层）", "layer": "shadow", "read_only": False,
            "total": len(rows), "items": rows}


def shadow_history() -> dict[str, Any]:
    """影子凭证只读历史层：收口后的影子草稿归档于此，任何写口不得改写。"""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM drum_shadow WHERE layer='history' ORDER BY archived_at DESC, id DESC"
        ).fetchall()]
    return {"title": "影子草稿鼓凭证 · 只读历史层", "layer": "history", "read_only": True,
            "total": len(rows), "items": rows}


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("tan_drum", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE tan_drum SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("tan_drum", item_id, "status", transition_note("tan_drum", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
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
    with connect() as conn:
        waiting_total = conn.execute("SELECT COUNT(*) AS c FROM drum_wait_wish").fetchone()["c"]
        shadow_total = conn.execute("SELECT COUNT(*) AS c FROM drum_shadow").fetchone()["c"]
        shadow_history_total = conn.execute(
            "SELECT COUNT(*) AS c FROM drum_shadow WHERE layer='history'").fetchone()["c"]
    return {
        "title": "鞣制转鼓",
        "total": len(rows),  # 正式鼓主区计数：只认 tan_drum，未收口抢登不增
        "by_status": by,
        "waiting_total": int(waiting_total),
        "shadow_total": int(shadow_total),
        "shadow_history_total": int(shadow_history_total),
        "frozen_note": "未收口浸酸槽的登记被门闩挡回时，total 冻结；心愿/影子计入分层计数",
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "drums_svc.py",
        "title": "鞣制转鼓",
        "table": "tan_drum",
        "summary": summarize(),
        "note": "鞣制转鼓写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "drum_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：鞣制转鼓与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '鞣制转鼓|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
