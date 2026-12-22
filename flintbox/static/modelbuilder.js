// Flintbox Model Builder › Start: the two ways to a model of your own – adapt an existing model (QLoRA and the other
// methods) or build a new small one – with the state of the GPU, the training environment and the latest results.
window.MBStart = (() => {
  const root = () => $("#mbRoot");
  const BUILD = [
    ["inherit", "Inherit layers", "Keep the most important layers of a small model, then heal it with distillation."],
    ["distill", "Distill into a new shape", "A new model with your own width and depth that learns the teacher's answers."],
    ["scratch", "From scratch (mini)", "Its own tokenizer and random weights – a truly tiny model of your own."],
  ];

  async function render() {
    const r = root();
    r.innerHTML = `<h1>Model Builder</h1><p class="lead">Make a language model your own: adapt an existing open-weight model to your data, or build a new small one. The training data comes from Flintbox Data Prep; every result is a GGUF for llama.cpp and Ollama.</p>
      <div class="mb-paths">
        <div class="card mb-path"><div class="mb-path-h">${icon("activity", 18)}<b>Adapt an existing model</b></div><p class="faint">Retrain a model from Hugging Face (Qwen, Llama, Gemma, Phi…) on your examples, your texts or your preferences. Fast, and keeps everything the model already knows.</p>
          <button class="card mb-qlora" data-m="qlora"><span><b>QLoRA</b> <span class="badge acc">most used</span></span><span class="faint">LoRA on a 4-bit base model – the largest model your GPU can adapt.</span></button>
          <div class="mb-chips" id="mbMethods"></div></div>
        <div class="card mb-path"><div class="mb-path-h">${icon("build", 18)}<b>Build a new model</b></div><p class="faint">Design a small model – its size, depth and architecture (Qwen 3.5 hybrid, Qwen 3, Llama) – and train it with the knowledge of a teacher model.</p>
          <div class="mb-build">${BUILD.map(([k, t, d]) => `<button class="card bld-mode" data-b="${k}"><b>${t}</b><span class="faint">${d}</span></button>`).join("")}</div></div>
      </div>
      <div class="grid2" style="margin-top:14px"><div class="card" id="mbHw"><span class="muted">Checking the GPU…</span></div><div class="card" id="mbData"><span class="muted">Looking for Data Prep folders…</span></div></div>
      <h2>Latest results</h2><div id="mbRecent"><span class="muted">…</span></div>`;
    r.querySelectorAll("[data-m]").forEach(b => b.onclick = () => go(b.dataset.m));
    r.querySelectorAll("[data-b]").forEach(b => b.onclick = () => { localStorage.setItem("flintbox.builder.start", b.dataset.b); showView("builder"); });
    const meta = await api("/api/adapt/meta").catch(() => null);
    if (meta) {
      $("#mbMethods").innerHTML = meta.methods.filter(m => !m.top).map(m => `<button class="chip" data-m="${m.id}" title="${esc(m.desc)}">${esc(m.label)}</button>`).join("");
      $("#mbMethods").querySelectorAll("[data-m]").forEach(b => b.onclick = () => go(b.dataset.m));
    }
    drawHw(meta); drawData(); drawRecent();
  }
  function go(method) { window.Train?.setMethod(method); showView("training"); }

  async function drawHw(meta) {
    const be = await api("/api/train/backend").catch(() => null), g = meta?.gpu || {};
    const w = be?.windows || {}, l = be?.wsl || {};
    const envOk = be?.backend === "wsl" ? !!l.distros?.length : w.installed && w.torch;
    const fit = g.vram_gb && window.Train ? biggest(g.vram_gb) : null;
    $("#mbHw").innerHTML = `<b>${icon("cube", 15)} Hardware</b><div class="kv" style="margin-top:8px"><span>GPU</span><span>${g.name ? `${esc(g.name)} · ${g.vram_gb} GB` : "no NVIDIA GPU – training runs on the CPU (small models only)"}</span>
        <span>Trains in</span><span>${be?.backend === "wsl" ? `WSL (${esc(l.distro || "Linux")})` : "Windows"} <span class="badge ${envOk ? "ok" : "warn"}">${envOk ? "ready" : "set it up"}</span></span>
        ${fit ? `<span>Largest model</span><span>~${fit.qlora}B with QLoRA · ~${fit.lora}B with LoRA · ~${fit.full}B fully</span>` : ""}</div>
      <div class="btns" style="margin-top:8px"><button class="btn sm ghost" id="mbEnv">${icon("sliders", 13)} Training environment</button></div>`;
    $("#mbEnv").onclick = () => showView("training");
  }
  function biggest(v) {
    const lim = Math.min(v * 0.92, v - 0.6), out = {};
    for (const m of ["qlora", "lora", "full"]) {
      let lo = 0.05, hi = 80;
      for (let i = 0; i < 30; i++) { const mid = (lo + hi) / 2; if (window.Train.vramGb(m, mid, null, 2048) <= lim) lo = mid; else hi = mid; }
      out[m] = lo >= 10 ? Math.round(lo) : Math.round(lo * 10) / 10;
    }
    return out;
  }
  async function drawData() {
    const fs = await api("/api/dataprep/folders").catch(() => []);
    $("#mbData").innerHTML = `<b>${icon("layers", 15)} Training data</b><div class="faint" style="margin:6px 0">${fs.length ? `${fs.length} finished Data Prep folder${fs.length > 1 ? "s" : ""}:` : "No prepared data yet. Flintbox Data Prep turns web sites, documents and datasets into the format each method needs."}</div>
      ${fs.slice(0, 4).map(f => `<div class="row" style="gap:6px;font-size:13px"><span class="grow">${esc(f.name || f.dir)}</span><span class="badge">${esc({ text: "text", chat: "chat", preference: "preference" }[f.format] || f.format)}</span><span class="faint">${ago(f.created)}</span></div>`).join("")}
      <div class="btns" style="margin-top:8px"><button class="btn sm" id="mbPrep">${icon("layers", 13)} Open Flintbox Data Prep</button></div>`;
    $("#mbPrep").onclick = () => launchApp("dataprep");
  }
  async function drawRecent() {
    const ms = (await api("/api/mymodels").catch(() => ({ models: [] }))).models || [];
    const box = $("#mbRecent");
    box.innerHTML = ms.length ? `<div class="list">${ms.slice(0, 5).map(m => `<div class="li"><span class="dot ${m.status}"></span><div class="grow"><div class="nm">${esc(m.name)}</div><div class="faint">${m.kind === "build" ? "new model" : esc((m.method || "lora").toUpperCase())} · ${esc(m.base_model || "")} · ${ago(m.started)}</div></div><span class="badge">${m.files.some(f => f.kind === "gguf") ? "GGUF ready" : esc(m.status)}</span></div>`).join("")}</div>
      <div class="btns" style="margin-top:8px"><button class="btn sm" id="mbMy">${icon("cube", 13)} My models</button></div>` : '<div class="card"><span class="muted">Nothing trained yet.</span></div>';
    $("#mbMy")?.addEventListener("click", () => showView("mymodels"));
  }
  return { render };
})();
