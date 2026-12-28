// The main page, its Markdown and the VS Code panel, on a small stand-in for the browser.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");
const Module = require("node:module");
const { EventEmitter } = require("node:events");

const ROOT = path.resolve(__dirname, "../..");
const read = f => fs.readFileSync(path.join(ROOT, f), "utf8");
const settle = (ms = 30) => new Promise(r => setTimeout(r, ms));
const plain = x => JSON.parse(JSON.stringify(x));

// ---------------------------------------------------------------- a small stand-in for the page
function dom() {
  const ids = new Map(), docOn = {}, winOn = {};
  class El {
    constructor(tag = "div") { Object.assign(this, { tag, children: [], className: "", dataset: {}, style: {}, value: "", _html: "", _text: "", on: {}, lazy: {}, hidden: false, options: [], selectedOptions: [], isConnected: true, scrollHeight: 0, scrollTop: 0, clientHeight: 0 }); }
    get classList() {
      const get = () => new Set(this.className.split(/\s+/).filter(Boolean)), put = s => { this.className = [...s].join(" "); };
      return { contains: c => get().has(c), add: c => { const s = get(); s.add(c); put(s); }, remove: c => { const s = get(); s.delete(c); put(s); },
        toggle: (c, on) => { const s = get(); (on ?? !s.has(c)) ? s.add(c) : s.delete(c); put(s); } };
    }
    get innerHTML() { return this._html; }
    set innerHTML(h) {   // new markup: its elements with an id are new, with the value the markup gives them
      this._html = String(h); this.children = []; this._text = ""; this.lazy = {};
      for (const m of this._html.matchAll(/<(\w+)([^>]*\bid="([\w-]+)"[^>]*)>([^<]*)/g)) {
        const e = new El(m[1]); e.value = m[1] === "textarea" ? m[4] : (m[2].match(/\bvalue="([^"]*)"/) || [])[1] || ""; ids.set(m[3], e);
      }
    }
    get textContent() { return this._text + this.children.map(c => typeof c === "string" ? c : c.textContent).join(""); }
    set textContent(t) { this._text = String(t); this._html = ""; this.children = []; this.lazy = {}; }
    append(...x) { for (const c of x) { if (c instanceof El) { c.remove(); c.parent = this; } this.children.push(c); } }
    before() {} prepend(...x) { this.children.unshift(...x); }
    remove() { if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); this.parent = null; }
    get nextSibling() { const s = this.parent?.children || []; return s[s.indexOf(this) + 1] || null; }
    all() { return this.children.flatMap(c => c instanceof El ? [c, ...c.all()] : []); }
    matches(sel) {
      const m = sel.match(/^((?:\.[\w-]+)+)(?:\[data-(\w+)="([^"]*)"\])?$/); if (!m) return false;
      return m[1].slice(1).split(".").every(c => this.classList.contains(c)) && (!m[2] || this.dataset[m[2]] === m[3]);
    }
    querySelector(s) { return this.all().find(e => e.matches(s)) || (this.lazy[s] ||= new El()); }
    querySelectorAll(s) { return this.all().filter(e => e.matches(s)); }
    addEventListener(t, f) { (this.on[t] ||= []).push(f); }
    insertAdjacentHTML() {} focus() {} click() {} closest() { return null; }
  }
  const byId = id => { if (!ids.has(id)) ids.set(id, new El()); return ids.get(id); };
  const roots = () => [...ids.values()], every = () => [...new Set(roots().flatMap(e => [e, ...e.all()]))];
  const document = { documentElement: new El(), body: new El(), hidden: false, createElement: t => new El(t), createTextNode: t => String(t),
    querySelector: s => /^#[\w-]+$/.test(s) ? byId(s.slice(1)) : every().find(e => e.matches(s)) || null,
    querySelectorAll: s => every().filter(e => e.matches(s)), addEventListener: (t, f) => (docOn[t] ||= []).push(f) };
  const window = { addEventListener: (t, f) => (winOn[t] ||= []).push(f) };
  return { El, byId, document, window, fire: async (t, e = {}) => { for (const f of winOn[t] || []) await f(e); } };
}
class Socket {   // a WebSocket that opens at once; `sent` is what the page sent through it
  constructor(url) { this.url = url; this.readyState = 1; this.sent = []; Socket.all.push(this); }
  send(t) { this.sent.push(JSON.parse(t)); }
  close() { this.readyState = 3; }
  addEventListener() {}
}
class Reader { readAsDataURL() { this.result = "data:text/plain;base64,eA=="; setTimeout(() => this.onload(), 1); } }

