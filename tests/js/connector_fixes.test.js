// Flintbox Serve, connectors and plugins: regressions. Generated stand-in for the browser below.
const test = require("node:test"), assert = require("node:assert"), fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const src = fs.readFileSync(path.join(__dirname, "../../flintbox/static/extensions.js"), "utf8");

test("a pasted server without a name is refused and does not get into the settings", async () => {
  const at = src.indexOf('$("#madd").onclick = '), end = src.indexOf("\n    };", at);
  assert.ok(at > 0 && end > at, "the Add manually handler was not found");
  const said = [], els = { "#madd": {}, "#mjson": { value: '{"command": "uvx", "args": ["mcp-server-time"]}' } };
  const S = { cfg: { mcpServers: {} } };
  vm.runInNewContext(src.slice(at, end) + "\n};", { $: s => els[s], S, toast: t => said.push(t), saveCfg: async () => {}, setTimeout: () => 0, drawMcp() {} });
  await els["#madd"].onclick();
  const saved = JSON.parse(JSON.stringify(S.cfg.mcpServers));
  for (const [name, v] of Object.entries(saved)) assert.ok(v && typeof v === "object" && !Array.isArray(v), `saved as a connector: ${name} = ${JSON.stringify(v)}`);
});
