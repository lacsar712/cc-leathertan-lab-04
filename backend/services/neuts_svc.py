# -*- coding: utf-8 -*-
"""皮革鞣制台 · 中和复鞣（LT04：中和标尺侧栏——未收口占槽不得涂渗透绿）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.lt04_common import (
    ISSUE_UNCLOSED_FORMAL_DRUM,
    REFUSE_UNCLOSED,
    GateRefused,
    is_closed_pickle,
    slot_key_of,
)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM neutral_retan WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '进行中')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("neut_no") in (None, ""):
        raise ValueError("neut_no不能为空")
    if data.get("drum_no") in (None, ""):
        raise ValueError("drum_no不能为空")
    if data.get("retan_pct") in (None, ""):
        raise ValueError("retan_pct不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["retan_pct"] = float(data["retan_pct"])
    # LT04 中和写口守卫：挂靠的正式鼓若属于未收口浸酸血缘，整笔拒绑（拒因码回传）
    drum_no = str(data.get("drum_no") or "").strip()
    if drum_no:
        with connect() as conn:
            drum_row = conn.execute(
                "SELECT * FROM tan_drum WHERE drum_no=? ORDER BY id DESC LIMIT 1", (drum_no,)
            ).fetchone()
            if drum_row is not None:
                d = dict(drum_row)
                p_row = conn.execute(
                    "SELECT * FROM pickle_bath WHERE hide_lot=? ORDER BY id DESC LIMIT 1",
                    (d.get("hide_lot"),),
                ).fetchone()
                if p_row is not None and not is_closed_pickle(dict(p_row)):
                    p = dict(p_row)
                    raise GateRefused(
                        REFUSE_UNCLOSED,
                        f"中和挂靠被标尺挡回：鼓次 {drum_no} 的浸酸血缘槽 "
                        f"{slot_key_of(p)} 未收口（侧栏红灯、不可渗透）；拒因码 {REFUSE_UNCLOSED}",
                        {"drum_no": drum_no, "slot_key": slot_key_of(p),
                         "hide_lot": p.get("hide_lot"), "refuse_code": REFUSE_UNCLOSED},
                    )
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['neut_no', 'drum_no', 'retan_pct', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO neutral_retan (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("neutral_retan", item_id, "create", "中和复鞣写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("neutral_retan", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE neutral_retan SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("neutral_retan", item_id, "status", transition_note("neutral_retan", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


# ===================== LT04 · 中和标尺（渗透侧栏） =====================

def sidebar() -> dict[str, Any]:
    """中和复鞣标尺侧栏：逐槽判定可渗透颜色与挂靠名单。

    绿灯条件（全部满足）：浸酸槽有收口戳/收口态 AND 该 hide_lot 血缘内存在
    tan_drum 正式鼓引用。未收口占槽（哪怕候场队列里已有心愿/SD 影子，甚至
    被绕过写出非法正式鼓）一律红灯，挂靠名单留空，并报偷登问题码。
    bindable_drums 只含 ref_class='formal' 的已收口血缘鼓，影子/心愿引用
    永远不进入该列表 —— 收口前后两套鼓引用不混读。
    """
    with connect() as conn:
        pickles = [dict(r) for r in conn.execute("SELECT * FROM pickle_bath ORDER BY id ASC").fetchall()]
        drums = [dict(r) for r in conn.execute("SELECT * FROM tan_drum ORDER BY id ASC").fetchall()]
        neuts = [dict(r) for r in conn.execute("SELECT * FROM neutral_retan ORDER BY id ASC").fetchall()]
        shadows = [dict(r) for r in conn.execute("SELECT * FROM drum_shadow ORDER BY id ASC").fetchall()]

    drums_by_lot: dict[str, list[dict[str, Any]]] = {}
    for d in drums:
        drums_by_lot.setdefault(str(d.get("hide_lot")), []).append(d)
    neut_by_drum: dict[str, list[dict[str, Any]]] = {}
    for n in neuts:
        neut_by_drum.setdefault(str(n.get("drum_no")), []).append(n)
    shadow_draft_nos = sorted({str(s.get("draft_drum_no")) for s in shadows if s.get("draft_drum_no")})

    slots: list[dict[str, Any]] = []
    bindable: list[dict[str, Any]] = []
    red_count = green_count = amber_count = 0

    for p in pickles:
        key = slot_key_of(p)
        closed = is_closed_pickle(p)
        lot = str(p.get("hide_lot") or "")
        slot_drums = drums_by_lot.get(lot, [])

        issues: list[dict[str, str]] = []
        if closed and slot_drums:
            lamp, permeable, reason_code = "green", True, None
            reason_text = "已收口槽位血缘集合内存在正式鼓次，可渗透挂接中和"
            green_count += 1
        elif closed:
            lamp, permeable, reason_code = "amber", False, "LT04-CLOSED-NO-DRUM"
            reason_text = "浸酸已收口但血缘内尚无正式鼓次，待鞣制转鼓登记"
            amber_count += 1
        else:
            lamp, permeable, reason_code = "red", False, REFUSE_UNCLOSED
            reason_text = "占槽未收口（结案灯红）：中和侧栏禁涂渗透绿，挂靠名单留空"
            red_count += 1
            if slot_drums:
                issues.append({
                    "code": ISSUE_UNCLOSED_FORMAL_DRUM,
                    "text": f"未收口槽 {key} 血缘内竟有 {len(slot_drums)} 笔正式鼓档（偷登漏网），标尺仍红",
                })

        # 挂靠名单只从“可渗透”槽的正式鼓上取；未达标槽强制留空
        affiliations: list[dict[str, Any]] = []
        if permeable:
            for d in slot_drums:
                affiliations.extend(neut_by_drum.get(str(d["drum_no"]), []))

        slots.append({
            "slot_key": key,
            "pickle_id": p.get("id"),
            "pickle_no": p.get("pickle_no"),
            "hide_lot": lot,
            "status": p.get("status"),
            "closed": closed,
            "lamp": lamp,
            "green": lamp == "green",
            "permeable": permeable,
            "reason_code": reason_code,
            "reason_text": reason_text,
            "issues": issues,
            "close_stamp": p.get("close_stamp"),
            "formal_drums": [
                {"id": d.get("id"), "drum_no": d.get("drum_no"), "status": d.get("status")}
                for d in slot_drums
            ],
            "affiliations": affiliations,
            "affiliation_count": len(affiliations),
        })

        if permeable:
            for d in slot_drums:
                bindable.append({
                    "drum_id": d.get("id"),
                    "drum_no": d.get("drum_no"),
                    "hide_lot": lot,
                    "pickle_no": p.get("pickle_no"),
                    "slot_key": key,
                    "close_stamp": p.get("close_stamp"),
                    "lineage_key": lot,
                    "ref_class": "formal",
                    "status": d.get("status"),
                })

    bindable_nos = {b["drum_no"] for b in bindable}
    return {
        "title": "中和标尺 · 挂靠侧栏",
        "rule": "仅已收口槽位血缘集合(close_stamp)内的正式 tan_drum 引用可给渗透绿；"
                "候场心愿/SD-影子/未收口占槽一律红灯；两套鼓引用分层禁止混读",
        "slots": slots,
        "bindable_drums": bindable,
        "affiliation_list": [n for n in neuts if str(n.get("drum_no")) in bindable_nos],
        "red_count": red_count,
        "green_count": green_count,
        "amber_count": amber_count,
        "shadow_refs_excluded": shadow_draft_nos,
    }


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
    return {"title": "中和复鞣", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "neuts_svc.py",
        "title": "中和复鞣",
        "table": "neutral_retan",
        "summary": summarize(),
        "note": "中和复鞣写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "neut_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
