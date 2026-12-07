#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LT04 交付物 · 结案前鼓并发双请求脚本（pre-closure drum dual-request）。

场景（对应 tests/test_lt04_drumduel.py::test_d2_http_dual_requests_against_register_endpoint）：

  1. 两名鼓工在两个工位分别登录（两个独立 dispatcher 会话令牌）；
  2. 脚本经 API 建一个「未收口浸酸槽」（status=试酸、无 close_stamp、占用针 occupied）；
  3. 用 Barrier 让两个工位在同一瞬间对**同一占槽** POST /api/drums/register，
     各自携带不同的申请鼓次号；
  4. 验收（督导勾选四条之④ + 甲形态零增鼓档）：
       - 两请求均 HTTP 409 且 refuse_code = LT04-PICKLE-UNCLOSED；
       - 两个申请鼓次号都没有进入正式 tan_drum（GET /api/drums 查无）；
       - 占灯板该槽仍 red / pin_state=occupied / formal_drum_count=0 / wish_count=2；
       - /api/lt04/reconcile 全局 balanced=true，该槽台账无违例；
       - 只读账号 observer 的写请求被 403 拒绝。
  5. 打印结构化报告；任一断言失败以退出码 1 结束。

仅使用 Python 标准库。用法：
  python3 scripts/lt04_drum_dual_request.py --base http://127.0.0.1:14600
  python3 scripts/lt04_drum_dual_request.py [--user dispatcher] [--password leathertan]
                                            [--tag RUN01] [--timeout 30] [--no-observer]
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

REFUSE_UNCLOSED = "LT04-PICKLE-UNCLOSED"
REFUSE_FORBIDDEN = 403


class HttpError(Exception):
    def __init__(self, status: int, data: dict):
        super().__init__(f"HTTP {status}: {data}")
        self.status = status
        self.data = data


class Client:
    """极小 JSON HTTP 客户端：令牌走 X-Leathertan-Token（与 Cookie 等价）。"""

    def __init__(self, base: str, token: str | None = None, timeout: float = 30.0):
        self.base = base.rstrip("/")
        self.token = token
        self.timeout = timeout

    def request(self, method: str, path: str, body: dict | None = None):
        url = self.base + path
        raw_body = None
        headers = {"Accept": "application/json"}
        if body is not None:
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if self.token:
            headers["X-Leathertan-Token"] = self.token
        req = urllib.request.Request(url, data=raw_body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            data = {"_raw": raw.decode("utf-8", "replace")}
        return status, data

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body: dict):
        return self.request("POST", path, body)


class Report:
    def __init__(self):
        self.lines: list[str] = []
        self.checks: list[tuple[str, bool, str]] = []

    def section(self, title: str) -> None:
        line = "\n" + "=" * 72 + f"\n{title}\n" + "=" * 72
        print(line)
        self.lines.append(line)

    def info(self, msg: str) -> None:
        print(f"  · {msg}")
        self.lines.append(f"  · {msg}")

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append((name, bool(ok), detail))
        mark = "PASS" if ok else "FAIL"
        line = f"[{mark}] {name}" + (f" — {detail}" if detail else "")
        print(line)
        self.lines.append(line)
        return bool(ok)

    def summary(self) -> int:
        passed = sum(1 for _, ok, _ in self.checks if ok)
        total = len(self.checks)
        line = "-" * 72 + f"\n耗时自检：脚本断言 {passed}/{total} 通过；"
        print(line)
        self.lines.append(line)
        return 0 if passed == total else 1


def wait_for_server(base: str, timeout: float, rep: Report) -> Client:
    """等待 /login 页面可访问（服务可能刚启动）。"""
    deadline = time.time() + timeout
    last_err = ""
    while time.time() < deadline:
        try:
            c = Client(base, timeout=5.0)
            status, _ = c.get("/login")
            if status == 200:
                rep.info(f"服务就绪：{base}（GET /login → 200）")
                return c
            last_err = f"status={status}"
        except Exception as exc:  # 连接拒绝等
            last_err = str(exc)
            time.sleep(0.5)
    raise SystemExit(f"服务在 {timeout}s 内未就绪：{base}（{last_err}）。请先启动后端，例如：\n"
                      f"  cd backend && LEATHERTAN_PORT=14600 /tmp/lt04venv/bin/python -m uvicorn main:create_app --host 127.0.0.1 --port 14600")


def login(base: str, username: str, password: str, rep: Report, label: str,
          timeout: float = 30.0) -> Client:
    c = Client(base, timeout=timeout)
    st, data = c.post("/api/login", {"username": username, "password": password})
    if st != 200 or not data.get("token"):
        raise SystemExit(f"登录失败（{label} {username}）：HTTP {st} {data}")
    c.token = data["token"]
    rep.info(f"{label} 登录成功：user={data.get('user', {}).get('username')} "
             f"role={data.get('user', {}).get('role')} token={c.token[:10]}…")
    return c


