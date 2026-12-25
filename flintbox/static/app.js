// Flintbox web UI – chat, sessions, side panel, settings.
const $ = s => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = s => MD.esc(String(s ?? ""));
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
  if (!r.ok) { let t = await r.text(); try { t = JSON.parse(t).detail || t; } catch { } throw new Error(t || r.statusText); }
  return r.json();
};
const toast = (t, ms = 2600) => { const d = el("div", "toast", esc(t)); document.body.append(d); setTimeout(() => d.remove(), ms); };
const ago = ts => { const s = Date.now() / 1000 - ts; return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} d ago`; };

// One UI, four programs: Flintbox (agent), Flintbox RAG (knowledge bases), Flintbox Data Prep (training data),
// Flintbox Model Builder (adapt a model or build a new one)
const APP = document.documentElement.dataset.app || "core";
const APP_VIEWS = { core: ["chat", "extensions", "hub"], rag: ["chat", "knowledge", "graph"], dataprep: ["dataprep"], modelbuilder: ["start", "training", "builder", "mymodels", "evals", "insight", "inspect"], serve: ["server", "offered", "keys", "usage", "network", "hub"] }[APP];
const APP_NAMES = { core: "Flintbox", rag: "Flintbox RAG", dataprep: "Flintbox Data Prep", modelbuilder: "Flintbox Model Builder", serve: "Flintbox Serve" };
const SOLO = ["dataprep", "modelbuilder", "serve"];  // programs without conversations
const hasView = v => APP_VIEWS.includes(v);
const launchApp = async name => {
  try { await api(`/api/app/launch/${name}`, { method: "POST" }); toast(`Starting ${APP_NAMES[name]}…`); }
  catch (e) { toast(`${APP_NAMES[name]} is not installed – add it with the Flintbox installer.`, 5000); }
};

const S = { cfg: null, sessions: [], sid: null, session: null, ws: null, running: false, images: [], rtab: "plan",
  cur: null, subs: {}, cards: {}, todos: [], changed: [], view: "chat", commands: [] };

const TOOL_ICON = { read_file: "file", write_file: "pencil", edit_file: "pencil", list_dir: "folder", glob: "search", grep: "search",
  run_command: "terminal", process_output: "terminal", process_kill: "x", web_search: "globe", web_fetch: "globe", memory: "bookmark",
  skill_view: "book", skill_manage: "book", session_search: "search", todo_write: "list", session_notes: "bookmark", ask_user: "dot",
  tool_search: "plug", delegate_task: "branch", verify_work: "check", knowledge_search: "book" };
const TOOL_LABEL = { read_file: "Read", write_file: "Write", edit_file: "Edit", list_dir: "Folder", glob: "Find files", grep: "Search",
  run_command: "Command", process_output: "Process", process_kill: "Stop", web_search: "Web search", web_fetch: "Fetch page",
  memory: "Memory", skill_view: "Skill", skill_manage: "Save skill", session_search: "History", todo_write: "Plan",
  session_notes: "Notes", ask_user: "Question", tool_search: "Load tool", delegate_task: "Subagents", verify_work: "Verify",
  knowledge_search: "Knowledge base" };
const argSummary = (name, a) => {
  try { a = typeof a === "string" ? JSON.parse(a) : a; } catch { return String(a).slice(0, 120); }
  if (!a) return "";
  const k = a.command ?? a.path ?? a.query ?? a.url ?? a.pattern ?? a.name ?? a.question ?? a.goal;
  if (k) return String(k).split("\n")[0].slice(0, 140);
  if (a.tasks) return `${a.tasks.length} tasks`;
  if (a.todos) return `${a.todos.length} steps`;
  const v = Object.values(a).find(v => typeof v === "string"); return v ? v.slice(0, 120) : "";
};

// ---------------- theme & views ----------------
function setTheme(t) { document.documentElement.dataset.theme = t; localStorage.setItem("flintbox.theme", t); $("#themeBtn").innerHTML = icon(t === "dark" ? "sun" : "moon"); }
$("#themeBtn").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
function showView(v) {
  if (!hasView(v)) v = APP_VIEWS[0];
  S.view = v;
  document.querySelectorAll(".view").forEach(x => x.classList.toggle("on", x.id === "view-" + v));
  document.querySelectorAll("#nav [data-view]").forEach(b => b.classList.toggle("on", b.dataset.view === v));
  if (v !== "chat") $("#right").classList.add("hidden");
  if (v === "extensions") window.Ext?.render();
  if (v === "training") window.Train?.render();
  if (v === "mymodels") window.MyModels?.render();
  if (v === "builder") window.Builder?.render();
  if (v === "start") window.MBStart?.render();
  if (v === "dataprep") window.DataPrep?.render();
  if (APP === "serve") window.Serve?.show(v);
  if (v === "hub") window.Hub?.render();
  if (v === "knowledge") window.KB?.render();
  if (v === "graph") window.Graph?.render();
  if (v === "evals") window.Evals?.render();
  if (v === "insight") window.Insight?.render();
  if (v === "inspect") window.Inspect?.render();
  renderSessions();
}
document.querySelectorAll("#nav [data-view]").forEach(b => b.onclick = () => showView(b.dataset.view));

// ---------------- sessions ----------------
async function loadSessions() { S.sessions = (await api("/api/sessions")).map(s => ({ ...s, title: s.title === "Új beszélgetés" ? "New conversation" : s.title === "New session" ? "New conversation" : s.title })); renderSessions(); }
function renderSessions(results) {
  const box = $("#sessions"); box.innerHTML = "";
  if (results) {
    if (!results.length) box.append(el("div", "faint", "&nbsp;&nbsp;No results"));
    for (const r of results) {
      const it = el("div", "sitem", `<span class="t">${esc(r.title)}</span><span class="w">${esc(r.snip).replace(/\[/g, "<b>").replace(/\]/g, "</b>")}</span>`);
      it.onclick = () => { $("#search").value = ""; openSession(r.session_id); renderSessions(); };
      box.append(it);
    }
    return;
  }
  for (const s of S.sessions) {
    const it = el("div", "sitem" + (s.id === S.sid && S.view === "chat" ? " active" : ""),
      `<span class="t">${s.incognito ? icon("incognito", 14) + " " : ""}${esc(s.title)}</span>${s.running ? '<span class="run"></span>' : ""}<button class="del" title="Delete">${icon("x", 14)}</button>`);
    it.title = `${s.workspace} · ${ago(s.updated)}`;
    it.onclick = e => { if (e.target.closest(".del")) return; openSession(s.id); };
    if (s.incognito) it.querySelector(".del").title = "End and forget";
    it.querySelector(".del").onclick = async () => {
      if (s.incognito) return endIncognito(s.id);
      if (!confirm(`Delete this conversation?\n\n${s.title}`)) return;
      await api(`/api/sessions/${s.id}`, { method: "DELETE" });
      if (s.id === S.sid) { S.sid = null; S.session = null; showEmpty(); }
      loadSessions();
    };
    box.append(it);
  }
}
async function newSession(extra = {}) {
  if (APP === "rag") extra = { collections: S.ragSel ?? undefined, web: S.ragWeb ?? true, ...extra };
  const s = await api("/api/sessions", { method: "POST", body: { workspace: S.session?.workspace || S.cfg.default_workspace, ...extra } });
  await loadSessions(); await openSession(s.id); $("#input").focus();
  return s;
}
// An incognito conversation lives in the server's memory only (incognito.py). Ending it removes it there and from this page.
const newIncognito = () => newSession({ incognito: true }).catch(e => toast(e.message, 7000));
async function endIncognito(sid = S.sid) {
  if (!confirm("End this incognito conversation?\n\nIt is deleted from memory at once and cannot be brought back.")) return;
  await api(`/api/sessions/${sid}`, { method: "DELETE" });
  if (sid === S.sid) {
    if (S.ws) { S.ws.onclose = null; S.ws.close(); S.ws = null; }
    Object.assign(S, { sid: null, session: null, cards: {}, subs: {}, cur: null, todos: [], changed: [], images: [] });
    input.value = ""; autosize(); renderThumbs(); setRunning(false); $("#ctx").textContent = "";
    markIncognito(); window.Perf?.reset(); showEmpty(); renderRight(); setWs(S.cfg.default_workspace);
  }
  await loadSessions(); toast("The conversation is forgotten");
}
function markIncognito() { const on = !!S.session?.incognito; $("#incogTag").hidden = !on; $("#view-chat").classList.toggle("incog", on); }
async function incognitoIntro(sid) {
  const files = APP === "rag" ? "" : "<li>Files that you let the agent create or change, and what its commands leave behind</li>";
  const e = el("div", "empty incog-intro", `<h1>${icon("incognito", 24)} Incognito conversation</h1>
    <p>It exists only in memory. When you end it or close Flintbox, it is gone: no history, no search, no log, no memory entry.</p>
    <div class="iwhat"><div><b>Switched off here</b><ul><li>Saving to memory and skills</li><li>MCP connectors</li><li>The audit log</li></ul></div>
    <div><b>What can still leave a trace</b><ul>${files}<li>Websites and search engines the model uses</li><li>Windows can move memory to its page file; BitLocker protects that</li></ul></div></div>`);
  thread().innerHTML = ""; thread().append(e);
  const r = await api(`/api/sessions/${sid}/incognito`).catch(() => null);
  if (r && e.isConnected) e.querySelectorAll("ul")[1].prepend(...r.notes.map(n => el("li", "", `<b>${esc(n)}</b>`)));
}
async function openSession(sid) {
  showView("chat");
  S.sid = sid;
  const s = await api(`/api/sessions/${sid}`);
  S.session = s; S.todos = s.meta.todos || []; S.changed = s.changed_files || [];
  if (s.title === "New session" || s.title === "Új beszélgetés") s.title = "New conversation";
  $("#title").value = s.title; setWs(s.workspace);
  renderMode(); $("#verifyTgl").checked = s.meta.auto_verify ?? S.cfg.auto_verify;
  $("#ctx").textContent = "";
  markIncognito(); window.Perf?.reset();
  renderHistory(s.messages);
  setRunning(s.running);
  connectWS(sid);
  renderSessions(); renderRight(); renderRagBar();
  if (!s.incognito) localStorage.setItem(`flintbox.sid.${APP}`, sid);  // nothing about an incognito one
}
function setWs(p) { $("#wsPath").textContent = p; $("#wsChip").title = p; }
function showEmpty() {
  const t = $("#thread"); t.innerHTML = "";
  $("#title").value = "New conversation";
  const e = APP === "rag" ? el("div", "empty", `<h1>Ask your knowledge bases</h1><p>The model thinks the question through, searches your documents and – if they are not enough – the web, then answers with sources.</p>
   <div class="starters">
    <div class="starter" data-p="Summarize the most important points of the documents, with sources."><b>Summary</b>Key points with sources</div>
    <div class="starter" data-p="What do the documents say about "><b>Find a topic</b>Everything about one subject</div>
    <div class="starter" data-p="Compare what the documents say with current information on the web: "><b>Check against the web</b>Is it still up to date?</div>
    <div class="starter" data-p="Where do the documents contradict each other? List them with sources."><b>Contradictions</b>Conflicting statements</div>
   </div>`) : el("div", "empty", `<h1>How can I help?</h1><p>A local model on your machine: files, commands, web, plugins, skills, subagents. Set the workspace folder above.</p>
   <div class="starters">
    <div class="starter" data-p="Review this project: structure, main files, how to run it."><b>Project overview</b>Structure, how to run</div>
    <div class="starter" data-p="Research this on the web and summarize it with sources: "><b>Web research</b>Summary with sources</div>
    <div class="starter" data-p="Break this into steps, hand the independent parts to subagents, then verify the whole: "><b>Bigger task</b>Plan, subagents, verification</div>
    <div class="starter" data-p="Write it, run it and test it: "><b>Code with tests</b>Write, run, verify</div>
   </div>`);
  e.querySelectorAll(".starter").forEach(b => b.onclick = () => { input.value = b.dataset.p; input.focus(); autosize(); });
  renderRagBar();
  t.append(e);
}

// ---------------- websocket ----------------
function connectWS(sid) {
  if (S.ws) { S.ws.onclose = null; S.ws.close(); }
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/${sid}`);
  S.ws = ws;
  ws.onmessage = m => { if (sid === S.sid) handle(JSON.parse(m.data)); };
  ws.onclose = e => {
    if (e.code === 4401) { toast("Flintbox refused the connection: open it from the Flintbox window (access token).", 8000); return; }
    if (S.ws === ws) setTimeout(() => S.sid === sid && connectWS(sid), 1500);
  };
}
// a message sent right after a new session is created waits for its socket to open
const send = obj => {
  const ws = S.ws; if (!ws) return;
  if (ws.readyState === 1) ws.send(JSON.stringify(obj));
  else if (ws.readyState === 0) ws.addEventListener("open", () => ws.send(JSON.stringify(obj)), { once: true });
};

