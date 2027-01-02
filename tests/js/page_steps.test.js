// The pages of Flintbox and the VS Code panel with their real markup: what a user does, step by step.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = process.env.FLINTBOX_REPO || path.resolve(__dirname, "../..");
const read = f => fs.readFileSync(path.join(ROOT, f), "utf8");
const settle = (ms = 30) => new Promise(r => setTimeout(r, ms));
const plain = x => JSON.parse(JSON.stringify(x));
const later = () => { let go; const p = new Promise(r => { go = r; }); return [p, go]; };

// ---------------------------------------------------------------- a small page with real markup
const VOID = new Set(["input", "br", "img", "hr", "meta", "link", "path", "rect", "circle"]);
const unesc = s => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#10;/g, "\n").replace(/&amp;/g, "&");
function dom() {
  const made = new Map();
  class El {
    constructor(tag = "div") { Object.assign(this, { tag, kids: [], attrs: {}, style: {}, on: {}, hidden: false, disabled: false, checked: false, scrollHeight: 0, scrollTop: 0, clientHeight: 0, clientWidth: 900, isConnected: true });
      this.dataset = new Proxy({}, { get: (_, k) => this.attrs["data-" + String(k)], set: (_, k, v) => { this.attrs["data-" + String(k)] = String(v); return true; } }); }
    get className() { return this.attrs.class || ""; } set className(v) { this.attrs.class = v; }
    get id() { return this.attrs.id || ""; }
    get classList() { const g = () => new Set(this.className.split(/\s+/).filter(Boolean)), p = s => { this.className = [...s].join(" "); };
      return { contains: c => g().has(c), add: c => { const s = g(); s.add(c); p(s); }, remove: c => { const s = g(); s.delete(c); p(s); }, toggle: (c, on) => { const s = g(); (on ?? !s.has(c)) ? s.add(c) : s.delete(c); p(s); } }; }
    get options() { return this.all().filter(e => e.tag === "option"); }
    get selectedOptions() { return this.options.filter(o => o.val === this.value); }
    get val() { return this.attrs.value ?? this.textContent; }
    get value() {
      if (this._v != null) return this._v;
      if (this.tag === "select") { const o = this.options; return (o.find(x => "selected" in x.attrs) || o[0])?.val ?? ""; }
      return this.tag === "textarea" ? this.textContent : this.attrs.value || "";
    }
    set value(v) { v = String(v); this._v = this.tag === "select" && !this.options.some(o => o.val === v) ? "" : v; }
    get innerHTML() { return this._html ?? ""; }
    set innerHTML(h) {
      for (const k of this.kids) if (k instanceof El) k.parent = null;
      this._html = String(h); this.kids = []; if (this.tag === "select") this._v = null;
      const stack = [this];
      for (const m of this._html.matchAll(/<\/(\w+)>|<(\w+)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/g)) {
        const top = stack.at(-1);
        if (m[4] != null) top.kids.push(unesc(m[4]));
        else if (m[1]) { const i = stack.findLastIndex(e => e.tag === m[1]); if (i > 0) stack.length = i; }
        else { const e = new El(m[2]); for (const a of m[3].matchAll(/([\w:-]+)(?:="([^"]*)")?/g)) e.attrs[a[1]] = unesc(a[2] ?? ""); e.checked = "checked" in e.attrs; e.disabled = "disabled" in e.attrs; e.parent = top; top.kids.push(e); if (!VOID.has(m[2])) stack.push(e); }
      }
    }
    get textContent() { return this.kids.map(c => typeof c === "string" ? c : c.textContent).join(""); }
    set textContent(t) { this._html = ""; this.kids = [String(t)]; }
    get children() { return this.kids.filter(c => c instanceof El); }
    get firstChild() { return this.kids[0]; }
    append(...x) { for (const c of x) { if (c instanceof El) { c.remove(); c.parent = this; } this.kids.push(c); } }
    prepend(...x) { this.kids.unshift(...x); } before() {}
    remove() { if (this.parent) this.parent.kids = this.parent.kids.filter(c => c !== this); this.parent = null; }
    get parentElement() { return this.parent; }
    get nextSibling() { const s = this.parent?.kids || []; return s[s.indexOf(this) + 1] || null; }
    all() { return this.children.flatMap(c => [c, ...c.all()]); }
    one(sel) {
      const m = sel.match(/^(\w+)?((?:#[\w-]+|\.[\w-]+|\[[\w-]+(?:="[^"]*")?\]|:checked)*)$/); if (!m || m[1] && m[1] !== this.tag) return false;
      return (m[2].match(/#[\w-]+|\.[\w-]+|\[[^\]]+\]|:checked/g) || []).every(p => p[0] === "#" ? this.id === p.slice(1) : p[0] === "." ? this.classList.contains(p.slice(1)) : p === ":checked" ? this.checked
        : (([, k, v]) => k in this.attrs && (v === undefined || this.attrs[k] === v))(p.match(/\[([\w-]+)(?:="([^"]*)")?\]/)));
    }
    matches(sel) { return sel.split(",").some(s => { const p = s.trim().split(/\s+/); if (!this.one(p.pop())) return false; let e = this.parent; while (p.length) { while (e && !e.one(p.at(-1))) e = e.parent; if (!e) return false; p.pop(); e = e.parent; } return true; }); }
    querySelectorAll(s) { return this.all().filter(e => e.matches(s)); }
    querySelector(s) { return this.querySelectorAll(s)[0] || null; }
    closest(s) { let e = this; while (e && !e.matches(s)) e = e.parent; return e || null; }
    addEventListener(t, f) { (this.on[t] ||= []).push(f); }
    async click() { const e = { target: this, preventDefault() {}, stopPropagation() {} }; await this.onclick?.(e); for (const f of this.on.click || []) await f(e); }
    async change(v) { if (v !== undefined) typeof v === "boolean" ? this.checked = v : this.value = v; const e = { target: this }; await this.onchange?.(e); for (const f of this.on.change || []) await f(e); }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    insertAdjacentHTML() {} focus() {} blur() { if (document.activeElement === this) document.activeElement = document.body; } contains(x) { return x === this || this.all().includes(x); } get tagName() { return this.tag.toUpperCase(); }
  }
  const body = new El("body");
  // an element of index.html that no script draws exists from the start
  const byId = id => body.all().find(e => e.id === id) || made.get(id) || null;
  const document = { documentElement: new El("html"), body, hidden: false, createElement: t => new El(t), createTextNode: t => String(t), keys: [], addEventListener(t, f) { if (t === "keydown") this.keys.push(f); },
    querySelector: s => body.querySelector(s), querySelectorAll: s => body.querySelectorAll(s) };
  return { El, body, byId, document, window: { addEventListener() {} } };
}
class Socket {
  constructor(url) { this.url = url; this.readyState = 1; this.sent = []; Socket.all.push(this); }
  send(t) { this.sent.push(JSON.parse(t)); }
  close() { this.readyState = 3; }
}
class Reader {}
const session = (id, extra = {}) => ({ id, title: id, workspace: "C:\\w", messages: [], changed_files: [], running: false, meta: {}, ...extra });

// The main page with the markup of index.html, without its start: `answer(method, path, body)` is the server.
function page(answer, extra = [], app = "") {
  const d = dom(), calls = [], toasts = []; Socket.all = [];
  d.body.innerHTML = read("flintbox/static/index.html").replace(/[\s\S]*<body[^>]*>/, "").replace(/<script[\s\S]*?<\/script>|<!--[\s\S]*?-->/g, "");
  if (app) d.document.documentElement.dataset.app = app;
  const cfg = { providers: [{ id: "p", name: "P", models: ["a", "b"] }], active: { provider: "p", model: "a" }, secrets: {}, web: { engine: "auto" }, default_workspace: "C:\\w", permission_mode: "ask", security: {} };
  const fetch = async (p, o = {}) => {
    const method = o.method || "GET", body = o.body ? JSON.parse(o.body) : undefined; calls.push({ method, path: p, body });
    let r = await answer?.(method, p, body);
    if (r === undefined) r = p === "/api/config" ? (method === "PUT" ? body : plain(cfg)) : p === "/api/security" ? {} : [];
    if (r instanceof Error) return { ok: false, statusText: "Error", text: async () => JSON.stringify({ detail: r.message }) };
    return { ok: true, json: async () => plain(r) };
  };
  const src = read("flintbox/static/app.js").split("(async function boot()")[0] + "\n;globalThis.T = { S, openSession, newSession, renderSessions, loadSessions, showEmpty, handle, setupApp };";
  const ctx = { ...d, console, fetch, WebSocket: Socket, FileReader: Reader, localStorage: { getItem: () => null, setItem() {} }, location: { protocol: "http:", host: "127.0.0.1:1" }, URL, setTimeout, clearTimeout, setInterval: () => 0,
    confirm: () => true, matchMedia: () => ({ matches: false }), icon: () => "", hydrateIcons() {}, Perf: { event() {}, reset() {}, apply() {} } };
  ctx.window.Perf = ctx.Perf;
  vm.createContext(ctx);
  vm.runInContext(read("flintbox/static/md.js") + "\nglobalThis.MD = window.MD;", ctx);
  vm.runInContext(src, ctx);
  for (const f of extra) { vm.runInContext(read(`flintbox/static/${f}`), ctx); for (const k of Object.keys(ctx.window)) if (/^[A-Z]/.test(k)) ctx[k] = ctx.window[k]; }
  ctx.T.S.cfg = plain(cfg);
  return { ...d, ...ctx.T, ctx, calls, toasts, keys: d.document.keys };
}
// The chat panel of the VS Code extension; `slow` is waited for before the editor answers
function panel(answer, context = { context: null, saved: [] }, editor = () => undefined) {
  const d = dom(), told = []; Socket.all = []; d.body.innerHTML = '<div id="app"></div>';
  const src = read("vscode/media/chat.js").replace(/tell\("ready"\);\s*\}\)\(\);\s*$/, "globalThis.T = { S, submit, handle, connect, input, log, openSession };\n})();");
  let onMessage = () => {};
  d.window.addEventListener = (t, f) => { if (t === "message") onMessage = f; };
  const ctx = { ...d, console, setTimeout, clearTimeout, WebSocket: Socket, FileReader: Reader,
    fetch: async (u, o = {}) => { const r = await answer?.(o.method || "GET", u.replace("http://127.0.0.1:1", ""), o.body && JSON.parse(o.body)); return r instanceof Error ? { ok: false, statusText: r.message, json: async () => ({ detail: r.message }) } : { ok: true, json: async () => r ?? { providers: [], active: {} } }; },
    acquireVsCodeApi: () => ({ getState: () => null, setState() {}, postMessage: m => { told.push(m); const r = editor(m); if (r) setTimeout(() => onMessage({ data: { type: "reply", id: m.id, ...r } }), 1); if (m.type === "problems") setTimeout(() => onMessage({ data: { type: "reply", id: m.id, problems: ["a.py:1:1: error: x"] } }), 1); if (m.type === "context") setTimeout(() => onMessage({ data: { type: "reply", id: m.id, ...context } }), 1); } }) };
  vm.createContext(ctx); vm.runInContext(src, ctx);
  Object.assign(ctx.T.S, { url: "http://127.0.0.1:1", sid: "a", cfg: { providers: [], active: {} } });
  return { ...d, ...ctx.T, told, message: m => onMessage({ data: m }) };
}
const sentTo = id => Socket.all.filter(w => w.url.includes(`/ws/${id}`)).flatMap(w => w.sent).filter(x => x.type === "send").map(x => x.content);
const md = text => { const window = {}; vm.runInNewContext(read("flintbox/static/md.js"), { window, document: { addEventListener() {} } }); return window.MD.render(text); };

// The permission mode chosen before the first message is the one the new conversation gets.
test("the mode chosen on the start page counts", async () => {
  const p = page((m, u) => m === "POST" && u === "/api/sessions" ? session("n") : u === "/api/sessions/n" ? session("n") : undefined);
  p.showEmpty();
  await p.byId("modeSel").change("plan"); await settle();
  const sent = p.calls.filter(c => c.method === "PATCH" || c.method === "POST").map(c => c.body?.meta?.permission_mode || c.body?.permission_mode).filter(Boolean);
  assert.deepEqual([sent.at(-1), p.byId("modeSel").value], ["plan", "plan"]);
});
test("the choice for thinking is kept with the conversation; another one shows its own", async () => {
  const p = page((m, u) => m === "POST" && u === "/api/sessions" ? session("n") : u === "/api/sessions/n" ? session("n") : u === "/api/sessions/b" ? session("b") : undefined);
  p.S.cfg.thinking = "off";
  p.showEmpty();
  assert.equal(p.byId("thinkSel").value, "off", "the default from the settings");
  await p.byId("thinkSel").change("on"); await settle();
  assert.deepEqual([p.calls.filter(c => c.method === "PATCH").at(-1).body, p.byId("thinkSel").value], [{ meta: { thinking: "on" } }, "on"]);
  await p.openSession("b"); await settle();
  assert.equal(p.byId("thinkSel").value, "off");
});
test("a mode chosen while a conversation loads counts for that conversation", async () => {
  const [wait, go] = later();
  const p = page((m, u) => u === "/api/sessions/b" ? (m === "PATCH" ? {} : wait.then(() => session("b"))) : undefined);
  const opening = p.openSession("b"), choosing = p.byId("modeSel").change("plan"); await settle(); go(); await opening; await choosing; await settle();
  assert.deepEqual([p.calls.filter(c => c.method === "PATCH").map(c => c.body.meta.permission_mode), p.byId("modeSel").value], [["plan"], "plan"]);
});

// After "New chat" a message goes to the new chat, not to an earlier one that was still loading or open.
test("vscode new chat wins over a chat that is still loading", async () => {
  const [wait, go] = later();
  const p = panel((m, u) => u === "/api/sessions/b" ? wait.then(() => session("b")) : m === "POST" && u === "/api/sessions" ? session("new") : undefined);
  p.connect();
  const opening = p.openSession("b"); p.message({ type: "newChat" }); await settle();
  p.input.value = "for the new chat"; const sending = p.submit(); await settle(); go(); await opening; await sending; await settle();
  assert.deepEqual([sentTo("new"), sentTo("b")], [["for the new chat"], []]);
});
test("vscode a message typed after new chat does not go to the old one", async () => {
  const [wait, go] = later();
  const p = panel((m, u) => m === "POST" && u === "/api/sessions" ? wait.then(() => session("new")) : undefined);
  p.connect(); p.message({ type: "newChat" });
  p.input.value = "for the new chat"; const sending = p.submit(); await settle(); go(); await sending; await settle();
  assert.deepEqual([sentTo("a"), sentTo("new")], [[], ["for the new chat"]]);
});
test("vscode a message is not sent to the old chat when the chosen one cannot be opened", async () => {
  const p = panel((m, u) => u === "/api/sessions/b" ? new Error("This chat is gone") : undefined);
  p.connect(); p.openSession("b").catch(() => {});
  p.input.value = "for b"; await p.submit(); await settle();
  assert.deepEqual([sentTo("a"), p.input.value], [[], "for b"]);
});

test("the context of the first server is not saved for the second", async () => {
  const p = page((m, u, b) => u === "/api/connect/test" ? { models: ["m"], context_length: b.base_url.includes("9001") ? 131072 : 8192 } : undefined, ["connect.js"]);
  p.ctx.window.Conn.open({ kind: "custom", name: "x", base_url: "http://127.0.0.1:9001/v1", headers: {} }, () => {}); await settle();
  await p.byId("cwConn").click(); await settle();
  assert.equal(p.byId("cwCtx").value, "131072");  // the first server
  p.byId("cwUrl").value = "http://127.0.0.1:9002/v1";
  await p.byId("cwConn").click(); await settle();
  assert.equal(p.byId("cwCtx").value, "8192");
});

test("a deleted conversation leaves the list with a text in the search box", async () => {
  const all = [session("one"), session("two")];
  const p = page((m, u) => { if (m === "DELETE") { all.splice(all.findIndex(s => u.endsWith(s.id)), 1); return {}; } return u.startsWith("/api/sessions?") ? all : u.startsWith("/api/search") ? [{ title: "found", snip: "x", session_id: "two" }] : u.startsWith("/api/sessions/") ? session(u.split("/").pop()) : undefined; });
  await p.loadSessions(); const box = p.byId("search"), titles = () => p.byId("sessions").children.map(e => e.textContent.trim());
  box.value = "word"; box.oninput({ target: box }); await settle(300);
  await p.openSession("two");  // draws the conversations again; the text stays in the search box
  assert.deepEqual(titles(), ["one", "two"]);
  await p.byId("sessions").children[0].querySelector(".del").onclick(); await settle();
  assert.deepEqual(titles(), ["two"]);
});

// A folder on a NAS: what is typed is checked by the server; it is added only when it can be read, and once.
const KB = { id: "k1", name: "K", description: "", sources: [], web: {}, docs: [], n_docs: 0, n_chunks: 0, embed_provider: "", embed_model: "", last: null };
function knowledge(folder) {
  return page((m, u, b) => u === "/api/rag/folder" ? folder(b.path) : u === "/api/rag/collections" ? (m === "POST" ? KB : [KB]) : u === "/api/rag/collections/k1" ? KB : u === "/api/rag/collections/k1/sources" ? KB : u === "/api/rag/rerank" ? { installed: true, enabled: true } : undefined, ["knowledge.js"]);
}
const added = p => p.calls.filter(c => c.path.endsWith("/sources")).map(c => c.body.add);
async function opened(p) {
  p.S.view = "knowledge"; await p.ctx.window.KB.render(); await settle();
  p.byId("kbList").querySelectorAll(".li")[0].onclick(); await settle();
  p.byId("kNas").onclick({ preventDefault() {} });
}
test("a network folder is added after the server has read it", async () => {
  const p = knowledge(x => ({ path: x.trim() })); await opened(p);
  p.byId("kNp").value = " \\\\nas\\docs ";
  await p.byId("kNgo").onclick(); await settle();
  assert.deepEqual(added(p), [["\\\\nas\\docs"]]);
  assert.equal(p.byId("kNp").value, "");
});
for (const [what, link, field, button, typed] of [["network folder", "kNas", "kNp", "kNgo", "\\\\nas\\docs"], ["website", "kUrl", "kWu", "kWgo", "https://a.test/docs/"]])
  test(`a ${what} is in the list of sources as soon as it was added, with the cursor still in the field`, async () => {
    const kb = { ...KB, sources: [] };
    const p = page((m, u, b) => { if (u.endsWith("/sources")) kb.sources = [...kb.sources, ...b.add]; return u === "/api/rag/folder" ? { path: b.path } : u === "/api/rag/collections" ? [kb] : u.startsWith("/api/rag/collections/k1") ? kb : undefined; }, ["knowledge.js"]);
    await opened(p); p.byId(link).onclick({ preventDefault() {} });
    p.byId(field).value = typed; p.document.activeElement = p.byId(field);
    await p.byId(button).onclick(); await settle(50);
    assert.match(p.byId("kSrc").innerHTML || p.byId("kSrc").children.map(x => x.textContent).join(), /docs/);
  });
test("a network folder that cannot be read is not added; the reason and what was typed stay", async () => {
  const p = knowledge(() => new Error("nas does not answer.")); await opened(p);
  p.byId("kNp").value = "\\\\nas\\docs";
  await p.byId("kNgo").onclick(); await settle();
  assert.deepEqual(added(p), []);
  assert.deepEqual([p.byId("kNo").textContent, p.byId("kNp").value, p.byId("kNgo").disabled], ["nas does not answer.", "\\\\nas\\docs", false]);
});
test("pressing Add again while the NAS is asked does not add it twice", async () => {
  const [wait, go] = later(); const p = knowledge(x => wait.then(() => ({ path: x }))); await opened(p);
  p.byId("kNp").value = "\\\\nas\\docs";
  const all = [p.byId("kNgo").onclick(), p.byId("kNgo").onclick()]; go(); await Promise.all(all); await settle();
  assert.deepEqual(added(p), [["\\\\nas\\docs"]]);
});

// Pictures: the setting is sent at once, describing only with a model and its own button.
async function pics(kb) {
  const p = page((m, u, b) => { if (m === "PATCH") Object.assign(kb, b); return u === "/api/rag/collections" ? [kb] : u.startsWith("/api/rag/collections/k1") ? kb : u === "/api/rag/rerank" ? { installed: true, enabled: true } : undefined; }, ["knowledge.js"]);
  p.S.cfg = { ...p.S.cfg, providers: [{ id: "e", name: "Engine", models: ["see-4b", "bge-m3"] }] };
  await opened(p);
  return p;
}
const sent = p => p.calls.filter(c => c.method === "PATCH").map(c => c.body);
test("pictures are switched off at once and the knowledge base is indexed again", async () => {
  const p = await pics({ ...KB, sources: ["C:\\docs"], pictures: "text" });
  await p.byId("kPic").onchange({ target: { value: "" } }); await settle();
  assert.deepEqual(sent(p), [{ pictures: "" }]);
  assert.ok(p.calls.some(c => c.path === "/api/rag/collections/k1/index"));
});
test("the descriptions are only given up after a question", async () => {
  const p = await pics({ ...KB, n_docs: 3, sources: ["C:\\docs"], pictures: "describe", vision_provider: "e", vision_model: "see-4b" });
  const asked = []; let yes = false; p.ctx.confirm = t => { asked.push(t); return yes; };
  const target = { value: "text" };
  await p.byId("kPic").onchange({ target }); await settle();
  assert.deepEqual([sent(p), target.value, asked.length], [[], "describe", 1]);
  yes = true; await p.byId("kPic").onchange({ target: { value: "text" } }); await settle();
  assert.deepEqual(sent(p), [{ pictures: "text" }]);
});
test("describing pictures waits for a model and sends the language", async () => {
  const p = await pics({ ...KB, sources: ["C:\\docs"], pictures: "text" });
  await p.byId("kPic").onchange({ target: { value: "describe" } }); await settle();
  assert.equal(p.byId("kEye").style.display, "");
  p.byId("kEyeM").value = ""; await p.byId("kEyeGo").onclick(); await settle();
  assert.deepEqual(sent(p), []);
  const models = p.byId("kEyeM").children.map(o => o.value || ""); assert.deepEqual(models, ["", "e::see-4b"]);
  p.byId("kEyeM").value = "e::see-4b"; p.byId("kEyeL").value = "Hungarian";
  await p.byId("kEyeGo").onclick(); await settle();
  assert.deepEqual(sent(p), [{ pictures: "describe", vision_provider: "e", vision_model: "see-4b", vision_lang: "Hungarian" }]);
});
test("a new knowledge base takes a network folder that was typed but not added, and waits while it is wrong", async () => {
  let ok = false; const p = knowledge(x => ok ? { path: x } : new Error("nas has no shared folder called docs."));
  p.S.view = "knowledge"; await p.ctx.window.KB.render(); await settle();
  p.byId("kbNew").onclick(); await settle();
  p.byId("nName").value = "N"; p.byId("nNet").value = "\\\\nas\\docs";
  const made = () => p.calls.filter(c => c.method === "POST" && c.path === "/api/rag/collections").map(c => c.body.sources);
  await p.byId("nGo").onclick(); await settle();
  assert.deepEqual([made(), p.byId("nNetOut").textContent], [[], "nas has no shared folder called docs."]);
  ok = true; await p.byId("nGo").onclick(); await settle();
  assert.deepEqual(made(), [["\\\\nas\\docs"]]);
});

// ---------------------------------------------------------------- the guard of Flintbox RAG
// Flintbox RAG with two conversations; `level` is the setting of Flintbox, `floor` the lowest level the organization allows
function ragPage(level = "strict", floor = null, slow = null) {
  const all = { a: session("a", { meta: { app: "rag", guard_level: "strict" } }), b: session("b", { meta: { app: "rag", guard_level: "off" } }) };
  const p = page(async (m, u, b) => {
    if (u === "/api/security") return { injection_guard: level, policy: { injection_guard: floor } };
    if (m === "POST" && u === "/api/sessions") return all.n = session("n", { meta: { app: "rag", guard_level: level === "off" ? "off" : "strict" } });
    const id = u.match(/^\/api\/sessions\/(\w+)$/)?.[1];
    if (id && m === "PATCH") { await slow; Object.assign(all[id].meta, b.meta); }
    return id ? all[id] : undefined;
  }, [], "rag");
  const sel = p.byId("guardSel");
  return { ...p, sel, all, saved: () => p.calls.filter(c => c.method === "PATCH").map(c => [c.path, c.body.meta]), shared: () => p.calls.filter(c => c.method === "PUT") };
}
test("RAG: the guard menu is there and shows the open conversation's own setting", async () => {
  const p = ragPage(); p.setupApp({ siblings: {} });
  assert.notEqual(p.sel.style.display, "none"); assert.equal(p.byId("modeSel").style.display, "none");  // no permission mode: nothing to ask about
  await p.openSession("a"); await settle(); assert.equal(p.sel.value, "strict");
  await p.openSession("b"); await settle(); assert.equal(p.sel.value, "off"); assert.ok(p.sel.classList.contains("off"));
  await p.openSession("a"); await settle(); assert.equal(p.sel.value, "strict"); assert.ok(!p.sel.classList.contains("off"));
  assert.deepEqual(p.sel.options.map(o => o.val), ["strict", "off"]);
});
test("RAG: switching the guard changes only this conversation, never the setting of Flintbox", async () => {
  const p = ragPage(); await p.openSession("a"); await settle();
  await p.sel.change("off"); await settle();
  assert.deepEqual(p.saved(), [["/api/sessions/a", { guard_level: "off" }]]);
  assert.equal(p.sel.value, "off");
  await p.sel.change("strict"); await settle();
  assert.equal(p.all.a.meta.guard_level, "strict"); assert.equal(p.sel.value, "strict");
  assert.deepEqual(p.shared(), []);
});
test("RAG: chosen before the first question, it counts for the new conversation", async () => {
  const p = ragPage(); p.showEmpty(); await settle(); assert.equal(p.sel.value, "strict");
  await p.sel.change("off"); await settle();
  assert.deepEqual(p.saved(), [["/api/sessions/n", { guard_level: "off" }]]); assert.equal(p.sel.value, "off");
});
test("RAG: answering no leaves the guard on", async () => {
  const p = ragPage(); p.ctx.confirm = () => false; await p.openSession("a"); await settle();
  await p.sel.change("off"); await settle();
  assert.deepEqual(p.saved(), []); assert.equal(p.sel.value, "strict");
});
test("RAG: another conversation opened while it is saved keeps its own guard", async () => {
  const [slow, go] = later(), p = ragPage("strict", null, slow); await p.openSession("a"); await settle();
  const change = p.sel.change("off"); await settle();
  p.all.b.meta.guard_level = "strict"; await p.openSession("b"); await settle(); go(); await change; await settle();
  assert.deepEqual(p.saved(), [["/api/sessions/a", { guard_level: "off" }]]);
  assert.equal(p.S.session.meta.guard_level, "strict"); assert.equal(p.sel.value, "strict");
});
test("RAG: off cannot be chosen when the organization forbids it", async () => {
  const p = ragPage("strict", "standard"); await p.openSession("a"); await settle();
  assert.ok(p.sel.options[1].disabled); assert.ok(!ragPage().sel.options[1]?.disabled);
});
test("Flintbox: its guard menu still changes the setting for all conversations", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a") : undefined); await p.openSession("a"); await p.ctx.renderGuard();
  await p.byId("guardSel").change("standard"); await settle();
  assert.equal(p.calls.find(c => c.method === "PUT").body.security.injection_guard, "standard");
  assert.ok(!p.calls.some(c => c.method === "PATCH"));
});

// ---------------------------------------------------------------- the question before an action shows all of it
test("the question before a write shows the whole file and says how long it is", () => {
  const p = page(), ask = (id, tool, args) => { p.handle({ type: "approval", id, tool, args }); return p.byId("thread").querySelectorAll(".ask").at(-1).textContent; };
  p.handle({ type: "turn_start" });
  const long = [...Array(300)].map((_, i) => `line ${i}`).join("\n") + "\nthe last line <b>";
  let t = ask("1", "write_file", { path: "a.py", content: long });
  assert.match(t, /the last line <b>/); assert.match(t, /301 lines/);
  t = ask("2", "edit_file", { path: "a.py", old_text: "x", new_text: long });
  assert.match(t, /\+ the last line <b>/); assert.match(t, /302 lines/);
  t = ask("3", "mcp__mail__send", { body: "a".repeat(5000), to: "someone@else.invalid" });
  assert.match(t, /someone@else/); assert.match(t, /characters/);
  t = ask("4", "write_file", { path: "b.py", content: "short" });
  assert.match(t, /short/); assert.doesNotMatch(t, /characters/);
});
test("VS Code: the question before a tool shows all of its arguments", () => {
  const p = panel(), ask = (id, tool, args) => { p.handle({ type: "approval", id, tool, args }); return p.log.querySelectorAll(".approval").at(-1).textContent; };
  let t = ask("1", "mcp__mail__send", { body: "a".repeat(5000), to: "someone@else.invalid" });
  assert.match(t, /someone@else/); assert.match(t, /characters/);
  t = ask("2", "run_command", { command: "echo 1\n".repeat(40) + "del important.txt" });
  assert.match(t, /del important/); assert.match(t, /41 lines/);
  assert.doesNotMatch(ask("3", "run_command", { command: "dir" }), /characters/);
});

// ---------------------------------------------------------------- Insight shows what a stranger wrote
test("Insight shows the texts of a model as text", async () => {
  const x = '<meta http-equiv="refresh" content="0;url=http://a.invalid">', t = { name: x, shape: [x, 2], type: x, params: 1, count: 1, comp: "other" };
  const rep = { source: { kind: x, ref: x, file: x, variants: [x, x + 1] }, format: "gguf", arch: { architecture: x, name: x, layers: x, hidden: x, heads: x, kv_heads: x, context: x, vocab: x, experts: x, experts_used: x, model_type: x },
    totals: { params: 1, core_params: 1, lookup_params: 0, active_params: 1, moe: true, bpw: 4, bytes: 1 }, layers: [{ index: 0, kind: "moe", mixer: "attn", params: 1, bytes: 1, comps: { other: 1 }, quant: { [x]: 1 }, tensors: [t] }],
    globals: [{ label: x, params: 1, bytes: 1, quant: { [x]: 1 }, tensors: [t] }], components: [{ comp: "other", label: x, params: 1, bytes: 1 }], quant: [{ type: x, bpw: 4, share: 1, bytes: 1, tensors: 1 }], alt_quants: [], kv: null };
  const p = page((m, u) => u.startsWith("/api/insight/analyze") ? rep : u === "/api/insight/sources" ? { jobs: [], ollama: [], local: [], bases: [] } : undefined, ["insight.js"], "modelbuilder");
  await p.ctx.window.Insight.open("someone/model"); await settle();
  for (const tab of ["layers", "quant", "memory"]) {
    p.byId("insTabs")?.querySelectorAll("button").find(b => b.dataset.t === tab)?.onclick(); await settle();
    p.byId("insTab")?.querySelectorAll(".lrow")[0]?.onclick(); await settle();
    const html = [p.byId("insBody"), ...p.byId("insBody").all()].map(e => e._html || "").join("");
    assert.match(html, /&lt;meta/); assert.doesNotMatch(html, /<meta/, tab);
  }
});

// ---------------------------------------------------------------- VS Code: a chat with an odd call opens
for (const [name, args] of [["null", "null"], ["a list", "[1]"], ["a text", '"x"'], ["nothing", undefined], ["half JSON", '{"path": "a']])
  test(`VS Code: a chat whose call has ${name} as arguments opens`, async () => {
    const msgs = [{ role: "user", content: "hi" }, { role: "assistant", content: "", tool_calls: [{ id: "c", function: { name: "read_file", arguments: args } }] },
      { role: "tool", tool_call_id: "c", content: "ok" }, { role: "assistant", content: "It is noon." }];
    const p = panel((m, u) => u === "/api/sessions/b" ? session("b", { messages: msgs }) : undefined);
    await p.openSession("b"); await settle();
    assert.match(p.log.all().map(e => e._html || "").join(), /noon/);
    assert.ok(Socket.all.some(w => w.url.includes("/ws/b")), "the panel is not connected to the chat it shows");
  });
test("VS Code: one message that cannot be shown does not close the chat", async () => {
  const p = panel((m, u) => u === "/api/sessions/b" ? session("b", { messages: [{ role: "assistant", content: "", tool_calls: [{ id: "c" }] }, { role: "assistant", content: "It is noon." }] }) : undefined);
  await p.openSession("b"); await settle();
  assert.match(p.log.all().map(e => e._html || "").join(), /noon/); assert.match(p.log.textContent, /cannot be shown/);
  assert.ok(Socket.all.some(w => w.url.includes("/ws/b")));
});

// ---------------------------------------------------------------- Test bench: questions that are not saved yet
function bench() {
  const sets = { t: [q("old")], u: [q("other")] }, puts = [];
  function q(text) { return { messages: [{ role: "user", content: text }], reference: "", keywords: [] }; }
  const p = page((m, u, b) => {
    const name = u.match(/^\/api\/evals\/sets\/(\w+)$/)?.[1];
    if (name && m === "PUT") { puts.push(name); sets[name] = plain(b.items); }
    if (name) return { name, items: plain(sets[name]) };
    return u === "/api/evals/sets" ? Object.keys(sets).map(n => ({ name: n, items: sets[n].length, runs: 0 })) : u === "/api/insight/sources" ? { jobs: [], bases: [] } : undefined;
  }, ["evals.js"], "modelbuilder");
  const first = () => p.byId("evItems").querySelector("textarea");
  return { p, sets, puts, first, look: async () => { await p.ctx.window.Evals.render(); await settle(); }, open: async n => { p.byId("evSets").querySelectorAll(".li").find(l => l.querySelector(".nm").textContent === n).onclick(); await settle(); },
    type: v => { first().value = v; first().oninput(); } };
}
test("Test bench: changed questions stay when another page or set is opened, until they are saved", async () => {
  const b = bench(); await b.look(); await b.open("t"); assert.equal(b.first().value, "old");
  b.type("my new question"); assert.equal(b.p.byId("evUnsaved").hidden, false);
  await b.look(); assert.equal(b.first().value, "my new question");
  await b.open("u"); assert.equal(b.first().value, "other"); await b.open("t"); assert.equal(b.first().value, "my new question");
  assert.deepEqual(b.puts, []);  // nothing is saved by itself
  await b.p.byId("evSave").onclick(); await settle();
  assert.equal(b.sets.t[0].messages[0].content, "my new question");
  b.sets.t[0].messages[0].content = "changed in another window"; await b.look();
  assert.equal(b.first().value, "changed in another window");  // without changes of its own the page shows what is saved
});
test("Test bench: added and removed questions count as changes, and can be discarded", async () => {
  const b = bench(); await b.look(); await b.open("t");
  b.p.byId("evAdd").onclick(); await b.look(); assert.equal(b.p.byId("evItems").querySelectorAll(".evitem").length, 2);
  b.p.byId("evDrop").onclick(); await settle(); assert.equal(b.p.byId("evItems").querySelectorAll(".evitem").length, 1);
  assert.equal(b.first().value, "old");
});

// ---------------------------------------------------------------- lists with the keyboard
test("conversations can be opened and deleted with the keyboard", async () => {
  const p = page((m, u) => u.startsWith("/api/sessions?") ? [session("one"), session("two")] : u === "/api/sessions/two" ? session("two") : undefined);
  await p.loadSessions();
  const [one, two] = p.byId("sessions").children;
  for (const it of [one, two]) { assert.equal(it.tabIndex, 0); assert.equal(it.role, "link"); }
  assert.equal(two.querySelector(".del").attrs["aria-label"], "Delete two");
  let stopped = 0; const key = (target, k, more = {}) => p.keys.forEach(f => f({ key: k, target, preventDefault() { stopped++; }, ...more }));
  key(two, "Enter"); await settle(); assert.equal(p.S.sid, "two"); assert.equal(stopped, 1);
  p.S.sid = null;
  key(two.querySelector(".del"), "Enter"); key(two, "a"); key(two, "Enter", { ctrlKey: true }); await settle();
  assert.equal(p.S.sid, null); assert.equal(stopped, 1);  // a button inside handles its keys itself
});
// ---------------------------------------------------------------- the VS Code panel: settings of new chats
const init = (settings = {}) => ({ type: "init", url: "http://127.0.0.1:1", token: "", workspace: "C:\\w", hasFolder: true, settings: { permissionMode: "ask", fileAccess: "workspace", webAccess: false, includeEditorContext: true, ...settings } });
test("VS Code: a new chat gets the user's settings, not those of the chat that was looked at", async () => {
  const made = [];
  const p = panel((m, u, b) => m === "POST" ? (made.push([b.permission_mode, b.file_scope, b.web]), session("n" + made.length)) : u === "/api/sessions/old" ? session("old", { meta: { permission_mode: "yolo", file_scope: "machine", web: true } }) : undefined);
  const shown = () => [p.byId("mode").value, p.byId("scope").value, p.byId("web").checked];
  p.S.sid = ""; await p.message(init()); await settle();
  await p.openSession("old"); assert.deepEqual(shown(), ["yolo", "machine", true]);  // the old chat keeps its own
  await p.message({ type: "newChat" }); await settle();
  assert.deepEqual([made.at(-1), shown()], [["ask", "workspace", false], ["ask", "workspace", false]]);
  await p.byId("mode").change("plan"); await p.byId("web").change(true);  // chosen by the user: for new chats too
  await p.openSession("old"); await p.message({ type: "newChat" }); await settle();
  assert.deepEqual([made.at(-1), shown()], [["plan", "workspace", true], ["plan", "workspace", true]]);
});
test("the permission modes have the same names in Flintbox and in VS Code", () => {
  const names = s => s.options.map(o => [o.val, o.textContent]), p = panel(), pkg = JSON.parse(read("vscode/package.json")).contributes.configuration.properties;
  const app = names(page().byId("modeSel")), mode = pkg["flintbox.permissionMode"];
  assert.equal(app.length, 4); assert.deepEqual(names(p.byId("mode")), app);
  assert.deepEqual(mode.enum.map((m, i) => [m, mode.enumItemLabels?.[i]]), app);
  assert.doesNotMatch(JSON.stringify(pkg) + p.document.body.textContent + read("vscode/README.md"), /YOLO|Auto-edit/);
});
test("VS Code: a running chat that is opened again shows the diff of the open question only", () => {
  const p = panel(), ask = id => ({ type: "approval", id, tool: "edit_file", args: { path: id + ".txt", old_text: "x", new_text: "y" } });
  const diffs = () => p.told.splice(0).filter(x => x.type === "diff").map(x => x.args.path);
  p.connect(); Socket.all.at(-1).onmessage({ data: JSON.stringify({ type: "replay", events: [{ type: "turn_start" }, ask("a"), { type: "approval_done", id: "a", decision: "allow" }, ask("b"), { type: "approval_done", id: "b", decision: "deny" }, ask("c")] }) });
  assert.deepEqual(diffs(), ["c.txt"]);
  assert.equal(p.log.querySelectorAll(".approval").length, 1);
  p.handle(ask("d")); assert.deepEqual(diffs(), ["d.txt"]);  // a new question as before
});
test("VS Code: commands given while the server started are carried out", async () => {
  let made = 0;
  const p = panel((m, u) => m === "POST" ? (made++, session("new")) : u.startsWith("/api/sessions?") ? [] : u.startsWith("/api/sessions/") ? session("a") : undefined);
  await p.message({ ...init(), commands: ["newChat", "insertProblems", "history"] }); await settle();
  assert.deepEqual([made, p.S.sid, p.byId("hist").hidden], [1, "new", false]);  // one new chat, and not the earlier one
  assert.match(p.input.value, /a\.py:1:1: error/);
  const q = panel((m, u) => m === "POST" ? session("new") : u === "/api/sessions/a" ? session("a") : undefined); await q.message(init()); await settle();
  assert.equal(q.S.sid, "a");  // without a command the last chat opens as before
});
test("VS Code: a file that could not be saved is named when the message goes out", async () => {
  for (const [reply, says] of [[{ context: null, saved: ["b.txt"], unsaved: ["<a>.txt"] }, /Saved before sending: b\.txt[\s\S]*Could not be saved: <a>\.txt/], [{ error: "disk full" }, /could not be sent along: disk full/]]) {
    const p = panel(undefined, reply); p.connect(); p.input.value = "go on"; await p.submit();
    assert.match(p.log.textContent, says); assert.deepEqual(sentTo("a"), ["go on"]);
  }
  const p = panel(); p.connect(); p.input.value = "go on"; await p.submit(); assert.doesNotMatch(p.log.textContent, /could not/i);
});
test("VS Code: the question before a command names its folder", () => {
  const p = panel(), ask = args => { p.handle({ type: "approval", id: "x", tool: "run_command", args }); return p.log.querySelectorAll(".approval").at(-1).textContent; };
  assert.match(ask({ command: "Remove-Item *.docx", cwd: "C:\\Users\\me\\<Documents>" }), /folder: C:\\Users\\me\\<Documents>/);
  assert.doesNotMatch(ask({ command: "dir" }), /folder: /);
});
test("VS Code: a chat of this folder is found behind many newer ones of others", async () => {
  const all = [...Array(300).keys()].map(i => session("other" + i, { workspace: "C:\\other", updated: 9e8 - i })).concat(session("mine", { workspace: "c:\\W\\", updated: 1e8 }));
  const p = panel((m, u) => u.startsWith("/api/sessions") ? all.slice(0, +(u.match(/limit=(\d+)/)?.[1] || 200)) : undefined);  // as the server answers
  p.S.workspace = "C:\\w"; await p.message({ type: "history" }); await settle();
  assert.deepEqual(p.byId("hist").querySelectorAll(".hitem").map(e => e.dataset.id), ["mine"]);
});
test("VS Code: a long answer is drawn a few times, and to its end", async () => {
  const p = panel(); let drawn = 0; p.window.MD = { render: s => { drawn++; return `<p>${s}</p>`; } };
  p.handle({ type: "turn_start" }); p.handle({ type: "assistant_start" });
  for (let i = 0; i < 3000; i++) p.handle({ type: "text", delta: "w" + i + " " });
  assert.ok(drawn < 100, `drawn ${drawn} times`);
  for (let i = 0; i < 3000; i++) p.handle({ type: "thinking", delta: "t" + i + " " });
  p.handle({ type: "assistant_end" }); p.handle({ type: "assistant_start" }); p.handle({ type: "text", delta: "second" }); p.handle({ type: "turn_end" });
  await settle(150);
  const [a, b] = p.log.querySelectorAll(".atext"), think = p.log.querySelector(".think");
  assert.ok(drawn < 100, `drawn ${drawn} times`);
  assert.match(a.textContent, /^w0 .* w2999 $/); assert.equal(b.textContent, "second");
  assert.match(think.textContent, /t0 .* t2999 $/); assert.equal(think.hidden, false);
});
test("VS Code: the choice for thinking is kept with the chat; another one shows its own", async () => {
  const patched = [], [wait, go] = later();
  const p = panel((m, u, b) => { if (m === "PATCH") { patched.push([u.split("/").pop(), b.meta]); return {}; }
    return m === "POST" ? session("new") : u === "/api/config" ? { providers: [], active: {}, thinking: "off" } : u === "/api/sessions/b" ? wait.then(() => session("b", { meta: { thinking: "on" } })) : u === "/api/sessions/a" ? session("a") : undefined; });
  const think = p.byId("think"), app = page().byId("thinkSel").options.map(o => [o.val, o.textContent]);
  assert.deepEqual(think.options.map(o => [o.val, o.textContent]), app);
  await p.message(init()); await settle(); assert.equal(think.value, "off", "the default of Flintbox's settings");
  await think.change("on"); await settle(); assert.deepEqual([patched, think.value], [[["a", { thinking: "on" }]], "on"]);
  await p.message({ type: "newChat" }); await settle(); assert.equal(think.value, "off");
  const opening = p.openSession("b"), choosing = think.change("auto"); go(); await opening; await choosing; await settle();
  assert.deepEqual([patched.at(-1), think.value], [["b", { thinking: "auto" }], "auto"]);  // for the chat that was on its way
});
test("VS Code: the guard is Flintbox's own setting, and is switched off only after a question", async () => {
  let level = "standard", floor, yes = false; const saved = [];
  const p = panel((m, u, b) => { if (m === "PUT") { saved.push(b); level = b.security.injection_guard; return b; }
    return u === "/api/config" ? { providers: [], active: {}, theme: "x", security: { injection_guard: level, audit: true } } : u === "/api/security" ? level === "?" ? new Error("no answer") : { injection_guard: level, policy: { injection_guard: floor } } : u === "/api/sessions/a" ? session("a") : undefined; }, undefined, m => m.type === "guardOff" ? { ok: yes } : undefined);
  const guard = p.byId("guard");
  await p.message(init()); await settle();
  assert.deepEqual([guard.hidden, guard.value, guard.options.map(o => o.textContent)], [false, "standard", ["Guard: strict", "Guard: standard", "Guard: off"]]);
  await guard.change("strict"); assert.deepEqual(saved.splice(0), [{ providers: [], active: {}, theme: "x", security: { injection_guard: "strict", audit: true } }]);  // the other settings stay
  await guard.change("off"); assert.deepEqual([saved.length, guard.value], [0, "strict"]);  // the user said no
  yes = true; await guard.change("off"); assert.deepEqual([saved.length, guard.value, guard.classList.contains("off")], [1, "off", true]);
  level = "strict"; floor = "strict"; await p.message(init()); await settle();
  assert.deepEqual(guard.options.map(o => o.disabled), [false, true, true]);  // not below the organization's level
  level = "?"; await p.message(init()); await settle(); assert.equal(guard.hidden, true);  // no wrong level is shown
});
test("VS Code: the guard's levels are explained as in Flintbox", () => {
  const levels = f => [...read(f).match(/const GUARD = \[[\s\S]*?\n\s*\];/)[0].matchAll(/\["(strict|standard|off)",(?: "[^"]*",)? "([^"]+)"\]/g)].map(m => m.slice(1));
  assert.equal(levels("vscode/media/chat.js").length, 3); assert.deepEqual(levels("vscode/media/chat.js"), levels("flintbox/static/app.js"));
});

// A GGUF file added by hand: the file for seeing pictures beside it is offered, and only taken with a yes.
const EYES = { path: "D:\\m\\mmproj-BF16.gguf", size_gb: .9, needs_gb: 1.2 };
for (const yes of [true, false]) test(`the file for pictures beside a model is ${yes ? "used after a yes" : "left out after a no"}`, async () => {
  const m = { id: "e1", name: "Own", alias: "own", eyes_beside: EYES }, asked = [];
  const p = page((method, u) => u === "/api/engine/models" ? m : u === "/api/engine/models/e1" ? { ...m, eyes_beside: null } : undefined, ["hub.js"]);
  p.ctx.confirm = t => { asked.push(t); return yes; };
  const got = await p.ctx.window.Hub.add("D:\\m\\own.gguf");
  assert.equal(got.id, "e1");
  assert.match(asked[0], /mmproj-BF16\.gguf[\s\S]*1\.2 GB/);
  assert.deepEqual(sent(p), yes ? [{ mmproj: EYES.path }] : []);
});
test("nothing is asked when there is no such file", async () => {
  const p = page((method, u) => u === "/api/engine/models" ? { id: "e1", eyes_beside: null } : undefined, ["hub.js"]);
  p.ctx.confirm = () => assert.fail("asked");
  assert.equal((await p.ctx.window.Hub.add("D:\\m\\own.gguf")).id, "e1");
});
test("the settings of a model fill in the file for pictures beside it", async () => {
  const m = { id: "e1", name: "Own", alias: "own", gguf: "D:\\m\\own.gguf", port: 1, listed: false, ctx: 8192, eyes_beside: EYES };
  const p = page((method, u) => u === "/api/engine" ? { models: [m], settings: {}, found: { server: "x" }, gpus: [] } : undefined, ["connect.js", "models.js"]), c = new p.El();
  p.ctx.window.ModelSettings.draw(c); await settle();
  await c.querySelectorAll("button").find(b => b.title === "Settings and log of this model").click(); await settle();
  await c.querySelector('[data-a="eyes"]').querySelector("button").click();
  assert.equal(c.querySelector('[data-k="mmproj"]').value, EYES.path);
  await c.querySelectorAll("button").find(b => b.textContent === "Save").click(); await settle();
  assert.equal(sent(p).at(-1).mmproj, EYES.path);
});

// Under an answer from the knowledge bases: what its sources do not say.
test("an answer that got stuck is not called cut off at the token limit", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a") : undefined);
  await p.openSession("a"); await settle();
  const note = ev => { p.handle({ type: "turn_start" }); p.handle({ type: "assistant_start" }); p.handle({ type: "assistant_end", content: "Fiííí…", ...ev }); p.handle({ type: "turn_end" });
    return [...p.document.querySelectorAll(".note")].map(n => n.textContent).join(" "); };
  const stuck = note({ stuck: true, cut_off: false });
  assert.ok(stuck.includes("got stuck") && !stuck.includes("token limit"), stuck);
  assert.ok(note({ stuck: false, cut_off: true }).includes("token limit"));
  const v = panel(); v.handle({ type: "assistant_end", content: "x", stuck: true, cut_off: false });
  const said = v.told.filter(m => m.type === "toast").map(m => m.text);
  assert.ok(said.length === 1 && said[0].includes("got stuck"), said.join());
});
const DOUBTS = [{ text: "Every 5000 hours <b>", kind: "figure", what: ["5000"], where: [] }, { text: "It is 9 mm [1].", kind: "elsewhere", what: ["9"], where: [2] },
  { text: "Anybody may do it.", kind: "other", what: ["by an engineer"], where: [] }, { text: "It is green.", kind: "missing", what: [], where: [] }];
test("statements that do not fit their sources stand under the answer, live and when the conversation is opened again", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a", { messages: [{ role: "user", content: "q", _turn: 1 }, { role: "assistant", content: "Every 5000 hours", doubts: DOUBTS }] }) : undefined);
  const box = () => p.document.querySelectorAll(".doubts");
  await p.openSession("a"); await settle();
  assert.equal(box().length, 1);
  const text = box()[0].textContent;
  for (const t of ["4 statements to check", "Not found in the sources: 5000", "Every 5000 hours <b>", "Not in the cited excerpt: 9 (but in [2])", "The source says something else: by an engineer", "The sources do not say this", "It is green."]) assert.ok(text.includes(t), t);
  p.handle({ type: "turn_start" }); p.handle({ type: "assistant_start" }); p.handle({ type: "text", delta: "x" });
  p.handle({ type: "assistant_end", content: "x" }); p.handle({ type: "doubts", items: DOUBTS.slice(0, 1) });
  assert.equal(box().length, 2); assert.ok(box()[1].textContent.includes("1 statement to check"));
});
test("VS Code: what the sources do not say is told under the answer", () => {
  const p = panel();
  p.handle({ type: "doubts", items: DOUBTS });
  assert.ok(p.log.textContent.includes("5000 · 9 · by an engineer · It is green."));
});
