// Flintbox chat webview: talks to the Flintbox server (REST + WebSocket) and asks the extension for VS Code things.
(function () {
  const vs = acquireVsCodeApi();
  const st = vs.getState() || {};
  const S = { url: "", workspace: "", sid: st.sid || "", ws: null, running: false, cur: null, cfg: null, speed: { tokens: 0, seconds: 0 },
    settings: {}, images: [], pending: new Map(), seq: 0, tools: new Map(), turnTools: [], answered: new Set() };
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const md = s => (window.MD ? window.MD.render(s) : esc(s).replace(/\n/g, "<br>"));
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const save = () => vs.setState({ sid: S.sid });

  // ------------------------------------------------ extension bridge
  function ask(type, data = {}) {
    const id = ++S.seq;
    return new Promise(res => { S.pending.set(id, res); vs.postMessage({ type, id, ...data }); });
  }
  const tell = (type, data = {}) => vs.postMessage({ type, ...data });

  async function api(p, opt = {}) {
    const r = await fetch(S.url + p, { method: opt.method || "GET", headers: { "Content-Type": "application/json", "X-Flintbox-Token": S.token || "" },
      body: opt.body ? JSON.stringify(opt.body) : undefined });
    if (!r.ok) { let t = ""; try { t = (await r.json()).detail; } catch (_) { t = r.statusText; } throw new Error(t || `HTTP ${r.status}`); }
    return r.json();
  }

  // ------------------------------------------------ layout
  $("#app").innerHTML = `
    <div class="bar">
      <select id="model" title="Model"></select>
      <select id="mode" title="Permission mode">
        <option value="plan">Plan – read only</option><option value="ask">Ask before changes</option>
        <option value="auto_edit">Edit files freely</option><option value="yolo">Fully automatic</option></select>
      <select id="scope" title="Where Flintbox may create and change files">
        <option value="workspace">Files: this folder only</option><option value="machine">Files: whole computer</option></select>
      <select id="guard" aria-label="Flintbox guard" hidden></select>
      <select id="think" title="Thinking before the answer, for this chat. Auto: as the model does by itself. Off: answers at once. It works with llama.cpp, PolyStrata, vLLM and Flintbox Serve, for models that can think.">
        <option value="auto">Thinking: auto</option><option value="on">Thinking: on</option><option value="off">Thinking: off</option></select>
      <label class="toggle" title="Web search and reading web pages"><input type="checkbox" id="web"> Web</label>
    </div>
    <div id="log" class="log"><div class="hint" id="hint">Starting Flintbox…</div></div>
    <div class="composer"><div class="box">
      <div id="chips" class="chips"></div>
      <textarea id="in" rows="1" placeholder="Ask Flintbox…  (Shift+Enter: new line, Ctrl+V: paste an image)"></textarea>
      <div class="row wrap">
        <div class="tools">
          <button class="quiet" id="attach" title="Attach an image">＋ Image</button>
          <button class="quiet" id="probs" title="Add the errors and warnings of the open file">⚠ Problems</button>
          <label class="toggle small" title="Send the open file's name and the selected text"><input type="checkbox" id="ctx"> Editor</label>
        </div>
        <div class="sendrow">
        <span id="speed" class="usage" title="How fast the model writes, in this request"></span>
        <span id="usage" class="usage"></span>
        <button id="stop" class="round" title="Stop" hidden><svg viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1.5"/></svg></button>
        <button id="send" class="round" title="Send (Enter)" disabled><svg viewBox="0 0 16 16"><path d="M8 2.5a.9.9 0 0 1 .64.26l4.2 4.2a.9.9 0 1 1-1.28 1.28L8.9 5.58V13a.9.9 0 1 1-1.8 0V5.58L4.44 8.24a.9.9 0 1 1-1.28-1.28l4.2-4.2A.9.9 0 0 1 8 2.5z"/></svg></button></div>
      </div>
      <input type="file" id="file" accept="image/*" multiple hidden>
    </div></div>
    <div id="hist" class="overlay" hidden></div>`;

  const log = $("#log"), input = $("#in");
  const scroll = () => { log.scrollTop = log.scrollHeight; };
  // The input grows with its text (up to a limit) and Send is enabled only when there is something to send.
  function fit() {
    input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 220) + "px";
    $("#send").disabled = !input.value.trim() && !S.images.length;
  }
  input.addEventListener("input", fit);

  // ------------------------------------------------ settings bar
  function fillModels() {
    const sel = $("#model"), c = S.cfg;
    const opts = [];
    for (const p of c.providers || []) for (const m of p.models || []) {
      if (/embed|bge-|minilm|nomic|mxbai/i.test(m)) continue;
      opts.push([`${p.id}::${m}`, `${m} · ${p.name || p.id}`]);
    }
    // "" = follow the model chosen in the Flintbox app; the server reads it on every turn.
    opts.unshift(["", c.active.model ? `Same as Flintbox app · ${c.active.model}` : "no model – connect one in Flintbox › Settings"]);
    if (S.modelSel && !opts.some(o => o[0] === S.modelSel)) opts.push([S.modelSel, S.modelSel.split("::")[1] || S.modelSel]);
    sel.innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("");
    sel.value = S.modelSel || "";
    sel.title = S.modelSel ? "Model of this chat" : "Uses the model chosen in the Flintbox app – it follows when you change it there";
  }
  // The Flintbox app may switch its model at any time: refresh the list when the panel comes back into view.
  async function refreshCfg() {
    if (!S.url) return;
    try { S.cfg = await api("/api/config"); fillModels(); drawThink(); await drawGuard(); } catch (_) { /* server restarting */ }
  }
  // As in Flintbox: a choice counts for this chat; without one the default of Flintbox's settings does.
  function drawThink() { $("#think").value = S.thinking || (S.cfg && S.cfg.thinking) || "auto"; }
  window.addEventListener("focus", refreshCfg);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshCfg(); });
  // Settings saves are chained; submit() waits for them so a message never runs under the old setting.
  S.saving = Promise.resolve();
  function patchMeta(meta) {
    if (!S.sid) return;
    const sid = S.sid;
    S.saving = S.saving.then(() => api(`/api/sessions/${sid}`, { method: "PATCH", body: { meta } })).catch(e => toast(e.message));
  }
  $("#model").onchange = e => {
    S.modelSel = e.target.value; fillModels();
    if (!S.modelSel) return patchMeta({ model: null, model_pinned: false });
    const [provider, model] = S.modelSel.split("::"); patchMeta({ model: { provider, model }, model_pinned: true });
  };
  // A choice made here is also the one for new chats; what an opened chat shows is only its own.
  const choose = (key, value) => { S.settings[key] = value; tell("setting", { key, value }); };
  $("#mode").onchange = e => { choose("permissionMode", e.target.value); patchMeta({ permission_mode: e.target.value }); if ($(".welcome")) welcome(); };
  $("#scope").onchange = e => { choose("fileAccess", e.target.value); patchMeta({ file_scope: e.target.value }); if ($(".welcome")) welcome(); };
  $("#web").onchange = e => { choose("webAccess", e.target.checked); patchMeta({ web: e.target.checked }); if ($(".welcome")) welcome(); };
  // The guard is one setting for all conversations, the same as in Flintbox under Settings › Advanced.
  const GUARD = [
    ["strict", "After reading web pages, search results or MCP answers, commands and other risky actions ask first in every permission mode."],
    ["standard", "The same, but Fully automatic is not interrupted. Only reading credential files, commands with keys and changes to Flintbox's own data still ask there."],
    ["off", "No guard: outside content is not checked or marked, nothing asks because of it, and keys are not kept from being sent to the web. Only the permission mode decides."],
  ];
  async function drawGuard() {
    const sel = $("#guard"), s = await api("/api/security").catch(() => null);
    sel.hidden = !s; if (!s) return;
    const floor = GUARD.findIndex(g => g[0] === s.policy?.injection_guard);  // the organization's lowest level
    sel.innerHTML = GUARD.map(([l, about], i) => `<option value="${l}" title="${esc(about)}" ${floor >= 0 && i > floor ? "disabled" : ""}>Guard: ${l}</option>`).join("");
    sel.value = s.injection_guard; sel.classList.toggle("off", s.injection_guard === "off");
    sel.title = `Flintbox guard, for all conversations, also those of the Flintbox app. ${(GUARD.find(g => g[0] === s.injection_guard) || ["", ""])[1]}`;
  }
  $("#guard").onchange = async e => {
    const level = e.target.value;
    try {
      if (level === "off" && !(await ask("guardOff")).ok) return;
      const cfg = await api("/api/config");  // fresh: another program may have changed it
      cfg.security = { ...cfg.security, injection_guard: level };
      S.cfg = await api("/api/config", { method: "PUT", body: cfg });
    } catch (err) { toast(err.message); } finally { await drawGuard(); }
  };
  $("#think").onchange = async e => {
    const thinking = e.target.value;  // now: a chat that is still opening draws the menu again with its own
    try { while (S.opening) await S.opening; if (!S.sid) await newSession(); } catch (err) { drawThink(); toast(err.message); return; }
    S.thinking = thinking; drawThink(); patchMeta({ thinking });
  };
  $("#ctx").onchange = e => tell("setting", { key: "includeEditorContext", value: e.target.checked });

  // ------------------------------------------------ sessions
  function welcome() {
    const inFolder = $("#scope").value === "workspace";
    log.innerHTML = `<div class="welcome"><div class="logo">F</div><h2>What are we working on?</h2>
      <div class="where">${esc(S.workspace)}</div>
      <div class="can">Flintbox can read this folder, ${inFolder ? "create and change files only inside it" : "create and change files anywhere on this computer"},
        run PowerShell${$("#web").checked ? " and search the web" : ""} – as far as the permission mode allows.</div>
      <div class="tags"><span class="tag" style="--c:var(--k-blue)">${esc($("#mode").selectedOptions[0]?.text || "")}</span>
        <span class="tag" style="--c:var(--k-green)">${inFolder ? "This folder only" : "Whole computer"}</span>
        <span class="tag" style="--c:var(--k-orange)">${$("#web").checked ? "Web on" : "Web off"}</span></div>
      ${S.noFolder ? '<div class="hint warn">No folder is open: Flintbox works in your home folder. Open a folder (File › Open Folder) to give it a project.</div>' : ""}</div>`;
  }

  // S.opening: the chat that is on its way, a new or an earlier one. A message waits for it; the last one chosen counts.
  function opens(start) {
    const mine = S.opening = start(() => S.opening === mine).finally(() => { if (S.opening === mine) S.opening = null; });
    return mine;
  }
  const newSession = () => opens(createSession);
  const openSession = sid => opens(wanted => showSession(sid, wanted));
  async function createSession(wanted) {
    const [provider, model] = ($("#model").value || "").split("::");
    const { permissionMode = $("#mode").value, fileAccess = $("#scope").value, webAccess = $("#web").checked } = S.settings;
    const s = await api("/api/sessions", { method: "POST", body: {
      workspace: S.workspace, permission_mode: permissionMode, file_scope: fileAccess, web: !!webAccess,
      client: "vscode", ...(model ? { model: { provider, model }, model_pinned: true } : {}) } });
    if (!wanted()) return;  // another chat was chosen meanwhile
    S.sid = s.id; save(); S.thinking = ""; drawThink();
    $("#mode").value = permissionMode; $("#scope").value = fileAccess; $("#web").checked = !!webAccess;
    welcome();
    connect();
  }

  async function showSession(sid, wanted) {
    const s = await api(`/api/sessions/${sid}`);
    if (!wanted()) return;  // yet another one was chosen meanwhile
    S.sid = sid; save();
    log.innerHTML = "";
    const m = s.meta || {};
    // Show what the server applies; chats started in the Flintbox app may lack these keys and use its defaults.
    $("#mode").value = m.permission_mode || (S.cfg && S.cfg.permission_mode) || "ask";
    $("#scope").value = m.file_scope === "workspace" ? "workspace" : "machine";
    $("#web").checked = m.web !== false;
    S.thinking = m.thinking || ""; drawThink();
    // A model chosen in the panel stays with the chat. Chats of Flintbox 0.13.0-0.13.4 recorded the default model
    // without being asked to: they now follow the Flintbox app instead.
    if (m.model && m.model.provider && m.model_pinned) S.modelSel = `${m.model.provider}::${m.model.model}`;
    else { S.modelSel = ""; if (m.model) patchMeta({ model: null }); }
    if (S.cfg) fillModels();
    for (const msg of s.messages || []) try {
      if (msg.role === "user" && typeof msg.content === "string" && /^\[(Automatic self-check FAILED|Your output was cut off|Your tool call could not be read)/.test(msg.content)) {
        if (msg.content.startsWith("[Automatic")) log.append(el("div", "faint status", "The self-check found a problem; the agent is fixing it."));
      } else if (msg.role === "user") { addUser(msg.display || textOf(msg.content), imagesOf(msg.content)); S.newTurn = true; }
      else if (msg.role === "assistant") {
        const b = assistantBlock();
        if (msg.content) b.text.innerHTML = md(msg.content);
        for (const c of msg.tool_calls || []) toolCard(b, { id: c.id, name: c.function.name, args: c.function.arguments });
      } else if (msg.role === "tool") toolResult({ id: msg.tool_call_id, output: textOf(msg.content), images: msg.images });
    } catch (e) {  // one message that cannot be shown must not keep the chat closed, or what is typed would go to the chat before
      log.append(el("div", "faint status", "A message of this chat cannot be shown."));
    }
    if (!(s.messages || []).length) welcome();
    scroll();
    connect();
  }
  const textOf = c => typeof c === "string" ? c : (c || []).filter(p => p.type === "text").map(p => p.text).join("\n");
  const imagesOf = c => typeof c === "string" ? [] : (c || []).filter(p => p.type === "image_url").map(p => p.image_url.url);

  async function showHistory() {
    const box = $("#hist");
    const all = await api("/api/sessions?limit=100000");  // those of all folders and of the Flintbox window come together
    const norm = p => (p || "").replace(/[\\/]+$/, "").toLowerCase();
    const mine = all.filter(s => !s.incognito && norm(s.workspace) === norm(S.workspace));
    box.innerHTML = `<div class="ohead"><b>Chats in this folder</b><button class="quiet" id="hx">✕ Close</button></div>` +
      (mine.length ? mine.map(s => `<div class="hitem" data-id="${esc(s.id)}"><span>${esc(s.title)}</span><span class="faint">${new Date((s.updated || s.created) * 1000).toLocaleString()}</span></div>`).join("")
        : '<div class="faint">No earlier chats in this folder.</div>');
    box.hidden = false;
    $("#hx").onclick = () => { box.hidden = true; };
    box.querySelectorAll(".hitem").forEach(e => e.onclick = () => { box.hidden = true; openSession(e.dataset.id).catch(err => toast(err.message)); });
  }

  // ------------------------------------------------ websocket
  function connect() {
    if (S.ws) { S.ws.onclose = null; S.ws.close(); }
    const ws = new WebSocket(S.url.replace(/^http/, "ws") + `/ws/${S.sid}?token=${encodeURIComponent(S.token || "")}`);
    S.ws = ws;
    ws.onmessage = e => {
      const ev = JSON.parse(e.data);
      if (ev.type !== "replay") { handle(ev); return; }
      // The replay is the whole running turn. The history (or an earlier connection) may already show part of it:
      // drop everything after the last question and redraw the turn from the replay.
      const users = log.querySelectorAll(".msg.user");
      const last = users[users.length - 1]; S.lost = false;
      if (last) while (last.nextSibling) last.nextSibling.remove();
      S.answered = new Set(ev.events.filter(x => x.type === "approval_done").map(x => x.id));  // no diff opens again for these
      ev.events.forEach(handle);
    };
    ws.onclose = ev => {
      if (ev.code === 4404) { newSession().catch(e => toast(e.message)); return; }
      if (ev.code === 4401 || ev.code === 4403) { setRunning(false); toast("Flintbox refused the connection (access token). Run 'Flintbox: Restart the Flintbox server'."); return; }
      S.lost = S.lost || S.running;  // its end may be missed: "idle" then loads the answer
      setRunning(false);
      if (!S.gone) setTimeout(() => { if (S.ws === ws) connect(); }, 1500);
    };
  }
  // false: not sent, so what was typed or asked must stay in the panel
  const send = obj => {
    if (S.ws && S.ws.readyState === 1) { S.ws.send(JSON.stringify(obj)); return true; }
    if (S.gone) { toast("The Flintbox server has ended and is started again. Send it once more in a moment."); tell("ready"); }
    else toast("Not connected to Flintbox at the moment. Try again in a few seconds.");
    return false;
  };

  function setRunning(on) { S.running = on; $("#send").hidden = on; $("#stop").hidden = !on; }

  // ------------------------------------------------ rendering
  function addUser(text, images) {
    const d = el("div", "msg user");
    d.append(el("div", "utext", esc(text).replace(/\n/g, "<br>")));
    for (const u of images || []) { const i = el("img", "thumb"); i.src = u; d.append(i); }
    log.append(d); scroll();
  }
  function assistantBlock() {
    const d = el("div", "msg asst");
    if (S.newTurn) { d.append(el("div", "who", '<span class="av">F</span>Flintbox')); S.newTurn = false; }
    const think = el("details", "think"); think.hidden = true; think.innerHTML = '<summary>Reasoning</summary><div class="tbody"></div>';
    const text = el("div", "atext");
    d.append(think, text);
    log.append(d);
    return { d, think, text, raw: "", rraw: "" };
  }
  function summary(name, a) {
    if (a.path) return a.path;
    if (a.command) return a.command.length > 80 ? a.command.slice(0, 80) + "…" : a.command;
    if (a.query) return a.query;
    if (a.url) return a.url;
    if (a.pattern) return a.pattern;
    return "";
  }
  // the arguments of a call as an object; models also send null, a text or a list
  function parseArgs(a) {
    if (typeof a === "string") try { a = JSON.parse(a); } catch (_) { a = null; }
    return a && typeof a === "object" && !Array.isArray(a) ? a : {};
  }
  const KIND = { read_file: "read", list_dir: "read", glob: "read", grep: "read", knowledge_search: "read",
    write_file: "write", edit_file: "write", run_command: "exec", web_search: "web", web_fetch: "web" };
  function toolCard(b, ev) {
    const a = parseArgs(ev.args);
    const c = el("details", `tool k-${KIND[ev.name] || "other"} running`);
    c.innerHTML = `<summary><span class="tname">${esc(ev.name)}</span> <span class="targ">${esc(summary(ev.name, a))}</span><span class="tstat"></span></summary><div class="tout"></div>`;
    if (a.path && /file$/.test(ev.name)) {
      const s = c.querySelector(".targ"); s.classList.add("link"); s.onclick = e => { e.preventDefault(); tell("open", { path: a.path }); };
    }
    (b ? b.d : log).append(c);
    S.tools.set(ev.id, c);
    c.dataset.path = a.path || "";
    scroll();
  }
  function toolResult(ev) {
    const c = S.tools.get(ev.id); if (!c) return;
    c.querySelector(".tout").textContent = String(ev.output || "").slice(0, 20000);
    for (const u of ev.images || []) { const i = el("img", "thumb"); i.src = u; c.querySelector(".tout").append(i); }
    c.classList.remove("running");
    if (!ev.is_error && (ev.name === "write_file" || ev.name === "edit_file") && c.dataset.path && ev.ms != null) tell("changed", { path: c.dataset.path });
    c.querySelector(".tstat").textContent = ev.is_error ? "error" : ev.ms != null ? (ev.ms >= 1000 ? `${(ev.ms / 1000).toFixed(1)} s` : `${ev.ms} ms`) : "";
    if (ev.is_error) c.classList.add("err");
    if (ev.guard && ev.guard.signals && ev.guard.signals.length) { c.classList.add("guarded"); c.title = "Flintbox guard: " + ev.guard.signals.join("; "); }
  }

  // everything that is asked for, in a box that scrolls; when it is more than the box shows at once, that is said above it
  const askBox = text => {
    const lines = text.split("\n").length;
    return (lines > 12 || text.length > 700 ? `<div class="faint">${lines} line${lines > 1 ? "s" : ""}, ${text.length} characters – scroll to see all of it</div>` : "") + `<pre tabindex="0">${esc(text)}</pre>`;
  };
  function approvalCard(ev) {
    const a = ev.args || {};
    const c = el("div", "bubble approval"); c.dataset.ask = ev.id; c.dataset.label = `${ev.tool} ${summary(ev.tool, a)}`;
    const edit = ev.tool === "write_file" || ev.tool === "edit_file";
    let body = "";
    const verb = ev.tool === "write_file" ? "write a file" : ev.tool === "edit_file" ? "edit a file" : ev.tool === "run_command" ? "run a command" : `use ${ev.tool}`;
    if (edit) body = `<div class="what"><span class="link" data-x="open">${esc(rel(a.path || ""))}</span>${ev.outside_workspace ? ' · <span class="warn">outside the folder</span>' : ""}
      · <span class="link" data-x="diff">show diff</span></div>`;
    else if (ev.tool === "run_command") {
      const mode = $("#mode").value;
      const why = ev.guard ? "" : ev.reason ? `Asks because the command ${esc(ev.reason)}${mode === "ask" ? "" : "; commands that stay in the folder run by themselves"}.`
        : mode === "ask" ? "<i>Ask before changes</i> asks before every command; <i>Edit files freely</i> runs commands that stay in the folder." : "";
      body = `${askBox(String(a.command ?? ""))}${a.cwd ? `<div class="faint">folder: ${esc(a.cwd)}</div>` : ""}${a.background ? '<div class="faint">runs in the background</div>' : ""}` +
        (why ? `<div class="faint">${why}${ev.reason ? "" : " <i>Always in this chat</i> does the same for this chat."}</div>` : "");
    }
    else body = askBox(JSON.stringify(a, null, 1));
    const guardNote = ev.guard && ev.reason ? `<div class="warn">Flintbox guard: ${esc(ev.reason)}${ev.every_mode ? " It asks in every permission mode, also in Fully automatic. You can change that in the Guard menu." : ""}</div>` : "";
    c.innerHTML = `<div class="head">${esc(ev.agent || "Flintbox")} wants to ${verb}</div>${guardNote}${body}
      <div class="row wrap"><button data-d="allow">Allow</button>${ev.guard || ev.reason ? "" : '<button class="ghost" data-d="always">Always in this chat</button>'}<button class="ghost" data-d="deny">Deny</button></div>
      <input class="note" placeholder="Note to Flintbox (optional, e.g. why you deny)">`;
    c.querySelectorAll("[data-d]").forEach(btn => btn.onclick = () => {
      if (send({ type: "approval", id: ev.id, decision: btn.dataset.d, text: c.querySelector(".note").value })) approvalDone(ev.id, btn.dataset.d);
    });
    const d = c.querySelector("[data-x=diff]"); if (d) d.onclick = () => tell("diff", { tool: ev.tool, args: a, asked: true });
    const o = c.querySelector("[data-x=open]"); if (o) o.onclick = () => tell("open", { path: a.path });
    log.append(c); scroll();
    if (edit && !S.answered.has(ev.id)) tell("diff", { tool: ev.tool, args: a });
  }

  // answered here, in another window, by a changed permission mode, or not at all (stopped)
  const DECIDED = { allow: "Allowed", always: "Allowed", mode: "Allowed by the changed setting", deny: "Denied", stopped: "Not run" };
  function approvalDone(id, decision) {
    const c = log.querySelector(`.approval[data-ask="${id}"]`); if (!c) return;
    c.className = "bubble done " + (["deny", "stopped"].includes(decision) ? "errbox" : "files");
    c.innerHTML = `<div class="head">${DECIDED[decision] || esc(decision)}: ${esc(c.dataset.label)}</div>`;
  }

  function clarifyDone(id, text) {
    const c = log.querySelector(`.clarify[data-ask="${id}"]`); if (!c) return;
    c.className = "bubble done clarify"; c.innerHTML = `<div class="head">${text == null ? "Not answered" : `You answered: ${esc(text)}`}</div>`;
  }

  function clarifyCard(ev) {
    const c = el("div", "bubble clarify"); c.dataset.ask = ev.id;
    c.innerHTML = `<div class="head">${esc(ev.question)}</div><div class="row wrap">${(ev.options || []).map(o => `<button class="ghost" data-o="${esc(o)}">${esc(o)}</button>`).join("")}</div>
      <div class="row"><input class="note grow" placeholder="Your answer"><button data-a>Answer</button></div>`;
    const answer = v => { if (send({ type: "clarify", id: ev.id, decision: "answer", text: v })) clarifyDone(ev.id, v); };
    c.querySelectorAll("[data-o]").forEach(b => b.onclick = () => answer(b.dataset.o));
    c.querySelector("[data-a]").onclick = () => answer(c.querySelector(".note").value);
    log.append(c); scroll();
  }

  // A path inside the working folder is shown relative to it.
  function rel(f) {
    const w = (S.workspace || "").replace(/[\\/]+$/, "");
    const norm = x => x.replace(/\\/g, "/").toLowerCase();
    return w && norm(f).startsWith(norm(w) + "/") ? f.slice(w.length + 1) : f;
  }

  function filesCard(ev) {
    const c = el("div", "bubble files");
    c.innerHTML = `<div class="head">Changed ${ev.files.length} file${ev.files.length > 1 ? "s" : ""}</div><div class="flist">` +
      ev.files.map(f => `<div class="fline"><span class="link" data-p="${esc(f)}" title="Open ${esc(f)}">${esc(rel(f))}</span><span class="link small" data-c="${esc(f)}">show changes</span></div>`).join("") +
      `</div><div class="row"><button class="ghost" data-u>Undo these changes</button></div>`;
    c.querySelectorAll("[data-p]").forEach(e => e.onclick = () => tell("open", { path: e.dataset.p }));
    c.querySelectorAll("[data-c]").forEach(e => e.onclick = () => tell("showChange", { url: S.url, sid: S.sid, turn: ev.turn, path: e.dataset.c }));
    const undo = async () => {
      try {
        const r = await api(`/api/sessions/${S.sid}/rewind`, { method: "POST", body: { turn: ev.turn } });
        c.querySelector(".row").innerHTML = `<span class="faint">↺ Restored ${r.restored.length} file(s) to how they were before this turn.${r.not_restored?.length ? ` <b>Not restored</b> (20 MB or more, no copy is kept): ${esc(r.not_restored.join(", "))}` : ""}${r.in_use?.length ? ` <b>Not restored</b> (open in another program; close it and try again): ${esc(r.in_use.join(", "))}` : ""}</span>${r.in_use?.length ? " <button class=\"ghost\" data-u>Try again</button>" : ""}`;
        const again = c.querySelector("[data-u]"); if (again) again.onclick = undo;
      } catch (e) { toast(e.message); }
    };
    c.querySelector("[data-u]").onclick = undo;
    log.append(c); scroll();
  }

  // The growing answer is drawn whole each time: at most every 60 ms, however fast its pieces come.
  function draw(b) {
    b.timer ||= setTimeout(() => {
      b.timer = null;
      if (b.rraw) { b.think.hidden = false; b.think.querySelector(".tbody").textContent = b.rraw; }
      if (b.raw) b.text.innerHTML = md(b.raw);
      scroll();
    }, 60);
  }

  function handle(ev) {
    switch (ev.type) {
      case "turn_start": S.speed = { tokens: 0, seconds: 0 }; setRunning(true); S.cur = null; S.newTurn = true; break;
      case "assistant_start": S.cur = assistantBlock(); break;
      case "text": if (!S.cur) S.cur = assistantBlock(); S.cur.raw += ev.delta; draw(S.cur); break;
      case "thinking": if (!S.cur) S.cur = assistantBlock(); S.cur.rraw += ev.delta; draw(S.cur); break;
      case "assistant_end": if (ev.cut_off) toast("The answer was cut off at the token limit. Send “continue” for the rest."); if (ev.stuck) toast("The model got stuck repeating the same text, so the answer ended here. Send your question again."); break;
      case "tool_call": toolCard(S.cur, ev); break;
      case "tool_result": toolResult(ev); break;
      case "approval": approvalCard(ev); break;
      case "approval_done": approvalDone(ev.id, ev.decision); break;
      case "clarify": clarifyCard(ev); break;
      case "clarify_done": clarifyDone(ev.id, ev.text); break;
      case "idle": if (S.running || S.lost) { S.lost = false; setRunning(false); openSession(S.sid).catch(e => toast(e.message)); } break;
      case "files_changed": filesCard(ev); break;
      case "notice": log.append(el("div", "hint", esc(ev.text))); scroll(); break;
      case "status": { const s = el("div", "faint status", esc(ev.text)); log.append(s); scroll(); break; }
      case "subagent": {  // its events come wrapped
        const e = ev.event || {}, role = ev.role === "verifier" ? "Independent verification" : "Subagent";
        if (e.type === "subagent_start") log.append(el("div", "faint status", `${role}: ${esc(String(e.goal || ev.role || "").split("\n")[0])}`));
        else if (e.type === "subagent_end" && ev.role !== "verifier") log.append(el("div", "faint status", "Subagent: finished"));
        scroll(); break;
      }
      case "verify_start": log.append(el("div", "faint status", "Verifying the work…")); break;
      case "verify_end": log.append(el("div", "faint status", ev.passed ? "Verification: passed" : "Verification: found problems, the agent corrects them")); scroll(); break;
      case "doubts": log.append(el("div", "faint status", "To check against the sources: " + esc(ev.items.map(x => (x.what || []).join(", ") || x.text).join(" · ")))); scroll(); break;
      case "usage": $("#usage").textContent = ev.context_length ? `${Math.round(100 * ev.prompt_tokens / ev.context_length)}% context` : ""; break;
      case "speed": if (ev.seconds) { S.speed.tokens += ev.tokens; S.speed.seconds += ev.seconds; $("#speed").textContent = `${(S.speed.tokens / S.speed.seconds).toFixed(1)} tok/s`; } break;
      case "error": log.append(el("div", "bubble errbox", `<div class="head">Error</div><div class="what">${esc(ev.text)}</div>`)); scroll(); break;
      case "turn_end": setRunning(false); S.cur = null; break;
    }
  }

  // ------------------------------------------------ composer
  function drawChips() {
    const c = $("#chips");
    c.innerHTML = S.images.map((u, i) => `<span class="chip"><img src="${u}"><a data-i="${i}">×</a></span>`).join("");
    c.querySelectorAll("[data-i]").forEach(a => a.onclick = () => { S.images.splice(+a.dataset.i, 1); drawChips(); });
    fit();
  }
  function addImageFile(f) {
    if (!f || !f.type.startsWith("image/")) return;
    const r = new FileReader();
    r.onload = () => { S.images.push(r.result); drawChips(); };
    r.readAsDataURL(f);
  }
  input.addEventListener("paste", e => {
    const d = e.clipboardData;
    if ([...(d.types || [])].includes("text/plain") && d.getData("text/plain").trim()) return;  // cells of Excel: text, with a picture of them
    for (const it of d.items) if (it.type.startsWith("image/")) { addImageFile(it.getAsFile()); e.preventDefault(); }
  });
  $("#attach").onclick = () => $("#file").click();
  $("#file").onchange = e => { [...e.target.files].forEach(addImageFile); e.target.value = ""; };
  document.addEventListener("dragover", e => e.preventDefault());
  document.addEventListener("drop", e => { e.preventDefault(); [...(e.dataTransfer.files || [])].forEach(addImageFile); });

  $("#probs").onclick = insertProblems;
  async function insertProblems() {
    const r = await ask("problems", { all: false });
    if (!r.problems || !r.problems.length) { toast("No errors or warnings in the open file"); return; }
    input.value = (input.value ? input.value + "\n\n" : "Fix these problems:\n\n") + r.problems.join("\n");
    fit(); input.focus();
  }

  async function submit() {
    if (S.sending) return;  // Enter pressed twice
    S.sending = true;
    try { await sendInput(); } catch (e) { toast(e.message || String(e)); } finally { S.sending = false; }
  }
  async function sendInput() {
    if ((!input.value.trim() && !S.images.length) || S.running) return;
    refreshCfg();
    if (S.gone) { send({}); return; }  // starts it again; the text stays
    while (S.opening) {  // the message is for the chat that is on its way, and for no other when that one cannot be opened
      const it = S.opening;
      try { await it; } catch (e) { if (!S.opening || S.opening === it) throw e; }
    }
    if (!S.sid) await newSession();
    await S.saving;
    let block = "";
    const r = await ask("context"); // also saves the folder's unsaved files (flintbox.saveBeforeSend)
    if (r.saved && r.saved.length) log.append(el("div", "status", `Saved before sending: ${esc(r.saved.join(", "))}`));
    if (r.unsaved && r.unsaved.length) log.append(el("div", "hint warn", `Could not be saved: ${esc(r.unsaved.join(", "))}. Flintbox works with the older text on the disk, and saving later would overwrite its changes.`));
    if (r.error) log.append(el("div", "hint warn", `The open file and the selection could not be sent along: ${esc(r.error)}`));
    if ($("#ctx").checked) {
      const c = r.context;
      if (c) {
        block = `\n\n<editor_context>\nBackground only, sent automatically – what the user has open in VS Code. Use it if the message refers to it ("this", "here", the selection); otherwise ignore it. It is not a request.\nOpen file: ${c.file} (${c.language}), cursor at line ${c.line}${c.dirty ? ", has unsaved changes" : ""}`;
        if (c.selection) block += `\nSelected lines ${c.selStart}-${c.selEnd}:\n\`\`\`${c.language}\n${c.selection}\n\`\`\``;
        block += "\n</editor_context>";
      }
    }
    for (let i = 0; i < 30 && S.ws && S.ws.readyState === 0; i++) await new Promise(r => setTimeout(r, 100));  // a new chat connects
    const text = input.value.trim();  // only now: more may have been typed meanwhile
    if ((!text && !S.images.length) || S.running) return;
    const content = text + block;
    if (!send({ type: "send", content, display: content !== text ? text : undefined, images: S.images.length ? S.images : undefined })) return;
    addUser(text, S.images);
    input.value = ""; S.images = []; drawChips();
  }
  $("#send").onclick = submit;
  $("#stop").onclick = () => send({ type: "stop" });
  input.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });

  function toast(t) { tell("toast", { text: t }); }
  window.addEventListener("unhandledrejection", e => toast(e.reason?.message || String(e.reason)));  // nothing fails without a word

  // ------------------------------------------------ messages from the extension
  window.addEventListener("message", async e => {
    const m = e.data;
    if (m.type === "reply") { const f = S.pending.get(m.id); if (f) { S.pending.delete(m.id); f(m); } return; }
    if (m.type === "status") { $("#hint") && ($("#hint").textContent = m.text); return; }
    if (m.type === "fatal" && m.notInstalled) {
      log.innerHTML = `<div class="bubble setup"><div class="head">Flintbox needs the Flintbox app</div>
        <div class="what">This extension is the VS Code side of <b>Flintbox</b>, a free, open-source agent for local and open-weight models.
        The agent itself runs in the Flintbox app, on your computer: models, tools, memory and knowledge bases are set up there.</div>
        ${m.windows ? `<ol><li>Download <b>Flintbox-Setup-&lt;version&gt;.exe</b> from the latest release and run it (no administrator rights needed).</li>
        <li>Set up a model in Flintbox (<i>Settings › Providers</i>, or the built-in engine).</li>
        <li>Come back here and press <b>Try again</b>.</li></ol>
        <div class="row"><button id="dl">Download Flintbox</button><button id="retry" class="ghost">Try again</button><button id="pick" class="ghost">Flintbox is installed elsewhere…</button></div>`
        : `<div class="what">${esc(m.text)}</div><div class="row"><button id="dl">About Flintbox</button><button id="retry" class="ghost">Try again</button></div>`}</div>`;
      $("#dl").onclick = () => tell("download");
      $("#retry").onclick = () => tell("restart");
      $("#pick")?.addEventListener("click", () => tell("pickInstall"));
      return;
    }
    if (m.type === "fatal") { log.innerHTML = `<div class="bubble errbox"><div class="head">Flintbox could not start</div><div class="what">${esc(m.text)}</div><div class="row"><button id="retry">Try again</button></div></div>`; $("#retry").onclick = () => tell("restart"); return; }
    if (m.type === "gone") {  // the server ended by itself: a crash, or a new version was installed
      S.gone = true;
      log.append(el("div", "bubble errbox", '<div class="head">The Flintbox server has ended</div><div class="what">It is started again with your next message.</div>')); scroll();
      return;
    }
    if (m.type === "init") {
      S.gone = false;
      S.url = m.url; S.token = m.token || ""; S.workspace = m.workspace; S.settings = { ...m.settings };
      $("#mode").value = m.settings.permissionMode; $("#scope").value = m.settings.fileAccess;
      $("#web").checked = !!m.settings.webAccess; $("#ctx").checked = !!m.settings.includeEditorContext;
      try { S.cfg = await api("/api/config"); fillModels(); drawGuard(); } catch (err) { toast(err.message); }
      S.noFolder = !m.hasFolder;
      const asked = m.commands || [];  // while the server started
      if (S.sid && !asked.includes("newChat")) openSession(S.sid).catch(() => newSession()).catch(e => toast(e.message)); else newSession().catch(e => toast(e.message));
      for (const type of asked) if (type !== "newChat") command(type);
      return;
    }
    if (S.url) command(m.type);
  });
  function command(type) {
    if (type === "newChat") newSession().catch(e => toast(e.message));
    if (type === "history") showHistory();
    if (type === "focusInput") input.focus();
    if (type === "insertProblems") insertProblems();
  }
  tell("ready");
})();
