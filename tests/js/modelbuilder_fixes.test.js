// Model Builder: regressions. Generated stand-in for the browser below.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = path.resolve(__dirname, "..", "..");
const settle = (ms = 15) => new Promise(r => setTimeout(r, ms));

function page(file, api) {
  const ids = new Map(), ticks = [];
  class El {
    constructor() { Object.assign(this, { children: [], className: "", dataset: {}, style: {}, value: "", _h: "", on: {}, classList: { add() {}, remove() {}, toggle() {}, contains: () => false } }); }
    get innerHTML() { return this._h; }
    set innerHTML(h) { this._h = String(h); this.children = []; for (const m of this._h.matchAll(/\bid="([\w-]+)"/g)) ids.set(m[1], new El()); }
    get textContent() { return this._h; } set textContent(t) { this._h = String(t); }
    append(...x) { this.children.push(...x); }
    addEventListener(t, f) { this.on[t] = f; }
    querySelector() { return new El(); } querySelectorAll() { return []; }
    setAttribute() {} insertAdjacentHTML() {} scrollIntoView() {} remove() {}
  }
  // only what is in the markup now (or a page root) is found, like in a browser
  const roots = new Set(["insRoot", "trainRoot", "bldRoot", "evalRoot"]);
  const $ = s => { const id = s.slice(1); if (!ids.has(id) && roots.has(id)) ids.set(id, new El()); return ids.get(id) || null; };
  const S = { view: "", cfg: { providers: [], active: { model: "m" } } }, toasts = [];
  const window = { addEventListener() {}, Machines: { load: async () => {}, all: () => [], byId: () => null }, Assistant: { mount: () => ({}) } };
  const box = {
    window, $, S, api, console, setTimeout, clearTimeout, URLSearchParams, setInterval: f => { ticks.push(f); return ticks.length; },
    esc: x => String(x ?? ""), icon: () => "", ago: () => "now", toast: t => toasts.push(t), hasView: () => true, showView: () => {}, hydrateIcons: () => {}, launchApp: () => {},
    el: (t, c, h) => { const e = new El(); e.className = c || ""; e.innerHTML = h ?? ""; return e; }, modal: () => ({ body: new El(), close() {} }),
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, document: { querySelectorAll: () => [], body: new El(), createElement: () => new El() }, confirm: () => true,
  };
  vm.runInNewContext(fs.readFileSync(path.join(ROOT, "flintbox/static", file), "utf8"), box);
  return { window, $, S, ticks, toasts, tick: () => Promise.all(ticks.map(f => f())), html: id => $("#" + id)?.innerHTML ?? "" };
}

const report = name => ({ arch: { name, architecture: "llama", context: 4096, layers: 0 }, totals: { params: 1, core_params: 1, bytes: 1, bpw: 16 }, source: { kind: "hf", ref: name }, format: "gguf",
  components: [], globals: [], layers: [], quant: [], kv: null, alt_quants: [] });

test("Insight shows the model asked for last, not the one whose answer came last", async () => {
  const p = page("insight.js", async url => {
    if (!url.startsWith("/api/insight/analyze")) return null;
    const src = decodeURIComponent(url.split("src=")[1]);
    await settle(src === "org/slow" ? 60 : 5);
    return report(src);
  });
  const a = p.window.Insight.open("org/slow");
  await settle(5);
  const b = p.window.Insight.open("org/quick");
  await b;
  assert.match(p.html("insBody"), /org\/quick/);
  await a.catch(() => {});
  assert.equal(p.$("#insSrc").value, "org/quick");
  assert.doesNotMatch(p.html("insBody"), /org\/slow/, "the page shows org/slow while org/quick is in the field");
});

const META = { methods: [{ id: "qlora", label: "QLoRA", data: "chat", adapter: true, desc: "" }], defaults: { qlora: { method: "qlora", name: "x" } }, data_type: { qlora: "chat" }, families: {}, licenses: [], gpu: {}, datasets: [], output_root: "" };
const job = (id, more = {}) => ({ id, kind: "train", status: "running", started: 1, ended: null, cfg: { name: id, base_model: "b", method: "qlora" }, metrics: [], outputs: {}, log: "", ...more });

test("Adapt a model shows the run that was clicked, not a slower answer about another one", async () => {
  let slow = 0;
  const p = page("training.js", async url => {
    if (url === "/api/adapt/meta") return META;
    if (url === "/api/train/jobs?kind=train,install") return ["run-a", "run-b"].map(i => ({ ...job(i), name: i }));
    if (url === "/api/train/jobs/run-a") { await settle(slow); return job("run-a"); }
    if (url === "/api/train/jobs/run-b") return job("run-b");
    if (url.startsWith("/api/adapt/models") || url.startsWith("/api/dataprep")) return [];
    return {};
  });
  p.S.view = "training";
  await p.window.Train.render(); await settle();
  const row = n => p.$("#jobList").children.find(c => c.innerHTML.includes(n));
  row("run-a").onclick(); await settle();
  assert.match(p.html("tJob"), /run-a/);
  slow = 60;
  const t = p.tick(); await settle(5);  // the page's own refresh of run-a is on its way
  row("run-b").onclick(); await settle();
  assert.match(p.html("tJob"), /run-b/);
  await t; await settle(30);
  assert.match(p.html("tJob"), /<b>run-b<\/b>/, "run-b is selected, run-a is shown (its Stop button too)");
});

