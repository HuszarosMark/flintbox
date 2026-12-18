// VS Code extension: activation, registered commands, and the one-time takeover from the old Flintbox extension.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const Module = require("node:module");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const pkg = require(path.join(ROOT, "vscode", "package.json"));

// A small stand-in for the `vscode` module: enough for activate() to run outside the editor.
function fakeVscode({ settings = {}, flintboxInstalled = false, answer = "Remove Flintbox" } = {}) {
  const calls = [], commands = new Set();
  const conf = sec => ({
    get: k => settings[`${sec}.${k}`],
    inspect: k => ({ globalValue: settings[`${sec}.${k}`], defaultValue: undefined }),
    update: async (k, v) => { settings[`${sec}.${k}`] = v; calls.push(["update", `${sec}.${k}`, v]); },
  });
  const vscode = {
    workspace: { getConfiguration: s => conf(s), registerTextDocumentContentProvider: () => ({}), textDocuments: [] },
    extensions: { getExtension: id => (id === "flintbox.flintbox" && flintboxInstalled ? {} : undefined) },
    window: {
      showInformationMessage: async (m, ...buttons) => { calls.push(["info", m]); return buttons.includes(answer) ? answer : undefined; },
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

test("old flintbox.* settings are taken over once, without overwriting flintbox.* ones", async () => {
  const fake = fakeVscode({ settings: {
    "flintbox.permissionMode": "auto_edit", "flintbox.webAccess": false, "flintbox.fileAccess": "workspace",
    "flintbox.fileAccess": "machine", "flintbox.installPath": "C:\\Users\\x\\AppData\\Local\\Programs\\Flintbox",
    "flintbox.serverUrl": "http://127.0.0.1:9000",
  } });
  const { state } = activate(fake);
  await settle();
  assert.equal(fake.settings["flintbox.permissionMode"], "auto_edit");
  assert.equal(fake.settings["flintbox.webAccess"], false);
  assert.equal(fake.settings["flintbox.serverUrl"], "http://127.0.0.1:9000");
  assert.equal(fake.settings["flintbox.fileAccess"], "machine", "the user's Flintbox setting wins");
  assert.equal(fake.settings["flintbox.installPath"], undefined, "the removed Programs\\Flintbox folder is not copied");
  assert.equal(state.migratedFromFlintbox, true);
});

test("the takeover runs only once", async () => {
  const fake = fakeVscode({ settings: { "flintbox.permissionMode": "auto_edit" } });
  const orig = Module._load;
  Module._load = function (req, ...rest) { return req === "vscode" ? fake.vscode : orig.call(this, req, ...rest); };
  const file = require.resolve(path.join(ROOT, "vscode", "extension.js"));
  delete require.cache[file];
  try {
    const ext = require(file);
    const ctx = { subscriptions: { push() {} }, globalState: { get: k => k === "migratedFromFlintbox", update: async () => {} } };
    ext.activate(ctx);
  } finally { Module._load = orig; }
  await settle();
  assert.equal(fake.settings["flintbox.permissionMode"], undefined);
});

test("offers to remove the old Flintbox extension when it is installed", async () => {
  const fake = fakeVscode({ flintboxInstalled: true });
  activate(fake);
  await settle();
  assert.ok(fake.calls.some(c => c[0] === "cmd" && c[1] === "workbench.extensions.uninstallExtension" && c[2] === "flintbox.flintbox"));
});

test("leaves Flintbox alone when the user says not now", async () => {
  const fake = fakeVscode({ flintboxInstalled: true, answer: "Not now" });
  activate(fake);
  await settle();
  assert.ok(!fake.calls.some(c => c[0] === "cmd" && c[1] === "workbench.extensions.uninstallExtension"));
});

test("no prompt when Flintbox is not installed", async () => {
  const fake = fakeVscode();
  activate(fake);
  await settle();
  assert.ok(!fake.calls.some(c => c[0] === "info"));
});
