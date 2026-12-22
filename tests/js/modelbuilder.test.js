// Flintbox Model Builder pages: the VRAM estimate on the Adapt page must match adapt.vram_gb on the server.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = path.resolve(__dirname, "..", "..");
const window = {};
for (const f of ["training.js", "modelbuilder.js"]) vm.runInNewContext(fs.readFileSync(path.join(ROOT, "flintbox/static", f), "utf8"), { window });

test("both pages register themselves", () => {
  assert.equal(typeof window.Train.render, "function");
  assert.equal(typeof window.Train.useBase, "function");
  assert.equal(typeof window.MBStart.render, "function");
});

// expected values computed with flintbox.adapt.vram_gb (python): [method, billions, 4-bit, sequence] -> GB
const CASES = [
  [["qlora", 4.0, null, 2048], 5.4], [["lora", 1.7, null, 2048], 5.9], [["full", 0.6, null, 1024], 5.3],
  [["dpo", 4.0, null, 2048], 7.4], [["orpo", 2.0, false, 4096], 10.2], [["continued", 8.0, null, 1024], 7.5],
  [["dora", 3.0, true, 2048], 4.6],
];
for (const [args, gb] of CASES) {
  test(`VRAM estimate ${args.join(" ")} = ${gb} GB, as on the server`, () => {
    assert.equal(window.Train.vramGb(...args), gb);
  });
}
