// Flintbox Model Builder – Test bench: the same questions to the base model and to trained adapters (or any connected model),
// with scores and a word-level diff, so a retraining shows what changed.
window.Evals = (() => {
  const E = { drafts: new Map(), sets: [], set: null, runs: [], run: null, timer: null, pendingJobs: null, cmp: null };
  const root = () => $("#evalRoot");
  const pct = v => v == null ? "–" : Math.round(v * 100) + "%";
  const METRICS = [["judge", "Judge", pct, "Score from the active model (1–10) as a percentage"], ["f1", "Match", pct, "Word overlap with the reference answer (token-F1)"],
    ["rouge_l", "ROUGE-L", pct, "Longest common word sequence with the reference"], ["keywords", "Keywords", pct, "Share of required keywords in the answer"],
    ["ref_ppl", "Ref. perplexity", v => v == null ? "–" : v.toFixed(2), "How “natural” the reference answer is to the model – lower is better"],
    ["change", "Change", pct, "How much the answer differs from the base model's"], ["words", "Length", v => v == null ? "–" : Math.round(v) + " words", ""],
    ["secs", "Time", v => v == null ? "–" : v.toFixed(1) + " s", "Average answer time"]];

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Evaluation</h1><p class="lead">The base model and the trained version(s) – even several earlier trainings at once – get the same questions. Scores, word-level differences and a judge rating show what changed after retraining.</p></div>
        <button class="btn" id="evNew" data-ic="plus">New test set</button></div>
        <div class="evgrid"><div><h2 style="margin-top:0">Test sets</h2><div class="list" id="evSets"></div></div><div id="evMain"></div></div>`;
      hydrateIcons(r);
      $("#evNew").onclick = newSet;
    }
    await loadSets();
    if (!E.timer) E.timer = setInterval(tick, 2500);
  }
  async function tick() {
    if (S.view !== "evals" || !E.run || E.run.status !== "running") return;
    await openRun(E.run.id, true);
    if (E.run.status !== "running") drawRuns();
  }
  async function loadSets() {
    E.sets = await api("/api/evals/sets");
    const box = $("#evSets"); box.innerHTML = "";
    if (!E.sets.length) box.append(el("div", "li", '<span class="muted">No test set yet. Make one from a dataset (the model does not train on the examples taken out) or type the questions.</span>'));
    for (const s of E.sets) {
      const li = el("div", "li" + (E.set?.name === s.name ? " on" : ""), `<div class="grow"><div class="nm">${esc(s.name)}</div><div class="faint">${s.items} question${s.items === 1 ? "" : "s"} · ${s.runs} run${s.runs === 1 ? "" : "s"}${s.source ? " · " + esc(s.source) : ""}</div></div>`);
      li.onclick = () => openSet(s.name);
      box.append(li);
    }
    if (!E.set && E.sets[0]) openSet(E.sets[0].name);
    else if (E.set) openSet(E.set.name, true);
  }

  // ---------------------------------------------------------------- test set + new run
  async function openSet(name, quiet) {
    if (E.run && E.run.set !== name) E.run = null;  // a test of another set
    const saved = await api(`/api/evals/sets/${encodeURIComponent(name)}`);
    E.set = E.drafts.get(name) || saved;  // what was changed and not saved yet is still here after a look at another page or set
    $("#evSets").querySelectorAll(".li").forEach(li => li.classList.toggle("on", li.querySelector(".nm")?.textContent === name));
    const m = $("#evMain");
    const [src, cfg] = [await api("/api/insight/sources"), S.cfg];
    E.src = src;
    const jobs = src.jobs.filter(j => j.status !== "running");
    const pre = new Set(E.pendingJobs || []);
    const bases = [...new Set(jobs.map(j => j.base))];
    const endpoints = cfg.providers.flatMap(p => (p.models || []).filter(mm => !/embed|bge-|e5-|minilm/i.test(mm)).map(mm => ({ p, m: mm })));
    m.innerHTML = `<div class="card">
      <div class="row"><h3 class="grow" style="margin:0">${esc(E.set.name)}</h3><button class="ibtn" id="evDel" title="Delete">${icon("trash", 15)}</button></div>
      <div class="faint">${E.set.items.length} questions${E.set.source ? " · " + esc(E.set.source) : ""}</div>
      <div id="evUnsaved" ${E.drafts.has(name) ? "" : "hidden"}><span class="badge warn">changes not saved</span> <span class="faint">A test uses the saved questions.</span> <button class="btn sm ghost" id="evDrop">Discard them</button></div>
      <details style="margin-top:8px" ${E.drafts.has(name) ? "open" : ""}><summary class="faint" style="cursor:pointer">Edit questions</summary><div id="evItems" style="margin-top:8px"></div>
        <div class="btns"><button class="btn sm" id="evAdd">New question</button><button class="btn sm pri" id="evSave">Save</button></div></details>
      <h4 class="evh">New test run</h4>
      <div class="evvars">
        <div><div class="faint" style="margin-bottom:4px">Trained models (LoRA)</div><div class="mpick" id="evJobs" style="max-height:170px">${jobs.length ? jobs.map(j => `<label><input type="checkbox" value="${esc(j.id)}" data-base="${esc(j.base)}" ${pre.has(j.id) ? "checked" : ""}><span class="grow">${esc(j.name || j.id)} <span class="faint">· ${ago(j.started)}</span></span><span class="faint mono" style="font-size:11px">${esc(j.base.split(/[\\/]/).pop())}</span></label>`).join("") : '<span class="faint">No finished training yet.</span>'}</div>
          <label class="switch" style="margin-top:8px"><input type="checkbox" id="evBase" checked><span class="tr"></span>Include the base model (for comparison)</label>
          <input class="inp mono" id="evBaseModel" placeholder="Base model (HF ID / folder) – filled in from the trainings" style="margin-top:6px;font-size:12px" value="${esc(bases.length === 1 ? bases[0] : "")}"></div>
        <div><div class="faint" style="margin-bottom:4px">Connected models (Ollama, llama.cpp…)</div><div class="mpick" id="evEps" style="max-height:170px">${endpoints.map((e, i) => `<label><input type="checkbox" data-i="${i}"><span class="grow mono" style="font-size:12px">${esc(e.m)}</span><span class="faint">${esc(e.p.name)}</span></label>`).join("") || '<span class="faint">No connections.</span>'}</div>
          <div class="faint" style="margin-top:6px">e.g. to compare a trained model exported to llama.cpp or Ollama with the original.</div></div>
      </div>
      <div class="row" style="gap:12px;margin-top:10px;flex-wrap:wrap"><label class="faint">Max. answer length <input class="inp" id="evMax" type="number" value="256" style="width:80px;display:inline-block;margin-left:4px"></label>
        <label class="switch" title="Off: the models answer at once, which is quick and easy to compare. On: up to 2,048 more tokens per answer for the thoughts; only the answer is scored."><input type="checkbox" id="evThink"><span class="tr"></span>Think before answering (slower)</label>
        <label class="switch"><input type="checkbox" id="evJudge"><span class="tr"></span>Judge: the active model scores (${esc(cfg.active.model || cfg.active.provider)})</label>
        <span class="spacer"></span><button class="btn pri" id="evGo">Start test</button></div>
      <div class="faint" id="evHint" style="margin-top:6px"></div></div>
      <h2>Runs</h2><div id="evRuns"></div><div id="evRun" style="margin-top:12px"></div>`;
    E.pendingJobs = null;
    drawItems();
    $("#evDrop").onclick = () => { E.drafts.delete(name); openSet(name, true); };
    const syncBase = () => {
      const sel = [...document.querySelectorAll("#evJobs input:checked")].map(i => i.dataset.base);
      const uniq = [...new Set(sel)];
      if (uniq.length === 1) $("#evBaseModel").value = uniq[0];
      $("#evHint").textContent = uniq.length > 1 ? "One run can only compare trainings made on the same base model." : "";
    };
    document.querySelectorAll("#evJobs input").forEach(i => i.onchange = syncBase);
    syncBase();
    $("#evDel").onclick = async () => { if (!confirm(`Delete the test set “${E.set.name}”? Its runs are kept.`)) return; await api(`/api/evals/sets/${encodeURIComponent(E.set.name)}`, { method: "DELETE" }); E.drafts.delete(E.set.name); E.set = null; m.innerHTML = ""; loadSets(); };
    $("#evGo").onclick = async () => {
      const variants = [...document.querySelectorAll("#evJobs input:checked")].map(i => ({ kind: "adapter", job: i.value }));
      if ($("#evBase").checked && (variants.length || $("#evBaseModel").value.trim())) variants.unshift({ kind: "base", base_model: $("#evBaseModel").value.trim() });
      for (const i of document.querySelectorAll("#evEps input:checked")) { const e = endpoints[+i.dataset.i]; variants.push({ kind: "endpoint", provider: e.p.id, model: e.m }); }
      if (!variants.length) { toast("Pick at least one model"); return; }
      try {
        const run = await api("/api/evals/runs", { method: "POST", body: { set: E.set.name, variants, max_new_tokens: +$("#evMax").value || 256, judge: $("#evJudge").checked, think: $("#evThink").checked } });
        await drawRuns(); openRun(run.id);
      } catch (e) { toast(e.message, 6000); }
    };
    await drawRuns();
    if (!quiet && E.runs[0]) openRun(E.runs[0].id, true);
  }
  function changed() { E.drafts.set(E.set.name, E.set); if ($("#evUnsaved")) $("#evUnsaved").hidden = false; }
  function drawItems() {
    const box = $("#evItems"); box.innerHTML = "";
    E.set.items.forEach((it, i) => {
      const q = [...it.messages].reverse().find(m => m.role === "user")?.content || "";
      const ctx = it.messages.length > 1 ? `<div class="faint" style="font-size:12px">+ ${it.messages.length - 1} earlier messages of the conversation</div>` : "";
      const d = el("div", "evitem", `<div class="row"><b class="faint">#${i + 1}</b><span class="spacer"></span><button class="ibtn" style="width:22px;height:22px">${icon("x", 13)}</button></div>${ctx}
        <textarea class="inp" rows="2" data-k="q" placeholder="Question">${esc(q)}</textarea>
        <textarea class="inp" rows="2" data-k="ref" placeholder="Reference answer (optional)">${esc(it.reference || "")}</textarea>
        <input class="inp" data-k="kw" placeholder="Required keywords, comma separated (optional)" value="${esc((it.keywords || []).join(", "))}">`);
      d.querySelector("button").onclick = () => { E.set.items.splice(i, 1); changed(); drawItems(); };
      d.querySelectorAll("[data-k]").forEach(inp => inp.oninput = () => {
        if (inp.dataset.k === "q") { const u = [...it.messages].reverse().find(m => m.role === "user"); if (u) u.content = inp.value; else it.messages.push({ role: "user", content: inp.value }); }
        if (inp.dataset.k === "ref") it.reference = inp.value;
        if (inp.dataset.k === "kw") it.keywords = inp.value.split(",").map(s => s.trim()).filter(Boolean);
        changed();
      });
      box.append(d);
    });
    $("#evAdd").onclick = () => { E.set.items.push({ messages: [{ role: "user", content: "" }], reference: "", keywords: [] }); changed(); drawItems(); };
    $("#evSave").onclick = async () => { try { E.set = await api(`/api/evals/sets/${encodeURIComponent(E.set.name)}`, { method: "PUT", body: { items: E.set.items, source: E.set.source } }); E.drafts.delete(E.set.name); toast("Saved"); loadSets(); } catch (e) { toast(e.message, 5000); } };
  }
  // a test set is never replaced by a new one
  function freeName(name) {
    const taken = new Set(E.sets.map(s => s.name)); let n = name;
    for (let i = 2; taken.has(n); i++) n = `${name}-${i}`;
    return n;
  }
  function newSet() {
    const { body, close } = modal(`<h2>New test set</h2>
      <div class="field"><label>Name</label><input class="inp" id="nsName" value="${esc(freeName(`test-${new Date().toISOString().slice(0, 10)}`))}"></div>
      <div class="tabs" style="margin-bottom:12px"><button class="on" data-m="folder">From a Data Prep folder</button><button data-m="ds">From a dataset</button><button data-m="man">Manually</button></div>
      <div data-tab="folder"><div class="field"><label for="nsFolder">Data Prep folder</label><div class="row" style="gap:6px"><select class="inp grow" id="nsFolder"></select><button class="btn sm" id="nsPick">${icon("folder", 13)} Choose folder</button></div>
          <div class="faint" id="nsInfo" style="margin-top:4px"></div></div>
        <div class="grid2"><div class="field"><label for="nsPart">Questions</label><select class="inp" id="nsPart"><option value="eval">Held out from training (recommended)</option><option value="all">All examples</option></select></div>
          <div class="field"><label for="nsMax">At most <span class="faint">(0 = all)</span></label><input class="inp" id="nsMax" type="number" min="0" value="50"></div></div>
        <div class="faint" id="nsPartInfo"></div></div>
      <div data-tab="ds" style="display:none"><div class="field"><label>Dataset</label><select class="inp" id="nsData"></select></div>
        <div class="field"><label>Number of questions</label><input class="inp" id="nsN" type="number" value="20" style="max-width:120px"></div>
        <label class="switch"><input type="checkbox" id="nsHold" checked><span class="tr"></span>Hold out from training (recommended)</label>
        <div class="faint" style="margin-top:6px">The chosen examples are removed from the dataset, so you measure the model on questions it has not seen – otherwise you would only measure memorization. The next training runs without them.</div></div>
      <div data-tab="man" style="display:none"><div class="field"><label>Questions – one per line (reference answer: question ⇥ answer, separated by a tab or " || ")</label><textarea class="inp" id="nsText" rows="8" placeholder="What is the notice period? || 60 days"></textarea></div></div>
      <div class="btns"><button class="btn pri" id="nsGo">Create</button></div>`, null, true);
    let mode = "folder", folders = [], looking = true;
    const fsel = body.querySelector("#nsFolder"), part = body.querySelector("#nsPart");
    const held = f => (f.counts.chat_eval || 0) + (f.counts.pref_eval || 0), trained = f => (f.counts.chat_train || 0) + (f.counts.pref_train || 0);
    const about = () => {
      const f = folders.find(x => x.dir === fsel.value), all = part.value === "all", n = f ? held(f) + (all ? trained(f) : 0) : 0;
      body.querySelector("#nsInfo").innerHTML = !f ? looking ? "Looking for Data Prep folders…" : "No folder with question and answer examples yet: choose one, or prepare chat examples in Flintbox Data Prep."
        : `<span class="mono" style="font-size:12px;word-break:break-all">${esc(f.dir)}</span><br>${held(f)} held out · ${trained(f)} for training${n < 20 ? ' · <span class="badge warn">few questions</span> add your own with <b>New question</b> after creating the set' : ""}`;
      body.querySelector("#nsPartInfo").textContent = all ? "Only for a folder that none of the tested models was trained on – otherwise you measure memorization."
        : "The examples the folder keeps apart: no training has seen them. The folder is not changed.";
    };
    const drawFolders = dir => { fsel.innerHTML = folders.map(f => `<option value="${esc(f.dir)}">${esc(f.name || f.dir.split(/[\\/]/).pop())} · ${held(f)} held out</option>`).join("") || "<option value=''>No folder</option>"; if (dir) fsel.value = dir; about(); };
    fsel.onchange = part.onchange = about;
    body.querySelector("#nsPick").onclick = async () => {
      const p = await window.MyModels.pickFolder(fsel.value || ""); if (!p) return;
      try { const f = await api("/api/dataprep/inspect", { method: "POST", body: { dir: p } }); folders = [f, ...folders.filter(x => x.dir !== f.dir)]; drawFolders(f.dir); } catch (e) { toast(e.message, 5000); }
    };
    about();
    api("/api/dataprep/folders").then(fs => { folders = [...folders, ...fs.filter(f => held(f) + trained(f) && !folders.some(x => x.dir === f.dir))]; }).catch(e => toast(e.message, 5000)).finally(() => { looking = false; drawFolders(fsel.value); });
    api("/api/train/datasets").then(ds => { body.querySelector("#nsData").innerHTML = ds.map(d => `<option value="${esc(d.name)}">${esc(d.name)} (${d.count ?? d.examples ?? ""})</option>`).join("") || "<option value=''>No dataset</option>"; });
    body.querySelectorAll(".tabs button").forEach(b => b.onclick = () => { mode = b.dataset.m; body.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("on", x === b)); body.querySelectorAll("[data-tab]").forEach(t => t.style.display = t.dataset.tab === mode ? "" : "none"); });
    body.querySelector("#nsGo").onclick = async () => {
      const name = body.querySelector("#nsName").value.trim() || "test";
      try {
        if (mode === "folder") {
          if (!fsel.value) return toast("Choose a Data Prep folder first", 4000);
          E.set = await api("/api/evals/sets/from-folder", { method: "POST", body: { name, dir: fsel.value, n: +body.querySelector("#nsMax").value || 0, part: part.value } });
          toast(`${E.set.items.length} questions`, 4000);
        } else if (mode === "ds") {
          const r = await api("/api/evals/sets/from-dataset", { method: "POST", body: { name, dataset: body.querySelector("#nsData").value, n: +body.querySelector("#nsN").value || 20, holdout: body.querySelector("#nsHold").checked } });
          toast(r.removed ? `${r.items.length} questions – that many examples were removed from training` : `${r.items.length} questions`, 4000);
          E.set = r;
        } else {
          const items = body.querySelector("#nsText").value.split("\n").map(l => l.trim()).filter(Boolean).map(l => { const [q, ref] = l.split(/\t| \|\| /); return { prompt: q, reference: ref || "" }; });
          E.set = await api(`/api/evals/sets/${encodeURIComponent(name)}`, { method: "PUT", body: { items, source: "manual", new: true } });
        }
        close(); loadSets();
      } catch (e) { toast(e.message, 5000); }
    };
  }

  // ---------------------------------------------------------------- runs
  const vlabel = (run, id) => (run.variants.find(v => v.id === id) || {}).label || id;
  async function drawRuns() {
    if (!E.set) return;
    E.runs = await api(`/api/evals/runs?set=${encodeURIComponent(E.set.name)}`);
    const box = $("#evRuns"); if (!box) return;
    if (!E.runs.length) { box.innerHTML = '<div class="faint">No test has run on this set yet.</div>'; return; }
    box.innerHTML = `<div class="list">${E.runs.map(r => `<div class="li ${E.run?.id === r.id ? "on" : ""}" data-id="${r.id}"><span class="dot ${r.status}"></span><div class="grow"><div class="nm">${r.variants.map(v => esc(v.label)).join(" · ")}</div><div class="faint">${ago(r.started)}${r.think ? " · with thinking" : ""}${r.judged ? " · judged" : ""}</div></div>
      <div class="evmini">${r.variants.map(v => { const s = r.summary[v.id] || {}; const k = s.judge != null ? "judge" : s.f1 != null ? "f1" : null; return k ? `<span title="${esc(v.label)}">${pct(s[k])}</span>` : ""; }).join("")}</div></div>`).join("")}</div>
      ${historyChart()}`;
    box.querySelectorAll(".li").forEach(li => li.onclick = () => openRun(li.dataset.id));
  }
  function historyChart() {
    // one line per variant label across the runs of this set (oldest -> newest)
    const runs = [...E.runs].reverse().filter(r => r.status === "done");
    if (runs.length < 2) return "";
    const key = runs.some(r => Object.values(r.summary).some(s => s.judge != null)) ? "judge" : "f1";
    const series = {};
    runs.forEach((r, i) => r.variants.forEach(v => { const s = r.summary[v.id]; if (s && s[key] != null) (series[v.label] = series[v.label] || []).push([i, s[key]]); }));
    const W = 800, H = 150, P = 28, n = runs.length;
    const X = i => P + i / Math.max(1, n - 1) * (W - 2 * P), Y = v => H - P - v * (H - 2 * P);
    const lines = Object.entries(series).map(([lab, pts], k) => `<path d="${pts.map((p, j) => `${j ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("")}" fill="none" stroke="${PAL[k % PAL.length]}" stroke-width="1.8" vector-effect="non-scaling-stroke"/>${pts.map(p => `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="3" fill="${PAL[k % PAL.length]}"/>`).join("")}`).join("");
    const legend = Object.keys(series).map((lab, k) => `<span><i style="background:${PAL[k % PAL.length]}"></i>${esc(lab)}</span>`).join("");
    return `<div class="card" style="margin-top:10px"><div class="faint" style="margin-bottom:6px">${key === "judge" ? "Judge score" : "Match with the reference"} from run to run</div>
      <svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="height:150px"><line x1="${P}" x2="${W - P}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--line)"/><line x1="${P}" x2="${W - P}" y1="${Y(1)}" y2="${Y(1)}" stroke="var(--line)" stroke-dasharray="3 4"/>${lines}</svg><div class="legend">${legend}</div></div>`;
  }
  async function openRun(id, quiet) {
    const run = await api(`/api/evals/runs/${id}`).catch(() => null); if (!run) return;
    E.run = run;
    document.querySelectorAll("#evRuns .li").forEach(li => li.classList.toggle("on", li.dataset.id === id));
    const box = $("#evRun");
    const base = run.variants.find(v => v.kind === "base");
    const others = run.variants.filter(v => v !== base);
    if (!E.cmp || !run.variants.some(v => v.id === E.cmp)) E.cmp = (others[0] || run.variants[0]).id;
    const done = run.results.filter(r => Object.keys(r.outputs).length === run.variants.length).length;
    const S2 = run.summary || {};
    const hasMetric = k => run.variants.some(v => S2[v.id]?.[k] != null);
    const cols = METRICS.filter(([k]) => hasMetric(k));
    const best = {};
    for (const [k] of cols) { const vals = run.variants.map(v => S2[v.id]?.[k]).filter(v => v != null); if (vals.length > 1 && !["words", "secs", "change"].includes(k)) best[k] = k === "ref_ppl" ? Math.min(...vals) : Math.max(...vals); }
    box.innerHTML = `<div class="card"><div class="row"><span class="dot ${run.status}"></span><b>${esc(run.set)}</b><span class="badge">${{ running: "running", done: "done", failed: "failed", stopped: "stopped", interrupted: "interrupted" }[run.status] || run.status}</span>${run.think ? '<span class="badge">with thinking</span>' : ""}
        ${run.status === "running" ? `<span class="faint">${esc(run.phase || "")} · ${done}/${run.results.length} questions</span>` : ""}<span class="spacer"></span>
        ${run.status === "running" ? '<button class="btn sm danger" id="erStop">Stop</button>' : `<button class="btn sm" id="erJudge" title="The active model scores the answers">${run.judged ? "Judge again" : "Judge"}</button><button class="ibtn" id="erDel" title="Delete">${icon("trash", 15)}</button>`}</div>
      ${cols.length ? `<table class="evtab"><thead><tr><th>Model</th>${cols.map(([k, l, , t]) => `<th title="${esc(t)}">${l}</th>`).join("")}<th title="Compared with the base model: better / worse / tie">vs. base</th></tr></thead><tbody>
        ${run.variants.map(v => { const s = S2[v.id] || {}; return `<tr><td><b>${esc(v.label)}</b> <span class="faint">${{ base: "base", adapter: "LoRA", endpoint: "connection" }[v.kind]}</span></td>${cols.map(([k, , f]) => `<td class="${best[k] != null && s[k] === best[k] ? "best" : ""}">${f(s[k])}${k !== "words" && k !== "secs" && k !== "ref_ppl" && s[k] != null ? `<div class="bar"><i style="width:${Math.round(s[k] * 100)}%"></i></div>` : ""}</td>`).join("")}<td>${s.vs_base ? `<span class="ok">${s.vs_base.win}</span> / <span class="err">${s.vs_base.loss}</span> / ${s.vs_base.tie}` : "–"}</td></tr>`; }).join("")}
      </tbody></table>` : `<div class="faint" style="margin:10px 0">${run.status === "running" ? "Scores appear at the end of the run." : "No scores (no reference answers – turn on the judge)."}</div>`}
      ${run.error ? `<div class="errbox" style="margin:8px 0">${esc(run.error)}</div>` : ""}${run.variants.filter(v => S2[v.id]?.failed).map(v => `<div class="note" style="margin:8px 0">${esc(v.label)}: ${S2[v.id].failed} questions were not answered; they are not in the averages.</div>`).join("")}${run.judge_failed ? `<div class="note" style="margin:8px 0">The judge gave no score for ${run.judge_failed} questions.</div>` : ""}
      ${run.log && run.status !== "done" ? `<details ${run.status === "failed" ? "open" : ""}><summary class="faint">Log</summary><div class="logbox">${esc(run.log)}</div></details>` : ""}
      ${others.length && base ? `<div class="row" style="gap:6px;margin:14px 0 4px"><span class="faint">Difference from the base model:</span>${others.map(v => `<button class="chip ${E.cmp === v.id ? "on" : ""}" data-v="${esc(v.id)}">${esc(v.label)}</button>`).join("")}<span class="faint" style="margin-left:8px"><span class="dadd">new</span> <span class="ddel">dropped</span></span></div>` : ""}
      <div id="erItems"></div></div>`;
    box.querySelectorAll(".chip[data-v]").forEach(c => c.onclick = () => { E.cmp = c.dataset.v; openRun(id, true); });
    $("#erStop")?.addEventListener("click", async () => { await api(`/api/evals/runs/${id}/stop`, { method: "POST" }); openRun(id, true); });
    $("#erDel")?.addEventListener("click", async () => { if (!confirm("Delete this test run?")) return; await api(`/api/evals/runs/${id}`, { method: "DELETE" }); E.run = null; box.innerHTML = ""; drawRuns(); });
    $("#erJudge")?.addEventListener("click", async e => { e.target.disabled = true; e.target.textContent = "Judging…"; try { await api(`/api/evals/runs/${id}/judge`, { method: "POST" }); await openRun(id, true); drawRuns(); } catch (err) { toast(err.message, 6000); e.target.disabled = false; } });
    drawRunItems(run, base);
    if (!quiet) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function drawRunItems(run, base) {
    const box = $("#erItems"); const items = run.items || (E.set?.name === run.set && E.set.items.length === run.results.length ? E.set.items : []);
    box.innerHTML = run.results.map(r => {
      const it = items[r.item] || { messages: [], reference: "" };
      const q = [...it.messages].reverse().find(m => m.role === "user")?.content || "";
      const cells = run.variants.map(v => {
        const o = r.outputs[v.id];
        if (!o) return `<div class="evans pending"><div class="faint">${esc(v.label)}</div><span class="faint">…</span></div>`;
        const thoughts = o.thoughts ? `<details><summary class="faint">Thoughts</summary><div class="txt faint">${esc(o.thoughts)}</div></details>` : "";
        if (o.error) return `<div class="evans"><b style="font-size:12.5px">${esc(v.label)}</b><div class="faint">No answer: ${esc(o.error)}</div>${thoughts}</div>`;
        const sc = o.scores || {};
        const tags = [sc.judge != null ? `judge ${pct(sc.judge)}` : "", sc.f1 != null ? `match ${pct(sc.f1)}` : "", sc.keywords != null ? `keywords ${pct(sc.keywords)}` : "", o.ref_nll != null ? `nll ${o.ref_nll.toFixed(2)}` : "", sc.change != null ? `change ${pct(sc.change)}` : ""].filter(Boolean).join(" · ");
        const showDiff = base && v.id === E.cmp && r.outputs[base.id] && !r.outputs[base.id].error;
        return `<div class="evans ${v.id === E.cmp ? "cmp" : ""}"><div class="row"><b style="font-size:12.5px">${esc(v.label)}</b><span class="spacer"></span><span class="faint" style="font-size:11.5px">${tags}</span></div>
          <div class="txt">${showDiff ? wordDiff(r.outputs[base.id].text, o.text) : esc(o.text)}</div>${thoughts}</div>`;
      }).join("");
      return `<div class="evres"><div class="evq"><b>#${r.item + 1}</b> ${esc(q.slice(0, 600))}${it.reference ? `<div class="faint" style="margin-top:4px"><b>Reference:</b> ${esc(it.reference.slice(0, 600))}</div>` : ""}</div><div class="evcols" style="grid-template-columns:repeat(${Math.min(run.variants.length, 3)},1fr)">${cells}</div></div>`;
    }).join("");
  }
  function wordDiff(a, b) {
    // LCS over words: words only in b are "new", words only in a are "dropped"
    const A = a.split(/(\s+)/).filter(Boolean).slice(0, 900), B = b.split(/(\s+)/).filter(Boolean).slice(0, 900);
    const n = A.length, m = B.length, dp = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    let i = 0, j = 0, out = "";
    while (i < n && j < m) {
      if (A[i] === B[j]) { out += esc(B[j]); i++; j++; }
      else if (dp[i + 1][j] >= dp[i][j + 1]) { if (A[i].trim()) out += `<span class="ddel">${esc(A[i])}</span>`; i++; }
      else { out += /^\s+$/.test(B[j]) ? esc(B[j]) : `<span class="dadd">${esc(B[j])}</span>`; j++; }
    }
    while (i < n) { if (A[i].trim()) out += `<span class="ddel">${esc(A[i])}</span>`; i++; }
    while (j < m) { out += /^\s+$/.test(B[j]) ? esc(B[j]) : `<span class="dadd">${esc(B[j])}</span>`; j++; }
    return out;
  }
  async function withJob(jid) {
    E.pendingJobs = [jid];
    await render();
    if (!E.sets.length) toast("Create a test set (above: New test set); the training will be preselected.", 5000);
  }
  return { render, withJob };
})();

// muted series palette shared by Evaluation and Insight
const PAL = ["#7aa2d6", "#c9a26b", "#7fb39a", "#b98aa6", "#9aa0a8", "#a89cd0", "#d08b72", "#6fa8b8"];
