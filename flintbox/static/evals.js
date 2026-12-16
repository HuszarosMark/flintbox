// Flintbox LoRa – Tesztelés: the same questions to the base model and to trained adapters (or any connected model),
// with scores and a word-level diff, so a retraining shows what changed.
window.Evals = (() => {
  const E = { sets: [], set: null, runs: [], run: null, timer: null, pendingJobs: null, cmp: null };
  const root = () => $("#evalRoot");
  const pct = v => v == null ? "–" : Math.round(v * 100) + "%";
  const METRICS = [["judge", "Bíró", pct, "Az aktív modell pontozása (1–10) százalékban"], ["f1", "Egyezés", pct, "Szóátfedés a referenciaválasszal (token-F1)"],
    ["rouge_l", "ROUGE-L", pct, "Leghosszabb közös szósorozat a referenciával"], ["keywords", "Kulcsszavak", pct, "Kötelező kulcsszavak aránya a válaszban"],
    ["ref_ppl", "Ref. perplexitás", v => v == null ? "–" : v.toFixed(2), "Mennyire „természetes” a modellnek a referenciaválasz – kisebb a jobb"],
    ["change", "Változás", pct, "Mennyire tér el a válasz az alapmodellétől"], ["words", "Hossz", v => v == null ? "–" : Math.round(v) + " szó", ""],
    ["secs", "Idő", v => v == null ? "–" : v.toFixed(1) + " s", "Átlagos válaszidő"]];

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Tesztelés</h1><p class="lead">Ugyanazokat a kérdéseket kapja meg az alapmodell és a betanított változat(ok) – akár több korábbi tanítás is egyszerre. Pontszámok, szószintű eltérés és bíró-értékelés mutatja, mi változott az újratanítás után.</p></div>
        <button class="btn" id="evNew" data-ic="plus">Új tesztkészlet</button></div>
        <div class="evgrid"><div><h2 style="margin-top:0">Tesztkészletek</h2><div class="list" id="evSets"></div></div><div id="evMain"></div></div>`;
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
    if (!E.sets.length) box.append(el("div", "li", '<span class="muted">Még nincs tesztkészlet. Készíts egyet egy adatkészletből (a kivett példákon a modell nem tanul), vagy írd be a kérdéseket.</span>'));
    for (const s of E.sets) {
      const li = el("div", "li" + (E.set?.name === s.name ? " on" : ""), `<div class="grow"><div class="nm">${esc(s.name)}</div><div class="faint">${s.items} kérdés · ${s.runs} futás${s.source ? " · " + esc(s.source) : ""}</div></div>`);
      li.onclick = () => openSet(s.name);
      box.append(li);
    }
    if (!E.set && E.sets[0]) openSet(E.sets[0].name);
    else if (E.set) openSet(E.set.name, true);
  }

  // ---------------------------------------------------------------- test set + new run
  async function openSet(name, quiet) {
    E.set = await api(`/api/evals/sets/${encodeURIComponent(name)}`);
    $("#evSets").querySelectorAll(".li").forEach(li => li.classList.toggle("on", li.querySelector(".nm")?.textContent === name));
    const m = $("#evMain");
    const [src, cfg] = [await api("/api/insight/sources"), S.cfg];
    E.src = src;
    const jobs = src.jobs.filter(j => j.status !== "running");
    const pre = new Set(E.pendingJobs || []);
    const bases = [...new Set(jobs.map(j => j.base))];
    const endpoints = cfg.providers.flatMap(p => (p.models || []).filter(mm => !/embed|bge-|e5-|minilm/i.test(mm)).map(mm => ({ p, m: mm })));
    m.innerHTML = `<div class="card">
      <div class="row"><h3 class="grow" style="margin:0">${esc(E.set.name)}</h3><button class="ibtn" id="evDel" title="Törlés">${icon("trash", 15)}</button></div>
      <div class="faint">${E.set.items.length} kérdés${E.set.source ? " · " + esc(E.set.source) : ""}</div>
      <details style="margin-top:8px"><summary class="faint" style="cursor:pointer">Kérdések szerkesztése</summary><div id="evItems" style="margin-top:8px"></div>
        <div class="btns"><button class="btn sm" id="evAdd">Új kérdés</button><button class="btn sm pri" id="evSave">Mentés</button></div></details>
      <h4 class="evh">Új tesztfutás</h4>
      <div class="evvars">
        <div><div class="faint" style="margin-bottom:4px">Betanított modellek (LoRA)</div><div class="mpick" id="evJobs" style="max-height:170px">${jobs.length ? jobs.map(j => `<label><input type="checkbox" value="${esc(j.id)}" data-base="${esc(j.base)}" ${pre.has(j.id) ? "checked" : ""}><span class="grow">${esc(j.name || j.id)} <span class="faint">· ${ago(j.started)}</span></span><span class="faint mono" style="font-size:11px">${esc(j.base.split(/[\\/]/).pop())}</span></label>`).join("") : '<span class="faint">Még nincs kész tanítás.</span>'}</div>
          <label class="switch" style="margin-top:8px"><input type="checkbox" id="evBase" checked><span class="tr"></span>Alapmodell is (összehasonlításhoz)</label>
          <input class="inp mono" id="evBaseModel" placeholder="Alapmodell (HF azonosító / mappa) – a tanításokból kitöltődik" style="margin-top:6px;font-size:12px" value="${esc(bases.length === 1 ? bases[0] : "")}"></div>
        <div><div class="faint" style="margin-bottom:4px">Kapcsolt modellek (Ollama, llama.cpp…)</div><div class="mpick" id="evEps" style="max-height:170px">${endpoints.map((e, i) => `<label><input type="checkbox" data-i="${i}"><span class="grow mono" style="font-size:12px">${esc(e.m)}</span><span class="faint">${esc(e.p.name)}</span></label>`).join("") || '<span class="faint">Nincs kapcsolat.</span>'}</div>
          <div class="faint" style="margin-top:6px">Pl. az Ollamába exportált tanított modell és az eredeti összevetéséhez.</div></div>
      </div>
      <div class="row" style="gap:12px;margin-top:10px;flex-wrap:wrap"><label class="faint">Max. válaszhossz <input class="inp" id="evMax" type="number" value="256" style="width:80px;display:inline-block;margin-left:4px"></label>
        <label class="switch"><input type="checkbox" id="evJudge"><span class="tr"></span>Bíró: az aktív modell pontoz (${esc(cfg.active.model || cfg.active.provider)})</label>
        <span class="spacer"></span><button class="btn pri" id="evGo">Teszt indítása</button></div>
      <div class="faint" id="evHint" style="margin-top:6px"></div></div>
      <h2>Futtatások</h2><div id="evRuns"></div><div id="evRun" style="margin-top:12px"></div>`;
    E.pendingJobs = null;
    drawItems();
    const syncBase = () => {
      const sel = [...document.querySelectorAll("#evJobs input:checked")].map(i => i.dataset.base);
      const uniq = [...new Set(sel)];
      if (uniq.length === 1) $("#evBaseModel").value = uniq[0];
      $("#evHint").textContent = uniq.length > 1 ? "Egy futásban csak azonos alapmodellre készült tanítások hasonlíthatók össze." : "";
    };
    document.querySelectorAll("#evJobs input").forEach(i => i.onchange = syncBase);
    syncBase();
    $("#evDel").onclick = async () => { if (!confirm(`Törlöd a(z) „${E.set.name}” tesztkészletet? A futások megmaradnak.`)) return; await api(`/api/evals/sets/${encodeURIComponent(E.set.name)}`, { method: "DELETE" }); E.set = null; m.innerHTML = ""; loadSets(); };
    $("#evGo").onclick = async () => {
      const variants = [...document.querySelectorAll("#evJobs input:checked")].map(i => ({ kind: "adapter", job: i.value }));
      if ($("#evBase").checked && (variants.length || $("#evBaseModel").value.trim())) variants.unshift({ kind: "base", base_model: $("#evBaseModel").value.trim() });
      for (const i of document.querySelectorAll("#evEps input:checked")) { const e = endpoints[+i.dataset.i]; variants.push({ kind: "endpoint", provider: e.p.id, model: e.m }); }
      if (!variants.length) { toast("Válassz legalább egy modellt"); return; }
      try {
        const run = await api("/api/evals/runs", { method: "POST", body: { set: E.set.name, variants, max_new_tokens: +$("#evMax").value || 256, judge: $("#evJudge").checked } });
        await drawRuns(); openRun(run.id);
      } catch (e) { toast(e.message, 6000); }
    };
    await drawRuns();
    if (!quiet && E.runs[0]) openRun(E.runs[0].id, true);
  }
  function drawItems() {
    const box = $("#evItems"); box.innerHTML = "";
    E.set.items.forEach((it, i) => {
      const q = [...it.messages].reverse().find(m => m.role === "user")?.content || "";
      const ctx = it.messages.length > 1 ? `<div class="faint" style="font-size:12px">+ ${it.messages.length - 1} korábbi üzenet a beszélgetésből</div>` : "";
      const d = el("div", "evitem", `<div class="row"><b class="faint">#${i + 1}</b><span class="spacer"></span><button class="ibtn" style="width:22px;height:22px">${icon("x", 13)}</button></div>${ctx}
        <textarea class="inp" rows="2" data-k="q" placeholder="Kérdés">${esc(q)}</textarea>
        <textarea class="inp" rows="2" data-k="ref" placeholder="Referenciaválasz (nem kötelező)">${esc(it.reference || "")}</textarea>
        <input class="inp" data-k="kw" placeholder="Kötelező kulcsszavak, vesszővel (nem kötelező)" value="${esc((it.keywords || []).join(", "))}">`);
      d.querySelector("button").onclick = () => { E.set.items.splice(i, 1); drawItems(); };
      d.querySelectorAll("[data-k]").forEach(inp => inp.oninput = () => {
        if (inp.dataset.k === "q") { const u = [...it.messages].reverse().find(m => m.role === "user"); if (u) u.content = inp.value; else it.messages.push({ role: "user", content: inp.value }); }
        if (inp.dataset.k === "ref") it.reference = inp.value;
        if (inp.dataset.k === "kw") it.keywords = inp.value.split(",").map(s => s.trim()).filter(Boolean);
      });
      box.append(d);
    });
    $("#evAdd").onclick = () => { E.set.items.push({ messages: [{ role: "user", content: "" }], reference: "", keywords: [] }); drawItems(); };
    $("#evSave").onclick = async () => { try { E.set = await api(`/api/evals/sets/${encodeURIComponent(E.set.name)}`, { method: "PUT", body: { items: E.set.items, source: E.set.source } }); toast("Mentve"); loadSets(); } catch (e) { toast(e.message, 5000); } };
  }
  function newSet() {
    const { body, close } = modal(`<h2>Új tesztkészlet</h2>
      <div class="field"><label>Név</label><input class="inp" id="nsName" value="teszt-${new Date().toISOString().slice(0, 10)}"></div>
      <div class="tabs" style="margin-bottom:12px"><button class="on" data-m="ds">Adatkészletből</button><button data-m="man">Kézzel</button></div>
      <div id="nsDs"><div class="field"><label>Adatkészlet</label><select class="inp" id="nsData"></select></div>
        <div class="field"><label>Kérdések száma</label><input class="inp" id="nsN" type="number" value="20" style="max-width:120px"></div>
        <label class="switch"><input type="checkbox" id="nsHold" checked><span class="tr"></span>Kivétel a tanításból (ajánlott)</label>
        <div class="faint" style="margin-top:6px">A kiválasztott példák kikerülnek az adatkészletből, így a modellt olyan kérdéseken méred, amelyeket nem látott – különben csak a bemagolást mérnéd. A következő tanítás már nélkülük fut.</div></div>
      <div id="nsMan" style="display:none"><div class="field"><label>Kérdések – soronként egy (referenciaválasz: kérdés ⇥ válasz, tabulátorral vagy " || "-vel elválasztva)</label><textarea class="inp" id="nsText" rows="8" placeholder="Mi a felmondási idő? || 60 nap"></textarea></div></div>
      <div class="btns"><button class="btn pri" id="nsGo">Létrehozás</button></div>`, null, true);
    let mode = "ds";
    api("/api/train/datasets").then(ds => { body.querySelector("#nsData").innerHTML = ds.map(d => `<option value="${esc(d.name)}">${esc(d.name)} (${d.count ?? d.examples ?? ""})</option>`).join("") || "<option value=''>Nincs adatkészlet</option>"; });
    body.querySelectorAll(".tabs button").forEach(b => b.onclick = () => { mode = b.dataset.m; body.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("on", x === b)); body.querySelector("#nsDs").style.display = mode === "ds" ? "" : "none"; body.querySelector("#nsMan").style.display = mode === "man" ? "" : "none"; });
    body.querySelector("#nsGo").onclick = async () => {
      const name = body.querySelector("#nsName").value.trim() || "teszt";
      try {
        if (mode === "ds") {
          const r = await api("/api/evals/sets/from-dataset", { method: "POST", body: { name, dataset: body.querySelector("#nsData").value, n: +body.querySelector("#nsN").value || 20, holdout: body.querySelector("#nsHold").checked } });
          toast(r.removed ? `${r.items.length} kérdés – ennyi példa kikerült a tanításból` : `${r.items.length} kérdés`, 4000);
          E.set = r;
        } else {
          const items = body.querySelector("#nsText").value.split("\n").map(l => l.trim()).filter(Boolean).map(l => { const [q, ref] = l.split(/\t| \|\| /); return { prompt: q, reference: ref || "" }; });
          E.set = await api(`/api/evals/sets/${encodeURIComponent(name)}`, { method: "PUT", body: { items, source: "kézi" } });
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
    if (!E.runs.length) { box.innerHTML = '<div class="faint">Még nem futott teszt ezen a készleten.</div>'; return; }
    box.innerHTML = `<div class="list">${E.runs.map(r => `<div class="li ${E.run?.id === r.id ? "on" : ""}" data-id="${r.id}"><span class="dot ${r.status}"></span><div class="grow"><div class="nm">${r.variants.map(v => esc(v.label)).join(" · ")}</div><div class="faint">${ago(r.started)}${r.judged ? " · bíró értékelte" : ""}</div></div>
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
    return `<div class="card" style="margin-top:10px"><div class="faint" style="margin-bottom:6px">${key === "judge" ? "Bíró-pontszám" : "Egyezés a referenciával"} futásról futásra</div>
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
    box.innerHTML = `<div class="card"><div class="row"><span class="dot ${run.status}"></span><b>${esc(run.set)}</b><span class="badge">${{ running: "fut", done: "kész", failed: "hiba", stopped: "leállítva", interrupted: "megszakadt" }[run.status] || run.status}</span>
        ${run.status === "running" ? `<span class="faint">${esc(run.phase || "")} · ${done}/${run.results.length} kérdés</span>` : ""}<span class="spacer"></span>
        ${run.status === "running" ? '<button class="btn sm danger" id="erStop">Leállítás</button>' : `<button class="btn sm" id="erJudge" title="Az aktív modell pontozza a válaszokat">${run.judged ? "Bíró újra" : "Bíró értékelés"}</button><button class="ibtn" id="erDel" title="Törlés">${icon("trash", 15)}</button>`}</div>
      ${cols.length ? `<table class="evtab"><thead><tr><th>Modell</th>${cols.map(([k, l, , t]) => `<th title="${esc(t)}">${l}</th>`).join("")}<th title="Az alapmodellhez képest jobb / rosszabb / döntetlen">vs. alap</th></tr></thead><tbody>
        ${run.variants.map(v => { const s = S2[v.id] || {}; return `<tr><td><b>${esc(v.label)}</b> <span class="faint">${{ base: "alap", adapter: "LoRA", endpoint: "kapcsolat" }[v.kind]}</span></td>${cols.map(([k, , f]) => `<td class="${best[k] != null && s[k] === best[k] ? "best" : ""}">${f(s[k])}${k !== "words" && k !== "secs" && k !== "ref_ppl" && s[k] != null ? `<div class="bar"><i style="width:${Math.round(s[k] * 100)}%"></i></div>` : ""}</td>`).join("")}<td>${s.vs_base ? `<span class="ok">${s.vs_base.win}</span> / <span class="err">${s.vs_base.loss}</span> / ${s.vs_base.tie}` : "–"}</td></tr>`; }).join("")}
      </tbody></table>` : `<div class="faint" style="margin:10px 0">${run.status === "running" ? "A pontszámok a futás végén jelennek meg." : "Nincs pontszám (nincs referenciaválasz – kapcsold be a bírót)."}</div>`}
      ${run.log && run.status !== "done" ? `<details ${run.status === "failed" ? "open" : ""}><summary class="faint">Napló</summary><div class="logbox">${esc(run.log)}</div></details>` : ""}
      ${others.length && base ? `<div class="row" style="gap:6px;margin:14px 0 4px"><span class="faint">Eltérés az alapmodelltől:</span>${others.map(v => `<button class="chip ${E.cmp === v.id ? "on" : ""}" data-v="${esc(v.id)}">${esc(v.label)}</button>`).join("")}<span class="faint" style="margin-left:8px"><span class="dadd">új</span> <span class="ddel">kimaradt</span></span></div>` : ""}
      <div id="erItems"></div></div>`;
    box.querySelectorAll(".chip[data-v]").forEach(c => c.onclick = () => { E.cmp = c.dataset.v; openRun(id, true); });
    $("#erStop")?.addEventListener("click", async () => { await api(`/api/evals/runs/${id}/stop`, { method: "POST" }); openRun(id, true); });
    $("#erDel")?.addEventListener("click", async () => { if (!confirm("Törlöd ezt a tesztfutást?")) return; await api(`/api/evals/runs/${id}`, { method: "DELETE" }); E.run = null; box.innerHTML = ""; drawRuns(); });
    $("#erJudge")?.addEventListener("click", async e => { e.target.disabled = true; e.target.textContent = "Értékelés…"; try { await api(`/api/evals/runs/${id}/judge`, { method: "POST" }); await openRun(id, true); drawRuns(); } catch (err) { toast(err.message, 6000); e.target.disabled = false; } });
    drawRunItems(run, base);
    if (!quiet) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function drawRunItems(run, base) {
    const box = $("#erItems"); const items = E.set?.name === run.set ? E.set.items : [];
    box.innerHTML = run.results.map(r => {
      const it = items[r.item] || { messages: [], reference: "" };
      const q = [...it.messages].reverse().find(m => m.role === "user")?.content || "";
      const cells = run.variants.map(v => {
        const o = r.outputs[v.id];
        if (!o) return `<div class="evans pending"><div class="faint">${esc(v.label)}</div><span class="faint">…</span></div>`;
        const sc = o.scores || {};
        const tags = [sc.judge != null ? `bíró ${pct(sc.judge)}` : "", sc.f1 != null ? `egyezés ${pct(sc.f1)}` : "", sc.keywords != null ? `kulcsszó ${pct(sc.keywords)}` : "", o.ref_nll != null ? `nll ${o.ref_nll.toFixed(2)}` : "", sc.change != null ? `változás ${pct(sc.change)}` : ""].filter(Boolean).join(" · ");
        const showDiff = base && v.id === E.cmp && r.outputs[base.id];
        return `<div class="evans ${v.id === E.cmp ? "cmp" : ""}"><div class="row"><b style="font-size:12.5px">${esc(v.label)}</b><span class="spacer"></span><span class="faint" style="font-size:11.5px">${tags}</span></div>
          <div class="txt">${showDiff ? wordDiff(r.outputs[base.id].text, o.text) : esc(o.text)}</div></div>`;
      }).join("");
      return `<div class="evres"><div class="evq"><b>#${r.item + 1}</b> ${esc(q.slice(0, 600))}${it.reference ? `<div class="faint" style="margin-top:4px"><b>Referencia:</b> ${esc(it.reference.slice(0, 600))}</div>` : ""}</div><div class="evcols" style="grid-template-columns:repeat(${Math.min(run.variants.length, 3)},1fr)">${cells}</div></div>`;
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
    if (!E.sets.length) toast("Készíts egy tesztkészletet (fent: Új tesztkészlet), a tanítás ki lesz választva.", 5000);
  }
  return { render, withJob };
})();

// muted series palette shared by Tesztelés and Elemzés
const PAL = ["#7aa2d6", "#c9a26b", "#7fb39a", "#b98aa6", "#9aa0a8", "#a89cd0", "#d08b72", "#6fa8b8"];
