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
const ago = ts => { const s = Date.now() / 1000 - ts; return s < 60 ? "most" : s < 3600 ? `${Math.floor(s / 60)} perce` : s < 86400 ? `${Math.floor(s / 3600)} órája` : `${Math.floor(s / 86400)} napja`; };

// One UI, three programs: Flintbox (agent), Flintbox RAG (knowledge bases), Flintbox LoRa (training)
const APP = document.documentElement.dataset.app || "core";
const APP_VIEWS = { core: ["chat", "extensions", "hub"], rag: ["knowledge"], lora: ["training", "evals", "insight", "hub"] }[APP];
const APP_NAMES = { core: "Flintbox", rag: "Flintbox RAG", lora: "Flintbox LoRa" };
const hasView = v => APP_VIEWS.includes(v);
const launchApp = async name => {
  try { await api(`/api/app/launch/${name}`, { method: "POST" }); toast(`${APP_NAMES[name]} indul…`); }
  catch (e) { toast(`${APP_NAMES[name]} nincs telepítve – a Flintbox telepítőjével adhatod hozzá.`, 5000); }
};

const S = { cfg: null, sessions: [], sid: null, session: null, ws: null, running: false, images: [], rtab: "plan",
  cur: null, subs: {}, cards: {}, todos: [], changed: [], view: "chat", commands: [] };

const TOOL_ICON = { read_file: "file", write_file: "pencil", edit_file: "pencil", list_dir: "folder", glob: "search", grep: "search",
  run_command: "terminal", process_output: "terminal", process_kill: "x", web_search: "globe", web_fetch: "globe", memory: "bookmark",
  skill_view: "book", skill_manage: "book", session_search: "search", todo_write: "list", session_notes: "bookmark", ask_user: "dot",
  tool_search: "plug", delegate_task: "branch", verify_work: "check" };
const TOOL_LABEL = { read_file: "Olvasás", write_file: "Írás", edit_file: "Szerkesztés", list_dir: "Mappa", glob: "Fájlkeresés", grep: "Keresés",
  run_command: "Parancs", process_output: "Folyamat", process_kill: "Leállítás", web_search: "Webes keresés", web_fetch: "Letöltés",
  memory: "Memória", skill_view: "Skill", skill_manage: "Skill mentése", session_search: "Előzmények", todo_write: "Terv",
  session_notes: "Jegyzet", ask_user: "Kérdés", tool_search: "Eszköz betöltése", delegate_task: "Subagentek", verify_work: "Ellenőrzés" };
const argSummary = (name, a) => {
  try { a = typeof a === "string" ? JSON.parse(a) : a; } catch { return String(a).slice(0, 120); }
  if (!a) return "";
  const k = a.command ?? a.path ?? a.query ?? a.url ?? a.pattern ?? a.name ?? a.question ?? a.goal;
  if (k) return String(k).split("\n")[0].slice(0, 140);
  if (a.tasks) return `${a.tasks.length} feladat`;
  if (a.todos) return `${a.todos.length} lépés`;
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
  if (v === "hub") window.Hub?.render();
  if (v === "knowledge") window.KB?.render();
  if (v === "evals") window.Evals?.render();
  if (v === "insight") window.Insight?.render();
  renderSessions();
}
document.querySelectorAll("#nav [data-view]").forEach(b => b.onclick = () => showView(b.dataset.view));

// ---------------- sessions ----------------
async function loadSessions() { S.sessions = (await api("/api/sessions")).map(s => ({ ...s, title: s.title === "New session" ? "Új beszélgetés" : s.title })); renderSessions(); }
function renderSessions(results) {
  const box = $("#sessions"); box.innerHTML = "";
  if (results) {
    if (!results.length) box.append(el("div", "faint", "&nbsp;&nbsp;Nincs találat"));
    for (const r of results) {
      const it = el("div", "sitem", `<span class="t">${esc(r.title)}</span><span class="w">${esc(r.snip).replace(/\[/g, "<b>").replace(/\]/g, "</b>")}</span>`);
      it.onclick = () => { $("#search").value = ""; openSession(r.session_id); renderSessions(); };
      box.append(it);
    }
    return;
  }
  for (const s of S.sessions) {
    const it = el("div", "sitem" + (s.id === S.sid && S.view === "chat" ? " active" : ""),
      `<span class="t">${esc(s.title)}</span>${s.running ? '<span class="run"></span>' : ""}<button class="del" title="Törlés">${icon("x", 14)}</button>`);
    it.title = `${s.workspace} · ${ago(s.updated)}`;
    it.onclick = e => { if (e.target.closest(".del")) return; openSession(s.id); };
    it.querySelector(".del").onclick = async () => {
      if (!confirm(`Törlöd ezt a beszélgetést?\n\n${s.title}`)) return;
      await api(`/api/sessions/${s.id}`, { method: "DELETE" });
      if (s.id === S.sid) { S.sid = null; S.session = null; showEmpty(); }
      loadSessions();
    };
    box.append(it);
  }
}
async function newSession(extra = {}) {
  const s = await api("/api/sessions", { method: "POST", body: { workspace: S.session?.workspace || S.cfg.default_workspace, ...extra } });
  await loadSessions(); await openSession(s.id); $("#input").focus();
  return s;
}
async function openSession(sid) {
  showView("chat");
  S.sid = sid;
  const s = await api(`/api/sessions/${sid}`);
  S.session = s; S.todos = s.meta.todos || []; S.changed = s.changed_files || [];
  if (s.title === "New session") s.title = "Új beszélgetés";
  $("#title").value = s.title; setWs(s.workspace);
  renderMode(); $("#verifyTgl").checked = s.meta.auto_verify ?? S.cfg.auto_verify;
  $("#ctx").textContent = "";
  renderHistory(s.messages);
  setRunning(s.running);
  connectWS(sid);
  renderSessions(); renderRight();
  localStorage.setItem("flintbox.sid", sid);
}
function setWs(p) { $("#wsPath").textContent = p; $("#wsChip").title = p; }
function showEmpty() {
  const t = $("#thread"); t.innerHTML = "";
  $("#title").value = "Új beszélgetés";
  const e = el("div", "empty", `<h1>Miben segíthetek?</h1><p>Helyi modell a gépeden: fájlok, parancsok, web, pluginok, skillek, subagentek. A munkamappa fent állítható.</p>
   <div class="starters">
    <div class="starter" data-p="Nézd át ezt a projektet: felépítés, fő fájlok, hogyan kell futtatni."><b>Projekt áttekintése</b>Felépítés, futtatás</div>
    <div class="starter" data-p="Keress utána az interneten, és foglald össze forrásokkal: "><b>Webes kutatás</b>Összefoglaló forrásokkal</div>
    <div class="starter" data-p="Bontsd lépésekre, a független részeket add ki subagenteknek, majd ellenőrizd az egészet: "><b>Nagyobb feladat</b>Terv, subagentek, ellenőrzés</div>
    <div class="starter" data-p="Írd meg, futtasd és teszteld: "><b>Kód teszteléssel</b>Írás, futtatás, ellenőrzés</div>
   </div>`);
  e.querySelectorAll(".starter").forEach(b => b.onclick = () => { input.value = b.dataset.p; input.focus(); autosize(); });
  t.append(e);
}

