// Flintbox Serve: the pages of the model server (serve.py). The server is a process of its own; this window only shows it.
window.Serve = (() => {
  const V = { d: null, usage: null, days: 7, timer: null, view: "", models: null };
  const box = v => $({ server: "#svServer", offered: "#svOffered", keys: "#svKeys", usage: "#svUsage", network: "#svNetwork" }[v]);
  const num = n => Math.round(n || 0).toLocaleString("en-US");
  const short = n => n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "k" : num(n);
  const secs = ms => ms == null ? "–" : ms < 950 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
  const date = ts => new Date(ts * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) { const t = el("textarea"); t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); }
    toast("Copied");
  }
  async function put(body) {  // settings; the page is drawn again with what is true afterwards
    try { V.d = await api("/api/serve", { method: "PUT", body }); return true; } catch (e) { toast(e.message, 8000); return false; }
  }

  // one sentence about the state, and the colour that goes with it
  function state(d) {
    if (!d.allowed) return { cls: "warn", text: "Not allowed by your organization" };
    if (d.error) return { cls: "err", text: "Could not start" };
    if (d.running && d.serve.paused) return { cls: "warn", text: "Paused" };
    if (d.running) return { cls: "ok", text: "Serving" };
    return d.enabled ? { cls: "warn", text: "Starting" } : { cls: "", text: "Off" };
  }

  // ------------------------------------------------------------------ server
  async function server() {
    const c = box("server"), d = V.d, st = state(d), url = d.urls[0] || "";
    c.innerHTML = `<div class="sv-head"><h1>${esc(d.host)}</h1><span class="badge ${st.cls}">${st.text}</span>
        ${d.enabled ? `<button class="btn" id="svPause" style="margin-left:auto">${d.serve.paused ? "Resume" : "Pause"}</button><button class="btn" id="svOff" style="margin-left:0">Stop serving</button>` : `<button class="btn pri" id="svOn" ${d.allowed ? "" : "disabled"}>Start serving</button>`}</div>
      ${d.error ? `<div class="errbox" style="margin-top:12px">${esc(d.error)}</div>` : ""}
      ${d.enabled ? "" : `<p class="lead">Other computers on your network use the models of this one through one address. They get answers from the models only: no files, chats or settings.</p>`}
      ${d.running ? `<div style="margin-top:14px">${url ? `<div class="sv-addr"><code>${esc(url)}</code><button class="btn sm" id="svCopy">Copy address</button></div>
          <div class="faint">In Flintbox on the other computer: <b>New model connection › Flintbox on another computer</b>, with this address and an access key.${d.urls.length > 1 ? ` Other addresses of this computer: ${d.urls.slice(1).map(u => `<code>${esc(u)}</code>`).join(" ")}` : ""}</div>`
        : '<div class="errbox">This computer has no address on a local network. Connect it to the network first.</div>'}</div>` : ""}
      <div class="sv-stats" id="svStats"></div>
      ${steps(d)}
      <h2>Now</h2><div id="svLive"></div>
      <h2>Models on this computer</h2><p class="faint" style="margin:-4px 0 10px">Other computers can use the ones that are offered. <a href="#" data-go="offered">Choose what is offered</a></p><div id="svEng"></div>
      <p class="faint" style="margin-top:22px">The server keeps running when this window is closed. <a href="#" id="svQuit">Quit the server</a></p>`;
    const on = async b => { if (await put(b)) server(); };
    $("#svOn")?.addEventListener("click", async e => { e.target.disabled = true; await share({ enabled: true }); });
    $("#svOff")?.addEventListener("click", () => { if (confirm(d.live.length ? `${d.live.length} request${d.live.length > 1 ? "s are" : " is"} being answered. Stop anyway?` : "Stop serving? Other computers can no longer use the models.")) share({ enabled: false }); });
    $("#svPause")?.addEventListener("click", () => on({ paused: !d.serve.paused }));
    $("#svCopy")?.addEventListener("click", () => copy(url));
    $("#svQuit").onclick = async e => {
      e.preventDefault();
      if (!confirm("Quit the server?\n\nOther computers can no longer use the models until Flintbox Serve is started again.")) return;
      try { await api("/api/serve/quit", { method: "POST" }); clearTimeout(V.timer); c.innerHTML = '<h1>The server has stopped</h1><p class="lead">Close this window. Opening Flintbox Serve again starts it.</p>'; V.view = ""; } catch (er) { toast(er.message, 7000); }
    };
    c.querySelectorAll("[data-go]").forEach(b => b.onclick = e => { e.preventDefault(); showView(b.dataset.go); });
    live();
  }
  async function share(body) {  // on/off, port and the shared key belong to Network sharing, which has the same settings
    try { await api("/api/share", { method: "PUT", body }); } catch (e) { toast(e.message, 8000); }
    await load(); show(V.view);
  }
  function steps(d) {
    const todo = [];
    if (!d.engines.length && !d.providers.some(p => p.shared)) todo.push(["hub", "Get a model", "There is nothing to serve yet. Download a model that fits this computer, or connect one that runs here already (Settings)."]);
    if (d.running && !d.keys.length) todo.push(["keys", "Make a key for each person", "Until then everybody uses the shared key, and you cannot tell them apart or take one away."]);
    if (d.running && !d.autostart) todo.push(["network", "Start with Windows", "After a restart of the computer the server is off until somebody opens Flintbox Serve."]);
    return todo.length ? `<div class="list" style="margin-bottom:22px">${todo.map(([v, t, x]) => `<div class="li"><div class="grow"><div class="nm">${t}</div><div class="faint">${x}</div></div><button class="btn sm" data-go="${v}">Open</button></div>`).join("")}</div>` : "";
  }
  function live() {  // the parts that change every moment
    const d = V.d; if (!$("#svStats")) return;
    const run = d.live.filter(x => x.state === "running").length, wait = d.live.length - run, p = V.perf || {}, GB = 2 ** 30;
    const t = V.today || {};
    $("#svStats").innerHTML = [[run, "answering", wait ? `${wait} waiting` : ""], [num(t.requests), "requests today", [t.errors && `${t.errors} failed`, t.cancelled && `${t.cancelled} cancelled`].filter(Boolean).join(", ")], [short((t.prompt || 0) + (t.completion || 0)), "tokens today", ""],
      ...(p.gpu ? [[`${(p.gpu.used / GB).toFixed(1)}<small> / ${(p.gpu.total / GB).toFixed(0)} GB</small>`, "graphics memory", p.gpu.load != null ? `${p.gpu.load}% load` : ""]] : []),
      ...(p.ram ? [[`${(p.ram.used / GB).toFixed(0)}<small> / ${(p.ram.total / GB).toFixed(0)} GB</small>`, "RAM", p.cpu?.load != null ? `CPU ${Math.round(p.cpu.load)}%` : ""]] : [])]
      .map(([v, l, x]) => `<div class="sv-stat"><b>${v}</b><span>${l}${x ? ` · ${x}` : ""}</span></div>`).join("");
    $("#svLive").innerHTML = d.live.length ? table(["Who", "Model", "State", ">Time", ">Tokens"], d.live.map(x => [`${esc(x.key)} <span class="faint">${esc(x.ip)}</span>`, `<span class="m">${esc(x.model)}</span>`, `<span class="badge ${x.state === "running" ? "ok" : "warn"}">${x.state === "running" ? "answering" : "waiting"}</span>`, `${x.seconds} s`, x.pieces ? num(x.pieces) : "–"]))
      : `<div class="muted">${d.running ? "No request at the moment." : "The server is off."}</div>`;
    const rows = onThisPc(d);
    $("#svEng").innerHTML = rows.length ? table(["Model", "Runs with", "State", ">At once", ">Size"], rows.map(r => [`${r.names.map(n => `<span class="m">${esc(n)}</span>`).join("<br>")}${r.note ? `<div class="faint">${esc(r.note)}</div>` : ""}${r.error ? `<div class="faint" style="color:var(--err)">${esc(r.error)}</div>` : ""}`,
      esc(r.by), r.state.map(([cls, t]) => `<span class="badge ${cls}">${t}</span>`).join(" "), r.atOnce, r.size != null ? `${r.size} GB` : "–"]), rows.map(r => r.offered ? "" : "dim"))
      : '<div class="muted">None yet. Download one under <b>Models</b>, or connect a program that runs here already (Ollama, LM Studio …) in the settings.</div>';
  }
  // what tells two engine models of the same name apart; "" when the name is enough
  const twin = (e, all) => all.some(x => x !== e && x.name === e.name) ? `${e.ctx ? `context ${num(e.ctx)} · ` : ""}port ${e.port}` : "";
  // every model on this computer: the ones Flintbox runs, then the other programs with theirs
  function onThisPc(d) {
    const off = ["", "not offered"];
    return [...d.engines.map(e => ({ names: [e.name], by: e.poly ? "PolyStrata" : "llama.cpp", offered: e.shared, error: e.error, size: e.size_gb, atOnce: e.parallel,
      note: [twin(e, d.engines), e.listed ? "" : "from a training; add it to Flintbox in the Model Builder to offer it"].filter(Boolean).join(" · "),
      state: [...(e.running ? [["ok", "loaded"]] : e.shared ? [["", "loads on the first request"]] : []), ...(e.shared ? [] : [off]), ...(e.keep ? [["", "stays loaded"]] : [])] })),
    ...(d.programs || []).map(p => ({ names: p.models.length ? p.models.slice(0, 3) : ["–"], by: p.name, offered: p.shared, atOnce: d.serve.max_parallel, note: p.models.length > 3 ? `and ${p.models.length - 3} more` : "",
      state: [p.running == null ? ["", "checking …"] : p.running ? ["ok", "running"] : ["warn", "not running"], ...(p.shared ? [] : [off])] }))];
  }
  // ">" before a heading: numbers, on the right
  const table = (heads, rows, cls = []) => `<div class="sv-wrap"><table class="sv-tab"><thead><tr>${heads.map(h => `<th class="${h[0] === ">" ? "n" : ""}">${h.replace(/^>/, "")}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr class="${cls[i] || ""}">${r.map((x, j) => `<td class="${heads[j][0] === ">" ? "n" : j === heads.length - 1 && !heads[j] ? "act" : ""}">${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;

  // ------------------------------------------------------------------ models offered
  async function offered() {
    const c = box("offered"), d = V.d, s = d.serve;
    const m = V.models = await api("/api/serve/models").catch(() => ({ offered: [], all: [] }));
    if (V.view !== "offered") return;
    const names = s.aliases, all = m.all.map(x => x.id);
    c.innerHTML = `<h1>Models offered</h1><p class="lead">What the other computers can choose from.</p>
      ${m.offered.length ? table(["Name", "Answered by", ">Context"], m.offered.map(o => [`<span class="m">${esc(o.id)}</span>`, o.targets[0] === o.id ? esc(o.owner) : `<span class="m">${o.targets.map(esc).join("</span>, then <span class=\"m\">")}</span>`, o.ctx ? num(o.ctx) : "–"])) : '<div class="muted">None at the moment. Add a model, or start the program that runs it.</div>'}
      <div class="sv-sec" style="border-top:0;margin-top:14px"><h2>Names of your own</h2><p>A name like <code>company-chat</code> stays the same when you change the model behind it, so nobody has to change anything on their computer. A second model takes over when the first does not answer.</p>
        <div id="svAl"></div><button class="btn sm" id="svAlAdd">${icon("plus", 13)} Add a name</button>
        ${names.length ? `<label class="switch" style="margin-top:14px"><input type="checkbox" id="svOnly" ${s.aliases_only ? "checked" : ""}><span class="tr"></span>Offer only these names</label>` : ""}</div>
      <div class="sv-sec"><h2>Connections</h2><p>Where the models come from. Cloud connections are off at first: others would use them with your API key, at your cost.</p>
        <div class="mpick" id="svProv">${d.providers.map(p => `<label><input type="checkbox" value="${esc(p.id)}" ${p.shared ? "checked" : ""}><span>${esc(p.name)}</span> <span class="faint">${(e => e && twin(e, d.engines) ? `${esc(twin(e, d.engines))} · ` : "")(d.engines.find(e => p.id === `flintbox-engine-${e.id}`))}${p.local ? "this computer" : "not on this computer"}</span></label>`).join("") || '<span class="muted">No model connections yet.</span>'}</div>
        <button class="btn sm" id="svConn" style="margin-top:8px">${icon("plug", 13)} Model connections</button></div>
      ${d.engines.length ? `<div class="sv-sec"><h2>Flintbox engine</h2><p>A model that stays loaded answers at once and is started again if it stops; the others load on the first request. Answering several requests at the same time splits the context and the speed between them.</p>
        ${table(["Model", "Stays loaded", "Requests at once"], d.engines.map(e => [`<span class="m">${esc(e.name)}</span>${twin(e, d.engines) ? `<div class="faint">${esc(twin(e, d.engines))}</div>` : ""}`, `<label class="switch"><input type="checkbox" data-keep="${esc(e.id)}" ${e.keep ? "checked" : ""}><span class="tr"></span></label>`,
          e.poly ? '<span class="faint">one (PolyStrata)</span>' : `<select class="inp" data-par="${esc(e.id)}" style="width:90px" aria-label="Requests at once">${[1, 2, 3, 4, 6, 8, 12, 16, 32].map(n => `<option ${n === e.parallel ? "selected" : ""}>${n}</option>`).join("")}</select>`]))}</div>` : ""}`;
    const lines = [], again = async (b, but = -1, gone = false) => {  // the names typed in the other lines stay
      const typed = lines.map((l, i) => ({ i, v: l.map(x => x.value) })).filter(({ i, v }) => i !== but && JSON.stringify(v) !== JSON.stringify([names[i]?.name || "", names[i]?.targets[0] || "", names[i]?.targets[1] || ""]));
      if (!await put(b)) return;
      await offered();
      for (const { i, v } of typed) {
        const at = gone && i > but ? i - 1 : i;
        if (!V.lines?.[at] || i >= names.length) $("#svAlAdd").onclick();
        const l = i >= names.length ? V.lines.at(-1) : V.lines[at]; l.forEach((x, k) => { x.value = v[k]; });
      }
    };
    V.lines = lines;
    const al = $("#svAl");
    const row = (a, i) => {
      const opts = sel => `<option value="">–</option>${[...new Set([...(sel ? [sel] : []), ...all])].map(x => `<option value="${esc(x)}" ${x === sel ? "selected" : ""}>${esc(x)}</option>`).join("")}`;
      const r = el("div", "row", `<input class="inp mono" style="width:200px" placeholder="company-chat" value="${esc(a.name)}" aria-label="Name"><select class="inp" aria-label="Model">${opts(a.targets[0])}</select><select class="inp" aria-label="Takes over" title="Takes over when the first does not answer">${opts(a.targets[1])}</select><button class="btn sm pri">Save</button><button class="ibtn" title="Remove">${icon("trash")}</button>`);
      r.style.marginBottom = "8px";
      const [name, one, two] = r.querySelectorAll("input, select"), [save, del] = r.querySelectorAll("button");
      save.onclick = () => { const l = names.slice(); l[i] = { name: name.value, targets: [one.value, two.value].filter(Boolean) }; again({ aliases: l }, i); };
      del.onclick = () => i < names.length ? again({ aliases: names.filter((_, j) => j !== i) }, i, true) : (r.remove(), lines.splice(lines.findIndex(l => l[0] === name), 1));
      lines.push([name, one, two]); al.append(r); return name;
    };
    names.forEach(row);
    $("#svAlAdd").onclick = () => row({ name: "", targets: [] }, names.length).focus();
    $("#svOnly")?.addEventListener("change", e => again({ aliases_only: e.target.checked }));
    $("#svConn").onclick = () => openSettings("models");
    $("#svProv").onchange = async () => { await share({ providers: window.Share.chosen(d.providers.map(p => ({ id: p.id, local: p.local, on: [...c.querySelectorAll("#svProv input")].some(i => i.value === p.id && i.checked) }))) }); };
    c.querySelectorAll("[data-keep]").forEach(i => i.onchange = () => again({ keep: [...c.querySelectorAll("[data-keep]:checked")].map(x => x.dataset.keep) }));
    c.querySelectorAll("[data-par]").forEach(i => i.onchange = async () => {
      try { await api(`/api/engine/models/${i.dataset.par}`, { method: "PATCH", body: { parallel: +i.value } }); toast("Saved. A loaded model restarts with it."); await load(); } catch (e) { toast(e.message, 6000); }
    });
  }

  // ------------------------------------------------------------------ access keys
  const limits = k => [k.models ? `${k.models.length} model${k.models.length === 1 ? "" : "s"}` : "all models", k.rpm && `${num(k.rpm)} requests/min`, k.tokens_day && `${short(k.tokens_day)} tokens/day`, k.priority !== "normal" && `${k.priority} priority`, k.monitor && "may read figures"].filter(Boolean).join(" · ");
  function keys() {
    const c = box("keys"), d = V.d;
    c.innerHTML = `<div class="sv-head"><h1>Access keys</h1><button class="btn pri" id="svNew">${icon("plus", 14)} New key</button></div><p class="lead">One key for each person, computer or department: you see who uses what, can set limits, and can take one away without the others noticing.</p>
      ${d.keys.length ? table(["Name", "May use", ">Tokens today", "Valid", ""], d.keys.map(k => [`<b>${esc(k.name)}</b> <span class="faint mono">…${esc(k.tail)}</span>`, esc(limits(k)),
        k.tokens_day ? `${short(k.today)} <span class="faint">of ${short(k.tokens_day)}</span><div class="bar"><i style="width:${Math.min(100, k.today / k.tokens_day * 100)}%"></i></div>` : short(k.today),
        k.off ? '<span class="badge">off</span>' : k.expired ? '<span class="badge err">expired</span>' : k.expires ? `until ${date(k.expires)}` : "always",
        `<button class="btn sm" data-edit="${k.id}">Edit</button>`]), d.keys.map(k => k.off || k.expired ? "off" : "")) : '<div class="muted">No keys yet.</div>'}
      <div class="sv-sec" style="border-top:0;margin-top:14px"><h2>Shared key</h2><p>The key from <i>Network sharing</i> in Flintbox. Computers that were connected before keep working with it. Switch it off when everybody has a key of their own.</p>
        <label class="switch"><input type="checkbox" id="svSh" ${d.serve.shared_key ? "checked" : ""}><span class="tr"></span>Accept the shared key</label>
        ${d.serve.shared_key && d.has_key ? '<div class="row" style="gap:6px;margin-top:8px"><input class="inp mono" id="svKey" type="password" readonly value="••••••••••••••••" style="max-width:340px" autocomplete="off" aria-label="Shared key"><button class="btn" id="svShow">Show</button><button class="btn" id="svCopyK">Copy</button><button class="btn ghost" id="svNewSh">Replace</button></div>' : ""}
        <label class="switch" style="margin-top:14px"><input type="checkbox" id="svReq" ${d.require_key ? "checked" : ""} ${d.key_forced ? "disabled" : ""}><span class="tr"></span>A key is required</label>
        ${d.require_key ? "" : '<div class="faint" style="color:var(--warn)">Every device on the allowed networks can use the models, without limits.</div>'}</div>`;
    $("#svNew").onclick = () => editKey();
    c.querySelectorAll("[data-edit]").forEach(b => b.onclick = () => editKey(d.keys.find(k => k.id === b.dataset.edit)));
    $("#svSh").onchange = async e => {
      if (!e.target.checked && !confirm("Switch the shared key off? Computers that use it lose the connection.")) { e.target.checked = true; return; }
      if (await put({ shared_key: e.target.checked })) keys();
    };
    $("#svReq").onchange = e => {
      if (!e.target.checked && !confirm("Without a key, every device on the allowed networks can use the models. Continue?")) { e.target.checked = true; return; }
      share({ require_key: e.target.checked });
    };
    const key = async () => (await api("/api/share/key")).key;
    $("#svShow")?.addEventListener("click", async e => { const i = $("#svKey"), h = i.type === "password"; i.value = h ? await key() : "••••••••••••••••"; i.type = h ? "text" : "password"; e.target.textContent = h ? "Hide" : "Show"; });
    $("#svCopyK")?.addEventListener("click", async () => copy(await key()));
    $("#svNewSh")?.addEventListener("click", () => { if (confirm("Make a new shared key? Computers that use the old one lose the connection until the new one is entered there.")) share({ new_key: true }); });
  }

  async function editKey(k) {
    const m = await api("/api/serve/models").then(r => V.models = r, () => V.models || { offered: [] });
    const names = [...new Set([...m.offered.map(o => o.id), ...(k?.models || [])])];
    const end = k?.expires && new Date(k.expires * 1000);  // the day here: summer and winter time differ
    const day = end ? [end.getFullYear(), end.getMonth() + 1, end.getDate()].map(n => String(n).padStart(2, "0")).join("-") : "";
    const { body: c, close } = modal(`<h2>${k ? esc(k.name) : "New key"}</h2><p class="lead">${k ? `Made on ${date(k.created)}, ends with …${esc(k.tail)}` : "For one person, computer or department."}</p>
      <div class="field"><label>Name</label><input class="inp" id="kName" maxlength="80" value="${esc(k?.name || "")}" placeholder="Design department"></div>
      <div class="grid2"><div class="field"><label>Valid until (empty: always)</label><input class="inp" id="kUntil" type="date" value="${day}"></div>
        <div class="field"><label>Priority when requests wait</label><select class="inp" id="kPrio">${["high", "normal", "low"].map(p => `<option ${p === (k?.priority || "normal") ? "selected" : ""}>${p}</option>`).join("")}</select></div>
        <div class="field"><label>Requests per minute (empty: no limit)</label><input class="inp" id="kRpm" type="number" min="0" value="${k?.rpm || ""}"></div>
        <div class="field"><label>Tokens per day (empty: no limit)</label><input class="inp" id="kTok" type="number" min="0" step="10000" value="${k?.tokens_day || ""}"></div></div>
      <label class="switch" style="margin:4px 0 8px"><input type="checkbox" id="kAll" ${k?.models ? "" : "checked"}><span class="tr"></span>May use every model, also new ones</label>
      <div class="mpick" id="kModels" ${k?.models ? "" : "hidden"}>${names.map(n => `<label><input type="checkbox" value="${esc(n)}" ${!k?.models || k.models.includes(n) ? "checked" : ""}><span class="mono">${esc(n)}</span></label>`).join("") || '<span class="muted">No model is offered at the moment.</span>'}</div>
      <label class="switch" style="margin:10px 0"><input type="checkbox" id="kMon" ${k?.monitor ? "checked" : ""}><span class="tr"></span>May read the server's figures at <code>/metrics</code> (for a monitoring program)</label>
      <div class="btns" style="margin-top:14px"><button class="btn pri" id="kSave">${k ? "Save" : "Make the key"}</button>${k ? `<button class="btn" id="kOff">${k.off ? "Switch on" : "Switch off"}</button><button class="btn ghost" id="kRep">Replace the key</button><button class="btn ghost danger" id="kDel">Delete</button>` : ""}</div>`, "", true);
    const $k = s => c.querySelector(s);
    $k("#kAll").onchange = e => $k("#kModels").hidden = e.target.checked;
    const done = async () => { close(); await load(); if (V.view === "keys") keys(); };
    const act = fn => async () => { try { await fn(); } catch (e) { toast(e.message, 7000); } };
    const body = () => ({ name: $k("#kName").value, expires: $k("#kUntil").value ? new Date($k("#kUntil").value + "T23:59:59").getTime() / 1000 : null, priority: $k("#kPrio").value, rpm: +$k("#kRpm").value || 0, tokens_day: +$k("#kTok").value || 0,
      models: $k("#kAll").checked ? null : [...c.querySelectorAll("#kModels input:checked")].map(i => i.value), monitor: $k("#kMon").checked });
    $k("#kSave").onclick = act(async () => {
      const b = body();
      if (b.models && !b.models.length) return toast("Choose at least one model");
      if (k) { await api(`/api/serve/keys/${k.id}`, { method: "PATCH", body: b }); return done(); }
      const r = await api("/api/serve/keys", { method: "POST", body: b }); await done(); showKey(r);
    });
    $k("#kOff")?.addEventListener("click", act(async () => { await api(`/api/serve/keys/${k.id}`, { method: "PATCH", body: { off: !k.off } }); done(); }));
    $k("#kRep")?.addEventListener("click", act(async () => { if (!confirm(`Replace the key of ${k.name}? The old one stops working at once. Limits and usage stay.`)) return; const r = await api(`/api/serve/keys/${k.id}/replace`, { method: "POST" }); await done(); showKey(r); }));
    $k("#kDel")?.addEventListener("click", act(async () => { if (!confirm(`Delete the key of ${k.name}? It stops working at once. Its past usage stays in the statistics.`)) return; await api(`/api/serve/keys/${k.id}`, { method: "DELETE" }); done(); }));
    $k("#kName").focus();
  }
  function showKey(r) {
    const url = V.d.urls[0] || "";
    const { body: c } = modal(`<h2>The key of ${esc(r.name)}</h2><p class="lead">Copy it now: it is not stored and cannot be shown again. If it gets lost, replace it.</p>
      ${url ? `<div class="field"><label>Address (API URL)</label><input class="inp mono" readonly value="${esc(url)}"></div>` : ""}<div class="field"><label>API key</label><input class="inp mono" id="kKey" readonly value="${esc(r.key)}"></div>
      <div class="btns"><button class="btn pri" id="kC1">Copy the key</button>${url ? '<button class="btn" id="kC2">Copy address and key</button>' : ""}</div>`, "", true);
    c.querySelector("#kC1").onclick = () => copy(r.key);
    c.querySelector("#kC2")?.addEventListener("click", () => copy(`Address: ${url}\nAPI key: ${r.key}`));
    c.querySelector("#kKey").select();
  }

  // ------------------------------------------------------------------ usage
  // bars of tokens per day; round steps on the axis, a label under every nth day
  function bars(days, w = 900, h = 190) {
    const val = d => (d.prompt || 0) + (d.completion || 0), top = Math.max(...days.map(val), 1), mag = 10 ** Math.floor(Math.log10(top));
    const max = [1, 2, 4, 6, 10].map(x => x * mag).find(x => x >= top), L = 46, B = 22, T = 8, bw = (w - L) / days.length, gap = Math.max(Math.min(bw * .3, 14), bw - 56);
    const y = v => T + (h - T - B) * (1 - v / max), every = Math.ceil(days.length / 10);
    return `<svg class="sv-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="Tokens per day">${[0, .5, 1].map(f => `<line x1="${L}" x2="${w}" y1="${y(f * max)}" y2="${y(f * max)}"/><text x="${L - 8}" y="${y(f * max) + 4}" text-anchor="end">${short(f * max)}</text>`).join("")}
      ${days.map((d, i) => { const x = L + i * bw, v = val(d); return `<g><title>${esc(d.day)}: ${num(d.requests)} requests, ${num(d.prompt)} tokens read, ${num(d.completion)} written</title><rect class="hit" x="${x}" y="${T}" width="${bw}" height="${h - T - B}"/>${v ? `<rect class="b" x="${x + gap / 2}" y="${y(v)}" width="${bw - gap}" height="${Math.max(1, y(0) - y(v))}" rx="${Math.min(3, (bw - gap) / 2)}"/>` : ""}${i % every === 0 ? `<text x="${x + bw / 2}" y="${h - 6}" text-anchor="middle">${esc(d.day.slice(5))}</text>` : ""}</g>`; }).join("")}</svg>`;
  }
  async function usage() {
    const c = box("usage"), u = V.usage = await api(`/api/serve/usage?days=${V.days}`).catch(e => { toast(e.message); return null; });
    if (!u || V.view !== "usage") return;
    const t = u.total, cols = r => [num(r.requests), r.errors ? num(r.errors) : "–", r.cancelled ? num(r.cancelled) : "–", short(r.prompt), short(r.completion), secs(r.wait_ms), secs(r.first_ms), r.speed ? r.speed.toFixed(1) : "–"];
    const H = [">Requests", ">Failed", ">Cancelled", ">Tokens read", ">Written", ">Waited", ">First token", ">Tokens/s"];
    c.innerHTML = `<div class="sv-head"><h1>Usage</h1><select class="inp" id="svDays" style="width:auto;margin-left:auto" aria-label="Period">${[[1, "Today"], [7, "7 days"], [30, "30 days"], [90, "90 days"]].map(([n, l]) => `<option value="${n}" ${n === V.days ? "selected" : ""}>${l}</option>`).join("")}</select><a class="btn" style="margin-left:0;color:inherit;text-decoration:none" href="/api/serve/usage.csv?days=${V.days}" download>Export CSV</a></div>
      <p class="lead">Numbers only: what was asked and answered is never stored.</p>
      <div class="sv-stats">${[[num(t.requests), "requests"], [short(t.prompt), "tokens read"], [short(t.completion), "tokens written"], [secs(t.first_ms), "until the first token"], [t.speed ? t.speed.toFixed(1) : "–", "tokens per second"]].map(([v, l]) => `<div class="sv-stat"><b>${v}</b><span>${l}</span></div>`).join("")}</div>
      ${t.requests ? `${V.days > 1 ? `<h2>Tokens per day</h2>${bars(u.days, Math.max(420, c.clientWidth - 56))}` : ""}<h2>By key</h2>${table(["Key", ...H], u.keys.map(r => [esc(r.name), ...cols(r)]))}<h2>By model</h2>${table(["Model", ...H], u.models.map(r => [`<span class="m">${esc(r.name)}</span>`, ...cols(r)]))}
      <h2>Last requests</h2>${table(["Time", "Key", "Model", ">Read", ">Written", ">Time taken", "Result"], u.last.slice(0, 25).map(r => [new Date(r.ts * 1000).toLocaleString(), `${esc(r.key_name)} <span class="faint">${esc(r.ip)}</span>`, `<span class="m">${esc(r.model)}</span>`, num(r.prompt), num(r.completion), secs(r.total_ms), r.status < 400 ? "" : `<span class="badge${r.status === 499 ? "" : " err"}">${r.status === 499 ? "cancelled" : r.status}</span>`]))}` : '<div class="muted">No requests in this period.</div>'}
      <div class="row" style="margin-top:20px"><span class="muted">Keep the figures for</span><input class="inp sm" type="number" id="svKeep" min="1" max="3650" value="${V.d.serve.log_days}" style="width:80px"><span class="muted">days</span></div>`;
    $("#svDays").onchange = e => { V.days = +e.target.value; usage(); };
    $("#svKeep").onchange = async e => { if (await put({ log_days: e.target.value })) toast("Saved"); };
  }

  // ------------------------------------------------------------------ network and security
  function network() {
    const c = box("network"), d = V.d, s = d.serve;
    const cmd = (id, text) => `<div class="sv-cmd"><code>${esc(text)}</code><button class="btn sm" data-copy="${id}">Copy</button></div>`;
    c.innerHTML = `<h1>Network and security</h1><p class="lead">Who can reach the server, and how it runs on this computer.</p>
      <div class="sv-sec"><h2>Port</h2><p>The server listens on this port on every network card. The page you are looking at is reachable from this computer only.</p>
        <div class="row"><input class="inp mono" id="svPort" type="number" min="1024" max="65535" value="${d.port}" style="width:120px" aria-label="Port"><button class="btn" id="svPortS">Change port</button></div></div>
      <div class="sv-sec"><h2>Allowed networks</h2><p>One network or address per line, for example <code>192.168.10.0/24</code>. Empty: every private network this computer is in. Everybody else is refused before the key is looked at.</p>
        <textarea class="inp mono" id="svNets" rows="3" placeholder="192.168.10.0/24&#10;10.20.0.15" aria-label="Allowed networks">${esc(s.networks.join("\n"))}</textarea><div class="btns" style="margin-top:8px"><button class="btn" id="svNetsS">Save</button></div></div>
      <div class="sv-sec"><h2>Encryption (HTTPS)</h2><p>Without it, others in the same network could read keys and conversations as they pass. After a change the address starts with <code>https</code> or <code>http</code>, so the other computers need the new address.</p>
        <select class="inp" id="svTls" aria-label="Encryption">${[["off", "Off"], ["self", "With a certificate made on this computer"], ["own", "With our company's certificate"]].map(([v, l]) => `<option value="${v}" ${v === s.tls ? "selected" : ""}>${l}</option>`).join("")}</select>
        <div id="svTlsX" style="margin-top:10px"></div></div>
      <div class="sv-sec"><h2>Waiting line</h2><p>When a model is busy, requests wait instead of slowing each other down. High priority goes first, then whoever has the fewest requests running.</p>
        <div class="grid3"><div class="field"><label>Waiting requests per model, at most</label><input class="inp" id="svQ" type="number" min="0" value="${s.max_queue}"></div><div class="field"><label>Longest wait (seconds)</label><input class="inp" id="svQs" type="number" min="5" value="${s.queue_s}"></div><div class="field"><label>At once, for models of other programs</label><input class="inp" id="svPar" type="number" min="1" value="${s.max_parallel}"></div></div><button class="btn" id="svQS">Save</button></div>
      <div class="sv-sec"><h2>This computer</h2>
        ${d.autostart == null ? "" : `<label class="switch"><input type="checkbox" id="svAuto" ${d.autostart ? "checked" : ""}><span class="tr"></span>Start the server when I sign in to Windows</label>`}
        <label class="switch"><input type="checkbox" id="svAwake" ${s.awake ? "checked" : ""}><span class="tr"></span>Keep the computer awake while it serves</label>
        <details style="margin-top:12px"><summary class="faint" style="cursor:pointer">Start with the computer, before anybody signs in</summary><p class="faint" style="margin:8px 0">Run this in PowerShell as administrator. It asks for the password of the Windows account that runs the server; Windows keeps it, Flintbox never sees it.</p>${cmd("boot", d.commands.boot)}</details>
        <details style="margin-top:8px"><summary class="faint" style="cursor:pointer">Open the port in Windows Firewall</summary><p class="faint" style="margin:8px 0">Needed when Windows did not ask, or on a computer nobody sits at. PowerShell as administrator:</p>${cmd("firewall", d.commands.firewall)}</details></div>
      <div class="sv-sec"><h2>Monitoring</h2><p><code>/health</code> answers 200 while the server takes requests, without a key. <code>/metrics</code> has the figures for Prometheus and needs a key that may read them.</p></div>`;
    const FIELDS = { svPort: "port", svNets: "networks", svQ: "max_queue", svQs: "queue_s", svPar: "max_parallel" };
    const now = () => Object.fromEntries(Object.keys(FIELDS).map(id => [id, $("#" + id)?.value])), drawn = now();
    const save = async b => {  // the page is drawn anew; what is typed in its other parts stays
      const typed = Object.entries(now()).filter(([id, v]) => v !== drawn[id] && !(FIELDS[id] in b));
      if (await put(b)) { toast("Saved"); await network(); for (const [id, v] of typed) if ($("#" + id)) $("#" + id).value = v; }
    };
    $("#svPortS").onclick = () => share({ port: +$("#svPort").value });
    $("#svNetsS").onclick = () => save({ networks: $("#svNets").value.split(/[\n,;]+/) });
    $("#svQS").onclick = () => save({ max_queue: $("#svQ").value, queue_s: $("#svQs").value, max_parallel: $("#svPar").value });
    $("#svAuto")?.addEventListener("change", e => save({ autostart: e.target.checked }));
    $("#svAwake").onchange = e => save({ awake: e.target.checked });
    c.querySelectorAll("[data-copy]").forEach(b => b.onclick = () => copy(d.commands[b.dataset.copy]));
    const tls = kind => {
      const x = $("#svTlsX"), i = kind === s.tls && d.cert;
      const info = i ? `<div class="kv"><span>Valid until</span><span>${date(i.until)}${i.until * 1000 - Date.now() < 30 * 864e5 ? ' <span class="badge warn">soon</span>' : ""}</span><span>For</span><span style="overflow-wrap:anywhere">${i.names.map(esc).join(", ") || "–"}</span><span>Fingerprint</span><span class="mono" style="font-size:11.5px;overflow-wrap:anywhere">${esc(i.fingerprint)}</span></div>` : "";
      if (kind === "self") x.innerHTML = `${info}<p class="faint" style="margin:8px 0">Flintbox on the other computer shows this fingerprint once and asks whether to trust it. For other programs, install the certificate there under <i>Trusted Root Certification Authorities</i>.</p><div class="btns">${s.tls === "self" ? '<a class="btn sm" href="/api/serve/certificate" download>Download the certificate</a><button class="btn sm ghost" id="svCertN">Make a new one</button>' : '<button class="btn pri" id="svTlsS">Switch on</button>'}</div>`;
      else if (kind === "own") x.innerHTML = `${info}<div class="field" style="margin-top:8px"><label>Certificate with its chain (PEM file)</label><input class="inp mono" id="svCert" value="${esc(s.cert)}" placeholder="C:\\certs\\models.company.example.crt"></div><div class="field"><label>Private key (PEM file, without a password)</label><input class="inp mono" id="svCertK" value="${esc(s.cert_key)}" placeholder="C:\\certs\\models.company.example.key"></div><button class="btn pri" id="svTlsS">${s.tls === "own" ? "Save" : "Switch on"}</button>`;
      else x.innerHTML = s.tls === "off" ? "" : '<button class="btn" id="svTlsS">Switch encryption off</button>';
      $("#svTlsS")?.addEventListener("click", () => save({ tls: kind, ...(kind === "own" ? { cert: $("#svCert").value, cert_key: $("#svCertK").value } : {}) }));
      $("#svCertN")?.addEventListener("click", async () => { if (!confirm("Make a new certificate? Every computer has to trust it again.")) return; V.d = await api("/api/serve/certificate", { method: "POST" }); network(); });
    };
    tls(s.tls); $("#svTls").onchange = e => tls(e.target.value);
  }

  // ------------------------------------------------------------------ frame
  const PAGES = { server, offered, keys, usage, network };
  async function load() { V.d = await api("/api/serve"); }
  async function pulse() {  // the server page follows what happens
    clearTimeout(V.timer);
    if (V.view !== "server") return;
    if (!document.hidden) {
      try {
        const was = JSON.stringify([state(V.d), V.d.urls, V.d.keys.length, V.d.autostart]);
        const [, p, u] = await Promise.all([load(), api("/api/perf"), api("/api/serve/usage?days=1")]);
        V.perf = p; V.today = u.total;
        if (V.view === "server") JSON.stringify([state(V.d), V.d.urls, V.d.keys.length, V.d.autostart]) === was ? live() : server();
      } catch { /* the server restarts */ }
    }
    clearTimeout(V.timer); V.timer = setTimeout(pulse, 2000);
  }
  async function show(v) {
    V.view = v; clearTimeout(V.timer);
    if (!PAGES[v]) return;
    if (!box(v).innerHTML) box(v).innerHTML = '<span class="muted">Loading…</span>';
    try { await load(); } catch (e) { box(v).innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (V.view !== v) return;
    await PAGES[v](); if (v === "server") pulse();
  }
  return { show, state, limits, bars, short, onThisPc };
})();