// ---------------- rendering ----------------
const thread = () => $("#thread");
let stick = true;
$("#chat").addEventListener("scroll", () => { const c = $("#chat"); stick = c.scrollHeight - c.scrollTop - c.clientHeight < 80; });
const scroll = force => { if (stick || force) { const c = $("#chat"); c.scrollTop = c.scrollHeight; } };

function userBubble(content, turn, display) {
  let text = content, imgs = [];
  if (Array.isArray(content)) { text = content.filter(p => p.type === "text").map(p => p.text).join("\n"); imgs = content.filter(p => p.type === "image_url").map(p => p.image_url.url); }
  if (display) text = display;
  if (typeof text === "string" && text.startsWith("[Automatic self-check FAILED")) { const d = el("div", "note", "The self-check found a problem; the agent is fixing it."); thread().append(d); return d; }
  if (typeof text === "string" && text.startsWith("[Your output was cut off")) return null;
  const b = el("div", "msg-user");
  const m = typeof text === "string" && text.match(/^(\/[\w:\-.]+)([\s\S]*)$/);
  if (m) { b.append(el("span", "slash", esc(m[1]))); b.append(document.createTextNode(m[2])); } else b.append(document.createTextNode(text || ""));
  imgs.forEach(u => { const i = el("img"); i.src = u; b.append(i); });
  if (turn) {
    const r = el("button", "ibtn turnact", icon("undo")); r.title = "Rewind to before this request (files and conversation)";
    r.onclick = () => rewindTurn(turn, display || text); b.append(r);
  }
  thread().append(b); return b;
}
function aiBlock() { const w = el("div", "msg-ai"); thread().append(w); return { body: w, seg: null }; }
function newSegment(blk) { blk.seg = { think: null, thinkRaw: "", text: null, raw: "" }; }
function addThinking(blk, delta) {
  if (!blk.seg) newSegment(blk);
  const sg = blk.seg;
  if (!sg.think) { sg.think = el("details", "think", `<summary>${icon("chev", 12).replace('class="i"', 'class="i chev"')}<span>Thinking…</span></summary><div class="tx"></div>`); blk.body.append(sg.think); }
  sg.thinkRaw += delta; sg.think.querySelector(".tx").textContent = sg.thinkRaw;
}
let renderTimer = null;
function addText(blk, delta) {
  if (!blk.seg) newSegment(blk);
  const sg = blk.seg;
  if (!sg.text) { sg.text = el("div", "md"); blk.body.append(sg.text); }
  sg.raw += delta;
  if (sg.think) sg.think.querySelector("summary span").textContent = "Reasoning";
  if (!renderTimer) renderTimer = setTimeout(() => { renderTimer = null; sg.text.innerHTML = MD.render(sg.raw); scroll(); }, 60);
}
function finishSegment(blk, content) {
  const sg = blk.seg; if (!sg) return;
  if (sg.think) sg.think.querySelector("summary span").textContent = "Reasoning";
  if (content && sg.text) sg.text.innerHTML = MD.render(content);
  else if (content) { sg.text = el("div", "md", MD.render(content)); blk.body.append(sg.text); }
}
// "28.4 tokens/s · 406 tokens" under an answer: all model calls of one request together
function speedLine(blk, sp) {
  if (!blk || !sp?.seconds) return;
  const t = blk.speed = { tokens: (blk.speed?.tokens || 0) + sp.tokens, seconds: (blk.speed?.seconds || 0) + sp.seconds };
  blk.speedEl = blk.speedEl || el("div", "speed");
  blk.speedEl.textContent = `${(t.tokens / t.seconds).toFixed(1)} tokens/s · ${t.tokens.toLocaleString("en-US")} tokens`;
  blk.speedEl.title = `Written in ${t.seconds.toFixed(1)} s, reasoning and tool calls included. Reading the conversation is not counted.`;
  blk.body.append(blk.speedEl);  // stays the last line
}
function toolCard(parent, id, name, args) {
  const d = el("details", "tool run");
  const mcp = name.startsWith("mcp__");
  const label = mcp ? name.split("__").slice(1).join(" · ") : (TOOL_LABEL[name] || name);
  d.innerHTML = `<summary>${icon(mcp ? "plug" : TOOL_ICON[name] || "tool", 14)}<span class="nm">${esc(label)}</span><span class="ar">${esc(argSummary(name, args))}</span><span class="st"></span></summary><div class="body"></div>`;
  let pretty = args; try { pretty = JSON.stringify(JSON.parse(args), null, 2); } catch { }
  const pa = el("pre"); pa.textContent = pretty; d.querySelector(".body").append(pa);
  parent.append(d); S.cards[id] = d; return d;
}
function toolResult(id, output, isErr, ms, guard, images) {
  const d = S.cards[id]; if (!d) return;
  d.classList.remove("run"); if (isErr) d.classList.add("err");
  if (guard?.signals?.length) { d.classList.add("guarded"); d.title = "Flintbox guard: " + guard.signals.join("; "); }
  d.querySelector(".st").textContent = isErr ? "error" : (ms != null ? (ms > 1000 ? (ms / 1000).toFixed(1) + " s" : ms + " ms") : "");
  const p = el("pre"); p.textContent = output; d.querySelector(".body").append(p);
  for (const u of images || []) { const i = el("img"); i.src = u; i.alt = "Image from the tool"; d.querySelector(".body").append(i); }
}
function renderHistory(msgs) {
  const t = thread(); t.innerHTML = ""; S.cards = {}; S.subs = {}; S.cur = null;
  if (!msgs.length) { if (S.session?.incognito) incognitoIntro(S.sid); else showEmpty(); $("#title").value = S.session?.title || ""; return; }
  let blk = null;
  for (const m of msgs) {
    if (m.role === "user") { userBubble(m.content, m._turn, m.display); blk = null; continue; }
    if (m.role === "assistant") {
      if (!blk) blk = aiBlock();
      newSegment(blk);
      if (m.reasoning) addThinking(blk, m.reasoning);
      finishSegment(blk, m.content);
      for (const tc of m.tool_calls || []) toolCard(blk.body, tc.id, tc.function.name, tc.function.arguments);
      speedLine(blk, m.speed);
    } else if (m.role === "tool") toolResult(m.tool_call_id, m.content, m.is_error, null, null, m.images);
  }
  scroll(true);
}
function setRunning(r) {
  S.running = r;
  const b = $("#sendBtn"); b.innerHTML = icon(r ? "stop" : "up"); b.title = r ? "Stop" : "Send (Enter)";
  if (!r) document.querySelectorAll(".status-line").forEach(e => e.remove());
}
function ragNote(parent, hits, error) {
  if (!hits?.length && !error) return;
  const files = [...new Set((hits || []).map(h => h.title))];
  const d = el("details", "ragnote", `<summary>${icon("book", 13)} ${error ? "Knowledge base: error" : `Knowledge base: ${hits.length} excerpts · ${esc(files.slice(0, 3).join(", "))}${files.length > 3 ? "…" : ""}`}</summary>
    <div>${error ? esc(error) : hits.map((h, i) => `<div class="faint">[${i + 1}] <span class="mono">${esc(h.path)}</span> · part ${h.part} · ${esc(h.collection)}</div>`).join("")}</div>`);
  parent.append(d); scroll();
}
function statusLine(text) {
  let s = document.querySelector(".status-line");
  if (!s) s = el("div", "status status-line", "<span></span>");
  s.querySelector("span").textContent = text; thread().append(s); scroll();
}
function subCard(ev) {
  let c = S.subs[ev.sub_id];
  if (!c) {
    const isV = ev.role === "verifier";
    const box = el("div", "sub" + (isV ? " verify" : ""));
    box.innerHTML = `<div class="hd">${icon(isV ? "check" : "branch", 14)}<b>${isV ? "Independent verification" : "Subagent"}</b><span class="badge">${esc(ev.role || "worker")}</span><span class="spacer"></span><span class="st faint">working…</span></div>
      <div class="goal"></div><div class="steps"></div><details><summary>Report</summary><div class="md rep" style="margin-top:6px"></div></details>`;
    (S.cur ? S.cur.body : thread()).append(box);
    c = S.subs[ev.sub_id] = { box };
  }
  return c;
}
function handleSub(ev) {
  const c = subCard(ev), e = ev.event;
  if (e.type === "subagent_start") c.box.querySelector(".goal").textContent = e.goal.split("\n")[0];
  else if (e.type === "tool_call") { const s = el("span", "", esc((e.name.startsWith("mcp__") ? e.name.split("__").pop() : e.name) + " " + argSummary(e.name, e.args).slice(0, 36))); s.dataset.id = e.id; c.box.querySelector(".steps").append(s); }
  else if (e.type === "tool_result" && e.is_error) c.box.querySelector(`.steps span[data-id="${e.id}"]`)?.classList.add("err");
  else if (e.type === "subagent_end") { c.box.querySelector(".st").textContent = "done"; c.box.querySelector(".rep").innerHTML = MD.render(e.result || ""); }
  scroll();
}
function approvalCard(ev) {
  const c = el("div", "ask"); c.dataset.ask = ev.id;
  const a = ev.args; let detail;
  if (ev.tool === "run_command") detail = `<pre>${esc(a.command)}</pre>${a.cwd ? `<div class="faint">folder: ${esc(a.cwd)}</div>` : ""}`;
  else if (ev.tool === "write_file") detail = `<div class="faint mono">${esc(a.path)}</div><pre>${esc((a.content || "").split("\n").slice(0, 60).join("\n"))}</pre>`;
  else if (ev.tool === "edit_file") detail = `<div class="faint mono">${esc(a.path)}</div><pre class="diff">${(a.old_text || "").split("\n").map(l => `<span class="del">- ${esc(l)}</span>`).join("\n")}\n${(a.new_text || "").split("\n").map(l => `<span class="add">+ ${esc(l)}</span>`).join("\n")}</pre>`;
  else detail = `<pre>${esc(JSON.stringify(a, null, 2))}</pre>`;
  const label = ev.tool.startsWith("mcp__") ? ev.tool.split("__").slice(1).join(" · ") : (TOOL_LABEL[ev.tool] || ev.tool);
  const why = ev.reason ? `<div class="${ev.guard ? "errbox" : "faint"}" style="margin:6px 0">${ev.guard ? "<b>Flintbox guard:</b> " : "Asks because the command "}${esc(ev.reason)}${ev.every_mode ? " It asks in every permission mode, also in Fully automatic. You can change that in Settings › Advanced." : ""}</div>` : "";
  c.innerHTML = `<h4>Approve: ${esc(label)}${ev.agent ? `<span class="badge">${esc(ev.agent)}</span>` : ""}${ev.outside_workspace ? '<span class="badge err">outside the workspace</span>' : ""}${ev.guard ? '<span class="badge warn">guard</span>' : ""}</h4>${why}${detail}
    <div class="btns"><button class="btn pri" data-d="allow">Allow</button>${ev.guard ? "" : '<button class="btn" data-d="always">Always, in this conversation</button>'}<button class="btn ghost" data-d="deny">Deny</button><input class="inp grow" placeholder="Message to the agent (optional)" style="min-width:160px"></div>`;
  c.querySelectorAll("button[data-d]").forEach(b => b.onclick = () => {
    send({ type: "approval", id: ev.id, decision: b.dataset.d, text: c.querySelector("input").value });
    approvalDone(ev.id, b.dataset.d);
  });
  c.dataset.label = label;
  (S.cur ? S.cur.body : thread()).append(c); scroll(true);
}
// answered here, in another window, by a changed permission mode, or not at all (stopped)
const DECIDED = { allow: "Allowed", always: "Allowed", mode: "Allowed by the changed setting", deny: "Denied", stopped: "Not run" };
function approvalDone(id, decision) {
  const c = document.querySelector(`.ask[data-ask="${id}"]`); if (!c) return;
  c.className = "note"; c.textContent = `${DECIDED[decision] || decision}: ${c.dataset.label}`;
}
function clarifyCard(ev) {
  const c = el("div", "ask");
  c.innerHTML = `<h4>Question</h4><div class="md">${MD.render(ev.question)}</div><div class="btns opts">${(ev.options || []).map(o => `<button class="btn">${esc(o)}</button>`).join("")}</div>
    <div class="btns"><input class="inp grow" placeholder="Your own answer"><button class="btn pri">Answer</button></div>`;
  const answer = v => { send({ type: "clarify", id: ev.id, decision: "answer", text: v }); c.className = "note"; c.textContent = "Answer: " + v; };
  c.querySelectorAll(".opts .btn").forEach(b => b.onclick = () => answer(b.textContent));
  const inp = c.querySelector("input"); c.querySelector(".btn.pri").onclick = () => inp.value && answer(inp.value);
  inp.onkeydown = e => { if (e.key === "Enter" && inp.value) answer(inp.value); };
  (S.cur ? S.cur.body : thread()).append(c); scroll(true);
}
function handle(ev) {
  window.Perf?.event(ev);
  switch (ev.type) {
    case "replay": ev.events.forEach(handle); break;
    case "turn_start": setRunning(true); S.cur = aiBlock(); statusLine("Working…"); break;
    case "assistant_start": if (!S.cur) S.cur = aiBlock(); newSegment(S.cur); statusLine("Answering…"); break;
    case "thinking": if (S.cur) { addThinking(S.cur, ev.delta); statusLine("Thinking…"); } break;
    case "text": if (S.cur) addText(S.cur, ev.delta); break;
    case "assistant_end": if (S.cur) { finishSegment(S.cur, ev.content); speedLine(S.cur, S.cur.last); S.cur.last = null; scroll(); } break;
    case "tool_call": toolCard(S.cur.body, ev.id, ev.name, ev.args); statusLine((TOOL_LABEL[ev.name] || ev.name) + "…"); scroll(); break;
    case "tool_result": toolResult(ev.id, ev.output, ev.is_error, ev.ms, ev.guard, ev.images); break;
    case "subagent": handleSub(ev); break;
    case "approval": approvalCard(ev); break;
    case "approval_done": approvalDone(ev.id, ev.decision); break;
    case "clarify": clarifyCard(ev); break;
    case "verify_start": statusLine("Independent verification running…"); break;
    case "verify_end": {
      const v = Object.values(S.subs).filter(s => s.box.classList.contains("verify")).pop();
      if (v) { v.box.classList.add(ev.passed ? "pass" : "fail"); v.box.querySelector(".st").textContent = ev.passed ? "passed" : "found problems"; }
      break;
    }
    case "todo": S.todos = ev.todos; if (S.rtab === "plan") renderRight(); if (ev.todos.length && $("#right").classList.contains("hidden") && S.view === "chat") $("#right").classList.remove("hidden"); break;
    case "notes": if (S.session) S.session.meta.notes = ev.notes; if (S.rtab === "context") renderRight(); break;
    case "usage": updateCtx(ev.prompt_tokens, ev.context_length); break;
    case "speed": S.cur && (S.cur.last = ev); break;
    case "files_changed": S.changed = [...new Set([...S.changed, ...ev.files])]; if (S.rtab === "files") renderRight(); break;
    case "compacted": thread().append(el("div", "note", "The earlier conversation was compacted to fit the context.")); break;
    case "status": statusLine(ev.text); break;
    case "rag": if (S.cur) ragNote(S.cur.body, ev.hits, ev.error); break;
    case "error": (S.cur ? S.cur.body : thread()).append(el("div", "errbox", esc(ev.text))); scroll(); break;
    case "session_updated": $("#title").value = ev.title; loadSessions(); break;
    case "memory_updated": if (S.rtab === "memory") renderRight(); break;
    case "skills_updated": S.commands = []; break;
    case "turn_end": setRunning(false); S.cur = null; loadSessions(); break;
  }
}
function updateCtx(used, total) {
  const pct = Math.round(used / total * 100), c = $("#ctx");
  c.textContent = `${pct}% context`; c.className = "ctx" + (pct > 75 ? " crit" : pct > 50 ? " hi" : "");
  c.title = `${used.toLocaleString()} / ${total.toLocaleString()} tokens`;
}

