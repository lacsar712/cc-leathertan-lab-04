# -*- coding: utf-8 -*-
"""联读门闩 · 皮革鞣制台（LT04：结案键与鼓跨表联查双写对账）。"""
from __future__ import annotations
from typing import Any
from db import connect
from services.lt04_common import (
    ISSUE_NO_CLOSE_STAMP,
    ISSUE_UNCLOSED_FORMAL_DRUM,
    is_closed_pickle,
    slot_key_of,
)


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "hides": conn.execute("SELECT * FROM raw_hide ORDER BY id DESC LIMIT 8").fetchall(),
        "limes": conn.execute("SELECT * FROM lime_unhair ORDER BY id DESC LIMIT 8").fetchall(),
        "pickles": conn.execute("SELECT * FROM pickle_bath ORDER BY id DESC LIMIT 8").fetchall(),
        "drums": conn.execute("SELECT * FROM tan_drum ORDER BY id DESC LIMIT 8").fetchall(),
        "neuts": conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT 8").fetchall(),
        "dyes": conn.execute("SELECT * FROM dye_fatliquor ORDER BY id DESC LIMIT 8").fetchall(),
        "dries": conn.execute("SELECT * FROM dry_set ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM tan_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（基线占位，功能题再钉门闩）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试硫", "试排", "试压", "试灰", "试酸", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '皮革鞣制台', "triage": t, "chain": '生皮点收 → 浸灰脱毛 → 软化浸酸 → 鞣制转鼓 → 中和复鞣 → 染色加脂 → 干燥定型 → 出厂鞣制签', "rules": rules_bundle()}


