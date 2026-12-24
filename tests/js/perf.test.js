// The performance bar (perf.js): live speed, cells, and that it does nothing when it is off.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const src = fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/perf.js"), "utf8");
const plain = x => JSON.parse(JSON.stringify(x));
function load(cfg = {}, APP = "core") {
  const calls = [], box = { hidden: true, innerHTML: "" }, btn = { classList: { toggle() {} } }, window = {};
  let clock = 0;
  const S = { cfg, view: "chat", running: true };
  vm.runInNewContext(src, { window, document: { hidden: false, addEventListener() {} }, esc: String, S, APP, SOLO: ["dataprep"], $: s => s === "#perf" ? box : btn,
    api: async u => { calls.push(u); return READING; }, saveCfg: async () => calls.push("save"), setTimeout: () => 1, clearTimeout() {}, performance: { now: () => clock } });
  return { P: window.Perf, calls, box, S, at: t => clock = t };
}
const GB = 2 ** 30;
const READING = { cpu: { load: 41.6, threads: 12 }, gpu: { name: "Card", used: 5.8 * GB, total: 6 * GB, load: 88, temp: 61 }, ram: { used: 8 * GB, total: 16 * GB, mts: 3200 } };

test("live speed: characters of the last seconds, turned into tokens", () => {
  const { P } = load(), marks = [];
  for (let t = 0; t <= 2000; t += 100) marks.push([t, 10]);
  assert.equal(P.live(marks, 2000, .25), 25);
  assert.equal(P.live(marks, 9000, .25), null);        // it stopped writing
  assert.equal(P.live(marks.slice(0, 2), 200, .25), null);
});

test("cells: memory, frequency, load, and a warning when the graphics memory is full", () => {
  const c = plain(load().P.cells(READING));
  assert.deepEqual(c.map(x => [x.key, x.value, x.sub]), [["gpu", "5.8 / 6.0 GB", "GPU 88% · 61 °C"], ["ram", "8.0 / 16.0 GB", "3200 MT/s"], ["cpu", "42%", "12 threads"]]);
  assert.equal(c[0].cls, "crit"); assert.equal(c[1].cls, "");
});

test("what cannot be read is left out", () => {
  assert.deepEqual(plain(load().P.cells({ cpu: { load: null }, gpu: null, ram: null })), []);
});

test("switched off, it asks for nothing", async () => {
  const { P, calls, box } = load({ perf_bar: false });
  P.apply(); await null;
  assert.equal(box.hidden, true); assert.deepEqual(calls, []);
  await P.toggle();
  assert.equal(box.hidden, false); assert.ok(calls.includes("/api/perf") && calls.includes("save"));
});

test("programs without a chat have no bar", () => assert.equal(load({}, "dataprep").P.on(), false));

test("the exact speed replaces the estimate at the end of an answer", async () => {
  const { P, box, at } = load(); P.apply(); await new Promise(r => setImmediate(r));
  P.event({ type: "assistant_start" });
  for (let t = 0; t <= 2000; t += 100) { at(t); P.event({ type: "text", delta: "0123456789" }); }
  P.apply(); assert.match(box.innerHTML, /~\d/);
  P.event({ type: "speed", tokens: 50, seconds: 2 }); P.event({ type: "assistant_end" }); P.apply();
  assert.match(box.innerHTML, />25\.0<small>/); assert.doesNotMatch(box.innerHTML, /~\d/);
});
