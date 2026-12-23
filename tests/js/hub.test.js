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
