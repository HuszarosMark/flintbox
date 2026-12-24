// A handler set as `x.onkeydown = …` that returns false cancels the key. `e => e.key === "Enter" && go()` returns false for
// every other key, so nothing can be typed into the field.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "../..");
const files = ["flintbox/static", "vscode/media"].flatMap(d => fs.readdirSync(path.join(root, d)).filter(f => f.endsWith(".js")).map(f => path.join(root, d, f)));

test("key and paste handlers have a body, so they never cancel a key by their result", () => {
  let seen = 0;
  for (const f of files) {
    for (const m of fs.readFileSync(f, "utf8").matchAll(/\.on(?:key\w+|beforeinput|paste|wheel)\s*=\s*(?:async\s*)?(?:\w+|\([^)]*\))\s*=>\s*(.)/g)) {
      seen++;
      assert.equal(m[1], "{", `${path.basename(f)}: ${m[0]}…`);
    }
  }
  assert.ok(seen >= 10);
});

test("the connector search takes every key and searches on Enter", () => {
  const src = fs.readFileSync(path.join(root, "flintbox/static/extensions.js"), "utf8");
  let went = 0;
  const handler = new Function("go", "return " + src.match(/\$\("#regQ"\)\.onkeydown = (e => \{.*?\});/)[1])(() => { went++; });
  assert.notEqual(handler({ key: "a" }), false);
  assert.equal(went, 0);
  handler({ key: "Enter" });
  assert.equal(went, 1);
});
