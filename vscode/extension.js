// Flintbox for VS Code: a chat panel for Flintbox's agent.
// The extension starts a headless Flintbox server from the installed Flintbox (one per VS Code window) and hosts the chat
// webview. The webview talks to the server directly (REST + WebSocket on 127.0.0.1); the extension supplies what only
// VS Code knows: the open folder, the active editor and selection, problems, native diffs for proposed edits.
const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");
const http = require("http");

const DOWNLOAD_URL = "https://github.com/HuszarosMark/flintbox/releases/latest";

let server = null;          // { url, proc }
let starting = null;        // Promise<string> while the server starts
let log;                    // OutputChannel
let view = null;            // the chat WebviewView
const proposals = new Map(); // flintbox-proposed: URIs -> proposed file content

function cfg() { return vscode.workspace.getConfiguration("flintbox"); }
// Settings that decide which program runs, which server is trusted or what Flintbox may do are read from the user's own
// settings only: a folder's .vscode/settings.json must not be able to change them (package.json also scopes them).
function userSetting(key) {
  const i = cfg().inspect(key) || {};
  return i.globalValue !== undefined ? i.globalValue : i.defaultValue;
}
const PANEL_SETTINGS = new Set(["permissionMode", "fileAccess", "webAccess", "includeEditorContext"]);
function workspaceDir() {
  const f = vscode.workspace.workspaceFolders;
  return f && f.length ? f[0].uri.fsPath : os.homedir();
}

// ---------------------------------------------------------------- server
function freePort() {
  return new Promise((res, rej) => {
    const s = net.createServer();
    s.unref();
    s.on("error", rej);
    s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => res(p)); });
  });
}

function get(url, token) {
  return new Promise((res, rej) => {
    const r = http.get(url, { timeout: 2000, headers: token ? { "X-Flintbox-Token": token } : {} }, resp => { resp.resume(); res(resp.statusCode); });
    r.on("error", rej);
    r.on("timeout", () => { r.destroy(); rej(new Error("timeout")); });
  });
}

async function waitReady(url, ms, token, given = {}) {
  const end = Date.now() + ms;
  while (Date.now() < end && !given.up) {
    try {
      const st = await get(url + "/api/config", token);
      if (st === 200) return true;
      if (st === 401) throw Object.assign(new Error("The Flintbox server refused the access token."), { code: "TOKEN" });
    } catch (e) { if (e.code === "TOKEN") throw e; /* not yet */ }
    await new Promise(r => setTimeout(r, 400));
  }
  return false;
}

// A command of the user's own runs in a shell: ending only that would leave the server behind.
function kill(proc) {
  try {
    if (proc.shell && process.platform === "win32") cp.spawn("taskkill", ["/pid", String(proc.pid), "/T", "/F"], { windowsHide: true }).on("error", () => proc.kill());
    else proc.kill();
  } catch (_) { /* gone */ }
}

function findExe() {
  const base = userSetting("installPath") || path.join(process.env.LOCALAPPDATA || "", "Programs", "Flintbox");
  for (const n of ["Flintbox.exe", "Flintbox Model Builder.exe", "Flintbox RAG.exe", "Flintbox Data Prep.exe", "Flintbox Serve.exe"]) {
    const p = path.join(base, n);
    if (fs.existsSync(p)) return p;
  }
  return null;
}

// The server's access token. A server this extension starts gets a fresh one in its environment (never on the
// command line or in the log); a running Flintbox server set in flintbox.serverUrl uses the one in its data folder.
function tokenFile() {
  const home = process.env.FLINTBOX_HOME || path.join(require("os").homedir(), ".flintbox");
  try { return fs.readFileSync(path.join(home, ".api-token"), "utf8").trim(); } catch (_) { return ""; }
}

let onServerEnd = () => {};  // the chat panel wants to know when a running server ends by itself