const builder = detail => page("builder.js", async url => {
  if (url === "/api/builder/meta") return { hardware: { detected: { name: "", vram_gb: 0, ram_gb: 8, tflops: 1 }, catalog: [] }, env: {}, archs: { llama: { label: "Llama" } }, teachers: { qwen35: [], qwen3: [] }, datasets: [], output_root: "",
    default: { name: "m", arch: "llama", start: "scratch", teacher: "", dims: {}, train: {}, data: {}, out: {} } };
  if (url === "/api/builder/jobs") return [{ id: "b1", name: "b1", status: detail.status, base_model: "", started: 1 }];
  if (url === "/api/train/jobs/b1") return detail;
  if (url.startsWith("/api/dataprep")) return [];
  return { rows: [], current: null };
});
async function shown(detail) {
  const p = builder(detail); p.S.view = "builder";
  await p.window.Builder.render(); await settle();
  p.$("#bJobList").children[0].onclick(); await settle();
  return p.html("bJob");
}
const design = { arch: "llama", start: "scratch" };

test("New model says that a build ended with an error, also when its last saved model was exported", async () => {
  const error = "The training ended with an error (see the log). This is the last model it had saved, not the finished one.";
  const h = await shown(job("b1", { kind: "build", status: "done", cfg: { name: "b1", design, gguf: "C:\\m\\b1-Q8_0.gguf", error } }));
  assert.match(h, /b1-Q8_0\.gguf/);
  assert.ok(h.includes(error), "the build is shown as 'done' without a word about the crash");
});

test("New model leads from an interrupted build to My models, where its last model can be exported", async () => {
  const h = await shown(job("b1", { kind: "build", status: "interrupted", cfg: { name: "b1", design } }));
  assert.match(h, /interrupted/);
  assert.match(h, /id="bMy"/);
});

test("Evaluation: a set without runs does not show the running test of another set", async () => {
  const run = { id: "r1", set: "set-a", status: "running", started: 1, variants: [{ id: "base", kind: "base", label: "Base" }], results: [{ item: 0, outputs: {} }], items: [{ messages: [{ role: "user", content: "question of set A" }] }], summary: {} };
  const p = page("evals.js", async url => {
    if (url === "/api/evals/sets") return ["set-a", "set-b"].map(name => ({ name, items: 1, runs: 0, source: "" }));
    if (url.startsWith("/api/evals/sets/")) return { name: url.split("/").pop(), items: [], source: "" };
    if (url.startsWith("/api/insight/sources")) return { jobs: [] };
    if (url === "/api/evals/runs?set=set-a") return [run];
    if (url === "/api/evals/runs?set=set-b") return [];
    if (url === "/api/evals/runs/r1") return JSON.parse(JSON.stringify(run));
    return {};
  });
  p.S.view = "evals";
  await p.window.Evals.render(); await settle();
  assert.match(p.html("evRun"), /set-a/);
  p.$("#evSets").children[1].onclick(); await settle();
  assert.match(p.html("evMain"), /set-b/);
  await p.tick(); await settle();
  assert.doesNotMatch(p.html("evRun"), /set-a/, "the page of set-b shows the run of set-a");
});

test("Evaluation: whether the models may think is chosen for a run, and shown with it", async () => {
  const sent = [];
  const out = { text: "Canberra.", thoughts: "Sydney is bigger.", scores: {} };
  const run = { id: "r1", set: "s", status: "done", started: 1, think: true, variants: [{ id: "base", kind: "base", label: "Base" }], results: [{ item: 0, outputs: { base: out } }], items: [{ messages: [{ role: "user", content: "q" }] }], summary: {} };
  const p = page("evals.js", async (url, o) => {
    if (o?.method === "POST") { sent.push(o.body); return run; }
    if (url === "/api/evals/sets") return [{ name: "s", items: 1, runs: 1, source: "" }];
    if (url.startsWith("/api/evals/sets/")) return { name: "s", items: [], source: "" };
    if (url.startsWith("/api/insight/sources")) return { jobs: [] };
    if (url.startsWith("/api/evals/runs?")) return [run];
    if (url === "/api/evals/runs/r1") return JSON.parse(JSON.stringify(run));
    return {};
  });
  p.S.view = "evals";
  await p.window.Evals.render(); await settle();
  assert.match(p.html("evRun"), /with thinking/);
  assert.match(p.html("erItems"), /Canberra\.[\s\S]*Thoughts[\s\S]*Sydney is bigger/);
  p.$("#evBaseModel").value = "org/base"; p.$("#evBase").checked = true; p.$("#evMax").value = "256";
  for (const on of [false, true]) { p.$("#evThink").checked = on; await p.$("#evGo").onclick(); await settle(); }
  assert.deepEqual(sent.map(b => b.think), [false, true]);
});

test("Adapt a model says why a training failed", async () => {
  const shownRun = async more => {
    const p = page("training.js", async url => {
      if (url === "/api/adapt/meta") return META;
      if (url === "/api/train/jobs?kind=train,install") return [{ ...job("run-a", more), name: "run-a" }];
      if (url === "/api/train/jobs/run-a") return job("run-a", more);
      if (url.startsWith("/api/adapt/models") || url.startsWith("/api/dataprep")) return [];
      return {};
    });
    p.S.view = "training";
    await p.window.Train.render(); await settle();
    p.$("#jobList").children[0].onclick(); await settle();
    return p.html("tJob");
  };
  const log = "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 5.52 GiB.";
  assert.match(await shownRun({ status: "failed", log }), /memory of the graphics card was full/);
  assert.match(await shownRun({ status: "failed", metrics: [{ event: "error", message: "Dataset is empty" }] }), /Dataset is empty/);
  assert.doesNotMatch(await shownRun({ status: "done", log }), /memory of the graphics card was full/);
});