def run_dual(args: argparse.Namespace) -> int:
    rep = Report()
    started = time.time()
    tag = args.tag or (datetime.now().strftime("%m%d%H%M%S") + "-" + secrets.token_hex(2))
    slot = f"PICK-DUAL-{tag}"
    lot = f"HIDE-DUAL-{tag}"
    drum_a = f"DRUM-DUAL-A-{tag}"
    drum_b = f"DRUM-DUAL-B-{tag}"

    rep.section(f"LT04 结案前鼓并发双请求 · tag={tag}")
    rep.info(f"目标服务：{args.base}；并发模型：Barrier(2) + 两个独立 dispatcher 会话")

    wait_for_server(args.base, args.wait_ready, rep)
    worker_a = login(args.base, args.user, args.password, rep, "工位A", args.timeout)
    worker_b = login(args.base, args.user, args.password, rep, "工位B", args.timeout)

    # 1) 造一个未收口浸酸槽（建槽即立 occupied 占用针）
    rep.section("步骤 1 · 建立未收口浸酸槽（结案灯红）")
    st, data = worker_a.post("/api/pickles", {
        "pickle_no": slot,
        "hide_lot": lot,
        "ph": 3.12,
        "status": "试酸",
        "note": f"LT04 双请求脚本夹具 {tag}：未收口、槽位仍占、结案灯红",
    })
    pickle_id = (data.get("item") or {}).get("id")
    rep.check("创建未收口浸酸槽 HTTP 200", st == 200 and pickle_id is not None, f"status={st} id={pickle_id}")
    if st != 200:
        rep.info(f"响应：{json.dumps(data, ensure_ascii=False)}")
        return rep.summary()

    # 2) 双工位同时抢登同一占槽
    rep.section("步骤 2 · Barrier 放行，双工位并发 POST /api/drums/register")
    barrier = threading.Barrier(2)
    results: list[dict] = [None, None]
    timing: list[float] = [0.0, 0.0]

    def worker(idx: int, client: Client, drum_no: str, name: str) -> None:
        barrier.wait(timeout=30)
        t0 = time.time()
        status, body = client.post("/api/drums/register", {
            "pickle_no": slot,
            "slot_key": slot,
            "hide_lot": lot,
            "drum_no": drum_no,
            "chrome_pct": 3.65,
            "status": "待开",
            "note": f"双请求脚本 {name} 抢登",
        })
        timing[idx] = time.time() - t0
        results[idx] = {"worker": name, "drum_no": drum_no, "status": status, "body": body}

    ta = threading.Thread(target=worker, args=(0, worker_a, drum_a, "鼓工A"), name="dual-worker-A")
    tb = threading.Thread(target=worker, args=(1, worker_b, drum_b, "鼓工B"), name="dual-worker-B")
    t_start = time.time()
    ta.start(); tb.start()
    ta.join(timeout=45); tb.join(timeout=45)
    wall = time.time() - t_start
    rep.check("两个并发线程均在超时前结束", not ta.is_alive() and not tb.is_alive(), f"wall={wall:.2f}s")

    for idx, r in enumerate(results):
        if r is None:
            rep.check("并发响应完整", False, "某工位无响应")
            continue
        rep.info(f"{r['worker']} 申请 {r['drum_no']} → HTTP {r['status']}，"
                 f"拒因码={r['body'].get('refuse_code')}，耗时 {timing[idx]:.3f}s，"
                 f"wish={ (r['body'].get('detail') or {}).get('wish_no') }，"
                 f"SD={ (r['body'].get('detail') or {}).get('draft_drum_no') }")

    # 3) 双响应必须都是 409 + 同一拒因码
    rep.section("步骤 3 · 督导核对①②：双拒同一码，申请号不抬头")
    for r in results:
        if not r:
            continue
        rep.check(f"{r['worker']} 返回 409", r["status"] == 409, f"status={r['status']}")
        rep.check(f"{r['worker']} 拒因码={REFUSE_UNCLOSED}",
                  r["body"].get("refuse_code") == REFUSE_UNCLOSED,
                  f"got={r['body'].get('refuse_code')}")
        d = r["body"].get("detail") or {}
        rep.check(f"{r['worker']} 切流上下文完整（wish/SD）",
                  bool(d.get("wish_no")) and str(d.get("draft_drum_no", "")).startswith("SD-"),
                  f"wish={d.get('wish_no')} draft={d.get('draft_drum_no')}")

    # 4) 正式鼓主表：两个申请号都不得入账
    rep.section("步骤 4 · 正式鼓档 tan_drum 零增（主区计数冻结）")
    st, drums_data = worker_a.get("/api/drums")
    formal = drums_data.get("items") or []
    requested = {drum_a, drum_b}
    leaked_nos = [d.get("drum_no") for d in formal if d.get("drum_no") in requested]
    lot_drums = [d for d in formal if d.get("hide_lot") == lot]
    rep.check("两个申请鼓次号均未成为正式 tan_drum 鼓号", not leaked_nos, f"leaked={leaked_nos}")
    rep.check(f"血缘 {lot} 下正式鼓为 0（至多一笔口径下本门为零）", len(lot_drums) == 0,
              f"count={len(lot_drums)}")

    # 5) 占灯板：仍红、针 occupied、计数投影正确
    rep.section("步骤 5 · 槽位占用针 / 酸槽占灯投影")
    st, occ = worker_a.get("/api/pickles/occupancy")
    slot_view = next((s for s in occ.get("slots", []) if s.get("slot_key") == slot), None)
    rep.check("占灯板能找到本槽", slot_view is not None, f"slots={len(occ.get('slots', []))}")
    if slot_view:
        rep.check("结案灯仍红（未收口）", slot_view.get("lamp") == "red" and slot_view.get("closed") is False,
                  f"lamp={slot_view.get('lamp')}")
        rep.check("槽位占用针停在 occupied", slot_view.get("pin_state") == "occupied",
                  f"pin_state={slot_view.get('pin_state')}")
        rep.check("详情卡最近拒因码已回写", slot_view.get("last_refuse_code") == REFUSE_UNCLOSED,
                  f"last_refuse_code={slot_view.get('last_refuse_code')}")
        rep.check("正式鼓计数冻结为 0", slot_view.get("formal_drum_count") == 0,
                  f"formal_drum_count={slot_view.get('formal_drum_count')}")
        rep.check("两次抢登各沉一条候场心愿（wish_count=2，均在切流层）",
                  slot_view.get("wish_count") == 2, f"wish_count={slot_view.get('wish_count')}")

    # 6) 跨表双写对账
    rep.section("步骤 6 · 结案键 × 鼓跨表联查双写对账")
    st, rec = worker_a.get("/api/lt04/reconcile")
    rep.check("对账接口 200", st == 200, f"status={st}")
    rep.check("全局 balanced=true（无未收口正式鼓/断链/撞号）", rec.get("balanced") is True,
              f"issues={rec.get('issues')}")
    rec_slot = next((s for s in rec.get("slots", []) if s.get("slot_key") == slot), None)
    if rec_slot:
        rep.check("本槽台账 balanced 且无 LT04-UNCLOSED-FORMAL-DRUM",
                  rec_slot.get("ledger_status") == "balanced" and not rec_slot.get("issues"),
                  f"ledger={rec_slot.get('ledger_status')} issues={rec_slot.get('issues')}")
    dw = rec.get("dual_write") or {}
    rep.info(f"双写汇总：closure_keys={dw.get('closure_keys')} "
             f"formal_total={dw.get('formal_drums_total')} "
             f"formal_on_unclosed={dw.get('formal_drums_on_unclosed_lineage')} "
             f"wishes={dw.get('wish_total')} shadows={dw.get('shadow_total')} "
             f"refusals={dw.get('refusal_total')} pins={dw.get('pin_total')}")

    # 7) 只读账号不得写
    if not args.no_observer:
        rep.section("步骤 7 · 只读账号 observer 写口 403")
        obs = login(args.base, "observer", args.password, rep, "只读工位", args.timeout)
        st, data = obs.post("/api/drums/register", {
            "pickle_no": slot, "slot_key": slot, "hide_lot": lot,
            "drum_no": f"DRUM-OBS-{tag}", "chrome_pct": 3.0,
        })
        rep.check("observer 并发写被 403 拒绝", st == REFUSE_FORBIDDEN, f"status={st} data={data.get('error')}")

    rep.section("报告")
    rep.info(f"总耗时 {time.time() - started:.2f}s（并发双请求墙钟 {wall:.2f}s）")
    rc = rep.summary()
    print(f"\n机器可读结论：tag={tag} slot={slot} lot={lot} "
          f"balanced={rec.get('balanced') if 'rec' in locals() else '?'} exit={rc}")
    return rc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LT04 结案前鼓并发双请求脚本（纯标准库）")
    p.add_argument("--base", default="http://127.0.0.1:14600",
                   help="后端地址（容器 compose 映射为 http://127.0.0.1:14603）")
    p.add_argument("--user", default="dispatcher")
    p.add_argument("--password", default="leathertan")
    p.add_argument("--tag", default="", help="本次运行唯一标记；缺省用时间戳+随机串")
    p.add_argument("--wait-ready", type=float, default=30.0, help="等待服务就绪秒数")
    p.add_argument("--timeout", type=float, default=30.0, help="单次 HTTP 超时秒数")
    p.add_argument("--no-observer", action="store_true", help="跳过 observer 403 检查")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run_dual(args)
    except SystemExit as exc:
        print(f"\n[FATAL] {exc}")
        return 2
    except KeyboardInterrupt:
        print("\n[INTERRUPT]")
        return 130


if __name__ == "__main__":
    sys.exit(main())
