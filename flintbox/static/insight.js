// Flintbox Model Builder – Insight: recognises a model (Hugging Face repo, GGUF, Ollama, local folder or a training) and shows its
// layer stack, quantization, memory needs, what a LoRA training changed, and a knowledge base's vector space.
window.Insight = (() => {
  const I = { rep: null, tab: "layers", colorBy: "comp", sys: null, layer: null, cell: null, ctx: 8192, kvq: "f16", cmp: null, cmpData: null, vec: null };
  const root = () => $("#insRoot");
  const COMP_COL = { embed: "#8b93a1", ple: "#6f7682", attn: "#7aa2d6", linear_attn: "#7fb39a", mlp: "#c9a26b", router: "#b0b4bb", experts: "#c98f6b",
    shared: "#b98aa6", conn: "#6fa8b8", norm: "#55595f", mtp: "#a89cd0", head: "#9aa0a8", vision: "#d0b48a", other: "#666b72" };
  const qCol = bpw => bpw == null ? "#666b72" : bpw <= 2.6 ? "#c56f6f" : bpw <= 3.6 ? "#d08b72" : bpw <= 4.7 ? "#c9a26b" : bpw <= 5.7 ? "#aab36f" : bpw <= 7 ? "#7fb39a" : bpw <= 9 ? "#6fa8b8" : bpw <= 16 ? "#7aa2d6" : "#9aa0a8";
  const fP = n => n == null ? "–" : n >= 1e9 ? (n / 1e9).toFixed(n >= 1e10 ? 1 : 2) + "B" : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e8 ? 0 : 1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(n);
  const fB = b => b == null ? "–" : b >= 2 ** 30 ? (b / 2 ** 30).toFixed(b >= 10 * 2 ** 30 ? 1 : 2) + " GB" : b >= 2 ** 20 ? (b / 2 ** 20).toFixed(0) + " MB" : (b / 1024).toFixed(0) + " KB";
  const MIX = { attn: ["A", "Full attention (uses the KV cache)"], linear: ["L", "Linear attention / SSM (constant memory)"], none: ["·", "No token mixer"] };

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>Insight</h1><p class="lead">Enter a model – Hugging Face ID, GGUF file, Ollama model, local folder or one of your trainings – and Flintbox recognizes its architecture and shows the layers, the quantization, the memory needs and, after a LoRA training, where and how much it changed. It does not download the weights: it works from the file headers.</p>
        <div class="card"><div class="row" style="gap:6px"><input class="inp mono" id="insSrc" placeholder="e.g. Qwen/Qwen2.5-1.5B-Instruct · unsloth/…-GGUF · qwen3:4b · C:\\models\\x.gguf" style="font-size:12.5px"><button class="btn pri" id="insGo">Analyze</button></div>
          <div id="insSugg" style="margin-top:10px"></div></div>
        <div id="insBody" style="margin-top:14px"></div>`;
      $("#insGo").onclick = () => open($("#insSrc").value);
      $("#insSrc").onkeydown = e => { if (e.key === "Enter") open($("#insSrc").value); };
    }
    I.sys = I.sys || await api("/api/hub/system").catch(() => null);
    drawSugg();
  }
  async function drawSugg() {
    const s = await api("/api/insight/sources").catch(() => null); if (!s) return;
    I.src = s;
    const group = (title, arr) => arr.length ? `<div class="sugg"><span class="faint">${title}</span>${arr.join("")}</div>` : "";
    $("#insSugg").innerHTML =
      group("Trainings", s.jobs.filter(j => j.status !== "running").slice(0, 10).map(j => `<button class="chip" data-s="job:${esc(j.id)}" title="${esc(j.base)}">${esc(j.name || j.id)}</button>`)) +
      group("Ollama", s.ollama.slice(0, 14).map(m => `<button class="chip" data-s="ollama:${esc(m)}">${esc(m)}</button>`)) +
      group("Downloaded GGUF", s.local.slice(0, 8).map(f => `<button class="chip" data-s="${esc(f.path)}" title="${esc(f.path)}">${esc(f.path.split(/[\\/]/).pop())}</button>`)) +
      group("Base models", s.bases.slice(0, 8).map(b => `<button class="chip" data-s="${esc(b)}">${esc(b.split(/[\\/]/).slice(-2).join("/"))}</button>`));
    $("#insSugg").querySelectorAll("[data-s]").forEach(b => b.onclick = () => open(b.dataset.s));
  }
  async function open(src, file) {
    src = (src || "").trim(); if (!src) return;
    const mine = I.asked = (I.asked || 0) + 1;  // a slow answer about an earlier model must not replace this one
    await render();
    $("#insSrc").value = src;
    const body = $("#insBody");
    body.innerHTML = `<div class="card"><span class="muted">Recognizing and analyzing… (for Hugging Face models, fetching the file headers takes a few seconds)</span></div>`;
    try { I.rep = await api(`/api/insight/analyze?src=${encodeURIComponent(src)}${file ? "&file=" + encodeURIComponent(file) : ""}`).then(r => mine === I.asked ? r : I.rep); if (mine !== I.asked) return; }
    catch (e) { if (mine !== I.asked) return; body.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    I.layer = null; I.cell = null; I.cmpData = null;
    I.ctx = Math.min(I.rep.arch.context || 8192, 8192);
    if (I.tab === "lora" && !I.rep.lora) I.tab = "layers";
    if (I.rep.lora && src.startsWith("job:")) I.tab = "lora";
    draw();
  }

  // ---------------------------------------------------------------- report
  function draw() {
    const R = I.rep, a = R.arch, t = R.totals, body = $("#insBody");
    const kind = { hf: "Hugging Face", file: "GGUF file", folder: "Local folder", ollama: "Ollama" }[R.source.kind] || R.source.kind;
    const variants = (R.source.variants || []).filter(f => !/mmproj|imatrix/i.test(f) && !/-0000[2-9]-of-|-000[1-9]\d-of-/.test(f));
    const facts = [
      ["Architecture", `${esc(a.architecture || "?")}${a.model_type && a.model_type !== a.architecture ? ` <span class="faint">(${esc(a.model_type)})</span>` : ""}`],
      ["Parameters", `${fP(t.core_params ?? t.params)}${t.lookup_params > 0.05 * t.params ? ` <span class="faint">+ ${fP(t.lookup_params)} embedding table</span>` : ""}`],
      t.moe ? ["Active / token", `${fP(t.active_params)} <span class="faint">(${esc(a.experts_used)}/${esc(a.experts)} experts)</span>`] : null,
      ["Layers", `${esc(a.layers ?? R.layers.length)}${t.hybrid ? ` <span class="faint">(${R.layers.filter(L => L.mixer === "linear").length} linear + ${R.layers.filter(L => L.mixer === "attn" && L.kind !== "mtp").length} full attention)</span>` : ""}`],
      ["Hidden size", esc(a.hidden ?? "–")],
      ["Attention heads", a.heads ? `${esc(a.heads)} · KV: ${esc(a.kv_heads ?? "?")}${a.kv_heads && a.heads && a.kv_heads < a.heads ? ` <span class="faint">(GQA ${a.heads / a.kv_heads}:1)</span>` : ""}` : "–"],
      ["Context", a.context ? esc(a.context.toLocaleString()) + " tokens" : "–"],
      ["Vocabulary", a.vocab ? esc(a.vocab.toLocaleString()) : "–"],
      ["Format", `${R.format === "gguf" ? "GGUF" : "safetensors"} · avg. ${t.bpw} bits/weight`],
      ["Size", fB(t.bytes)],
    ].filter(Boolean);
    const tabs = [["layers", "Layers"], ["quant", "Quantization"], ["memory", "Memory"], ...(R.lora ? [["lora", "LoRA change"]] : []), ["vectors", "Vector space"]];
    body.innerHTML = `<div class="card"><div class="row"><div class="grow"><h3 style="margin:0">${esc(R.source.job_name || a.name || R.source.ref)}</h3>
        <div class="faint mono" style="font-size:12px">${esc(kind)} · ${esc(R.source.ref)}${R.source.file ? " · " + esc(R.source.file) : ""}</div></div>
        ${variants.length > 1 ? `<select class="inp" id="insVar" style="max-width:280px;font-size:12px"><option value="">${R.format === "gguf" ? "GGUF variant…" : "Analyze a GGUF variant…"}</option>${variants.map(f => `<option ${f === R.source.file ? "selected" : ""}>${esc(f)}</option>`).join("")}</select>` : ""}</div>
      <div class="insfacts">${facts.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join("")}</div>
      ${compBar(R)}</div>
      <div class="tabs" id="insTabs" style="margin-top:14px">${tabs.map(([k, l]) => `<button data-t="${k}" class="${I.tab === k ? "on" : ""}">${l}</button>`).join("")}</div>
      <div id="insTab" style="margin-top:14px"></div>`;
    $("#insVar")?.addEventListener("change", e => { if (e.target.value) open(R.source.ref, e.target.value); });
    body.querySelectorAll("#insTabs button").forEach(b => b.onclick = () => { I.tab = b.dataset.t; body.querySelectorAll("#insTabs button").forEach(x => x.classList.toggle("on", x === b)); drawTab(); });
    drawTab();
  }
  function compBar(R) {
    const tot = R.components.reduce((s, c) => s + c.params, 0) || 1;
    return `<div class="stack" style="margin-top:12px">${R.components.map(c => `<i style="width:${(100 * c.params / tot).toFixed(2)}%;background:${COMP_COL[c.comp]}" title="${esc(c.label)}: ${fP(c.params)} (${(100 * c.params / tot).toFixed(1)}%)"></i>`).join("")}</div>
      <div class="legend">${R.components.map(c => `<span><i style="background:${COMP_COL[c.comp]}"></i>${esc(c.label)} <span class="faint">${fP(c.params)}</span></span>`).join("")}</div>`;
  }
  function drawTab() {
    const box = $("#insTab");
    ({ layers: drawLayers, quant: drawQuant, memory: drawMemory, lora: drawLora, vectors: drawVectors })[I.tab](box);
  }

  // ---------------------------------------------------------------- layers
  function drawLayers(box) {
    const R = I.rep, bpw = Object.fromEntries(R.quant.map(q => [q.type, q.bpw]));
    const max = Math.max(...R.layers.map(L => L.params), 1);
    const n = R.layers.length, rh = Math.max(7, Math.min(16, Math.floor(620 / Math.max(n, 1)))), W = 760, LW = 64;
    const rows = R.layers.map((L, i) => {
      const parts = I.colorBy === "comp" ? Object.entries(L.comps).sort((a, b) => COMP_ORDER_JS.indexOf(a[0]) - COMP_ORDER_JS.indexOf(b[0])).map(([k, v]) => [v, COMP_COL[k], k])
        : Object.entries(L.quant).sort((a, b) => (bpw[b[0]] ?? 0) - (bpw[a[0]] ?? 0)).map(([k, v]) => [v, qCol(bpw[k]), k]);
      let x = LW;
      const segs = parts.map(([v, col, k]) => { const w = (W - LW - 8) * v / max; const s = `<rect x="${x.toFixed(1)}" y="${i * rh + 1}" width="${Math.max(w, .5).toFixed(1)}" height="${rh - 2}" fill="${col}"><title>layer ${L.index} · ${esc(k)}: ${fP(v)}</title></rect>`; x += w; return s; }).join("");
      const mx = L.kind === "mtp" ? ["M", "MTP – multi-token prediction layer (for speculative decoding)"] : MIX[L.mixer] || MIX.none;
      return `<g class="lrow ${I.layer === i ? "sel" : ""}" data-i="${i}"><rect x="0" y="${i * rh}" width="${W}" height="${rh}" fill="transparent"/><text x="2" y="${i * rh + rh - 3}" font-size="${Math.min(11, rh - 2)}">${L.index}</text><text x="34" y="${i * rh + rh - 3}" font-size="${Math.min(11, rh - 2)}" class="${L.mixer}"><title>${mx[1]}</title>${mx[0]}</text>${segs}</g>`;
    }).join("");
    const qLegend = R.quant.map(q => `<span><i style="background:${qCol(q.bpw)}"></i>${esc(q.type)} <span class="faint">${q.bpw} bit · ${(q.share * 100).toFixed(1)}%</span></span>`).join("");
    const globals = R.globals.map(g => `<div class="glob"><b>${esc(g.label)}</b> <span class="faint">${fP(g.params)} · ${fB(g.bytes)} · ${esc(Object.keys(g.quant).join(", "))}</span><div class="faint mono" style="font-size:11px">${g.tensors.slice(0, 4).map(t => `${esc(t.name)} [${esc(t.shape.join("×"))}]`).join(" · ")}</div></div>`).join("");
    box.innerHTML = `<div class="insgrid"><div class="card"><div class="row" style="gap:6px;margin-bottom:8px"><span class="faint">Color by:</span><button class="chip ${I.colorBy === "comp" ? "on" : ""}" data-c="comp">Component</button><button class="chip ${I.colorBy === "quant" ? "on" : ""}" data-c="quant">Quantization</button>
        <span class="spacer"></span><span class="faint" style="font-size:12px"><b class="attn">A</b> attention · <b class="linear">L</b> linear · <b>M</b> MTP</span></div>
      <svg class="layers" viewBox="0 0 ${W} ${n * rh}" style="width:100%;height:auto">${rows}</svg>
      <div class="legend">${I.colorBy === "quant" ? qLegend : ""}</div>
      ${globals ? `<div style="margin-top:10px">${globals}</div>` : ""}</div>
      <div class="card" id="insLayer"></div></div>`;
    box.querySelectorAll("[data-c]").forEach(b => b.onclick = () => { I.colorBy = b.dataset.c; drawLayers(box); });
    box.querySelectorAll(".lrow").forEach(g => g.onclick = () => { I.layer = +g.dataset.i; box.querySelectorAll(".lrow").forEach(x => x.classList.toggle("sel", x === g)); layerDetail(); });
    layerDetail();
  }
  function layerDetail() {
    const R = I.rep, d = $("#insLayer");
    if (I.layer == null) {
      const kinds = {};
      R.layers.forEach(L => { const k = L.kind === "mtp" ? "MTP" : `${L.kind === "moe" ? "MoE" : "Dense"} · ${L.mixer === "linear" ? "linear" : "attention"}`; kinds[k] = (kinds[k] || 0) + 1; });
      d.innerHTML = `<h4 class="evh" style="margin-top:0">Structure</h4>${Object.entries(kinds).map(([k, v]) => `<div class="it">${v} × ${esc(k)}</div>`).join("")}
        <p class="faint" style="margin-top:10px">Click a layer to see its tensors. The bar length is proportional to the layer's parameter count.</p>
        ${R.totals.moe ? `<p class="faint">MoE: only ${esc(R.arch.experts_used)} of ${esc(R.arch.experts)} experts run per token, so compute is ${fP(R.totals.active_params)} parameters while storage is ${fP(R.totals.core_params)}.</p>` : ""}
        ${R.totals.hybrid ? `<p class="faint">Hybrid: the linear layers keep a fixed-size state; only the KV cache of the full-attention layers grows with the context.</p>` : ""}`;
      return;
    }
    const L = R.layers[I.layer];
    d.innerHTML = `<div class="row"><h4 class="evh grow" style="margin:0">Layer ${L.index}</h4><span class="badge">${L.kind === "mtp" ? "MTP" : L.kind === "moe" ? "MoE" : "dense"} · ${L.mixer === "linear" ? "linear" : L.mixer === "attn" ? "attention" : "–"}</span></div>
      <div class="faint">${fP(L.params)} parameters · ${fB(L.bytes)}</div>
      <table class="evtab" style="margin-top:8px"><thead><tr><th>Tensor</th><th>Shape</th><th>Type</th><th>Params</th></tr></thead><tbody>
      ${L.tensors.map(t => `<tr><td class="mono" style="font-size:11.5px"><i class="sw" style="background:${COMP_COL[t.comp]}"></i>${esc(t.name)}${t.count > 1 ? ` <span class="faint">×${t.count}</span>` : ""}</td><td class="mono" style="font-size:11.5px">${esc(t.shape.join("×"))}</td><td>${esc(t.type)}</td><td>${fP(t.params)}</td></tr>`).join("")}</tbody></table>`;
  }

  // ---------------------------------------------------------------- quantization
  function drawQuant(box) {
    const R = I.rep, vram = (I.sys?.gpu?.vram_gb || 0) * 2 ** 30, ram = (I.sys?.ram_gb || 0) * 2 ** 30;
    const fit = b => vram && b < vram * 0.92 ? '<span class="badge ok">fits on the GPU</span>' : ram && b < (vram + ram) * 0.8 ? '<span class="badge warn">GPU + RAM</span>' : '<span class="badge err">does not fit</span>';
    box.innerHTML = `<div class="insgrid"><div class="card"><h4 class="evh" style="margin-top:0">Precision by type</h4>
        ${R.quant.map(q => `<div class="qrow"><span class="mono">${esc(q.type)}</span><div class="bar big"><i style="width:${(q.share * 100).toFixed(1)}%;background:${qCol(q.bpw)}"></i></div><span>${(q.share * 100).toFixed(1)}%</span><span class="faint">${q.bpw ?? "?"} bit · ${fB(q.bytes)} · ${q.tensors} tensors</span></div>`).join("")}
        <p class="faint" style="margin-top:10px">${R.format === "gguf" ? "In a GGUF the precision can differ per layer and tensor: “dynamic” quantizations (e.g. UD) keep sensitive tensors (embedding, attention, output) at more bits. Color the Layers tab by “Quantization” to see where." : "This is the full-precision (unquantized) version – GGUF quantizations are made from it, and LoRA trains on it."}</p></div>
      <div class="card"><h4 class="evh" style="margin-top:0">Size with other quantizations</h4>
        <table class="evtab"><thead><tr><th>Type</th><th>bits/weight</th><th>Size</th><th></th></tr></thead><tbody>
        ${R.alt_quants.map(q => `<tr class="${Math.abs(q.bpw - R.totals.bpw) < 0.35 ? "cur" : ""}"><td class="mono">${q.type}</td><td>${q.bpw}</td><td>${fB(q.bytes)}</td><td>${I.sys ? fit(q.bytes) : ""}</td></tr>`).join("")}</tbody></table>
        <p class="faint" style="margin-top:8px">Estimate for the weights; running also needs the KV cache (Memory tab). ${I.sys?.gpu?.name ? `GPU: ${esc(I.sys.gpu.name)} ${I.sys.gpu.vram_gb} GB` : ""}${I.sys?.ram_gb ? ` · RAM ${I.sys.ram_gb} GB` : ""}. Around Q4_K_M the quality loss is small; below 3 bits it is clearly noticeable on small models.</p></div></div>`;
  }

  // ---------------------------------------------------------------- memory
  function drawMemory(box) {
    const R = I.rep, kv = R.kv, maxCtx = R.arch.context || 131072, vram = (I.sys?.gpu?.vram_gb || 0) * 2 ** 30, ram = (I.sys?.ram_gb || 0) * 2 ** 30;
    const comps = Object.fromEntries(R.components.map(c => [c.comp, c.bytes]));
    const lookup = (comps.ple || 0), experts = (comps.experts || 0);
    const calc = () => {
      const kvB = kv ? I.ctx * (I.kvq === "q8" ? kv.per_token_q8 : kv.per_token_f16) : 0;
      const w = R.totals.bytes, tot = w + kvB, scale = Math.max(tot, vram || 0) * 1.05;
      const gpuPart = w - experts - lookup + kvB;
      $("#memBars").innerHTML = `<div class="stack tall" style="position:relative"><i style="width:${(100 * (w - experts - lookup) / scale).toFixed(1)}%;background:#7aa2d6" title="Weights (without experts)"></i>${experts ? `<i style="width:${(100 * experts / scale).toFixed(1)}%;background:#c98f6b" title="MoE experts"></i>` : ""}${lookup ? `<i style="width:${(100 * lookup / scale).toFixed(1)}%;background:#6f7682" title="PLE table"></i>` : ""}<i style="width:${(100 * kvB / scale).toFixed(1)}%;background:#7fb39a" title="KV-cache"></i>
          ${vram ? `<b class="vline" style="left:${(100 * vram / scale).toFixed(1)}%" title="GPU VRAM"></b>` : ""}</div>
        <div class="legend"><span><i style="background:#7aa2d6"></i>Weights ${fB(w - experts - lookup)}</span>${experts ? `<span><i style="background:#c98f6b"></i>Experts ${fB(experts)}</span>` : ""}${lookup ? `<span><i style="background:#6f7682"></i>PLE table ${fB(lookup)}</span>` : ""}<span><i style="background:#7fb39a"></i>KV-cache ${fB(kvB)}</span>${vram ? `<span><b class="vline-s"></b>VRAM ${I.sys.gpu.vram_gb} GB</span>` : ""}</div>
        <div class="insfacts" style="margin-top:12px"><div><span>Total</span><b>${fB(tot)}</b></div><div><span>Weights read per token</span><b>${fB(R.totals.active_params * R.totals.bpw / 8)}</b></div>
          ${kv ? `<div><span>KV / token</span><b>${fB(I.kvq === "q8" ? kv.per_token_q8 : kv.per_token_f16)}</b></div><div><span>Layers holding KV</span><b>${kv.attn_layers} / ${R.layers.length}</b></div>` : ""}</div>
        <div class="note" style="margin-top:12px">${advice(tot, gpuPart, vram, ram, experts, lookup)}</div>`;
    };
    box.innerHTML = `<div class="card"><div class="row" style="gap:14px;flex-wrap:wrap"><label class="faint">Context: <b id="ctxV">${I.ctx.toLocaleString()}</b> tokens</label>
        <input type="range" id="ctxR" min="9" max="${Math.log2(maxCtx).toFixed(2)}" step="0.01" value="${Math.log2(I.ctx)}" style="flex:1;min-width:220px">
        <select class="inp" id="kvQ" style="width:auto"><option value="f16" ${I.kvq === "f16" ? "selected" : ""}>KV: f16</option><option value="q8" ${I.kvq === "q8" ? "selected" : ""}>KV: q8_0</option></select></div>
      <div id="memBars" style="margin-top:14px"></div>${kv ? "" : '<p class="faint">Could not determine the KV-cache size for this model.</p>'}</div>`;
    $("#ctxR").oninput = e => { I.ctx = Math.round(2 ** +e.target.value / 256) * 256 || 512; $("#ctxV").textContent = I.ctx.toLocaleString(); calc(); };
    $("#kvQ").onchange = e => { I.kvq = e.target.value; calc(); };
    calc();
  }
  function advice(tot, gpuPart, vram, ram, experts, lookup) {
    if (!vram) return "No GPU detected – it runs on the CPU; speed is set by RAM bandwidth and the number of active parameters.";
    if (tot < vram * 0.92) return "Fits entirely on the GPU – every layer can go to the GPU (llama.cpp: <code>-ngl 999</code>).";
    if (experts && gpuPart < vram * 0.92) return `Does not fit entirely, but it is MoE: attention, router and shared parts (${fB(gpuPart)} with the KV) on the GPU, the experts on the CPU – llama.cpp: <code>-ngl 999 --n-cpu-moe ${I.rep.layers.length}</code> (or <code>-ot "exps=CPU"</code>), then lower the number until it fits.${lookup ? " The PLE table is a lookup table and can stay in RAM." : ""} Only ${fP(I.rep.totals.active_params)} parameters work per token, so it stays fast.`;
    if (ram && tot < (vram + ram) * 0.8) return "Fits partly: some layers go to the CPU (lower llama.cpp <code>-ngl</code>). A smaller quantization or a q8 KV cache helps.";
    return "With this context it does not fit on this machine – pick a smaller quantization, a smaller context or a smaller model.";
  }

  // ---------------------------------------------------------------- LoRA change
  function drawLora(box) {
    const L = I.rep.lora, rel = L.relative, val = m => rel && m.rel != null ? m.rel : m.norm;
    const byCell = {}; L.modules.forEach(m => byCell[`${m.layer}|${m.key}`] = m);
    const vals = L.modules.map(val), vmax = Math.max(...vals, 1e-12);
    const nb = p => String(p || "").replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
    const jobs = (I.src?.jobs || []).filter(j => j.id !== L.job && nb(j.base) === nb(I.rep.source.base || I.rep.source.ref) && j.status !== "running");
    const cw = Math.max(28, Math.min(54, Math.floor(520 / L.keys.length))), rh = Math.max(8, Math.min(16, Math.floor(560 / L.layers.length)));
    const W = 46 + L.keys.length * cw + 120, H = 22 + L.layers.length * rh;
    const lmax = Math.max(...Object.values(L.per_layer), 1e-12);
    const cells = L.layers.map((ly, i) => L.keys.map((k, j) => { const m = byCell[`${ly}|${k}`]; if (!m) return ""; const v = val(m) / vmax;
      return `<rect class="hcell ${I.cell === m.module ? "sel" : ""}" data-m="${esc(m.module)}" x="${46 + j * cw}" y="${22 + i * rh}" width="${cw - 2}" height="${rh - 2}" rx="2" fill="var(--accent)" fill-opacity="${(0.06 + 0.94 * Math.sqrt(v)).toFixed(3)}"><title>${esc(m.module)}\n${rel && m.rel != null ? `relative change: ${(m.rel * 100).toFixed(3)}%\n` : ""}‖ΔW‖ = ${m.norm.toExponential(3)} · rank ${m.rank} · eff. rank ${m.erank}</title></rect>`; }).join("")
      + `<rect x="${46 + L.keys.length * cw + 8}" y="${22 + i * rh + 1}" width="${(100 * L.per_layer[ly] / lmax).toFixed(1)}" height="${rh - 4}" fill="var(--text3)"/><text x="4" y="${22 + i * rh + rh - 4}" font-size="${Math.min(11, rh - 2)}">${ly}</text>`).join("");
    const heads = L.keys.map((k, j) => `<text x="${46 + j * cw + cw / 2}" y="14" text-anchor="middle" font-size="11">${esc(k)}</text>`).join("") + `<text x="${46 + L.keys.length * cw + 8}" y="14" font-size="11">per layer</text>`;
    const top = L.top.map(id => L.modules.find(m => m.module === id)).filter(Boolean).slice(0, 8);
    box.innerHTML = `<div class="card"><div class="insfacts"><div><span>LoRA rank (r)</span><b>${L.r}</b></div><div><span>alpha</span><b>${L.alpha}${L.rslora ? " · rsLoRA" : ""}</b></div><div><span>Trained parameters</span><b>${fP(L.params)}</b></div><div><span>Modules touched</span><b>${L.modules.length}</b></div><div><span>Target modules</span><b>${esc(Array.isArray(L.targets) ? [...new Set(L.targets.map(t => t.split(".").pop()))].join(", ") : L.targets || "")}</b></div></div>
        <div class="row" style="gap:8px;margin-top:10px;flex-wrap:wrap"><span class="faint">${rel ? "Color = relative change (‖ΔW‖ / ‖W‖) – so layers can be compared directly." : "Color = size of the change (‖ΔW‖). The relative change needs the base model's weights."}</span><span class="spacer"></span>
        ${rel ? "" : '<button class="btn sm" id="lRel">Compute relative change</button>'}</div><div id="lRelTask"></div></div>
      <div class="insgrid" style="margin-top:14px"><div class="card"><h4 class="evh" style="margin-top:0">Where did the model change?</h4><svg class="heat" viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W * 1.4}px;height:auto">${heads}${cells}</svg>
          <p class="faint">Rows: layers, columns: module types (q/k/v/o = attention, gate/up/down = MLP). Darker = bigger change. Click a cell.</p></div>
        <div class="card" id="lCell"></div></div>
      <div class="insgrid" style="margin-top:14px"><div class="card"><h4 class="evh" style="margin-top:0">Most changed modules</h4>${top.map(m => `<div class="qrow"><span class="mono" style="font-size:11.5px">${esc(m.module.replace(/^model\./, ""))}</span><div class="bar big"><i style="width:${(100 * val(m) / vmax).toFixed(1)}%"></i></div><span>${rel && m.rel != null ? (m.rel * 100).toFixed(2) + "%" : m.norm.toExponential(2)}</span></div>`).join("")}
          <h4 class="evh">Per module type</h4>${L.keys.map(k => `<div class="qrow"><span class="mono">${esc(k)}</span><div class="bar big"><i style="width:${(100 * L.per_key[k] / Math.max(...Object.values(L.per_key))).toFixed(1)}%"></i></div><span>${L.per_key[k].toExponential(2)}</span></div>`).join("")}</div>
        <div class="card"><h4 class="evh" style="margin-top:0">Compare with another training</h4>
          ${jobs.length ? `<select class="inp" id="lCmp"><option value="">Choose a training (same base model)…</option>${jobs.map(j => `<option value="${esc(j.id)}" ${I.cmp === j.id ? "selected" : ""}>${esc(j.name || j.id)} · ${ago(j.started)}</option>`).join("")}</select><div id="lCmpOut" style="margin-top:10px"></div>` : '<p class="faint">No other finished training on this base model yet. After retraining you see here how far it moved the same weights.</p>'}</div></div>`;
    box.querySelectorAll(".hcell").forEach(c => c.onclick = () => { I.cell = c.dataset.m; box.querySelectorAll(".hcell").forEach(x => x.classList.toggle("sel", x === c)); cellDetail(); });
    $("#lRel")?.addEventListener("click", async () => {
      try { const t = await api(`/api/insight/lora/${L.job}/relative`, { method: "POST" }); pollRel(t.id); } catch (e) { toast(e.message, 6000); }
    });
    $("#lCmp")?.addEventListener("change", e => { I.cmp = e.target.value; I.cmpData = null; drawCompare(); });
    cellDetail(); if (I.cmp) drawCompare();
  }
  async function pollRel(tid) {
    const box = $("#lRelTask"); if (!box) return;
    const t = (await api("/api/tasks")).find(x => x.id === tid);
    if (!t) return;
    box.innerHTML = `<div class="faint" style="margin-top:6px">${esc(t.detail || "")} ${t.total ? `${t.done}/${t.total}` : ""} ${t.status === "failed" ? `<span class="err">${esc(t.error)}</span>` : ""}</div>`;
    if (t.status === "running") setTimeout(() => pollRel(tid), 1200);
    else if (t.status === "done") open("job:" + I.rep.lora.job);
  }
  function cellDetail() {
    const d = $("#lCell"), L = I.rep.lora;
    const m = L.modules.find(x => x.module === I.cell) || L.modules.find(x => x.module === L.top[0]);
    if (!m) { d.innerHTML = ""; return; }
    const smax = Math.max(...m.sv, 1e-12);
    d.innerHTML = `<h4 class="evh" style="margin-top:0">${esc(m.module.replace(/^model\./, ""))}</h4>
      <div class="insfacts"><div><span>Shape</span><b>${m.shape.join("×")}</b></div><div><span>‖ΔW‖</span><b>${m.norm.toExponential(3)}</b></div>${m.rel != null ? `<div><span>Relative</span><b>${(m.rel * 100).toFixed(3)}%</b></div>` : ""}<div><span>Effective rank</span><b>${m.erank} / ${m.rank}</b></div></div>
      <div class="faint" style="margin:10px 0 4px">Singular values of the change – if only the first few are large, the training learned one or two “directions”; if they are even, it uses the full rank.</div>
      <svg class="sv" viewBox="0 0 ${m.sv.length * 12} 80" preserveAspectRatio="none">${m.sv.map((s, i) => `<rect x="${i * 12 + 1}" y="${80 - 78 * s / smax}" width="10" height="${78 * s / smax}" fill="var(--accent)"><title>σ${i + 1} = ${s.toExponential(3)}</title></rect>`).join("")}</svg>`;
  }
  async function drawCompare() {
    const out = $("#lCmpOut"); if (!out || !I.cmp) return;
    out.innerHTML = '<span class="faint">Computing…</span>';
    try { I.cmpData = I.cmpData || await api(`/api/insight/compare?a=${encodeURIComponent(I.rep.lora.job)}&b=${encodeURIComponent(I.cmp)}`); }
    catch (e) { out.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    const C = I.cmpData, L = I.rep.lora, by = {}; C.modules.forEach(m => by[`${m.layer}|${m.key}`] = m);
    const cw = 22, rh = Math.max(6, Math.min(12, Math.floor(300 / L.layers.length)));
    const col = c => c >= 0 ? `rgba(122,162,214,${(0.1 + 0.9 * c).toFixed(2)})` : `rgba(197,111,111,${(0.1 + 0.9 * -c).toFixed(2)})`;
    const svg = L.layers.map((ly, i) => L.keys.map((k, j) => { const m = by[`${ly}|${k}`]; return m ? `<rect x="${j * cw}" y="${i * rh}" width="${cw - 2}" height="${rh - 1}" fill="${col(m.cos)}"><title>${esc(m.module)}\ncos = ${m.cos.toFixed(3)} · size ratio ${m.ratio ? m.ratio.toFixed(2) : "?"}</title></rect>` : ""; }).join("")).join("");
    const mc = C.mean_cos;
    out.innerHTML = `<div class="insfacts"><div><span>Mean similarity (cos)</span><b>${mc.toFixed(3)}</b></div></div>
      <p class="faint">${mc > 0.6 ? "The two trainings mostly strengthened the same weight directions – the retraining refined rather than learned something else." : mc > 0.2 ? "Partly overlapping: there is a shared direction, but the retraining also learned something substantially different." : "Nearly independent changes: the two trainings learned different things (different data or hyperparameters)."}</p>
      <svg viewBox="0 0 ${L.keys.length * cw} ${L.layers.length * rh}" style="width:${L.keys.length * cw}px;height:${L.layers.length * rh}px">${svg}</svg>
      <div class="legend"><span><i style="background:rgba(122,162,214,.9)"></i>same direction</span><span><i style="background:rgba(197,111,111,.9)"></i>opposite</span><span><i style="background:rgba(122,162,214,.1)"></i>independent</span></div>`;
  }

  // ---------------------------------------------------------------- vector space (Flintbox RAG knowledge bases)
  async function drawVectors(box) {
    const colls = await api("/api/rag/collections").catch(() => []);
    const withEmb = colls.filter(c => c.embed_model);
    if (!withEmb.length) { box.innerHTML = `<div class="card"><p class="faint" style="margin:0">No knowledge base is indexed with an embedding model. In Flintbox RAG set an embedding model (e.g. bge-m3) for a knowledge base – then you see its vector space here: which documents end up near each other and where a question lands.</p></div>`; return; }
    I.vcoll = I.vcoll && withEmb.some(c => c.id === I.vcoll) ? I.vcoll : withEmb[0].id;
    box.innerHTML = `<div class="card"><div class="row" style="gap:8px;flex-wrap:wrap"><select class="inp" id="vColl" style="width:auto">${withEmb.map(c => `<option value="${esc(c.id)}" ${c.id === I.vcoll ? "selected" : ""}>${esc(c.name)} · ${esc(c.embed_model)}</option>`).join("")}</select>
        <input class="inp" id="vQ" placeholder="A question – where does it land in the vector space?" style="flex:1;min-width:220px"><button class="btn sm" id="vGo">Show</button></div>
      <div id="vStats" class="insfacts" style="margin-top:10px"></div>
      <div style="position:relative;margin-top:10px"><canvas id="vCan" height="460" style="width:100%;height:460px;border:1px solid var(--line);border-radius:10px;background:var(--bg)"></canvas><div class="vtip" id="vTip"></div></div>
      <div class="legend" id="vLeg"></div><div id="vHits"></div></div>`;
    $("#vColl").onchange = e => { I.vcoll = e.target.value; I.vec = null; drawVectors(box); };
    $("#vGo").onclick = vQuery; $("#vQ").onkeydown = e => { if (e.key === "Enter") vQuery(); };
    if (!I.vec || I.vec.cid !== I.vcoll) {
      try { I.vec = { cid: I.vcoll, ...(await api(`/api/insight/vectors/${I.vcoll}`)), q: null }; } catch (e) { $("#vStats").innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    }
    const V = I.vec;
    $("#vStats").innerHTML = `<div><span>Vectors</span><b>${V.count.toLocaleString()}</b></div><div><span>Dimension</span><b>${V.dim}</b></div><div><span>Documents</span><b>${V.docs.length}</b></div><div><span>Explained by the 2D view</span><b>${((V.explained[0] + (V.explained[1] || 0)) * 100).toFixed(1)}%</b></div><div><span>Mean nearest neighbour</span><b>cos ${V.nn_cos_mean}</b></div>`;
    $("#vLeg").innerHTML = V.docs.slice(0, 10).map((d, i) => `<span><i style="background:${PAL[i % PAL.length]}"></i>${esc(d.title)} <span class="faint">${d.n}</span></span>`).join("") + (V.docs.length > 10 ? `<span class="faint">+${V.docs.length - 10} more (grey)</span>` : "");
    plot();
  }
  function plot() {
    const V = I.vec, c = $("#vCan"); if (!c || !V?.points.length) return;
    const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
    c.width = w * dpr; c.height = h * dpr;
    const g = c.getContext("2d"); g.scale(dpr, dpr);
    const xs = V.points.map(p => p.x).concat(V.q ? [V.q.x] : []), ys = V.points.map(p => p.y).concat(V.q ? [V.q.y] : []);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), pad = 18;
    const X = x => pad + (x - x0) / ((x1 - x0) || 1) * (w - 2 * pad), Y = y => h - pad - (y - y0) / ((y1 - y0) || 1) * (h - 2 * pad);
    const hit = new Set((V.q?.hits || []).map(x => x.id));
    for (const p of V.points) {
      g.fillStyle = p.d < 10 ? PAL[p.d % PAL.length] : "#6f747c";
      g.globalAlpha = V.q && !hit.has(p.id) ? 0.35 : 0.9;
      g.beginPath(); g.arc(X(p.x), Y(p.y), hit.has(p.id) ? 4.5 : 3, 0, 7); g.fill();
      if (hit.has(p.id)) { g.globalAlpha = 1; g.strokeStyle = getComputedStyle(document.body).getPropertyValue("--text"); g.lineWidth = 1.5; g.stroke(); }
    }
    g.globalAlpha = 1;
    if (V.q) { const qx = X(V.q.x), qy = Y(V.q.y); g.strokeStyle = getComputedStyle(document.body).getPropertyValue("--text"); g.lineWidth = 2; g.beginPath(); g.moveTo(qx - 7, qy); g.lineTo(qx + 7, qy); g.moveTo(qx, qy - 7); g.lineTo(qx, qy + 7); g.stroke(); g.beginPath(); g.arc(qx, qy, 9, 0, 7); g.stroke(); }
    c.onmousemove = e => {
      const r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      let best = null, bd = 144;
      for (const p of V.points) { const d = (X(p.x) - mx) ** 2 + (Y(p.y) - my) ** 2; if (d < bd) { bd = d; best = p; } }
      const tip = $("#vTip");
      if (!best) { tip.style.display = "none"; return; }
      tip.style.display = "block"; tip.style.left = Math.min(mx + 12, w - 280) + "px"; tip.style.top = (my + 12) + "px";
      tip.innerHTML = `<b>${esc(V.docs[best.d].title)}</b><div>${esc(best.t)}…</div>`;
    };
    c.onmouseleave = () => { $("#vTip").style.display = "none"; };
  }
  async function vQuery() {
    const q = $("#vQ").value.trim(); if (!q || !I.vec) return;
    try {
      I.vec.q = await api(`/api/insight/vectors/${I.vcoll}/query`, { method: "POST", body: { query: q, k: 8 } });
      plot();
      const by = Object.fromEntries(I.vec.points.map(p => [p.id, p]));
      $("#vHits").innerHTML = `<h4 class="evh">Nearest excerpts</h4>` + I.vec.q.hits.map(hh => { const p = by[hh.id]; return p ? `<div class="hit"><div class="faint">cos ${hh.score} · <b>${esc(I.vec.docs[p.d].title)}</b></div><div class="txt">${esc(p.t)}…</div></div>` : ""; }).join("") +
        `<p class="faint">The 2D view projects onto the two main directions of the vector space (PCA), so closeness is only approximate – search works in all ${I.vec.dim} dimensions.</p>`;
    } catch (e) { toast(e.message, 5000); }
  }
  window.addEventListener("resize", () => { if (S.view === "insight" && I.tab === "vectors") plot(); });

  const COMP_ORDER_JS = ["embed", "ple", "attn", "linear_attn", "mlp", "router", "experts", "shared", "conn", "norm", "mtp", "head", "vision", "other"];
  return { render, open };
})();
