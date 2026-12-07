# -*- coding: utf-8 -*-
"""LT04 乙源 · tests/test_lt04_drumwait_b.py

失败测乙：转鼓候补列表冒出正式鼓次号后，中和复鞣侧栏把“占槽未收口”的鼓
误涂成可渗透绿（假绿）。半修只改候场排序，救不了渗透绿。

乙形态契约（本文件钉死）：
  1. 抢鼓心愿沉切流队列 drum_wait_wish，并物化影子草稿鼓凭证 drum_shadow；
     主表 tan_drum 不动，影子鼓次号（SD-*）绝不是正式鼓次号；
  2. 转鼓候场分镜 waiting_board 只呈现心愿/影子引用，顺序可排但不改变收口判定；
  3. 中和标尺 neuts_svc.sidebar 仅对“已收口槽位血缘集合 + 正式 tan_drum 引用”
     给渗透绿；占槽未收口一律红灯、挂靠名单留空，影子引用不得混入可挂靠列表；
     即便底层被绕过写出了非法正式鼓档，标尺仍红并报 LT04-UNCLOSED-FORMAL-DRUM；
  4. 浸酸收口后：中和改绑已收口槽位血缘集合中的正式鼓，影子凭证进只读历史层，
     收口前后两套鼓引用严格分层、禁止混读。

运行（须先见红）：
  pytest tests/test_lt04_drumwait_b.py -q
"""
from __future__ import annotations

import pytest

import lt04_support as sup


def _world(tmp_path, monkeypatch):
    sup.setup_world(tmp_path, monkeypatch, tag="drumwait-b")
    pickle = sup.make_pickle(pickle_no="PICK-LT04-B", hide_lot="HIDE-LT04-B")
    # 对照：一条已收口 + 正式鼓的合法血缘，证明标尺确有绿灯而非全红
    sup.seed_closed_lineage()
    return pickle


def _block(drum_no, actor="drummer-b", chrome=3.4):
    from services import drums_svc
    with pytest.raises(Exception) as ei:
        drums_svc.create_item(
            {
                "pickle_no": "PICK-LT04-B",
                "slot_key": "PICK-LT04-B",
                "hide_lot": "HIDE-LT04-B",
                "drum_no": drum_no,
                "chrome_pct": chrome,
                "status": "待开",
            },
            actor,
        )
    return ei.value


def _slot(sidebar, slot_key="PICK-LT04-B"):
    return next(s for s in sidebar["slots"] if s["slot_key"] == slot_key)