def reconcile() -> dict[str, Any]:
    """LT04 结案键 ↔ 鼓跨表联查 · 双写对账。

    逐槽核对：收口戳（结案键）、pickle_bath 血缘、tan_drum 正式鼓、
    drum_wait_wish 心愿、drum_shadow 影子凭证、refuse_log 拒因流水、slot_pin 针。
    硬违例（balanced=False）：
      - 未收口槽血缘内存在正式鼓（偷登漏网，即甲源失败态）；
      - 状态已收口却无收口戳；
      - SD 影子号撞入正式鼓号；
      - 心愿/影子断链。
    无上游槽位的历史种子鼓列为 unlinked 信息项，不算违例。
    """
    from db import now_iso
    with connect() as conn:
        pickles = [dict(r) for r in conn.execute("SELECT * FROM pickle_bath ORDER BY id ASC").fetchall()]
        drums = [dict(r) for r in conn.execute("SELECT * FROM tan_drum ORDER BY id ASC").fetchall()]
        wishes = [dict(r) for r in conn.execute("SELECT * FROM drum_wait_wish ORDER BY id ASC").fetchall()]
        shadows = [dict(r) for r in conn.execute("SELECT * FROM drum_shadow ORDER BY id ASC").fetchall()]
        refusals = [dict(r) for r in conn.execute("SELECT * FROM refuse_log ORDER BY id ASC").fetchall()]
        pins = [dict(r) for r in conn.execute("SELECT * FROM slot_pin ORDER BY slot_key").fetchall()]

    formal_nos = {str(d.get("drum_no")) for d in drums}
    drums_by_lot: dict[str, list[dict[str, Any]]] = {}
    for d in drums:
        drums_by_lot.setdefault(str(d.get("hide_lot")), []).append(d)
    wishes_by_slot: dict[str, list[dict[str, Any]]] = {}
    for w in wishes:
        wishes_by_slot.setdefault(str(w.get("slot_key")), []).append(w)
    shadows_by_slot: dict[str, list[dict[str, Any]]] = {}
    for s in shadows:
        shadows_by_slot.setdefault(str(s.get("slot_key")), []).append(s)
    refusals_by_slot: dict[str, list[dict[str, Any]]] = {}
    for r in refusals:
        refusals_by_slot.setdefault(str(r.get("slot_key")), []).append(r)
    pin_keys = {str(p.get("slot_key")) for p in pins}

    slots: list[dict[str, Any]] = []
    matched_pairs: list[dict[str, Any]] = []
    global_issues: list[str] = []
    pins_missing: list[str] = []
    formal_on_closed = 0
    formal_on_unclosed = 0
    formal_unlinked: list[str] = []

    for p in pickles:
        key = slot_key_of(p)
        closed = is_closed_pickle(p)
        lot = str(p.get("hide_lot") or "")
        slot_drums = drums_by_lot.get(lot, [])
        slot_wishes = wishes_by_slot.get(key, [])
        slot_shadows = shadows_by_slot.get(key, [])
        slot_refusals = refusals_by_slot.get(key, [])
        issues: list[str] = []

        if not closed and slot_drums:
            issues.append(ISSUE_UNCLOSED_FORMAL_DRUM)
            formal_on_unclosed += len(slot_drums)
        if closed and not str(p.get("close_stamp") or "").strip():
            issues.append(ISSUE_NO_CLOSE_STAMP)
        if key not in pin_keys:
            pins_missing.append(key)

        # 拒因码回写与流水一致
        card_code = p.get("last_refuse_code")
        if card_code and not any(str(r.get("refuse_code")) == str(card_code) for r in slot_refusals):
            issues.append("LT04-REFUSE-LOG-MISSING")

        # 影子号不得撞正式鼓号；心愿/影子链接完整
        shadow_ids = {s.get("id") for s in slot_shadows}
        for s in slot_shadows:
            if str(s.get("draft_drum_no")) in formal_nos:
                issues.append("LT04-SHADOW-COLLIDES-FORMAL")
        for w in slot_wishes:
            if w.get("shadow_id") is None or int(w["shadow_id"]) not in shadow_ids:
                issues.append("LT04-WISH-SHADOW-LINK-BROKEN")

        for d in slot_drums:
            if closed:
                formal_on_closed += 1
                matched_pairs.append({
                    "closure_key": p.get("close_stamp"),
                    "slot_key": key,
                    "pickle_no": p.get("pickle_no"),
                    "hide_lot": lot,
                    "drum_id": d.get("id"),
                    "drum_no": d.get("drum_no"),
                    "drum_status": d.get("status"),
                    "drum_created_at": d.get("created_at"),
                })

        slots.append({
            "slot_key": key,
            "pickle_id": p.get("id"),
            "pickle_no": p.get("pickle_no"),
            "hide_lot": lot,
            "status": p.get("status"),
            "closed": closed,
            "closure_key": p.get("close_stamp"),
            "pin_state": next((pp.get("state") for pp in pins if str(pp.get("slot_key")) == key), None),
            "last_refuse_code": p.get("last_refuse_code"),
            "formal_drums": [{"id": d.get("id"), "drum_no": d.get("drum_no"),
                              "status": d.get("status")} for d in slot_drums],
            "formal_drum_count": len(slot_drums),
            "wish_count": len(slot_wishes),
            "shadow_count": len(slot_shadows),
            "refusal_count": len(slot_refusals),
            "issues": issues,
            "ledger_status": "balanced" if not issues else "violation",
        })
        global_issues.extend(issues)

    # 全量正式鼓血缘归类：hide_lot 在 pickle_bath 中完全没有槽位的，是无上游槽的
    # 历史种子鼓（基线数据），列为 unlinked 信息项，不算硬违例；挂在未收口槽
    # 血缘上的鼓已在上方计为 LT04-UNCLOSED-FORMAL-DRUM 硬违例。
    pickle_lots = {str(p.get("hide_lot") or "") for p in pickles if p.get("hide_lot")}
    for d in drums:
        lot = str(d.get("hide_lot") or "")
        if lot and lot not in pickle_lots:
            formal_unlinked.append(str(d.get("drum_no")))

    # 全局：影子层整体不得出现正式号段引用（SD- 前缀约定 + 无撞号）
    for s in shadows:
        if str(s.get("draft_drum_no")) in formal_nos:
            if "LT04-SHADOW-COLLIDES-FORMAL" not in global_issues:
                global_issues.append("LT04-SHADOW-COLLIDES-FORMAL")

    balanced = not global_issues
    return {
        "title": "结案键 × 鼓跨表联查 · 双写对账",
        "generated_at": now_iso(),
        "balanced": balanced,
        "slots": slots,
        "issues": sorted(set(global_issues)),
        "dual_write": {
            "closure_keys": sum(1 for p in pickles if str(p.get("close_stamp") or "").strip()),
            "closed_lineage_lots": sorted({str(p.get("hide_lot")) for p in pickles
                                           if is_closed_pickle(p) and p.get("hide_lot")}),
            "formal_drums_total": len(drums),
            "formal_drums_on_closed_lineage": formal_on_closed,
            "formal_drums_on_unclosed_lineage": formal_on_unclosed,
            "formal_drums_unlinked_legacy": sorted(set(formal_unlinked)),
            "matched_pairs": matched_pairs,
            "wish_total": len(wishes),
            "shadow_total": len(shadows),
            "shadow_history_total": sum(1 for s in shadows if s.get("layer") == "history"),
            "refusal_total": len(refusals),
            "pin_total": len(pins),
            "pins_missing_for_pickles": sorted(set(pins_missing)),
        },
        "rule": "结案键(close_stamp)与 tan_drum 按 hide_lot 血缘跨表联查；"
                "未收口槽不得有正式鼓，影子/心愿只在切流层，双写一致才 balanced",
    }
