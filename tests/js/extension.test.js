// VS Code extension: activation, registered commands and the manifest.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const Module = require("node:module");
const path = require("node:path");

const ROOT = process.env.FLINTBOX_REPO || path.resolve(__dirname, "..", "..");
const pkg = require(path.join(ROOT, "vscode", "package.json"));

// A small stand-in for the `vscode` module: enough for activate() to run outside the editor.
function fakeVscode({ settings = {} } = {}) {
  const calls = [], commands = new Set();
  const conf = sec => ({
    get: k => settings[`${sec}.${k}`],
    inspect: k => ({ globalValue: settings[`${sec}.${k}`], defaultValue: undefined }),
    update: async (k, v) => { settings[`${sec}.${k}`] = v; calls.push(["update", `${sec}.${k}`, v]); },
  });
  const vscode = {
    workspace: { getConfiguration: s => conf(s), registerTextDocumentContentProvider: () => ({}), textDocuments: [] },
    extensions: { getExtension: () => undefined },
    window: {
      showInformationMessage: async m => { calls.push(["info", m]); },
      createOutputChannel: () => ({ appendLine() {}, append() {}, show() {}, dispose() {} }),
      registerWebviewViewProvider: () => ({}),
    },
    commands: {
      executeCommand: async (...a) => { calls.push(["cmd", ...a]); },
      registerCommand: id => { commands.add(id); return { dispose() {} }; },
    },
    env: { openExternal: async () => true },
    ConfigurationTarget: { Global: 1 }, Uri: { parse: x => x },
  };
  return { vscode, settings, calls, commands };
}

function activate(fake) {
  const orig = Module._load;
  Module._load = function (req, ...rest) { return req === "vscode" ? fake.vscode : orig.call(this, req, ...rest); };
  const file = require.resolve(path.join(ROOT, "vscode", "extension.js"));
  delete require.cache[file];
  try {
    const ext = require(file);
    const state = {};
    const ctx = { subscriptions: { push() {} }, globalState: { get: k => state[k], update: async (k, v) => { state[k] = v; } } };
    ext.activate(ctx);
    return { ext, state };
  } finally {
    Module._load = orig;
  }
}

const settle = () => new Promise(r => setTimeout(r, 50));

test("every command in package.json is registered on activation", () => {
  const fake = fakeVscode();
  activate(fake);
  for (const c of pkg.contributes.commands) assert.ok(fake.commands.has(c.command), `${c.command} is not registered`);
});