async function ensureServer() {
  if (server) return server.url;
  if (starting) return starting;
  starting = (async () => {
    const fixed = (userSetting("serverUrl") || "").replace(/\/+$/, "");
    if (fixed) {
      const token = tokenFile();
      if (!(await waitReady(fixed, 5000, token))) throw new Error(`No Flintbox server answers at ${fixed}`);
      server = { url: fixed, proc: null, token };
      return fixed;
    }
    const port = await freePort();
    const url = `http://127.0.0.1:${port}`;
    const token = require("crypto").randomBytes(32).toString("base64url");
    const env = { ...process.env, FLINTBOX_API_TOKEN: token };
    let proc;
    const custom = userSetting("serverCommand");
    if (custom) {
      const cmd = custom.replace(/\{port\}/g, String(port)).replace(/\{pid\}/g, String(process.pid));
      log.appendLine(`$ ${cmd}`);
      proc = cp.spawn(cmd, { shell: true, windowsHide: true, env });
      proc.shell = true;
    } else {
      const exe = findExe();
      if (!exe) {
        const e = new Error(process.platform === "win32"
          ? "Flintbox is not installed on this computer."
          : "The Flintbox app runs on Windows. On this system the extension can only use a Flintbox server set in flintbox.serverUrl.");
        e.code = "NOT_INSTALLED";
        throw e;
      }
      const args = ["--headless", "--port", String(port), "--parent-pid", String(process.pid)];
      log.appendLine(`$ "${exe}" ${args.join(" ")}`);
      proc = cp.spawn(exe, args, { windowsHide: true, cwd: path.dirname(exe), env });
    }
    let said = "";
    const hear = d => { said = (said + d).slice(-2000); log.append(d.toString()); };
    proc.stdout && proc.stdout.on("data", hear);
    proc.stderr && proc.stderr.on("data", hear);
    const ended = new Promise(r => {
      proc.once("error", e => { log.appendLine(`Flintbox server: ${e.message}`); r(`could not be started: ${e.message}`); });
      proc.once("exit", code => { if (code || !custom) r(`ended while it was starting (code ${code})`); });
    });
    proc.on("exit", code => {
      log.appendLine(`Flintbox server exited (${code})`);
      if (server && server.proc === proc) { server = null; onServerEnd(); }
    });
    const given = {}, ok = await Promise.race([waitReady(url, 60000, token, given), ended]);
    if (ok !== true) {
      given.up = true; kill(proc);
      const last = said.trim().split(/\r?\n/).slice(-3).join("\n");
      throw new Error(`The Flintbox server ${ok || "did not answer within a minute"}.${last ? `\n${last}` : ""}\nMore is in its log: Flintbox: Show the server log`);
    }
    server = { url, proc, token };
    log.appendLine(`Flintbox server ready: ${url}`);
    return url;
  })();
  try { return await starting; } finally { starting = null; }
}

// Flintbox installed somewhere else: let the user point at the folder (saved in the user settings, never the workspace)
async function pickInstallFolder() {
  const r = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false, openLabel: "Use this Flintbox folder",
    title: "The folder Flintbox is installed in (it contains Flintbox.exe)" });
  if (!r || !r.length) return false;
  const dir = r[0].fsPath;
  if (!fs.existsSync(path.join(dir, "Flintbox.exe"))) {
    vscode.window.showWarningMessage(`Flintbox: there is no Flintbox.exe in ${dir}.`);
    return false;
  }
  await cfg().update("installPath", dir, vscode.ConfigurationTarget.Global);
  return true;
}

function stopServer() {
  if (server && server.proc) kill(server.proc);
  server = null;
}

// ---------------------------------------------------------------- editor context
function editorContext() {
  const ed = vscode.window.activeTextEditor;
  if (!ed || ed.document.uri.scheme !== "file") return null;
  const d = ed.document, sel = ed.selection;
  const text = sel.isEmpty ? "" : d.getText(sel);
  return {
    file: d.uri.fsPath,
    rel: vscode.workspace.asRelativePath(d.uri, false),
    language: d.languageId,
    line: sel.active.line + 1,
    selection: text.length > 20000 ? text.slice(0, 20000) + "\n… (selection cut at 20000 characters)" : text,
    selStart: sel.start.line + 1,
    selEnd: sel.end.line + 1,
    dirty: d.isDirty,
  };
}

function problems(all) {
  const sev = ["error", "warning", "info", "hint"];
  const list = all ? vscode.languages.getDiagnostics()
    : (vscode.window.activeTextEditor ? [[vscode.window.activeTextEditor.document.uri,
      vscode.languages.getDiagnostics(vscode.window.activeTextEditor.document.uri)]] : []);
  const out = [];
  for (const [uri, diags] of list) {
    for (const g of diags) {
      if (g.severity > 1) continue; // errors and warnings
      out.push(`${vscode.workspace.asRelativePath(uri, false)}:${g.range.start.line + 1}:${g.range.start.character + 1}: ` +
        `${sev[g.severity]}: ${g.message}${g.source ? ` [${g.source}${g.code ? " " + (g.code.value || g.code) : ""}]` : ""}`);
      if (out.length >= 200) return out;
    }
  }
  return out;
}

