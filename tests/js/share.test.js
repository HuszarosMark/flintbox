// Settings › Network sharing (flintbox/static/share.js): the pure helpers.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const window = {};
vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../../flintbox/static/share.js"), "utf8"), { window });
const { state, chosen, ago } = window.Share;

test("the badge shows what is true now", () => {
  assert.equal(state({ allowed: true, enabled: true, running: true, port: 7850 }).text, "on · port 7850");
  assert.equal(state({ allowed: true, enabled: true, running: false, error: "Port 7850 is used" }).cls, "err");
  assert.equal(state({ allowed: true, enabled: false, running: false }).text, "off");
  assert.equal(state({ allowed: false }).cls, "warn");
});
test("the default choice stays “every local connection”, so later ones are shared too", () => {
  assert.equal(chosen([{ id: "a", local: true, on: true }, { id: "cloud", local: false, on: false }]), null);
  assert.deepEqual([...chosen([{ id: "a", local: true, on: false }, { id: "cloud", local: false, on: true }])], ["cloud"]);
  assert.equal(chosen([{ id: "a", local: true, on: false }]).length, 0);
});
test("times", () => { assert.equal(ago(5), "just now"); assert.equal(ago(125), "2 min ago"); assert.equal(ago(7300), "2 h ago"); });
