// Flintbox LLM Builder: design a small model, size it for the hardware, train it with knowledge from a teacher model,
// export it as an Ollama-compatible GGUF. A design assistant (Flintbox's own model) helps choose; it pauses while training.
window.Builder = (() => {
  const B = { meta: null, d: null, hwSel: "detected", hwCustom: { vram_gb: 8, tflops: 30 }, adv: null, jobs: [], sel: null, chat: [], timer: null, busyChat: false };
  const root = () => $("#bldRoot");
  const QUANTS = ["Q8_0", "F16", "Q6_K", "Q5_K_M", "Q4_K_M"];
  const START = {
    inherit: ["Inherit layers", "Keep the most important layers of a small model, then heal it with distillation. The quickest way to a model that knows something."],
    distill: ["Distill into a new model", "A new, randomly initialised model with its own size and shape, trained to imitate the teacher's answers (soft targets)."],
    scratch: ["From scratch (mini)", "Its own small tokenizer trained on your text, the Llama layout, no borrowed weights – a truly tiny Ollama model."],
  };
  const FITS = { yes: ["fits", "ok"], tight: ["tight", "warn"], no: ["too big", "err"] };
  const num = n => n >= 1e9 ? (n / 1e9).toFixed(2) + "B" : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e8 ? 0 : 1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "K" : String(n);
  const hrs = h => h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : h < 48 ? `${h.toFixed(h < 10 ? 1 : 0)} h` : `${(h / 24).toFixed(1)} days`;
  const clone = o => JSON.parse(JSON.stringify(o));
  const merge = (a, b) => { for (const [k, v] of Object.entries(b || {})) { if (v && typeof v === "object" && !Array.isArray(v) && a[k] && typeof a[k] === "object") merge(a[k], v); else a[k] = v; } return a; };

  function hw() {
    const det = B.meta.hardware.detected;
    if (B.hwSel === "detected") return det;
    if (B.hwSel === "custom") return { name: "Custom", ...B.hwCustom };
    return B.meta.hardware.catalog.find(c => c.name === B.hwSel) || det;
  }

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>LLM Builder</h1><p class="lead">Build your own small language model: choose how it starts, how big it is and what it learns from. Knowledge comes from an existing small model (the teacher); the result is one GGUF file that runs in Ollama and llama.cpp.</p>
        <div class="bld-grid"><div class="bld-main">
          <div class="card" id="bHw"><span class="muted">Checking the hardware…</span></div>
          <h2>1 · How it starts</h2><div id="bStart"></div>
          <h2>2 · Size advisor</h2><div class="card" id="bAdv"><span class="muted">…</span></div>
          <h2>3 · Architecture</h2><div class="card" id="bArch"></div>
          <h2>4 · Training data</h2><div class="card" id="bData"></div>
          <h2>5 · Training</h2><div class="card" id="bTrain"></div>
          <h2>6 · Output</h2><div class="card" id="bOut"></div>
          <div class="card bld-go" id="bGo"></div>
          <h2>Builds</h2><div id="bJobs"></div><div id="bJob" style="margin-top:12px"></div>
        </div><aside class="bld-side"><div class="card" id="bChat"></div></aside></div>`;
      B.meta = await api("/api/builder/meta");
      const saved = localStorage.getItem("flintbox.builder.design") || localStorage.getItem("flintbox.builder.design");
      const sv = saved ? JSON.parse(saved) : {};
      if (sv.data?.hf && !sv.data.hf_list) { sv.data.hf_list = sv.data.hf.use && sv.data.hf.name ? [{ ...sv.data.hf, weight: 1 }] : []; }
      if (sv.data) delete sv.data.hf;
      B.d = merge(clone(B.meta.default), sv);
      drawAll();
      drawChat();
    }
    await drawJobs();
    if (!B.timer) B.timer = setInterval(tick, 3000);
  }
  async function tick() {
    if (S.view !== "builder") return;
    const running = B.jobs.some(j => j.status === "running");
    if (B.prep?.running) drawPrep();
    if (!running && !B.selRunning) return;
    await drawJobs();
    if (B.sel) await drawJob(B.sel, true);
    if (!B.jobs.some(j => j.status === "running")) drawChat();
  }
  function persist() { localStorage.setItem("flintbox.builder.design", JSON.stringify(B.d)); clearTimeout(B.prepT); B.prepT = setTimeout(() => drawPrep(), 700); }

  // ---------------- prepared data ----------------
  const MB_ = n => n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : (n / 1e6).toFixed(1) + " MB";
  async function drawPrep() {
    const box = $("#bPrep"); if (!box) return;
    const st = await api("/api/builder/prep/status", { method: "POST", body: { design: B.d } }).catch(() => null);
    if (!st) return;
    B.prep = st;
    $("#bPrepDir").textContent = st.dir;
    const llm = (B.d.data.quality || {}).llm || "off";
    const m = st.manifest;
    let html = "";
    if (st.running) {
      const j = await api(`/api/train/jobs/${st.running}`).catch(() => null);
      const ev = j ? [...j.metrics].reverse().find(e => e.event === "prep") : null, ph = j ? [...j.metrics].reverse().find(e => e.event === "phase") : null;
      const eta = s => s > 3600 ? `${(s / 3600).toFixed(1)} h` : `${Math.max(1, Math.round(s / 60))} min`;
      let det = "";
      if (ev?.stage === "crawl") det = `${ev.pages} pages from ${esc(ev.site)} (${ev.total_pages} in all)`;
      else if (ev?.stage === "web" || ev?.stage === "local") det = `${ev.done}/${ev.total} ${ev.stage === "web" ? "pages" : "documents"} · ${ev.docs} kept · ${MB_(ev.chars)}${ev.eta_s ? ` · ~${eta(ev.eta_s)} left` : ""}${ev.llm ? ` · model: ${ev.llm.pieces} pieces, ${ev.llm.cached} from cache, ${ev.llm.none} without content` : ""}`;
      else if (ev?.stage === "hf") det = `${num(Math.round(ev.chars / 4))} of ~${num(Math.round(ev.target / 4))} tokens · ${ev.docs.toLocaleString()} documents`;
      html = `<div class="row" style="gap:8px"><span class="spin">${icon("refresh", 14)}</span><b>${esc(ph?.phase || "Preparing…")}</b><span class="spacer"></span><button class="btn sm danger" id="bPrepStop">Stop</button></div>
        <div class="faint" style="margin-top:4px">${det}</div>${j ? `<div class="logbox" style="max-height:120px;margin-top:8px">${esc(j.log.split("\n").slice(-8).join("\n"))}</div>` : ""}`;
    } else {
      const src = m ? Object.entries(m.sources || {}).map(([k, v]) => `${{ local: "files & knowledge bases", web: "web", hf: "Hugging Face" }[k] || k} ${v.docs.toLocaleString()} docs · ${MB_(v.chars)}`).join(" · ") : "";
      const drop = m && Object.keys(m.dropped || {}).length ? "removed: " + Object.entries(m.dropped).map(([k, v]) => `${esc(k)} ${v.toLocaleString()}`).join(", ") : "";
      html = `<div class="row" style="gap:8px;flex-wrap:wrap"><button class="btn sm ${llm !== "off" && !st.up_to_date ? "pri" : ""}" id="bPrepGo">${icon("spark", 13)} ${m ? "Prepare again" : "Prepare data"}</button>
          ${m && m.complete ? `<span class="badge ${st.up_to_date ? "ok" : "warn"}">${st.up_to_date ? "ready – the build uses it" : "the sources or settings changed"}</span><span class="faint">${m.docs.toLocaleString()} documents · ~${num(m.tokens_est)} tokens · ${ago(m.created)}</span>` : `<span class="faint">${llm !== "off" ? "Needed before the build: the model cleans the text now, while nothing trains." : "Optional: collects, cleans and saves all the text first, so you can look at it. Without it the build cleans with the rules on the fly."}</span>`}</div>
        ${src ? `<div class="faint" style="margin-top:4px">${src}${m.llm ? ` · model ${esc(m.model || "")}: ${m.llm.pieces} pieces, ${m.llm.none} without content` : ""}</div>` : ""}${drop ? `<div class="faint">${drop}</div>` : ""}`;
    }
    box.innerHTML = html;
    $("#bPrepGo")?.addEventListener("click", async e => { e.target.disabled = true; try { await api("/api/builder/prep", { method: "POST", body: { design: B.d } }); toast("Preparing the training data"); drawPrep(); } catch (er) { toast(er.message, 7000); e.target.disabled = false; } });
    $("#bPrepStop")?.addEventListener("click", async () => { await api(`/api/train/jobs/${st.running}/stop`, { method: "POST" }); setTimeout(drawPrep, 800); });
  }
  function drawAll() { drawHw(); drawStart(); drawArch(); drawData(); drawTrain(); drawOut(); refreshAdvice(); }

  // ---------------- hardware ----------------
  function drawHw() {
    const m = B.meta, det = m.hardware.detected, e = m.env;
    const ready = e.installed && e.torch && e.transformers;
    $("#bHw").innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><b>Hardware</b>
        <span class="faint">${det.name ? `${esc(det.name)} · ${det.vram_gb} GB VRAM` : "no NVIDIA GPU found"} · ${det.ram_gb} GB RAM</span><span class="spacer"></span>
        <span class="faint">Plan for</span><select class="inp" id="bHwSel" style="width:auto">
          <option value="detected">This PC (detected)</option>${m.hardware.catalog.map(c => `<option ${B.hwSel === c.name ? "selected" : ""}>${esc(c.name)}</option>`).join("")}<option value="custom" ${B.hwSel === "custom" ? "selected" : ""}>Custom…</option></select></div>
      <div class="row" id="bHwCustom" style="gap:10px;margin-top:8px;${B.hwSel === "custom" ? "" : "display:none"}"><span class="faint">VRAM (GB)</span><input class="inp" id="bHwV" type="number" min="1" step="1" style="width:90px" value="${B.hwCustom.vram_gb}"><span class="faint">bf16 TFLOPS</span><input class="inp" id="bHwT" type="number" min="1" step="1" style="width:90px" value="${B.hwCustom.tflops}"></div>
      <div class="row" style="gap:8px;margin-top:8px"><span class="badge ${ready ? "ok" : "warn"}">${ready ? "training environment ready" : e.installed ? "training environment not confirmed" : "training environment missing"}</span>${ready ? `<span class="faint">PyTorch ${esc(e.torch)} ${e.cuda ? "· CUDA" : "· CPU only"}</span>` : e.installed ? `<span class="faint" title="${esc(e.error || "")}">It is installed, but the check did not finish${e.error ? ": " + esc(String(e.error).split("\n").filter(Boolean).pop() || "").slice(0, 160) : ""}. Builds still run; reopen this view to check again, or repair it in Flintbox LoRA › Training.</span>` : '<button class="btn sm pri" id="bEnv">Install training environment (~6 GB download)</button><span class="faint">PyTorch with CUDA and the training libraries – disk space, not GPU memory; shared with Flintbox LoRA</span>'}</div>`;
    $("#bHwSel").value = B.hwSel;
    $("#bHwSel").onchange = e2 => { B.hwSel = e2.target.value; $("#bHwCustom").style.display = B.hwSel === "custom" ? "" : "none"; refreshAdvice(); };
    $("#bHwV").oninput = e2 => { B.hwCustom.vram_gb = +e2.target.value; refreshAdvice(); };
    $("#bHwT").oninput = e2 => { B.hwCustom.tflops = +e2.target.value; refreshAdvice(); };
    $("#bEnv")?.addEventListener("click", async () => { try { const j = await api("/api/train/env/install", { method: "POST", body: { variant: "cuda" } }); toast("Installing – progress on Flintbox LoRA › Training", 5000); B.sel = j.id; } catch (er) { toast(er.message, 6000); } });
  }

  // ---------------- start mode, architecture, teacher ----------------
  function drawStart() {
    const d = B.d, teachers = B.meta.teachers;
    const box = $("#bStart");
    box.innerHTML = `<div class="bld-modes">${Object.entries(START).map(([k, [t, s]]) => `<button class="card bld-mode ${d.start === k ? "on" : ""}" data-k="${k}"><b>${t}</b><span class="faint">${s}</span></button>`).join("")}</div>
      <div class="card" style="margin-top:10px"><div class="grid2">
        <div class="field"><label>Architecture</label><select class="inp" id="bArchSel" ${d.start === "scratch" ? "disabled" : ""}>${Object.entries(B.meta.archs).filter(([k]) => d.start === "scratch" ? k === "llama" : k !== "llama").map(([k, a]) => `<option value="${k}" ${d.arch === k ? "selected" : ""}>${esc(a.label)}</option>`).join("")}</select><div class="faint" style="margin-top:4px">${esc(B.meta.archs[d.arch]?.desc || "")}</div></div>
        <div class="field"><label>${d.start === "scratch" ? "Teacher for extra training text (optional)" : "Teacher model"}</label><select class="inp" id="bTeacher">${d.start === "scratch" ? `<option value="">none</option>` : ""}${(d.start === "scratch" ? [...teachers.qwen35, ...teachers.qwen3] : teachers[d.arch] || []).map(t => `<option value="${esc(t.id)}" ${d.teacher === t.id ? "selected" : ""}>${esc(t.id)} · ${t.params}B</option>`).join("")}</select>
          <div class="faint" style="margin-top:4px">${d.start === "scratch" ? "A scratch model has its own tokenizer, so it cannot copy the teacher's weights or outputs – the teacher can only write extra texts and answers for it before training." : d.start === "inherit" ? "The new model keeps this model's tokenizer, width and its most important layers." : "The new model uses this model's tokenizer and learns from its output distribution."} Downloaded from Hugging Face on first use.</div></div>
      </div></div>`;
    box.querySelectorAll(".bld-mode").forEach(b => b.onclick = () => setStart(b.dataset.k));
    $("#bArchSel").onchange = e => { d.arch = e.target.value; d.teacher = teachers[d.arch][0].id; applyPreset(0); };
    $("#bTeacher").onchange = e => { d.teacher = e.target.value; if (d.start !== "scratch") applyPreset(1); else { persist(); drawData(); } };
  }
  function setStart(k) {
    const d = B.d;
    d.start = k;
    if (k === "scratch") { d.arch = "llama"; d.teacher = ""; d.train.train_embeddings = true; d.train.distill_alpha = 0; if (!(d.data.hf_list || []).length || (d.data.hf_list.length === 1 && d.data.hf_list[0].name === "HuggingFaceFW/fineweb-edu")) d.data.hf_list = [{ name: "roneneldan/TinyStories", config: "", field: "text", weight: 1 }]; }
    else {
      if (d.arch === "llama") d.arch = "qwen35";
      if (!B.meta.teachers[d.arch].some(t => t.id === d.teacher)) d.teacher = B.meta.teachers[d.arch][0].id;
      d.train.train_embeddings = k !== "inherit"; d.train.distill_alpha = 0.7;
    }
    applyPreset(1);
  }
  async function applyPreset(i) {
    const r = await api("/api/builder/presets", { method: "POST", body: { arch: B.d.arch, start: B.d.start, teacher: B.d.teacher } });
    const p = { ...r.presets[Math.min(i, r.presets.length - 1)] }; delete p.label;
    B.d.dims = { ...p, ctx: B.d.dims?.ctx || 2048 };
    persist(); drawAll();
  }

  // ---------------- size advisor ----------------
  let advT = null;
  function refreshAdvice() { clearTimeout(advT); advT = setTimeout(doAdvice, 150); }
  async function doAdvice() {
    try { B.adv = await api("/api/builder/advise", { method: "POST", body: { design: B.d, hw: hw() } }); }
    catch (e) { $("#bAdv").innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    const a = B.adv, h = hw();
    const rows = a.rows.map((r, i) => `<div class="bld-row ${r.label === a.recommended ? "rec" : ""}"><span><b>${esc(r.label)}</b>${r.label === a.recommended ? ' <span class="badge acc">recommended</span>' : ""}</span>
        <span>${r.params_txt}<span class="faint"> · ${Math.round(r.embed_share * 100)}% embedding</span></span><span>${r.vram_need_gb} GB <span class="badge ${FITS[r.fits][1]}">${FITS[r.fits][0]}</span></span>
        <span>${num(r.tokens_rec)} tokens</span><span>${hrs(r.hours)}</span><span><button class="btn sm" data-i="${i}">Use</button></span></div>`).join("");
    const c = a.current;
    $("#bAdv").innerHTML = `<div class="faint" style="margin-bottom:8px">For <b>${esc(h.name || "this PC")}</b> – ${h.vram_gb} GB VRAM, ~${h.tflops} TFLOPS. Recommended tokens: ${{ inherit: "enough to heal the cut model", distill: "about 12 per parameter (distillation)", scratch: "about 20 per parameter" }[B.d.start]}. Times are estimates.</div>
      <div class="bld-table"><div class="bld-row head"><span>Size</span><span>Parameters</span><span>VRAM need</span><span>Recommended data</span><span>Time</span><span></span></div>${rows}</div>
      ${c ? `<div class="bld-cur"><b>Your design:</b> ${c.params_txt} parameters · ${c.vram_need_gb} GB VRAM <span class="badge ${FITS[c.fits][1]}">${FITS[c.fits][0]}</span> · ${num(c.tokens)} tokens ≈ <b>${hrs(c.hours)}</b> <span class="faint">(${hrs(c.hours_per_100m)} per 100M tokens, ~${num(c.tokens_per_s)} tokens/s)</span>
        ${c.fits === "no" ? `<div class="note" style="margin-top:4px">Does not fit: try layer-wise training, a shorter sequence, a smaller batch${B.d.start === "inherit" ? ", or fewer layers" : " or a smaller size"}.</div>` : ""}</div>` : ""}`;
    $("#bAdv").querySelectorAll("[data-i]").forEach(b => b.onclick = () => { const p = { ...a.rows[+b.dataset.i].dims }; B.d.dims = { ...B.d.dims, ...p }; persist(); drawArch(); refreshAdvice(); });
    const tk = $("#bTokHint"); if (tk && c) tk.textContent = `recommended ${num(c.tokens_rec)} · this choice ≈ ${hrs(c.hours)}`;
  }

  // ---------------- architecture ----------------
  function drawArch() {
    const d = B.d, m = d.dims, inh = d.start === "inherit", q35 = d.arch === "qwen35";
    const f = (k, label, hint = "", lock = false) => `<div class="field"><label>${label}</label><input class="inp" data-dim="${k}" type="number" min="1" value="${m[k] ?? ""}" ${lock ? "disabled" : ""}>${hint ? `<div class="faint">${hint}</div>` : ""}</div>`;
    $("#bArch").innerHTML = `${inh ? `<div class="note" style="margin-bottom:10px">Inheriting keeps the teacher's width; you choose how many layers stay. The program measures how much each ${q35 ? "block of 4 layers (3 linear + 1 full attention)" : "layer"} changes the hidden state and keeps the most influential ones – the first and last always stay.</div>` : ""}
      <div class="grid4">${f("layers", "Layers", inh ? (q35 ? "multiple of 4" : `of ${(B.meta.teachers[d.arch].find(t => t.id === d.teacher) || {}).layers}`) : q35 ? "every 4th is full attention" : "")}
        ${f("hidden", "Hidden size", "", inh)}${f("inter", "FFN size", "", inh)}${f("heads", "Attention heads", "", inh)}
        ${f("kv", "KV heads", "", inh)}${f("head_dim", "Head dim", "", inh || d.arch === "llama")}
        ${q35 ? f("lin_k", "Linear key heads", "", inh) + f("lin_v", "Linear value heads", "", inh) + f("lin_dim", "Linear head dim", "", inh) : ""}
        ${f("vocab", "Vocabulary", d.start === "scratch" ? "own tokenizer" : "the teacher's", d.start !== "scratch")}${f("ctx", "Context length", d.start === "scratch" ? "" : "the teacher's (long)", d.start !== "scratch")}</div>
      ${d.start !== "scratch" ? `<div class="faint">The teacher's ${num(m.vocab)}-token vocabulary makes the embedding a big part of a small model – that's the price of learning directly from the teacher.</div>` : ""}`;
    $("#bArch").querySelectorAll("[data-dim]").forEach(i => i.oninput = () => { d.dims[i.dataset.dim] = +i.value; if (d.arch === "llama" && i.dataset.dim === "hidden" && d.dims.heads) d.dims.head_dim = Math.floor(d.dims.hidden / d.dims.heads); persist(); refreshAdvice(); });
  }

  // web sites: objects {url, depth, max_pages}; the assistant may suggest plain strings or other keys
  function normUrls(list) {
    const out = [], seen = new Set();
    for (let u of Array.isArray(list) ? list : []) {
      if (typeof u === "string") u = { url: u };
      if (!u || typeof u !== "object") continue;
      let url = String(u.url || u.address || u.href || u.link || u.site || u.website || u.source || Object.values(u).find(v => typeof v === "string" && /^(https?:\/\/)?[\w-]+(\.[\w-]+)+(\/|$)/i.test(v.trim())) || "").trim();
      if (!url) continue;
      if (!/^https?:\/\//i.test(url)) url = "https://" + url.replace(/^\/+/, "");
      if (seen.has(url)) continue;
      seen.add(url);
      out.push({ url, depth: Number.isFinite(+u.depth) && u.depth !== "" && u.depth != null ? +u.depth : -1, max_pages: +u.max_pages > 0 ? +u.max_pages : 500 });
    }
    return out;
  }

  // ---------------- data ----------------
  function drawData() {
    const d = B.d, x = d.data;
    x.urls = normUrls(x.urls); x.hf_list = (Array.isArray(x.hf_list) ? x.hf_list : []).map(h => typeof h === "string" ? { name: h, config: "", field: "text", weight: 1 } : h).filter(h => h && typeof h === "object" && h.name).map(h => ({ ...h, config: h.config || "", field: h.field || "text", weight: h.weight ?? 1 })); x.prep = x.prep || { dir: "" };
    const q = x.quality = { rules: true, dedupe: true, min_chars: 200, llm: "off", ...(x.quality || {}) };
    const hasTeacher = !!d.teacher;
    $("#bData").innerHTML = `<h4 style="margin:0 0 6px">Text to learn the language and knowledge from</h4>
      <div class="field"><label>Your files and folders <span class="faint">(txt, md, pdf, docx, code…)</span></label><div id="bFiles" class="chips"></div>
        <div class="btns"><button class="btn sm" id="bAddFiles">${icon("file", 13)} Add files</button><button class="btn sm" id="bAddDir">${icon("folder", 13)} Add folder</button></div></div>
      <div class="field"><label>Knowledge bases (Flintbox RAG)</label><div class="chips">${B.meta.collections.length ? B.meta.collections.map(c => `<button class="chip ${(x.rag || []).includes(c.id) ? "on" : ""}" data-rag="${esc(c.id)}">${icon("book", 12)} ${esc(c.name)}</button>`).join("") : '<span class="faint">none yet</span>'}</div></div>
      <div class="field"><label>Web sites <span class="faint">(crawled completely, like Flintbox RAG: every page below the address)</span></label><div id="bUrls"></div>
        <div class="row" style="gap:6px;margin-top:6px"><input class="inp mono grow" id="bUrlIn" placeholder="https://example.com/docs/"><button class="btn sm" id="bUrlAdd">${icon("plus", 13)} Add</button></div></div>
      <div class="field"><label>Hugging Face datasets <span class="faint">(streamed, only as much as needed; mixed by weight)</span></label><div id="bHfs"></div>
        <div class="btns" style="margin-top:6px"><button class="btn sm" id="bHfAdd">${icon("plus", 13)} Add dataset</button></div></div>
      <h4 style="margin:14px 0 6px">Data quality</h4>
      <div class="row" style="gap:18px;flex-wrap:wrap">
        <label class="switch"><input type="checkbox" id="bQRules" ${q.rules !== false ? "checked" : ""}><span class="tr"></span>Clean with rules</label>
        <label class="switch"><input type="checkbox" id="bQDup" ${q.dedupe !== false ? "checked" : ""}><span class="tr"></span>Remove duplicates</label>
        <span class="faint">shortest document</span><input class="inp" id="bQMin" type="number" min="0" step="50" style="width:90px" value="${q.min_chars ?? 200}"><span class="faint">characters</span></div>
      <div class="faint" style="margin:4px 0 8px">Rules: menus, cookie notices and footers repeated across a site, broken lines, short or garbled pages (few letters, broken encoding, mostly repeated lines) go.</div>
      <div class="grid2"><div class="field"><label>Clean with the language model</label><select class="inp" id="bQLlm">
          <option value="off" ${q.llm === "off" ? "selected" : ""}>Off</option><option value="web" ${q.llm === "web" ? "selected" : ""}>Web pages</option><option value="all" ${q.llm === "all" ? "selected" : ""}>All my text (files, knowledge bases, web)</option></select>
          <div class="faint">Your Flintbox model${S.cfg?.active?.model ? ` (<span class="mono">${esc(S.cfg.active.model)}</span>)` : ""} rewrites every page into clean running text – content kept word for word, the rest dropped. Slow but thorough; it runs in “Prepare data”, before the build.</div></div>
        <div class="field"><label>Prepared data folder <span class="faint">(all the training text is saved here)</span></label><div class="row" style="gap:6px"><span class="mono grow" id="bPrepDir" style="font-size:12px;word-break:break-all"></span><button class="btn sm" id="bPrepPick">${icon("folder", 13)} Choose</button></div></div></div>
      <div class="bld-prep" id="bPrep"></div>
      <h4 style="margin:14px 0 6px">Chat fine-tuning (optional, after the text phase)</h4>
      <div class="grid2"><div class="field"><label>Dataset <span class="faint">(the same JSONL datasets as Flintbox LoRA)</span></label><select class="inp" id="bSft"><option value="">none</option>${B.meta.datasets.map(s => `<option value="${esc(s.name)}" ${x.sft_dataset === s.name ? "selected" : ""}>${esc(s.name)} · ${s.examples} examples</option>`).join("")}</select></div></div>
      <h4 style="margin:14px 0 6px">Teacher-written data <span class="faint">(sequence-level distillation – before training, the teacher writes texts that join the data)</span></h4>
      <div class="grid2"><div class="field"><label>Documents written by the teacher</label><input class="inp" id="bTDocs" type="number" min="0" step="100" value="${x.teacher_docs || 0}" ${hasTeacher ? "" : "disabled"}><div class="faint">explanations of topics from your text; 0 = off</div></div>
        <div class="field"><label>Teacher answers per question</label><input class="inp" id="bTAns" type="number" min="0" max="4" value="${x.teacher_answers || 0}" ${hasTeacher && x.sft_dataset ? "" : "disabled"}><div class="faint">extra answers to the fine-tuning questions</div></div></div>
      ${hasTeacher ? "" : '<div class="faint">Choose a teacher (step 1) to let it write training data.</div>'}`;
    const files = $("#bFiles");
    const drawFiles = () => { files.innerHTML = (x.files || []).length ? x.files.map((p, i) => `<span class="chip on" title="${esc(p)}">${esc(p.split(/[\\/]/).pop() || p)} <a href="#" data-rm="${i}">×</a></span>`).join("") : '<span class="faint">none</span>'; files.querySelectorAll("[data-rm]").forEach(a => a.onclick = e => { e.preventDefault(); x.files.splice(+a.dataset.rm, 1); persist(); drawFiles(); }); };
    drawFiles();
    $("#bAddFiles").onclick = async () => { const r = await api("/api/pick-files", { method: "POST", body: {} }).catch(() => ({})); if (r.paths?.length) { x.files = [...new Set([...(x.files || []), ...r.paths])]; persist(); drawFiles(); } };
    $("#bAddDir").onclick = async () => { const p = await window.MyModels.pickFolder(""); if (p) { x.files = [...new Set([...(x.files || []), p])]; persist(); drawFiles(); } };
    $("#bData").querySelectorAll("[data-rag]").forEach(b => b.onclick = () => { b.classList.toggle("on"); x.rag = [...$("#bData").querySelectorAll("[data-rag].on")].map(e => e.dataset.rag); persist(); });
    const drawUrls = () => {
      const box = $("#bUrls");
      box.innerHTML = x.urls.length ? x.urls.map((u, i) => `<div class="row bld-src" style="gap:6px"><span class="mono grow" style="font-size:12px;word-break:break-all">${esc(u.url)}</span>
          <select class="inp" data-ud="${i}" style="width:auto" title="How deep to follow links">${[[-1, "all pages"], [0, "this page only"], [1, "1 link deep"], [2, "2 links deep"], [3, "3 links deep"]].map(([v, l]) => `<option value="${v}" ${+u.depth === v ? "selected" : ""}>${l}</option>`).join("")}</select>
          <span class="faint">max</span><input class="inp" data-um="${i}" type="number" min="1" step="50" style="width:80px" value="${u.max_pages || 500}"><span class="faint">pages</span><button class="ibtn" data-ux="${i}" title="Remove">${icon("x", 13)}</button></div>`).join("") : '<span class="faint">none</span>';
      box.querySelectorAll("[data-ud]").forEach(e => e.onchange = () => { x.urls[+e.dataset.ud].depth = +e.value; persist(); });
      box.querySelectorAll("[data-um]").forEach(e => e.oninput = () => { x.urls[+e.dataset.um].max_pages = +e.value; persist(); });
      box.querySelectorAll("[data-ux]").forEach(e => e.onclick = () => { x.urls.splice(+e.dataset.ux, 1); persist(); drawUrls(); });
    };
    const addUrl = () => {
      const v = $("#bUrlIn").value.trim(); if (!v) return;
      for (const u of v.split(/[\s,]+/).filter(Boolean)) {
        const url = /^https?:\/\//i.test(u) ? u : "https://" + u;
        if (!x.urls.some(o => o.url === url)) x.urls.push({ url, depth: -1, max_pages: 500 });
      }
      $("#bUrlIn").value = ""; persist(); drawUrls();
    };
    $("#bUrlAdd").onclick = addUrl;
    $("#bUrlIn").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); addUrl(); } };
    const drawHfs = () => {
      const box = $("#bHfs"), P = B.meta.hf_presets;
      const tot = x.hf_list.reduce((a, h) => a + Math.max(0, +h.weight || 0), 0) || 1;
      box.innerHTML = x.hf_list.length ? x.hf_list.map((h, i) => {
        const pi = P.findIndex(p => p.name === h.name && (p.config || "") === (h.config || ""));
        return `<div class="bld-src bld-hf"><select class="inp" data-hp="${i}">${P.map((p, j) => `<option value="${j}" ${j === pi ? "selected" : ""}>${esc(p.desc)}</option>`).join("")}<option value="-1" ${pi < 0 ? "selected" : ""}>Other…</option></select>
          <input class="inp mono" data-hn="${i}" placeholder="name" title="Dataset name" value="${esc(h.name || "")}"><input class="inp mono" data-hc="${i}" placeholder="config" title="Config / subset" value="${esc(h.config || "")}"><input class="inp mono" data-hf="${i}" placeholder="field" title="Text field" value="${esc(h.field || "text")}">
          <input class="inp" data-hw="${i}" type="number" min="0" step="1" title="Weight" value="${h.weight ?? 1}"><span class="faint">${Math.round(Math.max(0, +h.weight || 0) / tot * 100)}%</span><button class="ibtn" data-hx="${i}" title="Remove">${icon("x", 13)}</button></div>`;
      }).join("") : '<span class="faint">none</span>';
      box.querySelectorAll("[data-hp]").forEach(e => e.onchange = () => { const p = P[+e.value], h = x.hf_list[+e.dataset.hp]; if (p) Object.assign(h, { name: p.name, config: p.config, field: p.field }); persist(); drawHfs(); });
      for (const [a, k] of [["hn", "name"], ["hc", "config"], ["hf", "field"]]) box.querySelectorAll(`[data-${a}]`).forEach(e => e.oninput = () => { x.hf_list[+e.dataset[a]][k] = e.value.trim(); persist(); });
      box.querySelectorAll("[data-hw]").forEach(e => e.onchange = () => { x.hf_list[+e.dataset.hw].weight = Math.max(0, +e.value); persist(); drawHfs(); });
      box.querySelectorAll("[data-hx]").forEach(e => e.onclick = () => { x.hf_list.splice(+e.dataset.hx, 1); persist(); drawHfs(); });
    };
    $("#bHfAdd").onclick = () => { const used = new Set(x.hf_list.map(h => h.name + "/" + (h.config || ""))); const p = B.meta.hf_presets.find(p2 => !used.has(p2.name + "/" + (p2.config || ""))) || B.meta.hf_presets[0]; x.hf_list.push({ name: p.name, config: p.config, field: p.field, weight: 1 }); persist(); drawHfs(); };
    $("#bQRules").onchange = e => { q.rules = e.target.checked; persist(); };
    $("#bQDup").onchange = e => { q.dedupe = e.target.checked; persist(); };
    $("#bQMin").oninput = e => { q.min_chars = Math.max(0, +e.target.value); persist(); };
    $("#bQLlm").onchange = e => { q.llm = e.target.value; persist(); drawPrep(); };
    $("#bPrepPick").onclick = async () => { const p = await window.MyModels.pickFolder(x.prep.dir || ""); if (p) { x.prep.dir = p; persist(); drawPrep(); } };
    drawUrls(); drawHfs(); drawPrep();
    $("#bSft").onchange = e => { x.sft_dataset = e.target.value; persist(); drawData(); };
    $("#bTDocs").oninput = e => { x.teacher_docs = +e.target.value; persist(); };
    $("#bTAns").oninput = e => { x.teacher_answers = +e.target.value; persist(); };
  }

  // ---------------- training ----------------
  function drawTrain() {
    const t = B.d.train, lw = t.layerwise || (t.layerwise = { on: false, layers: 4, switch_every: 200 }), hasT = B.d.start !== "scratch";
    const f = (k, label, step = "1", hint = "", dis = false) => `<div class="field"><label>${label}</label><input class="inp" data-t="${k}" type="number" step="${step}" value="${t[k] ?? ""}" ${dis ? "disabled" : ""}>${hint ? `<div class="faint">${hint}</div>` : ""}</div>`;
    $("#bTrain").innerHTML = `<div class="grid2"><div class="field"><label>Training tokens <span class="faint">(0 = recommended)</span></label><input class="inp" data-t="tokens" type="number" step="10000000" min="0" value="${t.tokens || 0}"><div class="faint" id="bTokHint"></div></div>
        ${f("seq_len", "Sequence length", "64", "tokens per training example")}</div>
      <div class="grid4">${f("batch", "Batch size")}${f("grad_accum", "Gradient accumulation")}${f("lr", "Learning rate", "0.0001")}${f("sft_epochs", "Fine-tuning epochs", "0.5")}</div>
      <div class="grid4">${f("distill_alpha", "Distillation weight", "0.1", "0 = plain next-token loss", !hasT)}${f("temperature", "Distillation temperature", "0.5", "", !hasT)}</div>
      <div class="row" style="gap:18px;flex-wrap:wrap;margin:4px 0 10px">
        <label class="switch"><input type="checkbox" id="bEmb" ${t.train_embeddings ? "checked" : ""}><span class="tr"></span>Train the embedding</label>
        <label class="switch"><input type="checkbox" id="bOpt8" ${t.optim8bit !== false ? "checked" : ""}><span class="tr"></span>8-bit optimizer (less VRAM)</label>
        <label class="switch" title="Tries a few batch sizes for some steps and keeps the fastest; activation checkpointing only when the model does not fit without it; bigger loss chunks for small vocabularies; the plain fused optimizer for small models"><input type="checkbox" id="bSpeed" ${t.speed !== "off" ? "checked" : ""}><span class="tr"></span>Speed optimizer</label></div>
      <div class="bld-lw"><label class="switch"><input type="checkbox" id="bLw" ${lw.on ? "checked" : ""}><span class="tr"></span><b>Layer-wise training</b></label>
        <span class="faint">Only a few layers learn at a time, a new random set every N steps (like LISA) – gradients and optimizer state exist only for those, so a bigger model fits in the same VRAM. It does not make training faster.</span>
        <div class="row" style="gap:10px;margin-top:8px;${lw.on ? "" : "display:none"}" id="bLwBox"><span class="faint">layers at a time</span><input class="inp" id="bLwN" type="number" min="1" style="width:80px" value="${lw.layers}"><span class="faint">switch every</span><input class="inp" id="bLwS" type="number" min="10" step="10" style="width:90px" value="${lw.switch_every}"><span class="faint">steps</span></div></div>`;
    $("#bTrain").querySelectorAll("[data-t]").forEach(i => i.oninput = () => { t[i.dataset.t] = +i.value; persist(); refreshAdvice(); });
    $("#bEmb").onchange = e => { t.train_embeddings = e.target.checked; persist(); refreshAdvice(); };
    $("#bOpt8").onchange = e => { t.optim8bit = e.target.checked; persist(); refreshAdvice(); };
    $("#bSpeed").onchange = e => { t.speed = e.target.checked ? "auto" : "off"; persist(); refreshAdvice(); };
    $("#bLw").onchange = e => { lw.on = e.target.checked; $("#bLwBox").style.display = lw.on ? "" : "none"; persist(); refreshAdvice(); };
    $("#bLwN").oninput = e => { lw.layers = +e.target.value; persist(); refreshAdvice(); };
    $("#bLwS").oninput = e => { lw.switch_every = +e.target.value; persist(); };
  }

  // ---------------- output + build ----------------
  function drawOut() {
    const o = B.d.out || (B.d.out = { root: "", quant: "Q8_0" });
    $("#bOut").innerHTML = `<div class="grid2"><div class="field"><label>Name</label><input class="inp" id="bName" value="${esc(B.d.name)}"></div>
        <div class="field"><label>GGUF quantization</label><select class="inp" id="bQuant">${QUANTS.map(q => `<option ${o.quant === q ? "selected" : ""}>${q}</option>`).join("")}</select><div class="faint">Q8_0 is recommended – tiny models lose a lot at 4 bits.</div></div></div>
      <div class="field"><label>Save to</label><div class="row" style="gap:6px"><span class="mono grow" id="bRoot" style="font-size:12px;word-break:break-all">${esc(o.root || B.meta.output_root || "default (~/.flintbox/train/jobs)")}</span><button class="btn sm" id="bRootPick">${icon("folder", 13)} Choose</button></div></div>`;
    $("#bName").oninput = e => { B.d.name = e.target.value; persist(); };
    $("#bQuant").onchange = e => { o.quant = e.target.value; persist(); };
    $("#bRootPick").onclick = async () => { const p = await window.MyModels.pickFolder(o.root || B.meta.output_root); if (p) { o.root = p; persist(); drawOut(); } };
    $("#bGo").innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><button class="btn pri" id="bBuild">${icon("build", 15)} Build the model</button>
      <span class="faint">Before training starts, Flintbox stops its own llama.cpp engines and unloads Ollama models so the GPU is free; other programs using the GPU are listed for you to close.</span></div>`;
    $("#bBuild").onclick = () => build(false);
  }
  async function build(force) {
    const btn = $("#bBuild"); btn.disabled = true;
    try {
      const r = await fetch("/api/builder/build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ design: B.d, force }) });
      const j = await r.json().catch(() => ({}));
      if (r.status === 409) { gpuDialog(j.detail?.users || []); return; }
      if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : r.statusText);
      B.sel = j.id; toast("Build started"); await drawJobs(); drawJob(j.id); drawChat();
    } catch (e) { toast(e.message, 7000); } finally { btn.disabled = false; }
  }
  function gpuDialog(users) {
    const ov = el("div", "modal-bg"), m = el("div", "modal small"); m.style.padding = "20px 24px";
    const draw = us => {
      m.innerHTML = `<h2>The GPU is busy</h2><p class="lead">The model must not share the GPU with a running local LLM. Flintbox already stopped its own engines and unloaded Ollama; these programs are still computing on the GPU:</p>
        <div class="list">${us.length ? us.map(u => `<div class="li"><div class="grow"><div class="nm">${esc(u.name)}</div><div class="faint">PID ${u.pid}${u.memory && u.memory !== "N/A" ? " · " + esc(u.memory) : ""}</div></div><button class="btn sm danger" data-pid="${u.pid}">Stop it</button></div>`).join("") : '<div class="li"><span class="muted">Nothing else uses the GPU now.</span></div>'}</div>
        <div class="btns" style="margin-top:14px"><button class="btn pri" id="gStart">${us.length ? "Start anyway" : "Start the build"}</button><button class="btn ghost" id="gRe">${icon("refresh", 13)} Check again</button><button class="btn ghost" id="gX">Cancel</button></div>
        <div class="faint" style="margin-top:8px">“Stop it” ends that program right away (unsaved work in it is lost). You can also close it yourself and press “Check again”.</div>`;
      m.querySelectorAll("[data-pid]").forEach(b => b.onclick = async () => { if (!confirm(`Stop ${b.closest(".li").querySelector(".nm").textContent} (PID ${b.dataset.pid})?`)) return; b.disabled = true; try { draw((await api("/api/builder/gpu/stop", { method: "POST", body: { pid: +b.dataset.pid } })).users); } catch (e) { toast(e.message, 6000); b.disabled = false; } });
      m.querySelector("#gRe").onclick = async () => draw((await api("/api/builder/gpu")).users);
      m.querySelector("#gX").onclick = () => ov.remove();
      m.querySelector("#gStart").onclick = () => { ov.remove(); build(true); };
    };
    draw(users); ov.append(m); document.body.append(ov);
    ov.onclick = e => { if (e.target === ov) ov.remove(); };
  }

  // ---------------- builds ----------------
  const ST = { running: "running", done: "done", failed: "failed", stopped: "stopped", interrupted: "interrupted" };
  async function drawJobs() {
    B.jobs = await api("/api/builder/jobs").catch(() => []);
    const box = $("#bJobs");
    if (!box) return;
    box.innerHTML = '<div class="list jobs" id="bJobList"></div>';
    const list = $("#bJobList");
    if (!B.jobs.length) list.append(el("div", "li", '<span class="muted">No builds yet.</span>'));
    for (const j of B.jobs) {
      const li = el("div", "li" + (B.sel === j.id ? " on" : ""), `<span class="dot ${j.status}"></span><div class="grow"><div class="nm">${esc(j.name || j.id)}</div><div class="faint">${esc(j.base_model)} · ${ago(j.started)}${j.last_loss != null ? ` · loss ${j.last_loss}` : ""}</div></div><span class="badge">${ST[j.status] || j.status}</span>`);
      li.onclick = () => { B.sel = j.id; list.querySelectorAll(".li").forEach(x => x.classList.remove("on")); li.classList.add("on"); drawJob(j.id); };
      list.append(li);
    }
  }
  function chart(pts) {
    pts = pts.filter(p => p.loss != null);
    if (pts.length < 2) return `<div class="chart" style="display:grid;place-items:center"><span class="faint">${pts.length ? "The loss curve appears after the first steps" : "No steps yet"}</span></div>`;
    const W = 800, H = 180, P = 30, xs = pts.map((p, i) => i), ys = pts.map(p => p.loss);
    const y0 = Math.min(...ys), y1 = Math.max(...ys), yr = (y1 - y0) || 1, n = pts.length - 1;
    const X = i => P + i / (n || 1) * (W - 2 * P), Y = y => H - P + 8 - (y - y0) / yr * (H - 2 * P);
    let d = "", prev = null, marks = "";
    pts.forEach((p, i) => { d += `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(p.loss).toFixed(1)}`; if (p.phase !== prev && i) marks += `<line x1="${X(i)}" x2="${X(i)}" y1="10" y2="${H - P + 8}" stroke="var(--line2)" stroke-dasharray="3 3"/><text x="${X(i) + 4}" y="20">${esc(p.phase)}</text>`; prev = p.phase; });
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><line x1="${P}" x2="${W - P}" y1="${H - P + 8}" y2="${H - P + 8}" stroke="var(--line)"/>${marks}
      <path d="${d}" fill="none" stroke="var(--text)" stroke-width="1.6" vector-effect="non-scaling-stroke"/>
      <text x="${P}" y="14">${y1.toFixed(3)}</text><text x="${P}" y="${H - 4}">${y0.toFixed(3)}</text><text x="${W - P}" y="${H - 4}" text-anchor="end">${esc(pts[0].phase)} → ${esc(pts[n].phase)} · step ${pts[n].step}</text></svg>`;
  }
  async function drawJob(id, quiet) {
    const j = await api(`/api/train/jobs/${id}`).catch(() => null); if (!j) return;
    B.selRunning = j.status === "running";
    const m = j.metrics, steps = m.filter(x => x.event === "step"), last = steps[steps.length - 1];
    const ph = [...m].reverse().find(x => x.event === "phase"), model = m.find(x => x.event === "model"), lay = m.find(x => x.event === "layers");
    const tokz = [...m].reverse().find(x => x.event === "tokenize"), tt = [...m].reverse().find(x => x.event === "teacher_text");
    const mb = [...m].reverse().find(x => x.event === "batch"), sp = [...m].reverse().find(x => x.event === "speed");
    const pe = [...m].reverse().find(x => x.event === "prep");
    const d = j.cfg.design || {};
    const eta = s => s > 3600 ? `${(s / 3600).toFixed(1)} h` : `${Math.round(s / 60)} min`;
    $("#bJob").innerHTML = `<div class="card"><div class="row"><span class="dot ${j.status}"></span><b>${esc(j.cfg.name || j.id)}</b><span class="badge">${ST[j.status] || j.status}</span>${ph && j.status === "running" ? `<span class="faint">${esc(ph.phase)}</span>` : ""}<span class="spacer"></span>${j.status === "running" ? '<button class="btn sm danger" id="bStop">Stop</button>' : ""}</div>
      <div class="kv" style="margin:12px 0"><span>Design</span><span>${esc(START[d.start]?.[0] || d.start)} · ${esc(B.meta.archs[d.arch]?.label || d.arch)}${d.teacher ? ` · teacher ${esc(d.teacher)}` : ""}</span>
        ${model ? `<span>Model</span><span>${(model.params / 1e6).toFixed(1)}M parameters · ${model.layers} layers · vocabulary ${model.vocab.toLocaleString()}</span>` : ""}
        ${lay ? `<span>Inherited layers</span><span class="mono" style="font-size:12px">${lay.keep.join(", ")} of ${lay.of}</span>` : ""}
        ${tt && !steps.length ? `<span>Teacher text</span><span>${tt.done}/${tt.total}</span>` : ""}
        ${pe && !tokz && !steps.length ? `<span>Data</span><span>${pe.stage === "crawl" ? `${pe.total_pages} pages crawled` : `${pe.done ?? ""}${pe.total ? "/" + pe.total : ""} documents cleaned`}</span>` : ""}
        ${sp ? `<span>Speed optimizer</span><span>micro-batch ${sp.batch} × ${sp.accum} · activation checkpointing ${sp.ckpt ? "on" : "off"} · loss chunk ${sp.chunk}${sp.trials ? ` <span class="faint">(${sp.trials.map(t => `${t.batch}${t.ckpt ? " ckpt" : ""}: ${t.tok_s ? num(t.tok_s) + " tok/s" : "too big"}`).join(", ")})</span>` : ""}</span>` : ""}
        ${tokz && !steps.length ? `<span>Tokenized</span><span>${num(tokz.tokens)} of ${num(tokz.target)} tokens</span>` : ""}
        ${last ? `<span>Progress</span><span>${esc(last.phase)} · step ${last.step}/${last.max_steps} · loss ${last.loss}${last.kl != null ? ` (CE ${last.ce}, KL ${last.kl})` : ""} · ${num(last.tok_s)} tokens/s${last.vram_gb ? ` · ${last.vram_gb} GB VRAM` : ""}${mb ? (mb.spill ? " · does not fit the free VRAM – using shared system memory (slower)" : ` · batch lowered to ${mb.batch} × ${mb.accum} to fit the VRAM`) : ""}${j.status === "running" ? ` · ~${eta(last.eta_s)} left` : ""}</span>` : ""}
        ${j.outputs.folder ? `<span>Folder</span><span class="mono" style="font-size:12px;word-break:break-all">${esc(j.outputs.folder)}</span>` : ""}
        ${j.cfg.gguf ? `<span>GGUF</span><span class="mono" style="font-size:12px">${esc(j.cfg.gguf.split(/[\\/]/).pop())}</span>` : ""}</div>
      ${chart(steps)}
      ${j.cfg.export_error && j.status !== "running" ? `<div class="errbox" style="margin-top:8px">${esc(j.cfg.export_error)}</div>` : ""}
      ${j.status !== "running" && (j.cfg.gguf || j.cfg.export_error || j.status === "stopped") ? `<div class="btns" style="margin-top:10px"><button class="btn sm pri" id="bMy">${icon("cube", 14)} Open in My models</button><span class="faint">run it in Ollama or llama.cpp and add it to Flintbox there</span></div>` : ""}
      <h2 style="margin:16px 0 6px">Log</h2><div class="logbox" id="bLog">${esc(j.log)}</div></div>`;
    const lg = $("#bLog"); lg.scrollTop = lg.scrollHeight;
    $("#bMy")?.addEventListener("click", () => showView("mymodels"));
    $("#bStop")?.addEventListener("click", async () => { if (!confirm("Stop this build? The last saved model (every 20 minutes) can still be exported.")) return; await api(`/api/train/jobs/${id}/stop`, { method: "POST" }); drawJob(id); drawJobs(); drawChat(); });
    if (!quiet) $("#bJob").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // ---------------- design assistant ----------------
  function drawChat() {
    const c = $("#bChat"); if (!c) return;
    const training = B.jobs.some(j => j.status === "running");
    const model = S.cfg?.active?.model || "";
    c.innerHTML = `<div class="row" style="gap:8px"><b>${icon("spark", 15)} Design assistant</b><span class="spacer"></span>${B.chat.length ? '<button class="ibtn" id="bcClr" title="Clear">' + icon("trash", 14) + "</button>" : ""}</div>
      <div class="faint" style="margin:4px 0 8px">Uses your Flintbox model${model ? ` (<span class="mono">${esc(model)}</span>)` : ""}. It sees the design and the advisor's numbers.</div>
      <div class="bld-msgs" id="bcMsgs">${B.chat.length ? "" : '<div class="faint">Ask for example: “What is the best model I can train in one night?” or “I want a Hungarian story-writer – which start mode?”</div>'}</div>
      ${training ? '<div class="note">Paused while a model is training – the GPU belongs to the training now.</div>' : ""}
      <div class="row" style="gap:6px;margin-top:8px"><textarea class="inp" id="bcIn" rows="2" placeholder="Ask the assistant…" ${training ? "disabled" : ""}></textarea><button class="btn pri" id="bcSend" ${training || B.busyChat ? "disabled" : ""}>${icon("up", 15)}</button></div>`;
    const box = $("#bcMsgs");
    for (const msg of B.chat) {
      const d = el("div", "bld-msg " + msg.role);
      if (msg.role === "user") d.textContent = msg.content;
      else {
        const m2 = msg.content.match(/```\s*flintbox-design\s*([\s\S]*?)(```|$)/);
        let patch = m2 && m2[1].trim();
        d.innerHTML = MD.render((m2 ? msg.content.replace(m2[0], "") : msg.content).trim());
        if (patch) { try { JSON.parse(patch); } catch { d.append(el("div", "note", "The suggested change was cut off or is not valid JSON – ask again.")); patch = null; } }
        if (patch) {
          const b = el("button", "btn sm pri", `${icon("check", 13)} Apply these changes`);
          b.onclick = () => { try { merge(B.d, JSON.parse(patch)); persist(); drawAll(); toast("Applied to the design"); } catch (e) { toast("The suggestion is not valid JSON", 5000); } };
          const pre = el("div", "faint mono", esc(patch.trim())); pre.style.cssText = "font-size:11px;margin:6px 0;white-space:pre-wrap";
          d.append(pre, b);
        }
      }
      box.append(d);
    }
    if (B.busyChat) box.append(el("div", "faint", "Thinking…"));
    box.scrollTop = box.scrollHeight;
    $("#bcClr")?.addEventListener("click", () => { B.chat = []; drawChat(); });
    const send = async () => {
      const t = $("#bcIn").value.trim(); if (!t || B.busyChat) return;
      B.chat.push({ role: "user", content: t }); B.busyChat = true; drawChat();
      try { const r = await api("/api/builder/assist", { method: "POST", body: { messages: B.chat, design: { ...B.d, hw: hw() } } }); B.chat.push({ role: "assistant", content: r.reply || "(no answer)" }); }
      catch (e) { B.chat.push({ role: "assistant", content: `Error: ${e.message}` }); }
      B.busyChat = false; drawChat();
    };
    $("#bcSend").onclick = send;
    $("#bcIn").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
  }

  return { render };
})();
