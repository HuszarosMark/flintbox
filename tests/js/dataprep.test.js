// Flintbox Data Prep page (flintbox/static/dataprep.js): the pure helpers behind the form.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = path.resolve(__dirname, "..", "..");
const window = {};
vm.runInNewContext(fs.readFileSync(path.join(ROOT, "flintbox/static/dataprep.js"), "utf8"), { window });
const DP = window.DataPrep;
// the same defaults the server sends in /api/dataprep/meta (dataprep.default_spec)
const DEFAULT = {
  name: "my-data", type: "qlora", out_dir: "",
  sources: { urls: [], files: [], rag: [], hf_list: [], hf_tokens: 20000000 },
  quality: { rules: true, dedupe: true, min_chars: 200, llm: "web" },
  chat: { pairs: 3, style: "balanced", system: "", eval_share: 0.05, max_pieces: 0 },
};
DP._setMeta({ default: DEFAULT, types: [{ id: "qlora", format: "chat" }] });

test("an old setup gets the default model choice, a saved one keeps its own", () => {
  const plain = JSON.parse(JSON.stringify(DP.normSpec(null).model));
  assert.deepEqual(plain, { provider: "", model: "", parallel: 2, send_private: false, price_hour: 0 });
  const own = JSON.parse(JSON.stringify(DP.normSpec({ model: { provider: "gpu", parallel: 32 } }).model));
  assert.deepEqual(own, { provider: "gpu", model: "", parallel: 32, send_private: false, price_hour: 0 });
});

test("the page registers itself", () => {
  assert.equal(typeof DP.render, "function");
});

test("web sites: strings, other key names, missing scheme, duplicates", () => {
  const out = DP.normUrls(["example.com/docs", { address: "https://example.com/docs" }, { site: "b.org", depth: "1", max_pages: "20" }, 7, null]);
  assert.deepEqual(JSON.parse(JSON.stringify(out)), [
    { url: "https://example.com/docs", depth: -1, max_pages: 500 },
    { url: "https://b.org", depth: 1, max_pages: 20 },
  ]);
});

test("web sites: any value that looks like an address is found", () => {
  const out = DP.normUrls([{ whatever: "docs.python.org/3/" }]);
  assert.equal(out[0].url, "https://docs.python.org/3/");
});

test("web sites: zero or negative page limits fall back to 500, like the server", () => {
  assert.equal(DP.normUrls([{ url: "https://a.org", max_pages: 0 }])[0].max_pages, 500);
  assert.equal(DP.normUrls([{ url: "https://a.org", max_pages: -3 }])[0].max_pages, 500);
});

test("not a list gives no sites", () => {
  assert.deepEqual(JSON.parse(JSON.stringify(DP.normUrls("https://a.org"))), []);
});

test("a saved setup is completed with the defaults", () => {
  const s = DP.normSpec({ name: "old", sources: { urls: ["a.org"], hf_list: [{ name: "x/y" }, { config: "no name" }] }, chat: { pairs: 5 } });
  assert.equal(s.name, "old");
  assert.equal(s.type, "qlora");
  assert.equal(s.sources.urls[0].url, "https://a.org");
  assert.deepEqual(JSON.parse(JSON.stringify(s.sources.hf_list)), [{ name: "x/y", config: "", field: "text", weight: 1 }]);
  assert.deepEqual(JSON.parse(JSON.stringify(s.sources.files)), []);
  assert.equal(s.chat.pairs, 5);
  assert.equal(s.chat.style, "balanced");
  assert.equal(s.quality.llm, "web");
});

test("nothing saved gives the defaults, without sharing objects with them", () => {
  const s = DP.normSpec(null);
  s.sources.files.push("x");
  assert.deepEqual(JSON.parse(JSON.stringify(DP.normSpec(null).sources.files)), []);
});

test("a lost server gets a clear message, other errors stay as they are", () => {
  assert.match(DP.errText(new TypeError("Failed to fetch")), /does not answer/);
  assert.match(DP.errText(new TypeError("NetworkError when attempting to fetch resource.")), /does not answer/);
  assert.equal(DP.errText(new Error("Add a source first")), "Add a source first");
});
