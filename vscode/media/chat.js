// Flintbox chat webview: talks to the Flintbox server (REST + WebSocket) and asks the extension for VS Code things.
(function () {
  const vs = acquireVsCodeApi();
  const st = vs.getState() || {};
  const S = { url: "", workspace: "", sid: st.sid || "", ws: null, running: false, cur: null, cfg: null,
    settings: {}, images: [], pending: new Map(), seq: 0, tools: new Map(), turnTools: [] };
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
    const r = await fetch(S.url + p, { method: opt.method || "GET", headers: { "Content-Type": "application/json" },
      body: opt.body ? JSON.stringify(opt.body) : undefined });
    if (!r.ok) { let t = ""; try { t = (await r.json()).detail; } catch (_) { t = r.statusText; } throw new Error(t || `HTTP ${r.status}`); }
    return r.json();
  }

  // ------------------------------------------------ layout
  $("#app").innerHTML = `
    <div class="bar">
      <select id="model" title="Model"></select>
      <select id="mode" title="Permission mode">
        <option value="plan">Plan (read only)</option><option value="ask">Ask before changes</option>
        <option value="auto_edit">Auto-edit in folder</option><option value="yolo">YOLO</option></select>
      <select id="scope" title="Where Flintbox may create and change files">
        <option value="workspace">Files: this folder only</option><option value="machine">Files: whole computer</option></select>
      <label class="chk" title="Web search and reading web pages"><input type="checkbox" id="web"> Web</label>
    </div>
    <div id="log" class="log"><div class="hint" id="hint">Starting Flintbox…</div></div>
    <div class="composer">
      <div id="chips" class="chips"></div>
      <textarea id="in" rows="3" placeholder="Ask Flintbox… (Enter to send, Shift+Enter for a new line, paste an image)"></textarea>
      <div class="row">
        <button class="ghost" id="attach" title="Attach an image">Image</button>
        <button class="ghost" id="probs" title="Add the errors and warnings of the open file">Problems</button>
        <label class="chk" title="Send the open file's name and the selected text"><input type="checkbox" id="ctx"> Editor context</label>
        <span class="grow"></span>
        <span id="usage" class="faint"></span>
        <button id="stop" class="ghost" hidden>Stop</button>
        <button id="send">Send</button>
      </div>
      <input type="file" id="file" accept="image/*" multiple hidden>
    </div>
    <div id="hist" class="overlay" hidden></div>`;

  const log = $("#log"), input = $("#in");
  const scroll = () => { log.scrollTop = log.scrollHeight; };

  // ------------------------------------------------ settings bar
  function fillModels() {
    const sel = $("#model"), c = S.cfg;
    const opts = [];
    for (const p of c.providers || []) for (const m of p.models || []) {
      if (/embed|bge-|minilm|nomic|mxbai/i.test(m)) continue;
      opts.push([`${p.id}::${m}`, `${m} · ${p.name || p.id}`]);
    }
    const act = `${c.active.provider}::${c.active.model}`;
    if (!opts.some(o => o[0] === act) && c.active.model) opts.unshift([act, c.active.model]);
    sel.innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("") || '<option value="">no model – connect one in Flintbox › Settings</option>';
    sel.value = S.modelSel || act;
  }
  // Settings saves are chained; submit() waits for them so a message never runs under the old setting.
  S.saving = Promise.resolve();
  function patchMeta(meta) {
    if (!S.sid) return;
    const sid = S.sid;
    S.saving = S.saving.then(() => api(`/api/sessions/${sid}`, { method: "PATCH", body: { meta } })).catch(e => toast(e.message));
  }
  $("#model").onchange = e => { S.modelSel = e.target.value; const [provider, model] = e.target.value.split("::"); patchMeta({ model: { provider, model } }); };
  $("#mode").onchange = e => { tell("setting", { key: "permissionMode", value: e.target.value }); patchMeta({ permission_mode: e.target.value }); };
  $("#scope").onchange = e => { tell("setting", { key: "fileAccess", value: e.target.value }); patchMeta({ file_scope: e.target.value }); };
  $("#web").onchange = e => { tell("setting", { key: "webAccess", value: e.target.checked }); patchMeta({ web: e.target.checked }); };
  $("#ctx").onchange = e => tell("setting", { key: "includeEditorContext", value: e.target.checked });

  // ------------------------------------------------ sessions
  async function newSession() {
    const [provider, model] = ($("#model").value || "").split("::");
    const s = await api("/api/sessions", { method: "POST", body: {
      workspace: S.workspace, permission_mode: $("#mode").value, file_scope: $("#scope").value, web: $("#web").checked,
      client: "vscode", ...(model ? { model: { provider, model } } : {}) } });
    S.sid = s.id; save();
    log.innerHTML = `<div class="hint">New chat in <b>${esc(S.workspace)}</b>. Flintbox can read the folder, ${
      $("#scope").value === "workspace" ? "create and change files only inside it" : "create and change files anywhere on this computer"
    }, run PowerShell${$("#web").checked ? ", search the web" : ""} – as the permission mode allows.</div>`;
    connect();
  }

  async function openSession(sid) {
    const s = await api(`/api/sessions/${sid}`);
    S.sid = sid; save();
    log.innerHTML = "";
    const m = s.meta || {};
    // Show what the server applies; chats started in the Flintbox app may lack these keys and use its defaults.
    $("#mode").value = m.permission_mode || (S.cfg && S.cfg.permission_mode) || "ask";
    $("#scope").value = m.file_scope === "workspace" ? "workspace" : "machine";
    $("#web").checked = m.web !== false;
    if (m.model && m.model.provider) { S.modelSel = `${m.model.provider}::${m.model.model}`; fillModels(); }
    for (const msg of s.messages || []) {
      if (msg.role === "user") addUser(msg.display || textOf(msg.content), imagesOf(msg.content));
      else if (msg.role === "assistant") {
        const b = assistantBlock();
        if (msg.content) b.text.innerHTML = md(msg.content);
        for (const c of msg.tool_calls || []) toolCard(b, { id: c.id, name: c.function.name, args: c.function.arguments });
      } else if (msg.role === "tool") toolResult({ id: msg.tool_call_id, output: textOf(msg.content) });
    }
    scroll();
    connect();
  }
  const textOf = c => typeof c === "string" ? c : (c || []).filter(p => p.type === "text").map(p => p.text).join("\n");
  const imagesOf = c => typeof c === "string" ? [] : (c || []).filter(p => p.type === "image_url").map(p => p.image_url.url);

  async function showHistory() {
    const box = $("#hist");
    const all = await api("/api/sessions");
    const norm = p => (p || "").replace(/[\\/]+$/, "").toLowerCase();
    const mine = all.filter(s => norm(s.workspace) === norm(S.workspace));
    box.innerHTML = `<div class="ohead"><b>Chats in this folder</b><button class="ghost" id="hx">Close</button></div>` +
      (mine.length ? mine.map(s => `<div class="hitem" data-id="${esc(s.id)}"><span>${esc(s.title)}</span><span class="faint">${new Date((s.updated || s.created) * 1000).toLocaleString()}</span></div>`).join("")
        : '<div class="faint">No earlier chats in this folder.</div>');
    box.hidden = false;
    $("#hx").onclick = () => { box.hidden = true; };
    box.querySelectorAll(".hitem").forEach(e => e.onclick = () => { box.hidden = true; openSession(e.dataset.id).catch(err => toast(err.message)); });
  }

  // ------------------------------------------------ websocket
  function connect() {
    if (S.ws) { S.ws.onclose = null; S.ws.close(); }
    const ws = new WebSocket(S.url.replace(/^http/, "ws") + `/ws/${S.sid}`);
    S.ws = ws;
    ws.onmessage = e => { const ev = JSON.parse(e.data); if (ev.type === "replay") ev.events.forEach(handle); else handle(ev); };
    ws.onclose = ev => {
      if (ev.code === 4404) { newSession(); return; }
      setRunning(false);
      setTimeout(() => { if (S.ws === ws) connect(); }, 1500);
    };
  }
  const send = obj => { if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify(obj)); else toast("Not connected to Flintbox yet"); };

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
    const think = el("details", "think"); think.hidden = true; think.innerHTML = "<summary>Reasoning</summary><div class='tbody'></div>";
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
  function parseArgs(a) { if (typeof a !== "string") return a || {}; try { return JSON.parse(a); } catch (_) { return {}; } }
  function toolCard(b, ev) {
    const a = parseArgs(ev.args);
    const c = el("details", "tool");
    c.innerHTML = `<summary><span class="tname">${esc(ev.name)}</span> <span class="targ">${esc(summary(ev.name, a))}</span><span class="tstat"></span></summary><div class="tout"></div>`;
    if (a.path && /file$/.test(ev.name)) {
      const s = c.querySelector(".targ"); s.classList.add("link"); s.onclick = e => { e.preventDefault(); tell("open", { path: a.path }); };
    }
    (b ? b.d : log).append(c);
    S.tools.set(ev.id, c);
    scroll();
  }
  function toolResult(ev) {
    const c = S.tools.get(ev.id); if (!c) return;
    c.querySelector(".tout").textContent = String(ev.output || "").slice(0, 20000);
    c.querySelector(".tstat").textContent = ev.is_error ? " · error" : ev.ms != null ? ` · ${ev.ms} ms` : "";
    if (ev.is_error) c.classList.add("err");
  }

  function approvalCard(ev) {
    const a = ev.args || {};
    const c = el("div", "card approval");
    const edit = ev.tool === "write_file" || ev.tool === "edit_file";
    let body = "";
    if (edit) body = `<div><b>${ev.tool === "write_file" ? "Write" : "Edit"}</b> <span class="mono">${esc(a.path)}</span>${ev.outside_workspace ? ' <span class="warn">outside the folder</span>' : ""}</div>
      <button class="ghost" data-x="diff">Show the diff again</button>`;
    else if (ev.tool === "run_command") body = `<div><b>Run</b>${a.background ? " (background)" : ""}</div><pre class="mono">${esc(a.command)}</pre>`;
    else body = `<div><b>${esc(ev.tool)}</b></div><pre class="mono">${esc(JSON.stringify(a, null, 1).slice(0, 1500))}</pre>`;
    c.innerHTML = `<div class="faint">${esc(ev.agent || "Flintbox")} wants to:</div>${body}
      <div class="row"><button data-d="allow">Allow</button><button class="ghost" data-d="always">Always in this chat</button><button class="ghost" data-d="deny">Deny</button></div>
      <input class="note" placeholder="Note to Flintbox (optional, e.g. why you deny)">`;
    c.querySelectorAll("[data-d]").forEach(btn => btn.onclick = () => {
      send({ type: "approval", id: ev.id, decision: btn.dataset.d, text: c.querySelector(".note").value });
      c.className = "card done"; c.innerHTML = `<span class="faint">${btn.dataset.d === "deny" ? "Denied" : "Allowed"}: ${esc(ev.tool)} ${esc(summary(ev.tool, a))}</span>`;
    });
    const d = c.querySelector("[data-x=diff]"); if (d) d.onclick = () => tell("diff", { tool: ev.tool, args: a });
    log.append(c); scroll();
    if (edit) tell("diff", { tool: ev.tool, args: a });
  }

  function clarifyCard(ev) {
    const c = el("div", "card");
    c.innerHTML = `<div><b>${esc(ev.question)}</b></div><div class="row wrap">${(ev.options || []).map(o => `<button class="ghost" data-o="${esc(o)}">${esc(o)}</button>`).join("")}</div>
      <div class="row"><input class="note grow" placeholder="Your answer"><button data-a>Answer</button></div>`;
    const answer = v => { send({ type: "clarify", id: ev.id, decision: "answer", text: v }); c.className = "card done"; c.innerHTML = `<span class="faint">Answer: ${esc(v)}</span>`; };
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
    const c = el("div", "card files");
    c.innerHTML = `<div><b>Changed ${ev.files.length} file${ev.files.length > 1 ? "s" : ""}</b></div>` +
      ev.files.map(f => `<div class="link mono" data-p="${esc(f)}" title="${esc(f)}">${esc(rel(f))}</div>`).join("") +
      `<div class="row"><button class="ghost" data-u>Undo these changes</button></div>`;
    c.querySelectorAll("[data-p]").forEach(e => e.onclick = () => tell("open", { path: e.dataset.p }));
    c.querySelector("[data-u]").onclick = async () => {
      try {
        const r = await api(`/api/sessions/${S.sid}/rewind`, { method: "POST", body: { turn: ev.turn } });
        c.querySelector(".row").innerHTML = `<span class="faint">Restored ${r.restored.length} file(s) to how they were before this turn.</span>`;
      } catch (e) { toast(e.message); }
    };
    log.append(c); scroll();
  }

  function handle(ev) {
    switch (ev.type) {
      case "turn_start": setRunning(true); S.cur = null; break;
      case "assistant_start": S.cur = assistantBlock(); break;
      case "text": if (!S.cur) S.cur = assistantBlock(); S.cur.raw += ev.delta; S.cur.text.innerHTML = md(S.cur.raw); scroll(); break;
      case "thinking": if (!S.cur) S.cur = assistantBlock(); S.cur.think.hidden = false; S.cur.rraw += ev.delta; S.cur.think.querySelector(".tbody").textContent = S.cur.rraw; break;
      case "assistant_end": break;
      case "tool_call": toolCard(S.cur, ev); break;
      case "tool_result": toolResult(ev); break;
      case "approval": approvalCard(ev); break;
      case "clarify": clarifyCard(ev); break;
      case "files_changed": filesCard(ev); break;
      case "status": { const s = el("div", "faint status", esc(ev.text)); log.append(s); scroll(); break; }
      case "subagent_start": log.append(el("div", "faint status", `Subagent: ${esc(ev.goal || ev.role || "")}`)); break;
      case "verify_start": log.append(el("div", "faint status", "Verifying the work…")); break;
      case "verify_end": log.append(el("div", "faint status", `Verification: ${esc(ev.verdict || ev.result || "done")}`)); break;
      case "usage": $("#usage").textContent = ev.context_length ? `${Math.round(100 * ev.prompt_tokens / ev.context_length)}% context` : ""; break;
      case "error": log.append(el("div", "card errbox", esc(ev.text))); scroll(); break;
      case "turn_end": setRunning(false); S.cur = null; break;
    }
  }

  // ------------------------------------------------ composer
  function drawChips() {
    const c = $("#chips");
    c.innerHTML = S.images.map((u, i) => `<span class="chip"><img src="${u}"><a data-i="${i}">×</a></span>`).join("");
    c.querySelectorAll("[data-i]").forEach(a => a.onclick = () => { S.images.splice(+a.dataset.i, 1); drawChips(); });
  }
  function addImageFile(f) {
    if (!f || !f.type.startsWith("image/")) return;
    const r = new FileReader();
    r.onload = () => { S.images.push(r.result); drawChips(); };
    r.readAsDataURL(f);
  }
  input.addEventListener("paste", e => {
    for (const it of e.clipboardData.items) if (it.type.startsWith("image/")) { addImageFile(it.getAsFile()); e.preventDefault(); }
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
    input.focus();
  }

  async function submit() {
    const text = input.value.trim();
    if ((!text && !S.images.length) || S.running) return;
    if (!S.sid) await newSession();
    await S.saving;
    let content = text;
    if ($("#ctx").checked) {
      const r = await ask("context");
      const c = r.context;
      if (c) {
        let block = `\n\n<editor_context>\nOpen file: ${c.file} (${c.language}), cursor at line ${c.line}${c.dirty ? ", has unsaved changes" : ""}`;
        if (c.selection) block += `\nSelected lines ${c.selStart}-${c.selEnd}:\n\`\`\`${c.language}\n${c.selection}\n\`\`\``;
        content += block + "\n</editor_context>";
      }
    }
    addUser(text, S.images);
    send({ type: "send", content, display: content !== text ? text : undefined, images: S.images.length ? S.images : undefined });
    input.value = ""; S.images = []; drawChips();
  }
  $("#send").onclick = submit;
  $("#stop").onclick = () => send({ type: "stop" });
  input.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });

  function toast(t) { tell("toast", { text: t }); }

  // ------------------------------------------------ messages from the extension
  window.addEventListener("message", async e => {
    const m = e.data;
    if (m.type === "reply") { const f = S.pending.get(m.id); if (f) { S.pending.delete(m.id); f(m); } return; }
    if (m.type === "status") { $("#hint") && ($("#hint").textContent = m.text); return; }
    if (m.type === "fatal") { log.innerHTML = `<div class="card errbox">${esc(m.text)}</div><button id="retry">Try again</button>`; $("#retry").onclick = () => tell("restart"); return; }
    if (m.type === "reload") { location.reload(); return; }
    if (m.type === "init") {
      S.url = m.url; S.workspace = m.workspace; S.settings = m.settings;
      $("#mode").value = m.settings.permissionMode; $("#scope").value = m.settings.fileAccess;
      $("#web").checked = !!m.settings.webAccess; $("#ctx").checked = !!m.settings.includeEditorContext;
      try { S.cfg = await api("/api/config"); fillModels(); } catch (err) { toast(err.message); }
      if (!m.hasFolder) log.innerHTML = '<div class="hint warn">No folder is open: Flintbox works in your home folder. Open a folder (File › Open Folder) to give it a project.</div>';
      if (S.sid) openSession(S.sid).catch(() => newSession()); else newSession();
      return;
    }
    if (!S.url) return;
    if (m.type === "newChat") newSession();
    if (m.type === "history") showHistory();
    if (m.type === "focusInput") input.focus();
    if (m.type === "insertProblems") insertProblems();
  });
  tell("ready");
})();