// ---------------- websocket ----------------
function connectWS(sid) {
  if (S.ws) { S.ws.onclose = null; S.ws.close(); }
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/${sid}`);
  S.ws = ws;
  ws.onmessage = m => { if (sid === S.sid) handle(JSON.parse(m.data)); };
  ws.onclose = () => { if (S.ws === ws) setTimeout(() => S.sid === sid && connectWS(sid), 1500); };
}
const send = obj => S.ws && S.ws.readyState === 1 && S.ws.send(JSON.stringify(obj));

// ---------------- rendering ----------------
const thread = () => $("#thread");
let stick = true;
$("#chat").addEventListener("scroll", () => { const c = $("#chat"); stick = c.scrollHeight - c.scrollTop - c.clientHeight < 80; });
const scroll = force => { if (stick || force) { const c = $("#chat"); c.scrollTop = c.scrollHeight; } };

function userBubble(content, turn, display) {
  let text = content, imgs = [];
  if (Array.isArray(content)) { text = content.filter(p => p.type === "text").map(p => p.text).join("\n"); imgs = content.filter(p => p.type === "image_url").map(p => p.image_url.url); }
  if (display) text = display;
  if (typeof text === "string" && text.startsWith("[Automatic self-check FAILED")) { const d = el("div", "note", "Az önellenőrzés hibát talált, az agent javítja."); thread().append(d); return d; }
  if (typeof text === "string" && text.startsWith("[Your output was cut off")) return null;
  const b = el("div", "msg-user");
  const m = typeof text === "string" && text.match(/^(\/[\w:\-.]+)([\s\S]*)$/);
  if (m) { b.append(el("span", "slash", esc(m[1]))); b.append(document.createTextNode(m[2])); } else b.append(document.createTextNode(text || ""));
  imgs.forEach(u => { const i = el("img"); i.src = u; b.append(i); });
  if (turn) {
    const r = el("button", "ibtn turnact", icon("undo")); r.title = "Visszatekerés e kérés elé (fájlok és beszélgetés)";
    r.onclick = () => rewindTurn(turn, display || text); b.append(r);
  }
  thread().append(b); return b;
}
function aiBlock() { const w = el("div", "msg-ai"); thread().append(w); return { body: w, seg: null }; }
function newSegment(blk) { blk.seg = { think: null, thinkRaw: "", text: null, raw: "" }; }
function addThinking(blk, delta) {
  if (!blk.seg) newSegment(blk);
  const sg = blk.seg;
  if (!sg.think) { sg.think = el("details", "think", `<summary>${icon("chev", 12).replace('class="i"', 'class="i chev"')}<span>Gondolkodik…</span></summary><div class="tx"></div>`); blk.body.append(sg.think); }
  sg.thinkRaw += delta; sg.think.querySelector(".tx").textContent = sg.thinkRaw;
}
let renderTimer = null;
function addText(blk, delta) {
  if (!blk.seg) newSegment(blk);
  const sg = blk.seg;
  if (!sg.text) { sg.text = el("div", "md"); blk.body.append(sg.text); }
  sg.raw += delta;
  if (sg.think) sg.think.querySelector("summary span").textContent = "Gondolkodás";
  if (!renderTimer) renderTimer = setTimeout(() => { renderTimer = null; sg.text.innerHTML = MD.render(sg.raw); scroll(); }, 60);
}
function finishSegment(blk, content) {
  const sg = blk.seg; if (!sg) return;
  if (sg.think) sg.think.querySelector("summary span").textContent = "Gondolkodás";
  if (content && sg.text) sg.text.innerHTML = MD.render(content);
  else if (content) { sg.text = el("div", "md", MD.render(content)); blk.body.append(sg.text); }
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
function toolResult(id, output, isErr, ms) {
  const d = S.cards[id]; if (!d) return;
  d.classList.remove("run"); if (isErr) d.classList.add("err");
  d.querySelector(".st").textContent = isErr ? "hiba" : (ms != null ? (ms > 1000 ? (ms / 1000).toFixed(1) + " s" : ms + " ms") : "");
  const p = el("pre"); p.textContent = output; d.querySelector(".body").append(p);
}
function renderHistory(msgs) {
  const t = thread(); t.innerHTML = ""; S.cards = {}; S.subs = {}; S.cur = null;
  if (!msgs.length) { showEmpty(); $("#title").value = S.session?.title || ""; return; }
  let blk = null;
  for (const m of msgs) {
    if (m.role === "user") { userBubble(m.content, m._turn, m.display); blk = null; continue; }
    if (m.role === "assistant") {
      if (!blk) blk = aiBlock();
      newSegment(blk);
      if (m.reasoning) addThinking(blk, m.reasoning);
      finishSegment(blk, m.content);
      for (const tc of m.tool_calls || []) toolCard(blk.body, tc.id, tc.function.name, tc.function.arguments);
    } else if (m.role === "tool") toolResult(m.tool_call_id, m.content, m.is_error);
  }
  scroll(true);
}
function setRunning(r) {
  S.running = r;
  const b = $("#sendBtn"); b.innerHTML = icon(r ? "stop" : "up"); b.title = r ? "Leállítás" : "Küldés (Enter)";
  if (!r) document.querySelectorAll(".status-line").forEach(e => e.remove());
}
function ragNote(parent, hits, error) {
  if (!hits?.length && !error) return;
  const files = [...new Set((hits || []).map(h => h.title))];
  const d = el("details", "ragnote", `<summary>${icon("book", 13)} ${error ? "Tudásbázis: hiba" : `Tudásbázis: ${hits.length} részlet · ${esc(files.slice(0, 3).join(", "))}${files.length > 3 ? "…" : ""}`}</summary>
    <div>${error ? esc(error) : hits.map((h, i) => `<div class="faint">[${i + 1}] <span class="mono">${esc(h.path)}</span> · ${h.part}. rész · ${esc(h.collection)}</div>`).join("")}</div>`);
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
    box.innerHTML = `<div class="hd">${icon(isV ? "check" : "branch", 14)}<b>${isV ? "Független ellenőrzés" : "Subagent"}</b><span class="badge">${esc(ev.role || "worker")}</span><span class="spacer"></span><span class="st faint">dolgozik…</span></div>
      <div class="goal"></div><div class="steps"></div><details><summary>Jelentés</summary><div class="md rep" style="margin-top:6px"></div></details>`;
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
  else if (e.type === "subagent_end") { c.box.querySelector(".st").textContent = "kész"; c.box.querySelector(".rep").innerHTML = MD.render(e.result || ""); }
  scroll();
}
function approvalCard(ev) {
  const c = el("div", "ask");
  const a = ev.args; let detail;
  if (ev.tool === "run_command") detail = `<pre>${esc(a.command)}</pre>${a.cwd ? `<div class="faint">mappa: ${esc(a.cwd)}</div>` : ""}`;
  else if (ev.tool === "write_file") detail = `<div class="faint mono">${esc(a.path)}</div><pre>${esc((a.content || "").split("\n").slice(0, 60).join("\n"))}</pre>`;
  else if (ev.tool === "edit_file") detail = `<div class="faint mono">${esc(a.path)}</div><pre class="diff">${(a.old_text || "").split("\n").map(l => `<span class="del">- ${esc(l)}</span>`).join("\n")}\n${(a.new_text || "").split("\n").map(l => `<span class="add">+ ${esc(l)}</span>`).join("\n")}</pre>`;
  else detail = `<pre>${esc(JSON.stringify(a, null, 2))}</pre>`;
  const label = ev.tool.startsWith("mcp__") ? ev.tool.split("__").slice(1).join(" · ") : (TOOL_LABEL[ev.tool] || ev.tool);
  c.innerHTML = `<h4>Jóváhagyás: ${esc(label)}${ev.agent ? `<span class="badge">${esc(ev.agent)}</span>` : ""}${ev.outside_workspace ? '<span class="badge err">munkamappán kívül</span>' : ""}</h4>${detail}
    <div class="btns"><button class="btn pri" data-d="allow">Engedélyez</button><button class="btn" data-d="always">Mindig, ebben a beszélgetésben</button><button class="btn ghost" data-d="deny">Elutasít</button><input class="inp grow" placeholder="Üzenet az agentnek (nem kötelező)" style="min-width:160px"></div>`;
  c.querySelectorAll("button[data-d]").forEach(b => b.onclick = () => {
    send({ type: "approval", id: ev.id, decision: b.dataset.d, text: c.querySelector("input").value });
    c.className = "note"; c.textContent = `${b.dataset.d === "deny" ? "Elutasítva" : "Engedélyezve"}: ${label}`;
  });
  (S.cur ? S.cur.body : thread()).append(c); scroll(true);
}
function clarifyCard(ev) {
  const c = el("div", "ask");
  c.innerHTML = `<h4>Kérdés</h4><div class="md">${MD.render(ev.question)}</div><div class="btns opts">${(ev.options || []).map(o => `<button class="btn">${esc(o)}</button>`).join("")}</div>
    <div class="btns"><input class="inp grow" placeholder="Saját válasz"><button class="btn pri">Válasz</button></div>`;
  const answer = v => { send({ type: "clarify", id: ev.id, decision: "answer", text: v }); c.className = "note"; c.textContent = "Válasz: " + v; };
  c.querySelectorAll(".opts .btn").forEach(b => b.onclick = () => answer(b.textContent));
  const inp = c.querySelector("input"); c.querySelector(".btn.pri").onclick = () => inp.value && answer(inp.value);
  inp.onkeydown = e => e.key === "Enter" && inp.value && answer(inp.value);
  (S.cur ? S.cur.body : thread()).append(c); scroll(true);
}
function handle(ev) {
  switch (ev.type) {
    case "replay": ev.events.forEach(handle); break;
    case "turn_start": setRunning(true); S.cur = aiBlock(); statusLine("Dolgozik…"); break;
    case "assistant_start": if (!S.cur) S.cur = aiBlock(); newSegment(S.cur); statusLine("Válaszol…"); break;
    case "thinking": if (S.cur) { addThinking(S.cur, ev.delta); statusLine("Gondolkodik…"); } break;
    case "text": if (S.cur) addText(S.cur, ev.delta); break;
    case "assistant_end": if (S.cur) finishSegment(S.cur, ev.content); break;
    case "tool_call": toolCard(S.cur.body, ev.id, ev.name, ev.args); statusLine((TOOL_LABEL[ev.name] || ev.name) + "…"); scroll(); break;
    case "tool_result": toolResult(ev.id, ev.output, ev.is_error, ev.ms); break;
    case "subagent": handleSub(ev); break;
    case "approval": approvalCard(ev); break;
    case "clarify": clarifyCard(ev); break;
    case "verify_start": statusLine("Független ellenőrzés fut…"); break;
    case "verify_end": {
      const v = Object.values(S.subs).filter(s => s.box.classList.contains("verify")).pop();
      if (v) { v.box.classList.add(ev.passed ? "pass" : "fail"); v.box.querySelector(".st").textContent = ev.passed ? "rendben" : "hibát talált"; }
      break;
    }
    case "todo": S.todos = ev.todos; if (S.rtab === "plan") renderRight(); if (ev.todos.length && $("#right").classList.contains("hidden") && S.view === "chat") $("#right").classList.remove("hidden"); break;
    case "notes": if (S.session) S.session.meta.notes = ev.notes; if (S.rtab === "context") renderRight(); break;
    case "usage": updateCtx(ev.prompt_tokens, ev.context_length); break;
    case "files_changed": S.changed = [...new Set([...S.changed, ...ev.files])]; if (S.rtab === "files") renderRight(); break;
    case "compacted": thread().append(el("div", "note", "A korábbi beszélgetés tömörítve lett, hogy beférjen a kontextusba.")); break;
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
  c.textContent = `${pct}% kontextus`; c.className = "ctx" + (pct > 75 ? " crit" : pct > 50 ? " hi" : "");
  c.title = `${used.toLocaleString()} / ${total.toLocaleString()} token`;
}

// ---------------- composer + slash commands ----------------
const input = $("#input");
function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 260) + "px"; }
let slashIdx = 0, slashItems = [];
async function updateSlash() {
  const v = input.value, pop = $("#slashpop");
  const m = v.match(/^\/([\w:\-.]*)$/);
  if (!m) { pop.classList.remove("on"); return; }
  if (!S.commands.length) S.commands = await api("/api/commands");
  const q = m[1].toLowerCase();
  slashItems = S.commands.filter(c => c.name.toLowerCase().includes(q) || (c.description || "").toLowerCase().includes(q)).slice(0, 40);
  slashIdx = Math.min(slashIdx, Math.max(0, slashItems.length - 1));
  pop.innerHTML = slashItems.length ? "" : '<div><span>Nincs ilyen parancs vagy skill</span></div>';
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
    input.value += (input.value ? "\n" : "") + `[Csatolt fájl: ${res.path}]`; autosize();
  };
  r.readAsDataURL(f);
}
function renderThumbs() {
  const t = $("#thumbs"); t.innerHTML = "";
  S.images.forEach((u, i) => { const im = el("img"); im.src = u; im.title = "Eltávolítás"; im.onclick = () => { S.images.splice(i, 1); renderThumbs(); }; t.append(im); });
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
  if (S.running) return toast("Előbb állítsd le a futást");
  if (!confirm("Visszatekerés e kérés elé?\n\nA kérés óta módosított fájlok visszaállnak, a beszélgetés innentől törlődik, a kérés szövege visszakerül a beviteli mezőbe.")) return;
  const r = await api(`/api/sessions/${S.sid}/rewind`, { method: "POST", body: { turn, conversation: true } });
  toast(`Visszaállítva: ${r.restored.length} fájl`);
  await openSession(S.sid); input.value = text; autosize();
}

// ---------------- top bar ----------------
$("#title").onchange = async e => { if (S.sid) { await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { title: e.target.value } }); loadSessions(); } };
$("#wsChip").onclick = async () => {
  toast("Válassz mappát a felugró ablakban");
  const r = await api("/api/pick-folder", { method: "POST", body: { initial: S.session?.workspace || S.cfg.default_workspace } });
  if (!r.path) return;
  if (S.sid) { await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { workspace: r.path } }); S.session.workspace = r.path; }
  S.cfg.default_workspace = r.path; setWs(r.path); loadSessions();
};
function renderMode() { $("#modeSel").value = S.session?.meta.permission_mode || S.cfg.permission_mode; }
$("#modeSel").onchange = async e => {
  if (!S.sid) await newSession();
  await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { permission_mode: e.target.value } } });
  S.session.meta.permission_mode = e.target.value;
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
    for (const m of models) { const o = el("option"); o.value = `${p.id}::${m}`; o.textContent = m || `${p.name} (alapértelmezett)`; g.append(o); }
    sel.append(g);
  }
  const add = el("option"); add.value = "__add__"; add.textContent = "+ Új modell-kapcsolat…"; sel.append(add);
  sel.value = `${S.cfg.active.provider}::${S.cfg.active.model}`;
}
$("#modelSel").onchange = async e => {
  if (e.target.value === "__add__") { renderModels(); Conn.open(null); return; }
  const [provider, model] = e.target.value.split("::");
  S.cfg.active = { provider, model }; S.cfg = await api("/api/config", { method: "PUT", body: S.cfg }); toast(`Modell: ${model || provider}`);
};
$("#togglePanel").onclick = () => $("#right").classList.toggle("hidden");
$("#newSession").onclick = () => newSession();
document.addEventListener("keydown", e => { if (APP === "core" && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); newSession(); } });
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
    if (!S.todos.length) p.append(el("div", "muted", "Többlépéses feladatoknál az agent itt vezeti a tervét."));
    for (const t of S.todos) p.append(el("div", `todo ${t.status}`, `<span class="bx">${t.status === "done" ? icon("check", 11) : ""}</span><span>${esc(t.content)}</span>`));
    return;
  }
  if (S.rtab === "files") {
    p.append(el("label", "", "Ebben a beszélgetésben módosított fájlok"));
    const fl = el("div", "flist");
    if (!S.changed.length) fl.append(el("div", "faint", "Még nincs módosítás."));
    for (const f of S.changed) { const d = el("div", "", esc(f)); d.title = f; d.onclick = () => viewFile(f); fl.append(d); }
    p.append(fl);
    p.append(el("div", "faint", "Bármely kérésed melletti visszatekerés gombbal a fájlok és a beszélgetés visszaállítható."));
    return;
  }
  if (S.rtab === "memory") {
    const m = await api("/api/memory");
    p.innerHTML = `<div><label>Rólad (USER.md) – minden beszélgetésben látja</label><textarea class="inp" id="mUser" rows="7">${esc(m.user)}</textarea></div>
      <div><label>Az agent jegyzetei (MEMORY.md)</label><textarea class="inp" id="mMem" rows="9">${esc(m.memory)}</textarea></div>
      <div class="faint">Bejegyzések elválasztója: §. Az agent a memory eszközzel maga is bővíti.</div>
      <div><button class="btn pri" id="mSave">Mentés</button></div>`;
    $("#mSave").onclick = async () => { await api("/api/memory", { method: "PUT", body: { user: $("#mUser").value, memory: $("#mMem").value } }); toast("Memória mentve"); };
    return;
  }
  if (S.rtab === "context") {
    if (!S.session) { p.append(el("div", "muted", "Indíts vagy nyiss meg egy beszélgetést.")); return; }
    const meta = S.session.meta, personas = await api("/api/personas");
    p.innerHTML = `<div><label>Persona</label><select class="inp" id="cPersona"><option value="">Nincs</option>${personas.map(x => `<option value="${esc(x.id)}" ${meta.persona === x.id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></div>
      <div><label>Utasítások ehhez a beszélgetéshez</label><textarea class="inp" id="cInstr" rows="6" placeholder="Pl.: Magyarul válaszolj. A projekt Python 3.12 + FastAPI. Ne használj külső csomagot.">${esc(meta.instructions)}</textarea></div>
      <div><label>Tudásbázisok (RAG)</label><div id="cColl" class="mpick" style="max-height:160px"></div>
        <label class="switch" style="margin-top:6px"><input type="checkbox" id="cRagAuto" ${meta.rag_auto === false ? "" : "checked"}><span class="tr"></span>Minden kérdéshez automatikusan keres</label>
        <div class="faint" style="margin-top:4px">Kikapcsolva az agent csak akkor keres, ha szüksége van rá (knowledge_search).</div></div>
      <div><label>Tudásforrások (fájlok, mappák)</label><div id="cKn" style="display:flex;flex-direction:column;gap:5px"></div>
        <div class="btns"><input class="inp grow" id="cKnPath" placeholder="Útvonal"><button class="btn sm" id="cKnAdd">Hozzáad</button><button class="btn sm" id="cKnPick">Tallóz…</button></div></div>
      <div><label>Élő jegyzetek – a tömörítést is túlélik, az agent is írja</label><textarea class="inp" id="cNotes" rows="6">${esc(meta.notes)}</textarea></div>
      <div><button class="btn pri" id="cSave">Mentés</button></div>`;
    let kn = [...(meta.knowledge || [])];
    const cb = p.querySelector("#cColl");
    const colls = await api("/api/rag/collections").catch(() => []), on = new Set(meta.collections || []);
    if (!cb.isConnected) return;  // a newer render replaced this one
    if (!colls.length) cb.innerHTML = '<span class="faint">Még nincs tudásbázis. <a href="#" id="cGoKb">Létrehozás a Flintbox RAG-ban</a></span>';
    for (const k of colls) cb.append(el("label", "", `<input type="checkbox" value="${esc(k.id)}" ${on.has(k.id) ? "checked" : ""}><span>${esc(k.name)} <span class="faint">· ${k.n_docs} dok.</span></span>`));
    $("#cGoKb")?.addEventListener("click", e => { e.preventDefault(); launchApp("rag"); });
    const drawKn = () => { const b = $("#cKn"); b.innerHTML = ""; kn.forEach((k, i) => { const d = el("div", "kitem", `<span title="${esc(k)}">${esc(k)}</span><button class="ibtn" style="width:22px;height:22px">${icon("x", 13)}</button>`); d.querySelector("button").onclick = () => { kn.splice(i, 1); drawKn(); }; b.append(d); }); };
    drawKn();
    $("#cKnAdd").onclick = () => { const v = $("#cKnPath").value.trim(); if (v) { kn.push(v); $("#cKnPath").value = ""; drawKn(); } };
    $("#cKnPick").onclick = async () => { const r = await api("/api/pick-folder", { method: "POST", body: { initial: S.session.workspace } }); if (r.path) { kn.push(r.path); drawKn(); } };
    $("#cSave").onclick = async () => {
      S.session = await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { persona: $("#cPersona").value, instructions: $("#cInstr").value, notes: $("#cNotes").value, knowledge: kn,
        collections: [...document.querySelectorAll("#cColl input:checked")].map(i => i.value), rag_auto: $("#cRagAuto").checked } } });
      toast("Mentve");
    };
  }
}
async function viewFile(path) {
  const r = await api(`/api/file?path=${encodeURIComponent(path)}`).catch(() => null);
  modal(`<h2 class="mono" style="font-size:13px">${esc(path)}</h2><div class="md"><pre><code>${esc(r ? r.content : "(a fájl nem létezik)")}</code></pre></div>`);
}