test("manifest basics", () => {
  assert.equal(pkg.name, "flintbox");
  assert.equal(pkg.publisher, "flintbox");
  assert.equal(pkg.main.replace(/^\.\//, ""), "extension.js");
  assert.ok(!pkg.private, "a private extension cannot be published");
  assert.equal(pkg.version, require(path.join(ROOT, "vscode", "package.json")).version);
});

test("activation shows no prompt and changes no settings", async () => {
  const fake = fakeVscode({ settings: { "flintbox.permissionMode": "auto_edit" } });
  activate(fake);
  await settle();
  assert.deepEqual(fake.calls.filter(c => c[0] === "info" || c[0] === "update"), []);
  assert.deepEqual(fake.settings, { "flintbox.permissionMode": "auto_edit" });
});

// ---------------------------------------------------------------- the diff that opens by itself with the question
const fs = require("node:fs");
function extension(folder) {
  const looked = [], shown = [], fake = { ...fs, existsSync: f => { looked.push(f); return false; }, readFileSync: f => { looked.push(f); return ""; } };
  const uri = { from: o => ({ ...o, toString: () => JSON.stringify(o) }), file: f => ({ fsPath: f }), joinPath: () => "x", parse: x => x };
  let provider; const nothing = () => ({ dispose() {} });
  const vscode = { Uri: uri, ConfigurationTarget: { Global: 1 }, env: {}, languages: {},
    workspace: { getConfiguration: () => ({ get() {}, inspect: () => ({}) }), registerTextDocumentContentProvider: nothing, textDocuments: [], workspaceFolders: [{ uri: { fsPath: folder } }] },
    window: { createOutputChannel: () => ({ appendLine() {}, append() {} }), registerWebviewViewProvider: (_, x) => { provider = x; }, showErrorMessage() {}, showWarningMessage() {}, showInformationMessage() {} },
    commands: { registerCommand: nothing, executeCommand: async (...a) => { shown.push(a[0]); } } };
  const load = Module._load, file = path.join(ROOT, "vscode", "extension.js");
  Module._load = function (n, ...r) { return n === "vscode" ? vscode : n === "fs" ? fake : load.call(this, n, ...r); };
  try { delete require.cache[file]; require(file).activate({ subscriptions: [], extensionUri: "x" }); } finally { Module._load = load; delete require.cache[file]; }
  return { looked, shown, diff: (p, asked) => provider.onMessage({ type: "diff", tool: "write_file", args: { path: p, content: "x" }, asked }) };
}
test("a file on another computer is not looked at before the user asks for it", { skip: process.platform !== "win32" }, async () => {
  for (const p of ["\\\\files.invalid\\share\\a.txt", "//files.invalid/share/a.txt", "\\\\?\\UNC\\files.invalid\\share\\a.txt"]) {
    const x = extension("C:\\w");
    await x.diff(p); assert.deepEqual([x.looked, x.shown], [[], []], p);
    await x.diff(p, true); assert.equal(x.shown.length, 1);  // a click on "show diff" is the user's own decision
  }
});
test("files of this computer and of an opened folder on a NAS show their diff at once", { skip: process.platform !== "win32" }, async () => {
  for (const [folder, p] of [["C:\\w", "a.txt"], ["C:\\w", "D:\\other\\a.txt"], ["\\\\nas\\work\\project", "src\\a.txt"], ["\\\\nas\\work\\project", "\\\\nas\\work\\project\\a.txt"]]) {
    const x = extension(folder); await x.diff(p); assert.equal(x.shown.length, 1, p);
  }
  const x = extension("\\\\nas\\work\\project"); await x.diff("\\\\nas\\private\\a.txt"); assert.equal(x.looked.length, 0);
});
// ---------------------------------------------------------------- the diff shows what Flintbox will really do
const os = require("node:os");
const http = require("node:http");
function editor(folder, docs = [], save = true, answer = () => undefined) {
  const said = [], diffs = [], posts = [], nothing = () => ({ dispose() {} }); let provider, texts;
  const vscode = { Uri: { from: o => ({ ...o, toString: () => JSON.stringify(o) }), file: f => ({ fsPath: f, toString: () => f }), joinPath: () => "x", parse: x => x }, ConfigurationTarget: { Global: 1 }, env: {}, languages: {},
    workspace: { getConfiguration: () => ({ get: k => k === "saveBeforeSend" && save, inspect: () => ({}) }), registerTextDocumentContentProvider: (_, x) => { texts = x; return nothing(); }, textDocuments: docs, workspaceFolders: [{ uri: { fsPath: folder } }] },
    window: { createOutputChannel: () => ({ appendLine() {}, append() {} }), registerWebviewViewProvider: (_, x) => { provider = x; }, showErrorMessage: t => said.push(t), showWarningMessage: (t, o, ...buttons) => { said.push(t); return o?.modal ? answer(buttons) : undefined; }, showInformationMessage() {} },
    commands: { registerCommand: nothing, executeCommand: async (c, left, right, title) => { const text = u => u.fsPath ? "file " + path.basename(u.fsPath) : texts.provideTextDocumentContent(u); diffs.push([text(left), text(right), title]); } } };
  const load = Module._load, file = path.join(ROOT, "vscode", "extension.js");
  Module._load = function (n, ...r) { return n === "vscode" ? vscode : load.call(this, n, ...r); };
  try { delete require.cache[require.resolve(file)]; require(file).activate({ subscriptions: [], extensionUri: "x" }); } finally { Module._load = load; }
  provider.post = m => posts.push(m);
  return { said, diffs, posts, send: m => provider.onMessage(m), edit: (p, o, n) => provider.onMessage({ type: "diff", tool: "edit_file", args: { path: p, old_text: o, new_text: n } }) };
}
test("the diff reads files of older Windows programs as Flintbox does", async t => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "flintbox-js-")); t.after(() => fs.rmSync(d, { recursive: true }));
  const put = (n, ...b) => fs.writeFileSync(path.join(d, n), Buffer.concat(b.map(x => Buffer.from(x))));
  const u16 = Buffer.from("alma", "utf16le");
  put("old.txt", [0x6b, 0xf5, 0x72, 13, 10, 65]); put("le.txt", [0xff, 0xfe], u16); put("be.txt", [0xfe, 0xff], Buffer.from(u16).swap16());
  put("latin.txt", [0x81, 0xe9]); put("new.txt", "kőr"); put("bom.txt", [0xef, 0xbb, 0xbf], "kőr");
  const x = editor(d);
  await x.edit("old.txt", "kőr", "kör"); await x.edit("le.txt", "alma", "körte"); await x.edit("be.txt", "alma", "körte");
  await x.edit("latin.txt", "é", "e"); await x.edit("new.txt", "kőr", "kör"); await x.edit("bom.txt", "kőr", "kör");
  assert.deepEqual(x.said, []);
  assert.deepEqual(x.diffs.map(y => y.slice(0, 2)), [["kőr\r\nA", "kör\r\nA"], ["file le.txt", "körte"], ["file be.txt", "körte"], ["\x81é", "\x81e"], ["file new.txt", "kör"], ["file bom.txt", "kör"]]);
});
test("a path that begins with ~ is in the user's folder", async t => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "flintbox-js-")), home = os.homedir; t.after(() => { os.homedir = home; fs.rmSync(d, { recursive: true }); });
  os.homedir = () => path.join(d, "me"); fs.mkdirSync(path.join(d, "me")); fs.mkdirSync(path.join(d, "work"));
  fs.writeFileSync(path.join(d, "me", "notes.txt"), "old"); fs.writeFileSync(path.join(d, "work", "~x.txt"), "mine");
  const x = editor(path.join(d, "work"));
  for (const p of ["~/notes.txt", "~\\notes.txt"]) await x.edit(p, "old", "new");
  await x.edit("~x.txt", "mine", "yours");  // only a name
  assert.deepEqual([x.said, x.diffs.map(y => y[0])], [[], ["file notes.txt", "file notes.txt", "file ~x.txt"]]);
});
test("a command waits for a panel that is not ready, and comes only once", async t => {
  const cmds = new Map(), posts = [], web = http.createServer((q, r) => r.end("{}")); await new Promise(r => web.listen(0, "127.0.0.1", r)); t.after(() => web.close());
  let provider, receive; const set = { serverUrl: `http://127.0.0.1:${web.address().port}` };
  const view = { webview: { asWebviewUri: x => x, onDidReceiveMessage: f => { receive = f; }, postMessage: m => posts.push(m) } };
  const vscode = { Uri: { joinPath: () => "x", parse: x => x }, ConfigurationTarget: { Global: 1 }, env: {},
    workspace: { getConfiguration: () => ({ get: k => set[k], inspect: k => ({ globalValue: set[k] }) }), registerTextDocumentContentProvider: () => ({}), textDocuments: [] },
    window: { createOutputChannel: () => ({ appendLine() {}, append() {} }), registerWebviewViewProvider: (_, x) => { provider = x; } },
    commands: { registerCommand: (n, f) => { cmds.set(n, f); }, executeCommand: async c => { if (c === "flintbox.chat.focus" && !receive) provider.resolveWebviewView(view); } } };
  const load = Module._load, file = path.join(ROOT, "vscode", "extension.js");
  Module._load = function (n, ...r) { return n === "vscode" ? vscode : load.call(this, n, ...r); };
  try { delete require.cache[require.resolve(file)]; require(file).activate({ subscriptions: [], extensionUri: "x" }); } finally { Module._load = load; }
  await cmds.get("flintbox.newChat")(); await cmds.get("flintbox.addProblems")();  // the panel was never open
  assert.deepEqual(posts, []);
  await receive({ type: "ready" });
  assert.deepEqual(posts.at(-1).commands, ["newChat", "insertProblems"]);
  posts.length = 0; await cmds.get("flintbox.history")(); await cmds.get("flintbox.newChat")();
  assert.deepEqual(posts, [{ type: "history" }, { type: "newChat" }]);
  await cmds.get("flintbox.restartServer")(); posts.length = 0; await cmds.get("flintbox.newChat")(); assert.deepEqual(posts, []);
  await receive({ type: "ready" }); assert.deepEqual(posts.at(-1).commands, ["newChat"]);
});
test("files that cannot be saved are reported, and the others are saved all the same", async () => {
  const doc = (n, save) => ({ uri: { scheme: "file", fsPath: path.join(ROOT, n) }, isDirty: true, save });
  const docs = [doc("a.txt", async () => { throw new Error("disk full"); }), doc("b.txt", async () => false), doc("c.txt", async () => true), doc("../d.txt", async () => { throw new Error("not ours"); })];
  const x = editor(ROOT, docs); await x.send({ type: "context", id: 1 });
  assert.deepEqual(x.posts, [{ type: "reply", id: 1, context: null, saved: ["c.txt"], unsaved: ["a.txt", "b.txt"] }]);
  const off = editor(ROOT, docs, false); await off.send({ type: "context", id: 2 });
  assert.deepEqual(off.posts, [{ type: "reply", id: 2, context: null, saved: [], unsaved: [] }]);
});
test("VS Code asks before the guard is switched off", async () => {
  for (const [answer, ok] of [[b => b[0], true], [() => undefined, false]]) {  // the button, and Cancel or Escape
    const x = editor(ROOT, [], true, answer); await x.send({ type: "guardOff", id: 7 });
    assert.match(x.said[0], /guard off\?/); assert.deepEqual(x.posts, [{ type: "reply", id: 7, ok }]);
  }
});
