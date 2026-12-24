// Flintbox Serve's pages (serve.js): the state in words, the limits of a key, the chart.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const dir = path.resolve(__dirname, "../../flintbox/static");
const window = {};
vm.runInNewContext(fs.readFileSync(path.join(dir, "serve.js"), "utf8"), { window, document: {}, esc: s => String(s).replace(/</g, "&lt;"), icon: () => "", $: () => null });
const { state, limits, bars, short, onThisPc } = window.Serve;

test("the state is what is true, not what was asked for", () => {
  const d = (x, paused = false) => state({ allowed: true, error: "", running: false, enabled: true, serve: { paused }, ...x }).text;
  assert.equal(d({ running: true }), "Serving");
  assert.equal(d({ running: true }, true), "Paused");
  assert.equal(d({}), "Starting");
  assert.equal(d({ enabled: false }), "Off");
  assert.equal(d({ error: "port in use" }), "Could not start");
  assert.equal(d({ allowed: false, running: true }), "Not allowed by your organization");
});

test("the limits of a key in one line", () => {
  const k = { models: null, rpm: 0, tokens_day: 0, priority: "normal", monitor: false };
  assert.equal(limits(k), "all models");
  assert.equal(limits({ ...k, models: ["a"], rpm: 20, tokens_day: 2e6, priority: "low", monitor: true }), "1 model · 20 requests/min · 2.0M tokens/day · low priority · may read figures");
});

test("numbers stay short", () => assert.deepEqual([0, 950, 9999, 12345, 2500000].map(short), ["0", "950", "9,999", "12k", "2.5M"]));

test("the chart fits its frame, whatever the numbers", () => {
  for (const days of [[0], [0, 0, 0], [1, 2, 3], Array.from({ length: 90 }, (_, i) => i * 123456)]) {
    const svg = bars(days.map((n, i) => ({ day: `2026-01-${i}<`, requests: n, prompt: n, completion: 0 })), 900, 190);
    assert.doesNotMatch(svg, /NaN|Infinity|<b|-\d+(\.\d+)?" height/);
    for (const [, y, h] of svg.matchAll(/class="b"[^>]* y="([\d.-]+)"[^>]* height="([\d.-]+)"/g)) assert.ok(+y >= 0 && +y + +h <= 190);
  }
});

test("every model says what runs it and whether it is offered", () => {
  const e = { name: "Twin", poly: true, listed: true, shared: true, running: false, keep: false, error: "", ctx: 4096, port: 8192, parallel: 1, size_gb: 3 };
  const rows = onThisPc({ serve: { max_parallel: 4 }, engines: [e, { ...e, poly: false, shared: false, running: true, port: 8193 }, { ...e, name: "Own", listed: false, shared: false }],
    programs: [{ name: "Ollama", shared: false, running: false, models: ["a", "b", "c", "d"] }, { name: "LM Studio", shared: true, running: null, models: [] }] });
  const text = JSON.parse(JSON.stringify(rows.map(r => [r.by, r.state.map(s => s[1]).join(", "), r.note])));
  assert.deepEqual(text, [
    ["PolyStrata", "loads on the first request", "context 4,096 · port 8192"],
    ["llama.cpp", "loaded, not offered", "context 4,096 · port 8193"],
    ["PolyStrata", "not offered", "from a training; add it to Flintbox in the Model Builder to offer it"],
    ["Ollama", "not running, not offered", "and 1 more"],
    ["LM Studio", "checking …", ""]]);
});