// ---------------- composer + slash commands ----------------
const input = $("#input");
function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 260) + "px"; }
let slashIdx = 0, slashItems = [];
async function updateSlash() {
  const v = input.value, pop = $("#slashpop");
  const m = APP === "core" && v.match(/^\/([\w:\-.]*)$/);
  if (!m) { pop.classList.remove("on"); return; }
  if (!S.commands.length) S.commands = await api("/api/commands");
  const q = m[1].toLowerCase();
  slashItems = S.commands.filter(c => c.name.toLowerCase().includes(q) || (c.description || "").toLowerCase().includes(q)).slice(0, 40);
  slashIdx = Math.min(slashIdx, Math.max(0, slashItems.length - 1));
  pop.innerHTML = slashItems.length ? "" : '<div><span>No such command or skill</span></div>';
  slashItems.forEach((c, i) => {
    const d = el("div", i === slashIdx ? "on" : "", `<b>/${esc(c.name)}</b><span>${c.kind === "skill" ? "skill · " : ""}${esc(c.description)}</span>`);
    d.onmousedown = e => { e.preventDefault(); pickSlash(i); };
    pop.append(d);
  });
  pop.classList.add("on");
}
function pickSlash(i) { const c = slashItems[i]; if (!c) return; input.value = `/${c.name} `; $("#slashpop").classList.remove("on"); input.focus(); autosize(); }
input.addEventListener("input", () => { autosize(); updateSlash(); });
input.addEventListener("keydown", e => {
  const popOn = $("#slashpop").classList.contains("on");
  if (popOn && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); slashIdx = (slashIdx + (e.key === "ArrowDown" ? 1 : -1) + slashItems.length) % Math.max(1, slashItems.length); updateSlash(); return; }
  if (popOn && (e.key === "Tab" || e.key === "Enter")) { e.preventDefault(); pickSlash(slashIdx); return; }
  if (popOn && e.key === "Escape") { $("#slashpop").classList.remove("on"); return; }
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
});
input.addEventListener("blur", () => setTimeout(() => $("#slashpop").classList.remove("on"), 150));
input.addEventListener("paste", e => { for (const it of e.clipboardData.items) if (it.type.startsWith("image/")) { e.preventDefault(); readImage(it.getAsFile()); } });
$("#composer").addEventListener("dragover", e => e.preventDefault());
$("#composer").addEventListener("drop", e => { e.preventDefault(); [...e.dataTransfer.files].forEach(attachFile); });
$("#attachBtn").onclick = () => $("#fileInput").click();
$("#fileInput").onchange = e => { [...e.target.files].forEach(attachFile); e.target.value = ""; };
function readImage(f) { const r = new FileReader(); r.onload = () => { S.images.push(r.result); renderThumbs(); }; r.readAsDataURL(f); }
async function attachFile(f) {
  if (f.type.startsWith("image/")) return readImage(f);
  if (!S.sid) await newSession();
  const r = new FileReader();
  r.onload = async () => {
    const res = await api(`/api/upload/${S.sid}`, { method: "POST", body: { name: f.name, data: r.result } });
    input.value += (input.value ? "\n" : "") + `[Attached file: ${res.path}]`; autosize();
  };
  r.readAsDataURL(f);
}
function renderThumbs() {
  const t = $("#thumbs"); t.innerHTML = "";
  S.images.forEach((u, i) => { const im = el("img"); im.src = u; im.title = "Remove"; im.onclick = () => { S.images.splice(i, 1); renderThumbs(); }; t.append(im); });
}
async function submit() {
  if (S.running) { send({ type: "stop" }); return; }
  const text = input.value.trim();
  if (!text && !S.images.length) return;
  if (!S.sid) await newSession();
  if (thread().querySelector(".empty")) thread().innerHTML = "";
  const content = S.images.length ? [{ type: "text", text }, ...S.images.map(u => ({ type: "image_url", image_url: { url: u } }))] : text;
  userBubble(content);
  send({ type: "send", content: text, images: S.images });
  input.value = ""; S.images = []; renderThumbs(); autosize(); scroll(true);
}
$("#sendBtn").onclick = submit;
async function rewindTurn(turn, text) {
  if (S.running) return toast("Stop the run first");
  if (!confirm("Rewind to before this request?\n\nFiles changed since the request are restored, the conversation is deleted from here on, and the request text goes back into the input box.")) return;
  const r = await api(`/api/sessions/${S.sid}/rewind`, { method: "POST", body: { turn, conversation: true } });
  toast(`Restored: ${r.restored.length} files`);
  await openSession(S.sid); input.value = text; autosize();
}

