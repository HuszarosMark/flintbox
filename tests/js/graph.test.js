// The layout of the knowledge graph (graph.js): readable, without overlaps, always the same.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const src = fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/graph.js"), "utf8");
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const window = {};
vm.runInNewContext(src, { window, document: {}, esc, S: {}, $: () => null });
const { layout, separate, pack, labels, marked } = window.Graph;

const measure = (t, size) => t.length * size * .55;
function sample(n, groups) {
  const nodes = [], edges = [];
  for (let i = 0; i < n; i++) nodes.push({ id: "t" + i, label: "term number " + i, passages: 1 + (i * 7) % 23, group: i % groups - (i % 11 ? 0 : 1) });
  for (let i = groups; i < n; i++) edges.push({ a: "t" + i, b: "t" + (i - groups), strength: 1 }, { a: "t" + i, b: "t" + (i * 5 % n), strength: .3 });
  return { nodes, edges: edges.filter(e => e.a !== e.b) };
}
const cross = (a, b, slack = .5) => Math.abs(a.x - b.x) < (a.w + b.w) / 2 - slack && Math.abs(a.y - b.y) < (a.h + b.h) / 2 - slack;
const overlaps = list => list.reduce((s, a, i) => s + list.slice(i + 1).filter(b => cross(a, b)).length, 0);

for (const [n, g] of [[3, 1], [40, 5], [80, 8], [140, 6]]) {
  test(`${n} terms in ${g} topics: no overlaps, every term in the area of its topic`, () => {
    const { nodes, edges } = sample(n, g), areas = layout(nodes, edges, measure);
    assert.equal(overlaps(nodes), 0);
    assert.equal(overlaps(areas), 0);
    for (const a of areas) for (const x of a.mine) {
      assert.equal(x.group, a.group);
      assert.ok(Math.abs(x.x - a.x) + x.w / 2 <= a.w / 2 && Math.abs(x.y - a.y) + x.h / 2 <= a.h / 2, x.label);
    }
  });
}

test("the same graph gets the same layout", () => {
  const at = () => { const { nodes, edges } = sample(60, 5); layout(nodes, edges, measure); return nodes.map(n => [n.x, n.y]); };
  assert.deepEqual(at(), at());
});

test("a frequent term gets a bigger dot", () => {
  const { nodes, edges } = sample(40, 4); layout(nodes, edges, measure);
  const s = [...nodes].sort((a, b) => a.passages - b.passages);
  assert.ok(s[0].r < s[s.length - 1].r && s[0].size < s[s.length - 1].size);
});

test("boxes at the same place are moved apart", () => assert.equal(overlaps(separate([0, 1, 2, 3].map(() => ({ x: 0, y: 0, w: 50, h: 20 })))), 0));

test("areas are laid out for the shape of the window", () => {
  const shape = view => { const a = [0, 1, 2, 3].map(group => ({ group, w: 100, h: 100 })); pack(a, [], view); return [new Set(a.map(x => x.y)).size, overlaps(a)]; };
  assert.deepEqual(shape({ w: 2000, h: 300 }), [1, 0]);
  assert.deepEqual(shape({ w: 300, h: 2000 }), [4, 0]);
  assert.deepEqual(shape({ w: 800, h: 800 }), [2, 0]);
});

test("connected topics are neighbours", () => {
  const a = [0, 1, 2].map(group => ({ group, w: 100, h: 100 })); pack(a, [[0, 2, 5]], { w: 3000, h: 100 });
  assert.ok(Math.abs(a[0].x - a[2].x) < Math.abs(a[0].x - a[1].x));
});

test("labels: all at full size; from afar readable, not overlapping, the frequent ones first", () => {
  const { nodes, edges } = sample(140, 6); layout(nodes, edges, measure);
  assert.deepEqual([labels(nodes, 1).scale, labels(nodes, 1).shown.size], [1, 140]);
  const { scale, shown } = labels(nodes, .4);
  assert.ok(12.5 * scale * .4 >= 10.99);
  assert.ok(shown.size > 20 && shown.size < 140);
  const most = nodes.reduce((a, b) => b.passages > a.passages ? b : a);
  assert.ok(shown.has(most.id));
  const seen = nodes.filter(n => shown.has(n.id)).map(n => ({ x: n.x, y: n.y - (n.size + 7) / 2 + n.r + 2.5 + n.size * scale / 2, w: (n.w - 4) * scale, h: n.size * scale }));
  assert.equal(overlaps(seen), 0);
});

test("passages: every form is marked, HTML stays text", () => {
  assert.equal(marked("A szivattyúk és a szivattyúhoz tartozó <img src=x> tömítés", ["szivattyú"]),
    "A <mark>szivattyúk</mark> és a <mark>szivattyúhoz</mark> tartozó &lt;img src=x&gt; tömítés");
  assert.equal(marked("KX-40 & <b>C++ (x)", ["c++ (x)"]).includes("<b>"), false);
  assert.match(marked("KX-40 pump", ["KX-40", "pump"]), /<mark>KX-40<\/mark> <mark>pump<\/mark>/);
});

test("a passage is shown without the marks of its headings", () => assert.equal(marked("# Pumps\n\n## Wear\nA seal", ["seal"]), "Pumps\nWear\nA <mark>seal</mark>"));

test("a long passage starts near the first mention", () => {
  const t = marked("word ".repeat(100) + "valve " + "word ".repeat(200), ["valve"]);
  assert.ok(t.startsWith("… ") && t.endsWith(" …") && t.includes("<mark>valve</mark>") && t.length < 400);
});
