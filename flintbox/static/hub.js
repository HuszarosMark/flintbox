// Hugging Face browser (trending / latest), in the New model connection window and as a page of Flintbox Serve, with parameter-count and quantization filters,
// quick download (a GGUF that then runs with the Flintbox engine), Ollama pulls and plain GGUF downloads.
window.Hub = (() => {
  const H = { q: "", sort: "trending", task: "text-generation", psize: "", pmin: "", pmax: "", fmt: "", quant: "", fit: "",
    results: null, sel: null, sys: null, loading: false, timer: null, running: new Set(), reqId: 0 };
  const SORTS = { trending: "Trending", new: "Newest", downloads: "Downloads", likes: "Likes", updated: "Updated" };
  const TASKS = { "text-generation": "Text (LLM)", "image-text-to-text": "Image + text", "feature-extraction": "Embedding (for RAG)", "": "All" };
  const PSIZES = { "": "All", "0-1.5": "≤ 1.5B", "1.5-4.5": "2–4B", "4.5-9.5": "7–9B", "9.5-16": "10–15B", "16-40": "16–40B", "40-0": "40B+" };
  const FORMATS = { "": "All formats", gguf: "GGUF (llama.cpp, Ollama, LM Studio)", safetensors: "Original weights (for training)", mlx: "MLX", awq: "AWQ", gptq: "GPTQ", exl: "EXL2/EXL3", fp8: "FP8", bnb: "bitsandbytes" };
  const QUANTS = ["", "Q2", "Q3", "Q4", "Q4_K_M", "Q4_K_S", "IQ4_XS", "Q5", "Q5_K_M", "Q6_K", "Q8_0", "BF16"];
  const root = () => H.box?.isConnected ? H.box : $("#hubRoot"), at = s => root().querySelector(s);
  const fmtN = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace(".0", "") + "M" : n >= 1e3 ? (n / 1e3).toFixed(1).replace(".0", "") + "k" : String(n || 0);
  const pLabel = m => m.params_b == null ? "" : (m.params_b < 1 ? Math.round(m.params_b * 1000) + "M" : (+m.params_b.toFixed(1)) + "B") + (m.active_b ? ` · ${m.active_b}B active` : "");
  const isoAgo = s => s ? ago(Date.parse(s) / 1000) : "";

  function fit(gb) {
    if (gb == null || !H.sys) return null;
    const v = H.sys.gpu?.vram_gb || 0, r = H.sys.ram_gb || 0;
    if (v && gb <= v * 0.9) return { c: "ok", t: "fits in the GPU" };
    if (gb <= v + r * 0.7) return { c: "warn", t: v ? "GPU + RAM (slower)" : "runs in RAM (CPU)" };
    return { c: "err", t: "too large for this machine" };
  }
  const fmtName = f => f === "safetensors" ? "original" : f === "adapter" ? "LoRA adapter" : f.toUpperCase();
  const fitBadge = gb => { const f = fit(gb); return f ? `<span class="badge ${f.c}" title="${f.t}">${f.c === "ok" ? "GPU" : f.c === "warn" ? "GPU+RAM" : "too large"}</span>` : ""; };

  // The quantization for quick download: the best one that fits the graphics card (with room for the context); else
  // around Q4_K_M, the usual balance of quality and size, shared between GPU and RAM; below Q4 only when nothing else fits.
  function pickQuant(quants, sys, paramsB, eyes = false) {
    const v = sys?.gpu?.vram_gb || 0, r = sys?.ram_gb || 0;
    const bits = q => +(/Q(\d)/.exec(q.quant)?.[1] || (/F16/.test(q.quant) ? 16 : /F32/.test(q.quant) ? 32 : 4));
    const v2 = q => q.size_gb + (eyes ? (q.eyes?.size_gb || 0) + 0.3 : 0);  // with the file for pictures and its work memory
    const all = (quants || []).filter(q => bits(q) <= 8).map(q => usualSize(q, paramsB)).sort((a, b) => a.size_gb - b.size_gb);
    const onGpu = all.filter(q => bits(q) >= 4 && v2(q) <= v * 0.8);
    if (onGpu.length) return onGpu[onGpu.length - 1];
    const fits = v || r ? all.filter(q => v2(q) <= v + r * 0.7) : all;
    for (const want of [/^(UD-)?Q4_K_M$/, /^(UD-)?Q4_K/, /^(UD-)?I?Q4/, /MXFP4/]) { const q = fits.find(x => want.test(x.quant)); if (q) return q; }
    return fits.find(q => bits(q) > 4) || fits[fits.length - 1] || null;
  }

  // Some files are far bigger than their quantization says, mostly because the output layer is left uncompressed ("MAX").
  // It takes the place of other layers on the card, so a small card runs them at a fraction of the usual speed.
  const BITS = { 2: 3.0, 3: 3.9, 4: 4.8, 5: 5.6, 6: 6.6, 8: 8.5 };
  const usualGb = (quant, paramsB) => paramsB * (/IQ4/.test(quant) ? 4.6 : BITS[/Q(\d)/.exec(quant)?.[1]] || 0) / 8 * 1.03;
  function oversized(quant, gb, paramsB) {
    const u = usualGb(quant, paramsB);
    return !!(u && paramsB >= 3 && gb > u * 1.17);  // below 3B the vocabulary weighs too much to tell
  }
  function usualSize(q, paramsB) {  // another file of the same quantization, when the first one is oversized
    if (!oversized(q.quant, q.size_gb, paramsB)) return q;
    const v = (q.variants || []).find(x => !oversized(q.quant, x.size_gb, paramsB));
    return v ? { ...q, files: v.files, size_gb: v.size_gb } : q;
  }

  // box: where to draw, the page when it is left out; after(providerId): called when a model was chosen, instead of going to
  // the conversation; task: what to look for first
  async function render(box, after, task) {
    H.box = box || null; H.after = after || null; if (box) H.task = task || "text-generation";
    const r = root(), page = !box;
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow">${page ? "<h1>Models</h1>" : ""}<p class="lead">Trending and fresh open models from Hugging Face – filter by size and quantization. Quick download fetches a model and puts it into the model picker, run by the Flintbox engine.</p></div></div>
        <div class="sysbar" id="hSys"><span class="muted">Checking this machine…</span></div>
        <div id="hDl"></div>
        ${page ? '<div id="hPoly"></div>' : ""}
        <div class="filters">
          <div class="row" style="gap:8px"><input class="inp grow" id="hQ" placeholder="Search: e.g. qwen, llama, gemma, coder…"><select class="inp" id="hTask" style="width:auto">${Object.entries(TASKS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
          <div class="frow"><span class="flbl">Sort</span><div class="chips" id="hSort">${Object.entries(SORTS).map(([k, v]) => `<button class="chip" data-v="${k}">${v}</button>`).join("")}</div></div>
          <div class="frow"><span class="flbl">Parameters</span><div class="chips" id="hP">${Object.entries(PSIZES).map(([k, v]) => `<button class="chip" data-v="${k}">${v}</button>`).join("")}</div>
            <span class="fgrp"><span class="faint" style="margin-left:6px">or</span><input class="inp sm" id="hPmin" placeholder="min B"><span class="faint">–</span><input class="inp sm" id="hPmax" placeholder="max B"></span></div>
          <div class="frow"><span class="flbl">Format</span><select class="inp" id="hFmt" style="width:auto">${Object.entries(FORMATS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
            <span class="fgrp"><span class="faint" style="margin-left:14px">Quantization</span><select class="inp" id="hQuant" style="width:auto">${QUANTS.map(q => `<option value="${q}">${q || "All"}</option>`).join("")}</select></span>
            <span class="fgrp"><span class="faint" style="margin-left:14px">Size</span><select class="inp" id="hFit" style="width:auto"><option value="">All</option><option value="gpu">Fits in the GPU</option><option value="ram">Fits in GPU + RAM</option></select></span></div>
        </div>
        <div class="ext nodetail" id="hBody"><div id="hList"></div><div class="detail" id="hDetail" style="display:none"></div></div>`;
      const $r = s => r.querySelector(s);
      $r("#hQ").value = H.q; $r("#hTask").value = H.task; $r("#hFmt").value = H.fmt; $r("#hQuant").value = H.quant; $r("#hFit").value = H.fit; $r("#hPmin").value = H.pmin; $r("#hPmax").value = H.pmax;
      let t; $r("#hQ").oninput = e => { clearTimeout(t); t = setTimeout(() => { H.q = e.target.value.trim(); search(); }, 400); };
      $r("#hTask").onchange = e => { H.task = e.target.value; search(); };
      $r("#hSort").onclick = e => { const v = e.target.dataset?.v; if (v) { H.sort = v; search(); } };
      $r("#hP").onclick = e => { const v = e.target.dataset?.v; if (v != null) { H.psize = v; $r("#hPmin").value = $r("#hPmax").value = ""; search(); } };
      const pm = () => { H.psize = ""; H.pmin = $r("#hPmin").value; H.pmax = $r("#hPmax").value; search(); };
      $r("#hPmin").onchange = pm; $r("#hPmax").onchange = pm;
      $r("#hFmt").onchange = e => { H.fmt = e.target.value; if (H.quant && !["", "gguf"].includes(H.fmt)) H.quant = ""; search(); };
      $r("#hQuant").onchange = e => { H.quant = e.target.value; if (H.quant && !H.fmt) { H.fmt = "gguf"; $r("#hFmt").value = "gguf"; } search(); };
      $r("#hFit").onchange = e => { H.fit = e.target.value; search(); };
      H.sys = await api("/api/hub/system").catch(() => null);
      drawSys();
      if (H.sys && !H.sys.gpu?.vram_gb) {  // without a known card "fits in the GPU" has no meaning
        $r('#hFit option[value="gpu"]').disabled = true;
        if (H.fit === "gpu") $r("#hFit").value = H.fit = "";
      }
      search();
    }
    if (page) window.Poly?.draw(at("#hPoly"));
    drawDownloads();
  }

  function drawSys() {
    const s = H.sys, b = at("#hSys"); if (!b) return;
    if (!s) { b.innerHTML = '<span class="muted">Machine info is not available.</span>'; return; }
    const o = s.ollama;
    b.innerHTML = `<span>${icon("activity", 14)} ${s.gpu?.name ? `${esc(s.gpu.name)} · <b>${s.gpu.vram_gb} GB</b> VRAM` : "no NVIDIA GPU"}</span><span>RAM <b>${s.ram_gb ?? "?"} GB</b></span>
      <span><span class="dot ${o.running ? "connected" : "error"}"></span> Ollama ${o.running ? `running · ${o.models.length} models` : o.cli ? "installed, not running" : "not installed"}</span>
      <span class="faint">${s.hf_token ? "HF token set" : "no HF token (for gated models: Settings › Keys)"}</span>`;
  }

  function params() {
    const p = new URLSearchParams({ q: H.q, sort: H.sort, task: H.task, fmt: H.fmt, quant: H.quant, limit: 40 });
    let [a, b] = H.psize ? H.psize.split("-") : [H.pmin, H.pmax];
    if (+a) p.set("pmin", a); if (+b) p.set("pmax", b);
    if (H.fit && H.sys) { const v = H.sys.gpu?.vram_gb || 0, r = H.sys.ram_gb || 0; p.set("max_gb", (H.fit === "gpu" ? v * 0.9 : v + r * 0.7).toFixed(1)); }
    return p;
  }

  async function search() {
    const r = root(), id = ++H.reqId;
    r.querySelectorAll("#hSort .chip").forEach(c => c.classList.toggle("on", c.dataset.v === H.sort));
    r.querySelectorAll("#hP .chip").forEach(c => c.classList.toggle("on", c.dataset.v === H.psize && !H.pmin && !H.pmax));
    const list = at("#hList"); if (!list) return;  // the window was closed meanwhile
    list.innerHTML = `<div class="list"><div class="li"><span class="muted">Searching Hugging Face…${H.quant || H.fit ? " (the quantization and size filters also scan file lists, this takes a few seconds)" : ""}</span></div></div>`;
    try {
      const res = await api("/api/hub/search?" + params());
      if (id !== H.reqId || !list.isConnected) return;
      H.results = res; drawList();
    } catch (e) { if (id === H.reqId) list.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
  }

  function drawList() {
    const list = at("#hList"); list.innerHTML = "";
    const box = el("div", "list");
    if (!H.results.length) box.append(el("div", "li", '<span class="muted">No results with these filters.</span>'));
    for (const m of H.results) {
      const size = m.match ? m.match.size_gb : m.est_gb;
      const li = el("div", "li" + (H.sel === m.id ? " on" : ""), `<div class="ico">${esc(m.author.slice(0, 2))}</div><div class="grow" style="min-width:0">
        <div class="nm" style="overflow:hidden;text-overflow:ellipsis">${esc(m.name)} <span class="faint" style="font-weight:400">· ${esc(m.author)}</span></div>
        <div class="meta">${pLabel(m) ? `<span class="badge">${pLabel(m)}</span>` : ""}<span class="badge">${fmtName(m.format)}</span>
        ${m.match ? `<span class="badge">${esc(m.match.quant)} · ${m.match.size_gb} GB</span>` : size ? `<span class="badge" title="estimate">~${size} GB</span>` : ""}${fitBadge(size)}
        ${m.gated ? '<span class="badge" title="Needs acceptance and an HF token">gated</span>' : ""}
        <span class="faint">↓ ${fmtN(m.downloads)} · ♥ ${fmtN(m.likes)} · ${isoAgo(m.updated)}</span></div></div>`);
      li.onclick = () => { H.sel = m.id; box.querySelectorAll(".li").forEach(x => x.classList.toggle("on", x === li)); detail(m.id); };
      box.append(li);
    }
    list.append(box);
  }

  async function detail(id) {
    const d = at("#hDetail"); d.style.display = ""; at("#hBody").classList.remove("nodetail"); d.innerHTML = '<span class="muted">Loading…</span>';
    let m;
    try { m = await api(`/api/hub/model?id=${encodeURIComponent(id)}`); } catch (e) { d.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (H.sel !== id || !d.isConnected) return;
    const o = H.sys?.ollama || {};
    const quants = m.quants || [];
    const trainable = m.format === "safetensors" && m.params_b && m.params_b <= 15 && ["text-generation", "image-text-to-text", ""].includes(m.task);
    d.innerHTML = `<h3 style="word-break:break-word">${esc(m.id.split("/")[1])}</h3><div class="faint">${esc(m.id.split("/")[0])}</div>
      <div class="btns"><a class="btn sm" href="${esc(m.url)}" target="_blank" rel="noopener">${icon("external", 14)} Hugging Face page</a>${trainable && hasView("training") ? `<button class="btn sm" id="hTrain">${icon("activity", 14)} Train as base model</button>` : ""}</div>
      <div id="hQuick"></div>
      <div class="kv" style="margin-top:12px">${pLabel(m) ? `<span>Parameters</span><span>${pLabel(m)}</span>` : ""}<span>Format</span><span>${m.format === "safetensors" ? "original weights (safetensors)" : fmtName(m.format)}</span>
        ${m.weights_gb ? `<span>Weights size</span><span>${m.weights_gb} GB ${fitBadge(m.weights_gb)}</span>` : ""}${m.context_length ? `<span>Context</span><span>${m.context_length.toLocaleString()} tokens</span>` : ""}
        ${m.license ? `<span>License</span><span>${esc(m.license)}</span>` : ""}${m.task ? `<span>Task</span><span>${esc(m.task)}</span>` : ""}
        <span>Popularity</span><span>↓ ${fmtN(m.downloads)} · ♥ ${fmtN(m.likes)}</span><span>Updated</span><span>${isoAgo(m.updated)}</span></div>
      ${m.gated ? `<div class="note" style="margin-top:10px">Gated model: accept the terms on the Hugging Face page and add an HF token (Settings › Keys & web).</div>` : ""}
      ${quants.length ? `<div class="sec"><h4>Quantizations</h4><div class="qtable" id="hQt"></div>
        <div class="faint" style="margin-top:6px"><b>Flintbox</b>: downloads it and adds it to the model picker, run by the Flintbox engine${quants.some(q => q.eyes) ? "; with <i>see pictures</i> above switched on, also the file for that" : ""}. ${o.running ? "<b>Ollama</b>: downloads into Ollama, which then runs it. " : ""}↓ only saves the file.</div></div>` : ""}
      ${!quants.length && m.format === "safetensors" ? `<div class="sec"><h4>Usage</h4><div class="faint">Original weights: for training in Flintbox Model Builder (Adapt a model) or vLLM. To run it locally you need a GGUF version: <a href="#" id="hFindGguf">search by name</a></div></div>` : ""}
      <div class="readme md" id="hReadme"></div>`;
    const qt = d.querySelector("#hQt");
    if (qt) {
      for (const q of quants) {
        const f = fit(q.size_gb);
        const row = el("div", "qrow" + (H.quant && q.quant.replace("UD-", "").startsWith(H.quant) ? " hl" : ""), `<span class="mono">${esc(q.quant)}</span><span class="badge ${f?.c || ""}" title="${f?.t || ""}">${q.size_gb} GB</span>`);
        const fb = el("button", "btn sm", "Flintbox"); fb.title = "Download it and add it to the model picker, run by the Flintbox engine";
        fb.onclick = () => download(m.id, q.files, true, wantEyes(d) && q.eyes?.path);
        const ob = el("button", "btn sm", "Ollama"); ob.disabled = !o.running; ob.title = `ollama pull hf.co/${m.id}:${q.quant}`;
        ob.onclick = () => pull({ repo: m.id, quant: q.quant });
        const db = el("button", "ibtn", icon("download", 15)); db.title = `Only save the file (${q.files.length > 1 ? q.files.length + " parts" : "GGUF"}) in the Flintbox model folder`;
        db.onclick = () => download(m.id, q.files);
        row.append(fb, ob, db); qt.append(row);
      }
    }
    quick(m, d.querySelector("#hQuick"));
    d.querySelector("#hTrain")?.addEventListener("click", () => { $("#modalRoot").innerHTML = ""; showView("training"); window.Train?.useBase(m.id); });
    d.querySelector("#hFindGguf")?.addEventListener("click", e => { e.preventDefault(); at("#hQ").value = H.q = m.id.split("/")[1]; H.fmt = "gguf"; at("#hFmt").value = "gguf"; search(); });
    at("#hReadme").innerHTML = m.readme ? MD.render(m.readme.slice(0, 20000).replace(/<!--[\s\S]*?-->/g, "").replace(/<\/?[a-zA-Z][^>]*>/g, "").replace(/\n{3,}/g, "\n\n")) : '<span class="faint">No description.</span>';
    at("#hReadme").querySelectorAll("a").forEach(a => { a.target = "_blank"; a.rel = "noopener"; });
  }

  const wantEyes = d => !!d.querySelector("#hEyes")?.checked;

  // the main button: this model, or its GGUF version from another repository, for the Flintbox engine
  async function quick(m, box) {
    if (m.task === "feature-extraction") return;  // embedding models belong to a RAG connection, not to the chat
    let src = { id: m.id, quants: m.quants || [] };
    if (!src.quants.length) {
      box.innerHTML = '<div class="quick"><span class="muted">Looking for a version that runs here (GGUF)…</span></div>';
      const vs = await api(`/api/hub/gguf?id=${encodeURIComponent(m.id)}`).catch(() => []);
      if (!box.isConnected) return;
      src = vs[0];
      if (!src) {
        const adapter = m.format === "adapter";
        box.innerHTML = `<div class="quick"><span class="faint">${adapter ? `This is a LoRA adapter: an addition to ${m.base?.id ? `<a href="#" id="hBase">${esc(m.base.id)}</a>` : "a base model"}, not a model that runs by itself. Nobody has published a merged GGUF of it.` : "No GGUF version of this model has been published yet, so it cannot be downloaded for use here."}</span></div>`;
        box.querySelector("#hBase")?.addEventListener("click", e => { e.preventDefault(); H.sel = m.base.id; detail(m.base.id); });
        return;
      }
    }
    const canSee = src.quants.find(x => x.eyes)?.eyes;
    let see = !!canSee && H.task === "image-text-to-text";  // looked for among the models that see
    const draw = () => {
      const q = pickQuant(src.quants, H.sys, m.params_b, see), all = q && +(q.size_gb + (see && q.eyes ? q.eyes.size_gb : 0)).toFixed(2);
      const eyes = canSee ? `<label class="row" style="gap:6px;margin:8px 0"><input type="checkbox" id="hEyes" ${see ? "checked" : ""}> It should also see pictures (+${canSee.size_gb} GB, needs room on the graphics card too)</label>` : "";
      box.innerHTML = !q ? `<div class="quick"><span class="faint">Every version of this model is too large for this computer${see ? " together with the file for pictures" : ""}.</span>${see ? eyes : ""}</div>`
        : `<div class="quick"><button class="btn pri">${icon("download", 14)} Quick download · ${esc(q.quant)} · ${all} GB</button>${eyes}
      <div class="faint">${src.id !== m.id ? `GGUF version from <b>${esc(src.id)}</b>. ` : ""}Appears in the model picker when it has arrived and runs with the Flintbox engine${fit(all)?.c === "warn" ? " (GPU + RAM)" : ""}.</div>
      ${oversized(q.quant, q.size_gb, m.params_b) && q.size_gb > (H.sys?.gpu?.vram_gb || 0) * 0.8 ? `<div class="note" style="margin-top:8px">The files in this repository are unusually big for their quantization (about ${usualGb(q.quant, m.params_b).toFixed(1)} GB would be normal). On your graphics card this one will be much slower than a usual ${esc(q.quant)} of a ${+m.params_b.toFixed(1)}B model.</div>` : ""}</div>`;
      box.querySelector("button")?.addEventListener("click", () => download(src.id, q.files, true, see && q.eyes?.path));
      box.querySelector("#hEyes")?.addEventListener("change", e => { see = e.target.checked; draw(); box.querySelector("#hEyes")?.focus(); });
    };
    draw();
  }

  async function pull(body) {
    try { await api("/api/hub/ollama-pull", { method: "POST", body }); toast("Downloading into Ollama"); drawDownloads(); }
    catch (e) { toast(e.message, 5000); }
  }
  async function download(repo, files, engine = false, eyes = "") {
    try { await api("/api/hub/download", { method: "POST", body: { repo, files, engine, eyes: eyes || "" } }); toast(engine ? "Downloading – it will appear in the model picker" : "Download started", 4000); await drawDownloads(); at("#hDl")?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
    catch (e) { toast(e.message, 5000); }
  }

  // A GGUF file as a model of the Flintbox engine. When the file for seeing pictures lies beside it, the user decides: it costs memory and speed.
  async function add(gguf) {
    const m = await api("/api/engine/models", { method: "POST", body: { gguf } }), eyes = m.eyes_beside;
    if (!eyes || !confirm(`The model can also see pictures: ${eyes.path.split(/[\\/]/).pop()} is in the same folder.\n\nIt takes about ${eyes.needs_gb} GB of graphics memory, and the model may write more slowly, also without pictures.\n\nOK: with pictures. Cancel: text only. You can change this later in the settings of the model.`)) return m;
    return api(`/api/engine/models/${m.id}`, { method: "PATCH", body: { mmproj: eyes.path } });
  }

  async function drawDownloads() {
    const ts = (await api("/api/tasks").catch(() => null))?.filter(t => ["download", "polystrata", "llamacpp"].includes(t.kind));
    if (!ts) return;  // the server is busy: the timer asks again
    await watchTasks(ts);
    const show = ts.filter(t => t.status === "running" || Date.now() / 1000 - (t.ended || 0) < 900);
    for (const box of document.querySelectorAll("#hDl, [data-downloads]")) drawInto(box, show);
  }
  function drawInto(box, show) {
    box.innerHTML = show.length ? `<div class="card" style="margin-bottom:14px"><b>Downloads</b><div class="hDlList"></div></div>` : "";
    for (const t of show) {
      const pct = t.total ? Math.min(100, t.done / t.total * 100) : 0;
      const gb = x => (x / 1e9).toFixed(2);
      const r = el("div", "dlrow", `<div class="row"><span class="dot ${t.status}"></span><span class="grow">${esc(t.title)}</span><span class="faint">${t.status === "running" ? (t.total ? `${t.kind === "polystrata" && t.detail ? esc(t.detail) + " · " : ""}${gb(t.done)} / ${gb(t.total)} GB · ${pct.toFixed(0)}%` : esc(t.detail)) : t.status === "done" ? "done" : esc(t.error || t.status)}</span></div>
        ${t.status === "running" && t.note ? `<div class="faint">${esc(t.note)}</div>` : ""}${t.status === "running" ? `<div class="bar"><i style="width:${pct}%"></i></div>` : ""}${t.status === "done" && t.result?.path ? `<div class="faint mono" style="font-size:12px">${esc(t.result.path)}</div>` : ""}${t.status === "done" && t.result?.model ? `<div class="faint">Available in the model picker: <span class="mono">${esc(t.result.model)}</span></div>` : ""}`);
      if (t.status === "done" && (t.result?.engine || /\.gguf$/i.test(t.result?.path || ""))) {
        const added = !!t.result.engine, poly = t.kind === "polystrata";
        if (added) r.append(el("div", "faint", `In the model picker: <span class="mono">${poly ? "PolyStrata" : "llama.cpp"} · ${esc(t.result.name)}</span>`));
        const e = el("button", "btn sm pri", `${icon("cube", 14)} ${APP === "serve" ? (added ? "Offered" : "Add to the server") : added ? "Use now" : "Add and use"}`);
        e.title = poly ? "Run it with PolyStrata" : "Run it with the Flintbox engine";
        e.onclick = async () => {
          e.disabled = true;
          try {
            const m = added ? { id: t.result.engine, alias: t.result.alias } : await add(t.result.path);
            const pid = `flintbox-engine-${m.id}`;
            await chooseModel(pid, m.alias);
            if (box.hasAttribute("data-downloads")) window.ModelSettings.refresh(); else if (H.after) H.after(pid); else showView("chat");
          } catch (er) { e.disabled = false; toast(er.message, 6000); }
        };
        r.querySelector(".row").append(e);
      }
      if (t.again && ["failed", "stopped"].includes(t.status)) { const s = el("button", "btn sm", "Continue"); s.title = "What has arrived is kept"; s.onclick = () => { s.disabled = true; download(t.again.repo, t.again.files, t.again.engine, t.again.eyes); }; r.querySelector(".row").append(s); }
      if (t.status === "running") { const s = el("button", "btn sm ghost", "Cancel"); s.onclick = async () => { await api(`/api/tasks/${t.id}/stop`, { method: "POST" }); drawDownloads(); }; r.querySelector(".row").append(s); }
      box.querySelector(".hDlList").append(r);
    }
  }

  // follows the downloads in every view: a finished model shows up in the picker while you chat
  async function watchTasks(ts) {
    const now = ts.filter(t => t.status === "running").map(t => t.id);
    const ended = ts.filter(t => H.running.has(t.id) && t.status !== "running");
    H.running = new Set(now);
    if (now.length && !H.timer) H.timer = setInterval(drawDownloads, 1500);
    if (!now.length && H.timer) { clearInterval(H.timer); H.timer = null; }
    window.Poly?.refresh(ts);
    if (!ended.length) return;
    S.cfg = await api("/api/config"); renderModels(); window.ModelSettings?.refresh();
    for (const t of ended) {
      if (t.status === "done") toast(t.result?.name ? `${t.result.name} is ready – choose it in the model picker` : `Finished: ${t.title}`, 7000);
      else if (t.status === "failed") toast(`${t.title}: ${t.error}`, 9000);
    }
    if (root() && at("#hSys")) { H.sys = await api("/api/hub/system").catch(() => H.sys); drawSys(); }
  }

  return { add, render, watch: drawDownloads, pickQuant, oversized };
})();
