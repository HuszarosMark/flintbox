// My models (Flintbox LoRA): every finished training run is a model of its own – its files, the engines that run it,
// and whether Flintbox's model picker lists it (only when the user adds it).
window.MyModels = (() => {
  const M = { data: null, timer: null, quant: {} };
  const root = () => $("#mmRoot");
  const gb = n => n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : (n / 1e6).toFixed(1) + " MB";
  const ENGINES = {
    gguf: ["llama.cpp · standalone GGUF", "The model's GGUF on Flintbox's llama.cpp engine – one file, nothing else needed."],
    adapter: ["llama.cpp · base model + LoRA", "A shared, quantized base-model GGUF with the LoRA adapter on top – the adapter strength can be tuned."],
    ollama: ["Ollama", "The GGUF imported into Ollama (ollama create)."],
  };
  const FILES = { gguf: "Standalone GGUF", "adapter-gguf": "LoRA adapter (GGUF)", adapter: "LoRA adapter (safetensors)", model: "Model (safetensors)" };
  const START = { inherit: "inherited layers", distill: "distilled", scratch: "from scratch" };

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>My models</h1><p class="lead">${APP === "builder" ? "Every finished build is a model of its own. Its files – the GGUF and the Hugging Face folder – are in its folder. Choose the engine that runs it, and add it to Flintbox's model picker only when you want to." : "Every finished training is a model of its own. Its files – a standalone GGUF and the LoRA adapter – are in its folder. Choose the engine that runs it, and add it to Flintbox's model picker only when you want to."}</p>
        <div class="card" id="mmRoot0"><span class="muted">Loading…</span></div><div id="mmList" style="margin-top:14px"></div>`;
    }
    await draw();
    if (!M.timer) M.timer = setInterval(() => { if (S.view === "mymodels" && M.busy) draw(); }, 3000);
  }

  async function draw() {
    try { M.data = await api("/api/mymodels"); } catch (e) { $("#mmList").innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    const d = M.data;
    M.busy = d.models.some(m => m.busy.length);
    const top = $("#mmRoot0");
    top.innerHTML = `<div class="row" style="gap:10px;flex-wrap:wrap"><b>Folder for new models</b><span class="mono grow" style="font-size:12.5px">${esc(d.output_root || "~/.flintbox/train/jobs (default)")}</span><button class="btn sm" id="mmPick">${icon("folder", 14)} Change</button>${d.output_root ? '<button class="btn sm ghost" id="mmReset">Use default</button>' : ""}</div>
      <div class="faint" style="margin-top:6px">Each training gets its own subfolder here (adapter, GGUF files). Base-model GGUFs for the “base model + LoRA” engine go to its <span class="mono">base-models</span> subfolder. You can also pick a folder per training on the Training page.</div>`;
    $("#mmPick").onclick = async () => { const p = await pickFolder(d.output_root); if (p) { await setRoot(p); draw(); } };
    $("#mmReset")?.addEventListener("click", async () => { await setRoot(""); draw(); });
    const list = $("#mmList"); list.innerHTML = "";
    if (!d.models.length) { list.append(el("div", "card", '<span class="muted">No trained model yet. Finished trainings show up here.</span>')); return; }
    for (const m of d.models) list.append(card(m, d));
  }

  function card(m, d) {
    const c = el("div", "card mmcard");
    const training = m.busy.includes("train");
    const isBuild = m.kind === "build";
    const files = m.files.map(f => `<span>${FILES[f.kind] || f.kind}</span><span><span class="mono" style="font-size:12px">${esc(f.path.split(/[\\/]/).pop())}</span> <span class="faint">· ${gb(f.size)}</span></span>`).join("");
    c.innerHTML = `<div class="row" style="gap:8px"><span class="dot ${training ? "running" : "done"}"></span><b style="font-size:15px">${esc(m.name)}</b>${m.quant ? `<span class="badge">${esc(m.quant)}</span>` : ""}<span class="spacer"></span><span class="faint">${ago(m.ended || m.started)}</span></div>
      <div class="kv" style="margin:10px 0">${isBuild ? `<span>Built</span><span>${esc(START[m.design?.start] || "")}${m.design?.teacher ? ` · teacher <span class="mono" style="font-size:12px">${esc(m.design.teacher)}</span>` : ""}</span>` : `<span>Base model</span><span class="mono" style="font-size:12px">${esc(m.base_model)}</span>`}
        <span>Folder</span><span class="row" style="gap:6px"><span class="mono grow" style="font-size:12px;word-break:break-all">${esc(m.folder)}</span><button class="btn sm" data-open>${icon("folder", 13)} Open</button></span>${files}</div>
      ${training ? `<div class="note">Still working – ${isBuild ? "building or exporting (see the LLM Builder page)" : "training or GGUF export in progress (see the Training page)"}.</div>` : ""}
      ${m.export_error && !training ? `<div class="errbox" style="margin-bottom:8px">${esc(m.export_error)}</div><button class="btn sm pri" data-export>${icon("refresh", 13)} ${isBuild && !m.files.some(f => f.kind === "gguf") ? "Export GGUF" : "Retry GGUF export"}</button>` : ""}
      <h4 style="margin:14px 0 6px">Engines</h4><div class="list mmeng"></div>
      ${isBuild || !hasView("evals") ? "" : `<div class="btns" style="margin-top:10px"><button class="btn sm" data-eval>${icon("check", 13)} Evaluate</button><button class="btn sm" data-ins>${icon("layers", 13)} Insight</button></div>`}
      ${isBuild && hasView("inspect") && m.files.some(f => f.kind === "model") ? `<div class="btns" style="margin-top:10px"><button class="btn sm" data-insp>${icon("eye", 13)} Look inside</button><span class="faint">neurons, attention and weights in the Inspector</span></div>` : ""}`;
    c.querySelector("[data-open]").onclick = () => api("/api/open-folder", { method: "POST", body: { path: m.folder } }).catch(e => toast(e.message, 5000));
    c.querySelector("[data-export]")?.addEventListener("click", async () => { try { await api(`/api/mymodels/${m.id}/export`, { method: "POST" }); toast("GGUF export started"); draw(); } catch (e) { toast(e.message, 6000); } });
    c.querySelector("[data-eval]")?.addEventListener("click", () => { showView("evals"); window.Evals?.withJob(m.id); });
    c.querySelector("[data-insp]")?.addEventListener("click", () => window.Inspect?.openPath(m.files.find(f => f.kind === "model").path, m.name));
    c.querySelector("[data-ins]")?.addEventListener("click", () => { showView("insight"); window.Insight?.open("job:" + m.id); });
    const box = c.querySelector(".mmeng");
    const hasGguf = m.files.some(f => f.kind === "gguf");
    for (const kind of ["gguf", "adapter", "ollama"]) {
      if (kind === "ollama" && !d.ollama) continue;
      if (kind === "adapter" && isBuild) continue;
      const dep = m.deployments.find(x => x.engine === kind);
      const busy = (kind === "adapter" && m.busy.includes("engine")) || (kind === "ollama" && m.busy.includes("ollama"));
      const li = el("div", "li", `<div class="grow"><div class="nm">${ENGINES[kind][0]}</div><div class="faint">${ENGINES[kind][1]}</div></div>`);
      const act = el("div", "row"); act.style.gap = "6px";
      if (busy) act.innerHTML = '<span class="faint">setting up…</span>';
      else if (!dep) {
        if (kind === "adapter") {
          const q = el("select", "inp"); q.style.width = "auto";
          q.innerHTML = ["Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "F16"].map(x => `<option ${x === (M.quant[m.id] || m.quant || "Q4_K_M") ? "selected" : ""}>${x}</option>`).join("");
          q.title = "Quantization of the base-model GGUF"; q.onchange = () => M.quant[m.id] = q.value; act.append(q);
        }
        const b = el("button", "btn sm", "Set up");
        b.disabled = training || (kind !== "adapter" && !hasGguf);
        if (b.disabled && !training) b.title = "Needs the standalone GGUF – retry the export first";
        b.onclick = () => deploy(m, kind, b);
        act.append(b);
      } else {
        if (kind !== "ollama") act.append(el("span", "faint", `<span class="dot ${dep.running ? "connected" : ""}"></span> ${dep.running ? "running" : "starts on first use"}`));
        if (dep.listed) {
          act.append(el("span", "badge ok", "in Flintbox"));
          const off = el("button", "btn sm ghost", "Remove from Flintbox"); off.onclick = () => inFlintbox(m, kind, false); act.append(off);
        } else {
          const on = el("button", "btn sm pri", `${icon("plus", 13)} Add to Flintbox`); on.onclick = () => inFlintbox(m, kind, true); act.append(on);
        }
        const rm = el("button", "ibtn", icon("trash", 14)); rm.title = kind === "ollama" ? "Delete it from Ollama" : "Remove this engine setup (the files stay)";
        rm.onclick = async () => { if (!confirm(kind === "ollama" ? `Delete ${dep.name} from Ollama?` : `Remove the ${ENGINES[kind][0]} setup? The files stay in the folder.`)) return; await api(`/api/mymodels/${m.id}/deploy/${kind}`, { method: "DELETE" }); refreshCfg(); draw(); };
        act.append(rm);
      }
      li.append(act); box.append(li);
    }
    return c;
  }

  async function deploy(m, kind, b) {
    b.disabled = true;
    try {
      const r = await api(`/api/mymodels/${m.id}/deploy`, { method: "POST", body: { engine: kind, quant: M.quant[m.id] || "Q4_K_M" } });
      toast(r.job ? "Setting up – this runs in the background (log on the Training page)" : "Ready – add it to Flintbox when you want to chat with it", 5000);
      draw();
    } catch (e) { toast(e.message, 7000); b.disabled = false; }
  }
  async function inFlintbox(m, kind, on) {
    try { await api(`/api/mymodels/${m.id}/flintbox`, { method: "POST", body: { engine: kind, on } }); toast(on ? "Added to Flintbox's model picker" : "Removed from Flintbox's model picker"); refreshCfg(); draw(); }
    catch (e) { toast(e.message, 6000); }
  }
  async function refreshCfg() { try { S.cfg = await api("/api/config"); renderModels(); } catch { } }
  async function pickFolder(initial) {
    toast("Pick a folder in the dialog");
    const r = await api("/api/pick-folder", { method: "POST", body: { initial: initial || "" } }).catch(e => { toast(e.message, 5000); return {}; });
    return r.path || "";
  }
  async function setRoot(p) { S.cfg.train = { ...(S.cfg.train || {}), output_dir: p }; await saveCfg(true); toast(p ? `New models go to ${p}` : "New models go to the default folder"); }

  return { render, pickFolder, setRoot };
})();