const session = (id, extra = {}) => ({ id, title: id, workspace: "C:\\w", messages: [], changed_files: [], running: false, meta: {}, ...extra });
// The main page without its start: `answer(method, path, body)` is the server.
function page(answer) {
  const d = dom(), calls = []; Socket.all = [];
  const cfg = { providers: [{ id: "p", name: "P", models: ["a", "b"] }], active: { provider: "p", model: "a" }, secrets: { HF_TOKEN: "" }, web: { engine: "auto" }, default_workspace: "C:\\w", permission_mode: "ask", security: {} };
  const fetch = async (p, o) => {
    const method = o.method || "GET", body = o.body ? JSON.parse(o.body) : undefined; calls.push({ method, path: p, body });
    let r = await answer?.(method, p, body);
    if (r === undefined) r = p === "/api/config" ? (method === "PUT" ? body : plain(cfg)) : p === "/api/security" ? {} : [];
    if (r instanceof Error) return { ok: false, statusText: "Error", text: async () => JSON.stringify({ detail: r.message }) };
    return { ok: true, json: async () => plain(r) };
  };
  const src = read("flintbox/static/app.js").split("(async function boot()")[0]
    + "\n;globalThis.T = { S, SET, submit, openSession, renderSessions, renderRight, handle, approvalCard, attachFile, send, connectWS, setRunning };";
  const ctx = { ...d, console, fetch, WebSocket: Socket, FileReader: Reader, localStorage: { getItem: () => null, setItem() {} }, location: { protocol: "http:", host: "127.0.0.1:1" }, setTimeout, clearTimeout,
    confirm: () => true, matchMedia: () => ({ matches: false }), icon: () => "<svg class=\"i\"></svg>", hydrateIcons() {}, Perf: { event() {}, reset() {}, apply() {} }, unhandled: [] };
  vm.createContext(ctx);
  vm.runInContext(read("flintbox/static/md.js") + "\nglobalThis.MD = window.MD;", ctx);
  vm.runInContext(src, ctx);
  ctx.T.S.cfg = plain(cfg);
  return { ...d, ...ctx.T, calls, thread: d.byId("thread"), input: d.byId("input") };
}
// The chat panel of the VS Code extension
function panel() {
  const d = dom(), told = []; Socket.all = [];
  const src = read("vscode/media/chat.js").replace(/tell\("ready"\);\s*\}\)\(\);\s*$/, "globalThis.T = { S, submit, handle, connect, input, log };\n})();");
  let onMessage = () => {};
  const ctx = { ...d, console, setTimeout, clearTimeout, WebSocket: Socket, FileReader: Reader, fetch: async () => ({ ok: true, json: async () => ({ providers: [], active: {} }) }),
    acquireVsCodeApi: () => ({ getState: () => null, setState() {}, postMessage: m => { told.push(m); if (m.type === "context") setTimeout(() => onMessage({ data: { type: "reply", id: m.id, context: null, saved: [] } }), 1); } }) };
  d.window.addEventListener = (t, f) => { if (t === "message") onMessage = f; };
  vm.createContext(ctx); vm.runInContext(src, ctx);
  Object.assign(ctx.T.S, { url: "http://127.0.0.1:1", sid: "s1", cfg: { providers: [], active: {} } });
  return { ...d, ...ctx.T, told };
}
// extension.js with a stand-in for the editor and for child processes
function extension({ settings = {}, spawn, editor = {} } = {}) {
  const shown = [], cmds = [], posts = []; let provider, receive;
  const uri = p => ({ scheme: "file", fsPath: p, path: p, toString: () => p });
  const vscode = {
    workspace: { getConfiguration: () => ({ get: k => settings[k], inspect: k => ({ globalValue: settings[k] }), update: async () => {} }), registerTextDocumentContentProvider: () => ({}), textDocuments: [], asRelativePath: u => u.fsPath, ...editor.workspace },
    window: { createOutputChannel: () => ({ appendLine() {}, append() {}, show() {} }), registerWebviewViewProvider: (_, p) => { provider = p; return {}; },
      showWarningMessage: async m => { shown.push(m); }, showErrorMessage: async m => { shown.push(m); }, showInformationMessage: async () => {}, ...editor.window },
    commands: { registerCommand: () => ({}), executeCommand: async (...a) => { cmds.push(a); } }, env: {}, ConfigurationTarget: { Global: 1 },
    Uri: { parse: x => x, joinPath: (...a) => uri(a.join("/")), file: uri, from: o => ({ ...o, toString: () => `${o.scheme}:${o.path}?${o.query}` }) },
  };
  const orig = Module._load, file = path.join(ROOT, "vscode", "extension.js");
  Module._load = function (req, ...rest) { return req === "vscode" ? vscode : req === "child_process" && spawn ? { spawn } : orig.call(this, req, ...rest); };
  try { delete require.cache[require.resolve(file)]; require(file).activate({ subscriptions: { push() {} }, extensionUri: uri("ext") }); } finally { Module._load = orig; }
  provider.resolveWebviewView({ webview: { asWebviewUri: u => u, cspSource: "x", onDidReceiveMessage: f => { receive = f; }, postMessage: m => posts.push(m) } });
  return { receive: m => receive(m), shown, cmds, posts };
}

