// The pages and the VS Code chat: regressions. Generated stand-in for the browser below.
// is the one of tests/js/page.test.js.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");
const Module = require("node:module");
const { EventEmitter } = require("node:events");

const ROOT = process.env.FLINTBOX_REPO || path.resolve(__dirname, "../..");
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
function page(answer, extra = []) {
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
    + "\n;globalThis.T = { S, SET, submit, openSession, renderSessions, renderRight, handle, approvalCard, attachFile, send, connectWS, setRunning, rewindTurn, loadSessions, userBubble };";
  const ctx = { ...d, console, fetch, WebSocket: Socket, FileReader: Reader, localStorage: { getItem: () => null, setItem() {} }, location: { protocol: "http:", host: "127.0.0.1:1" }, setTimeout, clearTimeout,
    confirm: () => true, matchMedia: () => ({ matches: false }), icon: () => "<svg class=\"i\"></svg>", hydrateIcons() {}, Perf: { event() {}, reset() {}, apply() {} }, unhandled: [] };
  vm.createContext(ctx);
  vm.runInContext(read("flintbox/static/md.js") + "\nglobalThis.MD = window.MD;", ctx);
  vm.runInContext(src, ctx);
  for (const f of extra) vm.runInContext(read(`flintbox/static/${f}`), ctx);
  ctx.T.S.cfg = plain(cfg);
  return { ...d, ...ctx.T, ctx, calls, thread: d.byId("thread"), input: d.byId("input") };
}
// The chat panel of the VS Code extension
function panel(answer) {
  const d = dom(), told = []; Socket.all = [];
  const src = read("vscode/media/chat.js").replace(/tell\("ready"\);\s*\}\)\(\);\s*$/, "globalThis.T = { S, submit, handle, connect, input, log, openSession };\n})();");
  let onMessage = () => {};
  const ctx = { ...d, console, setTimeout, clearTimeout, WebSocket: Socket, FileReader: Reader, fetch: async (u, o = {}) => { const r = await answer?.(o.method || "GET", u.replace("http://127.0.0.1:1", "")); return r instanceof Error ? { ok: false, statusText: r.message, json: async () => ({ detail: r.message }) } : { ok: true, json: async () => r ?? { providers: [], active: {} } }; },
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

const md = text => { const window = {}; vm.runInNewContext(read("flintbox/static/md.js"), { window, document: { addEventListener() {} } }); return window.MD.render(text); };
const only = (...ids) => (m, u) => { const id = ids.find(i => u === `/api/sessions/${i}`); return id ? session(id) : undefined; };
const later = () => { let go; const p = new Promise(r => { go = r; }); return [p, go]; };

// ---------------------------------------------------------------- the main page
// A key press in the input box never ends the agent's work; only the Stop button does.
test("enter while the agent works does not stop it", async () => {
  const p = page(only("a")); await p.openSession("a");
  p.setRunning(true); p.input.value = "and also do this";
  for (const f of p.input.on.keydown) f({ key: "Enter", shiftKey: false, isComposing: false, preventDefault() {} });
  await settle();
  assert.equal(Socket.all.flatMap(w => w.sent).filter(x => x.type === "stop").length, 0, "Enter stopped the run");
});

// Everything chosen or typed in the Context tab stays until it is saved, not only the two text areas.
test("context tab keeps every unsaved choice when the agent writes notes", async () => {
  const p = page((m, u) => u === "/api/personas" ? [{ id: "coder", name: "Coder" }] : only("a")(m, u));
  await p.openSession("a"); p.S.rtab = "context"; await p.renderRight();
  p.byId("cPersona").value = "coder"; p.byId("cKnPath").value = "C:\\project\\docs";
  p.handle({ type: "notes", notes: "n" }); await settle();
  assert.deepEqual([p.byId("cPersona").value, p.byId("cKnPath").value], ["coder", "C:\\project\\docs"]);
});

// What is typed under "Memory and llama.cpp" stays when the list of models is refreshed (a download ended, a model was started).
test("memory settings being typed stay when the models are refreshed", async () => {
  const engine = { models: [], settings: {}, found: { server: "x" }, gpus: [] };
  const p = page((m, u) => u === "/api/engine" ? engine : undefined, ["connect.js", "models.js"]), c = new p.El();
  p.ctx.window.ModelSettings.draw(c, { memory: true }); await settle();
  const field = () => c.querySelector("#mBody").querySelector("#mKeep");
  field().value = "9"; await p.ctx.window.ModelSettings.refresh(); await settle();
  assert.equal(field().value, "9");
});

// Saving one row of "Names of your own" (or any other part of a page) keeps what is typed in the others.
test("serve keeps typed networks when another part of the page is saved", async () => {
  const serve = { networks: [], tls: "off", max_queue: 50, queue_s: 300, max_parallel: 4, awake: false, cert: "", cert_key: "" };
  const p = page((m, u) => u === "/api/serve" ? { port: 7850, serve, autostart: false, commands: { boot: "", firewall: "" } } : undefined, ["serve.js"]);
  await p.ctx.window.Serve.show("network");
  p.byId("svNets").value = "192.168.10.0/24";
  await p.byId("svAwake").onchange({ target: { checked: true } }); await settle();
  assert.equal(p.byId("svNets").value, "192.168.10.0/24");
});

// An emptied number field is not saved as 0: 0 output tokens means no answer at all.
test("an emptied output limit is not saved as zero", async () => {
  const p = page(undefined, ["connect.js", "models.js"]), c = new p.El();
  Object.assign(p.S.cfg, { max_tokens: 4096, temperature: .6 });
  p.ctx.window.ModelSettings.draw(c); await settle();
  c.querySelector("#temp").value = "0.6"; c.querySelector("#maxTok").value = "";
  c.querySelector("#saveM").onclick(); await settle();
  const put = p.calls.filter(x => x.method === "PUT").at(-1);
  assert.notEqual(put?.body.max_tokens ?? 4096, 0);
});

// A file attached while another conversation is opening belongs to the one that opens.
test("a file dropped while a conversation opens is not uploaded to the old one", async () => {
  const [wait, go] = later();
  const p = page((m, u) => u === "/api/sessions/b" ? wait.then(() => session("b")) : u.startsWith("/api/upload/") ? { path: "x" } : only("a")(m, u));
  await p.openSession("a"); const opening = p.openSession("b");
  const attached = p.attachFile({ name: "secret.txt", type: "" }); await settle(); go(); await opening; await attached; await settle();
  assert.deepEqual(p.calls.filter(c => c.path.startsWith("/api/upload/")).map(c => c.path), ["/api/upload/b"]);
});

// Cells copied in Excel are text with a picture of them: the text is what the user wants to paste.
test("text that comes with a picture is pasted as text", () => {
  const p = page(); let stopped = false;
  const items = [{ kind: "string", type: "text/plain", getAsFile: () => null }, { kind: "string", type: "text/html", getAsFile: () => null }, { kind: "file", type: "image/png", getAsFile: () => ({}) }];
  const clipboardData = { items, types: ["text/plain", "text/html", "Files"], files: [{}], getData: t => t === "text/plain" ? "A1\tB1" : "" };
  for (const f of p.input.on.paste) f({ clipboardData, preventDefault: () => { stopped = true; } });
  assert.ok(!stopped || p.input.value.includes("A1"), "the text was dropped and only the picture attached");
});

// Rewinding puts the old request back, but not at the cost of a message that is being written.
test("rewinding keeps the draft in the input box", async () => {
  const p = page((m, u) => u.endsWith("/rewind") ? { restored: [] } : only("a")(m, u));
  await p.openSession("a"); p.input.value = "a long draft";
  await p.rewindTurn(1, "old request"); await settle();
  assert.match(p.input.value, /a long draft/);
});

// The search results stay while the search box has a text, also when an answer ends.
test("search results stay when an answer ends", async () => {
  const p = page((m, u) => u.startsWith("/api/sessions?") ? [session("other")] : u.startsWith("/api/search") ? [{ title: "found", snip: "x", session_id: "f" }] : only("a")(m, u));
  await p.openSession("a"); p.byId("search").value = "word"; p.byId("search").oninput({ target: p.byId("search") }); await settle(400);
  const list = () => p.byId("sessions").children.map(e => e.innerHTML).join();
  assert.match(list(), /found/);
  p.handle({ type: "turn_end" }); await settle(400);
  assert.match(list(), /found/);
});

// The output folder that Data Prep shows is the one it writes to (train._safe keeps letters with accents).
test("data prep shows the folder it really uses", async () => {
  const meta = { default: { name: "árvíz tűrő", type: "pretrain", out_dir: "", sources: { urls: [], files: [], rag: [], hf_list: [], hf_tokens: 1e6, sessions: [] }, quality: {}, chat: {} },
    types: [{ id: "pretrain", label: "x", format: "text", desc: "" }], formats: { text: "clean text" }, suits: { text: [] }, prompts: {}, collections: [], providers: [], styles: [], hf_presets: [], env: {}, default_root: "C:\\dp" };
  const p = page((m, u) => u === "/api/dataprep/meta" ? meta : u === "/api/dataprep/status" ? { dir: "C:\\dp\\árvíz-tűrő" } : undefined);
  Object.assign(p.ctx.window, { Machines: { load: async () => {}, all: () => [], byId: () => null }, Assistant: { mount: () => ({}) }, MyModels: {} });
  p.ctx.setInterval = () => 0;
  vm.runInContext(read("flintbox/static/dataprep.js"), p.ctx);
  p.S.view = "dataprep"; await p.ctx.window.DataPrep.render().catch(() => {}); await settle(700);
  assert.match(p.byId("dpOut").innerHTML, /árvíz-tűrő/);
});

// ---------------------------------------------------------------- Markdown
// Points under a numbered step do not take part in the numbering.
test("points under a numbered step do not change the numbers", () => {
  const out = md("1. Install\n   - on Windows\n   - on Linux\n2. Start it\n   - click the icon\n3. Done");
  const steps = out.replace(/<ul>.*?<\/ul>/g, "").match(/<li/g).length;
  assert.ok(steps === 3 || /<ol start="3"/.test(out), `"Done" is not number 3: ${out}`);
});
// A code block inside a list item is a code block.
test("a code block in a list item is shown as code", () => {
  const out = md("1. Install it:\n   ```bash\n   pip install x\n   ```\n2. Start it");
  assert.doesNotMatch(out, /```/);
  assert.match(out, /<code>\s*pip install x\s*<\/code>/);
});
// ```code``` on one line does not turn the rest of the answer into code.
test("code fenced on one line does not swallow the answer", () => {
  const out = md("Run this:\n```npm install```\nThen open the **page**.");
  assert.match(out, /npm install/);
  assert.match(out, /<strong>page<\/strong>/);
});
// Punctuation and bold marks after an address are not part of it.
test("what follows an address is not part of the link", () => {
  assert.match(md("See https://example.com/docs."), /href="https:\/\/example\.com\/docs"/);
  assert.match(md("Read https://example.com/a, then go on"), /href="https:\/\/example\.com\/a"/);
  assert.match(md("**Source: https://example.com/a**"), /^<p><strong>.*href="https:\/\/example\.com\/a"/);
});
// Asterisks that are no emphasis stay visible.
test("asterisks in a calculation and file patterns stay", () => {
  assert.match(md("5 * 3 * 2 = 30"), /5 \* 3 \* 2 = 30/);
  assert.match(md("Delete *.tmp and *.log files"), /\*\.tmp and \*\.log/);
});

// ---------------------------------------------------------------- VS Code
// Enter pressed twice sends once.
test("vscode enter pressed twice sends once", async () => {
  const p = panel(); p.connect(); p.input.value = "hello";
  await Promise.all([p.submit(), p.submit()]); await settle();
  assert.equal(Socket.all.flatMap(w => w.sent).filter(x => x.type === "send").length, 1);
});
// What is typed while a message is on its way (files are being saved) stays in the box.
test("vscode text typed while sending is not deleted", async () => {
  const p = panel(); p.connect(); p.input.value = "first message";
  const sending = p.submit(); p.input.value = "first message, and one more thing"; await sending; await settle();
  const sent = Socket.all.flatMap(w => w.sent).map(x => x.content || "").join();
  assert.ok((sent + p.input.value).includes("one more thing"), "neither sent nor in the input box");
});
// A message typed while an earlier chat is loading goes to that chat.
test("vscode a message does not go to the chat before", async () => {
  const [wait, go] = later();
  const p = panel((m, u) => u === "/api/sessions/b" ? wait.then(() => session("b")) : undefined);
  p.S.sid = "a"; p.connect();
  const opening = p.openSession("b"); p.input.value = "only for b";   // chosen in the history
  const sending = p.submit(); await settle(); go(); await opening; await sending; await settle();
  assert.deepEqual(plain(Socket.all.filter(w => w.url.includes("/ws/a")).flatMap(w => w.sent)), []);
});
// The agent's own notes to the model are not shown as messages of the user.
test("vscode internal messages are not shown as the users", async () => {
  const messages = [{ role: "user", content: "do it" }, { role: "assistant", content: "done" }, { role: "user", content: "[Automatic self-check FAILED — independent verifier report below. Fix every problem.]\n\nVERDICT: FAIL" }];
  const p = panel((m, u) => u === "/api/sessions/a" ? session("a", { messages, running: true }) : undefined);
  await p.openSession("a");
  assert.equal(p.log.querySelectorAll(".msg.user").length, 1);
});
// A chat that cannot be created says why.
test("vscode a refused new chat gives a message", async () => {
  const p = panel((m, u) => m === "POST" && u === "/api/sessions" ? new Error("The conversations are damaged") : undefined);
  p.S.sid = ""; p.input.value = "hello";
  let error = null; await p.submit().catch(e => { error = e; }); await settle();
  assert.ok(p.told.some(m => m.type === "toast" && /damaged/.test(m.text)), `nothing is shown (only an error in the hidden console: ${error?.message})`);
});
// The preview warns when the edit will fail, also when the text occurs more than once.
test("vscode the preview warns when the text occurs twice", async () => {
  const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "audit2-h-")), "a.txt"); fs.writeFileSync(f, "x = 1\ny = 2\nx = 1\n");
  const x = extension();
  await x.receive({ type: "diff", tool: "edit_file", args: { path: f, old_text: "x = 1", new_text: "x = 5" } });
  assert.equal(x.shown.length, 1);
});
// The README describes what "Always in this chat" really does.
test("vscode readme describes always as it is", () => {
  assert.doesNotMatch(read("vscode/README.md"), /stops asking for commands in this chat/);
});
