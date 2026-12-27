// PolyStrata: install it, get a model it can run and use it. Shown on Flintbox Serve's Models page and in the New model connection window
// of every Flintbox program.
window.Poly = (() => {
  const P = { ctx: 32768, vision: false, open: null, pick: {}, where: null, by: "best", lo: "", hi: "", q: "", found: null, file: "", top: 0, more: null };
  const FIT = {
    gpu: ["ok", "GPU", "The graphics card holds the whole model"],
    mix: ["warn", "GPU+RAM", "Larger than the graphics card: the most used parts are on it, the rest is in RAM"],
    tight: ["warn", "tight", "Little graphics memory is left for this model: it may not start, or only with other programs closed"],
    disk: ["err", "little RAM", "More than the free RAM can hold: parts are read from the disk again and again, so it is slow"],
    vram: ["err", "too large", "It takes more graphics memory than this card has: it will most likely not start"],
  };
  const speed = s => s.tps ? `~${s.tps} tokens/s` : "–";
  // the size shown for a model: the one the user chose, else one the filter names, else the suggested one, which is the first
  const chosen = (f, pick) => f.sizes.find(s => s.ref === pick) || f.sizes.find(s => f.want && s.model.toLowerCase().includes(f.want)) || f.sizes[0];
  // what the server needs to install a size: one of PolyStrata's own, or a file of a Hugging Face repository
  const wanted = (f, s) => s.repo ? { repo: s.repo, name: s.name } : { family: f.family, model: s.model };

  // the answer of /api/polystrata/compatible as models like those of PolyStrata's own list
  function expand(d) {
    return d.repos.map(([id, downloads, family, first, files]) => {
      const fam = d.families[family], [by, title] = id.split("/");
      const sizes = files.map(([name, quant]) => ({ ...fam.sizes[quant], ref: `hf:${id}:${name}`, repo: id, name, about: "" }));
      const i = sizes.findIndex(s => s.model === first);
      if (i > 0) sizes.unshift(...sizes.splice(i, 1));
      return { family: id, title, by, like: fam.title, downloads, url: "https://huggingface.co/" + id, license: "", vision: fam.vision, vision_gb: fam.vision_gb, sizes };
    });
  }
  // Which models the list has does not depend on the order; the order decides which of a model's sizes is shown first: the
  // most exact one that writes comfortably fast, or its fastest one. lo, hi: only sizes of so many GB (0: no limit).
  const RANK = { gpu: 0, mix: 0, tight: 1, disk: 2, vram: 3 }, COMFORTABLE = 40;
  // with 1 bit per weight little is left of what a model knows: never suggested when there is another size
  const oneBit = s => /(^|[-_.])(I?Q1|TQ[12])(_|$)/i.test(s.model);
  const place = s => RANK[s.fit] * 2 + (oneBit(s) ? 1 : 0);
  function first(sizes, by, usual) {
    // of two equally fast sizes the bigger one, which is more exact
    const quick = sizes.reduce((a, s) => (place(s) - place(a) || a.tps - s.tps || a.download_gb - s.download_gb) < 0 ? s : a);
    if (by === "speed") return quick;
    if (usual && !oneBit(usual)) return usual;
    const good = sizes.filter(s => place(s) === 0 && s.tps >= COMFORTABLE && !(s.held < 10));
    return good.length ? good.reduce((a, s) => s.download_gb > a.download_gb ? s : a) : quick;
  }
  function sized(list, by, lo = 0, hi = 0) {
    const out = [];
    for (const f of list) {
      const sizes = lo || hi ? f.sizes.filter(s => s.download_gb >= lo && (!hi || s.download_gb <= hi)) : f.sizes;
      if (!sizes.length) continue;
      const top = first(sizes, by, sizes.includes(f.sizes[0]) && f.sizes[0]);
      out.push({ ...f, sizes: [top, ...sizes.filter(s => s !== top)] });
    }
    return out;
  }
  // by the size that is shown (a filter such as "q4_k_m" names it); what does not run well on this computer is last
  function sorted(list, by) {
    const key = {
      best: (f, s, i) => [place(s), f.like ? 1 : 0, f.like ? -f.downloads : i],
      speed: (f, s, i) => [place(s), -s.tps, f.like ? 1 : 0, f.like ? -f.downloads : i],
      downloads: (f, s, i) => [place(s), -(f.downloads || 0), i],
    }[by];
    return list.map((f, i) => [key(f, chosen(f), i), f]).sort(([a], [b]) => { for (let k = 0; k < a.length; k++) if (a[k] !== b[k]) return a[k] - b[k]; return 0; }).map(x => x[1]);
  }
  // what the filter leaves: every word is in the model's name, or names one of its sizes, which is then the one shown
  function filtered(list, q) {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean), out = [];
    for (const f of list) {
      const hay = `${f.title} ${f.by} ${f.like || ""} ${f.family}`.toLowerCase(); let want = "";
      const all = words.every(w => hay.includes(w) || f.sizes.some(s => s.model.toLowerCase().includes(w)) && (want = w));
      f.want = all ? want : "";
      if (all) out.push(f);
    }
    return out;
  }

  async function use(btn, config, after) {
    btn.disabled = true;
    try {
      const m = await api("/api/polystrata/models", { method: "POST", body: { config } });
      await chooseModel(`flintbox-engine-${m.id}`, m.alias);
      if (after) after(`flintbox-engine-${m.id}`); else showView("chat");
    } catch (e) { btn.disabled = false; toast(e.message, 7000); }
  }

  // the panels on screen (the Models page and the connection window can both have one): box -> {after, open, busy, n}
  const panels = new Map();
  const running = ts => ts.filter(t => t.kind === "polystrata" && t.status === "running").map(t => t.id).sort().join();
  // called with every new list of tasks: draws the panels again that show another state, e.g. "installing…" after it ended
  function refresh(ts) {
    const now = running(ts);
    for (const [box, p] of panels) {
      if (!box.isConnected) panels.delete(box);
      else if (p.busy !== now) { p.busy = now; draw(box, p.after, p.open); }
      else progress(box, ts);
    }
  }
  // the Models page has its own list of downloads; elsewhere the panel shows them
  function progress(box, ts) {
    const at = box.querySelector("#pyDl"); if (!at) return;
    const now = $("#hDl")?.offsetParent && !box.closest(".modal") ? [] : ts.filter(t => t.kind === "polystrata" && t.status === "running");
    at.innerHTML = "";
    for (const t of now) {
      const pct = t.total ? Math.min(100, t.done / t.total * 100) : 0, gb = x => (x / 1e9).toFixed(2);
      const r = el("div", "dlrow", `<div class="row"><span class="dot running"></span><span class="grow">${esc(t.title)}</span><span class="faint">${t.total ? `${t.detail ? esc(t.detail) + " · " : ""}${gb(t.done)} / ${gb(t.total)} GB · ${pct.toFixed(0)}%` : esc(t.detail)}</span></div>${t.note ? `<div class="faint">${esc(t.note)}</div>` : ""}<div class="bar"><i style="width:${pct}%"></i></div>`);
      const s = el("button", "btn sm ghost", "Cancel"); s.onclick = async () => { s.disabled = true; await api(`/api/tasks/${t.id}/stop`, { method: "POST" }).catch(() => {}); window.Hub?.watch(); };
      r.querySelector(".row").append(s); at.append(r);
    }
  }

  // box: where to draw; after(providerId): called when a model was chosen (the connection window closes itself with it)
  async function draw(box, after, open) {
    const panel = { ...panels.get(box), after, open }, n = panel.n = (panel.n || 0) + 1;
    panels.set(box, panel);
    const late = () => !box.isConnected || panels.get(box)?.n !== n;  // closed, or drawn again meanwhile
    let d, ts;
    try {  // the tasks first: a task that ends in between is then only shown as running, and refresh() corrects that
      ts = await api("/api/tasks?kind=polystrata"); d = await api(`/api/polystrata?ctx=${P.ctx}`);
    } catch (e) { if (!late()) box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (late()) return;
    panels.get(box).busy = running(ts);
    const at = box.contains(document.activeElement) && document.activeElement.id, caret = at && document.activeElement.selectionStart;
    const busy = Object.fromEntries(ts.filter(t => t.status === "running").map(t => [t.ref, t]));
    const g = d.machine.gpu;
    if (P.more?.ctx !== P.ctx) P.more = null;
    const own = new Set(d.catalog.map(f => d.ready[chosen(f, P.pick[f.family]).ref]));  // these have their button in the list
    const known = Object.fromEntries([...d.models, ...d.external.flatMap(x => x.models)].map(m => [m.config, m]));
    const other = d.models.filter(m => !own.has(m.config));
    if (P.open == null) P.open = !d.machine.problem && localStorage.getItem("polyOpen") !== "0";  // closed by the user: stays closed
    const install = async (body, btn) => {
      btn.disabled = true;
      try {
        await api("/api/polystrata/install", { method: "POST", body: { ...body, where: box.querySelector("#pyWhere")?.value.trim() || "" } });
        toast(body.adopt || body.gguf ? "Setting it up with the newest engine" : body.family || body.repo ? "Downloading – it will appear in the model picker" : "Installing PolyStrata", 4000);
        await window.Hub?.watch(); await draw(box, after, open);
      } catch (e) { btn.disabled = false; toast(e.message, 8000); }
    };

    box.innerHTML = `<details class="card poly" ${P.open || open ? "open" : ""}><summary><b>${icon("activity", 15)} PolyStrata</b><span class="faint">the fastest way to run large mixture-of-experts models, also when they are bigger than the graphics card</span>
        <span class="badge ${d.update ? "warn" : d.installed ? "ok" : ""}">${busy.program ? "installing…" : d.update ? "update available" : d.installed ? esc(d.version) : "not installed"}</span></summary>
      ${d.machine.problem ? `<div class="note">${esc(d.machine.problem)}</div>` : `<div id="pyMain"></div>`}<div id="pyHave"></div></details>`;
    box.querySelector("details").ontoggle = e => {
      if (open || e.target.open === P.open) return;  // set by draw(), not by the user
      P.open = e.target.open; localStorage.setItem("polyOpen", P.open ? "1" : "0");
    };

    const have = box.querySelector("#pyHave");
    const line = (m, info, ...more) => {
      const r = el("div", "pyrow own", `<div class="grow"><b>${esc(m.name)}</b><div class="faint">${info}</div></div>`);
      const b = el("button", "btn sm pri", "Use now"); b.onclick = () => use(b, m.config, after); r.append(...more, b);
      return r;
    };
    for (const x of d.external) if (x.models.length) {
      have.append(el("label", "lbl", `Your own PolyStrata${x.version ? " " + esc(x.version) : ""}`));
      for (const m of x.models) {
        const up = el("button", "btn sm", `Use with ${esc(d.newest)}`), t = busy["own/" + m.config.split(/[\\/]/).pop().replace(/\.json$/, "")];
        up.title = "Sets the same model files up with the newest PolyStrata in Flintbox. Nothing is downloaded twice, and your own installation stays as it is.";
        if (t) up.textContent = "Setting up…";
        up.disabled = !!t || !!d.machine.problem; up.onclick = () => install({ adopt: m.config }, up);
        const done = m.adopted && !t;
        have.append(line(m, `<span class="mono">${esc(x.dir)}</span> · Flintbox changes nothing there${done ? `<br>Also set up with Flintbox's PolyStrata ${esc(d.version)}` : ""}`, ...(done || x.version === d.newest ? [] : [up])));
      }
    }
    const trash = (m, name, size) => {
      const x = el("button", "ibtn", icon("trash", 15)); x.title = m.files ? "Delete this model from the disk" : "Remove this model; its file stays where it is";
      x.onclick = async () => {
        if (!confirm(m.files ? `Delete ${name} and its files${size}? This cannot be undone.` : `Remove ${name} from PolyStrata? Its file stays where it is.`)) return;
        try { await api("/api/polystrata/delete", { method: "POST", body: { config: m.config } }); S.cfg = await api("/api/config"); renderModels(); } catch (e) { toast(e.message, 7000); }
        draw(box, after, open);
      };
      return x;
    };
    if (other.length) have.append(el("label", "lbl", "Other models in Flintbox's PolyStrata"), ...other.map(m => line(m, `context ${m.ctx.toLocaleString()}`, trash(m, m.name, ""))));
    if (panels.get(box).busy) window.Hub?.watch();  // also follows what another window started
    if (d.machine.problem) return;

    const main = box.querySelector("#pyMain");
    main.innerHTML = `${d.installed ? (d.update ? `<div class="quick"><button class="btn pri" id="pyGet" ${busy.program ? "disabled" : ""}>${icon("download", 14)} Update to ${esc(d.newest)}</button><div class="faint">Your models are kept and not downloaded again. The next model you download updates PolyStrata too.</div></div>` : "") : `<div class="quick"><button class="btn pri" id="pyGet" ${busy.program ? "disabled" : ""}>${icon("download", 14)} Install PolyStrata</button>
        <div class="faint">Downloads the newest PolyStrata, ${esc(d.newest)} (open source, MIT license) from GitHub and sets it up in its own folder. Choosing a model below does this too.</div>
        <div class="field" style="margin:10px 0 0"><label>Folder for PolyStrata and its models (${d.program_gb} GB, plus 10–60 GB for each model)</label><input class="inp mono" id="pyWhere" value="${esc(P.where ?? d.home)}"></div></div>`}
      <div id="pyDl"></div>
      <div class="row pyopt"><b class="grow" id="pyCount"></b>
        <select class="inp" id="pyBy" aria-label="Order">${[["best", "Best models first"], ["speed", "Fastest first"], ["downloads", "Most downloaded first"]].map(([k, l]) => `<option value="${k}" ${P.by === k ? "selected" : ""}>${l}</option>`).join("")}</select>
        <span class="fgrp"><span class="faint">Context</span><select class="inp" id="pyCtx">${d.contexts.map(c => `<option value="${c}" ${c === P.ctx ? "selected" : ""}>${c / 1024}K tokens${c === 32768 ? " (recommended)" : ""}</option>`).join("")}</select></span>
        <span class="fgrp"><span class="faint">Size</span><input class="inp sm" type="number" min="0" id="pyLo" value="${esc(P.lo)}" placeholder="min" aria-label="Smallest download in GB"><span class="faint">–</span><input class="inp sm" type="number" min="0" id="pyHi" value="${esc(P.hi)}" placeholder="max" aria-label="Largest download in GB"><span class="faint">GB</span></span>
        <label class="row" style="gap:6px"><input type="checkbox" id="pyVis" ${P.vision ? "checked" : ""}> Read images</label></div>
      <div class="row pyfind" style="margin-top:10px"><input class="inp grow" id="pyQ" value="${esc(P.q)}" aria-label="Filter the models" placeholder="Filter by name or size, for example: qwen4 abliterated q4_k_m"><button class="btn" id="pyGo" title="Asks Hugging Face, also for models that are not in the list, and says why PolyStrata cannot run the others">${icon("search", 14)} Search Hugging Face</button></div>
      <div class="faint" id="pyHow"></div>
      <div id="pyFound"></div>
      <div id="pyList" tabindex="0" role="region" aria-label="Models for PolyStrata"></div>
      <div class="row" style="margin-top:8px"><span class="faint grow">Estimated writing speed on ${esc(g.name)} (${g.vram_gb} GB) with ${Math.round(d.machine.ram_gb)} GB of RAM${d.machine.ram_mts ? ` at ${d.machine.ram_mts} MT/s` : ""}, carried over from PolyStrata's own measurements. Yours can differ.${g.vram_gb < 7.5 ? " PolyStrata recommends 8 GB of graphics memory or more; close programs that use the card." : ""}</span></div>
      <label class="lbl" for="pyFile">A GGUF file on this computer</label>
      <div class="row pyfind"><input class="inp mono grow" id="pyFile" value="${esc(P.file)}" placeholder="Full path of the .gguf file (of several parts, any one)"><button class="btn" id="pyPick">Browse…</button><button class="btn" id="pyOwn">Use this file</button></div>
      <div class="faint">It is used where it is, not copied.</div>`;
    // one model with its sizes, in the list or among the search results
    const row = f => {
      const r = el("div", "pyrow");
      const paint = () => {
        const s = chosen(f, P.pick[f.family]), [c, label, why] = FIT[s.fit], conf = d.ready[s.ref], t = busy[s.ref];
        const see = P.vision && f.vision, gb = Math.round(s.download_gb + (see ? f.vision_gb : 0));
        r.innerHTML = `<div class="grow"><b>${esc(f.title)}</b> <a class="faint" href="${esc(f.url)}" target="_blank" rel="noopener" title="Hugging Face page">${icon("external", 12)}</a>
            <div class="faint">${f.like ? `by ${esc(f.by)} · built like ${esc(f.like)}${f.downloads ? ` · ${f.downloads.toLocaleString("en-US")} downloads` : ""}` : esc(s.about) + (f.vision ? " · can read images" : "")}</div>${f.license ? `<div class="faint">${esc(f.license)}</div>` : ""}</div>
          <div class="pyspd"><b>${speed(s)}</b><span class="badge ${c}" title="${why}">${label}</span></div>
          <select class="inp" aria-label="Size">${f.sizes.map(x => `<option value="${esc(x.ref)}" ${x === s ? "selected" : ""}>${esc(x.model)} · ${x.download_gb} GB · ${x.tps ? `~${x.tps} tok/s` : FIT[x.fit][1]}</option>`).join("")}</select>`;
        r.querySelector("select").onchange = e => { P.pick[f.family] = e.target.value; paint(); };
        const b = el("button", "btn sm pri", conf ? "Use now" : t ? "Downloading…" : `${icon("download", 14)} Download · ${gb} GB`);
        b.disabled = !conf && !!t;
        b.title = conf ? "Choose this model and start it" : `${why}. Needs about ${s.ram_gb} GB of RAM.`;
        b.onclick = () => conf ? use(b, conf, after) : (!["disk", "vram"].includes(s.fit) || confirm(`${f.title} ${s.model}: ${why}. Download it anyway?`)) && install({ ...wanted(f, s), ctx: P.ctx, vision: P.vision }, b);
        const acts = el("div", "pyact"); acts.append(b);
        if (conf) acts.append(trash(known[conf] || { config: conf, files: true }, known[conf]?.name || f.title + " " + s.model, ` (about ${gb} GB)`));
        r.append(acts);
      };
      paint();
      return r;
    };
    // the list: PolyStrata's own models and every one on Hugging Face built like them; rows are made as they come into view
    const list = main.querySelector("#pyList"), count = main.querySelector("#pyCount");
    let rows = [], made = 0;
    const fill = () => { while (made < rows.length && list.scrollHeight < list.scrollTop + list.clientHeight + 600) { list.append(...rows.slice(made, made + 25).map(row)); made += 25; } };
    const drawList = (top = 0) => {
      const own = d.catalog.map(f => ({ ...f, downloads: P.more?.downloads?.[f.url.split("huggingface.co/")[1]] || 0 }));
      const all = [...own, ...(P.more?.list || [])];
      rows = sorted(filtered(sized(all, P.by, +P.lo || 0, +P.hi || 0), P.q), P.by); made = 0; list.innerHTML = "";
      main.querySelector("#pyHow").textContent = rows.some(f => f.want) ? { best: "The size your filter names, the strongest models first.", speed: "The size your filter names, the fastest first.", downloads: "The size your filter names, the most used models first." }[P.by] : { best: "Each model in its most exact size that still writes comfortably fast here, the strongest first.", speed: "Each model in its fastest size, which is usually a less exact one. 1-bit sizes come last.", downloads: "The most used on Hugging Face first." }[P.by];
      count.textContent = `${rows.length < all.length ? `${rows.length.toLocaleString("en-US")} of ` : ""}${all.length.toLocaleString("en-US")} compatible models`;
      if (!rows.length) list.append(el("div", "faint pynone", P.lo || P.hi ? "No model in the list fits the filter and this size." : "No model in the list has all these words. <b>Search Hugging Face</b> looks further."));
      fill();
      while (made < rows.length && list.scrollHeight < top + list.clientHeight) { const n = made; list.append(...rows.slice(made, made + 25).map(row)); made += 25; if (made === n) break; }
      list.scrollTop = top;
      if (!P.more) list.append(el("div", "faint pynone", "Loading the models from Hugging Face…"));
      else if (P.more.error) list.append(el("div", "faint pynone", `The other models could not be loaded: ${esc(P.more.error)}`));
    };
    list.onscroll = () => { P.top = list.scrollTop; fill(); };
    drawList(P.top);
    if (!P.more) {
      const ctx = P.ctx;
      api(`/api/polystrata/compatible?ctx=${ctx}`).then(x => ({ list: expand(x), downloads: x.downloads }), e => ({ list: [], error: e.message })).then(x => {
        if (P.ctx !== ctx) return;
        P.more = { ...x, ctx };
        if (list.isConnected) drawList(list.scrollTop);
      });
    }

    // more models: search Hugging Face, or a file on this computer
    const out = main.querySelector("#pyFound"), go = main.querySelector("#pyGo"), q = main.querySelector("#pyQ");
    const show = () => {
      const x = P.found; out.innerHTML = "";
      if (!x) return;
      const hits = sized(x.found, P.by, +P.lo || 0, +P.hi || 0);
      if (x.found.length && !hits.length) out.append(el("div", "faint", "What was found is outside the chosen size."));
      else if (!x.found.length) out.append(el("div", "faint", `Nothing found that PolyStrata can run. It runs ${esc(x.runs)}.`));
      else out.append(el("div", "faint", "Their structure fits PolyStrata, but PolyStrata has not tested these files. Flintbox compares each download with the checksum on Hugging Face."), ...hits.map(row));
      if (x.other.length) out.append(el("details", "faint pyoth", `<summary>${x.other.length} found that PolyStrata cannot run</summary>${x.other.map(o => `<div><span class="mono">${esc(o.id)}</span>: ${esc(o.why)}</div>`).join("")}`));
    };
    const search = async () => {
      P.q = q.value.trim();
      if (!P.q) { P.found = null; return show(); }
      go.disabled = true; out.innerHTML = `<div class="faint">Searching, and checking what PolyStrata can run…</div>`;
      try { P.found = await api(`/api/polystrata/search?ctx=${P.ctx}&q=${encodeURIComponent(P.q)}`); if (out.isConnected) show(); else if (box.isConnected) draw(box, after, open); }
      catch (e) { P.found = null; if (!out.isConnected) toast(e.message, 7000); out.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
      go.disabled = false;
    };
    show();
    go.onclick = search; q.onkeydown = e => { if (e.key === "Enter") search(); };
    let typing; q.oninput = () => { P.q = q.value; P.top = 0; clearTimeout(typing); typing = setTimeout(() => drawList(), 120); };
    const file = main.querySelector("#pyFile");
    file.oninput = () => { P.file = file.value; };
    main.querySelector("#pyPick").onclick = async () => {
      try { const r = await api("/api/pick-files", { method: "POST", body: {} }); if (r.paths?.[0]) P.file = file.value = r.paths[0]; } catch (e) { toast(e.message, 7000); }
    };
    main.querySelector("#pyOwn").onclick = e => file.value.trim() ? install({ gguf: file.value.trim(), ctx: P.ctx, vision: P.vision }, e.currentTarget) : file.focus();
    main.querySelector("#pyGet")?.addEventListener("click", e => install({}, e.currentTarget));
    main.querySelector("#pyWhere")?.addEventListener("input", e => { P.where = e.target.value; });
    main.querySelector("#pyCtx").onchange = e => { P.ctx = +e.target.value; draw(box, after, open).then(() => P.found && box.querySelector("#pyGo")?.click()); };
    main.querySelector("#pyBy").onchange = e => { P.by = e.target.value; P.top = 0; drawList(); if (P.found) show(); };
    for (const [id, k] of [["#pyLo", "lo"], ["#pyHi", "hi"]]) main.querySelector(id).oninput = e => { P[k] = e.target.value; P.top = 0; clearTimeout(typing); typing = setTimeout(() => { drawList(); if (P.found) show(); }, 250); };
    main.querySelector("#pyVis").onchange = e => { P.vision = e.target.checked; draw(box, after, open); };
    progress(box, ts);
    const field = at && box.querySelector("#" + at);  // drawn again while the user was typing
    if (field) { field.focus({ preventScroll: true }); if (caret != null) { try { field.setSelectionRange(caret, caret); } catch { /* a number field has none */ } } }
  }

  return { draw, refresh, expand, sized, sorted, filtered, chosen, wanted, speed };
})();