// ---------------------------------------------------------------- the main page

// ---------------------------------------------------------------- Markdown

// ---------------------------------------------------------------- VS Code

test("a key typed in the settings is saved after the window lost and got back the focus", async () => {
  const p = page(), c = new p.El();
  c.querySelectorAll = () => [{ dataset: { k: "HF_TOKEN" }, value: "typed-key" }];
  p.SET.secrets(c);
  await p.fire("focus");                     // the user copied the key from the browser and came back
  p.byId("saveSec").onclick(); await settle();
  const put = p.calls.filter(x => x.method === "PUT" && x.path === "/api/config").pop();
  assert.equal(put.body.secrets.HF_TOKEN, "typed-key");
});

test("a message goes to the conversation that is open, also while it is still loading", async () => {
  let release; const wait = new Promise(r => { release = r; });
  const p = page((m, u) => u === "/api/sessions/a" ? session("a") : u === "/api/sessions/b" ? wait.then(() => session("b")) : undefined);
  await p.openSession("a");
  const opening = p.openSession("b");        // a long conversation: its messages are still on the way
  p.input.value = "only for b"; const shown = p.S.sid;   // the conversation the page says is open
  const sending = p.submit();
  await settle(); release(); await opening; await sending; await settle();
  const wrong = Socket.all.filter(w => w.url.endsWith("/ws/a")).flatMap(w => w.sent).filter(x => x.type === "send");
  assert.deepEqual(shown === "a" ? [] : plain(wrong), [], "the message was sent to conversation a");
});

test("a message is not thrown away while the connection is down", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a") : undefined);
  await p.openSession("a");
  const ws = Socket.all.at(-1); ws.readyState = 3; ws.onclose({ code: 1006 });
  p.input.value = "a long question"; await p.submit();
  await settle(1700);                        // it connects again after 1.5 s
  const sent = Socket.all.flatMap(w => w.sent).some(x => x.content === "a long question");
  assert.ok(sent || p.input.value === "a long question", "neither sent nor still in the input box");
});

test("coming back to a conversation at work shows every step once", async () => {
  const call = { id: "c1", function: { name: "read_file", arguments: "{\"path\":\"x\"}" } };
  const p = page((m, u) => u === "/api/sessions/a" ? session("a", { running: true, messages: [{ role: "user", content: "go", _turn: 1 }, { role: "assistant", content: "I look at x", tool_calls: [call] }] }) : undefined);
  await p.openSession("a");
  Socket.all.at(-1).onmessage({ data: JSON.stringify({ type: "replay", events: [{ type: "turn_start" }, { type: "assistant_start" }, { type: "assistant_end", content: "I look at x", tool_calls: [call] },
    { type: "tool_call", id: "c1", name: "read_file", args: call.function.arguments }] }) });
  assert.equal(p.thread.querySelectorAll(".tool").length, 1);
});

test("deleting the conversation that is answering leaves a usable Send button", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? (m === "DELETE" ? { ok: true } : session("a", { running: true })) : undefined);
  await p.openSession("a");
  p.S.sessions = [{ ...session("a"), updated: 0 }]; p.renderSessions();
  await p.byId("sessions").children[0].querySelector(".del").onclick(); await settle();
  Socket.all.at(-1).onmessage({ data: JSON.stringify({ type: "turn_end" }) });
  assert.equal(p.S.sid, null);
  assert.equal(p.S.running, false);
});

test("Always is offered only where it helps: not on a risky command or a guard question", () => {
  const src = fs.readFileSync(path.join(__dirname, "../../flintbox/static/app.js"), "utf8");
  const tpl = src.match(/\$\{(ev\.guard \|\| ev\.reason \? "" : `<button class="btn" data-d="always".*?`)\}<button/)[1];
  const button = ev => new Function("ev", `return ${tpl}`)(ev);
  assert.match(button({ tool: "run_command" }), /title="Commands that stay in the folder/);
  assert.match(button({ tool: "edit_file" }), /data-d="always">Always/);
  assert.equal(button({ tool: "run_command", reason: "deletes recursively" }), "");
  assert.equal(button({ tool: "write_file", guard: true, reason: "x" }), "");
});

test("an approval is shown when the model gave the file's content as an object", () => {
  const p = page();
  let error = null;
  try { p.approvalCard({ id: "x", tool: "write_file", args: { path: "a.json", content: { a: 1 } } }); } catch (e) { error = e.message; }
  assert.equal(error, null);
  assert.equal(p.thread.querySelectorAll(".ask").length, 1);
});

test("instructions being typed stay when the agent writes its notes", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a", { meta: { instructions: "old" } }) : undefined);
  await p.openSession("a"); p.S.rtab = "context"; await p.renderRight();
  assert.equal(p.byId("cInstr").value, "old");
  p.byId("cInstr").value = "what the user is typing";
  p.handle({ type: "notes", notes: "n" }); await settle();
  assert.equal(p.byId("cInstr").value, "what the user is typing");
});

