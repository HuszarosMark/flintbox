// Model connections: Goose-style "custom provider" wizard + the Settings › Models list.
window.Conn = (() => {
  const PRESETS = [
    { kind: "ollama", name: "Ollama", url: "http://127.0.0.1:11434/v1", local: true, hint: "Local models, easy downloads" },
    { kind: "lmstudio", name: "LM Studio", url: "http://127.0.0.1:1234/v1", local: true, hint: "Developer tab › Start server" },
    { kind: "llamacpp", name: "llama.cpp server", url: "http://127.0.0.1:8080/v1", local: true, hint: "llama-server -m model.gguf" },
    { kind: "vllm", name: "vLLM", url: "http://127.0.0.1:8000/v1", local: true, hint: "vllm serve <model>" },
    { kind: "jan", name: "Jan", url: "http://127.0.0.1:1337/v1", local: true, hint: "Local API Server" },
    { kind: "koboldcpp", name: "KoboldCpp", url: "http://127.0.0.1:5001/v1", local: true, hint: "OpenAI-compatible API" },
    { kind: "flintbox", name: "Flintbox on another computer", url: "", key: "from there", hint: "Address and key: Settings › Network sharing there" },
    { kind: "openrouter", name: "OpenRouter", url: "https://openrouter.ai/api/v1", key: true, hint: "Hundreds of models with one key" },
    { kind: "openai", name: "OpenAI", url: "https://api.openai.com/v1", key: true },
    { kind: "anthropic", name: "Anthropic", url: "https://api.anthropic.com/v1", key: true, hint: "OpenAI-compatible endpoint" },
    { kind: "gemini", name: "Google Gemini", url: "https://generativelanguage.googleapis.com/v1beta/openai", key: true },
    { kind: "groq", name: "Groq", url: "https://api.groq.com/openai/v1", key: true },
    { kind: "mistral", name: "Mistral", url: "https://api.mistral.ai/v1", key: true },
    { kind: "deepseek", name: "DeepSeek", url: "https://api.deepseek.com/v1", key: true },
    { kind: "together", name: "Together AI", url: "https://api.together.xyz/v1", key: true },
    { kind: "custom", name: "Custom", url: "", key: "optional", hint: "Any OpenAI-compatible endpoint" },
  ];
  const preset = k => PRESETS.find(p => p.kind === k) || PRESETS[PRESETS.length - 1];
  const guessKind = url => (PRESETS.find(p => p.url && url && url.replace(/\/$/, "").startsWith(p.url.replace(/\/v1.*$/, ""))) || preset("custom")).kind;
  const slug = s => (s || "connection").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 24) || "connection";

  // ---------------- wizard ----------------
  function open(existing, after) {
    const { body, close } = modal(`<div id="cwz"></div>`, null, true);
    const done = async (pid) => { close(); S.cfg = await api("/api/config"); renderModels(); after?.(pid); };
    if (existing) return form(body, { ...existing, kind: existing.kind || guessKind(existing.base_url) }, done);
    pick(body, done);
  }

  async function pick(body, done) {
    const c = body.querySelector("#cwz");
    c.innerHTML = `<h2>New model connection</h2><p class="lead">Choose where the model runs. Flintbox also finds local servers by itself.</p>
      <button class="tile own" id="cwOwn"><b>${icon("cube", 15)} Flintbox engine</b><span>Built in: downloads and runs GGUF models itself, no other program or address needed</span></button>
      <button class="tile own" id="cwPoly" style="margin-top:8px"><b>${icon("activity", 15)} PolyStrata</b><span>The fastest engine for large mixture-of-experts models, also beyond the graphics memory: installs it and its models</span></button>
      <label class="lbl" style="margin-top:16px">Local servers found</label><div class="list" id="cwFound"><div class="li"><span class="muted">Scanning this machine…</span></div></div>
      <label class="lbl" style="margin-top:16px">Type</label><div class="tiles" id="cwTiles"></div>`;
    c.querySelector("#cwOwn").onclick = () => ownEngine(body, done);
    c.querySelector("#cwPoly").addEventListener("click", () => { c.innerHTML = "<div></div>"; Poly.draw(c.firstElementChild, done, true); });
    const tiles = c.querySelector("#cwTiles");
    for (const p of PRESETS) {
      const t = el("button", "tile", `<b>${esc(p.name)}</b><span>${esc(p.hint || (p.local ? "local" : "cloud · API key"))}</span>`);
      t.onclick = () => form(body, { kind: p.kind, name: p.kind === "custom" ? "" : p.name, base_url: p.url, api_key: "", models: [], context_length: 0 }, done);
      tiles.append(t);
    }
    const found = await api("/api/connect/detect").catch(() => []);
    const box = c.querySelector("#cwFound"); if (!box) return;
    box.innerHTML = "";
    const known = new Set(S.cfg.providers.map(p => p.base_url.replace(/\/$/, "")));
    if (!found.length) box.append(el("div", "li", '<span class="muted">No running local server found (Ollama, LM Studio, llama.cpp, vLLM, Jan…). Start one, or choose a type below.</span>'));
    for (const f of found) {
      const have = known.has(f.base_url.replace(/\/$/, ""));
      const li = el("div", "li", `<span class="dot connected" style="margin-top:7px"></span><div class="grow"><div class="nm">${esc(f.name)}</div><div class="faint mono">${esc(f.base_url)} · ${f.models.length} model${f.models.length === 1 ? "" : "s"}${f.models.length ? ": " + esc(f.models.slice(0, 3).join(", ")) + (f.models.length > 3 ? "…" : "") : ""}</div></div>`);
      const b = el("button", "btn sm" + (have ? "" : " pri"), have ? "Already added" : "Add");
      b.disabled = have;
      b.onclick = () => form(body, { kind: f.kind, name: f.name, base_url: f.base_url, api_key: "", models: f.models, context_length: 0 }, done, true);
      li.append(b); box.append(li);
    }
  }

  // the Flintbox engine: nothing to connect to – choose a model that is on this computer, or get one
  async function ownEngine(body, done) {
    const c = body.querySelector("#cwz");
    c.innerHTML = `<h2>Flintbox engine</h2><p class="lead">Runs GGUF models on this computer with llama.cpp and plans the memory for your graphics card. A model starts when you choose it and stops when it is idle.</p><span class="muted">Loading…</span>`;
    let d;
    try { d = await api("/api/engine"); } catch (e) { c.querySelector(".muted").outerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (!c.isConnected) return;
    const same = p => String(p || "").replace(/\\/g, "/").toLowerCase();
    const mine = (d.models || []).filter(m => m.listed !== false && m.kind !== "polystrata"), have = new Set(mine.map(m => same(m.gguf)));
    const files = (d.local_gguf || []).filter(f => !have.has(same(f.path)));
    c.querySelector(".muted").outerHTML = `${d.found?.server ? "" : '<div class="errbox">No llama-server found. Install Ollama (it ships one), or set a llama.cpp folder in Settings › Engine.</div>'}
      ${hasView("hub") ? `<div class="btns"><button class="btn pri" id="ceGet">${icon("download", 14)} Download a model</button><span class="faint">from Hugging Face, ready to use when it has arrived</span></div>` : ""}
      <label class="lbl" style="margin-top:14px">Models on this computer</label><div class="list" id="ceList"></div>
      <label class="lbl" style="margin-top:16px">A GGUF file somewhere else</label><div class="row" style="gap:6px"><input class="inp mono" id="cePath" placeholder="full path, e.g. D:\\models\\model.gguf"><button class="btn" id="ceAdd">Add and use</button></div>`;
    const list = c.querySelector("#ceList");
    const use = async (btn, gguf, m) => {
      btn.disabled = true;
      try {
        m = m || await api("/api/engine/models", { method: "POST", body: { gguf } });
        const pid = `flintbox-engine-${m.id}`;
        await chooseModel(pid, m.alias); done(pid);
      } catch (e) { btn.disabled = false; toast(e.message, 6000); }
    };
    const row = (name, info, label, fn) => {
      const li = el("div", "li", `<div class="grow" style="min-width:0"><div class="nm" style="overflow-wrap:anywhere">${esc(name)}</div><div class="faint">${info}</div></div>`);
      const b = el("button", "btn sm pri", label); b.onclick = () => fn(b); li.append(b); list.append(li);
    };
    for (const m of mine) row(m.name || m.alias, `${m.size_gb != null ? m.size_gb + " GB" : "missing file"} · context ${(m.ctx || 0).toLocaleString()}${m.running ? " · running" : ""}`, "Use", b => use(b, "", m));
    for (const f of files) row(f.path.split(/[\\/]/).pop(), `${f.size_gb} GB · downloaded, not added yet`, "Add and use", b => use(b, f.path));
    if (!mine.length && !files.length) list.append(el("div", "li", '<span class="muted">None yet.</span>'));
    c.querySelector("#ceGet")?.addEventListener("click", () => { $("#modalRoot").innerHTML = ""; showView("hub"); });
    c.querySelector("#ceAdd").onclick = e => { const p = c.querySelector("#cePath").value.trim(); if (p) use(e.target, p); else toast("Enter the path of a .gguf file"); };
  }

  function form(body, p, done, autoConnect) {
    const c = body.querySelector("#cwz");
    const pr = preset(p.kind), isNew = !p.id;
    let models = [...(p.models || [])], chosen = new Set(p.models || []), def = p.models?.[0] || "";
    c.innerHTML = `<h2>${isNew ? "Set up the connection" : "Edit the connection"}</h2><p class="lead">${pr.kind === "flintbox" ? "Copy the address and the API key from the other computer: in Flintbox under Settings › Network sharing, in Flintbox Serve from the Server and Access keys pages." : pr.local ? "Local server – usually no API key needed." : "Enter the API key; it is stored only on your machine, in Flintbox's settings."}</p>
      <div class="grid2"><div class="field"><label>Type</label><select class="inp" id="cwKind">${PRESETS.map(x => `<option value="${x.kind}" ${x.kind === p.kind ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Display name</label><input class="inp" id="cwName" value="${esc(p.name || "")}" placeholder="e.g. Home Qwen"></div></div>
      <div class="field"><label>API URL</label><input class="inp mono" id="cwUrl" value="${esc(p.base_url || "")}" placeholder="http://127.0.0.1:8080/v1"><div class="faint" style="margin-top:3px">Host and port are enough – Flintbox adds the <code>/v1</code> suffix.</div></div>
      <div class="field" id="cwKeyF"><label>API key${pr.key === true ? "" : " (optional)"}</label><div class="row" style="gap:6px"><input class="inp" id="cwKey" type="password" value="${esc(p.api_key || "")}" autocomplete="off"><button class="btn sm ghost" id="cwShow">Show</button></div></div>
      <details id="cwAdv" ${p.headers && Object.keys(p.headers).length ? "open" : ""}><summary class="faint" style="cursor:pointer">Advanced: custom HTTP headers</summary>
        <div class="field" style="margin-top:6px"><textarea class="inp mono" id="cwHdr" rows="3" placeholder="X-Api-Version: 2&#10;HTTP-Referer: https://example.com">${esc(Object.entries(p.headers || {}).map(([k, v]) => `${k}: ${v}`).join("\n"))}</textarea></div></details>
      <div class="btns"><button class="btn pri" id="cwConn">Connect and fetch models</button><span class="faint" id="cwSt"></span></div>
      <div id="cwModels"></div>`;
    const $c = s => c.querySelector(s);
    const keyVis = () => { $c("#cwKeyF").style.display = preset($c("#cwKind").value).local && !$c("#cwKey").value ? "none" : ""; };
    $c("#cwKind").onchange = e => {
      const np = preset(e.target.value);
      if (np.url) $c("#cwUrl").value = np.url;
      if (!$c("#cwName").value || PRESETS.some(x => x.name === $c("#cwName").value)) $c("#cwName").value = np.kind === "custom" ? "" : np.name;
      keyVis();
    };
    keyVis();
    if (pr.local) { const a = el("a", "faint", "Enter an API key"); a.href = "#"; a.style.fontSize = "12px"; a.onclick = e => { e.preventDefault(); $c("#cwKeyF").style.display = ""; a.remove(); }; $c("#cwUrl").parentElement.append(a); }
    $c("#cwShow").onclick = () => { const k = $c("#cwKey"); k.type = k.type === "password" ? "text" : "password"; };
    const headers = () => Object.fromEntries($c("#cwHdr").value.split("\n").map(l => l.split(/:\s*/)).filter(x => x.length > 1 && x[0].trim()).map(([k, ...v]) => [k.trim(), v.join(":").trim()]));
    const req = (extra = {}) => ({ id: p.id, base_url: $c("#cwUrl").value, api_key: $c("#cwKey").value, headers: headers(), cert: p.cert || "", ...extra });

    function drawModels(info) {
      const box = $c("#cwModels");
      if (!models.length) { box.innerHTML = `<div class="field" style="margin-top:16px"><label>Model name</label><input class="inp mono" id="cwManual" value="${esc(def)}" placeholder="the server gave no list – type it"></div>` + ctxField(); bindSave(); return; }
      if (!chosen.size) models.slice(0, 12).forEach(m => chosen.add(m));
      if (!def || !chosen.has(def)) def = [...chosen][0] || models[0];
      box.innerHTML = `<label class="lbl" style="margin-top:16px">Models in the picker <span class="faint">(${models.length} available)</span></label>
        ${models.length > 8 ? '<input class="inp" id="cwFilter" placeholder="Filter…" style="margin-bottom:6px">' : ""}
        <div class="mpick" id="cwList"></div>
        <div class="grid2" style="margin-top:12px"><div class="field"><label>Default model</label><select class="inp mono" id="cwDef"></select></div>${ctxField()}</div>
        <div class="btns"><button class="btn" id="cwPing">Send a test message</button><span class="faint" id="cwPingSt"></span></div>
        <label class="switch" style="margin:14px 0"><input type="checkbox" id="cwActive" ${isNew || S.cfg.active.provider === p.id ? "checked" : ""}><span class="tr"></span>Make this the active model</label>
        <div class="btns"><button class="btn pri" id="cwSave">${isNew ? "Save connection" : "Save"}</button></div>`;
      const list = $c("#cwList"), defSel = $c("#cwDef");
      const drawList = (f = "") => {
        list.innerHTML = "";
        for (const m of models.filter(m => m.toLowerCase().includes(f.toLowerCase())).slice(0, 300)) {
          const l = el("label", "", `<input type="checkbox" ${chosen.has(m) ? "checked" : ""}><span class="mono">${esc(m)}</span>`);
          l.querySelector("input").onchange = e => { e.target.checked ? chosen.add(m) : chosen.delete(m); drawDef(); };
          list.append(l);
        }
      };
      const drawDef = () => { const opts = [...chosen]; if (!opts.length) opts.push(models[0]); if (!opts.includes(def)) def = opts[0]; defSel.innerHTML = opts.map(m => `<option ${m === def ? "selected" : ""}>${esc(m)}</option>`).join(""); };
      drawList(); drawDef();
      defSel.onchange = () => { def = defSel.value; $c("#cwCtx").value = ""; detectCtx(); };
      $c("#cwFilter")?.addEventListener("input", e => drawList(e.target.value));
      $c("#cwPing").onclick = async () => {
        const st = $c("#cwPingSt"); st.textContent = "Sending…"; st.style.color = "";
        const r = await api("/api/connect/test", { method: "POST", body: req({ model: def }) }).catch(e => ({ error: e.message }));
        if (r.ok) { st.innerHTML = `<span style="color:var(--ok)">Works · ${r.latency_ms} ms</span> · reply: “${esc((r.reply || "").slice(0, 60))}”`; if (r.context_length && !+$c("#cwCtx").value) $c("#cwCtx").value = r.context_length; }
        else { st.innerHTML = `<span style="color:var(--err)">${esc(r.error || "Error")}</span>`; }
      };
      bindSave();
    }
    const ctxField = () => `<div class="field"><label>Context window (tokens)</label><input class="inp" id="cwCtx" type="number" value="${p.context_length || ""}" placeholder="automatic"></div>`;
    async function detectCtx() {
      if (!def) return;
      const r = await api("/api/connect/test", { method: "POST", body: req({ model: def, chat: false }) }).catch(() => ({}));
      if (r.context_length && $c("#cwCtx") && !+$c("#cwCtx").value) $c("#cwCtx").value = r.context_length;
    }
    function bindSave() {
      const btn = $c("#cwSave");
      if (!btn) {
        if ($c("#cwManual")) { const b = el("div", "btns", `<button class="btn pri" id="cwSave">Save connection</button>`); $c("#cwModels").append(b); }
        else return;
      }
      $c("#cwSave").onclick = async () => {
        const url = $c("#cwUrl").value.trim(); if (!url) return toast("Enter the API URL");
        const list = $c("#cwManual") ? [$c("#cwManual").value.trim()].filter(Boolean) : [def, ...[...chosen].filter(m => m !== def)];
        const prov = { ...p, id: p.id || (slug($c("#cwName").value || preset($c("#cwKind").value).name) + "-" + Date.now().toString(36).slice(-4)),
          kind: $c("#cwKind").value, name: $c("#cwName").value.trim() || preset($c("#cwKind").value).name, base_url: url.replace(/\/$/, ""),
          api_key: $c("#cwKey").value, headers: headers(), models: list, context_length: +($c("#cwCtx")?.value || 0) || 32768 };
        const cfg = S.cfg, i = cfg.providers.findIndex(x => x.id === prov.id);
        if (i >= 0) cfg.providers[i] = prov; else cfg.providers.push(prov);
        if ($c("#cwActive")?.checked !== false) cfg.active = { provider: prov.id, model: list[0] || "" };
        S.cfg = await api("/api/config", { method: "PUT", body: cfg });
        toast(`Saved: ${prov.name}`); done(prov.id);
      };
    }
    $c("#cwConn").onclick = async () => {
      const st = $c("#cwSt"), b = $c("#cwConn"); b.disabled = true; st.textContent = "Connecting…";
      const r = await api("/api/connect/test", { method: "POST", body: req({ model: def, chat: false }) }).catch(e => ({ error: e.message }));
      b.disabled = false;
      if (r.base_url) $c("#cwUrl").value = r.base_url;
      if (r.models?.length) {
        st.innerHTML = `<span style="color:var(--ok)">Connected · ${r.models.length} model${r.models.length === 1 ? "" : "s"}</span>`;
        models = r.models; if (!p.models?.length) chosen = new Set();
      } else {
        st.innerHTML = `<span style="color:var(--err)">${esc(r.models_error || r.error || "Not reachable")}</span>`;
        models = p.models?.length ? p.models : [];
        if (r.certificate) {  // a server with a certificate of its own: the user compares the fingerprint once
          const k = r.certificate;
          $c("#cwModels").innerHTML = `<div class="box" style="margin-top:12px"><b>Trust this server?</b><p class="faint" style="margin:4px 0 8px">Its certificate was not issued by an authority this computer knows. That is normal for Flintbox Serve with a certificate made there. Compare the fingerprint with the one shown on the server (<i>Network and security</i>); if it differs, do not continue.</p>
            <div class="kv"><span>For</span><span style="overflow-wrap:anywhere">${k.names.map(esc).join(", ") || "–"}</span><span>Valid until</span><span>${new Date(k.until * 1000).toLocaleDateString()}</span><span>Fingerprint</span><span class="mono" style="font-size:11.5px;overflow-wrap:anywhere">${esc(k.fingerprint)}</span></div>
            <div class="btns" style="margin-top:10px"><button class="btn pri" id="cwTrust">The fingerprint matches: trust it</button></div></div>`;
          $c("#cwTrust").onclick = () => { p.cert = k.pem; $c("#cwConn").click(); };
          return;
        }
      }
      drawModels(r);
      if (r.context_length && $c("#cwCtx") && !+$c("#cwCtx").value) $c("#cwCtx").value = r.context_length;
    };
    if (models.length) { drawModels(); }
    if (autoConnect || (!isNew && p.base_url)) $c("#cwConn").click();
  }

  // ---------------- settings list ----------------
  function settings(c) {
    const cfg = S.cfg;
    c.innerHTML = `<div class="row"><div class="grow"><h2>Model connections</h2><p class="lead" style="margin:0">Local servers (Ollama, LM Studio, llama.cpp…) or cloud APIs. Any OpenAI-compatible endpoint.</p></div>
      <button class="btn pri" id="cAdd" data-ic="plus">New connection</button></div>
      <div class="list" id="cList" style="margin-top:12px"></div>
      <div class="btns"><button class="btn ghost" id="impGoose">Import from Goose</button></div>
      <div ${typeof APP !== "undefined" && APP !== "core" ? 'style="display:none"' : ""}><h2 style="margin-top:24px">Subagent model</h2><p class="lead">Empty means the same model. On a weaker machine it can be a smaller, faster one.</p>
      <div class="grid2"><div class="field"><label>Connection</label><select class="inp" id="subProv"><option value="">Same</option>${cfg.providers.map(p => `<option value="${esc(p.id)}" ${cfg.subagent?.provider === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Model</label><input class="inp" id="subModel" value="${esc(cfg.subagent?.model || "")}"></div></div>
      <div class="grid2"><div class="field"><label>Temperature</label><input class="inp" id="temp" type="number" step="0.05" value="${cfg.temperature}"></div>
      <div class="field"><label>Max. output tokens</label><input class="inp" id="maxTok" type="number" value="${cfg.max_tokens}"></div></div>
      <button class="btn" id="saveM">Save</button></div>`;
    hydrateIcons(c);
    const list = c.querySelector("#cList");
    const draw = () => {
      list.innerHTML = "";
      if (!S.cfg.providers.length) list.append(el("div", "li", '<span class="muted">No connections yet.</span>'));
      S.cfg.providers.forEach((p, i) => {
        const act = S.cfg.active.provider === p.id;
        const li = el("div", "li", `<span class="dot" style="margin-top:7px"></span><div class="grow"><div class="nm">${esc(p.name)} ${act ? '<span class="badge ok">active</span>' : ""}</div>
          <div class="faint mono" style="font-size:12px">${esc(p.base_url)}</div><div class="faint">${(p.models || []).length} model${p.models?.length === 1 ? "" : "s"}${p.models?.length ? ": " + esc(p.models.slice(0, 3).join(", ")) + (p.models.length > 3 ? "…" : "") : ""} · ${(p.context_length || 0).toLocaleString()} token context</div></div>`);
        const bt = el("div", "row", ""); bt.style.gap = "4px";
        const ed = el("button", "btn sm", "Edit"); ed.onclick = () => open(p, () => openSettings("models"));
        const us = el("button", "btn sm", "Use"); us.disabled = act;
        us.onclick = async () => { await chooseModel(p.id, (p.models || [])[0] || ""); draw(); };
        const del = el("button", "ibtn", icon("trash", 15)); del.title = "Delete";
        del.onclick = async () => { if (!confirm(`Delete ${p.name}?`)) return; S.cfg.providers.splice(i, 1); if (act && S.cfg.providers[0]) S.cfg.active = { provider: S.cfg.providers[0].id, model: S.cfg.providers[0].models?.[0] || "" }; await saveCfg(true); draw(); };
        bt.append(ed, us, del); li.append(bt); list.append(li);
        api(`/api/models/${p.id}`).then(r => { li.querySelector(".dot").className = "dot " + (r.idle ? "" : r.error ? "error" : "connected"); li.querySelector(".dot").title = r.idle ? "Flintbox engine – starts on first use" : r.error || "reachable"; }).catch(() => { });
      });
    };
    draw();
    c.querySelector("#cAdd").onclick = () => open(null, () => openSettings("models"));
    c.querySelector("#impGoose").onclick = async () => { const r = await api("/api/import/goose_providers", { method: "POST" }); S.cfg = await api("/api/config"); toast(`Imported: ${r.added.join(", ") || "nothing new"}`); settings(c); renderModels(); };
    c.querySelector("#saveM").onclick = () => { S.cfg.subagent = { provider: c.querySelector("#subProv").value, model: c.querySelector("#subModel").value }; S.cfg.temperature = +c.querySelector("#temp").value; S.cfg.max_tokens = +c.querySelector("#maxTok").value; saveCfg(); };
  }

  return { open, settings, PRESETS };
})();
