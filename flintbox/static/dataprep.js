// Flintbox Data Prep: web sites, files, knowledge bases and Hugging Face datasets -> a training data folder in the format
// of the chosen training type (clean text, chat examples, preference pairs). Flintbox's own language model cleans the
// text and writes the examples with fixed instructions; the program checks every answer.
window.DataPrep = (() => {
  const D = { meta: null, s: null, projects: [], jobs: [], sel: null, st: null, timer: null };
  const root = () => $("#dpRoot");
  const clone = o => JSON.parse(JSON.stringify(o));
  const num = n => n >= 1e9 ? (n / 1e9).toFixed(2) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "K" : String(n);
  const MB = n => n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : (n / 1e6).toFixed(1) + " MB";
  const eta = s => s > 3600 ? `${(s / 3600).toFixed(1)} h` : `${Math.max(1, Math.round(s / 60))} min`;
  const SRC = { local: "files & knowledge bases", web: "web", hf: "Hugging Face", conversations: "conversations" };
  const STYLE = { short: "Short answers", balanced: "Balanced", detailed: "Detailed explanations" };
  // a fetch that fails without an HTTP answer means the program's server is gone (closed, restarted)
  const errText = e => /failed to fetch|networkerror|load failed/i.test(String(e?.message || e))
    ? "Flintbox Data Prep does not answer – the program was closed or restarted. Open it again; a run that was going on stopped and continues from the cache when you prepare again."
    : String(e?.message || e);
  const fmtOf = s => (D.meta.types.find(t => t.id === s.type) || {}).format || "text";

  // web sites: objects {url, depth, max_pages}; plain strings and other key names are accepted too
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
  function normSpec(s) {
    const d = clone(D.meta.default);
    s = { ...d, ...(s || {}) };
    s.sources = { ...d.sources, ...(s.sources || {}) };
    s.sources.urls = normUrls(s.sources.urls);
    s.sources.hf_list = (Array.isArray(s.sources.hf_list) ? s.sources.hf_list : []).filter(h => h && h.name).map(h => ({ name: h.name, config: h.config || "", field: h.field || "text", weight: h.weight ?? 1 }));
    s.sources.files = s.sources.files || []; s.sources.rag = s.sources.rag || []; s.sources.sessions = s.sources.sessions || [];
    s.quality = { ...d.quality, ...(s.quality || {}) }; s.chat = { ...d.chat, ...(s.chat || {}) };
    s.model = { ...(d.model || { provider: "", model: "", parallel: 2, send_private: false, price_hour: 0 }), ...(s.model || {}) };
    return s;
  }

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>Data Prep</h1><p class="lead">Turn web sites, documents and datasets into training data. Choose the sources, what the data is for and a folder – your local model cleans the text and writes it in the format the training needs.</p>
        <div class="bld-grid"><div class="bld-main">
          <div class="card" id="dpProj"></div>
          <h2>1 · Sources</h2><div class="card" id="dpSrc"></div>
          <h2>2 · Training type</h2><div id="dpType"></div>
          <h2>3 · Cleaning and examples</h2><div class="card" id="dpQual"></div>
          <h2>4 · Output folder</h2><div class="card" id="dpOut"></div>
          <div class="card bld-go" id="dpGo"></div>
          <div id="dpRes"></div>
          <h2>Runs</h2><div id="dpJobs"></div><div id="dpJob" style="margin-top:12px"></div>
        </div><aside class="bld-side"><div class="card" id="dpChat"></div><div class="card" id="dpModel" style="margin-top:12px"></div></aside></div>`;
      D.meta = await api("/api/dataprep/meta");
      await window.Machines.load().catch(() => {});
      const saved = localStorage.getItem("flintbox.dataprep.spec");
      D.s = normSpec(saved ? JSON.parse(saved) : null);
      D.projects = await api("/api/dataprep/projects").catch(() => []);
      drawAll();
    }
    await drawJobs();
    if (!D.timer) D.timer = setInterval(tick, 2500);
  }
  async function tick() {
    if (S.view !== "dataprep") return;
    if (D.st?.running || D.jobs.some(j => j.status === "running")) { await drawStatus(); await drawJobs(); if (D.sel) drawJob(D.sel, true); }
  }
  let stT = null;
  function persist() { localStorage.setItem("flintbox.dataprep.spec", JSON.stringify(D.s)); clearTimeout(stT); stT = setTimeout(drawStatus, 500); }
  function drawAll() { drawProj(); drawSrc(); drawType(); drawQual(); drawOut(); drawModel(); drawStatus(); drawChat(); }

  // ---------------- data assistant (assistant.js: finds and checks sources on the web, reviews, sets options) ----------------
  function drawChat() {
    const c = $("#dpChat"); if (!c || D.asst) return;
    D.asst = window.Assistant.mount(c, {
      kind: "dataprep", title: "Data assistant",
      intro: "Your local model with fixed instructions and web access. It finds and checks sources, adds them to the setup, reviews what you found and the prepared result, and looks at images. The preparation itself starts only with your button.",
      examples: ["Find good Hungarian sources about heat pumps and solar panels and add them.", "Review the sources I added – are they good training data?", "Look at the result: is it enough for QLoRA, and what is missing?"],
      getState: () => D.s,
      snapshot: () => clone(D.s),
      restore: s => { D.s = normSpec(s); persist(); drawAll(); },
      apply: patch => { D.s = normSpec(window.Assistant.merge(clone(D.s), patch)); persist(); drawAll(); },
    });
  }

  // ---------------- projects ----------------
  function drawProj() {
    const s = D.s;
    $("#dpProj").innerHTML = `<div class="row" style="gap:8px;flex-wrap:wrap"><div class="field" style="margin:0;min-width:220px;flex:1"><label>Name</label><input class="inp" id="dpName" value="${esc(s.name)}"></div>
        <div class="field" style="margin:0"><label>Saved</label><select class="inp" id="dpPick" style="width:auto"><option value="">${D.projects.length ? "Open a saved one…" : "none saved yet"}</option>${D.projects.map(p => `<option value="${esc(p.id)}" ${p.id === s.id ? "selected" : ""}>${esc(p.name)} · ${esc((D.meta.types.find(t => t.id === p.type) || {}).label || p.type)}</option>`).join("")}</select></div>
        <div class="btns" style="align-self:flex-end"><button class="btn sm" id="dpSave">${icon("check", 13)} Save</button><button class="btn sm ghost" id="dpNew">${icon("plus", 13)} New</button>${s.id ? `<button class="ibtn" id="dpDel" title="Delete this saved setup (the folder stays)">${icon("trash", 14)}</button>` : ""}</div></div>`;
    $("#dpName").oninput = e => { s.name = e.target.value; persist(); if (!s.out_dir) drawOut(); };
    $("#dpPick").onchange = e => { const p = D.projects.find(x => x.id === e.target.value); if (p) { D.s = normSpec(clone(p)); persist(); drawAll(); } };
    $("#dpSave").onclick = () => save(true);
    $("#dpNew").onclick = () => { D.s = normSpec(null); persist(); drawAll(); };
    $("#dpDel")?.addEventListener("click", async () => { if (!confirm(`Delete the saved setup “${s.name}”? The prepared folder is not touched.`)) return; await api(`/api/dataprep/projects/${s.id}`, { method: "DELETE" }); D.projects = D.projects.filter(p => p.id !== s.id); delete s.id; persist(); drawProj(); });
  }
  async function save(say) {
    try {
      const p = await api("/api/dataprep/projects", { method: "POST", body: D.s });
      D.s.id = p.id; persist();
      D.projects = await api("/api/dataprep/projects");
      drawProj(); if (say) toast("Saved");
    } catch (e) { toast(errText(e), 6000); }
  }

  // ---------------- sources ----------------
  function drawSrc() {
    const x = D.s.sources, m = D.meta;
    $("#dpSrc").innerHTML = `<div class="field"><label>Web sites <span class="faint">(crawled like Flintbox RAG: every page below the address)</span></label><div id="dpUrls"></div>
        <div class="row" style="gap:6px;margin-top:6px"><input class="inp mono grow" id="dpUrlIn" placeholder="https://example.com/docs/"><button class="btn sm" id="dpUrlAdd">${icon("plus", 13)} Add</button></div></div>
      <div class="field"><label>Files and folders <span class="faint">(txt, md, pdf, docx, html, code…)</span></label><div id="dpFiles" class="chips"></div>
        <div class="btns"><button class="btn sm" id="dpAddFiles">${icon("file", 13)} Add files</button><button class="btn sm" id="dpAddDir">${icon("folder", 13)} Add folder</button></div></div>
      <div class="field"><label>Knowledge bases (Flintbox RAG)</label><div class="chips">${m.collections.length ? m.collections.map(c => `<button class="chip ${x.rag.includes(c.id) ? "on" : ""}" data-rag="${esc(c.id)}">${icon("book", 12)} ${esc(c.name)}</button>`).join("") : '<span class="faint">none yet</span>'}</div></div>
      <div class="field"><label>Hugging Face datasets <span class="faint">(streamed, mixed by weight; needs the training environment)</span></label><div id="dpHfs"></div>
        <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap"><button class="btn sm" id="dpHfAdd">${icon("plus", 13)} Add dataset</button><span class="faint">amount</span><input class="inp" id="dpHfTok" type="number" min="1" step="1" style="width:90px" value="${Math.round(x.hf_tokens / 1e6)}"><span class="faint">million tokens in all</span>
          ${x.hf_list.length && !(m.env.installed) ? '<span class="badge warn">training environment missing – install it in Flintbox Model Builder › Adapt a model</span>' : ""}</div></div>
      <div class="field"><label>Flintbox conversations <span class="faint">(chat examples as they are – the agent's real answers and tool calls; for chat and preference types)</span></label>
        <details id="dpConvBox" ${x.sessions.length ? "open" : ""}><summary class="faint">${x.sessions.length ? `${x.sessions.length} chosen` : "choose conversations…"}</summary><div class="sessionpick" id="dpConv"><span class="faint">Loading…</span></div>
        <label class="switch" style="margin-top:6px"><input type="checkbox" id="dpConvTools" ${x.session_tools !== false ? "checked" : ""}><span class="tr"></span>Keep tool calls (teaches the agent behaviour)</label></details></div>`;
    api("/api/sessions").then(ss => {
      const box = $("#dpConv"); if (!box) return;
      box.innerHTML = ss.length ? ss.map(se => `<label><input type="checkbox" value="${esc(se.id)}" ${x.sessions.includes(se.id) ? "checked" : ""}>${esc(se.title)} <span class="faint">· ${ago(se.updated)}</span></label>`).join("") : '<span class="faint">No conversations yet.</span>';
      box.querySelectorAll("input").forEach(i => i.onchange = () => { x.sessions = [...box.querySelectorAll("input:checked")].map(e => e.value); $("#dpConvBox summary").textContent = x.sessions.length ? `${x.sessions.length} chosen` : "choose conversations…"; persist(); });
    }).catch(() => {});
    $("#dpConvTools").onchange = e => { x.session_tools = e.target.checked; persist(); };
    const drawUrls = () => {
      const box = $("#dpUrls");
      box.innerHTML = x.urls.length ? x.urls.map((u, i) => `<div class="row bld-src" style="gap:6px"><span class="mono grow" style="font-size:12px;word-break:break-all">${esc(u.url)}</span>
          <select class="inp" data-ud="${i}" style="width:auto" title="How deep to follow links">${[[-1, "all pages"], [0, "this page only"], [1, "1 link deep"], [2, "2 links deep"], [3, "3 links deep"]].map(([v, l]) => `<option value="${v}" ${+u.depth === v ? "selected" : ""}>${l}</option>`).join("")}</select>
          <span class="faint">max</span><input class="inp" data-um="${i}" type="number" min="1" step="50" style="width:80px" value="${u.max_pages || 500}"><span class="faint">pages</span><button class="ibtn" data-ux="${i}" title="Remove">${icon("x", 13)}</button></div>`).join("") : '<span class="faint">none</span>';
      box.querySelectorAll("[data-ud]").forEach(e => e.onchange = () => { x.urls[+e.dataset.ud].depth = +e.value; persist(); });
      box.querySelectorAll("[data-um]").forEach(e => e.oninput = () => { x.urls[+e.dataset.um].max_pages = +e.value; persist(); });
      box.querySelectorAll("[data-ux]").forEach(e => e.onclick = () => { x.urls.splice(+e.dataset.ux, 1); persist(); drawUrls(); });
    };
    const addUrl = () => {
      const v = $("#dpUrlIn").value.trim(); if (!v) return;
      x.urls = normUrls([...x.urls, ...v.split(/[\s,]+/).filter(Boolean)]);
      $("#dpUrlIn").value = ""; persist(); drawUrls();
    };
    $("#dpUrlAdd").onclick = addUrl;
    $("#dpUrlIn").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); addUrl(); } };
    const files = $("#dpFiles");
    const drawFiles = () => { files.innerHTML = x.files.length ? x.files.map((p, i) => `<span class="chip on" title="${esc(p)}">${esc(p.split(/[\\/]/).pop() || p)} <a href="#" data-rm="${i}">×</a></span>`).join("") : '<span class="faint">none</span>'; files.querySelectorAll("[data-rm]").forEach(a => a.onclick = e => { e.preventDefault(); x.files.splice(+a.dataset.rm, 1); persist(); drawFiles(); }); };
    drawFiles();
    $("#dpAddFiles").onclick = async () => { const r = await api("/api/pick-files", { method: "POST", body: {} }).catch(() => ({})); if (r.paths?.length) { x.files = [...new Set([...x.files, ...r.paths])]; persist(); drawFiles(); } };
    $("#dpAddDir").onclick = async () => { const p = await window.MyModels.pickFolder(""); if (p) { x.files = [...new Set([...x.files, p])]; persist(); drawFiles(); } };
    $("#dpSrc").querySelectorAll("[data-rag]").forEach(b => b.onclick = () => { b.classList.toggle("on"); x.rag = [...$("#dpSrc").querySelectorAll("[data-rag].on")].map(e => e.dataset.rag); persist(); });
    const drawHfs = () => {
      const box = $("#dpHfs"), P = m.hf_presets;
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
      box.querySelectorAll("[data-hx]").forEach(e => e.onclick = () => { x.hf_list.splice(+e.dataset.hx, 1); persist(); drawSrc(); });
    };
    drawUrls(); drawHfs();
    $("#dpHfAdd").onclick = () => { const used = new Set(x.hf_list.map(h => h.name + "/" + (h.config || ""))); const p = m.hf_presets.find(p2 => !used.has(p2.name + "/" + (p2.config || ""))) || m.hf_presets[0]; x.hf_list.push({ name: p.name, config: p.config, field: p.field, weight: 1 }); persist(); drawSrc(); };
    $("#dpHfTok").oninput = e => { x.hf_tokens = Math.max(1, +e.target.value || 1) * 1e6; persist(); };
  }

  // ---------------- training type ----------------
  function drawType() {
    const s = D.s, m = D.meta;
    $("#dpType").innerHTML = `<div class="dp-types">${m.types.map(t => `<button class="card bld-mode ${s.type === t.id ? "on" : ""}" data-t="${t.id}"><b>${esc(t.label)}${t.top ? ' <span class="badge acc">most used</span>' : ""}</b><span class="faint">${esc(t.desc)}</span></button>`).join("")}</div>
      <div class="faint" style="margin-top:8px">Output: <b>${esc(m.formats[fmtOf(s)])}</b>${fmtOf(s) !== "text" ? " written by your local model from the cleaned text, plus the cleaned text itself" : ""}. The folder can also train: ${m.suits[fmtOf(s)].map(id => esc(m.types.find(t => t.id === id)?.label || id)).join(", ")}.</div>`;
    $("#dpType").querySelectorAll("[data-t]").forEach(b => b.onclick = () => { s.type = b.dataset.t; persist(); drawType(); drawQual(); });
  }

  // ---------------- cleaning and examples ----------------
  function drawQual() {
    const q = D.s.quality, c = D.s.chat, f = fmtOf(D.s);
    $("#dpQual").innerHTML = `<div class="row" style="gap:18px;flex-wrap:wrap">
        <label class="switch"><input type="checkbox" id="dpRules" ${q.rules ? "checked" : ""}><span class="tr"></span>Clean with rules</label>
        <label class="switch"><input type="checkbox" id="dpDup" ${q.dedupe ? "checked" : ""}><span class="tr"></span>Remove duplicates</label>
        <span class="fgrp"><span class="faint">shortest document</span><input class="inp" id="dpMin" type="number" min="0" step="50" style="width:90px" value="${q.min_chars}"><span class="faint">characters</span></span></div>
      <div class="faint" style="margin:4px 0 10px">Rules: menus, cookie notices and footers repeated across a site, broken lines, short or garbled pages (few letters, broken encoding, mostly repeated lines) go.</div>
      <div class="field"><label>Clean with the local model</label><select class="inp" id="dpLlm" style="max-width:420px">
          <option value="off" ${q.llm === "off" ? "selected" : ""}>Off – rules only</option><option value="web" ${q.llm === "web" ? "selected" : ""}>Web pages (recommended)</option><option value="all" ${q.llm === "all" ? "selected" : ""}>All text (files and knowledge bases too)</option></select>
        <div class="faint">The model rewrites each page into clean running text: content word for word, menus and the rest dropped. One call per ~6,000 characters.</div></div>
      ${f !== "text" ? `<h4 style="margin:14px 0 6px">${f === "preference" ? "Chat examples and preference pairs" : "Chat examples"}</h4>
      <div class="grid4"><div class="field"><label>Questions per piece</label><input class="inp" id="dpPairs" type="number" min="1" max="8" value="${c.pairs}"><div class="faint">from every ~3,500 characters</div></div>
        <div class="field"><label>Answer style</label><select class="inp" id="dpStyle">${D.meta.styles.map(k => `<option value="${k}" ${c.style === k ? "selected" : ""}>${STYLE[k] || k}</option>`).join("")}</select></div>
        <div class="field"><label>Evaluation share</label><input class="inp" id="dpEval" type="number" min="0" max="50" step="1" value="${Math.round(c.eval_share * 100)}"><div class="faint">% kept apart for testing</div></div>
        <div class="field"><label>At most</label><input class="inp" id="dpMax" type="number" min="0" step="50" value="${c.max_pieces}"><div class="faint">pieces (0 = all)</div></div></div>
      <div class="field"><label>System message of the examples <span class="faint">(optional – the role the trained model gets)</span></label><input class="inp" id="dpSys" value="${esc(c.system)}" placeholder="You are the support assistant of …"></div>
      <div class="faint">Every example is checked: valid JSON, the answer grounded in the source text (most of its words occur there), no “according to the text”, no duplicate questions.${f === "preference" ? " The rejected answer is the model's answer without the text; the model then checks it against the text, and the pair stays only when it is clearly worse (wrong, missing facts, vague)." : ""}</div>` : ""}`;
    $("#dpRules").onchange = e => { q.rules = e.target.checked; persist(); };
    $("#dpDup").onchange = e => { q.dedupe = e.target.checked; persist(); };
    $("#dpMin").oninput = e => { q.min_chars = Math.max(0, +e.target.value); persist(); };
    $("#dpLlm").onchange = e => { q.llm = e.target.value; persist(); };
    if (f === "text") return;
    $("#dpPairs").oninput = e => { c.pairs = Math.min(8, Math.max(1, +e.target.value || 1)); persist(); };
    $("#dpStyle").onchange = e => { c.style = e.target.value; persist(); };
    $("#dpEval").oninput = e => { c.eval_share = Math.min(50, Math.max(0, +e.target.value || 0)) / 100; persist(); };
    $("#dpMax").oninput = e => { c.max_pieces = Math.max(0, +e.target.value || 0); persist(); };
    $("#dpSys").oninput = e => { c.system = e.target.value; persist(); };
  }

  // ---------------- output folder ----------------
  function drawOut() {
    const s = D.s;
    const dflt = `${D.meta.default_root}\\${(s.name || "my-data").trim().replace(/[^\p{L}\p{N}_\-]+/gu, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "my-data"}`;
    $("#dpOut").innerHTML = `<div class="row" style="gap:6px"><span class="mono grow" id="dpOutPath" style="font-size:12px;word-break:break-all">${esc(s.out_dir || dflt)}</span>${s.out_dir ? `<button class="btn sm ghost" id="dpOutReset">Default</button>` : ""}<button class="btn sm" id="dpOutPick">${icon("folder", 13)} Choose</button></div>
      <div class="faint" style="margin-top:4px">An empty or new folder (or one prepared here before). Flintbox Model Builder reads it from there.</div>`;
    $("#dpOutPick").onclick = async () => { const p = await window.MyModels.pickFolder(s.out_dir || ""); if (p) { s.out_dir = p; persist(); drawOut(); } };
    $("#dpOutReset")?.addEventListener("click", () => { s.out_dir = ""; persist(); drawOut(); });
  }

  // ---------------- the local model ----------------
  // which connection does the work: "" = the one of Settings › Models
  function modelPick() {
    const c = D.s.model, ps = D.meta.providers || [], a = D.meta.model || {};
    const rent = String(c.provider).startsWith("machine:") ? window.Machines.byId(c.provider.slice(8)) : null;
    const p = rent ? { name: rent.name, models: [], local: false, rent } : c.provider ? ps.find(x => x.id === c.provider) : ps.find(x => x.id === a.provider);
    return { c, ps, p, name: c.provider ? c.model : a.model, local: p ? p.local : !c.provider, gone: !!c.provider && !p };
  }
  function drawModel() {
    const P = D.meta.prompts, { c, ps, p, name, local, gone } = modelPick();
    $("#dpModel").innerHTML = `<b>${icon("spark", 15)} Model</b>
      <div class="field" style="margin-top:8px"><label>Connection</label><select class="inp" id="dpProv"><option value="">As in Settings › Models${D.meta.model?.model ? ` (${esc(D.meta.model.model)})` : ""}</option>${ps.map(x => `<option value="${esc(x.id)}" ${c.provider === x.id ? "selected" : ""}>${esc(x.name)}${x.local ? "" : " · another computer"}</option>`).join("")}${window.Machines.all().map(x => `<option value="machine:${esc(x.id)}" ${c.provider === "machine:" + x.id ? "selected" : ""}>${esc(x.name)} · rented machine</option>`).join("")}</select></div>
      <div class="btns" style="margin:-4px 0 8px"><button class="btn sm ghost" id="dpMach">${icon("sliders", 13)} Rented machines…</button></div>
      ${p?.rent ? `<div class="faint" style="margin-bottom:8px">Flintbox starts the model there when you press Prepare. ${esc(window.Machines.limitText(p.rent))}</div>` : ""}
      ${c.provider ? `<div class="field"><label>Model</label><input class="inp mono" id="dpMod" list="dpModList" value="${esc(c.model)}" placeholder="${p?.rent ? "Hugging Face name, e.g. Qwen/Qwen3-32B" : esc((p?.models || [])[0] || "the connection's first model")}"><datalist id="dpModList">${(p?.models || []).map(m => `<option value="${esc(m)}">`).join("")}</datalist></div>` : ""}
      <div class="field" ${p?.rent ? 'style="display:none"' : ""}><label>Price per hour <span class="faint">(optional, for the estimate)</span></label><input class="inp" id="dpPrice" type="number" min="0" step="0.01" style="width:90px" value="${c.price_hour || ""}" placeholder="0">
        <div class="faint">For example a rented GPU's hourly rate; the run shows its cost so far.</div></div>
      <div class="field"><label>Requests at a time</label><input class="inp" id="dpPar" type="number" min="1" max="${D.meta.max_parallel || 64}" style="width:90px" value="${c.parallel}">
        <div class="faint">2 suits one local GPU. A rented GPU or a paid service answers many at once: 16 to 64.</div></div>
      <div style="margin:6px 0">${gone ? `<div class="errbox">The connection or machine chosen before does not exist any more. Choose another one above.</div>` : local ? `<span class="badge ok">on this computer</span>` : `<span class="badge warn">${p?.rent ? "rented machine" : "another computer"}</span> <span class="faint">The text the model reads goes to ${esc(p?.name || "it")}.</span>`}</div>
      ${local || gone ? "" : `<label class="switch"><input type="checkbox" id="dpPriv" ${c.send_private ? "checked" : ""}><span class="tr"></span>Send my files and knowledge bases too</label>
        <div class="faint" style="margin:2px 0 6px">Off: only web pages and Hugging Face data may go there; a setup with your own files does not start.</div>`}
      <div class="faint">It cleans the text and writes the examples; nothing trains meanwhile, so it may use the GPU.</div>
      <div class="btns" style="margin-top:8px"><button class="btn sm" id="dpCheck" ${p?.rent ? 'style="display:none"' : ""}>${icon("check", 13)} Check it answers</button><button class="btn sm ghost" id="dpSet">${icon("sliders", 13)} Settings</button></div><div class="faint" id="dpCheckRes" style="margin-top:6px"></div>
      <h4 style="margin:14px 0 6px">Built-in instructions</h4><div class="faint" style="margin-bottom:6px">Fixed, so the model works the same way every time. Thinking is switched off and the temperature kept low.</div>
      ${[["clean", "Cleaning"], ["examples", "Writing examples"], ["rejected", "Rejected answer (preference)"], ["judge", "Checking a pair (preference)"]].map(([k, l]) => `<details class="dp-prompt"><summary>${l}</summary><pre>${esc(P[k])}</pre></details>`).join("")}`;
    $("#dpSet").onclick = () => $("#openSettings").click();
    $("#dpProv").onchange = e => {
      c.provider = e.target.value; c.model = ""; c.send_private = false;
      const m = c.provider.startsWith("machine:") && window.Machines.byId(c.provider.slice(8));
      if (m) { c.parallel = Math.max(c.parallel, 32); c.price_hour = m.price_hour || 0; }
      persist(); drawModel();
    };
    $("#dpMach").onclick = () => window.Machines.open(() => { if (String(c.provider).startsWith("machine:") && !window.Machines.byId(c.provider.slice(8))) { c.provider = ""; persist(); } drawModel(); });
    $("#dpMod")?.addEventListener("input", e => { c.model = e.target.value.trim(); persist(); });
    $("#dpPriv")?.addEventListener("change", e => { c.send_private = e.target.checked; persist(); });
    $("#dpPrice").oninput = e => { c.price_hour = Math.max(0, +e.target.value || 0); persist(); };
    $("#dpPar").oninput = e => { c.parallel = Math.min(D.meta.max_parallel || 64, Math.max(1, Math.round(+e.target.value) || 1)); persist(); };
    $("#dpCheck").onclick = async e => {
      e.target.disabled = true; $("#dpCheckRes").textContent = "Asking…";
      try { const r = await api("/api/dataprep/check-model", { method: "POST", body: { model: D.s.model } }); $("#dpCheckRes").innerHTML = `<span class="badge ok">answers</span> ${esc(r.model)}`; }
      catch (er) { $("#dpCheckRes").innerHTML = `<span class="badge err">no answer</span> ${esc(errText(er))}`; }
      e.target.disabled = false;
    };
  }

  // ---------------- prepare + status ----------------
  async function drawStatus() {
    const box = $("#dpGo"); if (!box) return;
    let st;
    try { st = await api("/api/dataprep/status", { method: "POST", body: D.s }); }
    catch (e) { box.innerHTML = `<div class="errbox">${esc(errText(e))}</div>`; return; }
    const wasRunning = D.st?.running;
    D.st = st;
    if (!D.s.out_dir && $("#dpOutPath")) $("#dpOutPath").textContent = st.dir;  // another setup of this name may have the usual folder
    const m = st.manifest;
    if (st.running) {
      const j = await api(`/api/train/jobs/${st.running}`).catch(() => null);
      const ev = j ? [...j.metrics].reverse().find(e => e.event === "prep") : null, ph = j ? [...j.metrics].reverse().find(e => e.event === "phase") : null;
      let det = "";
      if (ev?.stage === "crawl") det = `${ev.pages} pages from ${esc(ev.site)} (${ev.total_pages} in all)`;
      else if (ev?.stage === "web" || ev?.stage === "local") det = `${ev.done}/${ev.total} ${ev.stage === "web" ? "pages" : "documents"} · ${ev.docs} kept · ${MB(ev.chars)}${ev.eta_s ? ` · ~${eta(ev.eta_s)} left` : ""}`;
      else if (ev?.stage === "hf") det = `${num(Math.round(ev.chars / 4))} of ~${num(Math.round(ev.target / 4))} tokens · ${ev.docs.toLocaleString()} documents`;
      else if (ev?.stage === "examples") det = `${ev.done}/${ev.total} pieces · ${ev.examples.toLocaleString()} examples${fmtOf(D.s) === "preference" ? ` · ${ev.pairs.toLocaleString()} pairs` : ""}${ev.eta_s ? ` · ~${eta(ev.eta_s)} left` : ""}`;
      const llm = ev?.llm ? ` · model: ${ev.llm.calls} calls, ${ev.llm.cached} from cache${ev.llm.errors ? `, ${ev.llm.errors} errors` : ""}` : "";
      const run = j ? runCost(j, ev) : "";
      box.innerHTML = `<div class="row" style="gap:8px"><span class="spin">${icon("refresh", 14)}</span><b>${st.stopping ? "Stopping…" : esc(ph?.phase || "Preparing…")}</b><span class="spacer"></span>${st.stopping ? "" : '<button class="btn sm danger" id="dpStop">Stop</button>'}</div>
        <div class="faint" style="margin-top:4px">${det}${llm}</div>${run ? `<div class="faint" style="margin-top:2px">${run}</div>` : ""}`;
      if (!st.stopping) $("#dpStop").onclick = async () => { await api(`/api/train/jobs/${st.running}/stop`, { method: "POST" }); setTimeout(drawStatus, 800); };
      return;
    }
    const ok = m && m.complete;
    box.innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><button class="btn pri" id="dpGoBtn">${icon("spark", 15)} ${ok ? "Prepare again" : "Prepare the data"}</button>
      ${ok ? `<span class="badge ${st.up_to_date ? "ok" : "warn"}">${st.up_to_date ? "ready" : "the sources or settings changed"}</span><span class="faint">${ago(m.created)}</span>` : `<span class="faint">Unchanged pieces come from the cache when you prepare again, so a stopped run continues where it was.</span>`}</div>`;
    $("#dpGoBtn").onclick = start;
    if (wasRunning || !D.resShown || D.resDir !== st.dir) drawResult();
  }
  // what the run did so far: writing speed of all requests together, and with a price per hour its cost
  function runCost(j, ev) {
    const secs = Math.max(1, Date.now() / 1000 - j.started), price = +(D.s.model?.price_hour || 0);
    const tok = ev?.llm?.chars_out ? Math.round(ev.llm.chars_out / 4 / secs) : 0;
    const parts = [];
    if (tok) parts.push(`writing ~${tok.toLocaleString()} tokens/s`);
    if (price > 0) {
      parts.push(`~$${(secs / 3600 * price).toFixed(2)} so far`);
      if (ev?.eta_s) parts.push(`~$${(ev.eta_s / 3600 * price).toFixed(2)} more for this stage`);
    }
    return parts.join(" · ");
  }
  async function start(e) {
    e.target.disabled = true;
    try {
      await save(false);
      const j = await api("/api/dataprep/start", { method: "POST", body: D.s });
      D.sel = j.id; toast("Preparing the data"); await drawStatus(); await drawJobs(); drawJob(j.id, true);
    } catch (er) { toast(errText(er), 7000); e.target.disabled = false; }
  }

  // ---------------- the result ----------------
  async function drawResult() {
    const box = $("#dpRes"), st = D.st, m = st?.manifest;
    D.resShown = true; D.resDir = st?.dir;
    if (!m || !m.complete) { box.innerHTML = ""; return; }
    const c = m.counts || {}, f = m.format;
    const src = Object.entries(m.sources || {}).map(([k, v]) => `${SRC[k] || k}: ${v.docs.toLocaleString()} documents · ${MB(v.chars)}`).join("<br>");
    const drop = Object.entries(m.dropped || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${esc(k)} ${v.toLocaleString()}`).join(", ");
    box.innerHTML = `<h2>Result</h2><div class="card"><div class="kv">
        <span>Folder</span><span class="mono" style="font-size:12px;word-break:break-all">${esc(st.dir)}</span>
        <span>For</span><span>${esc((D.meta.types.find(t => t.id === m.type) || {}).label || m.type)} · ${esc(D.meta.formats[f] || f)}</span>
        <span>Text</span><span>${m.docs.toLocaleString()} documents · ~${num(m.tokens_est)} tokens<br><span class="faint">${src}</span></span>
        ${f !== "text" ? `<span>Chat examples</span><span>${(c.chat_train || 0).toLocaleString()} train · ${(c.chat_eval || 0).toLocaleString()} evaluation <span class="faint">(from ${(c.pieces || 0).toLocaleString()} pieces${c.conversations ? ` and ${c.conversations.toLocaleString()} from conversations` : ""})</span></span>` : ""}
        ${f === "preference" ? `<span>Preference pairs</span><span>${(c.pref_train || 0).toLocaleString()} train · ${(c.pref_eval || 0).toLocaleString()} evaluation</span>` : ""}
        ${m.model ? `<span>Model</span><span class="mono" style="font-size:12px">${esc(m.model)}${m.llm ? ` <span class="faint">· ${m.llm.calls} calls, ${m.llm.cached} from cache, ${Math.round(m.llm.secs / 60)} min</span>` : ""}</span>` : ""}
        ${drop ? `<span>Removed</span><span class="faint">${drop}</span>` : ""}</div>
      <div class="btns" style="margin-top:12px"><button class="btn sm" id="dpOpen">${icon("folder", 13)} Open folder</button><button class="btn sm" id="dpPrev">${icon("eye", 13)} Look at examples</button>
        <button class="btn sm" id="dpMB">${icon("build", 13)} Train with it in Flintbox Model Builder</button></div>
      <div id="dpPrevBox"></div></div>`;
    $("#dpOpen").onclick = () => api("/api/open-folder", { method: "POST", body: { path: st.dir } }).catch(er => toast(er.message, 5000));
    $("#dpPrev").onclick = async () => {
      const p = await api("/api/dataprep/preview", { method: "POST", body: { dir: st.dir, n: 3 } }).catch(er => { toast(er.message, 5000); return null; });
      if (!p) return;
      $("#dpPrevBox").innerHTML = Object.entries(p).map(([file, rows]) => `<h4 style="margin:14px 0 6px" class="mono">${esc(file)}</h4>${rows.length ? rows.map(r => `<div class="dp-ex">${showRec(r)}</div>`).join("") : '<span class="faint">empty</span>'}`).join("");
    };
    $("#dpMB").onclick = () => launchApp("modelbuilder");
  }
  function showRec(r) {
    const msgs = ms => (ms || []).map(x => `<div><span class="badge">${esc(x.role)}</span> ${esc(x.content)}</div>`).join("");
    if (r.messages) return msgs(r.messages);
    if (r.chosen) return `${msgs(r.prompt)}<div class="faint" style="margin-top:4px">chosen</div>${msgs(r.chosen)}<div class="faint" style="margin-top:4px">rejected</div>${msgs(r.rejected)}`;
    return `<div class="faint">${esc(r.title || r.url || r.path || r.dataset || "")}</div><div style="white-space:pre-wrap">${esc(r.text || "")}</div>`;
  }

  // ---------------- runs ----------------
  const ST = { running: "running", done: "done", failed: "failed", stopped: "stopped", interrupted: "interrupted" };
  async function drawJobs() {
    D.jobs = await api("/api/dataprep/jobs").catch(() => []);
    const box = $("#dpJobs"); if (!box) return;
    box.innerHTML = '<div class="list jobs" id="dpJobList"></div>';
    const list = $("#dpJobList");
    if (!D.jobs.length) list.append(el("div", "li", '<span class="muted">No runs yet.</span>'));
    for (const j of D.jobs.slice(0, 12)) {
      const li = el("div", "li" + (D.sel === j.id ? " on" : ""), `<span class="dot ${j.status}"></span><div class="grow"><div class="nm">${esc(j.name || j.id)}</div><div class="faint">${esc(j.base_model)} · ${ago(j.started)}</div></div><span class="badge">${ST[j.status] || j.status}</span>`);
      li.onclick = () => { D.sel = j.id; list.querySelectorAll(".li").forEach(x => x.classList.remove("on")); li.classList.add("on"); drawJob(j.id); };
      list.append(li);
    }
  }
  async function drawJob(id, quiet) {
    const j = await api(`/api/train/jobs/${id}`).catch(() => null); if (!j) return;
    $("#dpJob").innerHTML = `<div class="card"><div class="row"><span class="dot ${j.status}"></span><b>${esc(j.cfg.name || j.id)}</b><span class="badge">${ST[j.status] || j.status}</span><span class="spacer"></span><span class="faint mono" style="font-size:12px">${esc(j.cfg.out_dir || "")}</span></div>
      ${j.cfg.error ? `<div class="errbox" style="margin-top:8px">${esc(j.cfg.error)}</div>` : ""}<div class="logbox" id="dpLog" style="margin-top:10px">${esc(j.log)}</div></div>`;
    const lg = $("#dpLog"); lg.scrollTop = lg.scrollHeight;
    if (!quiet) $("#dpJob").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return { render, normUrls, normSpec: s => normSpec(s), errText, _setMeta: m => { D.meta = m; } };
})();
