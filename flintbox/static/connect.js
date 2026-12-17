// Model connections: Goose-style "custom provider" wizard + the Settings › Models list.
window.Conn = (() => {
  const PRESETS = [
    { kind: "ollama", name: "Ollama", url: "http://127.0.0.1:11434/v1", local: true, hint: "Helyi modellek, egyszerű letöltéssel" },
    { kind: "lmstudio", name: "LM Studio", url: "http://127.0.0.1:1234/v1", local: true, hint: "Developer fül › Start server" },
    { kind: "llamacpp", name: "llama.cpp server", url: "http://127.0.0.1:8080/v1", local: true, hint: "llama-server -m model.gguf" },
    { kind: "vllm", name: "vLLM", url: "http://127.0.0.1:8000/v1", local: true, hint: "vllm serve <modell>" },
    { kind: "jan", name: "Jan", url: "http://127.0.0.1:1337/v1", local: true, hint: "Local API Server" },
    { kind: "koboldcpp", name: "KoboldCpp", url: "http://127.0.0.1:5001/v1", local: true, hint: "OpenAI-kompatibilis API" },
    { kind: "openrouter", name: "OpenRouter", url: "https://openrouter.ai/api/v1", key: true, hint: "Több száz modell egy kulccsal" },
    { kind: "openai", name: "OpenAI", url: "https://api.openai.com/v1", key: true },
    { kind: "anthropic", name: "Anthropic", url: "https://api.anthropic.com/v1", key: true, hint: "OpenAI-kompatibilis végpont" },
    { kind: "gemini", name: "Google Gemini", url: "https://generativelanguage.googleapis.com/v1beta/openai", key: true },
    { kind: "groq", name: "Groq", url: "https://api.groq.com/openai/v1", key: true },
    { kind: "mistral", name: "Mistral", url: "https://api.mistral.ai/v1", key: true },
    { kind: "deepseek", name: "DeepSeek", url: "https://api.deepseek.com/v1", key: true },
    { kind: "together", name: "Together AI", url: "https://api.together.xyz/v1", key: true },
    { kind: "custom", name: "Egyéni", url: "", key: "optional", hint: "Bármilyen OpenAI-kompatibilis végpont" },
  ];
  const preset = k => PRESETS.find(p => p.kind === k) || PRESETS[PRESETS.length - 1];
  const guessKind = url => (PRESETS.find(p => p.url && url && url.replace(/\/$/, "").startsWith(p.url.replace(/\/v1.*$/, ""))) || preset("custom")).kind;
  const slug = s => (s || "kapcsolat").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 24) || "kapcsolat";

  // ---------------- wizard ----------------
  function open(existing, after) {
    const { body, close } = modal(`<div id="cwz"></div>`, null, true);
    const done = async (pid) => { close(); S.cfg = await api("/api/config"); renderModels(); after?.(pid); };
    if (existing) return form(body, { ...existing, kind: existing.kind || guessKind(existing.base_url) }, done);
    pick(body, done);
  }

  async function pick(body, done) {
    const c = body.querySelector("#cwz");
    c.innerHTML = `<h2>Új modell-kapcsolat</h2><p class="lead">Válaszd ki, hol fut a modell. A helyi szervereket a Flintbox magától is megkeresi.</p>
      <label class="lbl">Talált helyi szerverek</label><div class="list" id="cwFound"><div class="li"><span class="muted">Keresés a gépen…</span></div></div>
      <label class="lbl" style="margin-top:16px">Típus</label><div class="tiles" id="cwTiles"></div>`;
    const tiles = c.querySelector("#cwTiles");
    for (const p of PRESETS) {
      const t = el("button", "tile", `<b>${esc(p.name)}</b><span>${esc(p.hint || (p.local ? "helyi" : "felhő · API kulcs"))}</span>`);
      t.onclick = () => form(body, { kind: p.kind, name: p.kind === "custom" ? "" : p.name, base_url: p.url, api_key: "", models: [], context_length: 0 }, done);
      tiles.append(t);
    }
    const found = await api("/api/connect/detect").catch(() => []);
    const box = c.querySelector("#cwFound"); if (!box) return;
    box.innerHTML = "";
    const known = new Set(S.cfg.providers.map(p => p.base_url.replace(/\/$/, "")));
    if (!found.length) box.append(el("div", "li", '<span class="muted">Nem találtam futó helyi szervert (Ollama, LM Studio, llama.cpp, vLLM, Jan…). Indítsd el, vagy válassz típust lent.</span>'));
    for (const f of found) {
      const have = known.has(f.base_url.replace(/\/$/, ""));
      const li = el("div", "li", `<span class="dot connected" style="margin-top:7px"></span><div class="grow"><div class="nm">${esc(f.name)}</div><div class="faint mono">${esc(f.base_url)} · ${f.models.length} modell${f.models.length ? ": " + esc(f.models.slice(0, 3).join(", ")) + (f.models.length > 3 ? "…" : "") : ""}</div></div>`);
      const b = el("button", "btn sm" + (have ? "" : " pri"), have ? "Már hozzáadva" : "Hozzáadás");
      b.disabled = have;
      b.onclick = () => form(body, { kind: f.kind, name: f.name, base_url: f.base_url, api_key: "", models: f.models, context_length: 0 }, done, true);
      li.append(b); box.append(li);
    }
  }

  function form(body, p, done, autoConnect) {
    const c = body.querySelector("#cwz");
    const pr = preset(p.kind), isNew = !p.id;
    let models = [...(p.models || [])], chosen = new Set(p.models || []), def = p.models?.[0] || "";
    c.innerHTML = `<h2>${isNew ? "Kapcsolat beállítása" : "Kapcsolat szerkesztése"}</h2><p class="lead">${pr.local ? "Helyi szerver – API kulcs általában nem kell." : "Add meg az API kulcsot; a kulcs csak a saját gépeden, a Flintbox beállításaiban tárolódik."}</p>
      <div class="grid2"><div class="field"><label>Típus</label><select class="inp" id="cwKind">${PRESETS.map(x => `<option value="${x.kind}" ${x.kind === p.kind ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Megjelenített név</label><input class="inp" id="cwName" value="${esc(p.name || "")}" placeholder="pl. Otthoni Qwen"></div></div>
      <div class="field"><label>API URL</label><input class="inp mono" id="cwUrl" value="${esc(p.base_url || "")}" placeholder="http://127.0.0.1:8080/v1"><div class="faint" style="margin-top:3px">Elég a gazdagép és a port is – a <code>/v1</code> végződést a Flintbox kiegészíti.</div></div>
      <div class="field" id="cwKeyF"><label>API kulcs${pr.key === true ? "" : " (nem kötelező)"}</label><div class="row" style="gap:6px"><input class="inp" id="cwKey" type="password" value="${esc(p.api_key || "")}" autocomplete="off"><button class="btn sm ghost" id="cwShow">Mutat</button></div></div>
      <details id="cwAdv" ${p.headers && Object.keys(p.headers).length ? "open" : ""}><summary class="faint" style="cursor:pointer">Haladó: egyéni HTTP fejlécek</summary>
        <div class="field" style="margin-top:6px"><textarea class="inp mono" id="cwHdr" rows="3" placeholder="X-Api-Version: 2&#10;HTTP-Referer: https://example.com">${esc(Object.entries(p.headers || {}).map(([k, v]) => `${k}: ${v}`).join("\n"))}</textarea></div></details>
      <div class="btns"><button class="btn pri" id="cwConn">Kapcsolódás és modellek lekérése</button><span class="faint" id="cwSt"></span></div>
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
    if (pr.local) { const a = el("a", "faint", "API kulcs megadása"); a.href = "#"; a.style.fontSize = "12px"; a.onclick = e => { e.preventDefault(); $c("#cwKeyF").style.display = ""; a.remove(); }; $c("#cwUrl").parentElement.append(a); }
    $c("#cwShow").onclick = () => { const k = $c("#cwKey"); k.type = k.type === "password" ? "text" : "password"; };
    const headers = () => Object.fromEntries($c("#cwHdr").value.split("\n").map(l => l.split(/:\s*/)).filter(x => x.length > 1 && x[0].trim()).map(([k, ...v]) => [k.trim(), v.join(":").trim()]));
    const req = (extra = {}) => ({ id: p.id, base_url: $c("#cwUrl").value, api_key: $c("#cwKey").value, headers: headers(), ...extra });

    function drawModels(info) {
      const box = $c("#cwModels");
      if (!models.length) { box.innerHTML = `<div class="field"><label>Modell neve</label><input class="inp mono" id="cwManual" value="${esc(def)}" placeholder="a szerver nem adott listát – írd be kézzel"></div>` + ctxField(); bindSave(); return; }
      if (!chosen.size) models.slice(0, 12).forEach(m => chosen.add(m));
      if (!def || !chosen.has(def)) def = [...chosen][0] || models[0];
      box.innerHTML = `<label class="lbl">Modellek a választóban <span class="faint">(${models.length} elérhető)</span></label>
        ${models.length > 8 ? '<input class="inp" id="cwFilter" placeholder="Szűrés…" style="margin-bottom:6px">' : ""}
        <div class="mpick" id="cwList"></div>
        <div class="grid2" style="margin-top:12px"><div class="field"><label>Alapértelmezett modell</label><select class="inp mono" id="cwDef"></select></div>${ctxField()}</div>
        <div class="btns"><button class="btn" id="cwPing">Próbaüzenet küldése</button><span class="faint" id="cwPingSt"></span></div>
        <label class="switch" style="margin:6px 0 14px"><input type="checkbox" id="cwActive" ${isNew || S.cfg.active.provider === p.id ? "checked" : ""}><span class="tr"></span>Legyen ez az aktív modell</label>
        <div class="btns"><button class="btn pri" id="cwSave">${isNew ? "Kapcsolat mentése" : "Mentés"}</button></div>`;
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
        const st = $c("#cwPingSt"); st.textContent = "Küldés…"; st.style.color = "";
        const r = await api("/api/connect/test", { method: "POST", body: req({ model: def }) }).catch(e => ({ error: e.message }));
        if (r.ok) { st.innerHTML = `<span style="color:var(--ok)">Működik · ${r.latency_ms} ms</span> · válasz: „${esc((r.reply || "").slice(0, 60))}”`; if (r.context_length && !+$c("#cwCtx").value) $c("#cwCtx").value = r.context_length; }
        else { st.innerHTML = `<span style="color:var(--err)">${esc(r.error || "Hiba")}</span>`; }
      };
      bindSave();
    }
    const ctxField = () => `<div class="field"><label>Kontextusablak (token)</label><input class="inp" id="cwCtx" type="number" value="${p.context_length || ""}" placeholder="automatikus"></div>`;
    async function detectCtx() {
      if (!def) return;
      const r = await api("/api/connect/test", { method: "POST", body: req({ model: def, chat: false }) }).catch(() => ({}));
      if (r.context_length && $c("#cwCtx") && !+$c("#cwCtx").value) $c("#cwCtx").value = r.context_length;
    }
    function bindSave() {
      const btn = $c("#cwSave");
      if (!btn) {
        if ($c("#cwManual")) { const b = el("div", "btns", `<button class="btn pri" id="cwSave">Kapcsolat mentése</button>`); $c("#cwModels").append(b); }
        else return;
      }
      $c("#cwSave").onclick = async () => {
        const url = $c("#cwUrl").value.trim(); if (!url) return toast("Add meg az API URL-t");
        const list = $c("#cwManual") ? [$c("#cwManual").value.trim()].filter(Boolean) : [def, ...[...chosen].filter(m => m !== def)];
        const prov = { ...p, id: p.id || (slug($c("#cwName").value || preset($c("#cwKind").value).name) + "-" + Date.now().toString(36).slice(-4)),
          kind: $c("#cwKind").value, name: $c("#cwName").value.trim() || preset($c("#cwKind").value).name, base_url: url.replace(/\/$/, ""),
          api_key: $c("#cwKey").value, headers: headers(), models: list, context_length: +($c("#cwCtx")?.value || 0) || 32768 };
        const cfg = S.cfg, i = cfg.providers.findIndex(x => x.id === prov.id);
        if (i >= 0) cfg.providers[i] = prov; else cfg.providers.push(prov);
        if ($c("#cwActive")?.checked !== false) cfg.active = { provider: prov.id, model: list[0] || "" };
        S.cfg = await api("/api/config", { method: "PUT", body: cfg });
        toast(`Mentve: ${prov.name}`); done(prov.id);
      };
    }
    $c("#cwConn").onclick = async () => {
      const st = $c("#cwSt"), b = $c("#cwConn"); b.disabled = true; st.textContent = "Kapcsolódás…";
      const r = await api("/api/connect/test", { method: "POST", body: req({ model: def, chat: false }) }).catch(e => ({ error: e.message }));
      b.disabled = false;
      if (r.base_url) $c("#cwUrl").value = r.base_url;
      if (r.models?.length) {
        st.innerHTML = `<span style="color:var(--ok)">Kapcsolódva · ${r.models.length} modell</span>`;
        models = r.models; if (!p.models?.length) chosen = new Set();
      } else {
        st.innerHTML = `<span style="color:var(--err)">${esc(r.models_error || r.error || "Nem érhető el")}</span>`;
        models = p.models?.length ? p.models : [];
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
    c.innerHTML = `<div class="row"><div class="grow"><h2>Modell-kapcsolatok</h2><p class="lead" style="margin:0">Helyi szerverek (Ollama, LM Studio, llama.cpp…) vagy felhős API-k. Bármely OpenAI-kompatibilis végpont.</p></div>
      <button class="btn pri" id="cAdd" data-ic="plus">Új kapcsolat</button></div>
      <div class="list" id="cList" style="margin-top:12px"></div>
      <div class="btns"><button class="btn ghost" id="impGoose">Importálás Goose-ból</button></div>
      <div ${typeof APP !== "undefined" && APP !== "core" ? 'style="display:none"' : ""}><h2 style="margin-top:24px">Subagent modell</h2><p class="lead">Üresen ugyanazt használja. Gyengébb gépen lehet kisebb, gyorsabb modell.</p>
      <div class="grid2"><div class="field"><label>Kapcsolat</label><select class="inp" id="subProv"><option value="">Ugyanaz</option>${cfg.providers.map(p => `<option value="${esc(p.id)}" ${cfg.subagent?.provider === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Modell</label><input class="inp" id="subModel" value="${esc(cfg.subagent?.model || "")}"></div></div>
      <div class="grid2"><div class="field"><label>Temperature</label><input class="inp" id="temp" type="number" step="0.05" value="${cfg.temperature}"></div>
      <div class="field"><label>Max. kimeneti token</label><input class="inp" id="maxTok" type="number" value="${cfg.max_tokens}"></div></div>
      <button class="btn" id="saveM">Mentés</button></div>`;
    hydrateIcons(c);
    const list = c.querySelector("#cList");
    const draw = () => {
      list.innerHTML = "";
      if (!S.cfg.providers.length) list.append(el("div", "li", '<span class="muted">Még nincs kapcsolat.</span>'));
      S.cfg.providers.forEach((p, i) => {
        const act = S.cfg.active.provider === p.id;
        const li = el("div", "li", `<span class="dot" style="margin-top:7px"></span><div class="grow"><div class="nm">${esc(p.name)} ${act ? '<span class="badge ok">aktív</span>' : ""}</div>
          <div class="faint mono" style="font-size:12px">${esc(p.base_url)}</div><div class="faint">${(p.models || []).length} modell${p.models?.length ? ": " + esc(p.models.slice(0, 3).join(", ")) + (p.models.length > 3 ? "…" : "") : ""} · ${(p.context_length || 0).toLocaleString()} token kontextus</div></div>`);
        const bt = el("div", "row", ""); bt.style.gap = "4px";
        const ed = el("button", "btn sm", "Szerkesztés"); ed.onclick = () => open(p, () => openSettings("models"));
        const us = el("button", "btn sm", "Használat"); us.disabled = act;
        us.onclick = async () => { S.cfg.active = { provider: p.id, model: (p.models || [])[0] || "" }; await saveCfg(true); draw(); };
        const del = el("button", "ibtn", icon("trash", 15)); del.title = "Törlés";
        del.onclick = async () => { if (!confirm(`Törlöd: ${p.name}?`)) return; S.cfg.providers.splice(i, 1); if (act && S.cfg.providers[0]) S.cfg.active = { provider: S.cfg.providers[0].id, model: S.cfg.providers[0].models?.[0] || "" }; await saveCfg(true); draw(); };
        bt.append(ed, us, del); li.append(bt); list.append(li);
        api(`/api/models/${p.id}`).then(r => { li.querySelector(".dot").className = "dot " + (r.idle ? "" : r.error ? "error" : "connected"); li.querySelector(".dot").title = r.idle ? "Flintbox motor – első használatkor indul" : r.error || "elérhető"; }).catch(() => { });
      });
    };
    draw();
    c.querySelector("#cAdd").onclick = () => open(null, () => openSettings("models"));
    c.querySelector("#impGoose").onclick = async () => { const r = await api("/api/import/goose_providers", { method: "POST" }); S.cfg = await api("/api/config"); toast(`Importálva: ${r.added.join(", ") || "nincs új"}`); settings(c); renderModels(); };
    c.querySelector("#saveM").onclick = () => { S.cfg.subagent = { provider: c.querySelector("#subProv").value, model: c.querySelector("#subModel").value }; S.cfg.temperature = +c.querySelector("#temp").value; S.cfg.max_tokens = +c.querySelector("#maxTok").value; saveCfg(); };
  }

  return { open, settings, PRESETS };
})();
