// Extensions: browse/search/install Claude plugins, skills and MCP connectors.
window.Ext = (() => {
  const E = { tab: "plugins", q: "", source: "all", cat: "", sel: null, limit: 60, catalog: null, skills: null, mySkills: null, regResults: null };
  const OFFICIAL = ["claude-plugins-official", "anthropic-agent-skills"];
  const root = () => $("#extRoot");
  const srcLabel = m => m === "claude-directory" ? "Claude könyvtár" : m === "claude-plugins-official" ? "Hivatalos" : m === "anthropic-agent-skills" ? "Anthropic skillek" : m;
  const initials = n => (n || "?").replace(/[^a-zA-Z0-9]/g, "").slice(0, 2) || "?";

  async function load(force) {
    if (force || !E.catalog) E.catalog = await api("/api/plugins/catalog");
    if (force || !E.skills) E.skills = await api("/api/plugins/skills");
    if (force || !E.mySkills) E.mySkills = await api("/api/skills");
  }

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Bővítmények</h1><p class="lead">Claude-kompatibilis pluginok, skillek és MCP connectorok. A telepített pluginok skilljei, parancsai, agentjei és MCP szerverei automatikusan elérhetők.</p></div>
        <button class="btn" id="extRefresh" data-ic="refresh">Katalógus frissítése</button></div>
        <div class="tabs" id="extTabs"><button data-t="plugins">Pluginok</button><button data-t="skills">Skillek</button><button data-t="connectors">Connectorok</button><button data-t="installed">Telepítve</button></div>
        <div class="toolbar" id="extBar"></div><div id="extBody"></div>`;
      hydrateIcons(r);
      r.querySelectorAll("#extTabs button").forEach(b => b.onclick = () => { E.tab = b.dataset.t; E.sel = null; E.limit = 60; E.q = ""; draw(); });
      $("#extRefresh").onclick = async () => {
        const b = $("#extRefresh"); b.disabled = true; b.lastChild.textContent = "Frissítés…";
        const res = await api("/api/plugins/refresh", { method: "POST" }).catch(e => ({ error: e.message }));
        b.disabled = false; b.lastChild.textContent = "Katalógus frissítése";
        toast(Object.entries(res).map(([k, v]) => `${srcLabel(k)}: ${String(v).startsWith("error") ? "hiba" : "kész"}`).join(" · "), 4000);
        await load(true); draw();
      };
    }
    root().querySelector("#extBody").innerHTML = '<div class="muted">Betöltés…</div>';
    await load();
    draw();
  }

  function draw() {
    root().querySelectorAll("#extTabs button").forEach(b => b.classList.toggle("on", b.dataset.t === E.tab));
    ({ plugins: drawPlugins, skills: drawSkills, connectors: drawConnectors, installed: drawInstalled })[E.tab]();
  }

  function searchBar(placeholder, extra = "") {
    const bar = $("#extBar");
    bar.innerHTML = `<div class="searchbox">${icon("search", 15)}<input class="inp" id="extQ" placeholder="${placeholder}" value="${esc(E.q)}"></div>${extra}`;
    const q = $("#extQ"); q.oninput = () => { E.q = q.value; E.limit = 60; drawList(); };
    q.focus(); q.setSelectionRange(q.value.length, q.value.length);
  }
  let drawList = () => { };

  // ---------------- plugins ----------------
  function drawPlugins() {
    const cats = [...new Set(E.catalog.map(p => p.category).filter(Boolean))].sort();
    searchBar("Pluginok keresése név vagy leírás alapján",
      `<div class="chips">${[["all", "Mind"], ["official", "Hivatalos"], ["directory", "Claude könyvtár"]].map(([k, l]) => `<button class="chip ${E.source === k ? "on" : ""}" data-s="${k}">${l}</button>`).join("")}</div>
       <select class="inp" id="extCat" style="width:auto"><option value="">Minden kategória</option>${cats.map(c => `<option ${E.cat === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`);
    $("#extBar").querySelectorAll(".chip").forEach(c => c.onclick = () => { E.source = c.dataset.s; drawPlugins(); });
    $("#extCat").onchange = e => { E.cat = e.target.value; drawList(); };
    const body = $("#extBody");
    body.innerHTML = `<div class="ext ${E.sel ? "" : "nodetail"}"><div><div class="faint" id="extCount" style="margin-bottom:6px"></div><div class="list" id="extList"></div></div><div class="detail" id="extDetail" ${E.sel ? "" : "hidden"}></div></div>`;
    drawList = () => {
      const q = E.q.toLowerCase().trim();
      let items = E.catalog.filter(p => !p.missing);
      if (E.source === "official") items = items.filter(p => OFFICIAL.includes(p.marketplace));
      if (E.source === "directory") items = items.filter(p => p.marketplace === "claude-directory");
      if (E.cat) items = items.filter(p => p.category === E.cat);
      if (q) {
        const words = q.split(/\s+/);
        items = items.map(p => { const hay = `${p.name} ${p.title || ""} ${p.description} ${p.category} ${p.author}`.toLowerCase(); const sc = words.reduce((s, w) => s + (hay.includes(w) ? (p.name.toLowerCase().includes(w) ? 3 : 1) : -100), 0); return [sc, p]; })
          .filter(([s]) => s > 0).sort((a, b) => b[0] - a[0]).map(([, p]) => p);
      }
      const missing = E.catalog.filter(p => p.missing);
      $("#extCount").innerHTML = `${items.length} plugin` + (missing.length ? ` · <a href="#" id="getMissing">${missing.map(m => srcLabel(m.marketplace)).join(", ")} letöltése</a>` : "");
      $("#getMissing")?.addEventListener("click", e => { e.preventDefault(); $("#extRefresh").click(); });
      const list = $("#extList"); list.innerHTML = "";
      if (!items.length) list.append(el("div", "li", '<span class="muted">Nincs találat.</span>'));
      for (const p of items.slice(0, E.limit)) {
        const c = p.contents;
        const counts = c ? [c.skills.length && `${c.skills.length} skill`, c.commands.length && `${c.commands.length} parancs`, c.agents.length && `${c.agents.length} agent`, c.mcp.length && `${c.mcp.length} MCP`].filter(Boolean) : [];
        const li = el("div", "li" + (E.sel === p.id ? " on" : ""), `<div class="ico">${esc(initials(p.title || p.name))}</div><div class="grow"><div class="row"><span class="nm">${esc(p.title || p.name)}</span>${p.installed ? `<span class="badge ok">${p.enabled ? "telepítve" : "kikapcsolva"}</span>` : ""}</div>
          <div class="ds">${esc(p.description)}</div><div class="meta"><span class="faint">${esc(srcLabel(p.marketplace))}${p.author ? " · " + esc(p.author) : ""}${p.category ? " · " + esc(p.category) : ""}</span>${counts.map(x => `<span class="badge">${x}</span>`).join("")}</div></div>`);
        li.onclick = () => { E.sel = p.id; $("#extBody .ext").classList.remove("nodetail"); list.querySelectorAll(".li").forEach(x => x.classList.remove("on")); li.classList.add("on"); showDetail(p); };
        list.append(li);
      }
      if (items.length > E.limit) { const m = el("div", "more", `<button class="btn">Továbbiak (${items.length - E.limit})</button>`); m.querySelector("button").onclick = () => { E.limit += 100; drawList(); }; list.append(m); }
    };
    drawList();
    if (E.sel) { const p = E.catalog.find(x => x.id === E.sel); if (p) showDetail(p); }
  }

  async function showDetail(p) {
    const d = $("#extDetail"); d.hidden = false;
    d.innerHTML = `<div class="row" style="align-items:flex-start"><div class="ico" style="width:40px;height:40px;border:1px solid var(--line2);border-radius:10px;display:grid;place-items:center;font-weight:600">${esc(initials(p.title || p.name))}</div><div class="grow"><h3>${esc(p.title || p.name)}</h3><div class="faint">${esc(srcLabel(p.marketplace))}${p.author ? " · " + esc(p.author) : ""}${p.reviewed ? " · átnézett" : ""}</div></div><button class="ibtn" id="dClose">${icon("x")}</button></div>
      <p class="muted" style="margin:12px 0">${esc(p.description)}</p><div class="btns" id="dBtns"></div><div id="dContents"><div class="faint" style="margin-top:14px">Részletek betöltése…</div></div>`;
    $("#dClose").onclick = () => { E.sel = null; d.hidden = true; $("#extBody .ext").classList.add("nodetail"); $("#extList .li.on")?.classList.remove("on"); };
    const btns = $("#dBtns");
    const refreshItem = async () => { await load(true); const np = E.catalog.find(x => x.id === p.id); drawList(); if (np) showDetail(np); };
    if (!p.installed) {
      const b = el("button", "btn pri", `${icon("download", 14)}Telepítés`);
      b.onclick = async () => {
        b.disabled = true; b.lastChild.textContent = "Telepítés…";
        try { const r = await api("/api/plugins/install", { method: "POST", body: { id: p.id } }); S.commands = []; toast(`Telepítve: ${r.name}`); await refreshItem(); }
        catch (e) { toast("Hiba: " + e.message, 6000); b.disabled = false; b.lastChild.textContent = "Telepítés"; }
      };
      btns.append(b);
    } else {
      const t = el("label", "switch", `<input type="checkbox" ${p.enabled ? "checked" : ""}><span class="tr"></span>Engedélyezve`);
      t.querySelector("input").onchange = async e => { await api("/api/plugins/enable", { method: "POST", body: { name: p.name, enabled: e.target.checked } }); S.commands = []; await refreshItem(); };
      const u = el("button", "btn ghost danger", "Eltávolítás");
      u.onclick = async () => { if (!confirm(`Eltávolítod: ${p.name}?`)) return; await api("/api/plugins/uninstall", { method: "POST", body: { name: p.name } }); S.commands = []; await refreshItem(); };
      btns.append(t, u);
    }
    if (p.homepage) { const a = el("a", "btn ghost", `${icon("external", 14)}Weboldal`); a.href = p.homepage; a.target = "_blank"; btns.append(a); }
    const info = await api(`/api/plugins/readme?id=${encodeURIComponent(p.id)}`).catch(() => ({}));
    const c = info.contents || p.contents;
    const sec = (title, arr, pre = "") => arr && arr.length ? `<div class="sec"><h4>${title}</h4>${arr.map(x => `<div class="it"><b>${pre}${esc(x.name || x)}</b>${x.description ? ` <span class="faint">– ${esc(x.description.slice(0, 160))}</span>` : ""}</div>`).join("")}</div>` : "";
    $("#dContents").innerHTML = (c ? sec("Skillek", c.skills, "/") + sec("Parancsok", c.commands, "/") + sec("Agentek", c.agents) + sec("MCP szerverek", c.mcp) : "")
      + (!c && !info.readme ? '<div class="faint" style="margin-top:14px">A tartalom a telepítés után látszik.</div>' : "")
      + (info.readme ? `<div class="readme md">${MD.render(info.readme.slice(0, 8000))}</div>` : "");
  }

  // ---------------- skills ----------------
  function drawSkills() {
    searchBar("Skillek keresése");
    const body = $("#extBody");
    body.innerHTML = `<h2 style="margin-top:4px">Elérhető skillek</h2><div class="faint" id="skCount" style="margin-bottom:6px"></div><div class="list" id="skAvail"></div>
      <h2>Saját és betöltött skillek</h2><div class="list" id="skMine"></div>`;
    drawList = () => {
      const q = E.q.toLowerCase().trim();
      const match = s => !q || `${s.name} ${s.description} ${s.plugin || ""}`.toLowerCase().includes(q);
      const avail = E.skills.filter(match);
      $("#skCount").textContent = `${avail.length} skill a letöltött marketplace-ekből – egyenként telepíthetők, a pluginjuk nélkül is.`;
      const a = $("#skAvail"); a.innerHTML = "";
      for (const s of avail.slice(0, E.limit)) {
        const li = el("div", "li", `<div class="ico">${icon("book", 15)}</div><div class="grow"><div class="row"><span class="nm">${esc(s.name)}</span>${s.installed ? '<span class="badge ok">telepítve</span>' : ""}</div><div class="ds">${esc(s.description)}</div><div class="meta"><span class="faint">${esc(srcLabel(s.marketplace))}${s.plugin ? " · " + esc(s.plugin) : ""}</span></div></div>`);
        const b = el("button", "btn sm", s.installed ? "Újratelepítés" : "Telepítés");
        b.onclick = async e => { e.stopPropagation(); b.disabled = true; await api("/api/plugins/install", { method: "POST", body: { skill: s.id } }); S.commands = []; toast(`Skill telepítve: ${s.name}`); await load(true); drawList(); };
        li.append(b); a.append(li);
      }
      if (!avail.length) a.append(el("div", "li", '<span class="muted">Nincs találat. Frissítsd a katalógust, ha még nincs letöltve.</span>'));
      if (avail.length > E.limit) { const m = el("div", "more", `<button class="btn">Továbbiak (${avail.length - E.limit})</button>`); m.querySelector("button").onclick = () => { E.limit += 100; drawList(); }; a.append(m); }
      const mine = E.mySkills.filter(match), mb = $("#skMine"); mb.innerHTML = "";
      if (!mine.length) mb.append(el("div", "li", '<span class="muted">Nincs skill. Az agent is létrehozhat sajátot munka közben.</span>'));
      for (const s of mine) {
        const li = el("div", "li", `<div class="ico">${icon("book", 15)}</div><div class="grow"><div class="row"><span class="nm">${esc(s.name)}</span><span class="badge">${s.plugin ? "plugin: " + esc(s.plugin) : s.own ? "saját" : "külső mappa"}</span></div><div class="ds">${esc(s.description)}</div><div class="faint mono" style="font-size:11px">/${esc(s.name)}</div></div>`);
        li.onclick = async () => { const r = await api(`/api/skills/content?path=${encodeURIComponent(s.path)}`); modal(`<h2>${esc(s.name)}</h2><div class="md" style="margin-top:12px">${MD.render(r.content.replace(/^---[\s\S]*?---/, ""))}</div>`); };
        if (s.own) {
          const b = el("button", "ibtn", icon("trash", 15)); b.title = "Törlés";
          b.onclick = async e => { e.stopPropagation(); if (!confirm(`Törlöd a(z) ${s.name} skillt?`)) return; await api("/api/plugins/uninstall", { method: "POST", body: { skill: s.path.replace(/[\\/]SKILL\.md$/, "") } }); await load(true); drawList(); };
          li.append(b);
        }
        mb.append(li);
      }
    };
    drawList();
  }

  // ---------------- connectors (MCP) ----------------
  async function drawConnectors() {
    $("#extBar").innerHTML = `<div class="searchbox">${icon("search", 15)}<input class="inp" id="regQ" placeholder="Keresés a hivatalos MCP registryben (pl. github, postgres, notion)" value="${esc(E.q)}"></div><button class="btn" id="regGo">Keresés</button>`;
    const go = async () => {
      E.q = $("#regQ").value.trim(); const box = $("#regRes"); box.innerHTML = '<div class="li"><span class="muted">Keresés…</span></div>';
      try { E.regResults = await api(`/api/registry/search?q=${encodeURIComponent(E.q)}`); } catch (e) { box.innerHTML = `<div class="li"><span class="errbox">${esc(e.message)}</span></div>`; return; }
      drawReg();
    };
    $("#regGo").onclick = go; $("#regQ").onkeydown = e => e.key === "Enter" && go();
    const body = $("#extBody");
    body.innerHTML = `<div id="regWrap"><div class="list" id="regRes"></div></div>
      <h2>Csatlakoztatott szerverek</h2><div class="list" id="mcpList"><div class="li"><span class="muted">Betöltés…</span></div></div>
      <h2>Importálás más alkalmazásokból</h2><div class="btns">${[["claude_desktop", "Claude Desktop"], ["claude_code", "Claude Code"], ["cursor", "Cursor"], ["vscode", "VS Code"], ["goose", "Goose"]].map(([k, l]) => `<button class="btn" data-i="${k}">${l}</button>`).join("")}</div>
      <h2>Kézi hozzáadás (JSON)</h2><p class="faint">Claude Desktop formátum, pl. <code>{"time": {"command": "uvx", "args": ["mcp-server-time"]}}</code> vagy <code>{"x": {"type": "http", "url": "https://…/mcp", "headers": {"Authorization": "Bearer \${KULCS}"}}}</code></p>
      <textarea class="inp mono" id="mjson" rows="5"></textarea><div class="btns"><button class="btn pri" id="madd">Hozzáadás</button></div>`;
    if (E.regResults) drawReg(); else $("#regWrap").hidden = true;
    body.querySelectorAll("[data-i]").forEach(b => b.onclick = async () => { const r = await api(`/api/import/${b.dataset.i}`, { method: "POST" }); S.cfg = await api("/api/config"); toast(`Importálva: ${r.added.join(", ") || "nincs új"}`); setTimeout(drawMcp, 1500); });
    $("#madd").onclick = async () => {
      let j; try { j = JSON.parse($("#mjson").value); } catch (e) { return toast("Hibás JSON: " + e.message); }
      if (j.mcpServers) j = j.mcpServers;
      for (const [k, v] of Object.entries(j)) { v.type = v.type || (v.command ? "stdio" : "http"); v.enabled = true; S.cfg.mcpServers[k] = v; }
      await saveCfg(); $("#mjson").value = ""; setTimeout(drawMcp, 2500);
    };
    drawMcp();
  }
  function drawReg() {
    $("#regWrap").hidden = false;
    const box = $("#regRes"); box.innerHTML = "";
    if (!E.regResults.length) box.append(el("div", "li", '<span class="muted">Nincs találat.</span>'));
    for (const r of E.regResults) {
      const kind = r.remotes.length ? "távoli" : (r.packages[0]?.registryType || "?");
      const li = el("div", "li", `<div class="ico">${icon("plug", 15)}</div><div class="grow"><div class="row"><span class="nm">${esc(r.name)}</span><span class="badge">${esc(kind)}</span></div><div class="ds">${esc(r.description)}</div>${r.website ? `<div class="meta"><a class="faint" href="${esc(r.website)}" target="_blank">${esc(r.website)}</a></div>` : ""}</div>`);
      const b = el("button", "btn sm", "Hozzáadás");
      b.onclick = async () => {
        try { const res = await api("/api/registry/add", { method: "POST", body: r }); S.cfg = await api("/api/config"); toast(res.secrets.length ? `Hozzáadva. Add meg a kulcsot: ${res.secrets.join(", ")} (Beállítások › Kulcsok)` : `Hozzáadva: ${res.name}`, 6000); setTimeout(drawMcp, 2500); }
        catch (e) { toast(e.message, 6000); }
      };
      li.append(b); box.append(li);
    }
  }
  async function drawMcp() {
    const list = await api("/api/mcp"), box = $("#mcpList"); if (!box) return; box.innerHTML = "";
    const st = { connected: "kapcsolódva", connecting: "kapcsolódik", error: "hiba", needs_config: "kulcs hiányzik", disabled: "kikapcsolva", stopped: "leállítva" };
    for (const s of list) {
      const li = el("div", "li", `<div class="ico">${icon("plug", 15)}</div><div class="grow"><div class="row"><span class="dot ${s.status}"></span><span class="nm">${esc(s.name)}</span><span class="badge">${esc(s.type)}</span>${s.builtin ? '<span class="badge">beépített</span>' : ""}<span class="faint">${s.status === "connected" ? s.tools.length + " eszköz" : st[s.status] || s.status}</span></div>
        ${s.description ? `<div class="ds">${esc(s.description)}</div>` : ""}${s.error ? `<div class="errbox" style="margin-top:6px;font-size:12px">${esc(s.error)}</div>` : ""}
        ${s.tools.length ? `<details style="margin-top:4px"><summary class="faint" style="cursor:pointer">Eszközök</summary><div class="faint mono" style="font-size:11px;margin-top:4px">${s.tools.map(t => esc(t.name.split("__").pop())).join(" · ")}</div></details>` : ""}</div>`);
      const ctl = el("div", "row");
      if (!s.plugin) {
        const t = el("label", "switch", `<input type="checkbox" ${s.enabled ? "checked" : ""}><span class="tr"></span>`);
        t.querySelector("input").onchange = async e => { S.cfg.mcpServers[s.name].enabled = e.target.checked; await saveCfg(true); setTimeout(drawMcp, 2000); };
        ctl.append(t);
      } else ctl.append(el("span", "badge", "plugin"));
      const re = el("button", "ibtn", icon("refresh", 15)); re.title = "Újracsatlakozás"; re.onclick = async () => { await api("/api/mcp/reload", { method: "POST", body: { name: s.name } }); drawMcp(); };
      ctl.append(re);
      if (!s.plugin) {
        const del = el("button", "ibtn", icon("trash", 15)); del.title = "Törlés";
        del.onclick = async () => { if (!confirm(`Törlöd: ${s.name}?`)) return; delete S.cfg.mcpServers[s.name]; await saveCfg(true); drawMcp(); };
        ctl.append(del);
      }
      li.append(ctl); box.append(li);
    }
  }

  // ---------------- installed ----------------
  async function drawInstalled() {
    $("#extBar").innerHTML = "";
    const inst = E.catalog.filter(p => p.installed);
    const body = $("#extBody");
    body.innerHTML = `<h2 style="margin-top:4px">Pluginok</h2><div class="list" id="instList"></div><h2>MCP connectorok</h2><div class="list" id="mcpList"></div>`;
    const box = $("#instList");
    if (!inst.length) box.append(el("div", "li", '<span class="muted">Még nincs telepített plugin. Nézz körül a Pluginok fülön.</span>'));
    for (const p of inst) {
      const li = el("div", "li", `<div class="ico">${esc(initials(p.title || p.name))}</div><div class="grow"><div class="nm">${esc(p.title || p.name)}</div><div class="ds">${esc(p.description)}</div></div>`);
      const t = el("label", "switch", `<input type="checkbox" ${p.enabled ? "checked" : ""}><span class="tr"></span>`);
      t.querySelector("input").onchange = async e => { await api("/api/plugins/enable", { method: "POST", body: { name: p.name, enabled: e.target.checked } }); S.commands = []; await load(true); };
      t.onclick = e => e.stopPropagation();
      li.onclick = () => { E.tab = "plugins"; E.sel = p.id; E.source = "all"; E.q = p.name; draw(); };
      li.append(t); box.append(li);
    }
    drawMcp();
  }

  return { render };
})();
