// Knowledge bases (RAG): create, add folders / files / URLs, index, test search, attach to chats.
window.KB = (() => {
  const K = { list: [], sel: null, timer: null };
  const EMB_RE = /embed|bge|e5-|gte|minilm|nomic|arctic|mxbai|jina/i;
  const root = () => $("#kbRoot");

  function embOptions(cur) {
    const opts = ['<option value="">Nincs – kulcsszavas keresés (azonnal működik)</option>'];
    for (const p of S.cfg.providers) for (const m of p.models || []) if (EMB_RE.test(m)) opts.push(`<option value="${esc(p.id)}::${esc(m)}" ${cur === `${p.id}::${m}` ? "selected" : ""}>${esc(m)} · ${esc(p.name)}</option>`);
    if (cur && !opts.some(o => o.includes(`value="${esc(cur)}"`))) opts.push(`<option value="${esc(cur)}" selected>${esc(cur.split("::")[1])}</option>`);
    return opts.join("");
  }
  const hasEmb = () => S.cfg.providers.some(p => (p.models || []).some(m => EMB_RE.test(m)));

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Tudásbázis</h1><p class="lead">Saját dokumentumaid (PDF, Word, PowerPoint, Excel, Markdown, kód, weboldalak) kereshető tudásbázisba rendezve. A beszélgetésekhez csatolva a modell ezekből válaszol, forrásmegjelöléssel – kis modelleknél is jól működik.</p></div>
        <button class="btn pri" id="kbNew" data-ic="plus">Új tudásbázis</button></div>
        <div id="kbEmb"></div><div class="ext" id="kbBody"><div id="kbList"></div><div class="detail" id="kbDetail" style="display:none"></div></div>`;
      hydrateIcons(r);
      $("#kbNew").onclick = create;
    }
    drawEmbHint();
    await load();
  }

  function drawEmbHint() {
    const b = $("#kbEmb");
    if (hasEmb()) { b.innerHTML = ""; return; }
    b.innerHTML = `<div class="note" style="margin-bottom:14px">Tipp: egy beágyazó (embedding) modellel a keresés jelentés alapján is talál, nem csak szóegyezésre. Letöltés Ollamába: <a href="#" class="kbPull" data-m="bge-m3">bge-m3</a> (többnyelvű, magyarhoz ajánlott, ~1,2 GB) · <a href="#" class="kbPull" data-m="nomic-embed-text">nomic-embed-text</a> (angol, ~270 MB)${hasView("hub") ? ' – vagy keress másikat a <a href="#" id="kbHubEmb">Modellek</a> oldalon (Embedding szűrő)' : ""}.</div>`;
    b.querySelectorAll(".kbPull").forEach(a => a.onclick = async e => {
      e.preventDefault();
      try { await api("/api/hub/ollama-pull", { method: "POST", body: { name: a.dataset.m } }); toast("Letöltés indul…", 4000); waitEmb(a.dataset.m); }
      catch (err) { toast(err.message, 5000); }
    });
    $("#kbHubEmb")?.addEventListener("click", e => { e.preventDefault(); showView("hub"); });
  }
  async function waitEmb(name) {
    for (let i = 0; i < 300; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const ts = await api("/api/tasks?kind=download");
      const t = ts.find(x => x.ref === name);
      if (t && t.status !== "running") { S.cfg = await api("/api/config"); renderModels(); drawEmbHint(); toast(t.status === "done" ? "Beágyazó modell kész" : `Hiba: ${t.error}`, 4000); if (K.sel) detail(K.sel); return; }
    }
  }

  async function load() {
    K.list = await api("/api/rag/collections");
    drawList();
    if (K.sel && K.list.some(c => c.id === K.sel)) detail(K.sel, true);
    const busy = K.list.some(c => c.task);
    if (busy && !K.timer) K.timer = setInterval(() => { if (S.view === "knowledge") load(); }, 1500);
    if (!busy && K.timer) { clearInterval(K.timer); K.timer = null; }
  }

  function prog(t) {
    if (!t) return "";
    const pct = t.total ? Math.min(100, t.done / t.total * 100) : 5;
    return `<div class="bar" style="margin-top:6px"><i style="width:${pct}%"></i></div><div class="faint" style="font-size:12px">Indexelés: ${t.done}/${t.total || "?"} · ${esc(t.detail)}</div>`;
  }

  function drawList() {
    const box = $("#kbList"); box.innerHTML = "";
    const list = el("div", "list");
    if (!K.list.length) list.append(el("div", "li", `<div class="grow"><div class="nm">Még nincs tudásbázis</div><div class="faint">Hozz létre egyet, add hozzá egy mappádat vagy néhány fájlt, és a beszélgetés jobb paneljén (Kontextus) kapcsold be.</div></div>`));
    for (const c of K.list) {
      const li = el("div", "li" + (K.sel === c.id ? " on" : ""), `<div class="ico">${icon("book", 16)}</div><div class="grow"><div class="nm">${esc(c.name)}</div>
        ${c.description ? `<div class="ds">${esc(c.description)}</div>` : ""}<div class="meta"><span class="faint">${c.n_docs} dokumentum · ${c.n_chunks} részlet</span>
        <span class="badge">${c.embed_model ? "szemantikus: " + esc(c.embed_model) : "kulcsszavas"}</span></div>${prog(c.task)}</div>`);
      li.onclick = () => { K.sel = c.id; list.querySelectorAll(".li").forEach(x => x.classList.toggle("on", x === li)); detail(c.id); };
      list.append(li);
    }
    box.append(list);
  }

  async function detail(id, quiet) {
    const d = $("#kbDetail"); d.style.display = "";
    const c = await api(`/api/rag/collections/${id}`).catch(() => null);
    if (!c) { d.style.display = "none"; return; }
    if (quiet && d.dataset.id === id && d.contains(document.activeElement)) return;  // don't clobber typing
    d.dataset.id = id;
    const emb = c.embed_model ? `${c.embed_provider}::${c.embed_model}` : "";
    d.innerHTML = `<div class="row"><h3 class="grow">${esc(c.name)}</h3><button class="ibtn" id="kDel" title="Törlés">${icon("trash", 15)}</button></div>
      <div class="field"><label>Leírás (az agent is látja)</label><input class="inp" id="kDesc" value="${esc(c.description || "")}" placeholder="pl. Céges szabályzatok, 2025"></div>
      <div class="field"><label>Keresés módja</label><select class="inp" id="kEmb">${embOptions(emb)}</select></div>
      <div class="sec"><h4>Források</h4><div id="kSrc" class="srclist"></div>
        <div class="drop" id="kDrop">Húzz ide fájlokat, vagy <a href="#" id="kFiles">válassz fájlokat</a> · <a href="#" id="kFolder">mappa</a> · <a href="#" id="kUrl">weboldal</a></div>
        <div id="kWeb" class="box" style="display:none;margin-top:8px"><div class="field"><label>Weboldal címe</label><input class="inp mono" id="kWu" placeholder="https://pelda.hu/dokumentacio/"></div>
          <div class="grid2"><div class="field"><label>Mélység</label><select class="inp" id="kWd"><option value="-1" selected>Teljes webhely – minden aloldal, a legmélyebb szintig</option><option value="0">Csak ez az egy oldal</option><option value="1">1 szint (az innen linkelt oldalak)</option><option value="2">2 szint</option><option value="3">3 szint</option><option value="5">5 szint</option></select></div>
          <div class="field"><label>Legfeljebb ennyi oldal</label><input class="inp" id="kWm" type="number" min="1" step="100" value="3000"></div></div>
          <div class="faint" style="font-size:12px;margin-bottom:8px">A megadott cím alatti összes oldalt bejárja (ugyanazon a webhelyen, az adott útvonal alatt – pl. /dokumentacio/…), a linkek és a webhely sitemap.xml-je alapján; a PDF/DOCX mellékleteket is. A robots.txt tiltásait betartja. Frissítéskor csak a megváltozott oldalakat dolgozza fel újra.</div>
          <div class="btns"><button class="btn sm pri" id="kWgo">Bejárás és indexelés</button><button class="btn sm ghost" id="kWx">Mégse</button></div></div>
        <div class="btns"><button class="btn sm" id="kIdx">${icon("refresh", 14)} Frissítés</button><button class="btn sm ghost" id="kFull">Teljes újraindexelés</button>
          <span class="faint">${c.indexed ? "utoljára: " + ago(c.indexed) : "még nincs indexelve"}</span></div>${prog(c.task)}</div>
      <div class="sec"><h4>Kérdezz a tudásbázistól <span class="faint" style="font-weight:400">· ${esc(S.cfg?.active?.model || S.cfg?.active?.provider || "nincs modell")}</span></h4><div class="row" style="gap:6px"><input class="inp" id="kQ" placeholder="Kérdezz valamit a dokumentumokból…"><button class="btn sm pri" id="kAsk" title="Az aktív modell a találatokból válaszol">Kérdés</button><button class="btn sm" id="kGo" title="Csak a releváns részletek, modell nélkül">Keresés</button></div><div id="kAns"></div><div id="kRes"></div></div>
      <div class="sec">${APP === "core" ? `<button class="btn pri" id="kUse">${icon("message", 14)} Használat a jelenlegi beszélgetésben</button>` : `<div class="faint">A Flintbox chatben a jobb oldali panel <b>Kontextus</b> fülén kapcsolhatod be ezt a tudásbázist egy beszélgetéshez. <a href="#" id="kOpenFlintbox">Flintbox megnyitása</a></div>`}</div>
      <div class="sec"><h4>Dokumentumok (${c.docs.length})</h4><div class="doclist">${c.docs.slice(0, 400).map(x => `<div title="${esc(x.path)}"><span>${esc(x.title)}</span><span class="faint">${x.n_chunks} rész</span></div>`).join("") || '<span class="faint">–</span>'}</div></div>`;
    const src = d.querySelector("#kSrc");
    if (!c.sources.length) src.innerHTML = '<span class="faint">Nincs forrás.</span>';
    const webInfo = s => {
      if (!/^https?:\/\//.test(s)) return "";
      const o = (c.web || {})[s] || { depth: -1, max: 3000 };
      const u = new URL(s), pre = u.origin + (/\.[^/]*$/.test(u.pathname) ? u.pathname.replace(/[^/]*$/, "") : u.pathname.replace(/\/?$/, "/"));
      const n = c.docs.filter(x => x.path === s || x.path.replace("://www.", "://").startsWith(pre.replace("://www.", "://"))).length;
      return ` <span class="badge">${o.depth < 0 ? "teljes webhely" : o.depth === 0 ? "1 oldal" : o.depth + " szint"} · ${n} oldal${o.depth !== 0 ? ` (max ${o.max})` : ""}</span>`;
    };
    for (const s of c.sources) {
      const row = el("div", "kitem", `<span title="${esc(s)}">${esc(s)}${webInfo(s)}</span><button class="ibtn" style="width:22px;height:22px">${icon("x", 13)}</button>`);
      row.querySelector("button").onclick = async () => { await api(`/api/rag/collections/${id}/sources`, { method: "POST", body: { remove: [s] } }); load(); };
      src.append(row);
    }
    const addSrc = async paths => { if (!paths.length) return; await api(`/api/rag/collections/${id}/sources`, { method: "POST", body: { add: paths } }); toast("Hozzáadva – indexelés indul"); load(); };
    d.querySelector("#kFiles").onclick = async e => { e.preventDefault(); const r = await api("/api/pick-files", { method: "POST", body: {} }); addSrc(r.paths || []); };
    d.querySelector("#kFolder").onclick = async e => { e.preventDefault(); const r = await api("/api/pick-folder", { method: "POST", body: {} }); if (r.path) addSrc([r.path]); };
    d.querySelector("#kUrl").onclick = e => { e.preventDefault(); d.querySelector("#kWeb").style.display = ""; d.querySelector("#kWu").focus(); };
    d.querySelector("#kWx").onclick = () => d.querySelector("#kWeb").style.display = "none";
    d.querySelector("#kWgo").onclick = async () => {
      let u = d.querySelector("#kWu").value.trim(); if (!u) return;
      if (!/^https?:\/\//i.test(u)) u = "https://" + u;
      try { new URL(u); } catch { return toast("Érvénytelen cím"); }
      await api(`/api/rag/collections/${id}/sources`, { method: "POST", body: { add: [u], web: { depth: +d.querySelector("#kWd").value, max: Math.max(1, +d.querySelector("#kWm").value || 3000) } } });
      toast("Webhely bejárása indul"); load();
    };
    const drop = d.querySelector("#kDrop");
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("on"); };
    drop.ondragleave = () => drop.classList.remove("on");
    drop.ondrop = async e => {
      e.preventDefault(); drop.classList.remove("on");
      const files = [...e.dataTransfer.files]; if (!files.length) return;
      for (const f of files) {
        const data = await new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(f); });
        await api(`/api/rag/collections/${id}/upload`, { method: "POST", body: { name: f.name, data } });
      }
      await api(`/api/rag/collections/${id}/index`, { method: "POST" }); toast(`${files.length} fájl feltöltve – indexelés indul`); load();
    };
    d.querySelector("#kIdx").onclick = async () => { await api(`/api/rag/collections/${id}/index`, { method: "POST" }); load(); };
    d.querySelector("#kFull").onclick = async () => { await api(`/api/rag/collections/${id}/index`, { method: "POST", body: { full: true } }); load(); };
    d.querySelector("#kDesc").onchange = e => api(`/api/rag/collections/${id}`, { method: "PATCH", body: { description: e.target.value } }).then(load);
    d.querySelector("#kEmb").onchange = async e => {
      const [p, m] = e.target.value ? e.target.value.split("::") : ["", ""];
      await api(`/api/rag/collections/${id}`, { method: "PATCH", body: { embed_provider: p, embed_model: m } });
      if (c.sources.length) { await api(`/api/rag/collections/${id}/index`, { method: "POST" }); toast("Keresési mód módosítva – újraindexelés"); }
      load();
    };
    const hitsHtml = hits => hits.map((h, i) => `<div class="hit"><div class="faint">[${i + 1}] <b>${esc(h.title)}</b> · ${h.part}/${h.parts}. rész</div><div class="txt">${esc(h.text.slice(0, 420))}${h.text.length > 420 ? "…" : ""}</div></div>`).join("");
    const ask = async () => {
      const q = d.querySelector("#kQ").value.trim(); if (!q) return;
      const ans = d.querySelector("#kAns"), res = d.querySelector("#kRes");
      res.innerHTML = ""; ans.innerHTML = '<div class="faint">A modell válaszol…</div>';
      try {
        const r = await api("/api/rag/ask", { method: "POST", body: { query: q, collections: [id] } });
        ans.innerHTML = `<div class="answer md">${MD.render(r.answer || "")}</div>`;
        if (r.hits.length) res.innerHTML = `<div class="faint" style="margin-top:8px">Források</div>` + hitsHtml(r.hits);
      } catch (e) { ans.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
    };
    d.querySelector("#kAsk").onclick = ask;
    d.querySelector("#kOpenFlintbox")?.addEventListener("click", e => { e.preventDefault(); launchApp("core"); });
    const go = async () => {
      const q = d.querySelector("#kQ").value.trim(); if (!q) return;
      d.querySelector("#kAns").innerHTML = "";
      const res = d.querySelector("#kRes"); res.innerHTML = '<div class="faint">Keresés…</div>';
      const hits = await api("/api/rag/search", { method: "POST", body: { query: q, collections: [id], k: 5 } }).catch(e => (res.innerHTML = `<div class="errbox">${esc(e.message)}</div>`, null));
      if (!hits) return;
      res.innerHTML = hits.length ? hitsHtml(hits) : '<div class="faint">Nincs találat.</div>';
    };
    d.querySelector("#kGo").onclick = go;
    d.querySelector("#kQ").onkeydown = e => { if (e.key === "Enter") ask(); };
    d.querySelector("#kUse")?.addEventListener("click", async () => {
      if (!S.sid) await newSession();
      const cur = new Set(S.session.meta.collections || []); cur.add(id);
      S.session = await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { collections: [...cur] } } });
      showView("chat"); toast(`„${c.name}” csatolva ehhez a beszélgetéshez`);
    });
    d.querySelector("#kDel").onclick = async () => { if (!confirm(`Törlöd a(z) „${c.name}” tudásbázist? Az eredeti fájljaid megmaradnak, csak az index törlődik.`)) return; await api(`/api/rag/collections/${id}`, { method: "DELETE" }); K.sel = null; d.style.display = "none"; load(); };
  }

  function create() {
    const { body, close } = modal(`<h2>Új tudásbázis</h2><p class="lead">Adj neki nevet és forrásokat – a Flintbox feldarabolja és indexeli őket. Az eredeti fájlok a helyükön maradnak.</p>
      <div class="field"><label>Név</label><input class="inp" id="nName" placeholder="pl. Projekt dokumentáció"></div>
      <div class="field"><label>Leírás (nem kötelező)</label><input class="inp" id="nDesc"></div>
      <div class="field"><label>Keresés módja</label><select class="inp" id="nEmb">${embOptions((() => { for (const p of S.cfg.providers) for (const m of p.models || []) if (EMB_RE.test(m)) return `${p.id}::${m}`; return ""; })())}</select></div>
      <div class="field"><label>Források</label><div id="nSrc" class="srclist"><span class="faint">Később is hozzáadhatod.</span></div>
        <div class="btns"><button class="btn sm" id="nFolder">${icon("folder", 14)} Mappa…</button><button class="btn sm" id="nFiles">${icon("file", 14)} Fájlok…</button><input class="inp mono" id="nUrl" placeholder="vagy weboldal: https://… (minden aloldallal)" style="flex:1;min-width:200px"><button class="btn sm" id="nUrlAdd">${icon("globe", 14)} Hozzáadás</button></div></div>
      <button class="btn pri" id="nGo">Létrehozás és indexelés</button>`, null, true);
    const srcs = [];
    const draw = () => { const b = body.querySelector("#nSrc"); b.innerHTML = srcs.length ? "" : '<span class="faint">Később is hozzáadhatod.</span>'; srcs.forEach(s => b.append(el("div", "kitem", `<span title="${esc(s)}">${esc(s)}</span>`))); };
    body.querySelector("#nFolder").onclick = async () => { const r = await api("/api/pick-folder", { method: "POST", body: {} }); if (r.path) { srcs.push(r.path); draw(); } };
    body.querySelector("#nFiles").onclick = async () => { const r = await api("/api/pick-files", { method: "POST", body: {} }); srcs.push(...(r.paths || [])); draw(); };
    body.querySelector("#nUrlAdd").onclick = () => { let u = body.querySelector("#nUrl").value.trim(); if (!u) return; if (!/^https?:\/\//i.test(u)) u = "https://" + u; srcs.push(u); body.querySelector("#nUrl").value = ""; draw(); };
    body.querySelector("#nGo").onclick = async () => {
      const name = body.querySelector("#nName").value.trim(); if (!name) return toast("Adj nevet");
      const [p, m] = body.querySelector("#nEmb").value ? body.querySelector("#nEmb").value.split("::") : ["", ""];
      const c = await api("/api/rag/collections", { method: "POST", body: { name, description: body.querySelector("#nDesc").value, embed_provider: p, embed_model: m, sources: srcs } });
      close(); K.sel = c.id; load();
    };
  }

  return { render };
})();