// ---------------- top bar ----------------
$("#title").onchange = async e => { if (S.sid) { await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { title: e.target.value } }); loadSessions(); } };
$("#wsChip").onclick = async () => {
  toast("Pick a folder in the dialog");
  const r = await api("/api/pick-folder", { method: "POST", body: { initial: S.session?.workspace || S.cfg.default_workspace } });
  if (!r.path) return;
  if (S.sid) { await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { workspace: r.path } }); S.session.workspace = r.path; }
  if (!S.session?.incognito) S.cfg.default_workspace = r.path;
  setWs(r.path); loadSessions();
};
function renderMode() { $("#modeSel").value = S.session?.meta.permission_mode || S.cfg.permission_mode; }
$("#modeSel").onchange = async e => {
  if (!S.sid) await newSession();
  await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { permission_mode: e.target.value } } });
  S.session.meta.permission_mode = e.target.value;
};
// the guard next to the mode: the same setting as in Settings › Advanced, so it applies to every conversation
async function renderGuard() {
  const sel = $("#guardSel"), s = await api("/api/security").catch(() => null);
  const level = s?.injection_guard || S.cfg.security?.injection_guard || "strict";
  const floor = GUARD.findIndex(g => g[0] === s?.policy?.injection_guard);  // the organization's lowest level
  sel.innerHTML = GUARD.map(([l, name, about], i) => `<option value="${l}" title="${esc(about)}" ${floor >= 0 && i > floor ? "disabled" : ""}>Guard: ${name.split(" ")[0].toLowerCase()}</option>`).join("");
  sel.value = level;
  sel.classList.toggle("off", level === "off");
  sel.title = `Flintbox guard, for all conversations. ${GUARD.find(g => g[0] === level)[2]}`;
}
$("#guardSel").onchange = async e => {
  const level = e.target.value;
  try {
    if (level === "off" && !confirm(GUARD_OFF)) return;
    const cfg = await api("/api/config");  // fresh: another program may have changed it
    cfg.security = { ...cfg.security, injection_guard: level };
    S.cfg = await api("/api/config", { method: "PUT", body: cfg });
  } finally { renderGuard(); }
};
$("#verifyTgl").onchange = async e => {
  if (!S.sid) await newSession();
  await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { auto_verify: e.target.checked } } });
  S.session.meta.auto_verify = e.target.checked;
};
function renderModels() {
  const sel = $("#modelSel"); sel.innerHTML = "";
  for (const p of S.cfg.providers) {
    const g = el("optgroup"); g.label = p.name;
    const models = new Set((p.models || []).filter(m => !/embed|bge-|minilm|nomic|mxbai/i.test(m) || (S.cfg.active.provider === p.id && S.cfg.active.model === m)));
    if (S.cfg.active.provider === p.id && S.cfg.active.model) models.add(S.cfg.active.model);
    if (!models.size) models.add("");
    for (const m of models) { const o = el("option"); o.value = `${p.id}::${m}`; o.textContent = m || `${p.name} (default)`; g.append(o); }
    sel.append(g);
  }
  const add = el("option"); add.value = "__add__"; add.textContent = "+ New model connection…"; sel.append(add);
  sel.value = `${S.cfg.active.provider}::${S.cfg.active.model}`;
}
$("#modelSel").onchange = async e => {
  if (e.target.value === "__add__") { renderModels(); Conn.open(null); return; }
  const [provider, model] = e.target.value.split("::");
  S.cfg.active = { provider, model }; S.cfg = await api("/api/config", { method: "PUT", body: S.cfg });
  if (!warmUp(provider)) toast(`Model: ${model || provider}`);
  if (S.session?.incognito && thread().querySelector(".incog-intro")) incognitoIntro(S.sid);
};
// A Flintbox engine model starts as soon as it is chosen, so the first message does not wait for the loading.
function warmUp(pid) {
  const p = S.cfg.providers.find(x => x.id === pid);
  if (!p?.engine) return false;
  const name = p.name.replace(/^(llama\.cpp|PolyStrata) · /, "");
  toast(`Starting ${name}… a large model takes up to a minute or two`, 5000);
  api(`/api/engine/models/${p.engine}/start`, { method: "POST" })
    .then(() => { if (S.cfg.active.provider === pid) toast(`${name} is ready`, 4000); })
    .catch(e => toast(`${name} did not start: ${e.message.slice(0, 400)}`, 10000));
  return true;
}
async function chooseModel(provider, model) {
  S.cfg = await api("/api/config");  // the model may be newer than this page's copy
  S.cfg.active = { provider, model };
  await saveCfg(true);
  if (!warmUp(provider)) toast(`Model: ${model || provider}`);
}
$("#togglePanel").onclick = () => $("#right").classList.toggle("hidden");
// narrow window: the panel covers the chat, so a click into the chat puts it away
$("#view-chat").addEventListener("pointerdown", e => { if (matchMedia("(max-width: 1020px)").matches && !e.target.closest(".topbar")) $("#right").classList.add("hidden"); });
$("#newSession").onclick = () => newSession();
$("#newIncognito").onclick = () => newIncognito();
$("#incogEnd").onclick = () => endIncognito();
$("#perfBtn").onclick = () => Perf.toggle();
document.addEventListener("keydown", e => { if (!SOLO.includes(APP) && (e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "n") { e.preventDefault(); newIncognito(); } });
document.addEventListener("keydown", e => { if (e.key === "Escape") $("#modalRoot .close")?.click(); });
document.addEventListener("keydown", e => { if (!SOLO.includes(APP) && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); newSession(); } });
let searchT;
$("#search").oninput = e => {
  clearTimeout(searchT); const q = e.target.value.trim();
  searchT = setTimeout(async () => q ? renderSessions(await api(`/api/search?q=${encodeURIComponent(q)}`)) : renderSessions(), 250);
};

