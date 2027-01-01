// Settings › Models: everything a conversation can run on, in one list. Models Flintbox runs itself (llama.cpp or
// PolyStrata) can be started, stopped and tuned here; servers and cloud services are connections. New ones come from the
// New model connection window (connect.js).
window.ModelSettings = (() => {
  const M = { box: null, engine: null, error: "", llama: null, open: new Set(), draft: new Map(), memory: false, n: 0 };
  const KV = [["auto", "Automatic (recommended)"], ["f16", "f16: exact, the most memory"], ["q8_0", "q8_0: half the memory, hardly any loss"], ["q4_0", "q4_0: a quarter, less exact"]];
  const LOCAL = /^(localhost|127\.\d+\.\d+\.\d+|\[?::1\]?)$/, NETWORK = /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.)|^[^.]+$|\.(local|lan|home)$/;

  // every connection, and after them the models that have a setup but are not in the model picker
  function rows(providers, models) {
    const byId = new Map((models || []).map(m => [m.id, m])), shown = new Set(providers.map(p => p.engine));
    return [...providers.map(p => ({ p, m: byId.get(p.engine) || null })), ...(models || []).filter(m => !shown.has(m.id)).map(m => ({ p: null, m }))];
  }
  // what runs it: "llama.cpp", "PolyStrata", "Ollama" … and where, when that is not this computer
  function runs({ p, m }) {
    if (m) return [m.kind === "polystrata" ? "PolyStrata" : "llama.cpp"];
    if (p.engine) return [/^PolyStrata/.test(p.name) ? "PolyStrata" : "llama.cpp"];
    const known = window.Conn.PRESETS.find(x => x.kind === p.kind && !["custom", "flintbox"].includes(x.kind));
    let host = ""; try { host = new URL(p.base_url).hostname; } catch { }
    const where = !host || LOCAL.test(host) ? "" : NETWORK.test(host) ? "another computer" : "cloud";
    return [known?.name, where].filter(Boolean);
  }
  const title = ({ p, m }) => m ? m.name || m.alias : p.name.replace(/^(llama\.cpp|PolyStrata) · /, "");

  // a computer with a card, but the model had to go to the processor
  const onCpu = m => !!(m.running && m.plan?.mode === "cpu" && m.plan.gpu_name);

  function planText(p) {
    const g = p.gpu || {}, r = p.ram || {};
    const where = { gpu: "Everything on the GPU", moe: `MoE split: the experts of ${p.ncmoe} layers stay in RAM`, partial: `${p.layers} layers and the output layer on the GPU, the rest on the CPU`, cpu: "CPU only" }[p.mode] || p.mode;
    let t = `${where} · context ${p.ctx} · conversation memory (KV) ${p.kv} · GPU ${(g.total_mib || 0) + (p.moe_cache_mib || 0)} MiB of ${p.budget_mib || 0} MiB usable${p.moe_cache_mib ? ` (${p.moe_cache_mib} MiB of it hold the most used experts)` : ""} · RAM ${r.total_mib || 0} MiB`;
    if (p.cache_ram_mib != null) t += ` · prompt cache ${p.cache_ram_mib} MiB`;
    return t + ((p.notes || []).length ? " — " + p.notes.join(" ") : "");
  }

  // ---------------- the page ----------------
  async function draw(c, opts = {}) {
    const cfg = S.cfg;
    M.box = c; M.drawn = null; if (opts.memory) M.memory = true;
    c.innerHTML = `<div class="row"><div class="grow"><h2>Models</h2><p class="lead" style="margin:0">Models that run on this computer, other servers and cloud services. What is in the model picker can be chosen for a conversation.</p></div>
      <button class="btn pri" id="cAdd" data-ic="plus">New connection</button></div>
      <div data-downloads style="margin-top:12px"></div>
      <div class="list" id="cList" style="margin-top:12px"></div>
      <div class="btns"><button class="btn ghost" id="impGoose">Import from Goose</button></div>
      <details class="card" id="mMem" style="margin-top:20px" ${M.memory ? "open" : ""}><summary><b>Memory and llama.cpp</b> <span class="faint" id="mHead"></span></summary><div id="mBody"></div></details>
      <div ${APP !== "core" ? 'style="display:none"' : ""}><h2 style="margin-top:24px">Subagent model</h2><p class="lead">Empty means the same model. On a weaker machine it can be a smaller, faster one.</p>
      <div class="grid2"><div class="field"><label>Connection</label><select class="inp" id="subProv"><option value="">Same</option>${cfg.providers.map(p => `<option value="${esc(p.id)}" ${cfg.subagent?.provider === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Model</label><input class="inp" id="subModel" value="${esc(cfg.subagent?.model || "")}"></div></div>
      <div class="grid2"><div class="field"><label>Temperature</label><input class="inp" id="temp" type="number" step="0.05" value="${cfg.temperature}"></div>
      <div class="field"><label>Max. output tokens</label><input class="inp" id="maxTok" type="number" value="${cfg.max_tokens}"></div></div>
      <button class="btn" id="saveM">Save</button></div>`;
    hydrateIcons(c);
    c.querySelector("#cAdd").onclick = () => Conn.open(null, () => openSettings("models"));
    c.querySelector("#impGoose").onclick = async () => { const r = await api("/api/import/goose_providers", { method: "POST" }); S.cfg = await api("/api/config"); toast(`Imported: ${r.added.join(", ") || "nothing new"}`); draw(c); renderModels(); };
    c.querySelector("#saveM").onclick = () => { S.cfg.subagent = { provider: c.querySelector("#subProv").value, model: c.querySelector("#subModel").value }; const t = c.querySelector("#temp").value, n = c.querySelector("#maxTok").value;  // empty: as it was
      if (t !== "") S.cfg.temperature = +t; if (n !== "") S.cfg.max_tokens = +n; saveCfg(); };
    c.querySelector("#mMem").ontoggle = e => { M.memory = e.target.open; };
    list(); memory(); window.Hub?.watch();
    await load();
  }

  // the state of the models that run here (which run, their size); the list is shown before it arrives
  async function load() {
    const n = ++M.n;
    try { M.engine = await api("/api/engine"); M.error = ""; } catch (e) { M.error = e.message; }
    if (n !== M.n || !M.box?.isConnected) return;
    list(); memory();
    try { M.llama = await api("/api/engine/llama"); } catch { return; }  // asks GitHub: the rest does not wait for it
    if (n === M.n && M.box?.isConnected) update();
  }
  // something changed elsewhere, for example a download has ended
  const refresh = () => M.box?.isConnected && M.box.querySelector("#cList") ? load() : null;

  function list() {
    const at = M.box.querySelector("#cList"), all = rows(S.cfg.providers, M.engine?.models);
    at.innerHTML = "";
    if (!all.length) at.append(el("div", "li", '<span class="muted">None yet. Press <b>New connection</b> to download a model or to connect a server.</span>'));
    for (const r of all) at.append(r.m || r.p.engine ? own(r) : connection(r));
  }

  const badges = r => runs(r).filter(t => t !== title(r)).map(t => `<span class="badge">${esc(t)}</span>`).join(" ");
  const line = (r, dot, info) => el("div", "li mrow", `<span class="dot ${dot}"></span><div class="grow" style="min-width:0"><div class="nm" style="overflow-wrap:anywhere">${esc(title(r))} ${badges(r)} ${r.p && S.cfg.active.provider === r.p.id ? '<span class="badge ok">active</span>' : ""}${r.p ? "" : '<span class="badge warn">not in the model picker</span>'}</div>${info}</div>`);
  const button = (text, cls, fn, tip = "") => { const b = el("button", cls, text); b.title = tip; b.onclick = () => fn(b); return b; };
  const useButton = r => { const b = button("Use", "btn sm", async () => { await chooseModel(r.p.id, (r.p.models || [])[0] || ""); list(); setTimeout(refresh, 4000); }); b.disabled = S.cfg.active.provider === r.p.id; return b; };

  // a server or a cloud service
  function connection(r) {
    const p = r.p, n = (p.models || []).length;
    const li = line(r, "", `<div class="faint mono" style="font-size:12px">${esc(p.base_url)}</div><div class="faint">${n} model${n === 1 ? "" : "s"}${n ? ": " + esc(p.models.slice(0, 3).join(", ")) + (n > 3 ? "…" : "") : ""} · ${(p.context_length || 0).toLocaleString()} token context</div>`);
    const ctl = el("div", "row mctl");
    ctl.append(useButton(r), button("Edit", "btn sm", () => Conn.open(p, () => openSettings("models"))), button(icon("trash", 15), "ibtn", async () => {
      if (!confirm(`Delete the connection ${p.name}?`)) return;
      S.cfg.providers = S.cfg.providers.filter(x => x.id !== p.id);
      if (S.cfg.active.provider === p.id && S.cfg.providers[0]) S.cfg.active = { provider: S.cfg.providers[0].id, model: S.cfg.providers[0].models?.[0] || "" };
      await saveCfg(true); list();
    }, "Delete this connection"));
    li.append(ctl);
    api(`/api/models/${p.id}`).then(x => { const d = li.querySelector(".dot"); d.className = "dot " + (x.error ? "error" : "connected"); d.title = x.error || "reachable"; }).catch(() => { });
    return li;
  }

  // a model that Flintbox runs itself
  function own(r) {
    const { p, m } = r;
    if (!m) return line(r, "", `<div class="faint">${M.error ? esc(M.error) : "Loading…"}</div>`);
    const li = line(r, m.running ? "done" : "", `<div class="faint">${m.running ? (m.ours ? "running" : '<span title="Settings that are changed here count from its next start.">running in another Flintbox program</span>') : "starts on first use"}${onCpu(m) ? ' <span class="badge warn" title="The card had no room when the model started. The settings of this model say what holds it.">on the CPU: the graphics card was full</span>' : ""} · ${m.quant ? esc(m.quant) + " · " : ""}${m.size_gb != null ? m.size_gb + " GB" : '<span class="badge err">missing file</span>'}${m.loras?.length ? ` · ${m.loras.length} LoRA` : ""} · ${(m.ctx || 0).toLocaleString()} token context</div>`);
    const ctl = el("div", "row mctl");
    if (p) ctl.append(useButton(r));
    else ctl.append(button("Add to the picker", "btn sm", b => change(b, () => api(`/api/engine/models/${m.id}`, { method: "PATCH", body: { listed: true } }))));
    ctl.append(button(m.running ? "Stop" : "Start", "btn sm", b => { b.textContent = m.running ? "Stopping…" : "Starting…"; return change(b, () => api(`/api/engine/models/${m.id}/${m.running ? "stop" : "start"}`, { method: "POST" })); }));
    const more = button(icon("sliders", 15), "ibtn", () => { M.open.has(m.id) ? M.open.delete(m.id) : M.open.add(m.id); list(); }, "Settings and log of this model");
    more.setAttribute("aria-expanded", M.open.has(m.id));
    ctl.append(more); li.append(ctl);
    if (M.open.has(m.id)) li.append(details(r));
    return li;
  }

  async function change(btn, fn) {
    btn.disabled = true;
    try { await fn(); } catch (e) { toast(e.message.slice(0, 400), 8000); if (tooOld(e)) return openSettings("models", { memory: true }); }
    S.cfg = await api("/api/config"); renderModels(); await load();
  }

  function details({ p, m }) {
    const poly = m.kind === "polystrata";
    const field = (label, html) => `<div class="field"><label>${label}</label>${html}</div>`;
    const num = (k, v, more = "") => `<input class="inp" data-k="${k}" type="number" value="${v}" ${more}>`;
    const b = el("div", "mmore", `<div class="faint mono" style="font-size:11.5px;overflow-wrap:anywhere">${esc(m.gguf)}${(m.loras || []).map(l => `<br>+ LoRA ${esc(l.path)} × ${l.scale}`).join("")}<br>http://127.0.0.1:${m.port}/v1</div>
      <div class="faint" data-a="plan" style="font-size:12px;margin:6px 0 10px">${poly ? "PolyStrata places the model in graphics memory and RAM itself." : m.plan?.mode ? esc(planText(m.plan)) : ""}</div>
      <div class="grid2">${poly ? field("Context (tokens)", num("ctx", m.ctx || 32768, 'step="1024"')) + field("Extra flags for PolyStrata's engine", `<input class="inp mono" data-k="extra" value="${esc(m.extra || "")}" placeholder="e.g. --kv q8_0">`)
        : field("Memory", `<select class="inp" data-k="mem"><option value="auto">Automatic (planned before each start)</option><option value="manual" ${m.mem === "manual" ? "selected" : ""}>Manual (llama.cpp --fit and the fields below)</option></select>`)
          + field("Context (tokens)", num("ctx", m.ctx || 8192, 'step="1024"'))
          + field("Conversation memory (KV cache): its precision, not that of the model file", `<select class="inp" data-k="kv">${KV.map(([v, l]) => `<option value="${v}" ${m.kv === v ? "selected" : ""}>${l}</option>`).join("")}</select>`)
          + field("MoE experts on CPU (--n-cpu-moe, manual memory)", num("ncmoe", m.ncmoe || 0, 'min="0"'))
          + field("LoRA scale", num("scale", m.loras?.[0]?.scale ?? 1, `step="0.1" min="0" max="2" ${m.loras?.length ? "" : "disabled"}`))
          + field("Draft model (speculative decoding, GGUF)", `<input class="inp mono" data-k="draft" value="${esc(m.draft || "")}">`)
          + field("File for seeing pictures (mmproj, GGUF)", `<input class="inp mono" data-k="mmproj" value="${esc(m.mmproj || "")}" placeholder="empty: text only">${m.eyes_beside ? `<div class="faint" data-a="eyes" style="margin-top:3px">In the same folder: <span class="mono" style="overflow-wrap:anywhere">${esc(m.eyes_beside.path.split(/[\\/]/).pop())}</span> <button class="btn sm" type="button">Fill in</button><br>Takes about ${m.eyes_beside.needs_gb} GB of graphics memory; the model may write more slowly.</div>` : ""}`)
          + field("Extra flags", `<input class="inp mono" data-k="extra" value="${esc(m.extra || "")}" placeholder="e.g. --temp 0.7">`)}</div>
      <div class="btns"></div><div class="logbox" style="display:none;margin-top:8px"></div>`);
    const draft = M.draft.get(m.id) || {};  // what was typed stays when the list is drawn again
    for (const i of b.querySelectorAll("[data-k]")) {
      if (i.dataset.k in draft) i.value = draft[i.dataset.k];
      i.addEventListener("input", () => { draft[i.dataset.k] = i.value; M.draft.set(m.id, draft); });
    }
    b.querySelector('[data-a="eyes"] button')?.addEventListener("click", () => {
      draft.mmproj = b.querySelector('[data-k="mmproj"]').value = m.eyes_beside.path; M.draft.set(m.id, draft); toast("Press Save to use it");
    });
    const v = k => b.querySelector(`[data-k="${k}"]`).value, bar = b.querySelector(".btns"), log = b.querySelector(".logbox"), plan = b.querySelector('[data-a="plan"]');
    bar.append(button("Save", "btn sm pri", x => {
      const body = poly ? { ctx: +v("ctx"), extra: v("extra").trim() } : { mem: v("mem"), ctx: +v("ctx"), kv: v("kv"), ncmoe: v("mem") === "auto" ? 0 : +v("ncmoe"), draft: v("draft").trim(), mmproj: v("mmproj").trim(), extra: v("extra").trim() };
      if (!poly && m.loras?.length) body.loras = m.loras.map((l, i) => i ? l : { ...l, scale: +v("scale") });
      return change(x, async () => { await api(`/api/engine/models/${m.id}`, { method: "PATCH", body }); M.draft.delete(m.id); toast("Saved"); });
    }));
    if (!poly) bar.append(button("Show the memory plan", "btn sm ghost", async () => {
      try { const r = await api(`/api/engine/models/${m.id}/plan`); plan.textContent = r.plan ? planText(r.plan) : (r.auto ? "No plan: no NVIDIA card or unreadable GGUF – llama.cpp fits the model itself." : "Manual memory: llama.cpp --fit and the fields below decide."); } catch (e) { plan.textContent = e.message; }
    }));
    bar.append(button("Log", "btn sm ghost", async () => { log.style.display = ""; log.textContent = (await api(`/api/engine/models/${m.id}/log`)).log || "(empty)"; log.scrollTop = log.scrollHeight; }));
    bar.append(el("span", "spacer"));
    if (p) bar.append(button("Take out of the picker", "btn sm ghost", x => change(x, () => api(`/api/engine/models/${m.id}`, { method: "PATCH", body: { listed: false } })), "The model and its settings are kept"));
    bar.append(button("Delete the setup", "btn sm ghost danger", x => confirm(`Delete the setup of ${m.name || m.alias}? Its settings are lost; the model file is kept${poly ? " (delete it in New connection › PolyStrata)" : ""}.`)
      && change(x, () => api(`/api/engine/models/${m.id}`, { method: "DELETE" })), "Removes the model from Flintbox; its file is kept"));
    return b;
  }

  // the newest llama.cpp: what is in use, what there is, and one button
  function update() {
    const at = M.box.querySelector("#mLlama"), d = M.llama; if (!at || !d?.supported) return;
    const what = d.kind === "cuda" ? "CUDA build for your NVIDIA card" : "Vulkan build";
    at.innerHTML = d.busy ? '<div class="note">llama.cpp is being downloaded. The models can be used meanwhile.</div>'
      : d.update ? `<div class="quick"><button class="btn pri">${icon("download", 14)} Get llama.cpp ${esc(d.newest)} · ${d.mb} MB</button>
          <div class="faint">${d.faster ? "Faster on your card than the one in use, with the expert cache. " : ""}The newest version, ${what}, from the project's page on GitHub. It knows the newest models. Running models are not disturbed; they use it from their next start.</div>
          ${d.fixed ? '<div class="note" style="margin-top:8px">The folder set below is used first. Empty it to use the downloaded version.</div>' : ""}</div>`
      : d.newest ? `<div class="faint">This is the newest version (${esc(d.newest)}).</div>` : "";
    at.querySelector("button")?.addEventListener("click", async e => {
      e.target.disabled = true;
      try { await api("/api/engine/llama", { method: "POST" }); toast("Downloading llama.cpp"); await window.Hub.watch(); await load(); } catch (er) { e.target.disabled = false; toast(er.message, 8000); }
    });
    if (d.installed.length && !d.busy) at.append(button("Remove the downloaded version", "btn sm ghost", async b => {
      if (!confirm(`Remove llama.cpp ${d.installed[0]}? Flintbox then uses the one from before.`)) return;
      b.disabled = true;
      try { const r = await api("/api/engine/llama", { method: "DELETE" }); toast(`In use now: ${r.source} ${r.version}`, 6000); } catch (er) { toast(er.message, 8000); }
      await load();
    }));
  }

  // ---------------- what holds for all models that run here ----------------
  function memory() {
    const box = M.box.querySelector("#mBody"), head = M.box.querySelector("#mHead"), d = M.engine;
    if (!d) { box.innerHTML = M.error ? `<div class="errbox">${esc(M.error)}</div>` : '<span class="faint">Loading…</span>'; return; }
    const f = d.found || {}, st = d.settings || {}, g = (d.gpus || [])[0];
    const now = () => Object.fromEntries(["mIdle", "mRes", "mKeep", "eDir", "mEvict", "mCache", "mMtp"].map(id => { const e = box.querySelector("#" + id); return [id, e && (id[0] === "e" || ["mIdle", "mRes", "mKeep"].includes(id) ? e.value : e.checked)]; }));
    const typed = M.drawn ? Object.entries(now()).filter(([id, v]) => v != null && v !== M.drawn[id]) : [];  // stays when the list is refreshed
    head.innerHTML = f.server ? `llama.cpp${f.version ? " " + esc(f.version) : ""} · ${f.devices?.length ? "graphics card" : "CPU only"}` : '<span class="badge err">llama.cpp not found</span>';
    box.innerHTML = `<h3>All models that run here</h3>
      <div class="grid2"><div class="field"><label>Stop a model after this many idle minutes (0 = never)</label><input class="inp" id="mIdle" type="number" min="0" step="1" value="${st.idle_unload_min ?? 20}"></div>
        <div class="field"><label class="row" style="gap:6px"><input type="checkbox" id="mEvict" ${st.evict !== false ? "checked" : ""}> Stop idle Flintbox models when a new one needs their VRAM</label></div></div>
      <h3>llama.cpp</h3><p class="faint">With automatic memory Flintbox reads the model's GGUF header and the card's real free VRAM before each start, and decides what goes on the GPU, what stays in RAM (MoE experts first) and how big the KV and prompt caches are. After the start it checks the card again and restarts with more room if it is too full. PolyStrata does this itself.</p>
      ${f.server ? "" : '<div class="errbox">No llama.cpp found. Get the newest one here, or install Ollama, which ships one.</div>'}
      <div id="mLlama" style="margin-bottom:10px"></div>
      <div class="kv">${f.server ? `<span>Runtime</span><span class="mono" style="font-size:12px">${esc(f.server)}</span><span>Source</span><span>${esc(f.source)}${f.version ? ` · ${esc(f.version)}` : ""}</span>
        <span>Device</span><span>${f.devices?.length ? f.devices.map(esc).join("<br>") : '<span class="badge warn">CPU only</span>'}</span><span>Quantizer</span><span>${f.quantize ? '<span class="badge ok">llama-quantize</span>' : '<span class="faint">none – Q8_0 / F16 export only</span>'}</span>
        <span>Features</span><span class="faint">${["--moe-cache-mib", "--cache-ram"].map(x => (d.features || []).includes(x) ? `<span class="badge ok">${x}</span>` : `<span class="badge">${x} not available</span>`).join(" ")}</span>` : ""}
        <span>GPU</span><span>${g ? `${esc(g.name)} · ${g.free_mib} of ${g.total_mib} MiB free${g.display ? " · drives a display" : ""}` : '<span class="faint">no NVIDIA card found – llama.cpp fits the model itself</span>'}</span>
        <span>RAM</span><span>${d.ram ? `${d.ram.available_gb} of ${d.ram.total_gb} GB free` : ""}</span></div>
      <div class="grid2" style="margin-top:10px">
        <div class="field"><label>VRAM to keep free (MiB, empty = automatic: 512 with a display, else 256)</label><input class="inp" id="mRes" type="number" min="0" step="64" value="${st.vram_reserve_mib ?? ""}"></div>
        <div class="field"><label>RAM to leave for your programs (GB)</label><input class="inp" id="mKeep" type="number" min="0" step="0.5" value="${st.ram_keep_gib ?? 4}"></div></div>
      <label class="row" style="gap:6px"><input type="checkbox" id="mCache" ${st.moe_cache !== false ? "checked" : ""}> Use spare VRAM as a cache for MoE experts kept in RAM (CUDA)</label>
      <label class="row" style="gap:6px"><input type="checkbox" id="mMtp" ${st.mtp !== false ? "checked" : ""}> Draft with the model's own prediction layer (MTP) when it has one</label>
      <div class="btns"><button class="btn sm pri" id="mSave">Save</button></div>
      <div class="field" style="margin-top:14px"><label>llama.cpp folder (optional, found automatically)</label><div class="row" style="gap:6px"><input class="inp mono" id="eDir" value="${esc(S.cfg.engine?.llama_dir || "")}"><button class="btn sm" id="eDirS">Save and search again</button></div></div>`;
    update();
    const q = s => box.querySelector(s);
    M.drawn = now();
    for (const [id, v] of typed) if (q("#" + id)) typeof v === "boolean" ? q("#" + id).checked = v : q("#" + id).value = v;
    const put = async (btn, body) => {
      btn.disabled = true;
      try { M.engine = await api("/api/engine/settings", { method: "PUT", body }); S.cfg = await api("/api/config"); toast("Saved"); M.drawn = null; list(); memory(); } catch (e) { btn.disabled = false; toast(e.message, 6000); }
    };
    q("#mSave").onclick = e => put(e.target, { vram_reserve_mib: q("#mRes").value, ram_keep_gib: q("#mKeep").value, idle_unload_min: q("#mIdle").value, evict: q("#mEvict").checked, moe_cache: q("#mCache").checked, mtp: q("#mMtp").checked });
    q("#eDirS").onclick = e => put(e.target, { llama_dir: q("#eDir").value.trim() });
  }

  const tooOld = e => /Get the newest one in Settings/.test(e.message);
  return { draw, refresh, rows, runs, tooOld, planText, onCpu };
})();
