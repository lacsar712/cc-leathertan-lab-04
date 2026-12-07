/* 皮革鞣制台 · 软化浸酸（LT04：占灯板 / 详情卡 / 拒因码回写 / 收口戳 / 详情点登记） */
(function () {
  const api = "/api/pickles";
  const title = "软化浸酸";
  let currentId = null;
  let currentCard = null;

  function lampHtml(slot) {
    return LT.lamp(slot.lamp, slot.lamp_text);
  }

  function statsHtml(board) {
    const tiles = [
      { n: board.red_count, cap: "红灯占槽（未收口）", cls: "red" },
      { n: board.green_count, cap: "绿灯已收口", cls: "green" },
      { n: board.slots.length, cap: "酸槽总数", cls: "gold" }
    ];
    return tiles.map(t => `<div class="stat-tile ${t.cls}"><span class="num">${t.n}</span><span class="cap">${t.cap}</span></div>`).join("");
  }

  function occupancyCardHtml(s) {
    const stamp = s.close_stamp
      ? `<dd><span class="ref-tag formal">${LT.esc(s.close_stamp)}</span></dd>`
      : `<dd><span class="code-chip">无收口戳</span></dd>`;
    const refuse = s.last_refuse_code
      ? `<dd>${LT.codeChip(s.last_refuse_code)} <span class="muted">${LT.esc(s.last_refuse_at || "")}</span></dd>`
      : `<dd class="muted">无</dd>`;
    return `
    <div class="slot-card ${s.lamp}" data-slot-id="${s.pickle_id}">
      <h3>
        <span>${lampHtml(s)} ${LT.esc(s.pickle_no)}</span>
        ${LT.chip(s.status, s.closed ? "ok" : "warn")}
      </h3>
      <dl class="kv">
        <dt>血缘 hide_lot</dt><dd>${LT.esc(s.hide_lot)}</dd>
        <dt>占用针</dt><dd>${LT.esc(s.pin_state || "—")} · holder 见针表</dd>
        <dt>收口戳</dt>${stamp}
        <dt>最近拒因码</dt>${refuse}
        <dt>正式鼓 / 候场心愿</dt><dd><b>${s.formal_drum_count}</b> / ${s.wish_count}（正式计数不被候场抬高）</dd>
      </dl>
      <div>
        <button type="button" class="btn-mini btn-ghost" data-act="card" data-id="${s.pickle_id}">详情卡</button>
        <button type="button" class="btn-mini btn-green" data-act="close" data-id="${s.pickle_id}" data-write-only>督导收口</button>
        <button type="button" class="btn-mini btn-danger" data-act="register" data-id="${s.pickle_id}" data-write-only>登记转鼓</button>
      </div>
    </div>`;
  }

  async function loadOccupancy() {
    const board = await LT.get("/api/pickles/occupancy");
    document.getElementById("occupancy-rule").textContent = board.rule + "｜" + board.fake_green_guard;
    document.getElementById("occupancy-stats").innerHTML = statsHtml(board);
    const box = document.getElementById("occupancy-board");
    if (!board.slots.length) {
      box.innerHTML = `<div class="empty-note">尚无浸酸槽。先用下方「本工序写入」建槽（建槽即立槽位占用针，未收口恒红）。</div>`;
      return board;
    }
    box.innerHTML = `<div class="slot-grid">${board.slots.map(occupancyCardHtml).join("")}</div>`;
    LT.applyWriteGuard(box);
    return board;
  }

  function refusalsHtml(card) {
    if (!card.refusals.length) return `<p class="muted">暂无拒因流水。</p>`;
    return `<table class="tight"><thead><tr><th>时间</th><th>拒因码</th><th>操作人</th><th>原因</th><th>请求上下文</th></tr></thead><tbody>` +
      card.refusals.map(r => `<tr>
        <td>${LT.esc(r.created_at)}</td>
        <td>${LT.codeChip(r.refuse_code)}</td>
        <td>${LT.esc(r.actor)}</td>
        <td>${LT.esc(r.reason)}</td>
        <td class="mono">${LT.esc(r.context)}</td>
      </tr>`).join("") + `</tbody></table>`;
  }

  function detailDrumsHtml(card) {
    if (!card.formal_drums.length) {
      return `<p class="muted">该血缘下 <b>tan_drum 正式鼓档为 0</b>（门闩状态下主区计数冻结）。</p>`;
    }
    return `<table class="tight"><thead><tr><th>鼓次号</th><th>chrome%</th><th>状态</th><th>备注</th></tr></thead><tbody>` +
      card.formal_drums.map(d => `<tr><td><span class="ref-tag formal">${LT.esc(d.drum_no)}</span></td><td>${LT.esc(d.chrome_pct)}</td><td>${LT.esc(d.status)}</td><td>${LT.esc(d.note)}</td></tr>`).join("") +
      `</tbody></table>`;
  }

  function detailWishesHtml(card) {
    if (!card.wishes.length) return `<p class="muted">暂无候场心愿。</p>`;
    return `<table class="tight"><thead><tr><th>seq</th><th>候场心愿号</th><th>申请鼓次号</th><th>影子凭证(SD-)</th><th>chrome估算</th><th>状态</th></tr></thead><tbody>` +
      card.wishes.map(w => {
        const sd = w.shadow_id ? `SD-${LT.esc(w.wish_no)}` : "—";
        return `<tr>
          <td>${LT.esc(w.seq)}</td>
          <td class="ref-tag shadow">${LT.esc(w.wish_no)}</td>
          <td><span class="ref-tag requested">${LT.esc(w.drum_no_requested || "（未填）")}</span></td>
          <td><span class="ref-tag shadow">${sd}</span></td>
          <td>${LT.esc(w.chrome_pct)}</td>
          <td>${LT.chip(w.status, w.status === "候场" ? "warn" : "ok")}</td>
        </tr>`;
      }).join("") + `</tbody></table>`;
  }

  function renderDetail(card) {
    currentCard = card;
    currentId = card.pickle.id;
    const s = card.slot;
    document.getElementById("reg-slot-label").value = `${s.pickle_no}（id=${s.pickle_id} · ${s.hide_lot}）`;
    const head = `
      <div class="slot-card ${s.lamp}" style="margin-bottom:12px">
        <h3><span>${lampHtml(s)} ${LT.esc(s.pickle_no)}</span>
          ${LT.chip(s.status, s.closed ? "ok" : "warn")}
          ${s.close_stamp ? LT.codeChip(s.close_stamp, true) : LT.codeChip("NO-CLOSE-STAMP")}
        </h3>
        <dl class="kv">
          <dt>槽位键 slot_key</dt><dd class="mono">${LT.esc(s.slot_key)}</dd>
          <dt>血缘 hide_lot</dt><dd>${LT.esc(s.hide_lot)}</dd>
          <dt>占用针状态</dt><dd>${LT.esc(s.pin_state)}</dd>
          <dt>收口时间</dt><dd>${LT.esc(s.closed_at || "—")}</dd>
          <dt>详情卡拒因码</dt><dd>${s.last_refuse_code ? LT.codeChip(s.last_refuse_code) + " " + LT.esc(s.last_refuse_at || "") : "无"}</dd>
        </dl>
      </div>`;
    document.getElementById("detail-body").innerHTML = `
      ${head}
      <div class="two-col">
        <div>
          <h4>拒因流水（督导②：拒因码回写详情卡）</h4>
          ${refusalsHtml(card)}
        </div>
        <div>
          <h4>血缘正式鼓档 tan_drum</h4>
          ${detailDrumsHtml(card)}
          <h4 style="margin-top:12px">候场心愿 / 影子凭证（乙切流，非正式）</h4>
          ${detailWishesHtml(card)}
        </div>
      </div>`;
  }

  async function loadDetail(id) {
    const card = await LT.get(`/api/pickles/${id}/card`);
    renderDetail(card);
    return card;
  }

  function showRegisterResult(err, data) {
    const box = document.getElementById("register-result");
    if (err && err.refuseCode) {
      const d = err.detail || {};
      box.innerHTML = `<div class="refuse-panel">
        <h4>⛔ 登记被门闩挡回 · ${LT.codeChip(err.refuseCode)}</h4>
        <p style="margin:4px 0">${LT.esc(err.message)}</p>
        <div class="mono">候场心愿：${LT.esc(d.wish_no || "—")}　影子凭证：${LT.esc(d.shadow_no || "—")}　影子鼓号：<span class="ref-tag shadow">${LT.esc(d.draft_drum_no || "—")}</span></div>
        <p class="muted" style="margin:6px 0 0">督导核对①：申请鼓次号未成为正式 tan_drum 鼓号；核对②：拒因码已回写本详情卡。</p>
      </div>`;
    } else if (data && data.ok) {
      box.innerHTML = `<div class="ok-panel"><b>✅ 登记成功</b>：正式鼓次 <span class="ref-tag formal">${LT.esc(data.item.drum_no)}</span> 已写入 tan_drum（槽位已收口，门闩放行）。</div>`;
    } else {
      box.innerHTML = "";
    }
  }

  async function refreshBase() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "pickle_no", "hide_lot", "ph", "status", "close_stamp", "last_refuse_code"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function refreshAll(selectId) {
    await refreshBase();
    const board = await loadOccupancy();
    const want = selectId || currentId || (board.slots.find(s => s.lamp === "red") || board.slots[0] || {}).pickle_id;
    if (want) await loadDetail(want).catch((e) => LT.flash(e, true));
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refreshAll().catch((e) => LT.flash(e, true));
    document.getElementById("btn-occupancy-refresh").onclick = () =>
      loadOccupancy().then(() => currentId && loadDetail(currentId)).catch((e) => LT.flash(e, true));

    // 占灯卡事件委托：详情卡 / 收口 / 登记
    document.getElementById("occupancy-board").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-act]");
      if (!btn) return;
      const id = Number(btn.dataset.id);
      const act = btn.dataset.act;
      try {
        if (act === "card") {
          await loadDetail(id);
          document.querySelector("#detail-body").scrollIntoView({ behavior: "smooth", block: "start" });
        } else if (act === "close") {
          const item = await LT.post(`/api/pickles/${id}/close`, { note: "占灯行督导收口" });
          LT.flash(`收口完成：${item.item.close_stamp}（戳已盖在槽行）`, false);
          document.getElementById("register-result").innerHTML = "";
          await refreshAll(id);
        } else if (act === "register") {
          await loadDetail(id);
          document.getElementById("reg-drum-no").focus();
          document.getElementById("register-form").scrollIntoView({ behavior: "smooth", block: "center" });
        }
      } catch (ex) { LT.flash(ex, true); }
    });

    // 详情卡内登记转鼓 → 专用 409 路由（带 refuse_code）
    document.getElementById("register-form").onsubmit = async (e) => {
      e.preventDefault();
      if (!currentId) { LT.flash("请先在占灯板选择一个酸槽", true); return; }
      const fd = new FormData(e.target);
      const body = {
        pickle_no: currentCard.pickle.pickle_no,
        slot_key: currentCard.slot.slot_key,
        hide_lot: currentCard.pickle.hide_lot,
        drum_no: (fd.get("drum_no") || "").toString().trim(),
        chrome_pct: fd.get("chrome_pct") || 0
      };
      try {
        const data = await LT.post("/api/drums/register", body);
        showRegisterResult(null, data);
        LT.flash("转鼓登记成功（正式鼓档）", false);
        e.target.reset();
        await refreshAll(currentId);
      } catch (ex) {
        showRegisterResult(ex, null);
        LT.flash(ex.message, true);
        await loadOccupancy().catch(() => {});
        await loadDetail(currentId).catch(() => {});
      }
    };

    // 详情卡收口
    document.getElementById("close-form").onsubmit = async (e) => {
      e.preventDefault();
      if (!currentId) { LT.flash("请先在占灯板选择一个酸槽", true); return; }
      const stamp = (new FormData(e.target).get("close_stamp") || "").toString().trim();
      try {
        const data = await LT.post(`/api/pickles/${currentId}/close`, { close_stamp: stamp, note: "详情卡督导收口" });
        LT.flash(`收口完成：${data.item.close_stamp}`, false);
        e.target.reset();
        document.getElementById("register-result").innerHTML =
          `<div class="ok-panel"><b>✅ 收口完成 · 核对③收口戳不离槽</b>：收口戳 <span class="ref-tag formal">${LT.esc(data.item.close_stamp)}</span> 只盖在本浸酸槽行；占用针已释放，候场心愿转「已收口」、SD 影子转只读历史层。此后可在转鼓页登记正式鼓。</div>`;
        await refreshAll(currentId);
      } catch (ex) { LT.flash(ex, true); }
    };

    // 原「本工序写入」建槽表单
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await LT.post(api, body);
        LT.flash(title + "已写入（槽位占用针已立）", false);
        e.target.reset();
        await refreshAll();
      } catch (ex) { LT.flash(ex, true); }
    };

    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await LT.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        LT.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { LT.flash(ex, true); }
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try { await LT.boot(title); await refreshAll(); }
      catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
