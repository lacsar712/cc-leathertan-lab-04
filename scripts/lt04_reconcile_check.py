#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LT04 交付物 · 结案键 ↔ 鼓跨表联查双写对账脚本。

读取 GET /api/lt04/reconcile（后端 tan_gate.reconcile 的跨表联查结果），
逐槽核对：
  - 结案键 close_stamp 是否只盖在 pickle_bath 槽行（收口戳不离槽）；
  - 未收口槽血缘内是否存在 tan_drum 正式鼓（硬违例 LT04-UNCLOSED-FORMAL-DRUM）；
  - 状态已收口却无戳（LT04-CLOSED-WITHOUT-STAMP）；
  - SD- 影子号是否撞入正式鼓号、心愿↔影子链接是否完整；
  - 拒因码回写与 refuse_log 流水是否一致；
  - 输出「结案键 ↔ 正式鼓」配对清单与双写计数。

任一硬违例或 balanced=false 时退出码 1。纯标准库。

用法：
  python3 scripts/lt04_reconcile_check.py --base http://127.0.0.1:14600
  python3 scripts/lt04_reconcile_check.py --base http://127.0.0.1:14603   # docker compose 映射口
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def http_json(method: str, url: str, token: str | None = None, body: dict | None = None,
              timeout: float = 30.0):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["X-Leathertan-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw.decode("utf-8", "replace")}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="LT04 结案键×鼓跨表联查双写对账")
    p.add_argument("--base", default="http://127.0.0.1:14600")
    p.add_argument("--user", default="dispatcher")
    p.add_argument("--password", default="leathertan")
    p.add_argument("--timeout", type=float, default=30.0)
    p.add_argument("--json", action="store_true", help="只打印对账 JSON")
    args = p.parse_args(argv)

    st, login = http_json("POST", args.base.rstrip("/") + "/api/login",
                          body={"username": args.user, "password": args.password},
                          timeout=args.timeout)
    if st != 200 or not login.get("token"):
        print(f"[FATAL] 登录失败 HTTP {st}: {login}")
        return 2
    token = login["token"]

    st, rec = http_json("GET", args.base.rstrip("/") + "/api/lt04/reconcile",
                        token=token, timeout=args.timeout)
    if st != 200:
        print(f"[FATAL] 对账接口失败 HTTP {st}: {rec}")
        return 2

    if args.json:
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0 if rec.get("balanced") else 1

    print("=" * 78)
    print("LT04 结案键 × 鼓跨表联查 · 双写对账")
    print("=" * 78)
    print(f"生成时间：{rec.get('generated_at')}")
    print(f"规则：{rec.get('rule')}")
    badge = "✅ BALANCED（双写一致）" if rec.get("balanced") else "⛔ UNBALANCED（存在硬违例）"
    print(f"总判定：{badge}")
    if rec.get("issues"):
        print(f"全局问题码：{', '.join(rec['issues'])}")

    dw = rec.get("dual_write", {})
    print("\n— 双写计数 —")
    for label, key in [
        ("结案键 close_stamp 数", "closure_keys"),
        ("已收口血缘集合", "closed_lineage_lots"),
        ("正式鼓总数 tan_drum", "formal_drums_total"),
        ("收口血缘上的正式鼓（配对）", "formal_drums_on_closed_lineage"),
        ("未收口血缘上的正式鼓（违例）", "formal_drums_on_unclosed_lineage"),
        ("候场心愿", "wish_total"),
        ("影子凭证总数", "shadow_total"),
        ("影子历史只读层", "shadow_history_total"),
        ("拒因流水", "refusal_total"),
        ("槽位占用针", "pin_total"),
        ("缺针槽位", "pins_missing_for_pickles"),
        ("无上游槽历史种子鼓(信息项)", "formal_drums_unlinked_legacy"),
    ]:
        print(f"  {label:<28}: {dw.get(key)}")

    print("\n— 结案键 ↔ 正式鼓配对 —")
    pairs = dw.get("matched_pairs") or []
    if not pairs:
        print("  （暂无配对：收口槽血缘内尚无正式鼓）")
    for p_ in pairs:
        print(f"  {p_.get('closure_key')} | {p_.get('pickle_no')} | {p_.get('hide_lot')} "
              f"-> {p_.get('drum_no')} ({p_.get('drum_status')})")

    print("\n— 逐槽台账 —")
    bad = 0
    for s in rec.get("slots", []):
        flag = "OK " if s.get("ledger_status") == "balanced" else "BAD"
        if s.get("ledger_status") != "balanced":
            bad += 1
        lamp = "绿" if s.get("closed") else "红"
        print(f"  [{flag}] {s.get('pickle_no'):<24} 灯={lamp} "
              f"closed={s.get('closed')} pin={s.get('pin_state')} "
              f"formal={s.get('formal_drum_count')} wish/shadow={s.get('wish_count')}/{s.get('shadow_count')} "
              f"refuse={s.get('refusal_count')}")
        for issue in s.get("issues", []):
            print(f"           ↳ 问题码 {issue}")

    print("\n" + "-" * 78)
    elapsed_note = "对账脚本执行完成"
    print(f"耗时自检：{elapsed_note}；退出码口径：balanced={rec.get('balanced')} "
          f"bad_slots={bad}")
    return 0 if rec.get("balanced") and bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