test("a file that cannot be attached gives a message", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a") : u.startsWith("/api/upload/") ? new Error("x.bin: cannot be read") : undefined);
  await p.openSession("a");
  const quiet = () => {}; process.on("unhandledRejection", quiet);
  try { await p.attachFile({ name: "x.bin", type: "" }); await settle(); } finally { process.off("unhandledRejection", quiet); }
  assert.match(p.document.body.children.map(e => e.innerHTML).join(), /cannot be read/);
});

test("a request that was just sent can be rewound", async () => {
  const p = page((m, u) => u === "/api/sessions/a" ? session("a") : undefined);
  await p.openSession("a");
  p.input.value = "change it"; await p.submit();
  p.handle({ type: "turn_start" }); p.handle({ type: "turn", turn: 3 }); p.handle({ type: "turn", turn: 3 });
  const b = p.thread.querySelectorAll(".msg-user").at(-1);
  assert.equal(b.querySelectorAll(".turnact").length, 1);
  assert.equal(b.turn, 3);
});

test("Enter pressed twice on the start page sends once, in one conversation", async () => {
  const p = page((m, u) => u === "/api/sessions" && m === "POST" ? session("n") : u === "/api/sessions/n" ? session("n") : undefined);
  p.input.value = "hello"; await Promise.all([p.submit(), p.submit()]); await settle();
  assert.equal(p.calls.filter(c => c.method === "POST" && c.path === "/api/sessions").length, 1);
  assert.equal(Socket.all.flatMap(w => w.sent).filter(x => x.type === "send").length, 1);
});

test("an answer that ended while the connection was down is loaded", async () => {
  let done = false;
  const p = page((m, u) => u === "/api/sessions/a" ? session("a", done ? { messages: [{ role: "user", content: "go", _turn: 1 }, { role: "assistant", content: "finished" }] } : { running: true }) : undefined);
  await p.openSession("a"); done = true;
  Socket.all.at(-1).onmessage({ data: JSON.stringify({ type: "idle" }) }); await settle();
  assert.equal(p.S.running, false);
  assert.equal(p.thread.querySelectorAll(".msg-ai").length, 1);
});

test("a numbered list keeps its numbers when its items are separated", () => {
  const window = {}; vm.runInNewContext(read("flintbox/static/md.js"), { window, document: { addEventListener() {} } });
  for (const text of ["1. one\n\n2. two\n\n3. three", "1. one\n```\ncode\n```\n2. two"]) {
    const out = window.MD.render(text);
    assert.ok((out.match(/<ol/g) || []).length === 1 || /<ol start="2"/.test(out), `every item is number 1: ${out}`);
  }
});

test("VS Code: a message is not thrown away while the connection is down", async () => {
  const p = panel(); p.connect();
  Socket.all.at(-1).readyState = 3;
  p.input.value = "a long question"; await p.submit();
  assert.ok(p.told.some(m => m.type === "toast"));
  assert.equal(p.input.value, "a long question");
});

test("VS Code: a failed self-check is shown as failed", () => {
  const p = panel();
  p.handle({ type: "verify_end", passed: false, report: "VERDICT: FAIL" });
  const line = p.log.children.at(-1).innerHTML;
  assert.doesNotMatch(line, /: done$/);
  assert.match(line, /fail|problem/i);
});

test("VS Code: an edit of several lines in a file with Windows line ends is shown as a diff", async () => {
  const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "audit-h-")), "a.txt");
  fs.writeFileSync(f, "one\r\ntwo\r\nthree\r\n");
  const x = extension();
  await x.receive({ type: "diff", tool: "edit_file", args: { path: f, old_text: "one\ntwo", new_text: "1\n2" } });
  assert.deepEqual(x.shown, []);
  assert.ok(x.cmds.some(c => c[0] === "vscode.diff"));
});

test("VS Code: a program that cannot be started is reported at once", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "audit-h-")); fs.writeFileSync(path.join(dir, "Flintbox.exe"), "");
  const proc = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), stderr: new EventEmitter(), kill() {} });
  const x = extension({ settings: { installPath: dir }, spawn: () => proc });
  x.receive({ type: "ready" }); await settle(300);
  assert.ok(proc.listenerCount("error") > 0, "nobody listens for the start error: it is thrown in the extension host");
  proc.emit("error", new Error("spawn EACCES")); proc.emit("exit", 1); await settle(1000);
  assert.ok(x.posts.some(m => m.type === "fatal"));
});
