window.LT = {
  tokenKey: "leathertan_token",
  user: null,
  getToken() { try { return sessionStorage.getItem(this.tokenKey) || ""; } catch (_) { return ""; } },
  setToken(token) {
    try {
      if (token) sessionStorage.setItem(this.tokenKey, token);
      else sessionStorage.removeItem(this.tokenKey);
    } catch (_) {}
  },
  headers(extra) {
    const h = Object.assign({}, extra || {});
    const token = this.getToken();
    if (token) h["X-Leathertan-Token"] = token;
    return h;
  },
  /** HTML 转义：所有后端字段进 innerHTML 前必须过这里。 */
  esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  },
  /** 灯点 + 文案。lamp: red | green | amber。 */
  lamp(lamp, text) {
    const map = {
      red: "红灯 · 占槽未收口",
      green: "绿灯 · 已收口",
      amber: "黄灯 · 已收口但无正式鼓"
    };
    const cls = ["red", "green", "amber"].includes(lamp) ? lamp : "red";
    const label = text || map[cls] || cls;
    return `<span class="lamp lamp-${cls}" title="${this.esc(label)}"></span>` +
      `<span class="lamp-label lamp-${cls}-text">${this.esc(label)}</span>`;
  },
  chip(text, cls) {
    return `<span class="chip ${this.esc(cls || "")}">${this.esc(text)}</span>`;
  },
  /** 结构化拒因码小牌。 */
  codeChip(code, ok) {
    return `<span class="code-chip${ok ? " ok-code" : ""}">${this.esc(code || "")}</span>`;
  },
  /** 动态渲染后对观察者禁用写控件（后端仍有 403 兜底）。 */
  applyWriteGuard(root) {
    if (this.user && this.user.role === "dispatcher") return;
    (root || document).querySelectorAll("[data-write-only]").forEach((el) => {
      el.style.opacity = .55;
      const controls = el.matches("input,button,select,textarea") ? [el]
        : el.querySelectorAll("input,button,select,textarea");
      controls.forEach((i) => { i.disabled = true; });
    });
  },
  wireChrome() {
    const btn = document.getElementById("btn-logout");
    if (btn && !btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.onclick = async () => {
        try { await this.post("/api/logout", {}); } catch (_) {}
        this.setToken("");
        location.href = "/login";
      };
    }
  },
  async boot(title) {
    this.wireChrome();
    let me = null;
    try { me = await this.get("/api/me"); } catch (_) { me = null; }
    if (!me || !me.user) { location.href = "/login"; return; }
    this.user = me.user;
    const banner = document.getElementById("session-banner");
    if (banner) banner.textContent = me.user.username + " · " + me.user.role + (title ? " · " + title : "");
    if (me.user.role !== "dispatcher") {
      document.querySelectorAll("[data-write-only]").forEach((el) => {
        el.style.opacity = .5;
        el.querySelectorAll("input,button,select").forEach(i => i.disabled = true);
      });
    }
    this.renderChainHint();
  },
  renderChainHint() {
    const box = document.getElementById("triage-hint");
    if (!box) return;
    this.get("/api/gate/triage").then((data) => {
      if (!data.items || !data.items.length) {
        box.innerHTML = '<span class="chip ok">当前无阻断提示</span>';
        return;
      }
      box.innerHTML = `<p class="muted">共 ${data.count} 条</p><ul>` +
        data.items.slice(0, 12).map(i => `<li><span class="chip warn">${LT.esc(i.kind)}</span> ${LT.esc(i.ref)} · ${LT.esc(i.text)}</li>`).join("") +
        "</ul>";
    }).catch((e) => { box.textContent = e.message || String(e); });
  },
  renderReadiness(el, readiness) {
    if (!el || !readiness) return;
    el.innerHTML = `<p>${LT.esc(readiness.summary_zh || "")}</p>` + (readiness.checks || []).map(c =>
      `<div class="chip ${c.ok ? "ok" : "warn"}">${LT.esc(c.title)}: ${c.ok ? "可继续" : "阻断"}</div> <span class="muted">${LT.esc(c.detail)}</span><br/>`
    ).join("");
  },
  async get(url) {
    const r = await fetch(url, { credentials: "same-origin", headers: this.headers() });
    if (r.status === 401) { this.setToken(""); location.href = "/login"; throw new Error("未登录"); }
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: this.headers({ "Content-Type": "application/json" }),
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const err = new Error(data.error || ("HTTP " + r.status));
      err.status = r.status;
      err.refuseCode = data.refuse_code || "";
      err.detail = data.detail || null;
      err.data = data;
      throw err;
    }
    return data;
  },
  async api(method, url, body) {
    if (method === "GET") return this.get(url);
    const data = await this.post(url, body);
    if (data.token) this.setToken(data.token);
    return data;
  },
  renderTable(el, rows, prefer) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无数据</p>"; return; }
    const keys = prefer && prefer.length ? [...new Set([...prefer, ...Object.keys(rows[0])])] : Object.keys(rows[0]);
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${LT.esc(k)}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => `<td>${LT.esc(r[k])}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
  },
  flash(msg, err) {
    const bar = document.getElementById("flash-bar");
    const text = String(msg && msg.message ? msg.message : msg);
    if (!bar) { alert(text); return; }
    bar.classList.remove("hidden");
    bar.classList.toggle("err", !!err);
    bar.textContent = text;
  }
};
LT.wireChrome();
