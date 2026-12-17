// Training view: LoRA / QLoRA fine-tuning of open-weight models.
window.Train = (() => {
  const T = { env: null, datasets: [], jobs: [], sel: null, timer: null };
  const PRESETS = ["Qwen/Qwen3-0.6B", "Qwen/Qwen3-1.7B", "Qwen/Qwen3-4B-Instruct-2507", "meta-llama/Llama-3.2-3B-Instruct", "google/gemma-3-1b-it", "microsoft/Phi-4-mini-instruct"];
  const root = () => $("#trainRoot");

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>Training</h1><p class="lead">LoRA / QLoRA fine-tuning of open-weight models on your own machine – even from your own Flintbox conversations, so the local model follows your working style and tool use better.</p>
        <div class="card" id="tEnv"><span class="muted">Checking the environment…</span></div>
        <h2>Quick LoRA – for small models</h2><div class="card" id="tQuick"><span class="muted">Loading…</span></div>
        <h2>Datasets</h2><div id="tDs"></div><div id="tDsTasks"></div>
        <details id="tAdv"><summary class="h2like">Advanced training (all parameters)</summary><div class="card" id="tForm"><span class="muted">Loading…</span></div></details>
        <h2>Runs</h2><div id="tJobs"></div><div id="tJob" style="margin-top:12px"></div>`;
    }
    await Promise.all([drawEnv(), drawDatasets(), drawJobs()]);
    drawForm(); drawQuick(); drawDsTasks();
    if (!T.timer) T.timer = setInterval(tick, 2500);
  }
  async function tick() {
    if (S.view !== "training") return;
    if (T.dsBusy) await drawDsTasks();
    const running = T.jobs.some(j => j.status === "running");
    if (!running && !(T.sel && T.selRunning)) return;
    await drawJobs();
    if (T.sel) await drawJob(T.sel, true);
    if (!T.jobs.some(j => j.status === "running")) drawEnv(true);
  }

  // ---------------- environment ----------------
  async function drawEnv(force) {
    T.env = await api(`/api/train/env${force ? "?force=true" : ""}`);
    const e = T.env, gpu = e.gpu || {};
    const ready = e.installed && e.torch && e.transformers && e.peft;
    const box = $("#tEnv");
    box.innerHTML = `<div class="row"><b>Training environment</b><span class="badge ${ready ? "ok" : ""}">${ready ? "ready" : e.installed ? "incomplete" : "not installed"}</span><span class="spacer"></span><button class="ibtn" id="envRe" title="Check again">${icon("refresh", 15)}</button></div>
      <div class="kv" style="margin-top:10px"><span>GPU</span><span>${gpu.name ? `${esc(gpu.name)} · ${gpu.vram_gb} GB VRAM` : "no NVIDIA GPU found"}</span>
      ${e.installed ? `<span>PyTorch</span><span>${esc(e.torch || "–")} ${e.cuda ? "· CUDA active" : "· CPU only"}</span><span>4-bit (QLoRA)</span><span>${e.bitsandbytes ? "available" : "not available"}</span>` : ""}
      <span>Hely</span><span class="mono" style="font-size:12px">${esc(e.path)}</span></div>
      ${e.error ? `<div class="errbox" style="margin-top:8px">${esc(e.error)}</div>` : ""}
      <div class="btns"><button class="btn ${ready ? "" : "pri"}" id="envCuda">${e.installed ? "Reinstall" : "Install"} – NVIDIA GPU</button><button class="btn ghost" id="envCpu">CPU only</button>
      <span class="faint">Goes into a separate environment (~5–6 GB download for the GPU variant); it does not affect Flintbox itself.</span></div>`;
    $("#envRe").onclick = () => drawEnv(true);
    const inst = async v => { try { const j = await api("/api/train/env/install", { method: "POST", body: { variant: v } }); T.sel = j.id; await drawJobs(); drawJob(j.id); toast("Installation started – see the log below"); } catch (err) { toast(err.message, 5000); } };
    $("#envCuda").onclick = () => inst("cuda"); $("#envCpu").onclick = () => inst("cpu");
  }

  // ---------------- datasets ----------------
  async function drawDatasets() {
    T.datasets = await api("/api/train/datasets");
    const box = $("#tDs");
    box.innerHTML = `<div class="list" id="dsList"></div><div class="btns"><button class="btn" id="dsSess" data-ic="message">Create from conversations</button><button class="btn" id="dsKb" data-ic="book">Generate from a knowledge base</button><button class="btn" id="dsImp" data-ic="download">Import (JSONL / JSON)</button></div>`;
    hydrateIcons(box);
    const list = $("#dsList");
    if (!T.datasets.length) list.append(el("div", "li", '<span class="muted">No dataset yet. The easiest start: pick a few conversations that went well.</span>'));
    for (const d of T.datasets) {
      const li = el("div", "li", `<div class="ico">${icon("layers", 15)}</div><div class="grow"><div class="nm">${esc(d.name)}</div><div class="faint">${d.examples} examples · ${(d.size / 1024).toFixed(1)} KB</div></div>`);
      const pv = el("button", "btn sm", "Preview");
      pv.onclick = async () => { const rows = await api(`/api/train/datasets/${encodeURIComponent(d.name)}`); modal(`<h2>${esc(d.name)}</h2><p class="lead">The first ${rows.length} examples</p>${rows.map(r => `<pre class="logbox" style="max-height:300px">${esc(JSON.stringify(r, null, 2))}</pre>`).join("")}`); };
      const del = el("button", "ibtn", icon("trash", 15)); del.title = "Delete";
      del.onclick = async () => { if (!confirm(`Delete ${d.name}?`)) return; await api(`/api/train/datasets/${encodeURIComponent(d.name)}`, { method: "DELETE" }); drawDatasets(); drawForm(); };
      li.append(pv, del); list.append(li);
    }
    $("#dsSess").onclick = fromSessions;
    $("#dsImp").onclick = importDs;
    $("#dsKb").onclick = fromKb;
  }
  async function fromKb(preselect) {
    const cs = await api("/api/rag/collections");
    if (!cs.length) { toast("Create a knowledge base first (in Flintbox RAG)", 4000); return; }
    const act = S.cfg.active;
    const { body, close } = modal(`<h2>Dataset from a knowledge base</h2><p class="lead">The active model (<span class="mono">${esc(act.model || act.provider)}</span>) writes question–answer pairs from excerpts of your documents. The small model learns the material and the style from them.</p>
      <div class="field"><label>Knowledge base</label><select class="inp" id="kbC">${cs.map(c => `<option value="${esc(c.id)}" ${preselect === c.id ? "selected" : ""}>${esc(c.name)} · ${c.n_chunks} chunks</option>`).join("")}</select></div>
      <div class="grid2"><div class="field"><label>Chunks to process (max.)</label><input class="inp" id="kbN" type="number" value="40"></div>
      <div class="field"><label>Question–answer pairs per chunk</label><input class="inp" id="kbP" type="number" value="3"></div></div>
      <div class="field"><label>Name</label><input class="inp" id="kbName" value="knowledge-${new Date().toISOString().slice(0, 10)}"></div>
      <div class="field"><label>System message for the examples (optional)</label><input class="inp" id="kbSys" placeholder="e.g. You are the company's internal assistant."></div>
      <div class="faint" style="margin-bottom:10px">About 10–40 s per chunk, depending on the local model's speed. It runs in the background.</div>
      <button class="btn pri" id="kbGo">Start generating</button>`, null, true);
    body.querySelector("#kbGo").onclick = async () => {
      try {
        await api("/api/train/datasets/from-collection", { method: "POST", body: { collection: body.querySelector("#kbC").value, max_chunks: +body.querySelector("#kbN").value, per_chunk: +body.querySelector("#kbP").value, name: body.querySelector("#kbName").value, system: body.querySelector("#kbSys").value } });
        close(); toast("Generation started"); drawDsTasks();
      } catch (e) { toast(e.message, 5000); }
    };
  }
  async function drawDsTasks() {
    const box = $("#tDsTasks"); if (!box) return;
    const ts = (await api("/api/tasks?kind=dataset").catch(() => [])).filter(t => t.status === "running" || Date.now() / 1000 - (t.ended || 0) < 600);
    const wasBusy = T.dsBusy; T.dsBusy = ts.some(t => t.status === "running");
    box.innerHTML = ts.map(t => `<div class="card" style="margin-top:8px"><div class="row"><span class="dot ${t.status}"></span><b class="grow">${esc(t.title)}</b><span class="faint">${t.status === "running" ? `${t.done}/${t.total} chunks · ${esc(t.detail)}` : t.status === "done" ? `done · ${t.result.examples} examples` : esc(t.error || t.status)}</span>${t.status === "running" ? `<button class="btn sm ghost" data-stop="${t.id}">Stop</button>` : ""}</div>${t.status === "running" ? `<div class="bar"><i style="width:${t.total ? t.done / t.total * 100 : 3}%"></i></div>` : ""}</div>`).join("");
    box.querySelectorAll("[data-stop]").forEach(b => b.onclick = () => api(`/api/tasks/${b.dataset.stop}/stop`, { method: "POST" }).then(drawDsTasks));
    if (wasBusy && !T.dsBusy) { await drawDatasets(); drawForm(); drawQuick(); }
    if (T.dsBusy && !T.timer) T.timer = setInterval(tick, 2500);
  }

  // ---------------- quick wizard (small models) ----------------
  const QUICK_GOALS = { quick: ["Quick try", "a few minutes, to check"], normal: ["Normal", "2 epochs – recommended"], deep: ["Thorough", "3 epochs, bigger LoRA"] };
  function paramsOf(id) { const m = String(id).match(/(?<![\d.])(\d+(?:\.\d+)?)\s*([bBmM])(?![a-zA-Z])/); return m ? parseFloat(m[1]) / (/m/i.test(m[2]) ? 1000 : 1) : null; }
  async function drawQuick() {
    const box = $("#tQuick"); if (!box) return;
    T.q = T.q || { model: "", goal: "normal", src: "popular", target: "llama" };
    const q = T.q, cuda = T.env?.installed && T.env?.torch ? !!T.env.cuda : !!T.env?.gpu?.name, vram = T.env?.gpu?.vram_gb || 0;
    box.innerHTML = `<div class="steps3">
      <div><div class="stp"><span class="n">1</span>Base model</div>
        <div class="chips" id="qSrc"><button class="chip" data-v="popular">Popular</button><button class="chip" data-v="trending">Trending</button><button class="chip" data-v="new">New</button><button class="chip" data-v="own">Custom</button></div>
        ${q.src !== "own" ? `<input class="inp" id="qFind" placeholder="Search Hugging Face (e.g. gemma, phi, llama, qwen3)" value="${esc(q.find || "")}" style="margin-top:8px;font-size:12.5px">` : ""}
        <div id="qModels" class="mpick" style="margin-top:8px;max-height:260px"><span class="faint">Loading…</span></div>
        <div class="faint" id="qCount" style="margin-top:4px;font-size:12px"></div></div>
      <div><div class="stp"><span class="n">2</span>Training data</div>
        <select class="inp" id="qDs"><option value="">– choose a dataset –</option>${T.datasets.map(d => `<option ${q.ds === d.name ? "selected" : ""} value="${esc(d.name)}">${esc(d.name)} · ${d.examples} examples</option>`).join("")}</select>
        <div class="qlinks"><a href="#" id="qKb">${icon("book", 13)} Generate from a knowledge base</a><a href="#" id="qSess">${icon("message", 13)} From conversations</a><a href="#" id="qImp">${icon("download", 13)} Import a file</a></div></div>
      <div><div class="stp"><span class="n">3</span>Goal</div>
        <div class="goals" id="qGoal">${Object.entries(QUICK_GOALS).map(([k, [a, b]]) => `<button class="tile ${q.goal === k ? "on" : ""}" data-v="${k}"><b>${a}</b><span>${b}</span></button>`).join("")}</div>
        <div class="field" style="margin-top:8px"><label>Name of the new model</label><input class="inp" id="qName" value="${esc(q.name || "flintbox-custom")}"></div>
        <div class="field" style="margin-top:8px"><label>Then run it with</label><div class="chips" id="qTgt"><button class="chip" data-v="llama">llama.cpp (recommended)</button><button class="chip" data-v="ollama">Ollama</button><button class="chip" data-v="none">Adapter only</button></div>
          <div class="faint" style="font-size:12px;margin-top:4px" id="qTgtHint"></div></div></div></div>
      <div class="btns" style="margin-top:14px"><button class="btn pri" id="qGo">Start training</button><span class="faint" id="qHint"></span></div>`;
    box.querySelectorAll("#qSrc .chip").forEach(c => { c.classList.toggle("on", c.dataset.v === q.src); c.onclick = () => { q.src = c.dataset.v; drawQuick(); }; });
    let findT; $("#qFind")?.addEventListener("input", e => { clearTimeout(findT); findT = setTimeout(() => { q.find = e.target.value.trim(); drawQuick().then(() => { const f = $("#qFind"); if (f) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); } }); }, 450); });
    box.querySelectorAll("#qGoal .tile").forEach(c => c.onclick = () => { q.goal = c.dataset.v; box.querySelectorAll("#qGoal .tile").forEach(x => x.classList.toggle("on", x === c)); hint(); });
    $("#qDs").onchange = e => { q.ds = e.target.value; hint(); };
    $("#qName").oninput = e => q.name = e.target.value;
    const TGT = { llama: "A shared, quantized base-model GGUF + the LoRA as a separate adapter – run by Flintbox's own llama.cpp engine (GPU, fast, swappable adapter).", ollama: "The merged model as an 8-bit GGUF in Ollama – every training is a full copy.", none: "Only the LoRA adapter is made; you can run it any time later." };
    q.target = q.target || "llama";
    box.querySelectorAll("#qTgt .chip").forEach(c => { c.classList.toggle("on", c.dataset.v === q.target); c.onclick = () => { q.target = c.dataset.v; box.querySelectorAll("#qTgt .chip").forEach(x => x.classList.toggle("on", x === c)); $("#qTgtHint").textContent = TGT[q.target]; }; });
    $("#qTgtHint").textContent = TGT[q.target];
    $("#qKb").onclick = e => { e.preventDefault(); fromKb(); };
    $("#qSess").onclick = e => { e.preventDefault(); fromSessions(); };
    $("#qImp").onclick = e => { e.preventDefault(); importDs(); };
    const est = id => { const p = paramsOf(id); return p ? vramEstimate(p + "B", cuda && p > 1.2) : null; };
    const fitTxt = id => { const e = est(id); if (!e) return ""; if (!cuda) return paramsOf(id) <= 1.5 ? '<span class="badge warn">CPU – slow</span>' : '<span class="badge err">too slow on CPU</span>'; return e <= vram ? `<span class="badge ok">~${e.toFixed(1)} GB</span>` : `<span class="badge err">~${e.toFixed(1)} GB – does not fit</span>`; };
    function hint() {
      const h = $("#qHint"), ok = T.env?.installed && T.env?.torch;
      $("#qGo").disabled = !ok || !q.model || !q.ds;
      h.textContent = !ok ? "Install the training environment first (above)." : !q.model ? "Choose a base model." : !q.ds ? "Choose or create a dataset." : `${q.model} · ${q.ds} · ${QUICK_GOALS[q.goal][0]}${cuda ? "" : " · runs on CPU, this can be slow"}`;
    }
    const mbox = $("#qModels");
    if (q.src === "own") {
      mbox.innerHTML = `<input class="inp mono" id="qOwn" placeholder="Hugging Face ID or local folder" value="${esc(q.model)}"><div class="faint" style="margin-top:6px">Tip: on the <a href="#" id="qHub">Models</a> page you can filter by size, and the “Train as base model” button brings the model here.</div>`;
      $("#qOwn").oninput = e => { q.model = e.target.value.trim(); hint(); };
      $("#qHub").onclick = e => { e.preventDefault(); showView("hub"); };
    } else {
      const pmax = cuda ? Math.max(1.5, Math.min(9, vram * 0.8)) : 1.6;
      const key = `${q.src}|${q.find || ""}`;
      T.qlist = T.qlist || {};
      if (!T.qlist[key]) {
        const sort = { popular: "downloads", trending: "trending", new: "new" }[q.src];
        try { T.qlist[key] = await api(`/api/hub/search?task=text-generation&fmt=safetensors&pmax=${pmax.toFixed(1)}&sort=${sort}&limit=200&q=${encodeURIComponent(q.find || "")}`); }
        catch (e) { mbox.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; hint(); return; }
      }
      // chat-capable (instruct / conversational) full-precision repos – quantized and merged derivatives can't be LoRA-trained well
      const chat = m => /instruct|-it\b|-it-|chat|thinking/i.test(m.id) || (m.tags || []).includes("conversational");
      const all = T.qlist[key].filter(m => chat(m) && !/gguf|awq|gptq|bnb|4bit|8bit|fp8|int4|int8|mlx|exl2|onnx|internal-testing|tiny-random|\/tiny-/i.test(m.id));
      const fits = m => { const e = est(m.id); return !cuda || e == null || e <= vram; };
      const list = [...all.filter(fits), ...all.filter(m => !fits(m))].slice(0, 60);
      $("#qCount").textContent = all.length ? `${all.length} trainable models up to ${pmax.toFixed(1)}B${cuda ? ` (sized for ${vram} GB VRAM, 4-bit QLoRA)` : " (CPU)"} · other models: Custom tab` : "";
      mbox.innerHTML = list.length ? "" : '<span class="faint">No results – try another search term or the “Custom” tab.</span>';
      for (const m of list) {
        const l = el("label", "", `<input type="radio" name="qm" ${q.model === m.id ? "checked" : ""}><span class="grow mono" style="font-size:12.5px">${esc(m.id)}</span><span class="faint">${m.params_b ? m.params_b + "B" : ""}</span>${fitTxt(m.id)}`);
        l.querySelector("input").onchange = () => { q.model = m.id; hint(); };
        mbox.append(l);
      }
      if (q.model && !list.some(m => m.id === q.model)) { const l = el("label", "", `<input type="radio" name="qm" checked><span class="grow mono" style="font-size:12.5px">${esc(q.model)}</span>${fitTxt(q.model)}`); mbox.prepend(l); }
    }
    hint();
    $("#qGo").onclick = async () => {
      const p = paramsOf(q.model) || 1.5, g = q.goal;
      const prev = await api(`/api/train/datasets/${encodeURIComponent(q.ds)}`).catch(() => []);
      const firstQ = prev[0]?.messages?.find(m => m.role === "user")?.content || "";
      const cfg = { name: q.name || "flintbox-custom", base_model: q.model, dataset: q.ds, hf_dataset: "",
        epochs: g === "deep" ? 3 : 2, max_steps: g === "quick" ? 60 : 0, learning_rate: p < 1 ? 3e-4 : 2e-4,
        lora_r: g === "deep" ? 32 : g === "quick" ? 8 : 16, lora_alpha: g === "deep" ? 64 : g === "quick" ? 16 : 32,
        max_seq_len: vram >= 12 || p <= 1.5 ? 2048 : 1024, batch_size: 1, grad_accum: 8,
        load_in_4bit: cuda && p > 1.2, assistant_only_loss: true, merge: q.target === "ollama", trust_remote_code: false,
        engine_export: q.target === "llama", engine_quant: p >= 6 ? "Q4_K_M" : p >= 2.5 ? "Q5_K_M" : "Q6_K",
        test_prompt: String(firstQ).slice(0, 300), llama_cpp_dir: S.cfg.train?.llama_cpp_dir || "",
        ollama_name: q.target === "ollama" ? (q.name || "flintbox-custom") : "" };
      try { const j = await api("/api/train/jobs", { method: "POST", body: cfg }); T.sel = j.id; await drawJobs(); drawJob(j.id); $("#tJob").scrollIntoView({ behavior: "smooth" }); }
      catch (e) { toast(e.message, 6000); }
    };
  }
  function useBase(id) {
    T.q = { ...(T.q || { goal: "normal", target: "llama" }), model: id, src: "own" };
    T.form = { ...(T.form || {}), base_model: id };
    render().then(() => $("#tQuick")?.scrollIntoView({ behavior: "smooth" }));
  }
  async function fromSessions() {
    const ss = await api("/api/sessions");
    const { body, close } = modal(`<h2>Dataset from conversations</h2><p class="lead">Pick the conversations where the agent did good work – the model learns these answers and tool calls.</p>
      <div class="field"><label>Name</label><input class="inp" id="dsName" value="flintbox-${new Date().toISOString().slice(0, 10)}"></div>
      <div class="field"><label>Conversations <a href="#" id="dsAll" style="font-size:12px">all</a></label><div class="sessionpick">${ss.map(s => `<label><input type="checkbox" value="${s.id}">${esc(s.title)} <span class="faint">· ${ago(s.updated)}</span></label>`).join("") || '<span class="muted">No conversations.</span>'}</div></div>
      <div class="field"><label class="switch"><input type="checkbox" id="dsTools" checked><span class="tr"></span>Keep tool calls (teaches the agent behaviour)</label></div>
      <div class="field"><label class="switch"><input type="checkbox" id="dsSplit" checked><span class="tr"></span>One example per request (shorter, needs less memory)</label></div>
      <div class="field"><label>System message for the examples (optional)</label><textarea class="inp" id="dsSys" rows="3"></textarea></div>
      <button class="btn pri" id="dsMake">Create</button>`, null, true);
    $("#dsAll").onclick = e => { e.preventDefault(); body.querySelectorAll(".sessionpick input").forEach(i => i.checked = true); };
    $("#dsMake").onclick = async () => {
      const ids = [...body.querySelectorAll(".sessionpick input:checked")].map(i => i.value);
      if (!ids.length) return toast("Pick at least one conversation");
      const r = await api("/api/train/datasets/from-sessions", { method: "POST", body: { name: $("#dsName").value, sessions: ids, include_tools: $("#dsTools").checked, split_turns: $("#dsSplit").checked, system: $("#dsSys").value } });
      close(); toast(`${r.examples} examples: ${r.name}`); drawDatasets(); drawForm();
    };
  }
  function importDs() {
    const { close } = modal(`<h2>Import a dataset</h2><p class="lead">Supported: OpenAI/ChatML (<code>{"messages": [...]}</code>), ShareGPT (<code>conversations</code>), Alpaca (<code>instruction/input/output</code>), <code>prompt/completion</code>. JSONL or a JSON array.</p>
      <div class="field"><label>Name</label><input class="inp" id="impName" value="import"></div>
      <div class="field"><label>File</label><input type="file" id="impFile" accept=".jsonl,.json,.txt"></div>
      <div class="field"><label>…or paste it</label><textarea class="inp mono" id="impText" rows="8"></textarea></div><button class="btn pri" id="impGo">Import</button>`, null, true);
    $("#impFile").onchange = async e => { const f = e.target.files[0]; if (f) { $("#impText").value = await f.text(); $("#impName").value = f.name.replace(/\.\w+$/, ""); } };
    $("#impGo").onclick = async () => {
      try { const r = await api("/api/train/datasets/import", { method: "POST", body: { name: $("#impName").value, text: $("#impText").value } }); close(); toast(`${r.examples} examples imported${r.skipped ? `, ${r.skipped} skipped` : ""}`); drawDatasets(); drawForm(); }
      catch (e) { toast(e.message, 6000); }
    };
  }

  // ---------------- training form ----------------
  function vramEstimate(model, quant) {
    const m = String(model).match(/(\d+(?:\.\d+)?)\s*[bB]\b/); if (!m) return null;
    const b = parseFloat(m[1]); return quant ? b * 0.6 + 1.8 : b * 2.1 + 2;
  }
  function drawForm() {
    const box = $("#tForm"), prev = T.form || {};
    const v = (k, d) => esc(prev[k] ?? d);
    box.innerHTML = `<div class="grid2"><div class="field"><label>Base model (Hugging Face ID or local folder)</label><input class="inp mono" id="fBase" list="fPresets" value="${v("base_model", "Qwen/Qwen3-1.7B")}"><datalist id="fPresets">${PRESETS.map(p => `<option value="${p}">`).join("")}</datalist><div class="faint" id="fVram" style="margin-top:4px"></div></div>
      <div class="field"><label>Run name</label><input class="inp" id="fName" value="${v("name", "flintbox-lora")}"></div></div>
      <div class="grid2"><div class="field"><label>Dataset</label><select class="inp" id="fDs"><option value="">– choose –</option>${T.datasets.map(d => `<option ${prev.dataset === d.name ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select></div>
      <div class="field"><label>…or a Hugging Face dataset (optional)</label><input class="inp mono" id="fHf" placeholder="e.g. mlabonne/FineTome-100k" value="${v("hf_dataset", "")}"></div></div>
      <div class="grid4"><div class="field"><label>Epochs</label><input class="inp" id="fEp" type="number" step="0.5" value="${v("epochs", 2)}"></div>
      <div class="field"><label>Learning rate</label><input class="inp" id="fLr" value="${v("learning_rate", "2e-4")}"></div>
      <div class="field"><label>LoRA rank (r)</label><input class="inp" id="fR" type="number" value="${v("lora_r", 16)}"></div>
      <div class="field"><label>LoRA alpha</label><input class="inp" id="fA" type="number" value="${v("lora_alpha", 32)}"></div>
      <div class="field"><label>Max. sequence (tokens)</label><input class="inp" id="fLen" type="number" value="${v("max_seq_len", 2048)}"></div>
      <div class="field"><label>Batch</label><input class="inp" id="fBs" type="number" value="${v("batch_size", 1)}"></div>
      <div class="field"><label>Gradient accumulation</label><input class="inp" id="fGa" type="number" value="${v("grad_accum", 8)}"></div>
      <div class="field"><label>Max. steps (0 = by epochs)</label><input class="inp" id="fMs" type="number" value="${v("max_steps", 0)}"></div></div>
      <div class="row" style="flex-wrap:wrap;gap:18px;margin:2px 0 12px">
        <label class="switch"><input type="checkbox" id="f4" ${prev.load_in_4bit === false ? "" : "checked"}><span class="tr"></span>4-bit QLoRA (low VRAM)</label>
        <label class="switch"><input type="checkbox" id="fAo" ${prev.assistant_only_loss === false ? "" : "checked"}><span class="tr"></span>Train on assistant replies only</label>
        <label class="switch"><input type="checkbox" id="fMerge" ${prev.merge ? "checked" : ""}><span class="tr"></span>Save merged model</label>
        <label class="switch"><input type="checkbox" id="fTrc" ${prev.trust_remote_code ? "checked" : ""}><span class="tr"></span>trust_remote_code</label></div>
      <div class="grid2"><div class="field"><label>Test prompt at the end (optional)</label><input class="inp" id="fTest" value="${v("test_prompt", "")}"></div>
      <div class="field"><label>llama.cpp folder – for GGUF adapter export (optional)</label><input class="inp mono" id="fLcpp" value="${v("llama_cpp_dir", S.cfg.train?.llama_cpp_dir || "")}"></div></div>
      <div class="btns"><button class="btn pri" id="fGo">Start training</button><span class="faint" id="fHint"></span></div>`;
    const upd = () => {
      const est = vramEstimate($("#fBase").value, $("#f4").checked), have = T.env?.gpu?.vram_gb;
      $("#fVram").innerHTML = est ? `Estimated VRAM: ~${est.toFixed(1)} GB${have ? (est > have ? ` – <span style="color:var(--err)">more than your ${have} GB; pick a smaller model or turn on 4-bit</span>` : ` – <span style="color:var(--ok)">fits in ${have} GB</span>`) : ""}` : "";
    };
    ["fBase", "f4"].forEach(id => $("#" + id).addEventListener("input", upd)); $("#f4").onchange = upd; upd();
    const ready = T.env?.installed && T.env?.torch;
    $("#fGo").disabled = !ready; $("#fHint").textContent = ready ? "" : "Install the training environment first.";
    $("#fGo").onclick = async () => {
      const cfg = { name: $("#fName").value, base_model: $("#fBase").value.trim(), dataset: $("#fDs").value, hf_dataset: $("#fHf").value.trim(),
        epochs: +$("#fEp").value, learning_rate: +$("#fLr").value, lora_r: +$("#fR").value, lora_alpha: +$("#fA").value, max_seq_len: +$("#fLen").value,
        batch_size: +$("#fBs").value, grad_accum: +$("#fGa").value, max_steps: +$("#fMs").value, load_in_4bit: $("#f4").checked,
        assistant_only_loss: $("#fAo").checked, merge: $("#fMerge").checked, trust_remote_code: $("#fTrc").checked,
        test_prompt: $("#fTest").value.trim(), llama_cpp_dir: $("#fLcpp").value.trim() };
      T.form = cfg;
      if (cfg.llama_cpp_dir !== (S.cfg.train?.llama_cpp_dir || "")) { S.cfg.train = { ...(S.cfg.train || {}), llama_cpp_dir: cfg.llama_cpp_dir }; saveCfg(true); }
      try { const j = await api("/api/train/jobs", { method: "POST", body: cfg }); T.sel = j.id; await drawJobs(); drawJob(j.id); $("#tJob").scrollIntoView({ behavior: "smooth" }); }
      catch (e) { toast(e.message, 6000); }
    };
  }

  // ---------------- jobs ----------------
  const ST = { running: "running", done: "done", failed: "failed", stopped: "stopped", interrupted: "interrupted" };
  async function drawJobs() {
    T.jobs = await api("/api/train/jobs");
    const box = $("#tJobs");
    box.innerHTML = '<div class="list jobs" id="jobList"></div>';
    const list = $("#jobList");
    if (!T.jobs.length) list.append(el("div", "li", '<span class="muted">No runs yet.</span>'));
    for (const j of T.jobs) {
      const li = el("div", "li" + (T.sel === j.id ? " on" : ""), `<span class="dot ${j.status}"></span><div class="grow"><div class="nm">${esc(j.kind === "install" ? "Environment install" : j.name || j.id)}</div><div class="faint">${j.kind === "train" ? esc(j.base_model) + " · " : ""}${ago(j.started)}${j.last_loss != null ? ` · loss ${j.last_loss}` : ""}</div></div><span class="badge">${ST[j.status] || j.status}</span>`);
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
    const j = await api(`/api/train/jobs/${id}`).catch(() => null); if (!j) return;
    T.selRunning = j.status === "running";
    const box = $("#tJob"), m = j.metrics;
    const last = [...m].reverse().find(x => x.event === "step"), data = m.find(x => x.event === "data"), model = m.find(x => x.event === "model"), env = m.find(x => x.event === "env");
    const phase = [...m].reverse().find(x => x.event === "phase"), sample = m.find(x => x.event === "sample");
    const out = j.outputs || {};
    const usage = [];
    if (j.kind === "train" && out.adapter) {
      const eng = j.cfg.engine_id && (S.cfg.providers || []).find(p => p.engine === j.cfg.engine_id);
      usage.push(eng ? `<div class="row" style="gap:6px;margin-bottom:8px"><b>llama.cpp</b> – ready, in the model picker: <span class="mono">${esc(eng.name)}</span><span class="spacer"></span><button class="btn sm" id="jEngChat">${icon("message", 14)} Chat with it</button></div>`
        : `<div class="row" style="gap:6px;margin-bottom:8px;flex-wrap:wrap"><button class="btn sm pri" id="jEng">${icon("cube", 14)} Run with llama.cpp</button><select class="inp" id="jEngQ" style="max-width:140px">${["Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "F16"].map(x => `<option ${x === (j.cfg.engine_quant || "Q6_K") ? "selected" : ""}>${x}</option>`).join("")}</select><span class="faint">base-model GGUF (shared) + LoRA adapter GGUF – Flintbox's engine runs it on the GPU</span></div>`);
    }
    if (out["adapter-lora.gguf"]) usage.push(`<b>llama.cpp</b> – manual start:<pre class="logbox">llama-server -m ${esc((S.cfg.engines || []).find(e => e.id === j.cfg.engine_id)?.gguf || "<base-model.gguf>")} --lora "${esc(out["adapter-lora.gguf"])}"</pre>`);
    if (out.adapter) usage.push(`<b>Ollama</b> – Modelfile:<pre class="logbox">FROM ${esc(j.cfg.base_model)}\nADAPTER ${esc(out.adapter)}</pre>`);
    if (j.cfg.ollama_model) usage.unshift(`<b>Ollama</b> – ready, in the model picker: <span class="mono">${esc(j.cfg.ollama_model)}</span>`);
    if (out.merged && !j.cfg.ollama_model) usage.unshift(`<div class="row" style="gap:6px;margin-bottom:8px"><input class="inp" id="jOllName" value="${esc(j.cfg.name || "flintbox-lora")}" style="max-width:240px"><button class="btn sm pri" id="jOll">Import into Ollama</button><span class="faint">8-bit quantized – you can chat with it right after</span></div>`);
    if (out.merged) usage.push(`<b>Merged model</b> – convert to GGUF with llama.cpp:<pre class="logbox">python convert_hf_to_gguf.py "${esc(out.merged)}" --outtype q8_0</pre>`);
    box.innerHTML = `<div class="card"><div class="row"><span class="dot ${j.status}"></span><b>${esc(j.kind === "install" ? "Environment install" : j.cfg.name || j.id)}</b><span class="badge">${ST[j.status] || j.status}</span>${phase && j.status === "running" ? `<span class="faint">${esc(phase.phase)}</span>` : ""}<span class="spacer"></span>${j.status === "running" ? '<button class="btn sm danger" id="jStop">Stop</button>' : ""}</div>
      ${j.kind === "train" ? `<div class="kv" style="margin:12px 0">
        <span>Base model</span><span class="mono" style="font-size:12px">${esc(j.cfg.base_model)}</span>
        ${env ? `<span>Device</span><span>${env.cuda ? esc(env.gpu) : "CPU"}${env.quant_4bit ? " · 4-bit" : ""}</span>` : ""}
        ${data ? `<span>Data</span><span>${data.examples} examples · avg. ${data.avg_tokens} tokens</span>` : ""}
        ${model ? `<span>Trained parameters</span><span>${model.trainable_params.toLocaleString()} (${model.pct}%)</span>` : ""}
        ${last ? `<span>Progress</span><span>step ${last.step}/${last.max_steps} · loss ${last.loss}${last.vram_gb ? ` · ${last.vram_gb} GB VRAM` : ""}</span>` : ""}</div>${chart(m)}` : ""}
      ${sample ? `<h2 style="margin:16px 0 6px">Test answer</h2><div class="faint">${esc(sample.prompt)}</div><div class="logbox" style="color:var(--text)">${esc(sample.output)}</div>` : ""}
      ${out.adapter ? `<div class="btns" style="margin-top:14px"><button class="btn sm pri" id="jEval">${icon("check", 14)} Evaluate: what changed?</button><button class="btn sm" id="jIns">${icon("layers", 14)} Insight: which layers changed?</button></div>` : ""}
      ${usage.length ? `<h2 style="margin:16px 0 6px">Usage</h2>${usage.join("")}` : ""}
      <h2 style="margin:16px 0 6px">Log</h2><div class="logbox" id="jLog">${esc(j.log)}</div></div>`;
    const lg = $("#jLog"); lg.scrollTop = lg.scrollHeight;
    $("#jOll")?.addEventListener("click", async () => { try { const r = await api(`/api/train/jobs/${id}/ollama`, { method: "POST", body: { name: $("#jOllName").value } }); T.sel = r.id; await drawJobs(); drawJob(r.id); } catch (e) { toast(e.message, 6000); } });
    $("#jEng")?.addEventListener("click", async () => { try { const r = await api(`/api/train/jobs/${id}/engine`, { method: "POST", body: { quant: $("#jEngQ").value, name: j.cfg.name } }); T.sel = r.id; await drawJobs(); drawJob(r.id); } catch (e) { toast(e.message, 6000); } });
    $("#jEngChat")?.addEventListener("click", async () => { const eng = (S.cfg.providers || []).find(p => p.engine === j.cfg.engine_id); if (!eng) return; S.cfg.active = { provider: eng.id, model: eng.models[0] }; S.cfg = await api("/api/config", { method: "PUT", body: S.cfg }); if (hasView("chat")) showView("chat"); else launchApp("core"); });
    $("#jEval")?.addEventListener("click", () => { showView("evals"); window.Evals?.withJob(id); });
    $("#jIns")?.addEventListener("click", () => { showView("insight"); window.Insight?.open("job:" + id); });
    $("#jStop")?.addEventListener("click", async () => { await api(`/api/train/jobs/${id}/stop`, { method: "POST" }); drawJob(id); drawJobs(); });
    if (!quiet) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return { render, useBase };
})();
