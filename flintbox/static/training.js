// Flintbox Model Builder › Adapt a model: QLoRA / LoRA / DoRA / full fine-tuning / continued pretraining / DPO / ORPO on
// an existing open-weight model, with data from Flintbox Data Prep. Where it runs: the Windows or the WSL (Linux)
// training environment. A training assistant (Flintbox's own model, fixed instructions) helps choose.
window.Train = (() => {
  const T = { meta: null, be: null, f: null, filt: null, models: [], folders: [], jobs: [], sel: null, timer: null, asst: null, gpuUsers: [] };
  const root = () => $("#trainRoot");
  const GGUF_Q = ["Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "F16"];
  const SINCE = [[0, "any time"], [3, "last 3 months"], [6, "last 6 months"], [12, "last year"], [24, "last 2 years"]];
  const SORTS = [["downloads", "most downloaded"], ["trending", "trending"], ["new", "newest"], ["likes", "most liked"]];
  const num = n => n >= 1e9 ? (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "K" : String(n);
  const clone = o => JSON.parse(JSON.stringify(o));
  const M = id => T.meta.methods.find(m => m.id === id) || T.meta.methods[0];

  // the value is the bare name wsl.exe knows: without it the browser would send the whole label
  const distroOptions = l => l.distros.map(d => `<option value="${esc(d)}" ${d === l.distro ? "selected" : ""}>${esc(d)}${d === l.own ? " (Flintbox's own)" : ""}</option>`).join("");

  // the same estimate as adapt.vram_gb (GB of VRAM for one training run)
  const BITS4 = ["qlora", "continued", "dpo", "orpo"];  // methods whose default is a 4-bit base model (adapt.METHODS)
  function vramGb(method, pB, four, seq = 2048, liger = false) {
    const q = four == null ? BITS4.includes(method) : !!four;
    let act = 0.6 + 0.5 * seq / 1024 * Math.max(0.5, Math.sqrt(pB));
    const w = method === "full" ? pB * 6.2 : pB * (q ? 0.75 : 2.05) + 0.25;
    if (method === "dpo" || method === "orpo") act = act * 2 + 1.4 * seq / 1024;
    if (method === "continued") act += 2.8 * seq / 1024;
    if (liger) act *= 0.6;
    return Math.round((w + act + 0.7 + 1e-9) * 10) / 10;
  }
  const paramsOf = (id, known) => { if (known) return +known; const m = String(id).match(/(?<![\d.])(\d+(?:\.\d+)?)\s*([bBmM])(?![a-zA-Z])/); return m ? parseFloat(m[1]) / (/m/i.test(m[2]) ? 1000 : 1) : null; };
  // the rented machine that trains, null: this computer
  const rented = () => (T.f?.machine && window.Machines?.byId(T.f.machine)) || null;
  const vram = () => rented() ? window.Machines.vram(rented()) : T.meta?.gpu?.vram_gb || 0;
  const fitBadge = gb => { const v = vram(); if (!v) return `<span class="badge warn">~${gb} GB${rented() ? "" : " · CPU only"}</span>`; return gb <= Math.min(v * 0.92, v - 0.6) ? `<span class="badge ok">~${gb} GB</span>` : gb <= v ? `<span class="badge warn">~${gb} GB · tight</span>` : `<span class="badge err">~${gb} GB · too big</span>`; };
  const four = () => T.f.method === "qlora" ? true : T.f.method === "full" ? false : !!T.f.load_in_4bit;
  const ligerOn = () => !!T.f.liger && !rented() && T.be?.backend === "wsl";

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>Adapt a model</h1><p class="lead">Teach an existing open-weight model your domain, your style or your preferences. Choose the method, the base model and a folder prepared in Flintbox Data Prep; the result is a LoRA adapter and a standalone GGUF for llama.cpp and Ollama.</p>
        <div class="bld-grid"><div class="bld-main">
          <div class="card" id="tWhere"></div>
          <div class="card" id="tEnv"><span class="muted">Checking the training environment…</span></div>
          <h2>1 · Method</h2><div id="tMethod"></div>
          <h2>2 · Base model</h2><div class="card" id="tBase"></div>
          <h2>3 · Training data</h2><div class="card" id="tData"></div>
          <h2>4 · Settings</h2><div class="card" id="tSet"></div>
          <h2>5 · Output</h2><div class="card" id="tOut"></div>
          <div class="card bld-go" id="tGo"></div>
          <h2>Runs</h2><div id="tJobs"></div><div id="tJob" style="margin-top:12px"></div>
        </div><aside class="bld-side"><div class="card" id="tChat"></div></aside></div>`;
      T.meta = await api("/api/adapt/meta");
      const saved = JSON.parse(localStorage.getItem("flintbox.adapt.form") || "null");
      T.f = { ...clone(T.meta.defaults[saved?.method || "qlora"]), ...(saved || {}) };
      T.filt = { q: "", pmin: 0, pmax: 0, since: 0, family: "", license: "", sort: "downloads", chat: true, fits: true, official: true, ...(JSON.parse(localStorage.getItem("flintbox.adapt.filter") || "null") || {}) };
      const pend = localStorage.getItem("flintbox.adapt.pending");
      if (pend) { localStorage.removeItem("flintbox.adapt.pending"); if (pend !== T.f.method) T.f = { ...clone(T.meta.defaults[pend]), name: T.f.name, base_model: T.f.base_model, params_b: T.f.params_b, gguf_quant: T.f.gguf_quant, output_root: T.f.output_root }; }
      await window.Machines.load().catch(() => {});
      if (T.f.machine && !rented()) T.f.machine = "";  // it was removed from the list
      drawAll();
      drawEnv();
      searchModels();
    }
    await drawJobs();
    if (!T.timer) T.timer = setInterval(tick, 2500);
  }
  async function tick() {
    if (S.view !== "training") return;
    const running = T.jobs.some(j => j.status === "running");
    if (!running && !(T.sel && T.selRunning)) return;
    await drawJobs();
    if (T.sel) await drawJob(T.sel, true);
    if (!T.jobs.some(j => j.status === "running")) drawEnv();
  }
  function persist() { localStorage.setItem("flintbox.adapt.form", JSON.stringify(T.f)); localStorage.setItem("flintbox.adapt.filter", JSON.stringify(T.filt)); }
  function drawAll() { drawWhere(); drawMethod(); drawBase(); drawData(); drawSet(); drawOut(); drawGo(); drawChat(); }

  // ---------------- this computer or a rented machine ----------------
  function drawWhere() {
    const box = $("#tWhere"), m = rented(), all = window.Machines.all(), f = T.f;
    box.innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><b>Train on</b><select class="inp" id="twSel" style="width:auto"><option value="">this computer</option>${all.map(x => `<option value="${esc(x.id)}" ${m?.id === x.id ? "selected" : ""}>${esc(x.name)}${window.Machines.gpuText(x) ? ` · ${esc(window.Machines.gpuText(x))}` : ""}</option>`).join("")}</select>
        <span class="spacer"></span><button class="btn sm" id="twMan">${icon("sliders", 13)} Rented machines…</button></div>
      ${m ? `<div class="faint" style="margin-top:8px">${esc(window.Machines.limitText(m))}</div>
        <div class="row" style="gap:16px;margin-top:8px;flex-wrap:wrap"><label class="switch"><input type="checkbox" id="twSend" ${f.send_data ? "checked" : ""}><span class="tr"></span>Send the training data to this machine</label>
          <label class="switch" title="The merged model of a 32B model is over 60 GB: bringing it home takes long, and the machine costs money meanwhile"><input type="checkbox" id="twAd" ${f.bring === "adapter" ? "checked" : ""}><span class="tr"></span>Bring only the adapter home (no standalone GGUF)</label></div>
        <div class="faint">Only the examples of the chosen folder are sent, not its sources. They are deleted there when the results are home.</div>` : ""}`;
    $("#tEnv").style.display = m ? "none" : "";
    $("#twSel").onchange = e => { f.machine = e.target.value; f.send_data = false; persist(); drawWhere(); drawSet(); drawChosen(); drawGo(); searchModels(); };
    $("#twMan").onclick = () => window.Machines.open(() => { if (T.f.machine && !rented()) T.f.machine = ""; persist(); drawWhere(); drawChosen(); drawModels(); drawGo(); });
    $("#twSend")?.addEventListener("change", e => { f.send_data = e.target.checked; persist(); drawGo(); });
    $("#twAd")?.addEventListener("change", e => { f.bring = e.target.checked ? "adapter" : ""; persist(); });
  }

  // ---------------- training environment: Windows or WSL ----------------
  async function drawEnv(deep) {
    const box = $("#tEnv");
    if (deep) box.querySelector("#envWslCheck")?.setAttribute("disabled", "");
    T.be = await api(`/api/train/backend${deep ? "?deep=true" : ""}`).catch(e => ({ error: e.message }));
    const b = T.be, w = b.windows || {}, l = b.wsl || {};
    if (b.error) { box.innerHTML = `<div class="errbox">${esc(b.error)}</div>`; return; }
    const winReady = w.installed && w.torch && w.transformers && w.peft;
    const wslReady = l.installed && l.torch;
    const cur = b.backend;
    box.innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><b>Training environment</b>
        <div class="seg" id="envSeg" title="Which environment trains"><button data-b="windows" class="${cur === "windows" ? "on" : ""}">${w.installed ? "● " : ""}Windows</button><button data-b="wsl" class="${cur === "wsl" ? "on" : ""}" ${l.available ? "" : "disabled title='WSL is not available on this PC'"}>${l.distros?.includes(l.own) ? "● " : ""}WSL (Linux)</button></div>
        ${w.installed && l.distros?.includes(l.own) ? '<span class="faint">both installed – choose which one trains</span>' : ""}
        <span class="spacer"></span><span class="faint">${w.gpu?.name ? `${esc(w.gpu.name)} · ${w.gpu.vram_gb} GB VRAM` : "no NVIDIA GPU found"}</span></div>
      ${cur === "windows" ? `<div class="row" style="gap:8px;margin-top:10px;flex-wrap:wrap"><span class="badge ${winReady ? "ok" : w.installed ? "warn" : "err"}">${winReady ? "ready" : w.installed ? "incomplete" : "not installed"}</span>
          ${w.installed ? `<span class="faint">PyTorch ${esc(w.torch || "–")} ${w.cuda ? "· CUDA" : "· CPU only"} · 4-bit ${w.bitsandbytes ? "available" : "not available"} · <span class="mono">${esc(w.path || "")}</span></span>` : ""}</div>
        ${w.error ? `<div class="faint" style="margin-top:4px">${esc(String(w.error).slice(-200))}</div>` : ""}
        <div class="btns" style="margin-top:8px"><button class="btn sm ${winReady ? "" : "pri"}" id="envCuda">${w.installed ? "Reinstall" : "Install"} – NVIDIA GPU (~6 GB)</button><button class="btn sm ghost" id="envCpu">CPU only (~1 GB)</button><button class="ibtn" id="envRe" title="Check again">${icon("refresh", 14)}</button></div>`
      : `<div class="row" style="gap:8px;margin-top:10px;flex-wrap:wrap">${l.distros?.length ? `<span class="faint">Distribution</span><select class="inp" id="envDistro" style="width:auto">${distroOptions(l)}</select>
          ${"installed" in l ? `<span class="badge ${wslReady ? "ok" : "err"}">${wslReady ? "ready" : "not set up"}</span>${wslReady ? `<span class="faint">PyTorch ${esc(l.torch)} ${l.cuda ? `· CUDA · ${esc(l.gpu || "")}` : "· no GPU seen"} · Liger kernels ${l.liger_kernel ? "on" : "off"} · <span class="mono">${esc(l.path || "")}</span></span>` : ""}` : `<span class="faint">not checked yet</span>`}
          <button class="btn sm" id="envWslCheck">${icon("refresh", 13)} Check</button>` : `<span class="faint">No Linux distribution yet.</span>`}</div>
        ${l.error ? `<div class="errbox" style="margin-top:6px">${esc(l.error)}</div>` : ""}
        ${l.distros?.includes(l.own) ? `<div class="btns" style="margin-top:8px"><button class="btn sm ${wslReady ? "" : "pri"}" id="envWsl">${wslReady ? "Reinstall" : "Set up"} in ${esc(l.distro || l.own)} – NVIDIA GPU (~6 GB)</button></div>`
        : `<div class="field" style="margin-top:8px"><label>Flintbox's own Linux: Ubuntu 24.04 as the separate distribution “${esc(l.own || "FlintboxTrain")}” – your other distributions are not touched</label>
            <div class="row" style="gap:6px"><span class="faint">Store it in</span><input class="inp mono grow" id="envLoc" value="${esc(T.wslLoc || l.location || "")}"><button class="btn sm" id="envLocPick">${icon("folder", 13)} Choose</button></div>
            <div class="faint">Its disk grows with the environment (~6 GB) and the models trained in it – a drive with plenty of space is best.</div></div>
          <div class="btns" style="margin-top:6px"><button class="btn sm pri" id="envWslNew">Install Ubuntu and set up – NVIDIA GPU (~7 GB)</button>${l.distros?.length ? `<button class="btn sm ghost" id="envWsl">Use “${esc(l.distro)}” instead</button>` : ""}</div>`}`}
      <details class="insp-help" style="margin-top:8px"><summary>Windows or WSL?</summary>Both train the same way and write to the same folders. With room to spare in the VRAM they are about as fast. <b>Near the VRAM limit WSL is many times faster</b>: Windows silently moves part of the GPU memory into shared system memory (measured on an RTX 3060 6 GB with Qwen3-4B QLoRA: 35.8 s per step on Windows, 1.0 s in WSL). In WSL the optional Liger kernels can also save 16–19 % VRAM (slower). The inspector and the test bench always use the Windows environment.</details>`;
    box.querySelectorAll("#envSeg button").forEach(x => x.onclick = async () => { if (x.disabled) return; try { await api("/api/train/backend", { method: "POST", body: { backend: x.dataset.b, distro: l.distro || "" } }); await drawEnv(x.dataset.b === "wsl"); drawSet(); drawModels(); drawChosen(); drawGo(); } catch (e) { toast(e.message, 6000); } });
    const inst = async body => { try { const j = await api("/api/train/env/install", { method: "POST", body }); T.sel = j.id; await drawJobs(); drawJob(j.id); toast("Installation started – see the log below"); } catch (err) { toast(err.message, 6000); } };
    $("#envCuda")?.addEventListener("click", () => inst({ variant: "cuda" }));
    $("#envCpu")?.addEventListener("click", () => inst({ variant: "cpu" }));
    $("#envRe")?.addEventListener("click", () => api("/api/train/env?force=true").then(() => drawEnv()));
    $("#envWsl")?.addEventListener("click", () => inst({ variant: "cuda", backend: "wsl", distro: $("#envDistro")?.value || l.distro || "" }));
    $("#envWslNew")?.addEventListener("click", () => inst({ variant: "cuda", backend: "wsl", distro: l.own, location: $("#envLoc").value.trim() }));
    $("#envLoc")?.addEventListener("input", e => { T.wslLoc = e.target.value; });
    $("#envLocPick")?.addEventListener("click", async () => { const p = await window.MyModels.pickFolder($("#envLoc").value || ""); if (p) { T.wslLoc = p; $("#envLoc").value = p; } });
    $("#envWslCheck")?.addEventListener("click", () => drawEnv(true));
    $("#envDistro")?.addEventListener("change", async e => { await api("/api/train/backend", { method: "POST", body: { backend: "wsl", distro: e.target.value } }); drawEnv(true); });
  }

  // ---------------- 1 · method ----------------
  function drawMethod() {
    const f = T.f;
    $("#tMethod").innerHTML = `<div class="mb-methods">${T.meta.methods.map(m => `<button class="card bld-mode ${m.top ? "mb-top" : ""} ${f.method === m.id ? "on" : ""}" data-m="${m.id}"><b>${esc(m.label)}${m.top ? ' <span class="badge acc">most used</span>' : ""}</b><span class="faint">${esc(m.desc)}</span><span class="mb-tag">${{ chat: "chat examples", text: "clean text", preference: "preference pairs" }[m.data]}${m.adapter ? " · adapter" : " · all weights"}</span></button>`).join("")}</div>
      <div class="faint" style="margin-top:8px">Want a brand-new small model instead? <a href="#" id="tToBuild">New model</a> – inherit layers, distill or train from scratch.</div>`;
    $("#tMethod").querySelectorAll("[data-m]").forEach(b => b.onclick = () => setMethod(b.dataset.m));
    $("#tToBuild").onclick = e => { e.preventDefault(); showView("builder"); };
  }
  function setMethod(id) {
    const keep = { name: T.f.name, base_model: T.f.base_model, params_b: T.f.params_b, data_dir: M(id).data === M(T.f.method).data ? T.f.data_dir : "", gguf_quant: T.f.gguf_quant, output_root: T.f.output_root, machine: T.f.machine, send_data: T.f.send_data, bring: T.f.bring };
    T.f = { ...clone(T.meta.defaults[id]), ...keep };
    persist(); drawAll(); drawModels();
  }

  // ---------------- 2 · base model: search with filters ----------------
  function drawBase() {
    const fl = T.filt, fam = T.meta.families;
    $("#tBase").innerHTML = `<div class="mb-filters">
        <input class="inp grow" id="mfQ" placeholder="Search Hugging Face (qwen3, gemma, llama, phi…)" value="${esc(fl.q)}">
        <span class="faint">size</span><input class="inp" id="mfMin" type="number" min="0" step="0.5" placeholder="min" value="${fl.pmin || ""}" style="width:70px"><span class="faint">–</span><input class="inp" id="mfMax" type="number" min="0" step="0.5" placeholder="max" value="${fl.pmax || ""}" style="width:70px"><span class="faint">B</span>
        <select class="inp" id="mfSince" title="Released on Hugging Face">${SINCE.map(([v, l]) => `<option value="${v}" ${+fl.since === v ? "selected" : ""}>released: ${l}</option>`).join("")}</select>
        <select class="inp" id="mfFam"><option value="">any family</option>${Object.entries(fam).map(([k, v]) => `<option value="${k}" ${fl.family === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
        <select class="inp" id="mfLic"><option value="">any licence</option>${T.meta.licenses.map(l => `<option ${fl.license === l ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
        <select class="inp" id="mfSort">${SORTS.map(([v, l]) => `<option value="${v}" ${fl.sort === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="row" style="gap:16px;margin:8px 0;flex-wrap:wrap"><label class="switch"><input type="checkbox" id="mfChat" ${fl.chat ? "checked" : ""}><span class="tr"></span>Chat / instruct models only</label>
        <label class="switch"><input type="checkbox" id="mfFits" ${fl.fits ? "checked" : ""}><span class="tr"></span>Fits my GPU with this method</label>
        <label class="switch" title="Only the original publishers (Qwen, meta-llama, google, microsoft, mistralai, HuggingFaceTB, ibm-granite…) – not the many re-uploads and fine-tunes of others"><input type="checkbox" id="mfOff" ${fl.official ? "checked" : ""}><span class="tr"></span>Official releases only</label><span class="faint" id="mfCount"></span></div>
      <div class="mb-models" id="mfList"><span class="faint">Searching…</span></div>
      <div class="row" style="gap:6px;margin-top:10px"><input class="inp mono grow" id="mfOwn" placeholder="…or a Hugging Face ID / local model folder" value="${esc(T.meta.models_own || "")}"><button class="btn sm" id="mfOwnUse">Use</button><button class="btn sm" id="mfDir">${icon("folder", 13)} Folder…</button></div>
      <div class="mb-chosen" id="mfChosen"></div>`;
    let t;
    const re = (k, v, now) => { T.filt[k] = v; persist(); clearTimeout(t); t = setTimeout(searchModels, now ? 0 : 450); };
    $("#mfQ").oninput = e => re("q", e.target.value.trim());
    $("#mfMin").oninput = e => re("pmin", +e.target.value || 0);
    $("#mfMax").oninput = e => re("pmax", +e.target.value || 0);
    $("#mfSince").onchange = e => re("since", +e.target.value, true);
    $("#mfFam").onchange = e => re("family", e.target.value, true);
    $("#mfLic").onchange = e => re("license", e.target.value, true);
    $("#mfSort").onchange = e => re("sort", e.target.value, true);
    $("#mfChat").onchange = e => re("chat", e.target.checked, true);
    $("#mfFits").onchange = e => { T.filt.fits = e.target.checked; persist(); searchModels(); };
    $("#mfOff").onchange = e => re("official", e.target.checked, true);
    const own = v => { if (!v) return; T.f.base_model = v; T.f.params_b = paramsOf(v); persist(); drawModels(); drawChosen(); drawGo(); };
    $("#mfOwnUse").onclick = () => own($("#mfOwn").value.trim());
    $("#mfOwn").onkeydown = e => { if (e.key === "Enter") own(e.target.value.trim()); };
    $("#mfDir").onclick = async () => { const p = await window.MyModels.pickFolder(""); if (p) { $("#mfOwn").value = p; own(p); } };
    drawChosen();
  }
  async function searchModels() {
    const fl = T.filt, list = $("#mfList"); if (!list) return;
    const maxFit = fl.fits && vram() ? fitMax() : 0;
    const pmax = fl.pmax && maxFit ? Math.min(fl.pmax, maxFit) : fl.pmax || maxFit;
    const qs = new URLSearchParams({ q: fl.q, sort: fl.sort, pmin: fl.pmin || 0, pmax: pmax ? pmax.toFixed(2) : 0, since: fl.since, family: fl.family, license: fl.license, chat: fl.chat, official: !!fl.official, limit: 80 });
    list.innerHTML = '<span class="faint">Searching…</span>';
    const key = qs.toString(); T.lastQ = key;
    try { const r = await api(`/api/adapt/models?${key}`); if (T.lastQ !== key) return; T.models = r; }
    catch (e) { list.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    $("#mfCount").textContent = `${T.models.length} models${maxFit ? ` · up to ${maxFit.toFixed(1)}B fit ${vram()} GB with ${M(T.f.method).label}` : ""}`;
    drawModels();
  }
  function fitMax() {  // the largest model (B) whose estimate fits the GPU with the chosen method
    let lo = 0.05, hi = 80;
    for (let i = 0; i < 30; i++) { const mid = (lo + hi) / 2; if (vramGb(T.f.method, mid, four(), T.f.max_seq_len, ligerOn()) <= Math.min(vram() * 0.92, vram() - 0.6)) lo = mid; else hi = mid; }
    return lo;
  }
  function drawModels() {
    const list = $("#mfList"); if (!list) return;
    if (!T.models.length) { list.innerHTML = '<span class="faint">No model matches – loosen the filters, or type an ID below.</span>'; return; }
    list.innerHTML = `<div class="mb-mrow head"><span></span><span>Model</span><span>Size</span><span>Released</span><span>Downloads</span><span>Training VRAM</span></div>` +
      T.models.map((m, i) => { const p = paramsOf(m.id, m.params_b), gb = p ? vramGb(T.f.method, p, four(), T.f.max_seq_len, ligerOn()) : null;
        return `<label class="mb-mrow ${T.f.base_model === m.id ? "on" : ""}" data-i="${i}"><input type="radio" name="mfm" ${T.f.base_model === m.id ? "checked" : ""}>
          <span class="mono" title="${esc(m.id)}">${esc(m.id)}${m.gated ? ' <span class="badge warn" title="Accept the licence on Hugging Face and add an HF token">gated</span>' : ""}</span>
          <span>${p ? p + "B" : "?"}</span><span class="faint">${esc(m.released || "")}</span><span class="faint">${num(m.downloads || 0)}</span><span>${gb ? fitBadge(gb) : '<span class="faint">?</span>'}</span></label>`; }).join("");
    list.querySelectorAll("[data-i]").forEach(r => r.querySelector("input").onchange = () => { const m = T.models[+r.dataset.i]; T.f.base_model = m.id; T.f.params_b = paramsOf(m.id, m.params_b); persist(); list.querySelectorAll(".mb-mrow").forEach(x => x.classList.toggle("on", x === r)); drawChosen(); drawGo(); });
  }
  function drawChosen() {
    const box = $("#mfChosen"); if (!box) return;
    const f = T.f, p = paramsOf(f.base_model, f.params_b);
    box.innerHTML = f.base_model ? `<b>Base model:</b> <span class="mono">${esc(f.base_model)}</span>${p ? ` · ${p}B · training needs ${fitBadge(vramGb(f.method, p, four(), f.max_seq_len, ligerOn()))} with ${esc(M(f.method).label)}${vram() ? ` (GPU: ${vram()} GB)` : ""}` : " · size unknown"}` : '<span class="faint">Choose a base model above.</span>';
  }

  // ---------------- 3 · data ----------------
  async function drawData() {
    const f = T.f, m = M(f.method), need = T.meta.data_type[f.method];
    T.folders = await api(`/api/dataprep/folders?suits=${need}`).catch(() => []);
    const cur = f.data_dir && !T.folders.some(x => x.dir === f.data_dir) ? await api("/api/dataprep/inspect", { method: "POST", body: { dir: f.data_dir, suits: need } }).catch(e => ({ dir: f.data_dir, error: e.message })) : T.folders.find(x => x.dir === f.data_dir);
    const all = cur && !T.folders.some(x => x.dir === cur.dir) ? [cur, ...T.folders] : T.folders;
    const fmt = { chat: "chat examples", text: "clean text", preference: "preference pairs" }[m.data];
    const ds = T.meta.datasets || [];
    $("#tData").innerHTML = `<div class="field"><label>Data Prep folder <span class="faint">(${esc(m.label)} learns from ${fmt})</span></label>
        <div class="row" style="gap:6px;flex-wrap:wrap"><select class="inp grow" id="tdF"><option value="">none</option>${all.map(x => `<option value="${esc(x.dir)}" ${x.dir === f.data_dir ? "selected" : ""}>${esc(x.name || x.dir.split(/[\\/]/).pop())}${x.error ? "" : ` · ${countTxt(x, m.data)} · ${ago(x.created)}`}</option>`).join("")}</select>
          <button class="btn sm" id="tdPick">${icon("folder", 13)} Choose folder</button><button class="btn sm ghost" id="tdPrep">${icon("layers", 13)} Open Flintbox Data Prep</button></div>
        <div class="faint" style="margin-top:4px">${cur ? (cur.error ? `<span class="badge err">cannot use it</span> ${esc(cur.error)}` : `<span class="mono" style="font-size:12px;word-break:break-all">${esc(cur.dir)}</span><br>${countTxt(cur, m.data)}${cur.model ? ` · written by ${esc(cur.model)}` : ""}`) : T.folders.length ? "Choose the folder to learn from." : `No finished folder with ${fmt} yet: prepare one in Flintbox Data Prep (training type ${esc(m.label === "ORPO" ? "Preference tuning" : m.label)}).`}</div></div>
      ${m.data === "chat" && ds.length ? `<details ${f.dataset ? "open" : ""}><summary class="faint">Datasets kept from Flintbox LoRA (${ds.length})</summary><div class="field" style="margin-top:6px"><select class="inp" id="tdDs"><option value="">none</option>${ds.map(d => `<option value="${esc(d.name)}" ${f.dataset === d.name ? "selected" : ""}>${esc(d.name)} · ${d.examples} examples</option>`).join("")}</select><div class="faint">Used only when no Data Prep folder is chosen.</div></div></details>` : ""}`;
    $("#tdF").onchange = e => { f.data_dir = e.target.value; persist(); drawData(); drawGo(); };
    $("#tdPick").onclick = async () => { const p = await window.MyModels.pickFolder(f.data_dir || ""); if (p) { f.data_dir = p; persist(); drawData(); drawGo(); } };
    $("#tdPrep").onclick = () => launchApp("dataprep");
    $("#tdDs")?.addEventListener("change", e => { f.dataset = e.target.value; persist(); drawGo(); });
    drawGo();
  }
  function countTxt(x, kind) {
    const c = x.counts || {};
    if (kind === "chat") return `${((c.chat_train || 0) + (c.chat_eval || 0)).toLocaleString()} chat examples`;
    if (kind === "preference") return `${((c.pref_train || 0) + (c.pref_eval || 0)).toLocaleString()} preference pairs`;
    return `${(x.docs || 0).toLocaleString()} documents · ~${num(x.tokens_est || 0)} tokens`;
  }

  // ---------------- 4 · settings ----------------
  function drawSet() {
    const f = T.f, m = M(f.method);
    const fld = (k, label, step = "1", hint = "") => `<div class="field"><label>${label}</label><input class="inp" data-k="${k}" type="number" step="${step}" value="${f[k] ?? ""}">${hint ? `<div class="faint">${hint}</div>` : ""}</div>`;
    $("#tSet").innerHTML = `<div class="grid4">${fld("epochs", "Epochs", "0.5", "1–3 is usual")}${fld("learning_rate", "Learning rate", "0.00001")}${fld("max_seq_len", "Max. sequence (tokens)", "128")}${fld("max_steps", "Max. steps", "10", "0 = by epochs")}
        ${fld("batch_size", "Batch")}${fld("grad_accum", "Gradient accumulation")}
        ${m.adapter ? fld("lora_r", "LoRA rank (r)", "1", "8–32") + fld("lora_alpha", "LoRA alpha", "1", "usually 2 × rank") : ""}
        ${f.method === "dpo" ? fld("beta", "DPO beta", "0.05", "how far from the base model it may move (0.1)") : ""}${f.method === "orpo" ? fld("orpo_lambda", "ORPO lambda", "0.05", "weight of the preference part (0.1)") : ""}</div>
      <div class="row" style="flex-wrap:wrap;gap:18px;margin:2px 0 10px">
        ${m.adapter && f.method !== "qlora" ? `<label class="switch"><input type="checkbox" id="s4" ${f.load_in_4bit ? "checked" : ""}><span class="tr"></span>4-bit base model (QLoRA-style, less VRAM)</label>` : ""}
        ${m.adapter ? `<label class="switch" title="Scales the adapter by alpha/√r instead of alpha/r – keeps higher ranks stable"><input type="checkbox" id="sRs" ${f.use_rslora ? "checked" : ""}><span class="tr"></span>rsLoRA</label>` : ""}
        ${m.data === "chat" ? `<label class="switch"><input type="checkbox" id="sAo" ${f.assistant_only_loss !== false ? "checked" : ""}><span class="tr"></span>Learn the answers only</label>` : ""}
        <label class="switch"><input type="checkbox" id="sTrc" ${f.trust_remote_code ? "checked" : ""}><span class="tr"></span>trust_remote_code</label>
        ${T.be?.backend === "wsl" && !rented() ? `<label class="switch" title="Fused Triton kernels (RMSNorm, SwiGLU, cross-entropy). Measured on an RTX 3060 6 GB: 16–19 % less VRAM, but 1.6–2.5× slower – turn it on only when a model does not fit otherwise."><input type="checkbox" id="sLig" ${f.liger ? "checked" : ""}><span class="tr"></span>Save VRAM with the Liger kernels (slower)</label>` : ""}</div>
      <div class="field"><label>Test prompt at the end <span class="faint">(empty: the first evaluation question of the data)</span></label><input class="inp" id="sTest" value="${esc(f.test_prompt || "")}"></div>`;
    $("#tSet").querySelectorAll("[data-k]").forEach(i => i.oninput = () => { f[i.dataset.k] = +i.value; persist(); if (i.dataset.k === "max_seq_len") { drawModels(); drawChosen(); } });
    $("#s4")?.addEventListener("change", e => { f.load_in_4bit = e.target.checked; persist(); drawModels(); drawChosen(); });
    $("#sRs")?.addEventListener("change", e => { f.use_rslora = e.target.checked; persist(); });
    $("#sAo")?.addEventListener("change", e => { f.assistant_only_loss = e.target.checked; persist(); });
    $("#sTrc").onchange = e => { f.trust_remote_code = e.target.checked; persist(); };
    $("#sLig")?.addEventListener("change", e => { f.liger = e.target.checked; persist(); drawModels(); drawChosen(); });
    $("#sTest").oninput = e => { f.test_prompt = e.target.value; persist(); };
  }

  // ---------------- 5 · output + start ----------------
  function drawOut() {
    const f = T.f;
    $("#tOut").innerHTML = `<div class="grid2"><div class="field"><label>Name</label><input class="inp" id="oName" value="${esc(f.name)}"></div>
        <div class="field"><label>GGUF quantization</label><select class="inp" id="oQ">${GGUF_Q.map(x => `<option ${x === f.gguf_quant ? "selected" : ""}>${x}</option>`).join("")}</select></div></div>
      <div class="field"><label>Save to</label><div class="row" style="gap:6px"><span class="mono grow" id="oRoot" style="font-size:12px;word-break:break-all">${esc(f.output_root || T.meta.output_root || "default (~/.flintbox/train/jobs)")}</span><button class="btn sm" id="oPick">${icon("folder", 13)} Choose</button></div></div>
      <label class="switch"><input type="checkbox" id="oMerged" ${f.keep_merged ? "checked" : ""}><span class="tr"></span>Also keep the merged weights (safetensors)</label>`;
    $("#oName").oninput = e => { f.name = e.target.value; persist(); };
    $("#oQ").onchange = e => { f.gguf_quant = e.target.value; persist(); };
    $("#oMerged").onchange = e => { f.keep_merged = e.target.checked; persist(); };
    $("#oPick").onclick = async () => { const p = await window.MyModels.pickFolder(f.output_root || T.meta.output_root || ""); if (p) { f.output_root = p; persist(); drawOut(); } };
  }
  async function drawGo() {
    const box = $("#tGo"); if (!box) return;
    const f = T.f, miss = !f.base_model ? "Choose a base model." : !f.data_dir && !f.dataset ? "Choose the training data." : rented() && !f.send_data ? "Allow sending the training data to the rented machine (Train on, above)." : "";
    box.innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><button class="btn pri" id="tStart" ${miss ? "disabled" : ""}>${icon("play", 14)} Start ${esc(M(f.method).label)}</button><span class="faint">${miss || `${esc(f.base_model)} · ${esc(M(f.method).label)}${rented() ? ` · on ${esc(rented().name)}` : T.be?.backend === "wsl" ? " · in WSL" : ""}`}</span></div><div id="tGpu"></div>`;
    $("#tStart").onclick = start;
    const p = paramsOf(f.base_model, f.params_b), gb = p ? vramGb(f.method, p, four(), f.max_seq_len, ligerOn()) : 0;
    if (rented()) return;  // the notes below are about this computer's GPU
    if (gb && vram() && T.be?.backend !== "wsl" && gb > vram() * 0.8) box.insertAdjacentHTML("beforeend", `<div class="note" style="margin-top:8px">This run needs ~${gb} GB of the ${vram()} GB. Near the limit, Windows silently moves part of the GPU memory into shared system memory and the training gets many times slower (measured on an RTX 3060 6 GB with Qwen3-4B QLoRA: 35.8 s per step on Windows, 1.0 s in WSL). Train in WSL (Training environment, above), or turn off “CUDA – Sysmem Fallback Policy” in the NVIDIA Control Panel.</div>`);
    const u = await api("/api/builder/gpu").catch(() => ({ users: [] }));
    if (u.users?.length && $("#tGpu")) $("#tGpu").innerHTML = `<div class="note" style="margin-top:8px">In use on the GPU now: ${u.users.map(x => x.own ? esc(x.name) : `${esc(x.name)} (PID ${x.pid}${x.memory && x.memory !== "N/A" ? ", " + esc(x.memory) : ""})`).join(", ")}. The training shares the GPU memory with them – close them for the most room.</div>`;
  }
  async function start(e) {
    e.target.disabled = true;
    try { const j = await api("/api/adapt/start", { method: "POST", body: T.f }); T.sel = j.id; toast("Training started"); await drawJobs(); drawJob(j.id); }
    catch (er) { toast(er.message, 7000); e.target.disabled = false; }
  }

  // ---------------- training assistant (assistant.js: web, images, changes the settings) ----------------
  function drawChat() {
    const c = $("#tChat"); if (!c || T.asst) return;
    T.asst = window.Assistant.mount(c, {
      kind: "adapt", title: "Training assistant",
      intro: "Your Flintbox model with fixed instructions. It reads and changes the settings on this page (every change can be undone), searches base models with the filters, reads the web and looks at images.",
      examples: ["Which method and base model fit my GPU for a Hungarian support assistant?", "Set up QLoRA for the newest Qwen around 4B and my napelem data.", "Is 2 epochs enough for 400 examples?"],
      getState: () => ({ ...T.f, params_b: paramsOf(T.f.base_model, T.f.params_b) }),
      snapshot: () => clone(T.f),
      restore: f => { T.f = f; persist(); drawAll(); drawModels(); },
      apply: patch => {
        if (patch.method && patch.method !== T.f.method && T.meta.methods.some(m => m.id === patch.method)) setMethod(patch.method);
        Object.assign(T.f, patch);
        if (patch.base_model) T.f.params_b = paramsOf(patch.base_model, patch.params_b);
        persist(); drawAll(); drawModels();
      },
    });
  }

  // ---------------- runs ----------------
  const ST = { running: "running", done: "done", failed: "failed", stopped: "stopped", interrupted: "interrupted" };
  async function drawJobs() {
    T.jobs = await api("/api/train/jobs?kind=train,install").catch(() => []);
    const box = $("#tJobs"); if (!box) return;
    box.innerHTML = '<div class="list jobs" id="jobList"></div>';
    const list = $("#jobList");
    if (!T.jobs.length) list.append(el("div", "li", '<span class="muted">No runs yet.</span>'));
    for (const j of T.jobs.slice(0, 15)) {
      const li = el("div", "li" + (T.sel === j.id ? " on" : ""), `<span class="dot ${j.status}"></span><div class="grow"><div class="nm">${esc(j.kind === "install" ? j.name || "Environment install" : j.name || j.id)}</div><div class="faint">${j.kind === "train" ? esc(j.base_model) + " · " : ""}${ago(j.started)}${j.last_loss != null ? ` · loss ${j.last_loss}` : ""}</div></div><span class="badge">${ST[j.status] || j.status}</span>`);
      li.onclick = () => { T.sel = j.id; list.querySelectorAll(".li").forEach(x => x.classList.remove("on")); li.classList.add("on"); drawJob(j.id); };
      list.append(li);
    }
  }
  function chart(metrics) {
    const pts = metrics.filter(m => m.event === "step" && m.loss != null);
    if (pts.length < 2) return `<div class="chart" style="display:grid;place-items:center"><span class="faint">${pts.length ? "The loss curve appears after the first steps" : "No data yet"}</span></div>`;
    const W = 800, H = 180, P = 30, xs = pts.map(p => p.step), ys = pts.map(p => p.loss);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), yr = (y1 - y0) || 1;
    const X = x => P + (x - x0) / ((x1 - x0) || 1) * (W - 2 * P), Y = y => H - P + 8 - (y - y0) / yr * (H - 2 * P);
    const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p.step).toFixed(1)},${Y(p.loss).toFixed(1)}`).join("");
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><line x1="${P}" x2="${W - P}" y1="${H - P + 8}" y2="${H - P + 8}" stroke="var(--line)"/>
      <path d="${d}" fill="none" stroke="var(--text)" stroke-width="1.6" vector-effect="non-scaling-stroke"/>
      <text x="${P}" y="14">${y1.toFixed(3)}</text><text x="${P}" y="${H - 4}">${y0.toFixed(3)}</text><text x="${W - P}" y="${H - 4}" text-anchor="end">step ${x1}</text></svg>`;
  }
  async function drawJob(id, quiet) {
    T.shown = id;
    const j = await api(`/api/train/jobs/${id}`).catch(() => null); if (!j || T.shown !== id) return;  // another run was clicked meanwhile
    T.selRunning = j.status === "running";
    const box = $("#tJob"), m = j.metrics;
    const last = [...m].reverse().find(x => x.event === "step"), data = m.find(x => x.event === "data"), model = m.find(x => x.event === "model"), env = m.find(x => x.event === "env");
    const phase = [...m].reverse().find(x => x.event === "phase"), sample = m.find(x => x.event === "sample");
    const ev = { before: m.find(x => x.event === "eval" && x.when === "before"), after: m.find(x => x.event === "eval" && x.when === "after") };
    const out = j.outputs || {}, meth = j.cfg.method ? M(j.cfg.method).label : "LoRA";
    const usage = [];
    if (j.kind === "train" && out.folder) {
      usage.push(`<div class="kv"><span>Folder</span><span class="mono" style="font-size:12px;word-break:break-all">${esc(out.folder)}</span>
        ${out.gguf ? `<span>Standalone GGUF</span><span class="mono" style="font-size:12px">${esc(out.gguf.split(/[\\/]/).pop())}</span>` : ""}
        ${out["adapter-lora.gguf"] ? '<span>LoRA adapter</span><span class="mono" style="font-size:12px">adapter-lora.gguf · adapter/</span>' : ""}</div>`);
      if (j.cfg.export_error && j.status !== "running") usage.push(`<div class="errbox" style="margin-top:8px">${esc(j.cfg.export_error)}</div>`);
      if ((out.adapter || out.merged) && j.status === "done" && hasView("mymodels")) usage.push(`<div class="btns" style="margin-top:8px"><button class="btn sm pri" id="jMy">${icon("cube", 14)} Open in My models</button><span class="faint">choose the engine and add it to Flintbox there</span></div>`);
    }
    const why = j.status !== "failed" ? "" : [...m].reverse().find(x => x.event === "error")?.message
      || (/OutOfMemoryError|out of memory/i.test(j.log || "") ? "The memory of the graphics card was full. Lower the batch or the max. sequence, or choose a smaller model." : "");
    const evTxt = ev.before && ev.after ? `<span>Evaluation loss</span><span>${ev.before.loss} → <b>${ev.after.loss}</b> <span class="faint">(on examples it did not learn from${ev.after.reward_acc != null ? ` · preference accuracy ${Math.round(ev.after.reward_acc * 100)}%` : ""})</span></span>` : ev.before ? `<span>Evaluation loss</span><span>${ev.before.loss} before training</span>` : "";
    box.innerHTML = `<div class="card"><div class="row"><span class="dot ${j.status}"></span><b>${esc(j.kind === "install" ? j.cfg.name || "Environment install" : j.cfg.name || j.id)}</b><span class="badge">${ST[j.status] || j.status}</span>${j.kind === "train" ? `<span class="badge acc">${esc(meth)}</span>${j.cfg.backend === "wsl" ? '<span class="badge">WSL</span>' : j.cfg.machine ? `<span class="badge">on ${esc(j.cfg.machine_name || "a rented machine")}</span>` : ""}` : ""}${phase && j.status === "running" ? `<span class="faint">${esc(phase.phase)}</span>` : ""}<span class="spacer"></span>${j.status === "running" ? '<button class="btn sm danger" id="jStop">Stop</button>' : ""}${j.resumable ? `<button class="btn sm pri" id="jResume" ${j.cfg.machine ? 'data-rented="1" title="Looks after the run again when it still goes on there; otherwise from the last checkpoint. For another machine, change the address under Rented machines first."' : 'title="From the last checkpoint: the steps before it are not trained again"'}>${icon("refresh", 13)} Continue</button>` : ""}</div>
      ${j.kind === "train" ? `<div class="kv" style="margin:12px 0">
        <span>Base model</span><span class="mono" style="font-size:12px">${esc(j.cfg.base_model)}</span>
        ${env ? `<span>Device</span><span>${env.cuda ? esc(env.gpu) : "CPU"}${env.quant_4bit ? " · 4-bit" : ""}${env.platform === "linux" ? " · Linux" : ""}</span>` : ""}
        ${data ? `<span>Data</span><span>${data.examples} ${data.kind === "text" ? "text blocks" : data.kind === "preference" ? "preference pairs" : "examples"} · avg. ${data.avg_tokens} tokens${data.eval_examples ? ` · ${data.eval_examples} for evaluation` : ""}</span>` : ""}
        ${model ? `<span>Trained parameters</span><span>${model.trainable_params.toLocaleString()} (${model.pct}%)</span>` : ""}
        ${last ? `<span>Progress</span><span>step ${last.step}/${last.max_steps} · loss ${last.loss}${last.reward_acc != null ? ` · preference accuracy ${Math.round(last.reward_acc * 100)}% · margin ${last.margin}` : ""}${last.vram_gb ? ` · ${last.vram_gb} GB VRAM` : ""}</span>` : ""}
        ${evTxt}</div>${chart(m)}` : ""}
      ${why ? `<div class="errbox" style="margin-top:8px">${esc(why)}</div>` : ""}
      ${sample ? `<h2 style="margin:16px 0 6px">Test answer</h2><div class="faint">${esc(sample.prompt)}</div><div class="logbox" style="color:var(--text)">${esc(sample.output)}</div>` : ""}
      ${out.adapter ? `<div class="btns" style="margin-top:14px"><button class="btn sm pri" id="jEval">${icon("check", 14)} Test bench: what changed?</button><button class="btn sm" id="jIns">${icon("layers", 14)} Insight: which layers changed?</button></div>` : ""}
      ${usage.length ? `<h2 style="margin:16px 0 6px">Result</h2>${usage.join("")}` : ""}
      <h2 style="margin:16px 0 6px">Log</h2><div class="logbox" id="jLog">${esc(j.log)}</div></div>`;
    const lg = $("#jLog"); lg.scrollTop = lg.scrollHeight;
    $("#jMy")?.addEventListener("click", () => showView("mymodels"));
    $("#jEval")?.addEventListener("click", () => { showView("evals"); window.Evals?.withJob(id); });
    $("#jIns")?.addEventListener("click", () => { showView("insight"); window.Insight?.open("job:" + id); });
    $("#jStop")?.addEventListener("click", async () => { await api(`/api/train/jobs/${id}/stop`, { method: "POST" }); drawJob(id); drawJobs(); });
    $("#jResume")?.addEventListener("click", async e => {
      e.target.disabled = true;
      try { await api(`/api/train/jobs/${id}/resume`, { method: "POST" }); toast(e.target.dataset.rented ? "Looking for the run on its machine…" : "Continuing from the last checkpoint"); }
      catch (er) { toast(er.message, 7000); }
      drawJob(id, true); drawJobs();
    });
    if (!quiet) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function useBase(id) {
    if (T.f) { T.f.base_model = id; T.f.params_b = paramsOf(id); persist(); }
    else localStorage.setItem("flintbox.adapt.form", JSON.stringify({ ...(JSON.parse(localStorage.getItem("flintbox.adapt.form") || "{}")), base_model: id }));
    showView("training");
    setTimeout(() => { drawChosen(); drawModels(); drawGo(); $("#tBase")?.scrollIntoView({ behavior: "smooth" }); }, 100);
  }
  function setMethodFromStart(id) { if (T.f) setMethod(id); else localStorage.setItem("flintbox.adapt.pending", id); }

  return { render, useBase, setMethod: setMethodFromStart, vramGb: (m, p, f, s, l) => vramGb(m, p, f, s, l), distroOptions, _setMeta: m => { T.meta = m; } };
})();
