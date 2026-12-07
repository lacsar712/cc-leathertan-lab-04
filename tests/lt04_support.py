# -*- coding: utf-8 -*-
"""LT04 三源（unclosed_a / drumwait_b / drumduel）共用夹具与断言帮手。

夹具主题：**未闭酸偷登鼓** —— 一个 status 仍为试酸、没有收口戳的浸酸槽
（pickle_bath），鼓工从该槽详情点登记转鼓。三源分别钉死：
  A 甲：未收口整段挡回、同事务零增 tan_drum、拒因码回写详情卡、占灯恒红；
  B 乙：候场分镜只记心愿/影子凭证，中和标尺不得把占槽鼓涂成渗透绿，
        收口后才改绑已收口槽位血缘集合，影子进只读历史层、两套引用不混读；
  D 争用：双工位并发抢同一占槽，槽位占用针串行，正式鼓档至多一笔（甲门下为零）。

注意：本模块只搭数据环境与取数帮手，不含任何产品行为实现。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 拒因码（与 backend/services/lt04_common.py 保持同一契约）
REFUSE_UNCLOSED = "LT04-PICKLE-UNCLOSED"
REFUSE_SLOT_CONTENDED = "LT04-SLOT-CONTENDED"
ISSUE_UNCLOSED_FORMAL_DRUM = "LT04-UNCLOSED-FORMAL-DRUM"

# 浸酸收口态：带收口戳即视为已收口（收口戳是权威标记，状态为冗余展示）
CLOSED_STATUSES = ("已收口", "已封", "已完成", "已签发")


def setup_world(tmp_path: Path, monkeypatch: Any, tag: str = "lt04") -> Path:
    """把数据目录指到临时目录，重建库并播种基线，返回数据目录。

    测试在函数内才 import 产品模块；这里直接改 db 模块全局 DB_PATH，
    保证同一 pytest 进程里先跑过旧测试也能隔离。
    """
    data = Path(tmp_path) / f"lt04-{tag}"
    data.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LEATHERTAN_DATA", str(data))
    monkeypatch.setenv("LAB_FRONTEND", str(ROOT / "frontend"))

    import db
    db.DATA = data
    db.DB_PATH = data / "leathertan.sqlite3"

    import auth
    auth._SESSIONS.clear()

    db.ensure_db()
    from seed import seed_data
    seed_data()
    return data


def make_pickle(
    *,
    pickle_no: str = "PICK-LT04-A",
    hide_lot: str = "HIDE-LT04-A",
    ph: float = 3.12,
    status: str = "试酸",
    actor: str = "lt04-fixture",
    note: str = "夹具：未闭酸偷登鼓（槽位仍占、结案灯红）",
) -> dict[str, Any]:
    """造一条未收口浸酸槽（默认即挂红场景）。"""
    from services import pickles_svc
    return pickles_svc.create_item(
        {
            "pickle_no": pickle_no,
            "hide_lot": hide_lot,
            "ph": ph,
            "status": status,
            "note": note,
        },
        actor,
    )


def get_pickle(pickle_id: int) -> dict[str, Any]:
    from services import pickles_svc
    return pickles_svc.get_item(pickle_id)


def seed_closed_lineage(
    *,
    pickle_no: str = "PICK-LT04-OK",
    hide_lot: str = "HIDE-LT04-OK",
    drum_no: str = "DRUM-LT04-OK",
    actor: str = "lt04-fixture",
) -> dict[str, Any]:
    """造一条已收口槽 + 收口后正式鼓的合法血缘（对照绿，用于侧栏/对账断言）。"""
    from services import drums_svc, pickles_svc
    p = make_pickle(pickle_no=pickle_no, hide_lot=hide_lot, status="试酸",
                    note="夹具：已收口合法血缘对照")
    closed = pickles_svc.close_pickle(p["id"], {"note": "夹具收口参照戳"}, actor)
    drum = drums_svc._insert_drum(
        {"drum_no": drum_no, "hide_lot": hide_lot, "chrome_pct": 3.9,
         "status": "待开", "note": "收口后正式鼓（合法血缘）"},
        actor,
    )
    return {"pickle": closed, "drum": drum}


def drum_rows(hide_lot: str | None = None, drum_no: str | None = None) -> list[dict[str, Any]]:
    from db import connect
    sql = "SELECT * FROM tan_drum WHERE 1=1"
    params: list[Any] = []
    if hide_lot is not None:
        sql += " AND hide_lot=?"
        params.append(hide_lot)
    if drum_no is not None:
        sql += " AND drum_no=?"
        params.append(drum_no)
    sql += " ORDER BY id"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def table_rows(table: str, where: str = "", params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    from db import connect
    # 用隐式 rowid 排序：slot_pin 等无 id 自增列的表也适用
    sql = f"SELECT * FROM {table} {where} ORDER BY rowid"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def table_count(table: str, where: str = "", params: tuple[Any, ...] = ()) -> int:
    from db import connect
    sql = f"SELECT COUNT(*) AS c FROM {table} {where}"
    with connect() as conn:
        return int(conn.execute(sql, params).fetchone()["c"])


def refuse_code_of(exc: BaseException) -> str:
    """从 GateRefused（或被 http 层包过的异常）取拒因码。"""
    code = getattr(exc, "code", None)
    if code:
        return str(code)
    return str(exc)
