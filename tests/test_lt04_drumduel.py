# -*- coding: utf-8 -*-
"""LT04 争用源 · tests/test_lt04_drumduel.py

争用失败测：占槽未收口，两名鼓工在两个工位同时对同一酸槽点“登记转鼓”
（并发双请求）。槽位占用针（slot_pin）以 SQLite 立即事务串行仲裁，
督导四条之“两名鼓工抢同一占槽至多一笔落库”必须成立；在甲门闩下未收口
一律挡回，正式 tan_drum 鼓档为零，双方拿到同一拒因码，占灯仍红。

本文件同时覆盖两条并发路径：
  d1 进程内双线程直打 drums_svc.create_item（服务级争用）；
  d2 双线程经 http_core.handle 打 /api/drums/register（HTTP 双请求语义）。

运行（须先见红）：
  pytest tests/test_lt04_drumduel.py -q
"""
from __future__ import annotations

import json
import threading

import pytest

import lt04_support as sup

SLOT = "PICK-DUEL"
LOT = "HIDE-DUEL"


def _world(tmp_path, monkeypatch):
    sup.setup_world(tmp_path, monkeypatch, tag="drumduel")
    return sup.make_pickle(pickle_no=SLOT, hide_lot=LOT, note="夹具：双工位抢同一未闭酸槽")


def test_d1_two_workstations_concurrent_service_duel(tmp_path, monkeypatch):
    pickle = _world(tmp_path, monkeypatch)
    from services import drums_svc, pickles_svc, tan_gate

    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, str]] = []
    out_lock = threading.Lock()

    def worker(idx: int) -> None:
        barrier.wait(timeout=15)  # 两工位同时放行，制造真争用
        try:
            item = drums_svc.create_item(
                {
                    "pickle_no": SLOT,
                    "slot_key": SLOT,
                    "hide_lot": LOT,
                    "drum_no": f"DRUM-DUEL-{idx}",
                    "chrome_pct": 3.3,
                    "status": "待开",
                    "note": f"鼓工{idx}抢登",
                },
                f"drum-worker-{idx}",
            )
            with out_lock:
                outcomes.append(("ok", str(item.get("drum_no"))))
        except Exception as exc:  # 门闩拒绝是预期结果
            with out_lock:
                outcomes.append(("refused", sup.refuse_code_of(exc)))

    t0 = threading.Thread(target=worker, args=(0,), name="drum-workstation-0")
    t1 = threading.Thread(target=worker, args=(1,), name="drum-workstation-1")
    t0.start()
    t1.start()
    t0.join(timeout=30)
    t1.join(timeout=30)
    assert not t0.is_alive() and not t1.is_alive(), "并发线程超时未结束"

    assert len(outcomes) == 2, outcomes
    # 双方都被同一道未收口门闩挡回
    assert all(kind == "refused" and sup.REFUSE_UNCLOSED in code for kind, code in outcomes), outcomes

    # 督导第四条：抢同一占槽至多一笔落库；甲形态下正式鼓档为零
    drums = sup.drum_rows(hide_lot=LOT)
    assert len(drums) <= 1
    assert drums == []

    # 槽位占用针：每槽唯一一针，停在 occupied
    pins = sup.table_rows("slot_pin", "WHERE slot_key=?", (SLOT,))
    assert len(pins) == 1
    assert pins[0]["state"] == "occupied"

    # 拒因码回写详情卡；占灯仍红
    card = pickles_svc.get_item(pickle["id"])
    assert card["last_refuse_code"] == sup.REFUSE_UNCLOSED
    board = pickles_svc.occupancy_board()
    slot = next(s for s in board["slots"] if s["slot_key"] == SLOT)
    assert slot["lamp"] == "red" and slot["occupied"] is True

    # 跨表对账无“未收口却有正式鼓”的违例
    rec = tan_gate.reconcile()
    slot_rec = next(s for s in rec["slots"] if s["slot_key"] == SLOT)
    assert not any(sup.ISSUE_UNCLOSED_FORMAL_DRUM in str(i) for i in slot_rec.get("issues", []))
    assert rec["balanced"] is True


def test_d2_http_dual_requests_against_register_endpoint(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    import auth
    from http_core import handle

    token_a = auth.login("dispatcher", "leathertan")
    token_b = auth.login("dispatcher", "leathertan")
    assert token_a and token_b and token_a != token_b

    barrier = threading.Barrier(2)
    responses: list[tuple[int, dict]] = []
    resp_lock = threading.Lock()

    def request(token: str, idx: int) -> None:
        barrier.wait(timeout=15)
        st, body, _ct, _setc, _delc, _redir = handle(
            "POST",
            "/api/drums/register",
            {
                "pickle_no": SLOT,
                "slot_key": SLOT,
                "hide_lot": LOT,
                "drum_no": f"DRUM-DUEL-HTTP-{idx}",
                "chrome_pct": 3.3,
                "status": "待开",
            },
            {"leathertan_session": token},
            {},
        )
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception:
            data = {"_raw": body.decode("utf-8", "replace")}
        with resp_lock:
            responses.append((st, data))

    ta = threading.Thread(target=request, args=(token_a, 0), name="http-dual-a")
    tb = threading.Thread(target=request, args=(token_b, 1), name="http-dual-b")
    ta.start()
    tb.start()
    ta.join(timeout=30)
    tb.join(timeout=30)
    assert not ta.is_alive() and not tb.is_alive()

    assert len(responses) == 2, responses
    for st, data in responses:
        assert st == 409, (st, data)
        assert data.get("refuse_code") == sup.REFUSE_UNCLOSED, data

    assert sup.drum_rows(hide_lot=LOT) == []
    assert sup.table_count("slot_pin", "WHERE slot_key=? AND state='occupied'", (SLOT,)) == 1
