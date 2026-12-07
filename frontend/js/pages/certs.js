/* 皮革鞣制台 · 出厂鞣制签（LT04：结案键↔鼓跨表联查双写对账主面） */
(function () {
  const api = "/api/certs";
  const title = "出厂鞣制签";

  function statTiles(dw) {
    const tiles = [
      { n: dw.closure_keys, cap: "结案键(收口戳)", cls: "green" },
      { n: dw.formal_drums_total, cap: "正式鼓总数 tan_drum", cls: "gold" },
      { n: dw.formal_drums_on_closed_lineage, cap: "收口血缘正式鼓配对", cls: "green" },
      { n: dw.formal_drums_on_unclosed_lineage, cap: "未收口血缘正式鼓(违例)", cls: dw.formal_drums_on_unclosed_lineage ? "red" : "gold" },
      { n: dw.wish_total, cap: "候场心愿", cls: "amber" },
      { n: dw.shadow_total, cap: "影子凭证", cls: "amber" },
      { n: dw.shadow_history_total, cap: "影子历史只读", cls: "green" },
      { n: dw.refusal_total, cap: "拒因流水", cls: "red" },
      { n: dw.pin_total, cap: "槽位占用针", cls: "gold" }
    ];
    return tiles.map(t => `<div class="stat-tile ${t.cls}"><span class="num">${t.n}</span><span class="cap">${t.cap}</span></div>`).join("");
  }

  async function loadReconcile() {
    const r = await LT.get("/api/lt04/reconcile");
    document.getElementById("reconcile-rule").textContent = r.rule;
    const badge = document.getElementById("reconcile-badge");
    badge.className = "badge-balanced " + (r.balanced ? "ok" : "bad");
    badge.textContent = r.balanced ? "✅ 双写对账平衡 balanced" : "⛔ 对账发现违例 " + (r.issues || []).length + " 项";
    document.getElementById("reconcile-generated").textContent = "生成于 " + r.generated_at;
    document.getElementById("reconcile-stats").innerHTML = statTiles(r.dual_write);

    document.getElementById("reconcile-issues").innerHTML = (r.issues || []).length
      ? `<div class="refuse-panel"><h4>全局问题码</h4><ul class="issue-list">${r.issues.map(c => `<li>${LT.codeChip(c)}</li>`).join("")}</ul>
         ${r.dual_write.formal_drums_unlinked_legacy.length ? `<p class="muted" style="font-size:12px">无上游槽位的历史种子鼓（信息项，不算违例）：${r.dual_write.formal_drums_unlinked_legacy.map(LT.esc).join("、")}</p>` : ""}
         ${r.dual_write.pins_missing_for_pickles.length ? `<p class="muted" style="font-size:12px">缺针槽位：${r.dual_write.pins_missing_for_pickles.map(LT.esc).join("、")}</p>` : ""}
       </div>`
      : `<div class="ok-panel">全局问题码为空：未收口槽零正式鼓、收口戳齐全、影子/心愿链接完整、无号段撞车。` +
        (r.dual_write.formal_drums_unlinked_legacy.length
          ? ` <span class="muted">（历史无槽种子鼓 ${r.dual_write.formal_drums_unlinked_legacy.length} 笔列为信息项）</span>` : "") +
        `</div>`;

    const pairs = document.getElementById("matched-pairs");
    if (!r.dual_write.matched_pairs.length) {
      pairs.innerHTML = `<div class="empty-note">暂无「收口键 ↔ 正式鼓」配对：收口槽血缘内还没有正式鼓。</div>`;
    } else {
      pairs.innerHTML = `<table class="tight"><thead><tr><th>结案键 close_stamp</th><th>浸酸槽</th><th>血缘 hide_lot</th><th>正式鼓次号</th><th>鼓状态</th><th>鼓建档时间</th></tr></thead><tbody>` +
        r.dual_write.matched_pairs.map(p => `<tr>
          <td class="mono" style="font-size:11px"><span class="ref-tag formal">${LT.esc(p.closure_key)}</span></td>
          <td>${LT.esc(p.pickle_no)}</td>
          <td>${LT.esc(p.hide_lot)}</td>
          <td><span class="ref-tag formal">${LT.esc(p.drum_no)}</span></td>
          <td>${LT.esc(p.drum_status)}</td>
          <td class="mono" style="font-size:11px">${LT.esc(p.drum_created_at)}</td>
        </tr>`).join("") + `</tbody></table>`;
    }

    const ledger = document.getElementById("slot-ledger");
    ledger.innerHTML = `<table class="tight"><thead><tr>
      <th>槽位</th><th>灯</th><th>状态</th><th>收口戳</th><th>针</th><th>拒因码</th><th>正式鼓</th><th>心愿/影子</th><th>流水</th><th>台账</th>
    </tr></thead><tbody>` +
      r.slots.map(s => `<tr>
        <td><b>${LT.esc(s.pickle_no)}</b><br/><span class="muted" style="font-size:11px">${LT.esc(s.slot_key)} · ${LT.esc(s.hide_lot)}</span></td>
        <td>${LT.lamp(s.closed ? "green" : "red")}</td>
        <td>${LT.esc(s.status)}</td>
        <td class="mono" style="font-size:11px">${s.closure_key ? LT.esc(s.closure_key) : "—"}</td>
        <td>${LT.esc(s.pin_state || "—")}</td>
        <td>${s.last_refuse_code ? LT.codeChip(s.last_refuse_code) : "—"}</td>
        <td>${s.formal_drum_count}${s.formal_drums.length ? "<br/>" + s.formal_drums.map(d => `<span class="ref-tag formal">${LT.esc(d.drum_no)}</span>`).join(" ") : ""}</td>
        <td>${s.wish_count} / ${s.shadow_count}</td>
        <td>${s.refusal_count}</td>
        <td>${s.ledger_status === "balanced"
          ? `<span class="chip ok">balanced</span>`
          : `<span class="chip warn">violation</span><ul class="issue-list">${s.issues.map(c => `<li>${LT.codeChip(c)}</li>`).join("")}</ul>`}</td>
      </tr>`).join("") + `</tbody></table>`;

    document.getElementById("reconcile-raw").textContent = JSON.stringify(r, null, 2);
    return r;
  }

  async function refreshBase() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "cert_no", "drum_no", "grade", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function refreshAll() {
    await refreshBase();
    await loadReconcile();
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refreshAll().catch((e) => LT.flash(e, true));
    document.getElementById("btn-reconcile").onclick = () => loadReconcile().catch((e) => LT.flash(e, true));

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const data = await LT.post(api, body);
        LT.flash(`鞣制签 ${data.item.cert_no} 已签发`, false);
        e.target.reset();
        await refreshBase();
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