// ---------------- modal / settings ----------------
function modal(html, nav, small) {
  const root = $("#modalRoot");
  root.innerHTML = `<div class="modal-bg"><div class="modal ${small ? "small" : ""}" ${nav || small ? "" : 'style="grid-template-columns:1fr"'}>${nav || ""}<div class="mbody"><button class="ibtn close">${icon("x")}</button><div id="mcontent">${html}</div></div></div></div>`;
  const close = () => root.innerHTML = "";
  root.querySelector(".close").onclick = close;
  root.querySelector(".modal-bg").onmousedown = e => { if (e.target.classList.contains("modal-bg")) close(); };
  return { root, close, body: root.querySelector("#mcontent") };
}
const SECTIONS = { models: "Modellek", soul: "Identitás és memória", personas: "Personák", secrets: "Kulcsok és web", engine: "Motor (llama.cpp)", advanced: "Haladó" };
function openSettings(sec = "models") {
  const allowed = { core: Object.keys(SECTIONS), rag: ["models", "secrets"], lora: ["models", "engine", "secrets"] }[APP];
  if (!allowed.includes(sec)) sec = allowed[0];
  const nav = `<nav><h3>Beállítások</h3>${Object.entries(SECTIONS).filter(([k]) => allowed.includes(k)).map(([k, v]) => `<button data-s="${k}">${v}</button>`).join("")}</nav>`;
  const { root } = modal("", nav);
  const go = s => { root.querySelectorAll("nav button").forEach(b => b.classList.toggle("on", b.dataset.s === s)); SET[s]($("#mcontent")); };
  root.querySelectorAll("nav button").forEach(b => b.onclick = () => go(b.dataset.s));
  go(sec);
}
$("#openSettings").onclick = () => openSettings("models");
const saveCfg = async (quiet) => { S.cfg = await api("/api/config", { method: "PUT", body: S.cfg }); renderModels(); if (!quiet) toast("Mentve"); };

