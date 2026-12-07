/* 皮革鞣制台 · 染色加脂（LT04：配料绑定板——不预绑未收口槽） */
(function () {
  const api = "/api/dyes";
  const title = "染色加脂";

  async function loadBindingBoard() {
    const b = await LT.get("/api/dyes/bindings");
    document.getElementById("binding-rule").textContent = b.rule;
    document.getElementById("binding-stats").innerHTML =
      `<div class="stat-tile green"><span class="num">${b.bindable_count}</span><span class="cap">可绑正式鼓</span></div>` +
      `<div class="stat-tile red"><span class="num">${b.blocked_count}</span><span class="cap">阻断槽</span></div>`;

    const bindable = document.getElementById("bindable-board");
    if (!b.bindable_drums.length) {
      bindable.innerHTML = `<div class="empty-note">暂无可绑鼓：还没有「已收口槽血缘内的正式 tan_drum」。</div>`;
    } else {
      bindable.innerHTML = `<table class="tight"><thead><tr><th>正式鼓次号</th><th>浸酸槽</th><th>血缘</th><th>收口戳（结案键）</th></tr></thead><tbody>` +
        b.bindable_drums.map(d => `<tr>
          <td><span class="ref-tag formal">${LT.esc(d.drum_no)}</span></td>
          <td>${LT.esc(d.pickle_no)}</td>
          <td>${LT.esc(d.hide_lot)}</td>
          <td class="mono" style="font-size:11px">${LT.esc(d.close_stamp)}</td>
        </tr>`).join("") + `</tbody></table>`;
    }

    const blocked = document.getElementById("blocked-board");
    if (!b.blocked_slots.length) {
      blocked.innerHTML = `<div class="empty-note">所有浸酸槽均已收口，无阻断槽。</div>`;
    } else {
      blocked.innerHTML = b.blocked_slots.map(s => `
        <div class="slot-card red" style="margin-bottom:10px">
          <h3><span>${LT.lamp("red")} ${LT.esc(s.pickle_no)}</span>${LT.codeChip(s.reason_code)}</h3>
          <dl class="kv">
            <dt>血缘</dt><dd>${LT.esc(s.hide_lot)}</dd>
            <dt>槽键</dt><dd class="mono">${LT.esc(s.slot_key)}</dd>
            <dt>血缘内正式鼓</dt><dd>${s.formal_drum_count}（${s.formal_drum_count > 0 ? "偷登漏网，对账违例" : "0，候场仅心愿/影子"}）</dd>
            <dt>判定</dt><dd>${LT.esc(s.reason_text)}</dd>
          </dl>
        </div>`).join("");
    }

    document.getElementById("dye-bindable-list").innerHTML = b.bindable_drums.map(d =>
      `<option value="${LT.esc(d.drum_no)}">${LT.esc(d.pickle_no)} / ${LT.esc(d.hide_lot)}</option>`
    ).join("");
    return b;
  }

  async function refreshBase() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "dye_no", "drum_no", "fat_pct", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function refreshAll() {
    await refreshBase();
    await loadBindingBoard();
  }

  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refreshAll().catch((e) => LT.flash(e, true));
    document.getElementById("btn-bind-refresh").onclick = () => loadBindingBoard().catch((e) => LT.flash(e, true));

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const data = await LT.post(api, body);
        LT.flash(`染色配料 ${data.item.dye_no} 已绑定 ${data.item.drum_no}`, false);
        e.target.reset();
        await refreshAll();
      } catch (ex) {
        LT.flash(ex.refuseCode ? `[${ex.refuseCode}] ${ex.message}` : ex, true);
        await loadBindingBoard().catch(() => {});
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
