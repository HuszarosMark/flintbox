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
    insertAdjacentHTML() {} focus() {}
  }
  const body = new El("body");
  // an element of index.html that no script draws exists from the start
  const byId = id => body.all().find(e => e.id === id) || made.get(id) || null;
  const document = { documentElement: new El("html"), body, hidden: false, createElement: t => new El(t), createTextNode: t => String(t), addEventListener() {},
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
function page(answer, extra = []) {
  const d = dom(), calls = [], toasts = []; Socket.all = [];
  d.body.innerHTML = read("flintbox/static/index.html").replace(/[\s\S]*<body[^>]*>/, "").replace(/<script[\s\S]*?<\/script>|<!--[\s\S]*?-->/g, "");
  const cfg = { providers: [{ id: "p", name: "P", models: ["a", "b"] }], active: { provider: "p", model: "a" }, secrets: {}, web: { engine: "auto" }, default_workspace: "C:\\w", permission_mode: "ask", security: {} };
  const fetch = async (p, o = {}) => {
    const method = o.method || "GET", body = o.body ? JSON.parse(o.body) : undefined; calls.push({ method, path: p, body });
    let r = await answer?.(method, p, body);
    if (r === undefined) r = p === "/api/config" ? (method === "PUT" ? body : plain(cfg)) : p === "/api/security" ? {} : [];
    if (r instanceof Error) return { ok: false, statusText: "Error", text: async () => JSON.stringify({ detail: r.message }) };
    return { ok: true, json: async () => plain(r) };
  };
  const src = read("flintbox/static/app.js").split("(async function boot()")[0] + "\n;globalThis.T = { S, openSession, newSession, renderSessions, loadSessions, showEmpty, handle };";
  const ctx = { ...d, console, fetch, WebSocket: Socket, FileReader: Reader, localStorage: { getItem: () => null, setItem() {} }, location: { protocol: "http:", host: "127.0.0.1:1" }, URL, setTimeout, clearTimeout, setInterval: () => 0,
    confirm: () => true, matchMedia: () => ({ matches: false }), icon: () => "", hydrateIcons() {}, Perf: { event() {}, reset() {}, apply() {} } };
  ctx.window.Perf = ctx.Perf;
  vm.createContext(ctx);
  vm.runInContext(read("flintbox/static/md.js") + "\nglobalThis.MD = window.MD;", ctx);
  vm.runInContext(src, ctx);
  for (const f of extra) { vm.runInContext(read(`flintbox/static/${f}`), ctx); for (const k of Object.keys(ctx.window)) if (/^[A-Z]/.test(k)) ctx[k] = ctx.window[k]; }
  ctx.T.S.cfg = plain(cfg);
  return { ...d, ...ctx.T, ctx, calls, toasts };
}
// The chat panel of the VS Code extension; `slow` is waited for before the editor answers
function panel(answer) {
  const d = dom(), told = []; Socket.all = []; d.body.innerHTML = '<div id="app"></div>';
  const src = read("vscode/media/chat.js").replace(/tell\("ready"\);\s*\}\)\(\);\s*$/, "globalThis.T = { S, submit, handle, connect, input, log, openSession };\n})();");
  let onMessage = () => {};
  d.window.addEventListener = (t, f) => { if (t === "message") onMessage = f; };
  const ctx = { ...d, console, setTimeout, clearTimeout, WebSocket: Socket, FileReader: Reader,
    fetch: async (u, o = {}) => { const r = await answer?.(o.method || "GET", u.replace("http://127.0.0.1:1", "")); return r instanceof Error ? { ok: false, statusText: r.message, json: async () => ({ detail: r.message }) } : { ok: true, json: async () => r ?? { providers: [], active: {} } }; },
    acquireVsCodeApi: () => ({ getState: () => null, setState() {}, postMessage: m => { told.push(m); if (m.type === "context") setTimeout(() => onMessage({ data: { type: "reply", id: m.id, context: null, saved: [] } }), 1); } }) };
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