// ---------------------------------------------------------------- proposed edits as native diffs
function resolvePath(p) {  // "~" is the user's folder, as in Flintbox
  p = p.replace(/^~(?=[\\/]|$)/, () => os.homedir());
  return path.isAbsolute(p) ? p : path.join(workspaceDir(), p);
}

// The text to replace may differ from the file in its line ends and in spaces at the end of lines.
function findText(text, old) {
  const lit = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const src = text.includes(old) ? lit(old) : old.replace(/\r\n/g, "\n").split("\n").map(l => lit(l.trimEnd())).join("[ \\t]*\\r?\\n");
  const one = new RegExp(src);
  return src && one.test(text) ? { one, all: new RegExp(src, "g") } : null;
}

// A path on another computer: only looking at it makes Windows sign in there. Not so for the opened folder, which may be on a NAS.
function elsewhere(file) {
  const rel = path.relative(workspaceDir(), file);
  return /^[\\/]{2}/.test(file) && (rel.startsWith("..") || path.isAbsolute(rel));
}

// A file's text as Flintbox reads it (fs.py, decode); odd: VS Code would show it with wrong characters.
function decode(raw) {
  raw = Buffer.from(raw);
  if (raw[0] === 0xff && raw[1] === 0xfe) return { text: new TextDecoder("utf-16le").decode(raw) };
  if (raw[0] === 0xfe && raw[1] === 0xff) return { text: new TextDecoder("utf-16be").decode(raw) };
  try { return { text: new TextDecoder("utf-8", { fatal: true }).decode(raw) }; } catch (_) { /* an older Windows file */ }
  const cp1250 = !raw.some(b => [0x81, 0x83, 0x88, 0x90, 0x98].includes(b));  // it has no such characters
  return { text: cp1250 ? new TextDecoder("windows-1250").decode(raw) : raw.toString("latin1"), odd: true };
}
// A side of a diff: the file itself, or its text where VS Code would read it wrongly
function side(file, { text, odd }) {
  if (!odd) return vscode.Uri.file(file);
  const u = vscode.Uri.from({ scheme: "flintbox-proposed", path: "/" + path.basename(file), query: "now" + Date.now() });
  proposals.set(u.toString(), text);
  return u;
}

// asked: the user clicked on "show diff"; otherwise the panel shows it by itself with the question
async function showDiff(tool, args, asked) {
  const file = resolvePath(String(args.path || ""));
  if (!asked && elsewhere(file)) return;
  const exists = fs.existsSync(file), now = exists ? decode(fs.readFileSync(file)) : { text: "" }, current = now.text;
  let proposed;
  if (tool === "write_file") proposed = String(args.content ?? "");
  else if (tool === "edit_file") {
    const o = String(args.old_text ?? ""), n = String(args.new_text ?? "");
    const found = o ? findText(current, o) : null;  // as Flintbox's edit_file finds it
    if (!found) { vscode.window.showWarningMessage("Flintbox: the text to replace was not found in the file – the edit will fail."); return; }
    const times = args.replace_all ? 1 : (current.match(found.all) || []).length;
    if (times > 1) { vscode.window.showWarningMessage(`Flintbox: the text to replace occurs ${times} times in the file – the edit will fail.`); return; }
    const eol = current.includes("\r\n") ? n.replace(/\r?\n/g, "\r\n") : n;
    proposed = current.replace(args.replace_all ? found.all : found.one, () => eol);
  } else return;
  const right = vscode.Uri.from({ scheme: "flintbox-proposed", path: "/" + path.basename(file), query: String(Date.now()) });
  proposals.set(right.toString(), proposed);
  let left;
  if (exists) left = side(file, now);
  else {
    left = vscode.Uri.from({ scheme: "flintbox-proposed", path: "/(new file)", query: "empty" + Date.now() });
    proposals.set(left.toString(), "");
  }
  await vscode.commands.executeCommand("vscode.diff", left, right,
    `Flintbox proposes: ${path.basename(file)}${exists ? "" : " (new file)"}`, { preview: true, preserveFocus: true });
}

// ---------------------------------------------------------------- keeping the editor and the disk in step
const sameFile = (a, b) => path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase();
const openDoc = file => vscode.workspace.textDocuments.find(d => d.uri.scheme === "file" && sameFile(d.uri.fsPath, file));

