// Extensions: browse/search/install Claude plugins, skills and MCP connectors.
window.Ext = (() => {
  const E = { tab: "plugins", q: "", source: "all", cat: "", sel: null, limit: 60, catalog: null, skills: null, mySkills: null, regResults: null };
  const OFFICIAL = ["claude-plugins-official", "anthropic-agent-skills"];
  const root = () => $("#extRoot");
  const srcLabel = m => m === "claude-directory" ? "Claude directory" : m === "claude-plugins-official" ? "Official" : m === "anthropic-agent-skills" ? "Anthropic skills" : m;
  const initials = n => (n || "?").replace(/[^a-zA-Z0-9]/g, "").slice(0, 2) || "?";

  // the logo covers the letters or the symbol once it has loaded; without one these stay
  const logoImg = refs => refs?.length ? `<img class="logo" loading="lazy" alt="" src="/api/logo?${refs.map(r => "r=" + encodeURIComponent(r)).join("&")}">` : "";
  document.addEventListener("load", e => { if (e.target.matches?.("img.logo")) e.target.parentNode.classList.add("haslogo"); }, true);
  document.addEventListener("error", e => { const i = e.target; if (!i.matches?.("img.logo")) return;
    const n = +(i.dataset.n || 0) + 1; if (n > 3) return i.remove();
    i.dataset.n = n; setTimeout(() => { if (i.isConnected) i.src = i.src.replace(/&again=\d$/, "") + "&again=" + n; }, n * 2000);  // slow sites: still loading
  }, true);
  // a skill has the logo of its plugin; a skill alone that of the marketplace it is from
  function skillLogo(s) {
    const of = (E.catalog || []).filter(p => p.logo?.length), src = s.marketplace ? s : (E.skills || []).find(x => x.name === s.name && !s.plugin) || s;
    if (src.plugin) return of.find(p => p.name === src.plugin && (!src.marketplace || p.marketplace === src.marketplace))?.logo;
    return src.marketplace === "anthropic-agent-skills" || src.marketplace === "claude-plugins-official" ? ["gh:anthropics"] : null;
  }

  async function load(force) {
    if (force || !E.catalog) E.catalog = await api("/api/plugins/catalog");
    if (force || !E.skills) E.skills = await api("/api/plugins/skills");
    if (force || !E.mySkills) E.mySkills = await api("/api/skills");
  }

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Extensions</h1><p class="lead">Claude-compatible plugins, skills and MCP connectors. Installed plugins' skills, commands, agents and MCP servers are available automatically.</p></div>
        <button class="btn" id="extRefresh" data-ic="refresh">Refresh catalog</button></div>
        <div class="tabs" id="extTabs"><button data-t="plugins">Plugins</button><button data-t="skills">Skills</button><button data-t="connectors">Connectors</button><button data-t="installed">Installed</button></div>
        <div class="toolbar" id="extBar"></div><div id="extBody"></div>`;
      hydrateIcons(r);
      r.querySelectorAll("#extTabs button").forEach(b => b.onclick = () => { E.tab = b.dataset.t; E.sel = null; E.limit = 60; E.q = ""; draw(); });
      $("#extRefresh").onclick = async () => {
        const b = $("#extRefresh"); b.disabled = true; b.lastChild.textContent = "Refreshing…";
        const res = await api("/api/plugins/refresh", { method: "POST" }).catch(e => ({ error: e.message }));
        b.disabled = false; b.lastChild.textContent = "Refresh catalog";
        const bad = Object.entries(res).filter(([, v]) => String(v).startsWith("error"));
        toast(bad.length ? bad.map(([k, v]) => `${srcLabel(k)}: ${String(v).replace(/^error: /, "")}`).join("\n") : "The catalog is up to date", bad.length ? 9000 : 3000);
        await load(true); draw();
      };
    }
    root().querySelector("#extBody").innerHTML = '<div class="muted">Loading…</div>';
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
    searchBar("Search plugins by name or description",
      `<div class="chips">${[["all", "All"], ["official", "Official"], ["directory", "Claude directory"]].map(([k, l]) => `<button class="chip ${E.source === k ? "on" : ""}" data-s="${k}">${l}</button>`).join("")}</div>
       <select class="inp" id="extCat" style="width:auto"><option value="">All categories</option>${cats.map(c => `<option ${E.cat === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`);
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
      $("#extCount").innerHTML = `${items.length.toLocaleString("en")} plugin${items.length === 1 ? "" : "s"}` + (missing.length ? ` · <a href="#" id="getMissing">${missing.map(m => srcLabel(m.marketplace)).join(", ")}: download</a>` : "");
      $("#getMissing")?.addEventListener("click", e => { e.preventDefault(); $("#extRefresh").click(); });
      const list = $("#extList"); list.innerHTML = "";
      if (!items.length) list.append(el("div", "li", '<span class="muted">No results.</span>'));
      for (const p of items.slice(0, E.limit)) {
        const c = p.contents;
        const counts = c ? [c.skills.length && `${c.skills.length} skill`, c.commands.length && `${c.commands.length} command`, c.agents.length && `${c.agents.length} agent`, c.mcp.length && `${c.mcp.length} MCP`].filter(Boolean) : [];
        const li = el("div", "li" + (E.sel === p.id ? " on" : ""), `<div class="ico">${esc(initials(p.title || p.name))}${logoImg(p.logo)}</div><div class="grow"><div class="row"><span class="nm">${esc(p.title || p.name)}</span>${p.installed ? `<span class="badge ok">${p.enabled ? "installed" : "disabled"}</span>` : ""}</div>
          <div class="ds">${esc(p.description)}</div><div class="meta"><span class="faint">${esc(srcLabel(p.marketplace))}${p.author ? " · " + esc(p.author) : ""}${p.category ? " · " + esc(p.category) : ""}</span>${counts.map(x => `<span class="badge">${x}</span>`).join("")}</div></div>`);
        li.onclick = () => { E.sel = p.id; $("#extBody .ext").classList.remove("nodetail"); list.querySelectorAll(".li").forEach(x => x.classList.remove("on")); li.classList.add("on"); showDetail(p); };
        list.append(li);
      }
      if (items.length > E.limit) { const m = el("div", "more", `<button class="btn">More (${items.length - E.limit})</button>`); m.querySelector("button").onclick = () => { E.limit += 100; drawList(); }; list.append(m); }
    };
    drawList();
    if (E.sel) { const p = E.catalog.find(x => x.id === E.sel); if (p) showDetail(p); }
  }

  async function showDetail(p) {
    const d = $("#extDetail"); d.hidden = false;
    d.innerHTML = `<div class="row" style="align-items:flex-start"><div class="ico" style="width:40px;height:40px;border:1px solid var(--line2);border-radius:10px;display:grid;place-items:center;font-weight:600;position:relative;overflow:hidden">${esc(initials(p.title || p.name))}${logoImg(p.logo)}</div><div class="grow"><h3>${esc(p.title || p.name)}</h3><div class="faint">${esc(srcLabel(p.marketplace))}${p.author ? " · " + esc(p.author) : ""}${p.reviewed ? " · reviewed" : ""}</div></div><button class="ibtn" id="dClose">${icon("x")}</button></div>
      <p class="muted" style="margin:12px 0">${esc(p.description)}</p><div class="btns" id="dBtns"></div><div id="dContents"><div class="faint" style="margin-top:14px">Loading details…</div></div>`;
    $("#dClose").onclick = () => { E.sel = null; d.hidden = true; $("#extBody .ext").classList.add("nodetail"); $("#extList .li.on")?.classList.remove("on"); };
    const btns = $("#dBtns");
    const refreshItem = async () => { await load(true); const np = E.catalog.find(x => x.id === p.id); drawList(); if (np) showDetail(np); };
    if (!p.installed) {
      const b = el("button", "btn pri", `${icon("download", 14)}Install`);
      b.onclick = async () => {
        b.disabled = true; b.lastChild.textContent = "Installing…";
        try { const r = await api("/api/plugins/install", { method: "POST", body: { id: p.id } }); S.commands = []; toast(`Installed: ${r.name}`); await refreshItem(); }
        catch (e) { toast("Error: " + e.message, 6000); b.disabled = false; b.lastChild.textContent = "Install"; }
      };
      btns.append(b);
    } else {
      const t = el("label", "switch", `<input type="checkbox" ${p.enabled ? "checked" : ""}><span class="tr"></span>Enabled`);
      t.querySelector("input").onchange = async e => { await api("/api/plugins/enable", { method: "POST", body: { name: p.name, enabled: e.target.checked } }); S.commands = []; await refreshItem(); };
      const u = el("button", "btn ghost danger", "Uninstall");
      u.onclick = async () => { if (!confirm(`Uninstall ${p.name}?`)) return; await api("/api/plugins/uninstall", { method: "POST", body: { name: p.name } }); S.commands = []; await refreshItem(); };
      btns.append(t, u);
    }
    if (p.homepage) { const a = el("a", "btn ghost", `${icon("external", 14)}Website`); a.href = p.homepage; a.target = "_blank"; btns.append(a); }
    const info = await api(`/api/plugins/readme?id=${encodeURIComponent(p.id)}`).catch(() => ({}));
    const c = info.contents || p.contents;
    const sec = (title, arr, pre = "") => arr && arr.length ? `<div class="sec"><h4>${title}</h4>${arr.map(x => `<div class="it"><b>${pre}${esc(x.name || x)}</b>${x.description ? ` <span class="faint">– ${esc(x.description.slice(0, 160))}</span>` : ""}</div>`).join("")}</div>` : "";
    $("#dContents").innerHTML = (c ? sec("Skills", c.skills, "/") + sec("Commands", c.commands, "/") + sec("Agents", c.agents) + sec("MCP servers", c.mcp) : "")
      + (!c && !info.readme ? '<div class="faint" style="margin-top:14px">The contents show after installing.</div>' : "")
      + (info.readme ? `<div class="readme md">${MD.render(info.readme.slice(0, 8000))}</div>` : "");
  }

  // ---------------- skills ----------------
  function drawSkills() {
    searchBar("Search skills");
    const body = $("#extBody");
    body.innerHTML = `<h2 style="margin-top:4px">Available skills</h2><div class="faint" id="skCount" style="margin-bottom:6px"></div><div class="list" id="skAvail"></div>
      <h2>Your and loaded skills</h2><div class="list" id="skMine"></div>`;
    drawList = () => {
      const q = E.q.toLowerCase().trim();
      const match = s => !q || `${s.name} ${s.description} ${s.plugin || ""}`.toLowerCase().includes(q);
      const avail = E.skills.filter(match);
      $("#skCount").textContent = `${avail.length} skills from the downloaded marketplaces – each can be installed on its own, without its plugin.`;
      const a = $("#skAvail"); a.innerHTML = "";
      for (const s of avail.slice(0, E.limit)) {
        const li = el("div", "li", `<div class="ico">${icon("book", 15)}${logoImg(skillLogo(s))}</div><div class="grow"><div class="row"><span class="nm">${esc(s.name)}</span>${s.installed ? '<span class="badge ok">installed</span>' : ""}</div><div class="ds">${esc(s.description)}</div><div class="meta"><span class="faint">${esc(srcLabel(s.marketplace))}${s.plugin ? " · " + esc(s.plugin) : ""}</span></div></div>`);
        const b = el("button", "btn sm", s.installed ? "Reinstall" : "Install");
        b.onclick = async e => { e.stopPropagation(); b.disabled = true; await api("/api/plugins/install", { method: "POST", body: { skill: s.id } }); S.commands = []; toast(`Skill installed: ${s.name}`); await load(true); drawList(); };
        li.append(b); a.append(li);
      }
      if (!avail.length) a.append(el("div", "li", '<span class="muted">No results. Refresh the catalog if it is not downloaded yet.</span>'));
      if (avail.length > E.limit) { const m = el("div", "more", `<button class="btn">More (${avail.length - E.limit})</button>`); m.querySelector("button").onclick = () => { E.limit += 100; drawList(); }; a.append(m); }
      const mine = E.mySkills.filter(match), mb = $("#skMine"); mb.innerHTML = "";
      if (!mine.length) mb.append(el("div", "li", '<span class="muted">No skills. The agent can also create its own while working.</span>'));
      for (const s of mine) {
        const li = el("div", "li", `<div class="ico">${icon("book", 15)}${logoImg(skillLogo(s))}</div><div class="grow"><div class="row"><span class="nm">${esc(s.name)}</span><span class="badge">${s.plugin ? "plugin: " + esc(s.plugin) : s.own ? "own" : "external folder"}</span></div><div class="ds">${esc(s.description)}</div><div class="faint mono" style="font-size:11px">/${esc(s.name)}</div></div>`);
        li.onclick = async () => { const r = await api(`/api/skills/content?path=${encodeURIComponent(s.path)}`); modal(`<h2>${esc(s.name)}</h2><div class="md" style="margin-top:12px">${MD.render(r.content.replace(/^---[\s\S]*?---/, ""))}</div>`); };
        if (s.own) {
          const b = el("button", "ibtn", icon("trash", 15)); b.title = "Delete";
          b.onclick = async e => { e.stopPropagation(); if (!confirm(`Delete the skill ${s.name}?`)) return; try { await api("/api/plugins/uninstall", { method: "POST", body: { skill: s.path.replace(/[\\/]SKILL\.md$/, "") } }); } catch (err) { toast(err.message, 6000); } await load(true); drawList(); };
          li.append(b);
        }
        mb.append(li);
      }
    };
    drawList();
  }

  // ---------------- connectors (MCP) ----------------
  async function drawConnectors() {
    $("#extBar").innerHTML = `<div class="searchbox">${icon("search", 15)}<input class="inp" id="regQ" placeholder="Search the official MCP registry (e.g. github, postgres, notion)" value="${esc(E.q)}"></div><button class="btn" id="regGo">Search</button>`;
    const go = async () => {
      E.q = $("#regQ").value.trim(); const box = $("#regRes"); box.innerHTML = '<div class="li"><span class="muted">Searching…</span></div>';
      try { E.regResults = await api(`/api/registry/search?q=${encodeURIComponent(E.q)}`); } catch (e) { box.innerHTML = `<div class="li"><span class="errbox">${esc(e.message)}</span></div>`; return; }
      drawReg();
    };
    $("#regGo").onclick = go; $("#regQ").onkeydown = e => { if (e.key === "Enter") go(); };
    const body = $("#extBody");
    body.innerHTML = `<div id="regWrap"><div class="list" id="regRes"></div></div>
      <h2>Connected servers</h2><div class="list" id="mcpList"><div class="li"><span class="muted">Loading…</span></div></div>
      <h2>Import from other apps</h2><div class="btns">${[["claude_desktop", "Claude Desktop"], ["claude_code", "Claude Code"], ["cursor", "Cursor"], ["vscode", "VS Code"], ["goose", "Goose"]].map(([k, l]) => `<button class="btn" data-i="${k}">${l}</button>`).join("")}</div>
      <h2>Add manually (JSON)</h2><p class="faint">Claude Desktop format, e.g. <code>{"time": {"command": "uvx", "args": ["mcp-server-time"]}}</code> or <code>{"x": {"type": "http", "url": "https://…/mcp", "headers": {"Authorization": "Bearer \${KEY}"}}}</code></p>
      <textarea class="inp mono" id="mjson" rows="5"></textarea><div class="btns"><button class="btn pri" id="madd">Add</button></div>`;
    if (E.regResults) drawReg(); else $("#regWrap").hidden = true;
    body.querySelectorAll("[data-i]").forEach(b => b.onclick = async () => { const r = await api(`/api/import/${b.dataset.i}`, { method: "POST" }); S.cfg = await api("/api/config"); toast(`Imported: ${r.added.join(", ") || "nothing new"}`); setTimeout(drawMcp, 1500); });
    $("#madd").onclick = async () => {
      let j; try { j = JSON.parse($("#mjson").value); } catch (e) { return toast("Invalid JSON: " + e.message); }
      if (j.mcpServers) j = j.mcpServers;
      if (j && (j.command || j.url)) return toast('This server has no name. Put it in: {"my-server": { … }}', 8000);
      if (!j || typeof j !== "object" || Array.isArray(j) || !Object.keys(j).length || Object.values(j).some(v => !v || typeof v !== "object" || Array.isArray(v) || !(v.command || v.url)))
        return toast("Every server needs a name and a command or an address, as in the example", 8000);
      for (const [k, v] of Object.entries(j)) { v.type = v.type || (v.command ? "stdio" : "http"); v.enabled = true; S.cfg.mcpServers[k] = v; }
      await saveCfg(); $("#mjson").value = ""; setTimeout(drawMcp, 2500);
    };
    drawMcp();
  }
  function drawReg() {
    $("#regWrap").hidden = false;
    const box = $("#regRes"); box.innerHTML = "";
    if (!E.regResults.length) box.append(el("div", "li", '<span class="muted">No results.</span>'));
    for (const r of E.regResults) {
      const kind = r.official ? "official" : r.remotes.length ? "remote" : (r.packages[0]?.registryType || "?");
      const li = el("div", "li", `<div class="ico">${icon("plug", 15)}${logoImg(r.logo)}</div><div class="grow"><div class="row"><span class="nm">${esc(r.name)}</span><span class="badge">${esc(kind)}</span></div><div class="ds">${esc(r.description)}</div>${r.website ? `<div class="meta"><a class="faint" href="${esc(r.website)}" target="_blank">${esc(r.website)}</a></div>` : ""}</div>`);
      const b = el("button", "btn sm", "Add");
      b.onclick = async () => {
        b.disabled = true; b.textContent = "Adding…";  // a bundle is downloaded first
        try {
          const res = await api("/api/registry/add", { method: "POST", body: r }); S.cfg = await api("/api/config");
          toast(res.secrets.length ? `Added. Enter: ${res.secrets.join(", ")} (Settings › Keys and web)` : `Added: ${res.name}. ${res.note || (res.settings.length ? "Its settings are in Settings › Keys and web." : "")}`, 8000);
          setTimeout(drawMcp, 2500);
        } catch (e) { toast(e.message, 6000); }
        b.disabled = false; b.textContent = "Add";
      };
      li.append(b); box.append(li);
    }
  }
  async function drawMcp() {
    const list = await api("/api/mcp"), box = $("#mcpList"); if (!box) return; box.innerHTML = "";
    const st = { connected: "connected", connecting: "connecting", error: "error", needs_config: "key missing", needs_auth: "sign-in needed", signing_in: "waiting for the browser", disabled: "disabled", stopped: "stopped" };
    for (const s of list) {
      const li = el("div", "li", `<div class="ico">${icon("plug", 15)}${logoImg(s.plugin ? E.catalog?.find(p => p.name === s.plugin)?.logo || s.logo : s.logo)}</div><div class="grow"><div class="row"><span class="dot ${s.status}"></span><span class="nm">${esc(s.name)}</span><span class="badge">${esc(s.type)}</span>${s.builtin ? '<span class="badge">built-in</span>' : ""}<span class="faint">${s.status === "connected" ? s.tools.length + " tools" : st[s.status] || s.status}</span></div>
        ${s.description ? `<div class="ds">${esc(s.description)}</div>` : ""}${s.error ? `<div class="errbox" style="margin-top:6px;font-size:12px">${esc(s.error)}</div>` : ""}
        ${s.tools.length ? `<details style="margin-top:4px"><summary class="faint" style="cursor:pointer">Tools</summary><div class="faint mono" style="font-size:11px;margin-top:4px">${s.tools.map(t => esc(t.name.split("__").pop())).join(" · ")}</div></details>` : ""}</div>`);
      const ctl = el("div", "row");
      const sign = (text, path, cls) => {
        const b = el("button", cls, text);
        b.onclick = async () => {
          b.disabled = true;
          try { await api("/api/mcp/" + path, { method: "POST", body: { name: s.name } }); } catch (e) { toast(e.message, 8000); }
          drawMcp();
        };
        ctl.append(b);
      };
      if (s.status === "needs_auth") sign("Sign in", "sign-in", "btn pri");
      if (s.status === "signing_in") {
        const a = el("a", "btn", "Open the page again"); a.target = "_blank"; a.rel = "noopener noreferrer";
        if (/^https?:/.test(s.sign_in_url)) { a.href = s.sign_in_url; ctl.append(a); }
      }
      if (s.signed_in) sign("Sign out", "sign-out", "btn ghost");
      if (!s.plugin) {
        const t = el("label", "switch", `<input type="checkbox" ${s.enabled ? "checked" : ""}><span class="tr"></span>`);
        t.querySelector("input").onchange = async e => { S.cfg.mcpServers[s.name].enabled = e.target.checked; await saveCfg(true); setTimeout(drawMcp, 2000); };
        ctl.append(t);
      } else ctl.append(el("span", "badge", "plugin"));
      const re = el("button", "ibtn", icon("refresh", 15)); re.title = "Reconnect"; re.onclick = async () => { await api("/api/mcp/reload", { method: "POST", body: { name: s.name } }); drawMcp(); };
      ctl.append(re);
      if (!s.plugin) {
        const del = el("button", "ibtn", icon("trash", 15)); del.title = "Delete";
        del.onclick = async () => { if (!confirm(`Delete ${s.name}?`)) return; delete S.cfg.mcpServers[s.name]; await saveCfg(true); drawMcp(); };
        ctl.append(del);
      }
      li.append(ctl); box.append(li);
    }
    clearTimeout(E.mcpTimer);  // look again while the user is in the browser or a package is downloaded
    if (list.some(s => ["signing_in", "connecting"].includes(s.status))) E.mcpTimer = setTimeout(drawMcp, 2000);
  }

  // ---------------- installed ----------------
  async function drawInstalled() {
    $("#extBar").innerHTML = "";
    const inst = E.catalog.filter(p => p.installed);
    const body = $("#extBody");
    body.innerHTML = `<h2 style="margin-top:4px">Plugins</h2><div class="list" id="instList"></div><h2>MCP connectors</h2><div class="list" id="mcpList"></div>`;
    const box = $("#instList");
    if (!inst.length) box.append(el("div", "li", '<span class="muted">No plugin installed yet. Look around on the Plugins tab.</span>'));
    for (const p of inst) {
      const li = el("div", "li", `<div class="ico">${esc(initials(p.title || p.name))}${logoImg(p.logo)}</div><div class="grow"><div class="nm">${esc(p.title || p.name)}</div><div class="ds">${esc(p.description)}</div></div>`);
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