// ---------------- right panel ----------------
document.querySelectorAll("#rtabs button").forEach(b => b.onclick = () => {
  S.rtab = b.dataset.t; document.querySelectorAll("#rtabs button").forEach(x => x.classList.toggle("on", x === b)); renderRight();
});
async function renderRight() {
  const p = $("#rpane"); p.innerHTML = "";
  if (S.rtab === "plan") {
    if (!S.todos.length) p.append(el("div", "muted", "For multi-step tasks the agent keeps its plan here."));
    for (const t of S.todos) p.append(el("div", `todo ${t.status}`, `<span class="bx">${t.status === "done" ? icon("check", 11) : ""}</span><span>${esc(t.content)}</span>`));
    return;
  }
  if (S.rtab === "files") {
    p.append(el("label", "", "Files changed in this conversation"));
    const fl = el("div", "flist");
    if (!S.changed.length) fl.append(el("div", "faint", "No changes yet."));
    for (const f of S.changed) { const d = el("div", "", esc(f)); d.title = f; d.onclick = () => viewFile(f); fl.append(d); }
    p.append(fl);
    p.append(el("div", "faint", "The rewind button next to any of your requests restores the files and the conversation."));
    return;
  }
  if (S.rtab === "memory") {
    const m = await api("/api/memory");
    p.innerHTML = `<div><label>About you (USER.md) – visible in every conversation</label><textarea class="inp" id="mUser" rows="7">${esc(m.user)}</textarea></div>
      <div><label>The agent's notes (MEMORY.md)</label><textarea class="inp" id="mMem" rows="9">${esc(m.memory)}</textarea></div>
      <div class="faint">Entries are separated by §. The agent adds to it itself with the memory tool.</div>
      <div><button class="btn pri" id="mSave">Save</button></div>`;
    $("#mSave").onclick = async () => { await api("/api/memory", { method: "PUT", body: { user: $("#mUser").value, memory: $("#mMem").value } }); toast("Memory saved"); };
    return;
  }
  if (S.rtab === "context") {
    if (!S.session) { p.append(el("div", "muted", "Start or open a conversation.")); return; }
    const meta = S.session.meta, personas = await api("/api/personas");
    p.innerHTML = `<div><label>Persona</label><select class="inp" id="cPersona"><option value="">None</option>${personas.map(x => `<option value="${esc(x.id)}" ${meta.persona === x.id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></div>
      <div><label>Instructions for this conversation</label><textarea class="inp" id="cInstr" rows="6" placeholder="e.g. Answer in English. The project is Python 3.12 + FastAPI. Do not add dependencies.">${esc(meta.instructions)}</textarea></div>
      <div><label>Knowledge bases (RAG)</label><div id="cColl" class="mpick" style="max-height:160px"></div>
        <label class="switch" style="margin-top:6px"><input type="checkbox" id="cRagAuto" ${meta.rag_auto === false ? "" : "checked"}><span class="tr"></span>Search automatically for every question</label>
        <div class="faint" style="margin-top:4px">When off, the agent only searches when it needs to (knowledge_search).</div></div>
      <div><label>Reference files and folders</label><div id="cKn" style="display:flex;flex-direction:column;gap:5px"></div>
        <div class="btns"><input class="inp grow" id="cKnPath" placeholder="Path"><button class="btn sm" id="cKnAdd">Add</button><button class="btn sm" id="cKnPick">Browse…</button></div></div>
      <div><label>Living notes – survive compaction, the agent writes them too</label><textarea class="inp" id="cNotes" rows="6">${esc(meta.notes)}</textarea></div>
      <div><button class="btn pri" id="cSave">Save</button></div>`;
    let kn = [...(meta.knowledge || [])];
    const cb = p.querySelector("#cColl");
    const colls = await api("/api/rag/collections").catch(() => []), on = new Set(meta.collections || []);
    if (!cb.isConnected) return;  // a newer render replaced this one
    if (!colls.length) cb.innerHTML = '<span class="faint">No knowledge base yet. <a href="#" id="cGoKb">Create one in Flintbox RAG</a></span>';
    for (const k of colls) cb.append(el("label", "", `<input type="checkbox" value="${esc(k.id)}" ${on.has(k.id) ? "checked" : ""}><span>${esc(k.name)} <span class="faint">· ${k.n_docs} docs</span></span>`));
    $("#cGoKb")?.addEventListener("click", e => { e.preventDefault(); launchApp("rag"); });
    const drawKn = () => { const b = $("#cKn"); b.innerHTML = ""; kn.forEach((k, i) => { const d = el("div", "kitem", `<span title="${esc(k)}">${esc(k)}</span><button class="ibtn" style="width:22px;height:22px">${icon("x", 13)}</button>`); d.querySelector("button").onclick = () => { kn.splice(i, 1); drawKn(); }; b.append(d); }); };
    drawKn();
    $("#cKnAdd").onclick = () => { const v = $("#cKnPath").value.trim(); if (v) { kn.push(v); $("#cKnPath").value = ""; drawKn(); } };
    $("#cKnPick").onclick = async () => { const r = await api("/api/pick-folder", { method: "POST", body: { initial: S.session.workspace } }); if (r.path) { kn.push(r.path); drawKn(); } };
    $("#cSave").onclick = async () => {
      S.session = await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { persona: $("#cPersona").value, instructions: $("#cInstr").value, notes: $("#cNotes").value, knowledge: kn,
        collections: [...document.querySelectorAll("#cColl input:checked")].map(i => i.value), rag_auto: $("#cRagAuto").checked } } });
      toast("Saved");
    };
  }
}
async function viewFile(path) {
  const r = await api(`/api/file?path=${encodeURIComponent(path)}`).catch(() => null);
  modal(`<h2 class="mono" style="font-size:13px">${esc(path)}</h2><div class="md"><pre><code>${esc(r ? r.content : "(the file does not exist)")}</code></pre></div>`);
}

// ---------------- modal / settings ----------------
function modal(html, nav, small) {
  const root = $("#modalRoot");
  root.innerHTML = `<div class="modal-bg"><div class="modal ${small ? "small" : nav ? "" : "plain"}">${nav || ""}<button class="ibtn close" title="Close">${icon("x")}</button><div class="mbody"><div id="mcontent">${html}</div></div></div></div>`;
  const close = () => root.innerHTML = "";
  root.querySelector(".close").onclick = close;
  root.querySelector(".modal-bg").onmousedown = e => { if (e.target.classList.contains("modal-bg")) close(); };
  return { root, close, body: root.querySelector("#mcontent") };
}
// level, name, what it does
const GUARD = [
  ["strict", "Strict (recommended)", "After reading web pages, search results or MCP answers, commands and other risky actions ask first in every permission mode."],
  ["standard", "Standard", "The same, but Fully automatic is not interrupted. Only reading credential files, commands with keys and changes to Flintbox's own data still ask there."],
  ["off", "Off", "No guard: outside content is not checked or marked, nothing asks because of it, and keys are not kept from being sent to the web. Only the permission mode decides."],
];
const GUARD_OFF = "Switch the prompt-injection guard off? A web page, a file or a tool's answer could then steer the agent without a question, and keys are no longer kept from being sent out.";
const SECTIONS = { models: "Models", share: "Network sharing", soul: "Identity and memory", personas: "Personas", secrets: "Keys and web", engine: "Engine (llama.cpp)", data: "Data and backups", advanced: "Advanced" };
function openSettings(sec = "models") {
  const allowed = { core: Object.keys(SECTIONS), rag: ["models", "secrets", "data"], lora: ["models", "engine", "secrets", "data"], dataprep: ["models", "secrets", "data"], modelbuilder: ["models", "engine", "secrets", "data"], serve: ["models", "engine", "secrets", "data"] }[APP];
  if (!allowed.includes(sec)) sec = allowed[0];
  const nav = `<nav><h3>Settings</h3>${Object.entries(SECTIONS).filter(([k]) => allowed.includes(k)).map(([k, v]) => `<button data-s="${k}">${v}</button>`).join("")}</nav>`;
  const { root } = modal("", nav);
  const go = s => { root.querySelectorAll("nav button").forEach(b => b.classList.toggle("on", b.dataset.s === s)); SET[s]($("#mcontent")); };
  root.querySelectorAll("nav button").forEach(b => b.onclick = () => go(b.dataset.s));
  go(sec);
}
$("#openSettings").onclick = () => openSettings("models");
const saveCfg = async (quiet) => { S.cfg = await api("/api/config", { method: "PUT", body: S.cfg }); renderModels(); renderGuard(); if (!quiet) toast("Saved"); };

function planText(p) {
  const g = p.gpu || {}, r = p.ram || {};
  const where = { gpu: "Everything on the GPU", moe: `MoE split: the experts of ${p.ncmoe} layers stay in RAM`, partial: `${p.layers} layers and the output layer on the GPU, the rest on the CPU`, cpu: "CPU only" }[p.mode] || p.mode;
  let t = `${where} · context ${p.ctx} · KV ${p.kv} · GPU ${g.total_mib || 0} MiB of ${p.budget_mib || 0} MiB usable · RAM ${r.total_mib || 0} MiB`;
  if (p.moe_cache_mib) t += ` · expert cache ${p.moe_cache_mib} MiB`;
  if (p.mtp) t += " · drafting (MTP)";
  if (p.cache_ram_mib != null) t += ` · prompt cache ${p.cache_ram_mib} MiB`;
  return t + ((p.notes || []).length ? " — " + p.notes.join(" ") : "");
}
const SET = {
  models(c) { Conn.settings(c); },
  share(c) { Share.settings(c); },
  async personas(c) {
    const ps = await api("/api/personas");
    c.innerHTML = `<h2>Personas</h2><p class="lead">Behaviours you can pick per conversation (right panel, Context tab).</p><div id="pl"></div><button class="btn" id="padd">New persona</button>`;
    const box = $("#pl");
    const row = p => {
      const b = el("div", "box", `<div class="grid2"><div class="field"><label>ID</label><input class="inp" data-k="id" value="${esc(p.id)}"></div><div class="field"><label>Name</label><input class="inp" data-k="name" value="${esc(p.name)}"></div></div>
        <div class="field"><label>Description</label><input class="inp" data-k="description" value="${esc(p.description)}"></div><div class="field"><label>Instructions</label><textarea class="inp" data-k="body" rows="4">${esc(p.body)}</textarea></div>
        <div class="btns"><button class="btn pri sm" data-a="s">Save</button><button class="btn ghost sm danger" data-a="d">Delete</button></div>`);
      const v = k => b.querySelector(`[data-k="${k}"]`).value;
      b.querySelector('[data-a="s"]').onclick = async () => { await api(`/api/personas/${encodeURIComponent(v("id"))}`, { method: "PUT", body: { name: v("name"), description: v("description"), body: v("body") } }); toast("Persona saved"); };
      b.querySelector('[data-a="d"]').onclick = async () => { await api(`/api/personas/${encodeURIComponent(p.id)}`, { method: "DELETE" }); b.remove(); };
      box.append(b);
    };
    ps.forEach(row);
    $("#padd").onclick = () => row({ id: "new-persona", name: "New persona", description: "", body: "" });
  },
  async soul(c) {
    const m = await api("/api/memory");
    c.innerHTML = `<h2>Identity and memory</h2><p class="lead">SOUL.md is the agent's base personality. USER.md and MEMORY.md are persistent memory for every conversation.</p>
      <div class="field"><label>SOUL.md</label><textarea class="inp" id="sSoul" rows="6">${esc(m.soul)}</textarea></div>
      <div class="field"><label>USER.md</label><textarea class="inp" id="sUser" rows="6">${esc(m.user)}</textarea></div>
      <div class="field"><label>MEMORY.md</label><textarea class="inp" id="sMem" rows="8">${esc(m.memory)}</textarea></div><button class="btn pri" id="sSave">Save</button>`;
    $("#sSave").onclick = async () => { await api("/api/memory", { method: "PUT", body: { soul: $("#sSoul").value, user: $("#sUser").value, memory: $("#sMem").value } }); toast("Saved"); };
  },
  secrets(c) {
    const cfg = S.cfg;
    c.innerHTML = `<h2>Keys and web</h2><p class="lead">Reference them in the configuration as <code>\${NAME}</code> (MCP headers, environment variables). Stored locally in ~/.flintbox/config.json.</p><div id="sec"></div>
      <div class="btns"><input class="inp" id="newSecName" placeholder="NEW_KEY_NAME" style="max-width:240px"><button class="btn" id="addSec">Add</button></div>
      <h2 style="margin-top:24px">Web search</h2><div class="grid2"><div class="field"><label>Search engine</label><select class="inp" id="wEngine">${["auto", "duckduckgo", "searxng", "brave", "tavily"].map(e => `<option ${cfg.web.engine === e ? "selected" : ""}>${e}</option>`).join("")}</select></div>
      <div class="field"><label>SearXNG URL (optional)</label><input class="inp" id="wSearx" value="${esc(cfg.web.searxng_url || "")}"></div></div>
      <p class="faint">auto: Tavily, Brave, SearXNG, then key-less meta search.</p><button class="btn pri" id="saveSec">Save</button>`;
    const draw = () => { const b = $("#sec"); b.innerHTML = ""; for (const [k, v] of Object.entries(cfg.secrets)) b.append(el("div", "field", `<label class="mono">${esc(k)}${k === "GITHUB_TOKEN" ? ' <span class="faint">– for the GitHub MCP</span>' : ""}</label><input class="inp" type="password" data-k="${esc(k)}" value="${esc(v)}">`)); };
    draw();
    $("#addSec").onclick = () => { const n = $("#newSecName").value.trim().toUpperCase(); if (n) { cfg.secrets[n] = ""; draw(); } };
    $("#saveSec").onclick = () => { c.querySelectorAll("#sec input").forEach(i => cfg.secrets[i.dataset.k] = i.value); cfg.web.engine = $("#wEngine").value; cfg.web.searxng_url = $("#wSearx").value; saveCfg(); };
  },
  async engine(c) {
    c.innerHTML = '<span class="faint">Searching…</span>';
    let d;
    try { d = await api("/api/engine"); } catch (e) { c.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    const f = d.found || {};
    const KV = [["auto", "auto (f16, q8_0 when that makes it fit)"], ["f16", "f16 (exact)"], ["q8_0", "q8_0 (half the memory)"], ["q4_0", "q4_0 (a quarter)"]];
    const st = d.settings || {}, g0 = (d.gpus || [])[0];
    const memBox = `<h2 style="margin-top:20px">Memory</h2><p class="lead">With automatic memory Flintbox reads the model's GGUF header and the card's real free VRAM before each start, and decides what goes on the GPU, what stays in RAM (MoE experts first) and how big the KV and prompt caches are. After the start it checks the card again and restarts with more room if it is too full.</p>
      <div class="box"><div class="kv"><span>GPU</span><span>${g0 ? `${esc(g0.name)} · ${g0.free_mib} of ${g0.total_mib} MiB free${g0.display ? " · drives a display" : ""}` : '<span class="faint">no NVIDIA card found – llama.cpp fits the model itself</span>'}</span>
        <span>RAM</span><span>${d.ram ? `${d.ram.available_gb} of ${d.ram.total_gb} GB free` : ""}</span>
        <span>This llama-server</span><span class="faint">${["--moe-cache-mib", "--cache-ram"].map(x => (d.features || []).includes(x) ? `<span class="badge ok">${x}</span>` : `<span class="badge">${x} not available</span>`).join(" ")}</span></div>
        <div class="grid2" style="margin-top:10px">
          <div class="field"><label>VRAM to keep free (MiB, empty = automatic: 512 with a display, else 256)</label><input class="inp" id="mRes" type="number" min="0" step="64" value="${st.vram_reserve_mib ?? ""}"></div>
          <div class="field"><label>RAM to leave for your programs (GB)</label><input class="inp" id="mKeep" type="number" min="0" step="0.5" value="${st.ram_keep_gib ?? 4}"></div>
          <div class="field"><label>Stop a model after this many idle minutes (0 = never)</label><input class="inp" id="mIdle" type="number" min="0" step="1" value="${st.idle_unload_min ?? 20}"></div>
          <div class="field"><label class="row" style="gap:6px"><input type="checkbox" id="mEvict" ${st.evict !== false ? "checked" : ""}> Stop idle Flintbox models when a new one needs their VRAM</label>
            <label class="row" style="gap:6px"><input type="checkbox" id="mCache" ${st.moe_cache !== false ? "checked" : ""}> Use spare VRAM as a cache for MoE experts kept in RAM (CUDA)</label>
            <label class="row" style="gap:6px"><input type="checkbox" id="mMtp" ${st.mtp !== false ? "checked" : ""}> Draft with the model's own prediction layer (MTP) when it has one</label></div></div>
        <button class="btn sm pri" id="mSave">Save</button></div>`;
    c.innerHTML = `<h2>Engine (llama.cpp)</h2><p class="lead">Flintbox's own runtime: GGUF models and LoRA adapters with llama.cpp's <code>llama-server</code>. Starts on first use and stops with the program. Models appear in the model picker as “llama.cpp · …”.</p>
      <div class="box">${f.server ? `<div class="kv"><span>Runtime</span><span class="mono" style="font-size:12px">${esc(f.server)}</span><span>Source</span><span>${esc(f.source)}${f.version ? ` · ${esc(f.version)}` : ""}</span>
        <span>Device</span><span>${f.devices?.length ? f.devices.map(esc).join("<br>") : '<span class="badge warn">CPU only</span>'}</span><span>Quantizer</span><span>${f.quantize ? '<span class="badge ok">llama-quantize</span>' : '<span class="faint">none – Q8_0 / F16 export only</span>'}</span></div>`
        : `<div class="errbox">No llama-server found. Install Ollama (it ships one), or download a llama.cpp release and enter its folder.</div>`}
        <div class="row" style="gap:6px;margin-top:10px"><input class="inp mono" id="eDir" placeholder="llama.cpp folder (optional – found automatically)" value="${esc(S.cfg.engine?.llama_dir || "")}"><button class="btn sm" id="eDirS">Save and search again</button></div></div>
      ${memBox}
      <h2 style="margin-top:20px">Models</h2><div id="eList"></div>
      <h2 style="margin-top:20px">Add a GGUF</h2><div class="row" style="gap:6px"><select class="inp" id="eG"><option value="">– downloaded GGUF –</option>${(d.local_gguf || []).filter(m => /\.gguf$/i.test(m.path || "")).map(m => `<option value="${esc(m.path)}">${esc(m.name || m.path)}</option>`).join("")}</select><input class="inp mono" id="eGp" placeholder="or a full path, e.g. D:\\models\\model.gguf"><button class="btn sm pri" id="eAdd">Add</button></div>`;
    $("#eDirS").onclick = async () => { S.cfg.engine = { ...(S.cfg.engine || {}), llama_dir: $("#eDir").value.trim() }; await api("/api/engine/settings", { method: "PUT", body: { llama_dir: S.cfg.engine.llama_dir } }); S.cfg = await api("/api/config"); SET.engine(c); };
    $("#eAdd").onclick = async () => { try { await api("/api/engine/models", { method: "POST", body: { gguf: $("#eGp").value.trim() || $("#eG").value } }); S.cfg = await api("/api/config"); renderModels(); SET.engine(c); } catch (e) { toast(e.message, 6000); } };
    $("#mSave").onclick = async () => {
      try { await api("/api/engine/settings", { method: "PUT", body: { vram_reserve_mib: $("#mRes").value, ram_keep_gib: $("#mKeep").value, idle_unload_min: $("#mIdle").value, evict: $("#mEvict").checked, moe_cache: $("#mCache").checked, mtp: $("#mMtp").checked } }); toast("Saved"); } catch (e) { toast(e.message, 6000); }
    };
    const list = $("#eList");
    if (!d.models.length) list.innerHTML = '<p class="faint">None yet. One is created after a LoRA training (“Run with llama.cpp”) or from a downloaded GGUF.</p>';
    for (const m of d.models) {
      const poly = m.kind === "polystrata";
      const b = el("div", "box", `<div class="row"><span class="dot ${m.running ? "done" : ""}"></span><b>${esc(m.name || m.alias)}</b><span class="faint">${m.quant ? esc(m.quant) + " · " : ""}${m.size_gb != null ? m.size_gb + " GB" : '<span class="badge err">missing file</span>'}${m.loras?.length ? ` · ${m.loras.length} LoRA` : ""} · port ${m.port}</span><span class="spacer"></span>
          <button class="btn sm" data-a="run">${m.running ? "Stop" : "Start"}</button><button class="btn sm ghost" data-a="log">Log</button><button class="btn sm ghost danger" data-a="del">Delete</button></div>
        <div class="faint mono" style="font-size:11.5px;margin:6px 0">${esc(m.gguf)}${(m.loras || []).map(l => `<br>+ LoRA ${esc(l.path)} × ${l.scale}`).join("")}</div>
        ${poly ? '<div class="faint" style="font-size:12px;margin:4px 0 8px">Runs with PolyStrata, which places the model in graphics memory and RAM itself.</div>' : ""}
        <div class="faint" data-a="plan" style="font-size:12px;margin:4px 0 8px">${m.plan && m.plan.mode ? esc(planText(m.plan)) : ""}</div>
        ${poly ? `<div class="grid2"><div class="field"><label>Context (tokens)</label><input class="inp" data-k="ctx" type="number" step="1024" value="${m.ctx || 32768}"></div>
          <div class="field"><label>Extra flags for PolyStrata's engine</label><input class="inp mono" data-k="extra" value="${esc(m.extra || "")}" placeholder="e.g. --kv q8_0"></div></div>` : `<div class="grid2"><div class="field"><label>Memory</label><select class="inp" data-k="mem"><option value="auto" ${(m.mem || "auto") === "auto" ? "selected" : ""}>Automatic (planned before each start)</option><option value="manual" ${m.mem === "manual" ? "selected" : ""}>Manual (llama.cpp --fit and the fields below)</option></select></div>
          <div class="field"><label>Context (tokens)</label><input class="inp" data-k="ctx" type="number" step="1024" value="${m.ctx || 8192}"></div>
          <div class="field"><label>KV cache</label><select class="inp" data-k="kv">${KV.map(([v, l]) => `<option value="${v}" ${m.kv === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
          <div class="field"><label>MoE experts on CPU (--n-cpu-moe, manual memory)</label><input class="inp" data-k="ncmoe" type="number" min="0" value="${m.ncmoe || 0}"></div>
          <div class="field"><label>LoRA scale</label><input class="inp" data-k="scale" type="number" step="0.1" min="0" max="2" value="${m.loras?.[0]?.scale ?? 1}" ${m.loras?.length ? "" : "disabled"}></div>
          <div class="field"><label>Draft model (speculative decoding, GGUF)</label><input class="inp mono" data-k="draft" value="${esc(m.draft || "")}"></div>
          <div class="field"><label>Extra flags</label><input class="inp mono" data-k="extra" value="${esc(m.extra || "")}" placeholder="e.g. --temp 0.7"></div></div>`}
        <button class="btn sm pri" data-a="save">Save</button> ${poly ? "" : '<button class="btn sm ghost" data-a="prev">Show the memory plan</button>'}<div class="logbox" data-a="lg" style="display:none;margin-top:8px"></div>`);
      const v = k => b.querySelector(`[data-k="${k}"]`).value;
      b.querySelector('[data-a="save"]').onclick = async () => {
        const body = poly ? { ctx: +v("ctx"), extra: v("extra").trim() } : { mem: v("mem"), ctx: +v("ctx"), kv: v("kv"), ncmoe: v("mem") === "auto" ? 0 : +v("ncmoe"), draft: v("draft").trim(), extra: v("extra").trim() };
        if (m.loras?.length) body.loras = m.loras.map((l, i) => i ? l : { ...l, scale: +v("scale") });
        try { await api(`/api/engine/models/${m.id}`, { method: "PATCH", body }); S.cfg = await api("/api/config"); toast("Saved"); } catch (e) { toast(e.message, 6000); }
      };
      b.querySelector('[data-a="run"]').onclick = async e => {
        e.target.disabled = true; e.target.textContent = m.running ? "Stopping…" : "Starting…";
        try { await api(`/api/engine/models/${m.id}/${m.running ? "stop" : "start"}`, { method: "POST" }); } catch (er) { toast(er.message.slice(0, 400), 8000); }
        SET.engine(c);
      };
      if (!poly) b.querySelector('[data-a="prev"]').onclick = async () => {
        const out = b.querySelector('[data-a="plan"]');
        try { const r = await api(`/api/engine/models/${m.id}/plan`); out.textContent = r.plan ? planText(r.plan) : (r.auto ? "No plan: no NVIDIA card or unreadable GGUF – llama.cpp fits the model itself." : "Manual memory: llama.cpp --fit and the fields below decide."); } catch (e) { out.textContent = e.message; }
      };
      b.querySelector('[data-a="log"]').onclick = async () => { const lg = b.querySelector('[data-a="lg"]'); lg.style.display = ""; lg.textContent = (await api(`/api/engine/models/${m.id}/log`)).log || "(empty)"; lg.scrollTop = lg.scrollHeight; };
      b.querySelector('[data-a="del"]').onclick = async () => { if (!confirm(poly ? `Take ${m.name} out of the model picker? Its files are kept; delete them on the Models page.` : `Delete ${m.name}? (The GGUF file is kept.)`)) return; await api(`/api/engine/models/${m.id}`, { method: "DELETE" }); S.cfg = await api("/api/config"); renderModels(); SET.engine(c); };
      list.append(b);
    }
  },
  async data(c) {
    const size = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;
    const why = { daily: "daily", upgrade: "before an update", restore: "before a restore", manual: "made by you", damaged: "damaged file, kept for recovery" };
    const run = fn => async e => { const b = e.currentTarget; b.disabled = true; try { await fn(); } catch (er) { toast(er.message, 9000); } if (c.isConnected) SET.data(c); };
    const d = await api("/api/data").catch(e => { c.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; });
    if (!d) return;
    c.innerHTML = `<h2>Data and backups</h2><p class="lead">Conversations, knowledge bases and settings are files on this computer. Flintbox copies them before an update changes them and once a day, so that a damaged file or a mistake costs little.</p>
      ${d.notices.map(n => `<div class="${n.level === "error" ? "errbox" : "note"}" style="margin-bottom:8px">${esc(n.text)}</div>`).join("")}
      <div class="field"><label class="switch"><input type="checkbox" id="dDaily" ${d.daily ? "checked" : ""}><span class="tr"></span>Back up once a day (the last three are kept)</label></div>
      <button class="btn" id="dNow">Back up now</button>
      <div id="dList" style="margin-top:14px"></div>
      <p class="faint">A conversation you delete stays in the backups made before, until they are replaced; delete the backups to remove it completely. Incognito conversations are never in a backup. Folder: <span class="mono">${esc(d.folder)}</span></p>`;
    $("#dDaily").onchange = run(() => api("/api/data", { method: "PUT", body: { daily: $("#dDaily").checked } }));
    $("#dNow").onclick = run(async () => { const r = await api("/api/data/backup", { method: "POST", body: {} }); toast(`${r.made.length} files backed up`); });
    for (const f of d.files) {
      const mine = d.backups.filter(b => b.key === f.key); if (!f.exists && !mine.length) continue;
      const box = el("div", "", `<label class="lbl">${esc(f.name)}${f.exists ? ` <span class="faint">${size(f.size)}</span>` : ""}</label><div class="list"></div>`); box.style.marginBottom = "14px"; const list = box.querySelector(".list");
      if (!mine.length) list.append(el("div", "li", '<span class="muted">No backup yet</span>'));
      for (const b of mine) {
        const r = el("div", "li", `<div class="grow"><div class="nm">${new Date(b.time * 1000).toLocaleString()}</div><div class="faint">${why[b.reason]} · ${size(b.size)}</div></div>`);
        if (b.reason !== "damaged") {
          const use = el("button", "btn sm", "Restore");
          use.onclick = run(async () => {
            if (!confirm(`Replace ${f.name.toLowerCase()} with the backup of ${new Date(b.time * 1000).toLocaleString()}? What is there now is backed up first, so you can go back.`)) return;
            await api("/api/data/restore", { method: "POST", body: { file: b.file } }); toast("Restored"); setTimeout(() => location.reload(), 900);
          });
          r.append(use);
        }
        const del = el("button", "ibtn", icon("trash", 15)); del.title = "Delete this backup";
        del.onclick = run(async () => { if (confirm("Delete this backup? This cannot be undone.")) await api(`/api/data/backups/${encodeURIComponent(b.file)}`, { method: "DELETE" }); });
        r.append(del); list.append(r);
      }
      $("#dList").append(box);
    }
  },
  advanced(c) {
    const cfg = S.cfg, guard = cfg.security?.injection_guard || "strict";
    const f = (k, label, step = "1") => `<div class="field"><label>${label}</label><input class="inp" data-k="${k}" type="number" step="${step}" value="${esc(cfg[k])}"></div>`;
    c.innerHTML = `<h2>Advanced</h2><p class="lead">Limits tuned for local models.</p><div class="grid2">
      ${f("max_iterations", "Max. steps per request")}${f("max_parallel_subagents", "Parallel subagents")}${f("verify_rounds", "Self-check rounds")}${f("deferred_tools_threshold", "Load MCP tools on demand above this count")}
      ${f("tool_output_limit", "Tool output limit (characters)")}${f("compact_at", "Compact at this fraction of the context", "0.01")}</div>
      <div class="field"><label>Default permission mode</label><select class="inp" id="aMode">${[["plan", "Plan"], ["ask", "Ask"], ["auto_edit", "Edit freely"], ["yolo", "Fully automatic"]].map(([m, l]) => `<option value="${m}" ${cfg.permission_mode === m ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label for="aGuard">Prompt-injection guard</label><select class="inp" id="aGuard">${GUARD.map(([l, name]) => `<option value="${l}" ${guard === l ? "selected" : ""}>${name}</option>`).join("")}</select>
        <div class="faint" id="aGuardInfo" style="font-size:12px;margin-top:4px"></div></div>
      <div class="field"><label class="switch"><input type="checkbox" id="aPerf" ${cfg.perf_bar !== false ? "checked" : ""}><span class="tr"></span>Performance bar above the chat (speed, graphics memory, RAM, processor)</label></div>
      <div class="field"><label class="switch"><input type="checkbox" id="aVerify" ${cfg.auto_verify ? "checked" : ""}><span class="tr"></span>Self-check on by default</label></div>
      <div class="field"><label>External skill folders (one per line)</label><textarea class="inp mono" id="aSkills" rows="3">${esc((cfg.skill_dirs || []).join("\n"))}</textarea></div>
      <button class="btn pri" id="aSave">Save</button>`;
    const sel = $("#aGuard"), about = () => { $("#aGuardInfo").textContent = GUARD.find(g => g[0] === sel.value)[2]; };
    sel.onchange = about; about();
    api("/api/security").then(s => {  // the organization may have set the lowest level
      const floor = GUARD.findIndex(g => g[0] === s.policy?.injection_guard);
      if (floor < 0 || !sel.isConnected) return;
      GUARD.forEach((g, i) => { if (i > floor) { const o = sel.options[i]; o.disabled = true; o.textContent += " – not allowed by your organization"; } });
      sel.value = s.injection_guard; about();
    }).catch(() => {});
    $("#aSave").onclick = () => {
      if (sel.value === "off" && guard !== "off" && !confirm(GUARD_OFF)) return;
      cfg.security = { ...cfg.security, injection_guard: sel.value };
      c.querySelectorAll("input[data-k]").forEach(i => cfg[i.dataset.k] = +i.value);
      cfg.permission_mode = $("#aMode").value; cfg.auto_verify = $("#aVerify").checked;
      cfg.perf_bar = $("#aPerf").checked; Perf.apply();
      cfg.skill_dirs = $("#aSkills").value.split("\n").map(s => s.trim()).filter(Boolean); saveCfg();
    };
  },
};

// ---------------- boot ----------------
function setupApp(info) {
  document.querySelectorAll("#nav [data-view]").forEach(b => { if (!hasView(b.dataset.view)) b.remove(); });
  if (APP !== "core") $("#brandName").innerHTML = `Flintbox <span class="appsub">${{ rag: "RAG", dataprep: "Data Prep", modelbuilder: "Model Builder", serve: "Serve" }[APP]}</span>`;
  const others = Object.keys(APP_NAMES).filter(k => k !== APP && (info?.siblings?.[k] ?? true));
  const box = $("#sideApps");
  if (others.length) {
    box.innerHTML = `<div class="lbl">Programs</div>` + others.map(k => `<button class="btn ghost" data-app="${k}" data-ic="${{ core: "message", rag: "book", dataprep: "layers", modelbuilder: "build", serve: "server" }[k]}">${APP_NAMES[k]}</button>`).join("");
    box.querySelectorAll("button").forEach(b => b.onclick = () => launchApp(b.dataset.app));
  }
  hydrateIcons(box);
  if (APP === "rag") {  // research chat: no workspace, permissions, self-check or side panel
    // hidden, not removed: the shared chat code still reads them
    ["#wsChip", "#modeSel", "#guardSel", "#togglePanel", "#attachBtn"].forEach(s => { const e = $(s); if (e) e.style.display = "none"; });
    const v = $("#verifyTgl")?.closest("label"); if (v) v.style.display = "none";
    $("#right")?.classList.add("hidden");
    $("#newSession").firstChild.textContent = "New question";
    $("#input").placeholder = "Ask about your documents…";
    $("#composer").before(el("div", "ragbar", ""));
  }
}
// ---------------- Flintbox RAG: which sources the conversation uses ----------------
async function renderRagBar() {
  const bar = document.querySelector(".ragbar"); if (!bar) return;
  const colls = await api("/api/rag/collections").catch(() => []);
  const meta = S.session?.meta;
  const on = new Set(meta ? meta.collections || [] : (S.ragSel ?? colls.map(c => c.id)));
  const web = meta ? meta.web !== false : (S.ragWeb ?? true);
  bar.innerHTML = `<span class="faint">Sources:</span>` + colls.map(c => `<button class="chip ${on.has(c.id) ? "on" : ""}" data-c="${esc(c.id)}" title="${c.n_docs} documents">${icon("book", 12)} ${esc(c.name)}</button>`).join("")
    + `<button class="chip ${web ? "on" : ""}" data-web="1">${icon("globe", 12)} Web</button>`
    + (colls.length ? "" : `<span class="faint">no knowledge base yet –</span>`) + `<a href="#" class="manage">${colls.length ? "Manage" : "create one"}</a>`;
  const save = async () => {
    const sel = [...bar.querySelectorAll("[data-c].on")].map(b => b.dataset.c), w = !!bar.querySelector("[data-web].on");
    S.ragSel = sel; S.ragWeb = w;
    if (S.sid) S.session = { ...S.session, ...(await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { collections: sel, web: w } } })) };
  };
  bar.querySelectorAll(".chip").forEach(b => b.onclick = () => { b.classList.toggle("on"); save(); });
  bar.querySelector(".manage").onclick = e => { e.preventDefault(); showView("knowledge"); };
}
// another Flintbox program may have changed the shared config (connections, keys) meanwhile
window.addEventListener("focus", async () => { try { S.cfg = await api("/api/config"); renderModels(); renderGuard(); } catch { } });

(async function boot() {
  setupApp(await api("/api/app").catch(() => null));
  hydrateIcons(); setTheme(document.documentElement.dataset.theme); setRunning(false);
  S.cfg = await api("/api/config");
  api("/api/data").then(d => d.notices.filter(n => n.level === "error").forEach(n => toast(n.text, 20000))).catch(() => {});  // a damaged file was replaced
  window.Hub?.watch();  // a download may still be running from before
  if (SOLO.includes(APP)) { showView(APP_VIEWS[0]); return; }
  Perf.apply();
  api("/api/security").then(r => $("#newIncognito").hidden = r.policy?.incognito === false).catch(() => {});
  renderModels(); setWs(S.cfg.default_workspace); renderMode(); renderGuard();
  await loadSessions();
  const last = localStorage.getItem(`flintbox.sid.${APP}`) || (APP === "core" ? localStorage.getItem("flintbox.sid") : null);
  if (last && S.sessions.find(s => s.id === last)) await openSession(last); else showEmpty();
  renderRight();
  input.focus();
})();