def test_b1_waiting_board_records_wishes_and_shadows_not_formal(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    from services import drums_svc

    _block("DRUM-WISH-B1", actor="worker-b1")
    _block("DRUM-WISH-B2", actor="worker-b2")

    board = drums_svc.waiting_board()
    items = [i for i in board["items"] if i["slot_key"] == "PICK-LT04-B"]
    assert len(items) == 2
    seqs = [i["seq"] for i in items]
    assert seqs == sorted(seqs) and len(set(seqs)) == 2  # FIFO 分镜序

    for i in items:
        assert i["ref_class"] == "wish"
        assert i["status"] == "候场"
        assert i["refuse_code"] == sup.REFUSE_UNCLOSED
        assert i["lamp"] == "red"
        assert i["permeable"] is False
        assert i["formal_drum_count"] == 0
        assert str(i["draft_drum_no"]).startswith("SD-")
        assert i["shadow_no"]
        # 心愿里填写的鼓次号只是“抬头愿望”，不得进正式主表
        assert i["drum_no_requested"] not in {r["drum_no"] for r in sup.drum_rows()}

    formal_nos = {r["drum_no"] for r in sup.drum_rows()}
    assert "DRUM-WISH-B1" not in formal_nos and "DRUM-WISH-B2" not in formal_nos

    # 影子凭证落在独立层，主表鼓档计数仍只有基线
    assert sup.table_count("drum_shadow", "WHERE slot_key=?", ("PICK-LT04-B",)) == 2
    assert sup.table_count("drum_wait_wish", "WHERE slot_key=?", ("PICK-LT04-B",)) == 2


def test_b2_neuts_sidebar_occupied_slot_is_red_not_green(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    from services import drums_svc, neuts_svc

    _block("DRUM-WISH-B", actor="drummer-b")
    shadow = drums_svc.shadow_drafts()["items"]
    srow = next(s for s in shadow if s["slot_key"] == "PICK-LT04-B")
    assert srow["layer"] == "shadow"

    sb = neuts_svc.sidebar()
    slot = _slot(sb)
    # 核心：占槽未收口不得涂成可渗透绿
    assert slot["permeable"] is False
    assert slot["lamp"] == "red"
    assert slot["green"] is False
    assert slot["reason_code"] == sup.REFUSE_UNCLOSED
    assert slot["affiliations"] == []  # 中和挂靠名单留空

    bind = sb["bindable_drums"]
    assert bind, "基线另有种子鼓 DRUM-04 等，但本槽血缘不得出现"
    assert all(d["hide_lot"] != "HIDE-LT04-B" for d in bind)
    assert all(d["ref_class"] == "formal" for d in bind)
    # 影子草稿号绝不混进可挂靠鼓引用
    assert srow["draft_drum_no"] not in {d["drum_no"] for d in bind}
    assert all(not str(d["drum_no"]).startswith("SD-") for d in bind)

    # 侧栏汇总里红/绿计数与本槽一致
    assert sb["red_count"] >= 1
    assert all(s["lamp"] != "green" for s in sb["slots"] if s["slot_key"] == "PICK-LT04-B")


def test_b3_illegal_formal_drum_for_unclosed_slot_still_shows_red(tmp_path, monkeypatch):
    """模拟旧缺陷：绕过门闩把鼓次写进主表（鼓次已入账），侧栏仍不得给绿。"""
    _world(tmp_path, monkeypatch)
    from services import drums_svc, neuts_svc

    illegal = drums_svc._insert_drum(
        {
            "drum_no": "DRUM-ILLEGAL-B",
            "hide_lot": "HIDE-LT04-B",
            "chrome_pct": 4.2,
            "status": "正式",
            "note": "旧缺陷偷登",
        },
        "legacy-bug",
    )
    assert illegal["id"]

    sb = neuts_svc.sidebar()
    slot = _slot(sb)
    assert slot["permeable"] is False
    assert slot["lamp"] == "red"
    issue_codes = {i.get("code") if isinstance(i, dict) else i for i in slot.get("issues", [])}
    assert sup.ISSUE_UNCLOSED_FORMAL_DRUM in issue_codes

    bind_nos = {d["drum_no"] for d in sb["bindable_drums"]}
    assert "DRUM-ILLEGAL-B" not in bind_nos

    # 中和写口自身也拒绝把挂靠落到占槽鼓上
    with pytest.raises(Exception) as ei:
        neuts_svc.create_item(
            {
                "neut_no": "NEUT-BAD",
                "drum_no": "DRUM-ILLEGAL-B",
                "retan_pct": 5.0,
                "status": "进行中",
            },
            "neut-worker",
        )
    assert sup.REFUSE_UNCLOSED in sup.refuse_code_of(ei.value)
    assert sup.table_count("neutral_retan", "WHERE neut_no=?", ("NEUT-BAD",)) == 0


def test_b4_reordering_waiting_list_does_not_rescue_permeable_green(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    from services import drums_svc, neuts_svc

    _block("DRUM-WISH-B1", actor="w1")
    _block("DRUM-WISH-B2", actor="w2")

    asc = drums_svc.waiting_board(sort="seq")
    desc = drums_svc.waiting_board(sort="seq_desc")
    asc_seqs = [i["seq"] for i in asc["items"] if i["slot_key"] == "PICK-LT04-B"]
    desc_seqs = [i["seq"] for i in desc["items"] if i["slot_key"] == "PICK-LT04-B"]
    assert asc_seqs == sorted(asc_seqs)
    assert desc_seqs == sorted(desc_seqs, reverse=True)  # 排序确实可变

    # 但无论怎么排序，中和标尺对占槽恒红 —— 半修排序不救渗透绿
    for _board in (asc, desc):
        sb = neuts_svc.sidebar()
        slot = _slot(sb)
        assert slot["lamp"] == "red" and slot["permeable"] is False


def test_b5_after_closure_rebind_closed_lineage_shadow_to_history(tmp_path, monkeypatch):
    pickle = _world(tmp_path, monkeypatch)
    from services import drums_svc, neuts_svc, pickles_svc

    _block("DRUM-WISH-B", actor="drummer-b")
    draft = drums_svc.shadow_drafts()["items"]
    srow = next(s for s in draft if s["slot_key"] == "PICK-LT04-B")
    draft_no = srow["draft_drum_no"]

    # 收口：戳不离槽；影子凭证进只读历史层
    closed = pickles_svc.close_pickle(pickle["id"], {"note": "督导收口"}, "supervisor")
    assert closed["close_stamp"]

    hist = drums_svc.shadow_history()["items"]
    h = next(s for s in hist if s["id"] == srow["id"])
    assert h["layer"] == "history"
    assert h["status"] == "历史只读"
    assert h["archived_at"]
    # 活动影子草稿层已清空该槽
    assert not [s for s in drums_svc.shadow_drafts()["items"] if s["slot_key"] == "PICK-LT04-B"]

    # 收口后正式鼓登记（血缘挂在已收口槽的 hide_lot 上）
    drum = drums_svc.create_item(
        {
            "pickle_no": "PICK-LT04-B",
            "hide_lot": "HIDE-LT04-B",
            "drum_no": "DRUM-FORMAL-B",
            "chrome_pct": 3.8,
            "status": "待开",
        },
        "drummer-b",
    )

    sb = neuts_svc.sidebar()
    slot = _slot(sb)
    assert slot["lamp"] == "green" and slot["permeable"] is True
    bound = [d for d in sb["bindable_drums"] if d["hide_lot"] == "HIDE-LT04-B"]
    assert len(bound) == 1
    assert bound[0]["drum_no"] == "DRUM-FORMAL-B"
    assert bound[0]["ref_class"] == "formal"
    assert bound[0]["close_stamp"] == closed["close_stamp"]
    # 收口前后两套引用不混读：历史影子号仍不在可挂靠列表
    assert draft_no not in {d["drum_no"] for d in sb["bindable_drums"]}

    # 中和挂靠名单此时允许落一条
    neut = neuts_svc.create_item(
        {"neut_no": "NEUT-B-1", "drum_no": "DRUM-FORMAL-B", "retan_pct": 6.0, "status": "进行中"},
        "neut-worker",
    )
    assert neut["drum_no"] == "DRUM-FORMAL-B"
    sb2 = neuts_svc.sidebar()
    slot2 = _slot(sb2)
    assert slot2["affiliation_count"] == 1
    assert slot2["affiliations"][0]["neut_no"] == "NEUT-B-1"

    # 历史层只读：服务不提供对影子凭证的写口（列表接口不返回可写动作；数据层状态不变）
    assert drums_svc.shadow_history()["read_only"] is True
