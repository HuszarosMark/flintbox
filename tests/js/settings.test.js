// The settings pages: what is saved is what was typed.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SRC = fs.readFileSync(path.join(__dirname, "../..", "flintbox/static/app.js"), "utf8");
const between = (a, b) => { const i = SRC.indexOf(a), j = SRC.indexOf(b, i); assert.ok(i >= 0 && j > i, `not found: ${a}`); return SRC.slice(i, j); };

// the real settings code and the real "focus" listener, with a server and a page made of plain objects
function page(server) {
  const nodes = {}, listeners = {}, puts = [];
  const node = () => ({ value: "", checked: false, dataset: {}, innerHTML: "", append() {}, querySelector: node, querySelectorAll: () => [] });
  const $ = s => nodes[s] ??= node();
  const copy = x => JSON.parse(JSON.stringify(x));
  const api = async (p, o = {}) => {
    if (o.method === "PUT") { puts.push({ path: p, body: copy(o.body) }); if (p === "/api/config") server.config = copy(o.body); }
    return copy(p === "/api/config" ? server.config : server.memory);
  };
  const ctx = { $, api, S: { cfg: copy(server.config) }, el: node, esc: String, icon: () => "", toast() {}, renderModels() {}, renderGuard() {}, renderMode() {},
    GUARD: [], window: { addEventListener: (n, f) => { listeners[n] = f; } }, confirm: () => true, console };
  vm.createContext(ctx);
  vm.runInContext(between("const saveCfg =", "// ---------------- boot").replace("const SET =", "globalThis.SET ="), ctx);
  vm.runInContext(between('window.addEventListener("focus"', "(async function boot"), ctx);
  return { SET: ctx.SET, $, nodes, listeners, puts };
}
const settle = () => new Promise(r => setTimeout(r, 10));

test("a key pasted after switching to another window and back is saved", async () => {
  const server = { config: { providers: [], active: {}, secrets: { HF_TOKEN: "" }, web: { engine: "auto", searxng_url: "" } } };
  const p = page(server), box = { innerHTML: "", querySelectorAll: () => [{ dataset: { k: "HF_TOKEN" }, value: "synthetic-value" }] };
  p.SET.secrets(box);
  await p.listeners.focus();  // back from the browser where the key was copied
  p.$("#saveSec").onclick();
  await settle();
  assert.equal(server.config.secrets.HF_TOKEN, "synthetic-value");
});

test("saving SOUL.md does not put back an older memory", async () => {
  const server = { memory: { soul: "s", user: "u", memory: "old" } };
  server.config = {};
  const p = page(server);
  await p.SET.soul({ innerHTML: "" });
  p.$("#sSoul").value = "new soul"; p.$("#sUser").value = "u"; p.$("#sMem").value = "old";
  server.memory.memory = "old\nlearned meanwhile by the agent";
  await p.$("#sSave").onclick();
  const sent = p.puts.find(x => x.path === "/api/memory").body;
  assert.ok(!("memory" in sent) || sent.memory.includes("learned meanwhile"), "the agent's new memory is overwritten");
});