const SET = {
  models(c) { Conn.settings(c); },
  async personas(c) {
    const ps = await api("/api/personas");
    c.innerHTML = `<h2>Personák</h2><p class="lead">Beszélgetésenként választható viselkedések (jobb panel, Kontextus fül).</p><div id="pl"></div><button class="btn" id="padd">Új persona</button>`;
    const box = $("#pl");
    const row = p => {
      const b = el("div", "box", `<div class="grid2"><div class="field"><label>Azonosító</label><input class="inp" data-k="id" value="${esc(p.id)}"></div><div class="field"><label>Név</label><input class="inp" data-k="name" value="${esc(p.name)}"></div></div>
        <div class="field"><label>Leírás</label><input class="inp" data-k="description" value="${esc(p.description)}"></div><div class="field"><label>Utasítások</label><textarea class="inp" data-k="body" rows="4">${esc(p.body)}</textarea></div>
        <div class="btns"><button class="btn pri sm" data-a="s">Mentés</button><button class="btn ghost sm danger" data-a="d">Törlés</button></div>`);
      const v = k => b.querySelector(`[data-k="${k}"]`).value;
      b.querySelector('[data-a="s"]').onclick = async () => { await api(`/api/personas/${encodeURIComponent(v("id"))}`, { method: "PUT", body: { name: v("name"), description: v("description"), body: v("body") } }); toast("Persona mentve"); };
      b.querySelector('[data-a="d"]').onclick = async () => { await api(`/api/personas/${encodeURIComponent(p.id)}`, { method: "DELETE" }); b.remove(); };
      box.append(b);
    };
    ps.forEach(row);
    $("#padd").onclick = () => row({ id: "uj-persona", name: "Új persona", description: "", body: "" });
  },
  async soul(c) {
    const m = await api("/api/memory");
    c.innerHTML = `<h2>Identitás és memória</h2><p class="lead">A SOUL.md az agent alap személyisége. A USER.md és a MEMORY.md tartós memória minden beszélgetéshez.</p>
      <div class="field"><label>SOUL.md</label><textarea class="inp" id="sSoul" rows="6">${esc(m.soul)}</textarea></div>
      <div class="field"><label>USER.md</label><textarea class="inp" id="sUser" rows="6">${esc(m.user)}</textarea></div>
      <div class="field"><label>MEMORY.md</label><textarea class="inp" id="sMem" rows="8">${esc(m.memory)}</textarea></div><button class="btn pri" id="sSave">Mentés</button>`;
    $("#sSave").onclick = async () => { await api("/api/memory", { method: "PUT", body: { soul: $("#sSoul").value, user: $("#sUser").value, memory: $("#sMem").value } }); toast("Mentve"); };
  },
  secrets(c) {
    const cfg = S.cfg;
    c.innerHTML = `<h2>Kulcsok és web</h2><p class="lead">A konfigurációban <code>\${NÉV}</code> formában hivatkozhatók (MCP fejlécek, környezeti változók). Helyben tárolódnak: ~/.flintbox/config.json.</p><div id="sec"></div>
      <div class="btns"><input class="inp" id="newSecName" placeholder="UJ_KULCS_NEVE" style="max-width:240px"><button class="btn" id="addSec">Hozzáadás</button></div>
      <h2 style="margin-top:24px">Webes keresés</h2><div class="grid2"><div class="field"><label>Kereső</label><select class="inp" id="wEngine">${["auto", "duckduckgo", "searxng", "brave", "tavily"].map(e => `<option ${cfg.web.engine === e ? "selected" : ""}>${e}</option>`).join("")}</select></div>
      <div class="field"><label>SearXNG URL (nem kötelező)</label><input class="inp" id="wSearx" value="${esc(cfg.web.searxng_url || "")}"></div></div>
      <p class="faint">auto: Tavily, Brave, SearXNG, majd kulcs nélküli metakeresés.</p><button class="btn pri" id="saveSec">Mentés</button>`;
    const draw = () => { const b = $("#sec"); b.innerHTML = ""; for (const [k, v] of Object.entries(cfg.secrets)) b.append(el("div", "field", `<label class="mono">${esc(k)}${k === "GITHUB_TOKEN" ? ' <span class="faint">– GitHub MCP-hez</span>' : ""}</label><input class="inp" type="password" data-k="${esc(k)}" value="${esc(v)}">`)); };
    draw();
    $("#addSec").onclick = () => { const n = $("#newSecName").value.trim().toUpperCase(); if (n) { cfg.secrets[n] = ""; draw(); } };
    $("#saveSec").onclick = () => { c.querySelectorAll("#sec input").forEach(i => cfg.secrets[i.dataset.k] = i.value); cfg.web.engine = $("#wEngine").value; cfg.web.searxng_url = $("#wSearx").value; saveCfg(); };
  },
  async engine(c) {
    c.innerHTML = '<span class="faint">Keresés…</span>';
    let d;
    try { d = await api("/api/engine"); } catch (e) { c.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    const f = d.found || {};
    const KV = [["f16", "f16 (pontos)"], ["q8_0", "q8_0 (fele memória)"], ["q4_0", "q4_0 (negyed)"]];
    c.innerHTML = `<h2>Motor (llama.cpp)</h2><p class="lead">A Flintbox saját futtatója: GGUF modellek és LoRA adapterek a llama.cpp <code>llama-server</code>-ével. Első használatkor indul, a programmal együtt áll le. A modellválasztóban „llama.cpp · …” néven jelennek meg.</p>
      <div class="box">${f.server ? `<div class="kv"><span>Futtató</span><span class="mono" style="font-size:12px">${esc(f.server)}</span><span>Forrás</span><span>${esc(f.source)}${f.version ? ` · ${esc(f.version)}` : ""}</span>
        <span>Eszköz</span><span>${f.devices?.length ? f.devices.map(esc).join("<br>") : '<span class="badge warn">csak CPU</span>'}</span><span>Kvantáló</span><span>${f.quantize ? '<span class="badge ok">llama-quantize</span>' : '<span class="faint">nincs – csak Q8_0 / F16 export</span>'}</span></div>`
        : `<div class="errbox">Nem találok llama-servert. Telepítsd az Ollamát (benne van), vagy töltsd le a llama.cpp kiadását, és add meg a mappáját.</div>`}
        <div class="row" style="gap:6px;margin-top:10px"><input class="inp mono" id="eDir" placeholder="llama.cpp mappa (nem kötelező – alapból automatikus)" value="${esc(S.cfg.engine?.llama_dir || "")}"><button class="btn sm" id="eDirS">Mentés és újrakeresés</button></div></div>
      <h2 style="margin-top:20px">Modellek</h2><div id="eList"></div>
      <h2 style="margin-top:20px">GGUF hozzáadása</h2><div class="row" style="gap:6px"><select class="inp" id="eG"><option value="">– letöltött GGUF –</option>${(d.local_gguf || []).filter(m => /\.gguf$/i.test(m.path || "")).map(m => `<option value="${esc(m.path)}">${esc(m.name || m.path)}</option>`).join("")}</select><input class="inp mono" id="eGp" placeholder="vagy teljes útvonal: D:\\modellek\\valami.gguf"><button class="btn sm pri" id="eAdd">Hozzáadás</button></div>`;
    $("#eDirS").onclick = async () => { S.cfg.engine = { ...(S.cfg.engine || {}), llama_dir: $("#eDir").value.trim() }; await api("/api/engine/settings", { method: "PUT", body: { llama_dir: S.cfg.engine.llama_dir } }); S.cfg = await api("/api/config"); SET.engine(c); };
    $("#eAdd").onclick = async () => { try { await api("/api/engine/models", { method: "POST", body: { gguf: $("#eGp").value.trim() || $("#eG").value } }); S.cfg = await api("/api/config"); renderModels(); SET.engine(c); } catch (e) { toast(e.message, 6000); } };
    const list = $("#eList");
    if (!d.models.length) list.innerHTML = '<p class="faint">Még nincs. Egy LoRA tanítás után („Futtatás llama.cpp-vel”) vagy egy letöltött GGUF-ből jön létre.</p>';
    for (const m of d.models) {
      const b = el("div", "box", `<div class="row"><span class="dot ${m.running ? "done" : ""}"></span><b>${esc(m.name || m.alias)}</b><span class="faint">${m.quant ? esc(m.quant) + " · " : ""}${m.size_gb != null ? m.size_gb + " GB" : '<span class="badge err">hiányzó fájl</span>'}${m.loras?.length ? ` · ${m.loras.length} LoRA` : ""} · port ${m.port}</span><span class="spacer"></span>
          <button class="btn sm" data-a="run">${m.running ? "Leállítás" : "Indítás"}</button><button class="btn sm ghost" data-a="log">Napló</button><button class="btn sm ghost danger" data-a="del">Törlés</button></div>
        <div class="faint mono" style="font-size:11.5px;margin:6px 0">${esc(m.gguf)}${(m.loras || []).map(l => `<br>+ LoRA ${esc(l.path)} × ${l.scale}`).join("")}</div>
        <div class="grid2"><div class="field"><label>Kontextus (token)</label><input class="inp" data-k="ctx" type="number" step="1024" value="${m.ctx || 8192}"></div>
          <div class="field"><label>KV cache</label><select class="inp" data-k="kv">${KV.map(([v, l]) => `<option value="${v}" ${m.kv === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
          <div class="field"><label>MoE szakértők CPU-n (--n-cpu-moe)</label><input class="inp" data-k="ncmoe" type="number" min="0" value="${m.ncmoe || 0}"></div>
          <div class="field"><label>LoRA erősség</label><input class="inp" data-k="scale" type="number" step="0.1" min="0" max="2" value="${m.loras?.[0]?.scale ?? 1}" ${m.loras?.length ? "" : "disabled"}></div>
          <div class="field"><label>Vázlatmodell (spekulatív dekódolás, GGUF)</label><input class="inp mono" data-k="draft" value="${esc(m.draft || "")}"></div>
          <div class="field"><label>Extra kapcsolók</label><input class="inp mono" data-k="extra" value="${esc(m.extra || "")}" placeholder="pl. --temp 0.7"></div></div>
        <button class="btn sm pri" data-a="save">Mentés</button><div class="logbox" data-a="lg" style="display:none;margin-top:8px"></div>`);
      const v = k => b.querySelector(`[data-k="${k}"]`).value;
      b.querySelector('[data-a="save"]').onclick = async () => {
        const body = { ctx: +v("ctx"), kv: v("kv"), ncmoe: +v("ncmoe"), draft: v("draft").trim(), extra: v("extra").trim() };
        if (m.loras?.length) body.loras = m.loras.map((l, i) => i ? l : { ...l, scale: +v("scale") });
        try { await api(`/api/engine/models/${m.id}`, { method: "PATCH", body }); S.cfg = await api("/api/config"); toast("Mentve"); } catch (e) { toast(e.message, 6000); }
      };
      b.querySelector('[data-a="run"]').onclick = async e => {
        e.target.disabled = true; e.target.textContent = m.running ? "Leállítás…" : "Indul…";
        try { await api(`/api/engine/models/${m.id}/${m.running ? "stop" : "start"}`, { method: "POST" }); } catch (er) { toast(er.message.slice(0, 400), 8000); }
        SET.engine(c);
      };
      b.querySelector('[data-a="log"]').onclick = async () => { const lg = b.querySelector('[data-a="lg"]'); lg.style.display = ""; lg.textContent = (await api(`/api/engine/models/${m.id}/log`)).log || "(üres)"; lg.scrollTop = lg.scrollHeight; };
      b.querySelector('[data-a="del"]').onclick = async () => { if (!confirm(`Törlöd: ${m.name}? (A GGUF fájl megmarad.)`)) return; await api(`/api/engine/models/${m.id}`, { method: "DELETE" }); S.cfg = await api("/api/config"); renderModels(); SET.engine(c); };
      list.append(b);
    }
  },
  advanced(c) {
    const cfg = S.cfg;
    const f = (k, label, step = "1") => `<div class="field"><label>${label}</label><input class="inp" data-k="${k}" type="number" step="${step}" value="${esc(cfg[k])}"></div>`;
    c.innerHTML = `<h2>Haladó</h2><p class="lead">Helyi modellekre hangolt korlátok.</p><div class="grid2">
      ${f("max_iterations", "Max. lépés kérésenként")}${f("max_parallel_subagents", "Párhuzamos subagentek")}${f("verify_rounds", "Önellenőrzési körök")}${f("deferred_tools_threshold", "MCP eszközök igény szerinti betöltése e szám felett")}
      ${f("tool_output_limit", "Eszközkimenet limit (karakter)")}${f("compact_at", "Tömörítés a kontextus ekkora hányadánál", "0.01")}</div>
      <div class="field"><label>Alapértelmezett engedély mód</label><select class="inp" id="aMode">${[["plan", "Terv"], ["ask", "Kérdez"], ["auto_edit", "Szabad szerkesztés"], ["yolo", "Teljes automata"]].map(([m, l]) => `<option value="${m}" ${cfg.permission_mode === m ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label class="switch"><input type="checkbox" id="aVerify" ${cfg.auto_verify ? "checked" : ""}><span class="tr"></span>Önellenőrzés alapból bekapcsolva</label></div>
      <div class="field"><label>Külső skill mappák (soronként)</label><textarea class="inp mono" id="aSkills" rows="3">${esc((cfg.skill_dirs || []).join("\n"))}</textarea></div>
      <button class="btn pri" id="aSave">Mentés</button>`;
    $("#aSave").onclick = () => {
      c.querySelectorAll("input[data-k]").forEach(i => cfg[i.dataset.k] = +i.value);
      cfg.permission_mode = $("#aMode").value; cfg.auto_verify = $("#aVerify").checked;
      cfg.skill_dirs = $("#aSkills").value.split("\n").map(s => s.trim()).filter(Boolean); saveCfg();
    };
  },
};

// ---------------- boot ----------------
function setupApp(info) {
  document.querySelectorAll("#nav [data-view]").forEach(b => { if (!hasView(b.dataset.view)) b.remove(); });
  if (APP !== "core") $("#brandName").innerHTML = `Flintbox <span class="appsub">${APP === "rag" ? "RAG" : "LoRa"}</span>`;
  const others = Object.keys(APP_NAMES).filter(k => k !== APP && (info?.siblings?.[k] ?? true));
  const box = $("#sideApps");
  if (others.length) {
    box.innerHTML = `<div class="lbl">Programok</div>` + others.map(k => `<button class="btn ghost" data-app="${k}" data-ic="${{ core: "message", rag: "book", lora: "activity" }[k]}">${APP_NAMES[k]}</button>`).join("");
    box.querySelectorAll("button").forEach(b => b.onclick = () => launchApp(b.dataset.app));
  }
  hydrateIcons(box);
}
// another Flintbox program may have changed the shared config (connections, keys) meanwhile
window.addEventListener("focus", async () => { try { S.cfg = await api("/api/config"); renderModels(); } catch { } });

(async function boot() {
  setupApp(await api("/api/app").catch(() => null));
  hydrateIcons(); setTheme(document.documentElement.dataset.theme); setRunning(false);
  S.cfg = await api("/api/config");
  if (APP !== "core") { showView(APP_VIEWS[0]); return; }
  renderModels(); setWs(S.cfg.default_workspace); renderMode();
  await loadSessions();
  const last = localStorage.getItem("flintbox.sid");
  if (last && S.sessions.find(s => s.id === last)) await openSession(last); else showEmpty();
  renderRight();
  input.focus();
})();
