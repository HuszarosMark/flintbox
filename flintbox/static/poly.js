// PolyStrata: install it, get its models (the fastest on this computer first) and use them. Shown on the Models page and in
// the New model connection window.
window.Poly = (() => {
  const P = { ctx: 32768, vision: false, all: false, open: null, pick: {}, where: null, by: "best" };
  const FIT = {
    gpu: ["ok", "GPU", "The graphics card holds the whole model"],
    mix: ["warn", "GPU+RAM", "Larger than the graphics card: the most used parts are on it, the rest is in RAM"],
    tight: ["warn", "tight", "Little graphics memory is left for this model: it may not start, or only with other programs closed"],
    disk: ["err", "little RAM", "More than the free RAM can hold: parts are read from the disk again and again, so it is slow"],
    vram: ["err", "too large", "It takes more graphics memory than this card has: it will most likely not start"],
  };
  const speed = s => s.tps ? `~${s.tps} tokens/s` : "–";
  // the size shown for a family: the one the user chose, else the first (the server sorts them, best first)
  const chosen = (f, pick) => f.sizes.find(s => s.model === pick) || f.sizes[0];
  // the short list: what runs well here; when nothing does, the first few anyway
  function shortList(catalog, n = 5) {
    const good = catalog.filter(f => ["gpu", "mix"].includes(f.sizes[0].fit));
    return (good.length ? good : catalog).slice(0, n);
  }

  async function use(btn, config, after) {
    btn.disabled = true;
    try {
      const m = await api("/api/polystrata/models", { method: "POST", body: { config } });
      await chooseModel(`flintbox-engine-${m.id}`, m.alias);
      if (after) after(`flintbox-engine-${m.id}`); else showView("chat");
    } catch (e) { btn.disabled = false; toast(e.message, 7000); }
  }

  // box: where to draw; after(providerId): called when a model was chosen (the connection window closes itself with it)
  async function draw(box, after, open) {
    let d, ts;
    try { [d, ts] = await Promise.all([api(`/api/polystrata?ctx=${P.ctx}&by=${P.by}`), api("/api/tasks?kind=polystrata")]); }
    catch (e) { box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (!box.isConnected) return;
    const busy = Object.fromEntries(ts.filter(t => t.status === "running").map(t => [t.ref, t]));
    const g = d.machine.gpu, own = new Set(Object.values(d.ready));
    const known = Object.fromEntries([...d.models, ...d.external.flatMap(x => x.models)].map(m => [m.config, m]));
    const other = d.models.filter(m => !own.has(m.config));
    if (P.open == null) P.open = !d.machine.problem && localStorage.getItem("polyOpen") !== "0";  // closed by the user: stays closed
    const install = async (body, btn) => {
      btn.disabled = true;
      try {
        await api("/api/polystrata/install", { method: "POST", body: { ...body, where: box.querySelector("#pyWhere")?.value.trim() || "" } });
        toast(body.adopt ? "Setting it up with the newest engine" : body.family ? "Downloading – it will appear in the model picker" : "Installing PolyStrata", 4000);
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
      const r = el("div", "pyrow", `<div class="grow"><b>${esc(m.name)}</b><div class="faint">${info}</div></div>`);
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
        have.append(line(m, `<span class="mono">${esc(x.dir)}</span> · Flintbox changes nothing there`, ...(x.version === d.newest ? [] : [up])));
      }
    }
    if (other.length) have.append(el("label", "lbl", "Other models in Flintbox's PolyStrata"), ...other.map(m => line(m, `context ${m.ctx.toLocaleString()}`)));
    if (d.machine.problem) return;

    const main = box.querySelector("#pyMain");
    main.innerHTML = `${d.installed ? (d.update ? `<div class="quick"><button class="btn pri" id="pyGet" ${busy.program ? "disabled" : ""}>${icon("download", 14)} Update to ${esc(d.newest)}</button><div class="faint">Your models are kept and not downloaded again. The next model you download updates PolyStrata too.</div></div>` : "") : `<div class="quick"><button class="btn pri" id="pyGet" ${busy.program ? "disabled" : ""}>${icon("download", 14)} Install PolyStrata</button>
        <div class="faint">Downloads the newest PolyStrata, ${esc(d.newest)} (open source, MIT license) from GitHub and sets it up in its own folder. Choosing a model below does this too.</div>
        <div class="field" style="margin:10px 0 0"><label>Folder for PolyStrata and its models (${d.program_gb} GB, plus 10–60 GB for each model)</label><input class="inp mono" id="pyWhere" value="${esc(P.where ?? d.home)}"></div></div>`}
      <div class="row pyopt"><b class="grow">${P.all ? "All models" : "For this computer"}</b>
        <select class="inp" id="pyBy" aria-label="Order"><option value="best">Best models first</option><option value="speed" ${P.by === "speed" ? "selected" : ""}>Fastest first</option></select>
        <span class="fgrp"><span class="faint">Context</span><select class="inp" id="pyCtx">${d.contexts.map(c => `<option value="${c}" ${c === P.ctx ? "selected" : ""}>${c / 1024}K tokens${c === 32768 ? " (recommended)" : ""}</option>`).join("")}</select></span>
        <label class="row" style="gap:6px"><input type="checkbox" id="pyVis" ${P.vision ? "checked" : ""}> Read images</label></div>
      <div id="pyList"></div>
      <div class="row" style="margin-top:8px"><span class="faint grow">Estimated writing speed on ${esc(g.name)} (${g.vram_gb} GB) with ${Math.round(d.machine.ram_gb)} GB of RAM${d.machine.ram_mts ? ` at ${d.machine.ram_mts} MT/s` : ""}, carried over from PolyStrata's own measurements. Yours can differ.${g.vram_gb < 7.5 ? " PolyStrata recommends 8 GB of graphics memory or more; close programs that use the card." : ""}</span>
        <button class="btn sm" id="pyAll">${P.all ? "Show fewer" : `Show all ${d.catalog.length} models`}</button></div>`;
    const list = main.querySelector("#pyList");
    for (const f of P.all ? d.catalog : shortList(d.catalog)) {
      const r = el("div", "pyrow"); list.append(r);
      const paint = () => {
        const s = chosen(f, P.pick[f.family]), [c, label, why] = FIT[s.fit], ref = `${f.family}/${s.model}`, conf = d.ready[ref], t = busy[ref];
        const see = P.vision && f.vision, gb = Math.round(s.download_gb + (see ? f.vision_gb : 0));
        r.innerHTML = `<div class="grow"><b>${esc(f.title)}</b> <a class="faint" href="${esc(f.url)}" target="_blank" rel="noopener" title="Hugging Face page">${icon("external", 12)}</a>
            <div class="faint">${esc(s.about)}${f.vision ? " · can read images" : ""}</div>${f.license ? `<div class="faint">${esc(f.license)}</div>` : ""}</div>
          <div class="pyspd"><b>${speed(s)}</b><span class="badge ${c}" title="${why}">${label}</span></div>
          <select class="inp" aria-label="Size">${f.sizes.map(x => `<option value="${esc(x.model)}" ${x === s ? "selected" : ""}>${esc(x.model)} · ${x.download_gb} GB · ${x.tps ? `~${x.tps} tok/s` : FIT[x.fit][1]}</option>`).join("")}</select>`;
        r.querySelector("select").onchange = e => { P.pick[f.family] = e.target.value; paint(); };
        const b = el("button", "btn sm pri", conf ? "Use now" : t ? "Downloading…" : `${icon("download", 14)} Download · ${gb} GB`);
        b.disabled = !conf && !!t;
        b.title = conf ? "Choose this model and start it" : `${why}. Needs about ${s.ram_gb} GB of RAM.`;
        b.onclick = () => conf ? use(b, conf, after) : (!["disk", "vram"].includes(s.fit) || confirm(`${f.title} ${s.model}: ${why}. Download it anyway?`)) && install({ family: f.family, model: s.model, ctx: P.ctx, vision: P.vision }, b);
        const acts = el("div", "pyact"); acts.append(b);
        if (conf) {
          const x = el("button", "ibtn", icon("trash", 15)); x.title = "Delete this model from the disk";
          x.onclick = async () => {
            if (!confirm(`Delete ${known[conf]?.name || f.title + " " + s.model} and its files (about ${gb} GB)? This cannot be undone.`)) return;
            try { await api("/api/polystrata/delete", { method: "POST", body: { config: conf } }); S.cfg = await api("/api/config"); renderModels(); } catch (e) { toast(e.message, 7000); }
            draw(box, after, open);
          };
          acts.append(x);
        }
        r.append(acts);
      };
      paint();
    }
    main.querySelector("#pyGet")?.addEventListener("click", e => install({}, e.currentTarget));
    main.querySelector("#pyWhere")?.addEventListener("input", e => { P.where = e.target.value; });
    main.querySelector("#pyCtx").onchange = e => { P.ctx = +e.target.value; draw(box, after, open); };
    main.querySelector("#pyBy").onchange = e => { P.by = e.target.value; P.pick = {}; draw(box, after, open); };
    main.querySelector("#pyVis").onchange = e => { P.vision = e.target.checked; draw(box, after, open); };
    main.querySelector("#pyAll").onclick = () => { P.all = !P.all; draw(box, after, open); };
  }

  return { draw, shortList, chosen, speed };
})();
