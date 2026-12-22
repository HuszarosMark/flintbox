// VS Code extension: activation, registered commands and the manifest.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const Module = require("node:module");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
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
