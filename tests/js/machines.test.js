// Rented machines: what the page says about the cost must not promise more than the machine can do.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const window = {};
vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/machines.js"), "utf8"), { window });
const M = window.Machines;
M._set({ platforms: { runpod: { stops: true }, lambda: { stops: false } } });
const pod = { platform: "runpod", stop: true, max_hours: 8, idle_minutes: 15, price_hour: 4 };

test("the most a run costs includes the idle time before the stop", () => {
  assert.equal(M.most(pod), "33.00");
  assert.match(M.limitText(pod), /after 8 h at the latest \(about 33\.00 at 4 per hour\).*stops when the work is done, or 15 minutes/);
  assert.equal(M.most({ ...pod, price_hour: 0 }), "");
});

test("no price limit is shown for a machine that goes on costing money", () => {
  for (const m of [{ ...pod, platform: "lambda" }, { ...pod, stop: false }, { ...pod, seen: { stop_method: "", gpus: [] } }]) {
    assert.match(M.limitText(m), /NOT stopped/);
    assert.doesNotMatch(M.limitText(m), /about/);
  }
});

test("the graphics memory of one card counts, not of all", () => {
  const m = { seen: { gpus: [{ name: "H200", vram_gb: 140.4 }, { name: "H200", vram_gb: 140.4 }] } };
  assert.equal(M.vram(m), 140.4);
  assert.equal(M.gpuText(m), "2 × H200 · 140 GB");
  assert.equal(M.vram({}), 0);
});
