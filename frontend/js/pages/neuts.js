/* 皮革鞣制台 · 中和复鞣（LT04：标尺侧栏假绿守卫 / 挂靠名单留空 / 可绑正式鼓） */
(function () {
  const api = "/api/neuts";
  const title = "中和复鞣";

  function statsHtml(b) {
    const tiles = [
      { n: b.red_count, cap: "红灯占槽（禁渗透）", cls: "red" },
      { n: b.green_count, cap: "绿灯可挂靠", cls: "green" },
      { n: b.amber_count, cap: "黄灯已收口无鼓", cls: "amber" },
      { n: b.bindable_drums.length, cap: "可绑正式鼓", cls: "gold" },
      { n: b.affiliation_list.length, cap: "已挂中和记录", cls: "gold" }
    ];
    return tiles.map(t => `<div class="stat-tile ${t.cls}"><span class="num">${t.n}</span><span class="cap">${t.cap}</span></div>`).join("");
  }

  function slotCardHtml(s) {
    const issues = (s.issues || []).length
      ? `<ul class="issue-list">${s.issues.map(i => `<li>${LT.codeChip(i.code)} ${LT.esc(i.text)}</li>`).join("")}</ul>`
      : "";
    const drums = s.formal_drums.length
      ? s.formal_drums.map(d => `<span class="ref-tag formal">${LT.esc(d.drum_no)} <span class="muted">(${LT.esc(d.status)})</span></span>`).join(" ")
      : `<span class="muted">无正式鼓</span>`;
    let affil;
    if (s.permeable) {
      affil = s.affiliations.length
        ? `<ul class="affil-list">${s.affiliations.map(a =>
            `<li><span class="ref-tag formal">${LT.esc(a.neut_no)}</span> 挂 ${LT.esc(a.drum_no)} · retan=${LT.esc(a.retan_pct)}% · ${LT.esc(a.status)}</li>`).join("")}</ul>`
        : `<p class="muted" style="margin:4px 0">挂靠名单为空（绿灯槽，尚无中和记录）。</p>`;
    } else {
      affil = `<p class="muted" style="margin:4px 0">🔒 中和挂靠名单留空（affiliation_count=0）：${LT.esc(s.reason_text)}。候场心愿/SD-影子不得挂靠。</p>`;
    }
    return `
    <div class="slot-card ${s.lamp}">
      <h3>
        <span>${LT.lamp(s.lamp)} ${LT.esc(s.pickle_no)}</span>
        ${LT.chip(s.status, s.lamp === "green" ? "ok" : s.lamp === "amber" ? "warn" : "warn")}
      </h3>
      <dl class="kv">
        <dt>血缘 hide_lot</dt><dd>${LT.esc(s.hide_lot)}</dd>
        <dt>收口戳</dt><dd>${s.close_stamp ? `<span class="ref-tag formal">${LT.esc(s.close_stamp)}</span>` : LT.codeChip("无收口戳")}</dd>
        <dt>标尺判定</dt><dd>${s.reason_code ? LT.codeChip(s.reason_code) + " " : ""}${LT.esc(s.reason_text)}</dd>
        <dt>血缘正式鼓</dt><dd style="display:flex;gap:6px;flex-wrap:wrap">${drums}</dd>
      </dl>
      ${issues}
      <div><b style="font-size:13px">中和挂靠名单（${s.affiliation_count}）</b>${affil}</div>
    </div>`;
  }

  function renderDatalist(b) {
    const dl = document.getElementById("bindable-drum-list");
    dl.innerHTML = b.bindable_drums.map(d =>
      `<option value="${LT.esc(d.drum_no)}">${LT.esc(d.pickle_no)} / ${LT.esc(d.hide_lot)} / ${LT.esc(d.close_stamp || "")}</option>`
    ).join("");
  }

  async function loadSidebar() {
    const b = await LT.get("/api/neuts/sidebar");
    document.getElementById("sidebar-rule").textContent = b.rule;
    document.getElementById("sidebar-stats").innerHTML = statsHtml(b);
    const box = document.getElementById("sidebar-board");
    box.innerHTML = `<div class="slot-grid">${b.slots.map(slotCardHtml).join("")}</div>`;
    renderDatalist(b);
    const ex = document.getElementById("shadow-excluded");
    ex.innerHTML = b.shadow_refs_excluded.length
      ? `🚫 已排除的非正规引用（影子/心愿层，禁止进入挂靠候选）：${b.shadow_refs_excluded.map(n => `<span class="ref-tag shadow">${LT.esc(n)}</span>`).join(" ")}`
      : `🚫 影子引用排除清单：当前无 SD- 影子号混入挂靠候选（收口前后两套鼓引用不混读）。`;
    return b;
  }

  async function refreshBase() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "neut_no", "drum_no", "retan_pct", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function refreshAll() {
    await refreshBase();
    await loadSidebar();
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refreshAll().catch((e) => LT.flash(e, true));
    document.getElementById("btn-sidebar-refresh").onclick = () => loadSidebar().catch((e) => LT.flash(e, true));

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const data = await LT.post(api, body);
        LT.flash(`中和记录 ${data.item.neut_no} 已挂靠 ${data.item.drum_no}`, false);
        e.target.reset();
        await refreshAll();
      } catch (ex) {
        LT.flash(ex.refuseCode ? `[${ex.refuseCode}] ${ex.message}` : ex, true);
        await loadSidebar().catch(() => {});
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
