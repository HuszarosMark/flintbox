// Models page: which quantization the quick download takes for a given computer.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const window = {};
vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/hub.js"), "utf8"), { window });
const pick = (sizes, vram, ram) => window.Hub.pickQuant(Object.entries(sizes).map(([quant, size_gb]) => ({ quant, size_gb })),
  { gpu: vram ? { vram_gb: vram } : null, ram_gb: ram })?.quant;

const Q4B = { Q2_K: 1.7, Q4_K_M: 2.5, Q6_K: 3.3, Q8_0: 4.3, BF16: 8 };
const MOE = { "UD-Q2_K": 12, "UD-IQ3_XXS": 13, "UD-Q4_K_S": 20, "UD-Q4_K_M": 21.6, "UD-Q6_K": 29, Q8_0: 37, BF16: 70 };

test("the best one that fits the card with room for the context", () => {
  assert.equal(pick(Q4B, 6, 64), "Q8_0");
  assert.equal(pick(Q4B, 4, 64), "Q4_K_M");
});
test("larger than the card: Q4_K_M in GPU + RAM", () => assert.equal(pick(MOE, 6, 64), "UD-Q4_K_M"));
test("little memory: smaller, below Q4 only when nothing else fits", () => {
  assert.equal(pick(MOE, 6, 21), "UD-Q4_K_S");
  assert.equal(pick(MOE, 6, 16), "UD-IQ3_XXS");
});
test("nothing fits", () => assert.equal(pick(MOE, 0, 8), undefined));
test("only full precision or no files: nothing to pick", () => {
  assert.equal(pick({ BF16: 2 }, 6, 64), undefined);
  assert.equal(pick({}, 6, 64), undefined);
});
test("only Q8: taken when it fits in GPU + RAM", () => assert.equal(pick({ Q8_0: 30 }, 6, 64), "Q8_0"));

// real sizes: a 9B with an uncompressed output layer, and usual files
const over = window.Hub.oversized;
test("files with an uncompressed output layer are recognised", () => {
  for (const [q, gb] of [["Q4_K_M", 6.83], ["Q4_K_S", 6.55], ["IQ4_XS", 6.4]]) assert.equal(over(q, gb, 9), true, q);
  for (const [q, gb] of [["Q4_K_M", 5.68], ["UD-Q4_K_XL", 5.97], ["Q6_K", 7.46], ["Q8_0", 9.53], ["BF16", 17.9]]) assert.equal(over(q, gb, 9), false, q);
  assert.equal(over("Q4_K_M", 2.5, 4), false);
  assert.equal(over("Q8_0", 0.8, 0.6), false);
  assert.equal(over("Q4_K_M", 9, null), false);
});
test("quick download takes the file of the usual size when there is one", () => {
  const variants = [{ name: "a.gguf", files: ["max"], size_gb: 6.83 }, { name: "ab.gguf", files: ["plain"], size_gb: 5.6 }];
  const q = window.Hub.pickQuant([{ quant: "Q4_K_M", size_gb: 6.83, files: ["max"], variants }], { gpu: { vram_gb: 6 }, ram_gb: 64 }, 9);
  assert.equal(q.files[0], "plain"); assert.equal(q.size_gb, 5.6);
});
test("a model that should see pictures leaves room for the file it sees with", () => {
  const quants = Object.entries(Q4B).map(([quant, size_gb]) => ({ quant, size_gb, eyes: { path: "mmproj-F16.gguf", size_gb: 0.67 } }));
  const sys = { gpu: { vram_gb: 6 }, ram_gb: 64 };
  assert.equal(window.Hub.pickQuant(quants, sys).quant, "Q8_0");
  assert.equal(window.Hub.pickQuant(quants, sys, 4, true).quant, "Q6_K");
});