// Flintbox reads and writes files on disk. Unsaved editor changes are saved first, so both work on the same text.
async function saveBeforeSend() {
  const root = workspaceDir(), saved = [], unsaved = [];
  if (!cfg().get("saveBeforeSend")) return { saved, unsaved };
  for (const d of vscode.workspace.textDocuments) {
    if (d.uri.scheme !== "file" || !d.isDirty || d.isUntitled) continue;
    const rel = path.relative(root, d.uri.fsPath);
    if (rel.startsWith("..") || path.isAbsolute(rel)) continue;
    let ok = false;
    try { ok = await d.save(); } catch (e) { log.appendLine(`${rel} could not be saved: ${e.message}`); }
    (ok ? saved : unsaved).push(rel);
  }
  return { saved, unsaved };
}

// Flintbox changed a file on disk. VS Code reloads a clean editor by itself; an editor with unsaved changes keeps its own
// text, and saving it would overwrite Flintbox's change, so say so.
async function fileChanged(file) {
  const d = openDoc(file);
  if (!d || !d.isDirty) return;
  const name = path.basename(file);
  const pick = await vscode.window.showWarningMessage(
    `Flintbox changed ${name} on disk, but the editor has unsaved changes. Saving now would overwrite Flintbox's change.`,
    "Compare", "Load Flintbox's version (discard my changes)");
  if (pick === "Compare") {
    await vscode.window.showTextDocument(d);
    await vscode.commands.executeCommand("workbench.files.action.compareWithSaved");
  } else if (pick && pick.startsWith("Load")) {
    await vscode.window.showTextDocument(d);
    await vscode.commands.executeCommand("workbench.action.files.revert");
  }
}

// What a turn changed in one file: its snapshot from before the turn against the file now.
async function showChange(url, sid, turn, file) {
  const r = await fetch(`${url}/api/sessions/${encodeURIComponent(sid)}/before?turn=${turn}&path=${encodeURIComponent(file)}`,
    { headers: { "X-Flintbox-Token": (server && server.token) || "" } });
  if (!r.ok) {
    let t = r.statusText; try { t = (await r.json()).detail; } catch (_) { /* keep */ }
    // FastAPI's own "Not Found" means the route is missing: the installed Flintbox is older than this extension.
    if (r.status === 404 && t === "Not Found") t = "showing changes needs Flintbox 0.13.2 or later. Update Flintbox, then run 'Flintbox: Restart the Flintbox server'.";
    throw new Error(t);
  }
  const before = await r.json();
  const left = vscode.Uri.from({ scheme: "flintbox-proposed", path: "/" + path.basename(file), query: "before" + Date.now() });
  proposals.set(left.toString(), before.content);
  const right = fs.existsSync(file) ? side(file, decode(fs.readFileSync(file)))
    : vscode.Uri.from({ scheme: "flintbox-proposed", path: "/(deleted)", query: "gone" + Date.now() });
  if (!fs.existsSync(file)) proposals.set(right.toString(), "");
  await vscode.commands.executeCommand("vscode.diff", left, right,
    `Flintbox's changes: ${path.basename(file)}${before.existed ? "" : " (new file)"}`, { preview: true });
}

// ---------------------------------------------------------------- the chat view
class ChatView {
  constructor(ctx) { this.ctx = ctx; this.ready = false; this.waiting = new Set(); }

  resolveWebviewView(wv) {
    view = wv;
    const media = vscode.Uri.joinPath(this.ctx.extensionUri, "media");
    wv.webview.options = { enableScripts: true, localResourceRoots: [media] };
    wv.webview.onDidReceiveMessage(m => this.onMessage(m));
    this.load();
  }

  // Sets the page (again). After a server restart the page must start over; location.reload() inside a VS Code webview
  // leaves it empty, so the extension sets the HTML anew (the nonce makes it different each time).
  load() {
    const wv = view;
    if (!wv) return;
    this.ready = false;
    const media = vscode.Uri.joinPath(this.ctx.extensionUri, "media");
    const u = f => wv.webview.asWebviewUri(vscode.Uri.joinPath(media, f));
    const nonce = [...Array(24)].map(() => Math.random().toString(36)[2]).join("");
    const csp = [`default-src 'none'`, `img-src ${wv.webview.cspSource} data: blob:`,
      `style-src ${wv.webview.cspSource} 'unsafe-inline'`, `font-src ${wv.webview.cspSource}`,
      `script-src 'nonce-${nonce}'`, `connect-src http://127.0.0.1:* ws://127.0.0.1:* http://localhost:* ws://localhost:*`].join("; ");
    wv.webview.html = `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${u("chat.css")}"></head>
<body><div id="app"></div>
<script nonce="${nonce}" src="${u("md.js")}"></script>
<script nonce="${nonce}" src="${u("chat.js")}"></script></body></html>`;
  }

