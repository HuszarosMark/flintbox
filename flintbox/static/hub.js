// Models view: Hugging Face browser (trending / latest) with parameter-count and quantization filters,
// one-click Ollama pulls and GGUF downloads.
window.Hub = (() => {
  const H = { q: "", sort: "trending", task: "text-generation", psize: "", pmin: "", pmax: "", fmt: "", quant: "", fit: "",
    results: null, sel: null, sys: null, loading: false, timer: null, reqId: 0 };
  const SORTS = { trending: "Felkapott", new: "Legújabb", downloads: "Letöltések", likes: "Kedvelések", updated: "Frissítve" };
  const TASKS = { "text-generation": "Szöveg (LLM)", "image-text-to-text": "Kép + szöveg", "feature-extraction": "Embedding (RAG-hoz)", "": "Minden" };
  const PSIZES = { "": "Mind", "0-1.5": "≤ 1,5B", "1.5-4.5": "2–4B", "4.5-9.5": "7–9B", "9.5-16": "10–15B", "16-40": "16–40B", "40-0": "40B+" };
  const FORMATS = { "": "Minden formátum", gguf: "GGUF (llama.cpp, Ollama, LM Studio)", safetensors: "Eredeti súlyok (tanításhoz)", mlx: "MLX", awq: "AWQ", gptq: "GPTQ", exl: "EXL2/EXL3", fp8: "FP8", bnb: "bitsandbytes" };
  const QUANTS = ["", "Q2", "Q3", "Q4", "Q4_K_M", "Q4_K_S", "IQ4_XS", "Q5", "Q5_K_M", "Q6_K", "Q8_0", "BF16"];
  const root = () => $("#hubRoot");
  const fmtN = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace(".0", "") + "M" : n >= 1e3 ? (n / 1e3).toFixed(1).replace(".0", "") + "k" : String(n || 0);
  const pLabel = m => m.params_b == null ? "" : (m.params_b < 1 ? Math.round(m.params_b * 1000) + "M" : (+m.params_b.toFixed(1)) + "B") + (m.active_b ? ` · ${m.active_b}B aktív` : "");
  const isoAgo = s => s ? ago(Date.parse(s) / 1000) : "";

  function fit(gb) {
    if (gb == null || !H.sys) return null;
    const v = H.sys.gpu?.vram_gb || 0, r = H.sys.ram_gb || 0;
    if (v && gb <= v * 0.9) return { c: "ok", t: "befér a GPU-ba" };
    if (gb <= v + r * 0.7) return { c: "warn", t: v ? "GPU + RAM (lassabb)" : "RAM-ban fut (CPU)" };
    return { c: "err", t: "túl nagy ehhez a géphez" };
  }
  const fitBadge = gb => { const f = fit(gb); return f ? `<span class="badge ${f.c}" title="${f.t}">${f.c === "ok" ? "GPU" : f.c === "warn" ? "GPU+RAM" : "túl nagy"}</span>` : ""; };

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Modellek</h1><p class="lead">Felkapott és friss nyílt modellek a Hugging Face-ről – szűrés méret és kvantálás szerint, letöltés Ollamába vagy GGUF-ként egy kattintással.</p></div></div>
        <div class="sysbar" id="hSys"><span class="muted">Gép felmérése…</span></div>
        <div id="hDl"></div>
        <div class="filters">
          <div class="row" style="gap:8px"><input class="inp grow" id="hQ" placeholder="Keresés: pl. qwen, llama, gemma, coder…"><select class="inp" id="hTask" style="width:auto">${Object.entries(TASKS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
          <div class="frow"><span class="flbl">Rendezés</span><div class="chips" id="hSort">${Object.entries(SORTS).map(([k, v]) => `<button class="chip" data-v="${k}">${v}</button>`).join("")}</div></div>
          <div class="frow"><span class="flbl">Paraméterszám</span><div class="chips" id="hP">${Object.entries(PSIZES).map(([k, v]) => `<button class="chip" data-v="${k}">${v}</button>`).join("")}</div>
            <span class="faint" style="margin-left:6px">vagy</span><input class="inp sm" id="hPmin" placeholder="min B"><span class="faint">–</span><input class="inp sm" id="hPmax" placeholder="max B"></div>
          <div class="frow"><span class="flbl">Formátum</span><select class="inp" id="hFmt" style="width:auto">${Object.entries(FORMATS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
            <span class="flbl" style="margin-left:14px">Kvantálás</span><select class="inp" id="hQuant" style="width:auto">${QUANTS.map(q => `<option value="${q}">${q || "Mind"}</option>`).join("")}</select>
            <span class="flbl" style="margin-left:14px">Méret</span><select class="inp" id="hFit" style="width:auto"><option value="">Mind</option><option value="gpu">Befér a GPU-ba</option><option value="ram">GPU + RAM-ba befér</option></select></div>
        </div>
        <div class="ext" id="hBody"><div id="hList"></div><div class="detail" id="hDetail" style="display:none"></div></div>`;
      const $r = s => r.querySelector(s);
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
      search();
    }
    drawDownloads();
  }

  function drawSys() {
    const s = H.sys, b = $("#hSys"); if (!b) return;
    if (!s) { b.innerHTML = '<span class="muted">A gép adatai nem elérhetők.</span>'; return; }
    const o = s.ollama;
    b.innerHTML = `<span>${icon("activity", 14)} ${s.gpu?.name ? `${esc(s.gpu.name)} · <b>${s.gpu.vram_gb} GB</b> VRAM` : "nincs NVIDIA GPU"}</span><span>RAM <b>${s.ram_gb ?? "?"} GB</b></span>
      <span><span class="dot ${o.running ? "connected" : "error"}"></span> Ollama ${o.running ? `fut · ${o.models.length} modell` : o.cli ? "telepítve, de nem fut" : "nincs telepítve"}</span>
      <span class="faint">${s.hf_token ? "HF token beállítva" : "HF token nélkül (zárt modellekhez: Beállítások › Kulcsok)"}</span>`;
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
    const list = $("#hList");
    list.innerHTML = `<div class="list"><div class="li"><span class="muted">Keresés a Hugging Face-en…${H.quant || H.fit ? " (a kvantálás- és méretszűrő a fájllistákat is átnézi, ez pár másodperc)" : ""}</span></div></div>`;
    try {
      const res = await api("/api/hub/search?" + params());
      if (id !== H.reqId) return;
      H.results = res; drawList();
    } catch (e) { if (id === H.reqId) list.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
  }

  function drawList() {
    const list = $("#hList"); list.innerHTML = "";
    const box = el("div", "list");
    if (!H.results.length) box.append(el("div", "li", '<span class="muted">Nincs találat ezekkel a szűrőkkel.</span>'));
    for (const m of H.results) {
      const size = m.match ? m.match.size_gb : m.est_gb;
      const li = el("div", "li" + (H.sel === m.id ? " on" : ""), `<div class="ico">${esc(m.author.slice(0, 2))}</div><div class="grow" style="min-width:0">
        <div class="nm" style="overflow:hidden;text-overflow:ellipsis">${esc(m.name)} <span class="faint" style="font-weight:400">· ${esc(m.author)}</span></div>
        <div class="meta">${pLabel(m) ? `<span class="badge">${pLabel(m)}</span>` : ""}<span class="badge">${m.format === "safetensors" ? "eredeti" : m.format.toUpperCase()}</span>
        ${m.match ? `<span class="badge">${esc(m.match.quant)} · ${m.match.size_gb} GB</span>` : size ? `<span class="badge" title="becslés">~${size} GB</span>` : ""}${fitBadge(size)}
        ${m.gated ? '<span class="badge" title="Elfogadás és HF token kell">zárt</span>' : ""}
        <span class="faint">↓ ${fmtN(m.downloads)} · ♥ ${fmtN(m.likes)} · ${isoAgo(m.updated)}</span></div></div>`);
      li.onclick = () => { H.sel = m.id; box.querySelectorAll(".li").forEach(x => x.classList.toggle("on", x === li)); detail(m.id); };
      box.append(li);
    }
    list.append(box);
  }

  async function detail(id) {
    const d = $("#hDetail"); d.style.display = ""; d.innerHTML = '<span class="muted">Betöltés…</span>';
    let m;
    try { m = await api(`/api/hub/model?id=${encodeURIComponent(id)}`); } catch (e) { d.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (H.sel !== id) return;
    const o = H.sys?.ollama || {};
    const quants = m.quants || [];
    const trainable = m.format === "safetensors" && m.params_b && m.params_b <= 15 && ["text-generation", "image-text-to-text", ""].includes(m.task);
    d.innerHTML = `<h3 style="word-break:break-word">${esc(m.id.split("/")[1])}</h3><div class="faint">${esc(m.id.split("/")[0])}</div>
      <div class="btns"><a class="btn sm" href="${esc(m.url)}" target="_blank" rel="noopener">${icon("external", 14)} Hugging Face oldal</a>${trainable && hasView("training") ? `<button class="btn sm" id="hTrain">${icon("activity", 14)} Tanítás alapmodellként</button>` : ""}</div>
      <div class="kv" style="margin-top:12px">${pLabel(m) ? `<span>Paraméterek</span><span>${pLabel(m)}</span>` : ""}<span>Formátum</span><span>${m.format === "safetensors" ? "eredeti súlyok (safetensors)" : m.format.toUpperCase()}</span>
        ${m.weights_gb ? `<span>Súlyok mérete</span><span>${m.weights_gb} GB ${fitBadge(m.weights_gb)}</span>` : ""}${m.context_length ? `<span>Kontextus</span><span>${m.context_length.toLocaleString()} token</span>` : ""}
        ${m.license ? `<span>Licenc</span><span>${esc(m.license)}</span>` : ""}${m.task ? `<span>Feladat</span><span>${esc(m.task)}</span>` : ""}
        <span>Népszerűség</span><span>↓ ${fmtN(m.downloads)} · ♥ ${fmtN(m.likes)}</span><span>Frissítve</span><span>${isoAgo(m.updated)}</span></div>
      ${m.gated ? `<div class="note" style="margin-top:10px">Zárt modell: a Hugging Face oldalon el kell fogadni a feltételeket, és kell egy HF token (Beállítások › Kulcsok és web).</div>` : ""}
      ${quants.length ? `<div class="sec"><h4>Kvantálások</h4><div class="qtable" id="hQt"></div>
        <div class="faint" style="margin-top:6px">A letöltés gombbal (↓) a Flintbox mappájába kerül, utána „Futtatás llama.cpp-vel” – a Flintbox saját motorja (GPU, MoE offload, KV-kvantálás). ${o.running ? "Ollama gomb: az Ollamába tölti le." : ""}</div></div>` : ""}
      ${!quants.length && m.format === "safetensors" ? `<div class="sec"><h4>Használat</h4><div class="faint">Eredeti súlyok: LoRA-tanításhoz (Tanítás fül) vagy vLLM-hez. Helyi futtatáshoz keress GGUF változatot: <a href="#" id="hFindGguf">GGUF keresése</a></div></div>` : ""}
      <div class="readme md" id="hReadme"></div>`;
    const qt = d.querySelector("#hQt");
    if (qt) {
      for (const q of quants) {
        const f = fit(q.size_gb);
        const row = el("div", "qrow" + (H.quant && q.quant.replace("UD-", "").startsWith(H.quant) ? " hl" : ""), `<span class="mono">${esc(q.quant)}</span><span>${q.size_gb} GB</span><span>${f ? `<span class="badge ${f.c}">${f.c === "ok" ? "GPU" : f.c === "warn" ? "GPU+RAM" : "túl nagy"}</span>` : ""}</span>`);
        const ob = el("button", "btn sm", "Ollama"); ob.disabled = !o.running; ob.title = `ollama pull hf.co/${m.id}:${q.quant}`;
        ob.onclick = () => pull({ repo: m.id, quant: q.quant });
        const db = el("button", "ibtn", icon("download", 15)); db.title = `GGUF letöltése (${q.files.length} fájl) a Flintbox modellmappájába`;
        db.onclick = () => download(m.id, q.files);
        row.append(ob, db); qt.append(row);
      }
    }
    d.querySelector("#hTrain")?.addEventListener("click", () => { showView("training"); window.Train?.useBase(m.id); });
    d.querySelector("#hFindGguf")?.addEventListener("click", e => { e.preventDefault(); $("#hQ").value = H.q = m.id.split("/")[1]; H.fmt = "gguf"; $("#hFmt").value = "gguf"; search(); });
    $("#hReadme").innerHTML = m.readme ? MD.render(m.readme.slice(0, 20000).replace(/<!--[\s\S]*?-->/g, "").replace(/<\/?[a-zA-Z][^>]*>/g, "").replace(/\n{3,}/g, "\n\n")) : '<span class="faint">Nincs leírás.</span>';
    $("#hReadme").querySelectorAll("a").forEach(a => { a.target = "_blank"; a.rel = "noopener"; });
  }

  async function pull(body) {
    try { await api("/api/hub/ollama-pull", { method: "POST", body }); toast("Letöltés indul az Ollamába"); drawDownloads(); }
    catch (e) { toast(e.message, 5000); }
  }
  async function download(repo, files) {
    try { await api("/api/hub/download", { method: "POST", body: { repo, files } }); toast("Letöltés elindult"); drawDownloads(); }
    catch (e) { toast(e.message, 5000); }
  }

  async function drawDownloads() {
    const box = $("#hDl"); if (!box) return;
    const ts = await api("/api/tasks?kind=download").catch(() => []);
    const show = ts.filter(t => t.status === "running" || Date.now() / 1000 - (t.ended || 0) < 900);
    box.innerHTML = show.length ? `<div class="card" style="margin-bottom:14px"><b>Letöltések</b><div id="hDlList"></div></div>` : "";
    for (const t of show) {
      const pct = t.total ? Math.min(100, t.done / t.total * 100) : 0;
      const gb = x => (x / 1e9).toFixed(2);
      const r = el("div", "dlrow", `<div class="row"><span class="dot ${t.status}"></span><span class="grow">${esc(t.title)}</span><span class="faint">${t.status === "running" ? (t.total ? `${gb(t.done)} / ${gb(t.total)} GB · ${pct.toFixed(0)}%` : esc(t.detail)) : t.status === "done" ? "kész" : esc(t.error || t.status)}</span></div>
        ${t.status === "running" ? `<div class="bar"><i style="width:${pct}%"></i></div>` : ""}${t.status === "done" && t.result?.path ? `<div class="faint mono" style="font-size:12px">${esc(t.result.path)}</div>` : ""}${t.status === "done" && t.result?.model ? `<div class="faint">Elérhető a modellválasztóban: <span class="mono">${esc(t.result.model)}</span></div>` : ""}`);
      if (t.status === "done" && /\.gguf$/i.test(t.result?.path || "")) {
        const e = el("button", "btn sm", `${icon("cube", 14)} Futtatás llama.cpp-vel`);
        e.onclick = async () => { try { const m = await api("/api/engine/models", { method: "POST", body: { gguf: t.result.path } }); S.cfg = await api("/api/config"); renderModels(); toast(`Kész: llama.cpp · ${m.name} – a modellválasztóban`, 5000); e.disabled = true; } catch (er) { toast(er.message, 6000); } };
        r.querySelector(".row").append(e);
      }
      if (t.status === "running") { const s = el("button", "btn sm ghost", "Mégse"); s.onclick = async () => { await api(`/api/tasks/${t.id}/stop`, { method: "POST" }); drawDownloads(); }; r.querySelector(".row").append(s); }
      box.querySelector("#hDlList").append(r);
    }
    const running = ts.some(t => t.status === "running");
    if (running && !H.timer) H.timer = setInterval(() => { if (S.view === "hub") drawDownloads(); }, 1500);
    if (!running && H.timer) { clearInterval(H.timer); H.timer = null; S.cfg = await api("/api/config"); renderModels(); H.sys = await api("/api/hub/system").catch(() => H.sys); drawSys(); }
  }

  return { render };
})();
