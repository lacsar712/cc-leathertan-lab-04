/* 皮革鞣制台 · 鞣制转鼓（LT04：候场分镜 / 铬浴补水线 / 影子分层 / 正式主区冻结） */
(function () {
  const api = "/api/drums";
  const title = "鞣制转鼓";
  let sortMode = "seq";
  let shadowLayer = "history";

  function waitingStatsHtml(b) {
    const reds = b.items.filter(i => i.lamp === "red").length;
    const greens = b.items.filter(i => i.lamp === "green").length;
    const tiles = [
      { n: b.total, cap: "候场心愿总数", cls: "gold" },
      { n: b.active, cap: "仍在候场", cls: "amber" },
      { n: reds, cap: "对应占槽红灯", cls: "red" },
      { n: greens, cap: "对应已收口（已归档）", cls: "green" }
    ];
    return tiles.map(t => `<div class="stat-tile ${t.cls}"><span class="num">${t.n}</span><span class="cap">${t.cap}</span></div>`).join("");
  }

  function shotHtml(i) {
    const formalWarn = i.formal_drum_count > 0
      ? `<span class="chip warn" title="未收口血缘内出现正式鼓，跨表对账将标 LT04-UNCLOSED-FORMAL-DRUM">血缘内正式鼓 ×${i.formal_drum_count}（异常）</span>`
      : `<span class="chip ok">正式鼓 ×0（主区未被占用）</span>`;
    return `
    <div class="shot ${i.lamp}">
      <div class="seq">${LT.esc(i.seq)}</div>
      <div class="shot-body">
        <div class="shot-title">
          ${LT.lamp(i.lamp)}
          <b>${LT.esc(i.pickle_no || i.slot_key)}</b>
          <span class="muted">槽键 ${LT.esc(i.slot_key)} · 血缘 ${LT.esc(i.hide_lot || "—")}</span>
          ${LT.chip(i.status, i.status === "候场" ? "warn" : "ok")}
          ${formalWarn}
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:4px 0">
          <span class="muted" style="font-size:12px">申请鼓次号（不抬头）：</span>
          <span class="ref-tag requested">${LT.esc(i.drum_no_requested || "（未填）")}</span>
          <span class="muted" style="font-size:12px">候场心愿：</span>
          <span class="ref-tag shadow">${LT.esc(i.wish_no)}</span>
          <span class="muted" style="font-size:12px">影子凭证：</span>
          <span class="ref-tag shadow">${LT.esc(i.draft_drum_no || "SD-?")}</span>
        </div>
        <div class="muted" style="font-size:12px">
          铬浴补水估算 chrome=${LT.esc(i.chrome_pct)}%（仅备浴估算，非正式铬耗） · 登记人 ${LT.esc(i.actor)} · ${LT.esc(i.created_at)}
          ${i.refuse_code ? " · 拒因 " + LT.codeChip(i.refuse_code) : ""}
        </div>
      </div>
    </div>`;
  }

  function renderChromeLine(items) {
    const box = document.getElementById("chrome-line");
    const groups = new Map();
    items.forEach((i) => {
      const k = i.slot_key;
      if (!groups.has(k)) groups.set(k, { slot: i, chromes: [] });
      const g = groups.get(k);
      const v = Number(i.chrome_pct);
      if (!Number.isNaN(v) && v > 0) g.chromes.push(v);
    });
    if (!groups.size) {
      box.innerHTML = `<div class="empty-note">暂无铬浴补水估算。未收口槽上的抢登请求会在此按槽汇总影子铬量，且不会写入正式鼓 chrome_pct。</div>`;
      return;
    }
    box.innerHTML = `<div class="slot-grid">` + [...groups.values()].map((g) => {
      const arr = g.chromes;
      const sum = arr.reduce((a, b) => a + b, 0);
      const avg = arr.length ? (sum / arr.length).toFixed(2) : "—";
      const max = arr.length ? Math.max(...arr).toFixed(2) : "—";
      return `<div class="cross-line">
        <div>${LT.lamp(g.slot.lamp)} <b>${LT.esc(g.slot.pickle_no || g.slot.slot_key)}</b> <span class="muted">· ${LT.esc(g.slot.hide_lot || "")}</span></div>
        <div class="kv" style="grid-template-columns:110px 1fr">
          <dt>补水估算笔数</dt><dd>${arr.length}</dd>
          <dt>合计 / 均值 / 峰值 %</dt><dd class="mono">${sum.toFixed(2)} / ${avg} / ${max}</dd>
          <dt>记账层级</dt><dd><span class="ref-tag shadow">drum_shadow（SD-）</span> <span class="muted">不进 tan_drum</span></dd>
        </div>
      </div>`;
    }).join("") + `</div>`;
  }

  async function loadWaiting() {
    const b = await LT.get(`/api/drums/waiting?sort=${sortMode}`);
    document.getElementById("waiting-rule").textContent = b.rule;
    document.getElementById("waiting-stats").innerHTML = waitingStatsHtml(b);
    document.getElementById("waiting-sort-state").textContent = `当前排序：${b.sort === "seq_desc" ? "序号降序" : "序号升序"}（排序不参与灯色判定）`;
    const box = document.getElementById("waiting-board");
    if (!b.items.length) {
      box.innerHTML = `<div class="empty-note">候场分镜空场：没有未收口槽上的抢登心愿。可在「软化浸酸」页对红灯槽点「登记转鼓」制造一次被门闩挡回的抢登。</div>`;
    } else {
      box.innerHTML = b.items.map(shotHtml).join("");
    }
    renderChromeLine(b.items);
    return b;
  }

  function shadowTableHtml(b) {
    if (!b.items.length) {
      return `<div class="empty-note">${b.layer === "history"
        ? "历史层暂无归档影子：浸酸槽收口后，其 SD- 影子凭证会自动转入本只读层。"
        : "影子草稿层为空：当前没有未收口槽上的活动影子凭证。"}</div>`;
    }
    const ro = b.read_only ? `<span class="chip ok">只读</span>` : `<span class="chip warn">活动草稿</span>`;
    return `<div class="lt04-toolbar"><span>${b.title}</span>${ro}<span class="muted">共 ${b.total} 条</span></div>
      <table class="tight"><thead><tr>
        <th>影子凭证号</th><th>影子鼓号(SD-)</th><th>心愿id</th><th>槽位</th><th>血缘</th><th>chrome估算</th><th>层级/状态</th><th>操作人</th><th>创建/归档</th>
      </tr></thead><tbody>` +
      b.items.map(s => `<tr>
        <td class="ref-tag shadow">${LT.esc(s.shadow_no)}</td>
        <td><span class="ref-tag shadow">${LT.esc(s.draft_drum_no)}</span></td>
        <td>${LT.esc(s.wish_id)}</td>
        <td>${LT.esc(s.pickle_no || s.slot_key)}</td>
        <td>${LT.esc(s.hide_lot)}</td>
        <td>${LT.esc(s.chrome_pct)}</td>
        <td>${LT.chip(s.layer, s.layer === "history" ? "ok" : "warn")} ${LT.esc(s.status)}</td>
        <td>${LT.esc(s.actor)}</td>
        <td class="mono" style="font-size:11px">${LT.esc(s.created_at)}${s.archived_at ? "<br/>归档 " + LT.esc(s.archived_at) : ""}</td>
      </tr>`).join("") + `</tbody></table>`;
  }

  async function loadShadows() {
    const b = await LT.get(`/api/drums/shadows?layer=${shadowLayer}`);
    document.getElementById("shadow-board").innerHTML = shadowTableHtml(b);
  }

  async function refreshBase() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "drum_no", "hide_lot", "chrome_pct", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function refreshAll() {
    await refreshBase();
    await loadWaiting();
    await loadShadows();
  }

  function setSort(mode) {
    sortMode = mode;
    document.getElementById("btn-sort-seq").setAttribute("aria-pressed", mode === "seq" ? "true" : "false");
    document.getElementById("btn-sort-desc").setAttribute("aria-pressed", mode === "seq_desc" ? "true" : "false");
    loadWaiting().catch((e) => LT.flash(e, true));
  }

  function setShadowLayer(layer) {
    shadowLayer = layer;
    document.getElementById("tab-shadow-draft").setAttribute("aria-pressed", layer === "shadow" ? "true" : "false");
    document.getElementById("tab-shadow-history").setAttribute("aria-pressed", layer === "history" ? "true" : "false");
    loadShadows().catch((e) => LT.flash(e, true));
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refreshAll().catch((e) => LT.flash(e, true));
    document.getElementById("btn-waiting-refresh").onclick = () =>
      Promise.all([loadWaiting(), loadShadows(), refreshBase()]).catch((e) => LT.flash(e, true));
    document.getElementById("btn-sort-seq").onclick = () => setSort("seq");
    document.getElementById("btn-sort-desc").onclick = () => setSort("seq_desc");
    document.getElementById("tab-shadow-draft").onclick = () => setShadowLayer("shadow");
    document.getElementById("tab-shadow-history").onclick = () => setShadowLayer("history");

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const data = await LT.post(api, body);
        LT.flash(`正式鼓 ${data.item.drum_no} 已写入 tan_drum 主区`, false);
        e.target.reset();
        await refreshAll();
      } catch (ex) {
        // 门闩拒绝（409 带 refuse_code）或普通校验错误
        LT.flash(ex.refuseCode ? `[${ex.refuseCode}] ${ex.message}` : ex, true);
        await Promise.all([loadWaiting().catch(() => {}), loadShadows().catch(() => {}), refreshBase().catch(() => {})]);
      }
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
