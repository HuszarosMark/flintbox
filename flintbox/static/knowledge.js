// Knowledge bases (RAG): create, add folders / files / URLs, index, test search, attach to chats.
window.KB = (() => {
  const K = { list: [], sel: null, timer: null };
  const EMB_RE = /embed|bge|e5-|gte|minilm|nomic|arctic|mxbai|jina/i;
  const root = () => $("#kbRoot");

  function embOptions(cur) {
    const opts = ['<option value="">None – keyword search (works right away)</option>'];
    for (const p of S.cfg.providers) for (const m of p.models || []) if (EMB_RE.test(m)) opts.push(`<option value="${esc(p.id)}::${esc(m)}" ${cur === `${p.id}::${m}` ? "selected" : ""}>${esc(m)} · ${esc(p.name)}</option>`);
    if (cur && !opts.some(o => o.includes(`value="${esc(cur)}"`))) opts.push(`<option value="${esc(cur)}" selected>${esc(cur.split("::")[1])}</option>`);
    return opts.join("");
  }
  const hasEmb = () => S.cfg.providers.some(p => (p.models || []).some(m => EMB_RE.test(m)));

  // pictures: which model describes them, in which language
  function eyeOptions(cur) {
    const opts = [];
    for (const p of S.cfg.providers) for (const m of p.models || []) if (!EMB_RE.test(m)) opts.push([`${p.id}::${m}`, `${m} · ${p.name}`]);
    if (cur && !opts.some(o => o[0] === cur)) opts.push([cur, cur.split("::")[1]]);
    return '<option value="">Choose a model that can see pictures</option>' + opts.map(([v, t]) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(t)}</option>`).join("");
  }
  function myLanguage() {
    try { return new Intl.DisplayNames(["en"], { type: "language" }).of(navigator.language.split("-")[0]) || "English"; } catch { return "English"; }
  }

  // "example.com/docs" -> "https://example.com/docs"; "" when it cannot be an address
  function webAddress(s) {
    s = s.trim(); if (!s || /\s/.test(s)) return "";
    if (!/^https?:\/\//i.test(s)) s = "https://" + s;
    try { return new URL(s).hostname ? s : ""; } catch { return ""; }
  }

  // The path of a folder in the network that was typed, "" while it cannot be used. The reason stays below the field.
  async function netFolder(field, button, out) {
    if (button.disabled) return "";
    button.disabled = true; out.className = "faint"; out.textContent = "Asking the computer… this can take some seconds.";
    try {
      const r = await api("/api/rag/folder", { method: "POST", body: { path: field.value } });
      out.textContent = ""; return r.path;
    } catch (e) {
      out.className = "errbox"; out.textContent = e.message; return "";
    } finally { button.disabled = false; }
  }

  async function render() {
    const r = root();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<div class="row"><div class="grow"><h1>Knowledge bases</h1><p class="lead">Your own documents (PDF, Word, PowerPoint, Excel, Markdown, code, websites) organized into searchable knowledge bases. In the chat the model answers from them with sources – works well even with small models.</p></div>
        <button class="btn pri" id="kbNew" data-ic="plus">New knowledge base</button></div>
        <div id="kbEmb"></div><div id="kbRank"></div><div class="ext" id="kbBody"><div id="kbList"></div><div class="detail" id="kbDetail" style="display:none"></div></div>`;
      hydrateIcons(r);
      $("#kbNew").onclick = create;
    }
    drawEmbHint();
    drawRank();
    await load();
  }

  // the ranking model: download, then on or off
  async function drawRank() {
    const s = await api("/api/rag/rerank").catch(() => null), b = $("#kbRank");
    if (!s || !b) return;
    const set = async body => { try { await api("/api/rag/rerank", { method: "POST", body }); } catch (e) { toast(e.message, 6000); } drawRank(); };
    if (s.task) {
      b.innerHTML = `<div class="note" style="margin-bottom:14px">Downloading the ranking model… ${s.task.total ? Math.round(100 * s.task.done / s.task.total) + "%" : ""}</div>`;
      clearTimeout(K.rank); K.rank = setTimeout(drawRank, 1500);
    } else if (!s.installed) {
      b.innerHTML = s.allowed ? `<div class="note" style="margin-bottom:14px">More accurate answers: a small ranking model reads the first results again and puts the best ones on top. It runs on the processor (a few seconds per question) and leaves the graphics card free. <a href="#">Download</a> (${s.size_mb} MB)</div>` : "";
      b.querySelector("a")?.addEventListener("click", e => { e.preventDefault(); set({ download: true }); });
    } else {
      b.innerHTML = `<div style="margin-bottom:14px"><label class="switch"><input type="checkbox" ${s.enabled ? "checked" : ""}><span class="tr"></span>Rank the results again with a small model (more accurate, a few seconds more per question)</label></div>`;
      b.querySelector("input").onchange = e => set({ enabled: e.target.checked });
    }
  }

  function drawEmbHint() {
    const b = $("#kbEmb");
    if (hasEmb()) { b.innerHTML = ""; return; }
    b.innerHTML = `<div class="note" style="margin-bottom:14px">Tip: with an embedding model, search also finds passages by meaning, not only by matching words. Download into Ollama: <a href="#" class="kbPull" data-m="bge-m3">bge-m3</a> (multilingual, recommended for non-English text, ~1.2 GB) · <a href="#" class="kbPull" data-m="nomic-embed-text">nomic-embed-text</a> (English, ~270 MB)– or <a href="#" id="kbHubEmb">find another</a>.</div>`;
    b.querySelectorAll(".kbPull").forEach(a => a.onclick = async e => {
      e.preventDefault();
      try { await api("/api/hub/ollama-pull", { method: "POST", body: { name: a.dataset.m } }); toast("Download starting…", 4000); waitEmb(a.dataset.m); }
      catch (err) { toast(err.message, 5000); }
    });
    $("#kbHubEmb").onclick = e => { e.preventDefault(); Conn.download(null, "feature-extraction"); };
  }
  async function waitEmb(name) {
    for (let i = 0; i < 300; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const ts = await api("/api/tasks?kind=download");
      const t = ts.find(x => x.ref === name);
      if (t && t.status !== "running") { S.cfg = await api("/api/config"); renderModels(); drawEmbHint(); toast(t.status === "done" ? "Embedding model ready" : `Error: ${t.error}`, 4000); if (K.sel) detail(K.sel); return; }
    }
  }

  // After a change of the sources: the details are not drawn anew while the cursor is in one of their fields.
  const changed = () => { document.activeElement?.blur?.(); return load(); };

  async function load() {
    K.list = await api("/api/rag/collections");
    drawList();
    if (K.sel && K.list.some(c => c.id === K.sel)) detail(K.sel, true);
    const busy = K.list.some(c => c.task);
    if (busy && !K.timer) K.timer = setInterval(() => { if (S.view === "knowledge") load(); }, 1500);
    if (!busy && K.timer) { clearInterval(K.timer); K.timer = null; }
    // watched collections update themselves: look again now and then so new documents and progress show up
    const watched = K.list.some(c => c.watch);
    if (watched && !K.wtimer) K.wtimer = setInterval(() => { if (S.view === "knowledge" && !K.timer) load(); }, 8000);
    if (!watched && K.wtimer) { clearInterval(K.wtimer); K.wtimer = null; }
  }

  function watchInfo(c) {
    const w = c.watching;
    if (!c.watch) return "Off – press Refresh after files change";
    if (!w) return "Starts in a few seconds…";
    const st = { watching: "Watching", polling: "Watching (polling every 20 s – this drive gives no change notifications)",
      waiting: "Waiting – a folder or drive is not available", idle: "Nothing to watch", starting: "Starting…", error: "Not working" }[w.state] || w.state;
    return esc(st) + (w.pending ? ` · ${w.pending} changes queued` : "") + (w.last ? ` · last update ${ago(w.last)}` : "") +
      (w.error ? ` · <span style="color:var(--warn)">${esc(w.error)}</span>` : "");
  }

  function prog(t) {
    if (!t) return "";
    const pct = t.total ? Math.min(100, t.done / t.total * 100) : 5;
    return `<div class="bar" style="margin-top:6px"><i style="width:${pct}%"></i></div><div class="faint" style="font-size:12px">Indexing: ${t.done}/${t.total || "?"} · ${esc(t.detail)}</div>`;
  }

  function drawList() {
    const box = $("#kbList"); box.innerHTML = "";
    const list = el("div", "list");
    if (!K.list.length) list.append(el("div", "li", `<div class="grow"><div class="nm">No knowledge base yet</div><div class="faint">Create one, add a folder, some files or a website, then ask questions in the chat.</div></div>`));
    for (const c of K.list) {
      const li = el("div", "li" + (K.sel === c.id ? " on" : ""), `<div class="ico">${icon("book", 16)}</div><div class="grow"><div class="nm">${esc(c.name)}</div>
        ${c.description ? `<div class="ds">${esc(c.description)}</div>` : ""}<div class="meta"><span class="faint">${c.n_docs} documents · ${c.n_chunks} chunks</span>
        <span class="badge">${c.embed_model ? "semantic: " + esc(c.embed_model) : "keyword"}</span>${c.watch ? `<span class="badge" title="Re-indexes changed files automatically">${icon("eye", 11)} watching</span>` : ""}</div>${prog(c.task)}</div>`);
      li.onclick = () => { K.sel = c.id; list.querySelectorAll(".li").forEach(x => x.classList.toggle("on", x === li)); detail(c.id); };
      list.append(li);
    }
    box.append(list);
  }

  // the parts of the details that change by themselves
  function live(d, c) {
    const put = (k, html) => { const e = d.querySelector(`[data-live="${k}"]`); if (e && e.dataset.was !== html) { e.dataset.was = html; e.innerHTML = html; } };
    put("last", c.indexed ? "last: " + ago(c.indexed) : "not indexed yet");
    put("watch", watchInfo(c)); put("prog", prog(c.task)); put("errors", problems(c.last));
    put("docs", `<h4>Documents (${c.docs.length})</h4><div class="doclist">${c.docs.slice(0, 400).map(x => `<div title="${esc(x.path)}"><span>${esc(x.title)}</span><span class="faint">${x.n_chunks} chunks</span></div>`).join("") || '<span class="faint">–</span>'}</div>`);
  }
  function problems(l) {
    if (!l) return "";
    const n = l.errors.length + l.more;
    return `<div class="${l.error ? "errbox" : "note"}" style="margin-top:8px">${l.error ? `The last run failed: ${esc(l.error)}` : `<details><summary>${n === 1 ? "One thing" : `${n} things`} could not be read in the last run</summary>${l.errors.map(e => `<div>${esc(e)}</div>`).join("")}${l.more ? `<div>… and ${l.more} more</div>` : ""}</details>`}</div>`;
  }

  async function detail(id, quiet) {
    const d = $("#kbDetail"); d.style.display = "";
    const c = await api(`/api/rag/collections/${id}`).catch(() => null);
    if (!c) { d.style.display = "none"; return; }
    const drawnFrom = JSON.stringify([id, c.name, c.description, c.embed_provider, c.embed_model, c.pictures, c.vision_provider, c.vision_model, c.vision_lang, c.sources, c.web, c.watch, !!c.n_chunks, c.outdated && !c.task]);
    if (quiet && d.dataset.from === drawnFrom) return live(d, c);  // what is typed, open or found below stays
    if (quiet && d.dataset.id === id && d.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName)) return live(d, c);
    d.dataset.id = id; d.dataset.from = drawnFrom;
    const emb = c.embed_model ? `${c.embed_provider}::${c.embed_model}` : "";
    d.innerHTML = `<div class="row"><h3 class="grow">${esc(c.name)}</h3>${c.n_chunks ? `<button class="btn sm" id="kGraph">${icon("graph", 14)} Graph</button>` : ""}<button class="ibtn" id="kDel" title="Delete">${icon("trash", 15)}</button></div>
      <div class="field"><label>Description (the model sees it too)</label><input class="inp" id="kDesc" value="${esc(c.description || "")}" placeholder="e.g. Company policies, 2025"></div>
      <div class="field"><label>Search mode</label><select class="inp" id="kEmb">${embOptions(emb)}</select></div>
      <div class="field"><label for="kPic">Pictures in the folders</label><select class="inp" id="kPic">${[["", "Leave them out"], ["text", "Read the text in them"], ["describe", "Read and describe them (needs a model)"]].map(([v, t]) => `<option value="${v}" ${v === (c.pictures || "") ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      <div id="kEye" class="box" style="margin-bottom:12px${c.pictures === "describe" ? "" : ";display:none"}"><div class="grid2"><div class="field"><label for="kEyeM">Model</label><select class="inp" id="kEyeM">${eyeOptions(c.vision_model ? `${c.vision_provider}::${c.vision_model}` : "")}</select></div>
        <div class="field"><label for="kEyeL">Description language</label><input class="inp" id="kEyeL" maxlength="40" value="${esc(c.vision_lang || myLanguage())}"></div></div>
        <div class="faint" style="font-size:12px;margin-bottom:8px">Choose the language you ask in. Every picture is sent to this model once, which takes about 1 to 3 seconds each on a graphics card. With a cloud service the pictures leave this computer. Good for some hundred pictures between documents; for a whole photo library a photo program is the better choice.</div>
        <div class="btns"><button class="btn sm pri" id="kEyeGo">Save and index</button></div></div>
      <div class="sec"><h4>Sources</h4><div id="kSrc" class="srclist"></div>
        <div class="drop" id="kDrop">Drop files here, or <a href="#" id="kFiles">choose files</a> · <a href="#" id="kFolder">folder</a> · <a href="#" id="kNas">network folder (NAS)</a> · <a href="#" id="kUrl">website</a></div>
        <div id="kNet" class="box" style="display:none;margin-top:8px"><div class="field"><label for="kNp">Folder on a NAS or another computer</label><input class="inp mono" id="kNp" placeholder="\\\\NAS\\documents" spellcheck="false"></div>
          <div class="faint" style="font-size:12px;margin-bottom:8px">The files stay there; Flintbox only reads them, with the sign-in that Windows has for that computer. If it needs a password, open the folder in the Windows Explorer once and let it remember the password.</div>
          <div class="btns"><button class="btn sm pri" id="kNgo">Add and index</button><button class="btn sm ghost" id="kNx">Cancel</button></div><div id="kNo" class="faint" role="status" style="margin-top:6px"></div></div>
        <div id="kWeb" class="box" style="display:none;margin-top:8px"><div class="field"><label>Website address</label><input class="inp mono" id="kWu" placeholder="https://example.com/docs/"></div>
          <div class="grid2"><div class="field"><label>Depth</label><select class="inp" id="kWd"><option value="-1" selected>Whole site – every subpage, down to the deepest level</option><option value="0">Only this page</option><option value="1">1 level (pages linked from here)</option><option value="2">2 levels</option><option value="3">3 levels</option><option value="5">5 levels</option></select></div>
          <div class="field"><label>Maximum pages</label><input class="inp" id="kWm" type="number" min="1" step="100" value="3000"></div></div>
          <div class="faint" style="font-size:12px;margin-bottom:8px">Crawls every page below the address (same site, under that path – e.g. /docs/…) using the links and the site's sitemap.xml, including PDF/DOCX attachments. Respects robots.txt. A refresh only re-processes pages that changed.</div>
          <div class="btns"><button class="btn sm pri" id="kWgo">Crawl and index</button><button class="btn sm ghost" id="kWx">Cancel</button></div></div>
        <div class="btns"><button class="btn sm" id="kIdx">${icon("refresh", 14)} Refresh</button><button class="btn sm ghost" id="kFull">Full re-index</button>
          <span class="faint" data-live="last"></span></div><div data-live="errors"></div>
        ${c.outdated && !c.task ? `<div class="note" style="margin-top:8px">This version of Flintbox reads documents better and finds more in them. <a href="#" id="kNew">Rebuild this knowledge base</a> once to use it.</div>` : ""}<div style="margin-top:8px"><label class="switch" title="Flintbox notices when files in the folders, drives or files above change and re-indexes only those – new files are added, deleted ones removed. Websites are not watched; refresh them by hand."><input type="checkbox" id="kWatch" ${c.watch ? "checked" : ""}><span class="tr"></span>Watch for changes and update automatically</label>
          <div class="faint" style="font-size:12px;margin-top:3px" data-live="watch"></div></div><div data-live="prog"></div></div>
      <div class="sec"><h4>Ask this knowledge base <span class="faint" style="font-weight:400">· ${esc(S.cfg?.active?.model || S.cfg?.active?.provider || "no model")}</span></h4><div class="row" style="gap:6px"><input class="inp" id="kQ" placeholder="Ask something about the documents…"><button class="btn sm pri" id="kAsk" title="Opens a chat: the model reasons, searches this knowledge base (and the web) and answers with sources">Ask in chat</button><button class="btn sm" id="kGo" title="Only the relevant excerpts, without a model">Search</button></div><div id="kAns"></div><div id="kRes"></div></div>
      <div class="sec"><div class="faint">In the Flintbox agent chat you can attach this knowledge base to a conversation on the <b>Context</b> tab of the right panel. <a href="#" id="kOpenFlintbox">Open Flintbox</a></div></div>
      <div class="sec" data-live="docs"></div>`;
    live(d, c);
    d.querySelector("#kGraph")?.addEventListener("click", () => window.Graph.open(id));
    const src = d.querySelector("#kSrc");
    if (!c.sources.length) src.innerHTML = '<span class="faint">No sources.</span>';
    const webInfo = s => {
      if (!/^https?:\/\//.test(s)) return "";
      const o = (c.web || {})[s] || { depth: -1, max: 3000 };
      let u; try { u = new URL(s); } catch { return ' <span class="badge err">not a web address</span>'; }
      const pre = u.origin + (/\.[^/]*$/.test(u.pathname) ? u.pathname.replace(/[^/]*$/, "") : u.pathname.replace(/\/?$/, "/"));
      const n = c.docs.filter(x => x.path === s || x.path.replace("://www.", "://").startsWith(pre.replace("://www.", "://"))).length;
      return ` <span class="badge">${o.depth < 0 ? "whole site" : o.depth === 0 ? "1 page" : o.depth + " levels"} · ${n} pages${o.depth !== 0 ? ` (max ${o.max})` : ""}</span>`;
    };
    for (const s of c.sources) {
      const row = el("div", "kitem", `<span title="${esc(s)}">${esc(s)}${webInfo(s)}</span><button class="ibtn" style="width:22px;height:22px">${icon("x", 13)}</button>`);
      row.querySelector("button").onclick = async () => { await api(`/api/rag/collections/${id}/sources`, { method: "POST", body: { remove: [s] } }); load(); };
      src.append(row);
    }
    const addSrc = async paths => { if (!paths.length) return; await api(`/api/rag/collections/${id}/sources`, { method: "POST", body: { add: paths } }); toast("Added – indexing starts"); changed(); };
    d.querySelector("#kFiles").onclick = async e => { e.preventDefault(); const r = await api("/api/pick-files", { method: "POST", body: {} }); addSrc(r.paths || []); };
    d.querySelector("#kFolder").onclick = async e => { e.preventDefault(); const r = await api("/api/pick-folder", { method: "POST", body: {} }); if (r.path) addSrc([r.path]); };
    d.querySelector("#kNas").onclick = e => { e.preventDefault(); d.querySelector("#kNet").style.display = ""; d.querySelector("#kNp").focus(); };
    d.querySelector("#kNx").onclick = () => { d.querySelector("#kNet").style.display = "none"; };
    const addNas = async () => { const p = await netFolder(d.querySelector("#kNp"), d.querySelector("#kNgo"), d.querySelector("#kNo")); if (p) { d.querySelector("#kNp").value = ""; await addSrc([p]); } };
    d.querySelector("#kNgo").onclick = addNas;
    d.querySelector("#kNp").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); addNas(); } };
    d.querySelector("#kUrl").onclick = e => { e.preventDefault(); d.querySelector("#kWeb").style.display = ""; d.querySelector("#kWu").focus(); };
    d.querySelector("#kWx").onclick = () => d.querySelector("#kWeb").style.display = "none";
    d.querySelector("#kWgo").onclick = async () => {
      if (!d.querySelector("#kWu").value.trim()) return;
      const u = webAddress(d.querySelector("#kWu").value); if (!u) return toast("This is not a web address");
      await api(`/api/rag/collections/${id}/sources`, { method: "POST", body: { add: [u], web: { depth: +d.querySelector("#kWd").value, max: Math.max(1, +d.querySelector("#kWm").value || 3000) } } });
      toast("Crawling the website"); changed();
    };
    const drop = d.querySelector("#kDrop");
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("on"); };
    drop.ondragleave = () => drop.classList.remove("on");
    drop.ondrop = async e => {
      e.preventDefault(); drop.classList.remove("on");
      const folders = [...e.dataTransfer.items || []].map(i => i.webkitGetAsEntry?.()).filter(x => x?.isDirectory).map(x => x.name);
      const files = [...e.dataTransfer.files].filter(f => !folders.includes(f.name)), bad = [];
      if (folders.length) toast(`Folders cannot be dropped here. Use "folder" to add ${folders.join(", ")}; then changes in it are found too.`, 9000);
      if (!files.length) return;
      for (const f of files) {
        try {
          const data = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => rej(r.error); r.readAsDataURL(f); });
          await api(`/api/rag/collections/${id}/upload`, { method: "POST", body: { name: f.name, data } });
        } catch (er) { bad.push(`${f.name}: ${er?.message || "cannot be read"}`); }
      }
      if (bad.length) toast(bad.join("\n"), 9000);
      if (bad.length < files.length) { await api(`/api/rag/collections/${id}/index`, { method: "POST" }); toast(`${files.length - bad.length} files uploaded – indexing starts`); }
      load();
    };
    d.querySelector("#kIdx").onclick = async () => { await api(`/api/rag/collections/${id}/index`, { method: "POST" }); load(); };
    d.querySelector("#kNew")?.addEventListener("click", e => { e.preventDefault(); d.querySelector("#kFull").click(); });
    d.querySelector("#kFull").onclick = async () => { await api(`/api/rag/collections/${id}/index`, { method: "POST", body: { full: true } }); load(); };
    d.querySelector("#kWatch").onchange = async e => {
      await api(`/api/rag/collections/${id}`, { method: "PATCH", body: { watch: e.target.checked } });
      toast(e.target.checked ? "Watching – changed files are re-indexed automatically" : "No longer watching"); load();
    };
    d.querySelector("#kDesc").onchange = e => api(`/api/rag/collections/${id}`, { method: "PATCH", body: { description: e.target.value } }).then(load);
    d.querySelector("#kEmb").onchange = async e => {
      const [p, m] = e.target.value ? e.target.value.split("::") : ["", ""];
      await api(`/api/rag/collections/${id}`, { method: "PATCH", body: { embed_provider: p, embed_model: m } });
      if (c.sources.length) { await api(`/api/rag/collections/${id}/index`, { method: "POST" }); toast("Search mode changed – re-indexing"); }
      load();
    };
    const pictures = async set => {
      try { await api(`/api/rag/collections/${id}`, { method: "PATCH", body: set }); } catch (e) { toast(e.message); return; }
      if (c.sources.length) { await api(`/api/rag/collections/${id}/index`, { method: "POST" }); toast("Changed – re-indexing"); }
      changed();
    };
    d.querySelector("#kPic").onchange = e => {
      if (e.target.value !== "describe" && c.pictures === "describe" && c.n_docs && !confirm("The descriptions of the pictures are removed from this knowledge base. Describing them again takes as long as the first time.")) {
        e.target.value = "describe"; return;
      }
      d.querySelector("#kEye").style.display = e.target.value === "describe" ? "" : "none";
      if (e.target.value !== "describe") return pictures({ pictures: e.target.value });  // describing starts with its own button
    };
    d.querySelector("#kEyeGo").onclick = () => {
      const [p, m] = d.querySelector("#kEyeM").value.split("::");
      if (!m) return toast("Choose the model that describes the pictures");
      return pictures({ pictures: "describe", vision_provider: p, vision_model: m, vision_lang: d.querySelector("#kEyeL").value });
    };
    const hitsHtml = hits => hits.map((h, i) => `<div class="hit"><div class="faint">[${i + 1}] <b>${esc(h.title)}</b> · part ${h.part}/${h.parts}</div><div class="txt">${esc(h.text.slice(0, 420))}${h.text.length > 420 ? "…" : ""}</div></div>`).join("");
    const ask = async () => {
      const q = d.querySelector("#kQ").value.trim(); if (!q) return;
      S.ragSel = [id];
      await newSession({ collections: [id] });
      input.value = q; autosize(); submit();
    };
    d.querySelector("#kAsk").onclick = ask;
    d.querySelector("#kOpenFlintbox")?.addEventListener("click", e => { e.preventDefault(); launchApp("core"); });
    const go = async () => {
      const q = d.querySelector("#kQ").value.trim(); if (!q) return;
      d.querySelector("#kAns").innerHTML = "";
      const res = d.querySelector("#kRes"); res.innerHTML = '<div class="faint">Searching…</div>';
      const hits = await api("/api/rag/search", { method: "POST", body: { query: q, collections: [id], k: 5 } }).catch(e => (res.innerHTML = `<div class="errbox">${esc(e.message)}</div>`, null));
      if (!hits) return;
      res.innerHTML = hits.length ? hitsHtml(hits) : '<div class="faint">No results.</div>';
    };
    d.querySelector("#kGo").onclick = go;
    d.querySelector("#kQ").onkeydown = e => { if (e.key === "Enter") ask(); };
    d.querySelector("#kUse")?.addEventListener("click", async () => {
      if (!S.sid) await newSession();
      const cur = new Set(S.session.meta.collections || []); cur.add(id);
      S.session = await api(`/api/sessions/${S.sid}`, { method: "PATCH", body: { meta: { collections: [...cur] } } });
      showView("chat"); toast(`“${c.name}” attached to this conversation`);
    });
    d.querySelector("#kDel").onclick = async () => { if (!confirm(`Delete the knowledge base “${c.name}”? Your original files stay; only the index is deleted.`)) return; await api(`/api/rag/collections/${id}`, { method: "DELETE" }); K.sel = null; d.style.display = "none"; load(); };
  }

  function create() {
    const { body, close } = modal(`<h2>New knowledge base</h2><p class="lead">Give it a name and sources – Flintbox splits and indexes them. The original files stay where they are.</p>
      <div class="field"><label>Name</label><input class="inp" id="nName" placeholder="e.g. Project documentation"></div>
      <div class="field"><label>Description (optional)</label><input class="inp" id="nDesc"></div>
      <div class="field"><label>Search mode</label><select class="inp" id="nEmb">${embOptions((() => { for (const p of S.cfg.providers) for (const m of p.models || []) if (EMB_RE.test(m)) return `${p.id}::${m}`; return ""; })())}</select></div>
      <div class="field"><label>Sources</label><div id="nSrc" class="srclist"><span class="faint">You can add them later too.</span></div>
        <div class="btns"><button class="btn sm" id="nFolder">${icon("folder", 14)} Folder…</button><button class="btn sm" id="nFiles">${icon("file", 14)} Files…</button><input class="inp mono" id="nUrl" placeholder="or a website: https://… (with every subpage)" style="flex:1;min-width:200px"><button class="btn sm" id="nUrlAdd">${icon("globe", 14)} Add</button></div>
        <div class="btns"><input class="inp mono" id="nNet" aria-label="Folder on a NAS or another computer" placeholder="or a folder on a NAS: \\\\NAS\\documents" spellcheck="false" style="flex:1;min-width:200px"><button class="btn sm" id="nNetAdd">${icon("server", 14)} Add</button></div><div id="nNetOut" class="faint" role="status"></div></div>
      <button class="btn pri" id="nGo">Create and index</button>`, null, true);
    const srcs = [];
    const draw = () => { const b = body.querySelector("#nSrc"); b.innerHTML = srcs.length ? "" : '<span class="faint">You can add them later too.</span>'; srcs.forEach(s => b.append(el("div", "kitem", `<span title="${esc(s)}">${esc(s)}</span>`))); };
    body.querySelector("#nFolder").onclick = async () => { const r = await api("/api/pick-folder", { method: "POST", body: {} }); if (r.path) { srcs.push(r.path); draw(); } };
    body.querySelector("#nFiles").onclick = async () => { const r = await api("/api/pick-files", { method: "POST", body: {} }); srcs.push(...(r.paths || [])); draw(); };
    const addUrl = () => {  // true when nothing is left to add
      const f = body.querySelector("#nUrl"), u = webAddress(f.value); if (!f.value.trim()) return true;
      if (!u) { toast("This is not a web address"); return false; }
      srcs.push(u); f.value = ""; draw(); return true;
    };
    body.querySelector("#nUrlAdd").onclick = addUrl;
    const addNet = async () => {  // the same for a folder in the network
      const f = body.querySelector("#nNet"); if (!f.value.trim()) return true;
      const p = await netFolder(f, body.querySelector("#nNetAdd"), body.querySelector("#nNetOut")); if (!p) return false;
      if (!srcs.includes(p)) srcs.push(p);
      f.value = ""; draw(); return true;
    };
    body.querySelector("#nNetAdd").onclick = addNet;
    body.querySelector("#nNet").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); addNet(); } };
    body.querySelector("#nGo").onclick = async () => {
      const name = body.querySelector("#nName").value.trim(); if (!name) return toast("Give it a name");
      if (!addUrl() || !await addNet()) return;  // an address that was typed but not added
      const [p, m] = body.querySelector("#nEmb").value ? body.querySelector("#nEmb").value.split("::") : ["", ""];
      const c = await api("/api/rag/collections", { method: "POST", body: { name, description: body.querySelector("#nDesc").value, embed_provider: p, embed_model: m, sources: srcs } });
      close(); K.sel = c.id; load();
    };
  }

  return { render };
})();
