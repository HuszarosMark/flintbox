// Settings › Models: one list of everything a conversation can run on, and what each entry is called.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const dir = path.resolve(__dirname, "../../flintbox/static"), window = {};
const page = { window, URL };
for (const f of ["connect.js", "models.js"]) vm.runInNewContext(fs.readFileSync(path.join(dir, f), "utf8"), page);
const { rows, runs, planText, onCpu } = window.ModelSettings;
const conn = (kind, base_url, more = {}) => ({ id: "x", kind, name: "n", base_url, ...more });

test("a model that Flintbox runs is one entry, not a connection and a setup", () => {
  const list = rows([conn("ollama", "http://127.0.0.1:11434/v1", { id: "o" }), conn("custom", "http://127.0.0.1:8191/v1", { id: "e", engine: "a" })],
    [{ id: "a", name: "A" }, { id: "b", name: "B", kind: "polystrata" }]);
  assert.deepEqual([...list].map(r => [r.p?.id ?? null, r.m?.id ?? null]), [["o", null], ["e", "a"], [null, "b"]]);
});
test("before the setups have arrived, and when one is gone, the connection is still shown", () => {
  const p = conn("custom", "http://127.0.0.1:8191/v1", { engine: "a", name: "PolyStrata · Big" });
  for (const models of [undefined, []]) {
    const [r] = rows([p], models);
    assert.equal(r.m, null); assert.deepEqual([...runs(r)], ["PolyStrata"]);
  }
});
test("PolyStrata models are not called llama.cpp", () => {
  assert.deepEqual([...runs({ p: null, m: { kind: "polystrata" } })], ["PolyStrata"]);
  assert.deepEqual([...runs({ p: null, m: {} })], ["llama.cpp"]);
});
test("a connection says what it is and where, when that is not this computer", () => {
  const says = (kind, url) => [...runs({ p: conn(kind, url), m: null })].join(", ");
  assert.equal(says("ollama", "http://127.0.0.1:11434/v1"), "Ollama");
  assert.equal(says("ollama", "http://gpu-pc:11434/v1"), "Ollama, another computer");
  assert.equal(says("flintbox", "http://192.168.1.40:7850/v1"), "another computer");
  assert.equal(says("openai", "https://api.openai.com/v1"), "OpenAI, cloud");
  assert.equal(says("custom", "http://172.32.0.1/v1"), "cloud");
  assert.equal(says("custom", "http://localhost:8080/v1"), "");
  assert.equal(says("custom", "not an address"), "");
});
test("every program loads the page's scripts in an order that works", () => {
  const html = fs.readFileSync(path.join(dir, "index.html"), "utf8"), order = [...html.matchAll(/static\/(\w+)\.js/g)].map(m => m[1]);
  assert.ok(order.indexOf("app") < order.indexOf("connect") && order.includes("models") && order.includes("hub"));
});
test("the expert cache counts as used graphics memory", () => {
  const p = { mode: "moe", ncmoe: 52, ctx: 16384, kv: "f16", budget_mib: 10688, moe_cache_mib: 8845, gpu: { total_mib: 1842 }, ram: { total_mib: 22002 } };
  assert.match(planText(p), /GPU 10687 MiB of 10688 MiB usable \(8845 MiB of it/);
});
test("a model on the processor is marked only when there is a card and it runs", () => {
  const m = (running, mode, gpu_name) => ({ running, plan: { mode, gpu_name } });
  assert.equal(onCpu(m(true, "cpu", "RTX")), true);
  for (const x of [m(false, "cpu", "RTX"), m(true, "moe", "RTX"), m(true, "cpu", ""), { running: true, plan: null }]) assert.equal(onCpu(x), false);
});
