// PolyStrata panel: the short list of recommendations and the size shown for a model.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const window = {};
vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/poly.js"), "utf8"), { window });
const { shortList, chosen, wanted, speed } = window.Poly;
const fam = (family, fit, tps = 50) => ({ family, sizes: [{ model: "Q2", ref: family + "/Q2", fit, tps }, { model: "Q4", ref: family + "/Q4", fit: "disk", tps: 9 }] });
const names = l => Array.from(l, f => f.family).join();

test("the short list keeps the server's order and only what runs well", () => {
  assert.equal(names(shortList([fam("a", "mix"), fam("b", "gpu"), fam("c", "tight"), fam("d", "vram")])), "a,b");
  assert.equal(shortList(Array.from({ length: 9 }, (_, i) => fam("m" + i, "mix"))).length, 5);
});
test("nothing runs well: still something to choose from", () => assert.equal(names(shortList([fam("a", "disk"), fam("b", "vram")])), "a,b"));
test("the user's size, else the recommended one", () => {
  assert.equal(chosen(fam("a", "mix"), "a/Q4").model, "Q4");
  assert.equal(chosen(fam("a", "mix"), "gone").model, "Q2");
});
test("two files of the same quantization are told apart", () => {
  const f = { sizes: [{ model: "Q4_0", ref: "hf:a/b:x" }, { model: "Q4_0", ref: "hf:a/b:y" }] };
  assert.equal(chosen(f, "hf:a/b:y"), f.sizes[1]);
});
test("a size of the list is asked for by family, another one by its repository", () => {
  assert.deepEqual({ ...wanted({ family: "qwen4" }, { model: "UD-Q4_K_XL" }) }, { family: "qwen4", model: "UD-Q4_K_XL" });
  assert.deepEqual({ ...wanted({ family: "qwen4" }, { model: "UD-Q4_K_M", repo: "a/b", name: "x" }) }, { repo: "a/b", name: "x" });
});
test("speeds are marked as estimates", () => { assert.equal(speed({ tps: 93 }), "~93 tokens/s"); assert.equal(speed({ tps: 0 }), "–"); });