  post(m) { if (view) view.webview.postMessage(m); }

  // A command of the user's. While the panel opens or the server starts it waits and comes with "init".
  async command(type) {
    await vscode.commands.executeCommand("flintbox.chat.focus");
    if (this.ready) this.post({ type }); else this.waiting.add(type);
  }

  async onMessage(m) {
    const reply = data => this.post({ type: "reply", id: m.id, ...data });
    try {
      switch (m.type) {
        case "ready": {
          const c = cfg();
          this.post({ type: "status", text: "Starting Flintbox…" });
          const url = await ensureServer();
          this.post({ type: "init", url, token: (server && server.token) || "", workspace: workspaceDir(), hasFolder: !!(vscode.workspace.workspaceFolders || []).length,
            settings: { fileAccess: userSetting("fileAccess"), permissionMode: userSetting("permissionMode"), webAccess: userSetting("webAccess"),
              includeEditorContext: c.get("includeEditorContext") }, commands: [...this.waiting] });
          this.waiting.clear(); this.ready = true;
          break;
        }
        case "context": { const done = await saveBeforeSend(); reply({ context: editorContext(), ...done }); break; }  // saved first: the context says what is on the disk
        case "changed": fileChanged(resolvePath(m.path)); break;
        case "showChange": await showChange(m.url, m.sid, m.turn, m.path); break;
        case "problems": reply({ problems: problems(!!m.all) }); break;
        case "diff": await showDiff(m.tool, m.args || {}, m.asked); break;
        case "open": {
          const doc = await vscode.workspace.openTextDocument(resolvePath(m.path));
          const ed = await vscode.window.showTextDocument(doc, { preview: true });
          if (m.line) { const p = new vscode.Position(Math.max(0, m.line - 1), 0); ed.selection = new vscode.Selection(p, p); ed.revealRange(new vscode.Range(p, p)); }
          break;
        }
        case "setting": if (PANEL_SETTINGS.has(m.key)) await cfg().update(m.key, m.value, vscode.ConfigurationTarget.Global); break;
        case "toast": (m.error ? vscode.window.showErrorMessage : vscode.window.showInformationMessage)("Flintbox: " + m.text); break;
        case "restart": stopServer(); this.load(); break;
        case "guardOff": {
          const off = "Switch it off";
          reply({ ok: await vscode.window.showWarningMessage("Switch the prompt-injection guard off?", { modal: true,
            detail: "A web page, a file or a tool's answer could then steer the agent without a question, and keys are no longer kept from being sent out. It counts for all conversations, also in the Flintbox app." }, off) === off });
          break;
        }
        case "download": await vscode.env.openExternal(vscode.Uri.parse(DOWNLOAD_URL)); break;
        case "pickInstall": if (await pickInstallFolder()) { stopServer(); this.load(); } break;
      }
    } catch (e) {
      if (m.type === "ready") this.post({ type: "fatal", text: e.message, notInstalled: e.code === "NOT_INSTALLED",
        windows: process.platform === "win32" });
      else if (m.id) reply({ error: e.message });
      else vscode.window.showErrorMessage("Flintbox: " + e.message);
    }
  }
}

function activate(ctx) {
  log = vscode.window.createOutputChannel("Flintbox");
  const chat = new ChatView(ctx);
  onServerEnd = () => chat.post({ type: "gone" });
  ctx.subscriptions.push(
    log,
    vscode.window.registerWebviewViewProvider("flintbox.chat", chat, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.workspace.registerTextDocumentContentProvider("flintbox-proposed",
      { provideTextDocumentContent: uri => proposals.get(uri.toString()) ?? "" }),
    vscode.commands.registerCommand("flintbox.newChat", () => chat.command("newChat")),
    vscode.commands.registerCommand("flintbox.history", () => chat.command("history")),
    vscode.commands.registerCommand("flintbox.askAboutSelection", () => chat.command("focusInput")),
    vscode.commands.registerCommand("flintbox.addProblems", () => chat.command("insertProblems")),
    vscode.commands.registerCommand("flintbox.restartServer", () => { stopServer(); chat.load(); }),
    vscode.commands.registerCommand("flintbox.showLog", () => log.show()),
    vscode.commands.registerCommand("flintbox.downloadApp", () => vscode.env.openExternal(vscode.Uri.parse(DOWNLOAD_URL))),
    { dispose: stopServer },
  );
}

function deactivate() { stopServer(); }

module.exports = { activate, deactivate };
