# -*- coding: utf-8 -*-
"""LT04 甲源 · tests/test_lt04_unclosed_a.py

失败测甲：酸槽结案灯仍红（浸酸批次未收口、槽位仍占），转鼓候补/主区却已冒出
正式鼓次号 —— “鼓次已入账，酸槽仍示占槽”。

甲形态契约（本文件钉死）：
  1. 未收口浸酸槽上的转鼓登记在写口整段挡回，抛带拒因码 LT04-PICKLE-UNCLOSED 的拒绝；
  2. 同一事务零增 tan_drum 鼓档（鼓次号不抬头），转鼓主区计数冻结；
  3. 拒因码回写浸酸详情卡（last_refuse_code / refuse_log），状态不被偷改成收口；
  4. 收口戳 LT04-CLOSE* 只盖在浸酸槽行上（收口戳不离槽），占灯由红转绿后写口才放行；
  5. HTTP 写口 /api/drums/register 同样 409 + 结构化拒因码。

运行（须先见红）：
  pytest tests/test_lt04_unclosed_a.py -q
"""
from __future__ import annotations

import json

import pytest

import lt04_support as sup


def _world(tmp_path, monkeypatch):
    sup.setup_world(tmp_path, monkeypatch, tag="unclosed-a")
    return sup.make_pickle(pickle_no="PICK-LT04-A", hide_lot="HIDE-LT04-A")


def _register(pickle_no="PICK-LT04-A", hide_lot="HIDE-LT04-A", drum_no="DRUM-LT04-A1",
              actor="drummer-a", chrome=3.6):
    from services import drums_svc
    return drums_svc.create_item(
        {
            "pickle_no": pickle_no,
            "slot_key": pickle_no,
            "hide_lot": hide_lot,
            "drum_no": drum_no,
            "chrome_pct": chrome,
            "status": "待开",
            "note": "在浸酸详情点登记转鼓",
        },
        actor,
    )


def test_a1_unclosed_register_blocked_same_txn_zero_drum(tmp_path, monkeypatch):
    pickle = _world(tmp_path, monkeypatch)
    from services import drums_svc, pickles_svc

    before_total = drums_svc.summarize()["total"]
    assert sup.drum_rows(hide_lot="HIDE-LT04-A") == []

    with pytest.raises(Exception) as ei:
        _register()
    assert sup.REFUSE_UNCLOSED in sup.refuse_code_of(ei.value), ei.value

    # 甲：同事务零增鼓档 —— 正式鼓表一行都不许有
    assert sup.drum_rows(hide_lot="HIDE-LT04-A") == []
    assert drums_svc.summarize()["total"] == before_total  # 转鼓主区计数冻结

    # 拒因码回写浸酸详情卡；槽仍是未收口占槽态
    card = pickles_svc.get_item(pickle["id"])
    assert card["last_refuse_code"] == sup.REFUSE_UNCLOSED
    assert card["last_refuse_at"]
    assert not card.get("close_stamp")
    assert card["status"] == "试酸"

    # 酸槽占灯：红 / 占用 / 不可渗透
    board = pickles_svc.occupancy_board()
    slot = next(s for s in board["slots"] if s["slot_key"] == "PICK-LT04-A")
    assert slot["lamp"] == "red"
    assert slot["occupied"] is True
    assert slot["closed"] is False
    assert slot["permeable"] is False
    assert slot["last_refuse_code"] == sup.REFUSE_UNCLOSED


def test_a2_refusal_ledger_written_to_pickle_detail_card(tmp_path, monkeypatch):
    pickle = _world(tmp_path, monkeypatch)
    from services import pickles_svc

    for i, no in enumerate(("DRUM-LT04-A1", "DRUM-LT04-A2"), start=1):
        with pytest.raises(Exception) as ei:
            _register(drum_no=no, actor=f"drummer-a{i}")
        assert sup.REFUSE_UNCLOSED in sup.refuse_code_of(ei.value)

    card = pickles_svc.detail_card(pickle["id"])
    assert card["pickle"]["last_refuse_code"] == sup.REFUSE_UNCLOSED
    codes = [r["refuse_code"] for r in card["refusals"]]
    assert len(codes) == 2
    assert all(c == sup.REFUSE_UNCLOSED for c in codes)
    # 两次抢登都没有鼓档
    assert sup.drum_rows(hide_lot="HIDE-LT04-A") == []


def test_a3_close_stamp_stays_on_slot_and_then_gate_opens(tmp_path, monkeypatch):
    pickle = _world(tmp_path, monkeypatch)
    from services import drums_svc, pickles_svc

    with pytest.raises(Exception):
        _register(drum_no="DRUM-LT04-BLOCKED")

    # 督导收口：收口戳盖在浸酸槽上
    closed = pickles_svc.close_pickle(pickle["id"], {"note": "督导核验四条后收口"}, "supervisor")
    assert closed["status"] == "已收口"
    assert str(closed["close_stamp"]).startswith("LT04-CLOSE")
    assert closed["closed_at"]

    # 收口戳不离槽：槽行上能读到，鼓表里没有任何戳记冒充
    again = pickles_svc.get_item(pickle["id"])
    assert again["close_stamp"] == closed["close_stamp"]
    board = pickles_svc.occupancy_board()
    slot = next(s for s in board["slots"] if s["slot_key"] == "PICK-LT04-A")
    assert slot["lamp"] == "green"
    assert slot["occupied"] is False
    assert slot["permeable"] is True
    assert slot["close_stamp"] == closed["close_stamp"]

    # 收口后同一槽位登记转鼓：放行且仅一笔正式鼓档
    drum = _register(drum_no="DRUM-LT04-A-FORMAL", actor="drummer-a")
    rows = sup.drum_rows(hide_lot="HIDE-LT04-A")
    assert len(rows) == 1
    assert rows[0]["id"] == drum["id"]
    assert rows[0]["drum_no"] == "DRUM-LT04-A-FORMAL"
    assert drums_svc.summarize()["total"] == 2  # 基线种子 DRUM-04 + 本笔


def test_a4_http_register_dual_path_returns_409_code(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    import auth
    from http_core import handle

    token = auth.login("dispatcher", "leathertan")
    assert token
    st, body, _ct, _setc, _delc, _redir = handle(
        "POST",
        "/api/drums/register",
        {
            "pickle_no": "PICK-LT04-A",
            "hide_lot": "HIDE-LT04-A",
            "drum_no": "DRUM-LT04-HTTP",
            "chrome_pct": 3.1,
            "status": "待开",
        },
        {"leathertan_session": token},
        {},
    )
    assert st == 409, body
    data = json.loads(body.decode("utf-8"))
    assert data["refuse_code"] == sup.REFUSE_UNCLOSED
    assert "PICK-LT04-A" in data.get("detail", {}).get("slot_key", "") or data["error"]
    assert sup.drum_rows(hide_lot="HIDE-LT04-A") == []

    # 只读账号不可写
    obs = auth.login("observer", "leathertan")
    st2, _b2, *_ = handle(
        "POST", "/api/drums/register",
        {"pickle_no": "PICK-LT04-A", "hide_lot": "HIDE-LT04-A",
         "drum_no": "DRUM-LT04-HTTP2", "chrome_pct": 3.1, "status": "待开"},
        {"leathertan_session": obs}, {},
    )
    assert st2 == 403
