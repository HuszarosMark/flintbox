// PolyStrata panel: the short list of recommendations and the size shown for a model.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const window = {};
vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/poly.js"), "utf8"), { window });
const { expand, sorted, filtered, chosen, wanted, speed } = window.Poly;
const fam = (family, fit, tps = 50) => ({ family, title: family, by: "x", sizes: [{ model: "Q2", ref: family + "/Q2", fit, tps }, { model: "Q4", ref: family + "/Q4", fit: "disk", tps: 9 }] });
const names = l => Array.from(l, f => f.family).join();
const more = () => expand({
  families: { q: { title: "Qwen", vision: true, vision_gb: 1, sizes: { Q2_K: { model: "Q2_K", fit: "mix", tps: 90 }, Q4_K_M: { model: "Q4_K_M", fit: "mix", tps: 40 }, Q8_0: { model: "Q8_0", fit: "disk", tps: 3 } } } },
  repos: [["ann/Big-GGUF", 900, "q", "Q4_K_M", [["a.Q2_K", "Q2_K"], ["a.Q4_K_M", "Q4_K_M"]]], ["bob/Small-abliterated-GGUF", 20, "q", "Q2_K", [["b.Q2_K", "Q2_K"]]],
    ["cy/Huge-GGUF", 5000, "q", "Q8_0", [["c.Q8_0", "Q8_0"]]]] });

test("every order has the same models with the same suggested sizes", () => {
  const list = [fam("a", "mix", 60), fam("b", "gpu", 95), fam("v", "vram", 0), ...more()];
  const set = by => Array.from(sorted(list, by), f => f.family + f.sizes[0].model).sort().join();
  assert.equal(set("speed"), set("best"));
  assert.equal(set("downloads"), set("best"));
  assert.equal(names(sorted(list, "best")), "a,b,ann/Big-GGUF,bob/Small-abliterated-GGUF,cy/Huge-GGUF,v");  // the server's order, then by downloads
  assert.equal(names(sorted(list, "speed")), "b,bob/Small-abliterated-GGUF,a,ann/Big-GGUF,cy/Huge-GGUF,v");
  assert.equal(names(sorted(list, "downloads")), "ann/Big-GGUF,bob/Small-abliterated-GGUF,a,b,cy/Huge-GGUF,v");  // what runs badly here stays last
});
test("a model of the compatible list can be installed like a search result", () => {
  const f = more()[0];
  assert.equal(f.sizes[0].model, "Q4_K_M");
  assert.equal(f.sizes[0].ref, "hf:ann/Big-GGUF:a.Q4_K_M");
  assert.deepEqual({ ...wanted(f, f.sizes[0]) }, { repo: "ann/Big-GGUF", name: "a.Q4_K_M" });
});
test("the filter takes names and sizes, and shows the size it names", () => {
  const list = [fam("a", "mix"), ...more()];
  assert.equal(names(filtered(list, "")), names(list));
  assert.equal(names(filtered(list, "abliterated")), "bob/Small-abliterated-GGUF");
  const [big, small] = filtered(list, "qwen Q2_K");
  assert.equal(chosen(big).model + chosen(small).model, "Q2_KQ2_K");
  assert.equal(chosen(big, "hf:ann/Big-GGUF:a.Q4_K_M").model, "Q4_K_M");  // the user's own choice wins
  assert.equal(names(filtered(list, "qwen nothing")), "");
  assert.equal(chosen(filtered(list, "big")[0]).model, "Q4_K_M");  // the earlier filter is forgotten
});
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

// The Models page and the New model connection window can both show the panel. Drawing asks the server first, so the
// requests tell which panel was drawn; the answer is an error, which needs no real page.
test("every open panel is drawn again when an installation starts or ends, and only then", async () => {
  let tasks = [], draws = 0;
  const w = {}, ctx = {
    window: w, $: () => null, esc: String, toast: () => {}, renderModels: () => {}, S: {}, setInterval: () => 1, clearInterval: () => {},
    api: async url => {
      if (url === "/api/tasks") return tasks;
      if (url.startsWith("/api/tasks?")) { draws++; throw new Error("stop here"); }
      return {};
    },
  };
  vm.createContext(ctx);
  for (const f of ["poly.js", "hub.js"]) vm.runInContext(fs.readFileSync(path.resolve(__dirname, "../../flintbox/static", f), "utf8"), ctx);
  const box = () => ({ isConnected: true, querySelector: () => null }), page = box(), dialog = box();
  const drawn = async f => { draws = 0; await f(); await new Promise(r => setImmediate(r)); return draws; };
  const task = status => ({ id: "t1", kind: "polystrata", title: "PolyStrata", status, result: {} });
  assert.equal(await drawn(async () => { await w.Poly.draw(page); await w.Poly.draw(dialog, null, true); }), 2);
  tasks = [task("running")];
  assert.equal(await drawn(w.Hub.watch), 2);
  assert.equal(await drawn(w.Hub.watch), 0);  // nothing changed: what the user types is not disturbed
  tasks = [task("done")];
  assert.equal(await drawn(w.Hub.watch), 2);
  dialog.isConnected = false;  // closed
  tasks = [{ ...task("running"), id: "t2" }];
  assert.equal(await drawn(w.Hub.watch), 1);
  tasks = [{ ...task("failed"), id: "t2" }];
  assert.equal(await drawn(w.Hub.watch), 1);
});
