// Flintbox LoRa – Elemzés: recognises a model (Hugging Face repo, GGUF, Ollama, local folder or a training) and shows its
// layer stack, quantization, memory needs, what a LoRA training changed, and a knowledge base's vector space.
window.Insight = (() => {
  const I = { rep: null, tab: "layers", colorBy: "comp", sys: null, layer: null, cell: null, ctx: 8192, kvq: "f16", cmp: null, cmpData: null, vec: null };
  const root = () => $("#insRoot");
  const COMP_COL = { embed: "#8b93a1", ple: "#6f7682", attn: "#7aa2d6", linear_attn: "#7fb39a", mlp: "#c9a26b", router: "#b0b4bb", experts: "#c98f6b",
    shared: "#b98aa6", conn: "#6fa8b8", norm: "#55595f", mtp: "#a89cd0", head: "#9aa0a8", vision: "#d0b48a", other: "#666b72" };
  const qCol = bpw => bpw == null ? "#666b72" : bpw <= 2.6 ? "#c56f6f" : bpw <= 3.6 ? "#d08b72" : bpw <= 4.7 ? "#c9a26b" : bpw <= 5.7 ? "#aab36f" : bpw <= 7 ? "#7fb39a" : bpw <= 9 ? "#6fa8b8" : bpw <= 16 ? "#7aa2d6" : "#9aa0a8";
  const fP = n => n == null ? "–" : n >= 1e9 ? (n / 1e9).toFixed(n >= 1e10 ? 1 : 2) + "B" : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e8 ? 0 : 1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(n);
  const fB = b => b == null ? "–" : b >= 2 ** 30 ? (b / 2 ** 30).toFixed(b >= 10 * 2 ** 30 ? 1 : 2) + " GB" : b >= 2 ** 20 ? (b / 2 ** 20).toFixed(0) + " MB" : (b / 1024).toFixed(0) + " KB";
  const MIX = { attn: ["A", "Teljes figyelem (KV-cache-t használ)"], linear: ["L", "Lineáris figyelem / SSM (állandó memória)"], none: ["·", "Nincs token-keverő"] };

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>Elemzés</h1><p class="lead">Add meg a modellt – Hugging Face azonosító, GGUF fájl, Ollama modell, helyi mappa vagy egy tanításod –, a Flintbox felismeri a felépítését, és megmutatja a rétegeket, a kvantálást, a memóriaigényt, a LoRA tanítás után pedig azt, hogy hol és mennyit változott. A súlyokat nem tölti le: a fájlok fejlécéből dolgozik.</p>
        <div class="card"><div class="row" style="gap:6px"><input class="inp mono" id="insSrc" placeholder="pl. Qwen/Qwen2.5-1.5B-Instruct · unsloth/…-GGUF · qwen3:4b · C:\\modellek\\x.gguf" style="font-size:12.5px"><button class="btn pri" id="insGo">Elemzés</button></div>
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
      group("Tanítások", s.jobs.filter(j => j.status !== "running").slice(0, 10).map(j => `<button class="chip" data-s="job:${esc(j.id)}" title="${esc(j.base)}">${esc(j.name || j.id)}</button>`)) +
      group("Ollama", s.ollama.slice(0, 14).map(m => `<button class="chip" data-s="ollama:${esc(m)}">${esc(m)}</button>`)) +
      group("Letöltött GGUF", s.local.slice(0, 8).map(f => `<button class="chip" data-s="${esc(f.path)}" title="${esc(f.path)}">${esc(f.path.split(/[\\/]/).pop())}</button>`)) +
      group("Alapmodellek", s.bases.slice(0, 8).map(b => `<button class="chip" data-s="${esc(b)}">${esc(b.split(/[\\/]/).slice(-2).join("/"))}</button>`));
    $("#insSugg").querySelectorAll("[data-s]").forEach(b => b.onclick = () => open(b.dataset.s));
  }
  async function open(src, file) {
    src = (src || "").trim(); if (!src) return;
    await render();
    $("#insSrc").value = src;
    const body = $("#insBody");
    body.innerHTML = `<div class="card"><span class="muted">Felismerés és elemzés… (Hugging Face modellnél a fájlfejlécek letöltése néhány másodperc)</span></div>`;
    try { I.rep = await api(`/api/insight/analyze?src=${encodeURIComponent(src)}${file ? "&file=" + encodeURIComponent(file) : ""}`); }
    catch (e) { body.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    I.layer = null; I.cell = null; I.cmpData = null;
    I.ctx = Math.min(I.rep.arch.context || 8192, 8192);
    if (I.tab === "lora" && !I.rep.lora) I.tab = "layers";
    if (I.rep.lora && src.startsWith("job:")) I.tab = "lora";
    draw();
  }

  // ---------------------------------------------------------------- report
  function draw() {
    const R = I.rep, a = R.arch, t = R.totals, body = $("#insBody");
    const kind = { hf: "Hugging Face", file: "GGUF fájl", folder: "Helyi mappa", ollama: "Ollama" }[R.source.kind] || R.source.kind;
    const variants = (R.source.variants || []).filter(f => !/mmproj|imatrix/i.test(f) && !/-0000[2-9]-of-|-000[1-9]\d-of-/.test(f));
    const facts = [
      ["Architektúra", `${esc(a.architecture || "?")}${a.model_type && a.model_type !== a.architecture ? ` <span class="faint">(${esc(a.model_type)})</span>` : ""}`],
      ["Paraméter", `${fP(t.core_params ?? t.params)}${t.lookup_params > 0.05 * t.params ? ` <span class="faint">+ ${fP(t.lookup_params)} beágyazási tábla</span>` : ""}`],
      t.moe ? ["Aktív / token", `${fP(t.active_params)} <span class="faint">(${a.experts_used}/${a.experts} szakértő)</span>`] : null,
      ["Rétegek", `${a.layers ?? R.layers.length}${t.hybrid ? ` <span class="faint">(${R.layers.filter(L => L.mixer === "linear").length} lineáris + ${R.layers.filter(L => L.mixer === "attn" && L.kind !== "mtp").length} teljes figyelem)</span>` : ""}`],
      ["Rejtett méret", a.hidden ?? "–"],
      ["Figyelemfejek", a.heads ? `${a.heads} · KV: ${a.kv_heads ?? "?"}${a.kv_heads && a.heads && a.kv_heads < a.heads ? ` <span class="faint">(GQA ${a.heads / a.kv_heads}:1)</span>` : ""}` : "–"],
      ["Kontextus", a.context ? a.context.toLocaleString() + " token" : "–"],
      ["Szótár", a.vocab ? a.vocab.toLocaleString() : "–"],
      ["Formátum", `${R.format === "gguf" ? "GGUF" : "safetensors"} · átlag ${t.bpw} bit/súly`],
      ["Méret", fB(t.bytes)],
    ].filter(Boolean);
    const tabs = [["layers", "Rétegek"], ["quant", "Kvantálás"], ["memory", "Memória"], ...(R.lora ? [["lora", "LoRA változás"]] : []), ["vectors", "Vektortér"]];
    body.innerHTML = `<div class="card"><div class="row"><div class="grow"><h3 style="margin:0">${esc(R.source.job_name || a.name || R.source.ref)}</h3>
        <div class="faint mono" style="font-size:12px">${esc(kind)} · ${esc(R.source.ref)}${R.source.file ? " · " + esc(R.source.file) : ""}</div></div>
        ${variants.length > 1 ? `<select class="inp" id="insVar" style="max-width:280px;font-size:12px"><option value="">${R.format === "gguf" ? "GGUF változat…" : "GGUF változat elemzése…"}</option>${variants.map(f => `<option ${f === R.source.file ? "selected" : ""}>${esc(f)}</option>`).join("")}</select>` : ""}</div>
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
      const segs = parts.map(([v, col, k]) => { const w = (W - LW - 8) * v / max; const s = `<rect x="${x.toFixed(1)}" y="${i * rh + 1}" width="${Math.max(w, .5).toFixed(1)}" height="${rh - 2}" fill="${col}"><title>${L.index}. réteg · ${esc(k)}: ${fP(v)}</title></rect>`; x += w; return s; }).join("");
      const mx = L.kind === "mtp" ? ["M", "MTP – több-token előrejelző réteg (spekulatív dekódoláshoz)"] : MIX[L.mixer] || MIX.none;
      return `<g class="lrow ${I.layer === i ? "sel" : ""}" data-i="${i}"><rect x="0" y="${i * rh}" width="${W}" height="${rh}" fill="transparent"/><text x="2" y="${i * rh + rh - 3}" font-size="${Math.min(11, rh - 2)}">${L.index}</text><text x="34" y="${i * rh + rh - 3}" font-size="${Math.min(11, rh - 2)}" class="${L.mixer}"><title>${mx[1]}</title>${mx[0]}</text>${segs}</g>`;
    }).join("");
    const qLegend = R.quant.map(q => `<span><i style="background:${qCol(q.bpw)}"></i>${esc(q.type)} <span class="faint">${q.bpw} bit · ${(q.share * 100).toFixed(1)}%</span></span>`).join("");
    const globals = R.globals.map(g => `<div class="glob"><b>${esc(g.label)}</b> <span class="faint">${fP(g.params)} · ${fB(g.bytes)} · ${Object.keys(g.quant).join(", ")}</span><div class="faint mono" style="font-size:11px">${g.tensors.slice(0, 4).map(t => `${esc(t.name)} [${t.shape.join("×")}]`).join(" · ")}</div></div>`).join("");
    box.innerHTML = `<div class="insgrid"><div class="card"><div class="row" style="gap:6px;margin-bottom:8px"><span class="faint">Színezés:</span><button class="chip ${I.colorBy === "comp" ? "on" : ""}" data-c="comp">Komponens</button><button class="chip ${I.colorBy === "quant" ? "on" : ""}" data-c="quant">Kvantálás</button>
        <span class="spacer"></span><span class="faint" style="font-size:12px"><b class="attn">A</b> figyelem · <b class="linear">L</b> lineáris · <b>M</b> MTP</span></div>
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
      R.layers.forEach(L => { const k = L.kind === "mtp" ? "MTP" : `${L.kind === "moe" ? "MoE" : "Sűrű"} · ${L.mixer === "linear" ? "lineáris" : "figyelem"}`; kinds[k] = (kinds[k] || 0) + 1; });
      d.innerHTML = `<h4 class="evh" style="margin-top:0">Felépítés</h4>${Object.entries(kinds).map(([k, v]) => `<div class="it">${v} × ${esc(k)}</div>`).join("")}
        <p class="faint" style="margin-top:10px">Kattints egy rétegre a tenzorjaihoz. A sáv hossza a réteg paraméterszámával arányos.</p>
        ${R.totals.moe ? `<p class="faint">MoE: tokenenként csak ${R.arch.experts_used} szakértő fut a ${R.arch.experts}-ből, ezért a számítás ${fP(R.totals.active_params)}, a tárolás viszont ${fP(R.totals.core_params)} paraméter.</p>` : ""}
        ${R.totals.hybrid ? `<p class="faint">Hibrid: a lineáris rétegek állandó méretű állapotot tartanak, csak a teljes figyelem rétegek KV-cache-e nő a kontextussal.</p>` : ""}`;
      return;
    }
    const L = R.layers[I.layer];
    d.innerHTML = `<div class="row"><h4 class="evh grow" style="margin:0">${L.index}. réteg</h4><span class="badge">${L.kind === "mtp" ? "MTP" : L.kind === "moe" ? "MoE" : "sűrű"} · ${L.mixer === "linear" ? "lineáris" : L.mixer === "attn" ? "figyelem" : "–"}</span></div>
      <div class="faint">${fP(L.params)} paraméter · ${fB(L.bytes)}</div>
      <table class="evtab" style="margin-top:8px"><thead><tr><th>Tenzor</th><th>Alak</th><th>Típus</th><th>Param.</th></tr></thead><tbody>
      ${L.tensors.map(t => `<tr><td class="mono" style="font-size:11.5px"><i class="sw" style="background:${COMP_COL[t.comp]}"></i>${esc(t.name)}${t.count > 1 ? ` <span class="faint">×${t.count}</span>` : ""}</td><td class="mono" style="font-size:11.5px">${t.shape.join("×")}</td><td>${esc(t.type)}</td><td>${fP(t.params)}</td></tr>`).join("")}</tbody></table>`;
  }

  // ---------------------------------------------------------------- quantization
  function drawQuant(box) {
    const R = I.rep, vram = (I.sys?.gpu?.vram_gb || 0) * 2 ** 30, ram = (I.sys?.ram_gb || 0) * 2 ** 30;
    const fit = b => vram && b < vram * 0.92 ? '<span class="badge ok">befér a GPU-ba</span>' : ram && b < (vram + ram) * 0.8 ? '<span class="badge warn">GPU + RAM</span>' : '<span class="badge err">nem fér el</span>';
    box.innerHTML = `<div class="insgrid"><div class="card"><h4 class="evh" style="margin-top:0">Pontosság típusonként</h4>
        ${R.quant.map(q => `<div class="qrow"><span class="mono">${esc(q.type)}</span><div class="bar big"><i style="width:${(q.share * 100).toFixed(1)}%;background:${qCol(q.bpw)}"></i></div><span>${(q.share * 100).toFixed(1)}%</span><span class="faint">${q.bpw ?? "?"} bit · ${fB(q.bytes)} · ${q.tensors} tenzor</span></div>`).join("")}
        <p class="faint" style="margin-top:10px">${R.format === "gguf" ? "A GGUF-ben rétegenként és tenzoronként eltérhet a pontosság: a „dinamikus” kvantálások (pl. UD) az érzékeny tenzorokat (beágyazás, figyelem, kimenet) magasabb biten hagyják. A Rétegek fülön „Kvantálás” színezéssel látszik, hol." : "Ez a teljes pontosságú (nem kvantált) változat – ebből készülnek a GGUF kvantálások, és ezt tanítja a LoRA."}</p></div>
      <div class="card"><h4 class="evh" style="margin-top:0">Méret más kvantálással</h4>
        <table class="evtab"><thead><tr><th>Típus</th><th>bit/súly</th><th>Méret</th><th></th></tr></thead><tbody>
        ${R.alt_quants.map(q => `<tr class="${Math.abs(q.bpw - R.totals.bpw) < 0.35 ? "cur" : ""}"><td class="mono">${q.type}</td><td>${q.bpw}</td><td>${fB(q.bytes)}</td><td>${I.sys ? fit(q.bytes) : ""}</td></tr>`).join("")}</tbody></table>
        <p class="faint" style="margin-top:8px">Becslés a súlyokra; a futtatáshoz a KV-cache is kell (Memória fül). ${I.sys?.gpu?.name ? `GPU: ${esc(I.sys.gpu.name)} ${I.sys.gpu.vram_gb} GB` : ""}${I.sys?.ram_gb ? ` · RAM ${I.sys.ram_gb} GB` : ""}. Q4_K_M körül a minőségveszteség kicsi; 3 bit alatt kis modelleknél már erősen érezhető.</p></div></div>`;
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
      $("#memBars").innerHTML = `<div class="stack tall" style="position:relative"><i style="width:${(100 * (w - experts - lookup) / scale).toFixed(1)}%;background:#7aa2d6" title="Súlyok (szakértők nélkül)"></i>${experts ? `<i style="width:${(100 * experts / scale).toFixed(1)}%;background:#c98f6b" title="MoE szakértők"></i>` : ""}${lookup ? `<i style="width:${(100 * lookup / scale).toFixed(1)}%;background:#6f7682" title="PLE tábla"></i>` : ""}<i style="width:${(100 * kvB / scale).toFixed(1)}%;background:#7fb39a" title="KV-cache"></i>
          ${vram ? `<b class="vline" style="left:${(100 * vram / scale).toFixed(1)}%" title="GPU VRAM"></b>` : ""}</div>
        <div class="legend"><span><i style="background:#7aa2d6"></i>Súlyok ${fB(w - experts - lookup)}</span>${experts ? `<span><i style="background:#c98f6b"></i>Szakértők ${fB(experts)}</span>` : ""}${lookup ? `<span><i style="background:#6f7682"></i>PLE tábla ${fB(lookup)}</span>` : ""}<span><i style="background:#7fb39a"></i>KV-cache ${fB(kvB)}</span>${vram ? `<span><b class="vline-s"></b>VRAM ${I.sys.gpu.vram_gb} GB</span>` : ""}</div>
        <div class="insfacts" style="margin-top:12px"><div><span>Összesen</span><b>${fB(tot)}</b></div><div><span>Tokenenként olvasott súly</span><b>${fB(R.totals.active_params * R.totals.bpw / 8)}</b></div>
          ${kv ? `<div><span>KV / token</span><b>${fB(I.kvq === "q8" ? kv.per_token_q8 : kv.per_token_f16)}</b></div><div><span>KV-t tartó rétegek</span><b>${kv.attn_layers} / ${R.layers.length}</b></div>` : ""}</div>
        <div class="note" style="margin-top:12px">${advice(tot, gpuPart, vram, ram, experts, lookup)}</div>`;
    };
    box.innerHTML = `<div class="card"><div class="row" style="gap:14px;flex-wrap:wrap"><label class="faint">Kontextus: <b id="ctxV">${I.ctx.toLocaleString()}</b> token</label>
        <input type="range" id="ctxR" min="9" max="${Math.log2(maxCtx).toFixed(2)}" step="0.01" value="${Math.log2(I.ctx)}" style="flex:1;min-width:220px">
        <select class="inp" id="kvQ" style="width:auto"><option value="f16" ${I.kvq === "f16" ? "selected" : ""}>KV: f16</option><option value="q8" ${I.kvq === "q8" ? "selected" : ""}>KV: q8_0</option></select></div>
      <div id="memBars" style="margin-top:14px"></div>${kv ? "" : '<p class="faint">A KV-cache méretét ennél a modellnél nem tudtam meghatározni.</p>'}</div>`;
    $("#ctxR").oninput = e => { I.ctx = Math.round(2 ** +e.target.value / 256) * 256 || 512; $("#ctxV").textContent = I.ctx.toLocaleString(); calc(); };
    $("#kvQ").onchange = e => { I.kvq = e.target.value; calc(); };
    calc();
  }
  function advice(tot, gpuPart, vram, ram, experts, lookup) {
    if (!vram) return "GPU nem érzékelhető – CPU-n fut, a sebességet a RAM sávszélessége és az aktív paraméterek száma szabja meg.";
    if (tot < vram * 0.92) return "Teljesen befér a GPU-ba – minden réteg mehet GPU-ra (llama.cpp: <code>-ngl 999</code>).";
    if (experts && gpuPart < vram * 0.92) return `Nem fér be egészben, de MoE: a figyelem, a router és a megosztott részek (${fB(gpuPart)} a KV-vel) a GPU-n, a szakértők a CPU-n – llama.cpp: <code>-ngl 999 --n-cpu-moe ${I.rep.layers.length}</code> (vagy <code>-ot "exps=CPU"</code>), majd csökkentsd a számot, amíg befér.${lookup ? " A PLE tábla keresőtábla, maradhat a RAM-ban." : ""} Így tokenenként csak ${fP(I.rep.totals.active_params)} paraméter dolgozik, ezért gyors marad.`;
    if (ram && tot < (vram + ram) * 0.8) return "Részben fér be: a rétegek egy része a CPU-ra kerül (llama.cpp <code>-ngl</code> csökkentése). Kisebb kvantálás vagy q8 KV-cache segít.";
    return "Ezzel a kontextussal nem fér el a gépen – válassz kisebb kvantálást, kisebb kontextust vagy kisebb modellt.";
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
      return `<rect class="hcell ${I.cell === m.module ? "sel" : ""}" data-m="${esc(m.module)}" x="${46 + j * cw}" y="${22 + i * rh}" width="${cw - 2}" height="${rh - 2}" rx="2" fill="var(--accent)" fill-opacity="${(0.06 + 0.94 * Math.sqrt(v)).toFixed(3)}"><title>${esc(m.module)}\n${rel && m.rel != null ? `relatív változás: ${(m.rel * 100).toFixed(3)}%\n` : ""}‖ΔW‖ = ${m.norm.toExponential(3)} · rang ${m.rank} · eff. rang ${m.erank}</title></rect>`; }).join("")
      + `<rect x="${46 + L.keys.length * cw + 8}" y="${22 + i * rh + 1}" width="${(100 * L.per_layer[ly] / lmax).toFixed(1)}" height="${rh - 4}" fill="var(--text3)"/><text x="4" y="${22 + i * rh + rh - 4}" font-size="${Math.min(11, rh - 2)}">${ly}</text>`).join("");
    const heads = L.keys.map((k, j) => `<text x="${46 + j * cw + cw / 2}" y="14" text-anchor="middle" font-size="11">${esc(k)}</text>`).join("") + `<text x="${46 + L.keys.length * cw + 8}" y="14" font-size="11">rétegenként</text>`;
    const top = L.top.map(id => L.modules.find(m => m.module === id)).filter(Boolean).slice(0, 8);
    box.innerHTML = `<div class="card"><div class="insfacts"><div><span>LoRA rang (r)</span><b>${L.r}</b></div><div><span>alpha</span><b>${L.alpha}${L.rslora ? " · rsLoRA" : ""}</b></div><div><span>Tanított paraméter</span><b>${fP(L.params)}</b></div><div><span>Érintett modulok</span><b>${L.modules.length}</b></div><div><span>Célmodulok</span><b>${esc(Array.isArray(L.targets) ? [...new Set(L.targets.map(t => t.split(".").pop()))].join(", ") : L.targets || "")}</b></div></div>
        <div class="row" style="gap:8px;margin-top:10px;flex-wrap:wrap"><span class="faint">${rel ? "A színezés a relatív változás (‖ΔW‖ / ‖W‖) – így a rétegek közvetlenül összevethetők." : "A színezés a változás nagysága (‖ΔW‖). A relatív változáshoz az alapmodell súlyai kellenek."}</span><span class="spacer"></span>
        ${rel ? "" : '<button class="btn sm" id="lRel">Relatív változás számítása</button>'}</div><div id="lRelTask"></div></div>
      <div class="insgrid" style="margin-top:14px"><div class="card"><h4 class="evh" style="margin-top:0">Hol változott a modell?</h4><svg class="heat" viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W * 1.4}px;height:auto">${heads}${cells}</svg>
          <p class="faint">Sorok: rétegek, oszlopok: modultípusok (q/k/v/o = figyelem, gate/up/down = MLP). Sötétebb = nagyobb változás. Kattints egy cellára.</p></div>
        <div class="card" id="lCell"></div></div>
      <div class="insgrid" style="margin-top:14px"><div class="card"><h4 class="evh" style="margin-top:0">Legjobban változott modulok</h4>${top.map(m => `<div class="qrow"><span class="mono" style="font-size:11.5px">${esc(m.module.replace(/^model\./, ""))}</span><div class="bar big"><i style="width:${(100 * val(m) / vmax).toFixed(1)}%"></i></div><span>${rel && m.rel != null ? (m.rel * 100).toFixed(2) + "%" : m.norm.toExponential(2)}</span></div>`).join("")}
          <h4 class="evh">Modultípusonként</h4>${L.keys.map(k => `<div class="qrow"><span class="mono">${esc(k)}</span><div class="bar big"><i style="width:${(100 * L.per_key[k] / Math.max(...Object.values(L.per_key))).toFixed(1)}%"></i></div><span>${L.per_key[k].toExponential(2)}</span></div>`).join("")}</div>
        <div class="card"><h4 class="evh" style="margin-top:0">Összevetés egy másik tanítással</h4>
          ${jobs.length ? `<select class="inp" id="lCmp"><option value="">Válassz tanítást (azonos alapmodell)…</option>${jobs.map(j => `<option value="${esc(j.id)}" ${I.cmp === j.id ? "selected" : ""}>${esc(j.name || j.id)} · ${ago(j.started)}</option>`).join("")}</select><div id="lCmpOut" style="margin-top:10px"></div>` : '<p class="faint">Ugyanerre az alapmodellre még nincs másik kész tanítás. Újratanítás után itt látod, mennyire ugyanazokat a súlyokat mozgatta meg.</p>'}</div></div>`;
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
      <div class="insfacts"><div><span>Alak</span><b>${m.shape.join("×")}</b></div><div><span>‖ΔW‖</span><b>${m.norm.toExponential(3)}</b></div>${m.rel != null ? `<div><span>Relatív</span><b>${(m.rel * 100).toFixed(3)}%</b></div>` : ""}<div><span>Effektív rang</span><b>${m.erank} / ${m.rank}</b></div></div>
      <div class="faint" style="margin:10px 0 4px">A változás szinguláris értékei – ha csak az első néhány nagy, a tanítás egy-két „irányt” tanult meg; ha egyenletes, a teljes rangot kihasználja.</div>
      <svg class="sv" viewBox="0 0 ${m.sv.length * 12} 80" preserveAspectRatio="none">${m.sv.map((s, i) => `<rect x="${i * 12 + 1}" y="${80 - 78 * s / smax}" width="10" height="${78 * s / smax}" fill="var(--accent)"><title>σ${i + 1} = ${s.toExponential(3)}</title></rect>`).join("")}</svg>`;
  }
  async function drawCompare() {
    const out = $("#lCmpOut"); if (!out || !I.cmp) return;
    out.innerHTML = '<span class="faint">Számolás…</span>';
    try { I.cmpData = I.cmpData || await api(`/api/insight/compare?a=${encodeURIComponent(I.rep.lora.job)}&b=${encodeURIComponent(I.cmp)}`); }
    catch (e) { out.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    const C = I.cmpData, L = I.rep.lora, by = {}; C.modules.forEach(m => by[`${m.layer}|${m.key}`] = m);
    const cw = 22, rh = Math.max(6, Math.min(12, Math.floor(300 / L.layers.length)));
    const col = c => c >= 0 ? `rgba(122,162,214,${(0.1 + 0.9 * c).toFixed(2)})` : `rgba(197,111,111,${(0.1 + 0.9 * -c).toFixed(2)})`;
    const svg = L.layers.map((ly, i) => L.keys.map((k, j) => { const m = by[`${ly}|${k}`]; return m ? `<rect x="${j * cw}" y="${i * rh}" width="${cw - 2}" height="${rh - 1}" fill="${col(m.cos)}"><title>${esc(m.module)}\ncos = ${m.cos.toFixed(3)} · méretarány ${m.ratio ? m.ratio.toFixed(2) : "?"}</title></rect>` : ""; }).join("")).join("");
    const mc = C.mean_cos;
    out.innerHTML = `<div class="insfacts"><div><span>Átlagos hasonlóság (cos)</span><b>${mc.toFixed(3)}</b></div></div>
      <p class="faint">${mc > 0.6 ? "A két tanítás nagyrészt ugyanazokat a súlyirányokat erősítette – az újratanítás finomított, nem mást tanult." : mc > 0.2 ? "Részben átfednek: van közös irány, de az újratanítás érdemben mást is megtanult." : "Szinte független változások: a két tanítás más-más dolgot tanult (más adat vagy más hiperparaméter)."}</p>
      <svg viewBox="0 0 ${L.keys.length * cw} ${L.layers.length * rh}" style="width:${L.keys.length * cw}px;height:${L.layers.length * rh}px">${svg}</svg>
      <div class="legend"><span><i style="background:rgba(122,162,214,.9)"></i>azonos irány</span><span><i style="background:rgba(197,111,111,.9)"></i>ellentétes</span><span><i style="background:rgba(122,162,214,.1)"></i>független</span></div>`;
  }

  // ---------------------------------------------------------------- vector space (Flintbox RAG knowledge bases)
  async function drawVectors(box) {
    const colls = await api("/api/rag/collections").catch(() => []);
    const withEmb = colls.filter(c => c.embed_model);
    if (!withEmb.length) { box.innerHTML = `<div class="card"><p class="faint" style="margin:0">Nincs beágyazó modellel indexelt tudásbázis. A Flintbox RAG-ban állíts be egy beágyazó modellt (pl. bge-m3) egy tudásbázishoz – utána itt látod a vektorterét: mely dokumentumok kerülnek egymás közelébe, és egy kérdés hová esik.</p></div>`; return; }
    I.vcoll = I.vcoll && withEmb.some(c => c.id === I.vcoll) ? I.vcoll : withEmb[0].id;
    box.innerHTML = `<div class="card"><div class="row" style="gap:8px;flex-wrap:wrap"><select class="inp" id="vColl" style="width:auto">${withEmb.map(c => `<option value="${esc(c.id)}" ${c.id === I.vcoll ? "selected" : ""}>${esc(c.name)} · ${esc(c.embed_model)}</option>`).join("")}</select>
        <input class="inp" id="vQ" placeholder="Kérdés – hová esik a vektortérben?" style="flex:1;min-width:220px"><button class="btn sm" id="vGo">Mutasd</button></div>
      <div id="vStats" class="insfacts" style="margin-top:10px"></div>
      <div style="position:relative;margin-top:10px"><canvas id="vCan" height="460" style="width:100%;height:460px;border:1px solid var(--line);border-radius:10px;background:var(--bg)"></canvas><div class="vtip" id="vTip"></div></div>
      <div class="legend" id="vLeg"></div><div id="vHits"></div></div>`;
    $("#vColl").onchange = e => { I.vcoll = e.target.value; I.vec = null; drawVectors(box); };
    $("#vGo").onclick = vQuery; $("#vQ").onkeydown = e => { if (e.key === "Enter") vQuery(); };
    if (!I.vec || I.vec.cid !== I.vcoll) {
      try { I.vec = { cid: I.vcoll, ...(await api(`/api/insight/vectors/${I.vcoll}`)), q: null }; } catch (e) { $("#vStats").innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    }
    const V = I.vec;
    $("#vStats").innerHTML = `<div><span>Vektorok</span><b>${V.count.toLocaleString()}</b></div><div><span>Dimenzió</span><b>${V.dim}</b></div><div><span>Dokumentumok</span><b>${V.docs.length}</b></div><div><span>A 2D-s kép magyarázza</span><b>${((V.explained[0] + (V.explained[1] || 0)) * 100).toFixed(1)}%</b></div><div><span>Átl. legközelebbi szomszéd</span><b>cos ${V.nn_cos_mean}</b></div>`;
    $("#vLeg").innerHTML = V.docs.slice(0, 10).map((d, i) => `<span><i style="background:${PAL[i % PAL.length]}"></i>${esc(d.title)} <span class="faint">${d.n}</span></span>`).join("") + (V.docs.length > 10 ? `<span class="faint">+${V.docs.length - 10} további (szürke)</span>` : "");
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
      $("#vHits").innerHTML = `<h4 class="evh">Legközelebbi részletek</h4>` + I.vec.q.hits.map(hh => { const p = by[hh.id]; return p ? `<div class="hit"><div class="faint">cos ${hh.score} · <b>${esc(I.vec.docs[p.d].title)}</b></div><div class="txt">${esc(p.t)}…</div></div>` : ""; }).join("") +
        `<p class="faint">A 2D-s kép a vektortér két fő irányára vetít (PCA), ezért a közelség csak hozzávetőleges – a keresés a teljes ${I.vec.dim} dimenzióban dolgozik.</p>`;
    } catch (e) { toast(e.message, 5000); }
  }
  window.addEventListener("resize", () => { if (S.view === "insight" && I.tab === "vectors") plot(); });

  const COMP_ORDER_JS = ["embed", "ple", "attn", "linear_attn", "mlp", "router", "experts", "shared", "conn", "norm", "mtp", "head", "vision", "other"];
  return { render, open };
})();
