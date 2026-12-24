// The knowledge graph of a knowledge base (flintbox/graph.py): its terms, grouped into topics, and what appears together.
// Every topic is an area of its own with its name, so the colour is never the only sign of it.
window.Graph = (() => {
  const G = { cid: "", limit: 0, doc: "", data: null, sel: null, group: null, q: "", at: { x: 0, y: 0, k: 1 } };
  const NS = "http://www.w3.org/2000/svg", FONT = 12.5;
  const root = () => $("#graphRoot");
  const colour = g => g < 0 ? "var(--g0)" : `var(--g${g + 1})`;

  // ---------------- layout: the same graph always looks the same ----------------
  // moves overlapping boxes {x, y, w, h} apart, the short way; the most important ones, which are first, hardly move
  function separate(boxes, rounds = 60, gap = 6) {
    for (let r = 0; r < rounds; r++) {
      let hit = false;
      for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i], b = boxes[j], dx = b.x - a.x, dy = b.y - a.y;
        const ox = (a.w + b.w) / 2 + gap - Math.abs(dx), oy = (a.h + b.h) / 2 + gap - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        hit = true;
        if (oy < ox) { const s = (dy < 0 ? -1 : 1) * oy; a.y -= s * .35; b.y += s * .65; }
        else { const s = (dx < 0 ? -1 : 1) * ox; a.x -= s * .35; b.x += s * .65; }
      }
      if (!hit) break;
    }
    return boxes;
  }

  // puts the areas {group, w, h} into rows: connected ones side by side, in the division that fills the window best
  function pack(areas, ties, view, gap = 22) {
    const tie = (a, b) => ties.reduce((s, [x, y, v]) => s + (x === a.group && y === b.group || x === b.group && y === a.group ? v : 0), 0);
    const left = [...areas], line = left.splice(0, 1);
    while (left.length) { const last = line[line.length - 1]; left.sort((a, b) => tie(last, b) - tie(last, a) || a.group - b.group); line.push(left.shift()); }
    let best = null;
    for (let cuts = 0; cuts < 1 << (line.length - 1); cuts++) {
      const rows = [[]];
      line.forEach((a, i) => { rows[rows.length - 1].push(a); if (cuts >> i & 1) rows.push([]); });
      const w = Math.max(...rows.map(r => r.reduce((s, a) => s + a.w + gap, -gap))), h = rows.reduce((s, r) => s + Math.max(...r.map(a => a.h)) + gap, -gap);
      const k = Math.min(view.w / w, view.h / h);
      if (!best || k > best.k + 1e-9) best = { k, rows, w, h };
    }
    let y = -best.h / 2;
    for (const r of best.rows) {
      const w = r.reduce((s, a) => s + a.w, 0), h = Math.max(...r.map(a => a.h)), room = Math.min(gap * 4, r.length > 1 ? (best.w - w) / (r.length - 1) : 0);
      let x = -(w + room * (r.length - 1)) / 2;
      for (const a of r) { a.x = x + a.w / 2; a.y = y + h / 2; x += a.w + room; }
      y += h + gap;
    }
  }

  // nodes get x, y and r; returns the areas [{group, x, y, r}]. measure(text, size): the width of a label
  function layout(nodes, edges, measure, view = { w: 1100, h: 720 }) {
    const most = Math.max(...nodes.map(n => n.passages), 1), by = new Map(nodes.map(n => [n.id, n]));
    const degree = new Map();
    for (const e of edges) for (const k of [e.a, e.b]) degree.set(k, (degree.get(k) || 0) + e.strength);
    for (const n of nodes) {
      n.r = 5 + 9 * Math.sqrt(n.passages / most); n.size = FONT + 2.5 * Math.sqrt(n.passages / most);
      n.w = Math.max(2 * n.r, measure(n.label, n.size)) + 4; n.h = 2 * n.r + n.size + 7;
    }
    const areas = [];
    for (const g of [...new Set(nodes.map(n => n.group))].sort((a, b) => a - b)) {
      const mine = nodes.filter(n => n.group === g).sort((a, b) => (degree.get(b.id) || 0) - (degree.get(a.id) || 0));
      const inner = edges.filter(e => by.get(e.a).group === g && by.get(e.b).group === g);
      mine.forEach((n, i) => { const t = i * 2.39996, d = 40 * Math.sqrt(i); n.x = Math.cos(t) * d * 1.25; n.y = Math.sin(t) * d * .85; });
      for (let step = 0, heat = 1; step < 160; step++, heat *= .975) {
        for (const n of mine) { n.fx = -n.x * .035; n.fy = -n.y * .06; }
        for (let i = 0; i < mine.length; i++) for (let j = i + 1; j < mine.length; j++) {
          const a = mine[i], b = mine[j], dx = b.x - a.x || .1, dy = b.y - a.y || .1, d2 = dx * dx + dy * dy, f = 520 / d2;
          a.fx -= dx * f; a.fy -= dy * f; b.fx += dx * f; b.fy += dy * f;
        }
        for (const e of inner) {
          const a = by.get(e.a), b = by.get(e.b), dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, f = (d - 58) / d * .06;
          a.fx += dx * f; a.fy += dy * f; b.fx -= dx * f; b.fy -= dy * f;
        }
        for (const n of mine) { const m = Math.hypot(n.fx, n.fy), c = Math.min(m, 14 * heat) / (m || 1); n.x += n.fx * c; n.y += n.fy * c; }
        if (step % 20 === 19) separate(mine, 4);
      }
      separate(mine, 200);
      const x0 = Math.min(...mine.map(n => n.x - n.w / 2)), x1 = Math.max(...mine.map(n => n.x + n.w / 2));
      const y0 = Math.min(...mine.map(n => n.y - n.h / 2)), y1 = Math.max(...mine.map(n => n.y + n.h / 2));
      areas.push({ group: g, mine, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w: Math.max(x1 - x0 + 40, 150), h: y1 - y0 + 58 });
    }
    pack(areas, edges.map(e => [by.get(e.a).group, by.get(e.b).group, e.strength]).filter(([a, b]) => a !== b), view);
    for (const a of areas) for (const n of a.mine) { n.x += a.x - a.cx; n.y += a.y - a.cy + 11; }
    return areas;
  }

  // Seen from afar the labels keep a readable size, and where they no longer fit the more frequent term keeps its own.
  // Returns the scale of the letters and the ids whose label is shown at zoom k.
  const LEAST = 11;
  function labels(nodes, k, blocked = []) {
    const scale = Math.max(1, LEAST / (FONT * k)), taken = [...blocked], shown = new Set();
    for (const n of [...nodes].sort((a, b) => b.passages - a.passages || (a.id < b.id ? -1 : 1))) {
      const w = (n.w - 4) * scale, top = n.y - (n.size + 7) / 2 + n.r, box = { x0: n.x - w / 2, x1: n.x + w / 2, y0: top + 2, y1: top + n.size * scale + 3 };
      if (scale > 1 && taken.some(t => box.x0 < t.x1 + 4 && t.x0 < box.x1 + 4 && box.y0 < t.y1 && t.y0 < box.y1)) continue;
      taken.push(box); shown.add(n.id);
    }
    return { scale, shown };
  }

  // ---------------- page ----------------
  async function open(cid) { if (cid !== G.cid) Object.assign(G, { cid, data: null, sel: null, group: null, doc: "", q: "", limit: 0 }); showView("graph"); }

  async function render() {
    const r = root(), list = (await api("/api/rag/collections")).filter(c => c.n_chunks);
    if (!list.length) { r.innerHTML = `<div class="gempty"><h1>Knowledge graph</h1><p class="lead">It shows what your documents are about and how it is connected. Index a knowledge base first.</p><button class="btn pri" id="gToKb">Knowledge bases</button></div>`; $("#gToKb").onclick = () => showView("knowledge"); return; }
    if (!list.some(c => c.id === G.cid)) Object.assign(G, { cid: list[list.length - 1].id, data: null, sel: null, group: null, doc: "" });
    r.innerHTML = `<div class="gbar"><h1>Knowledge graph</h1>
        <select class="inp" id="gColl" aria-label="Knowledge base">${list.map(c => `<option value="${esc(c.id)}" ${c.id === G.cid ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
        <select class="inp" id="gDoc" aria-label="Document"></select>
        <div class="searchbox">${icon("search", 15)}<input class="inp" id="gQ" placeholder="Find a term" value="${esc(G.q)}"></div>
        <select class="inp" id="gLimit" aria-label="Detail"><option value="40">Main terms</option><option value="80">More terms</option><option value="140">Many terms</option></select></div>
      <div class="gmain"><div class="gstage" id="gStage"><div class="muted gwait">Reading the passages…</div></div><aside class="gside" id="gSide"></aside></div>`;
    $("#gColl").onchange = e => { Object.assign(G, { cid: e.target.value, data: null, sel: null, group: null, doc: "", limit: 0 }); load(); };
    $("#gLimit").onchange = e => { Object.assign(G, { limit: +e.target.value, data: null, sel: null, group: null }); load(); };
    $("#gDoc").onchange = e => { G.doc = e.target.value; G.sel = G.group = null; paint(); side(); };
    $("#gQ").oninput = e => { G.q = e.target.value; paint(); };
    $("#gQ").onkeydown = e => { if (e.key === "Enter") { const n = G.data?.nodes.find(match); if (n) select(n.id, true); } };
    await load();
  }

  async function load() {
    const cid = G.cid, stage = $("#gStage");
    try {
      const d = await api(`/api/rag/graph/${encodeURIComponent(cid)}?limit=${G.limit}`);
      if (cid !== G.cid || !stage.isConnected) return;
      G.data = d; G.limit = d.limit;
    } catch (e) { stage.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    $("#gLimit").value = G.limit;
    $("#gDoc").innerHTML = `<option value="">All documents</option>` + G.data.docs.map(d => `<option value="${d.id}" ${String(d.id) === G.doc ? "selected" : ""}>${esc(d.title)}</option>`).join("");
    if (G.data.nodes.length < 3) { stage.innerHTML = `<div class="muted gwait">Too little text for a graph: it needs terms that come up more than once.</div>`; $("#gSide").innerHTML = ""; return; }
    side(); draw();
  }

  const svg = (name, at = {}, parent) => { const e = document.createElementNS(NS, name); for (const [k, v] of Object.entries(at)) e.setAttribute(k, v); parent?.append(e); return e; };

  function draw() {
    const d = G.data, stage = $("#gStage"), pen = document.createElement("canvas").getContext("2d"), font = getComputedStyle(document.body).fontFamily;
    const areas = layout(d.nodes, d.edges, (t, size) => { pen.font = `500 ${size}px ${font}`; return pen.measureText(t).width; }, { w: stage.clientWidth, h: stage.clientHeight });
    stage.innerHTML = `<div class="gzoom"><button class="ibtn" data-z="1.3" title="Zoom in">${icon("plus", 15)}</button><button class="ibtn" data-z="0.77" title="Zoom out">−</button><button class="ibtn" data-z="0" title="Show everything">${icon("fit", 15)}</button></div>`;
    const s = svg("svg", { role: "group", "aria-label": `Knowledge graph of ${d.name}: ${d.nodes.length} terms in ${d.groups.length} topics` }, stage), world = svg("g", { class: "gworld" }, s);
    G.svg = s; G.world = world; G.el = new Map(); G.lines = []; G.areas = areas; G.over = null; G.scale = 0;
    const back = svg("g", {}, world), lines = svg("g", {}, world), dots = svg("g", {}, world), by = new Map(d.nodes.map(n => [n.id, n]));
    for (const a of areas) {
      const g = d.groups.find(x => x.id === a.group);
      const box = svg("g", { class: "garea", style: `--c:${colour(a.group)}` }, back);
      svg("rect", { x: a.x - a.w / 2, y: a.y - a.h / 2, width: a.w, height: a.h, rx: 30 }, box);
      const t = svg("text", { x: a.x - a.w / 2 + 20, y: a.y - a.h / 2 + 24 }, box); t.textContent = g ? g.name.split(" · ")[0] : "Other"; a.title = t;
      if (g) { box.style.cursor = "pointer"; box.onclick = e => { e.stopPropagation(); if (!G.moved) focusGroup(g.id); }; }
      a.el = box;
    }
    for (const e of d.edges) {
      const a = by.get(e.a), b = by.get(e.b), same = a.group === b.group;
      const l = svg("line", { x1: a.x, y1: a.dotY = a.y - (a.size + 7) / 2, x2: b.x, y2: b.dotY = b.y - (b.size + 7) / 2, class: "gline" + (same ? " in" : ""), style: `--c:${colour(a.group)}`, "stroke-width": (.8 + Math.min(2, e.strength * .6)).toFixed(2) }, lines);
      G.lines.push({ e, l });
    }
    for (const n of d.nodes) {
      const cy = n.y - (n.size + 7) / 2;
      const g = svg("g", { class: "gnode", tabindex: 0, role: "button", "aria-label": `${n.label}: ${n.passages} passages`, style: `--c:${colour(n.group)}` }, dots);
      svg("rect", { x: n.x - n.w / 2, y: n.y - n.h / 2, width: n.w, height: n.h, fill: "transparent" }, g);
      svg("circle", { cx: n.x, cy, r: n.r.toFixed(1) }, g);
      const t = svg("text", { x: n.x, y: cy + n.r + n.size + 1, "font-size": n.size.toFixed(1) }, g); t.textContent = n.label;
      g.onpointerenter = () => { G.over = n.id; paint(); }; g.onpointerleave = () => { G.over = null; paint(); };
      g.onclick = e => { e.stopPropagation(); if (!G.moved) select(n.id); };
      g.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(n.id); } };
      G.el.set(n.id, g);
    }
    stage.querySelectorAll("[data-z]").forEach(b => b.onclick = () => +b.dataset.z ? zoom(+b.dataset.z) : fit(true));
    s.onclick = () => { if (!G.moved) select(null); };
    s.onpointerdown = e => { if (e.button) return; G.drag = { x: e.clientX, y: e.clientY, ax: G.at.x, ay: G.at.y }; G.moved = false; };
    s.onpointermove = e => {
      if (!G.drag) return;
      const dx = e.clientX - G.drag.x, dy = e.clientY - G.drag.y;
      if (!G.moved && Math.hypot(dx, dy) < 4) return;
      if (!G.moved) { G.moved = true; s.setPointerCapture(e.pointerId); }
      G.at.x = G.drag.ax + dx; G.at.y = G.drag.ay + dy; place();
    };
    s.onpointerup = s.onpointercancel = () => { G.drag = null; };
    s.addEventListener("wheel", e => { e.preventDefault(); const r = s.getBoundingClientRect(); zoom(Math.exp(-e.deltaY * .0015), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
    fit(); paint();
  }

  // ---------------- view ----------------
  function place(smooth) { G.world.style.transition = smooth ? "transform .35s ease" : ""; G.world.style.transform = `translate(${G.at.x}px, ${G.at.y}px) scale(${G.at.k})`; relabel(); }
  function relabel() {
    const s = Math.max(1, LEAST / (FONT * G.at.k)); if (Math.abs(s - G.scale) < .01) return; G.scale = s;
    const blocked = [];
    for (const a of G.areas) {
      const x = a.x - a.w / 2 + 20, y = a.y - a.h / 2 + 12 + 12 * s;
      a.title.setAttribute("y", y); a.title.style.fontSize = 13 * s + "px";
      blocked.push({ x0: x, x1: x + a.title.textContent.length * 6.6 * s, y0: y - 11 * s, y1: y + 3 * s });
    }
    const { scale, shown } = labels(G.data.nodes, G.at.k, blocked);
    for (const n of G.data.nodes) {
      const g = G.el.get(n.id), t = g.querySelector("text"), size = n.size * scale;
      t.setAttribute("font-size", size.toFixed(1)); t.setAttribute("y", n.y - (n.size + 7) / 2 + n.r + size + 1); g.classList.toggle("quiet", !shown.has(n.id));
    }
  }
  function zoom(f, x, y) {
    const r = G.svg.getBoundingClientRect(), smooth = x == null; x ??= r.width / 2; y ??= r.height / 2;
    const k = Math.max(.25, Math.min(4, G.at.k * f)); f = k / G.at.k;
    G.at = { x: x - (x - G.at.x) * f, y: y - (y - G.at.y) * f, k }; place(smooth);
  }
  function fit(smooth, areas = G.areas) {
    const r = G.svg.getBoundingClientRect(); if (!r.width) return;
    const x0 = Math.min(...areas.map(a => a.x - a.w / 2)), x1 = Math.max(...areas.map(a => a.x + a.w / 2)), y0 = Math.min(...areas.map(a => a.y - a.h / 2)), y1 = Math.max(...areas.map(a => a.y + a.h / 2));
    const k = Math.min((r.width - 36) / (x1 - x0), (r.height - 36) / (y1 - y0), 1.7);
    G.at = { x: r.width / 2 - (x0 + x1) / 2 * k, y: r.height / 2 - (y0 + y1) / 2 * k, k }; place(smooth);
  }

  const match = n => G.q.trim().length > 1 && n.label.toLowerCase().includes(G.q.trim().toLowerCase());
  const neighbours = id => new Set(G.data.edges.filter(e => e.a === id || e.b === id).map(e => e.a === id ? e.b : e.a));
  // what stands out: the term under the pointer or the chosen one with its connections, else what was searched or filtered
  function paint() {
    const d = G.data; if (!d || !G.el) return;
    const id = G.over || G.sel, near = id ? neighbours(id) : null, any = G.q.trim().length > 1;
    const on = n => id ? n.id === id || near.has(n.id) : any ? match(n) : G.group != null ? n.group === G.group : G.doc ? n.docs.includes(+G.doc) : true;
    for (const n of d.nodes) { const c = G.el.get(n.id).classList; c.toggle("dim", !on(n)); c.toggle("sel", n.id === id); c.toggle("named", !!(id || any) && on(n)); }
    const seen = new Map(d.nodes.map(n => [n.id, on(n)])), all = !id && !any && G.group == null && !G.doc;
    for (const { e, l } of G.lines) { const hit = id ? e.a === id || e.b === id : all || seen.get(e.a) && seen.get(e.b); l.classList.toggle("hot", !!id && hit); l.classList.toggle("dim", !hit); }
    for (const a of G.areas) a.el.classList.toggle("dim", !all && !a.mine.some(on));
  }

  function select(id, look) {
    G.sel = id; if (id) G.group = null; else G.group = null;
    if (id && look) { const n = G.data.nodes.find(x => x.id === id), r = G.svg.getBoundingClientRect(); G.at.k = Math.max(G.at.k, 1); G.at.x = r.width / 2 - n.x * G.at.k; G.at.y = r.height / 2 - n.y * G.at.k; place(true); }
    paint(); side();
  }
  function focusGroup(g) { G.sel = null; G.group = G.group === g ? null : g; paint(); side(); fit(true, G.group == null ? G.areas : G.areas.filter(a => a.group === g)); }

  // ---------------- the panel ----------------
  const dot = g => `<i class="gdot" style="background:${colour(g)}"></i>`;
  function side() {
    const d = G.data, box = $("#gSide"), n = G.sel && d.nodes.find(x => x.id === G.sel);
    if (n) return term(box, n);
    const shown = x => !G.doc || x.docs.includes(+G.doc);
    const rest = d.nodes.filter(x => x.group < 0);
    box.innerHTML = `<p class="muted">${d.nodes.length} terms from ${d.read < d.chunks ? `${d.read.toLocaleString("en-US")} of ${d.chunks.toLocaleString("en-US")}` : d.chunks.toLocaleString("en-US")} passages. A line connects terms that appear in the same passages.</p><h4>Topics</h4>`;
    for (const g of [...d.groups, ...(rest.length ? [{ id: -1, name: "Other", size: rest.length }] : [])]) {
      const mine = d.nodes.filter(x => x.group === g.id && shown(x)); if (!mine.length) continue;
      const e = el("details", "gtopic", `<summary>${dot(g.id)}<span class="grow">${esc(g.name)}</span><span class="faint">${mine.length}</span></summary><div class="gterms"></div>`);
      e.open = G.group === g.id;
      e.querySelector("summary").onclick = ev => { ev.preventDefault(); if (g.id < 0) e.open = !e.open; else focusGroup(g.id); };
      for (const x of mine) { const b = el("button", "chip", esc(x.label)); b.onclick = () => select(x.id, true); e.querySelector(".gterms").append(b); }
      box.append(e);
    }
  }

  async function term(box, n, other) {
    const d = G.data, near = d.edges.filter(e => e.a === n.id || e.b === n.id).sort((a, b) => b.strength - a.strength), docs = new Map(d.docs.map(x => [x.id, x.title]));
    const g = d.groups.find(x => x.id === n.group), of = other && d.nodes.find(x => x.id === other);
    box.innerHTML = `<button class="btn sm ghost gback">← Topics</button><h3>${esc(n.label)}</h3><div class="muted">${dot(n.group)} ${esc(g?.name || "Other")}</div>
      <div class="muted" style="margin-top:6px">${n.passages} passage${n.passages === 1 ? "" : "s"} in ${n.docs.length} document${n.docs.length === 1 ? "" : "s"}</div>
      <button class="btn sm" id="gAsk" style="margin-top:12px">${icon("chat", 14)} Ask about it</button>
      <h4>Appears together with</h4><div class="gterms" id="gNear"></div>
      <h4>${of ? `Passages with ${esc(n.label)} and ${esc(of.label)}` : "Passages"}</h4><div id="gPass"><span class="faint">Loading…</span></div>
      <h4>Documents</h4>${n.docs.slice(0, 12).map(x => `<div class="gdoc">${esc(docs.get(x) || "")}</div>`).join("")}`;
    box.querySelector(".gback").onclick = () => select(null);
    box.querySelector("#gAsk").onclick = async () => { S.ragSel = [G.cid]; await newSession({ collections: [G.cid] }); input.value = of ? `How are “${n.label}” and “${of.label}” connected?` : `What do the documents say about “${n.label}”?`; autosize(); input.focus(); };
    for (const e of near) {
      const x = d.nodes.find(y => y.id === (e.a === n.id ? e.b : e.a)), b = el("button", "chip" + (x.id === other ? " on" : ""), `${dot(x.group)}${esc(x.label)}`);
      b.title = `${e.passages} passage${e.passages === 1 ? "" : "s"} in common; double-click to go there`;
      b.onclick = () => term(box, n, x.id === other ? null : x.id); b.ondblclick = () => select(x.id, true); box.querySelector("#gNear").append(b);
    }
    const p = box.querySelector("#gPass"), key = box.dataset.key = n.id + "|" + (other || "");
    try {
      const hits = await api(`/api/rag/graph/${encodeURIComponent(G.cid)}/passages?limit=${G.limit}&term=${encodeURIComponent(n.id)}&other=${encodeURIComponent(other || "")}`);
      if (!p.isConnected || box.dataset.key !== key) return;
      p.innerHTML = hits.map(h => `<div class="gpass"><div class="faint">${esc(h.title)} · part ${h.part}</div><div>${marked(h.text, [n.id, other])}</div></div>`).join("");
    } catch (e) { if (p.isConnected) p.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
  }

  // a passage around its first mention, with every form of the terms marked
  function marked(text, keys, size = 320) {
    text = text.replace(/^#{1,6}\s+/gm, "").replace(/\s*\n\s*/g, "\n");
    const words = keys.filter(Boolean).flatMap(k => k.split(" ")).map(w => (w.length > 4 ? w.slice(0, -1) : w).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const re = new RegExp(`(?<![\\p{L}\\p{N}])(?:${words.join("|")})[\\p{L}\\p{N}-]*`, "giu");
    const first = Math.max(0, text.search(re)), from = first < 90 ? 0 : text.indexOf(" ", first - 90) + 1, cut = text.slice(from, from + size);
    let out = "", at = 0;
    for (const m of cut.matchAll(re)) { out += esc(cut.slice(at, m.index)) + `<mark>${esc(m[0])}</mark>`; at = m.index + m[0].length; }
    return (from ? "… " : "") + out + esc(cut.slice(at)) + (from + size < text.length ? " …" : "");
  }

  window.addEventListener?.("resize", () => { if (S.view !== "graph" || !G.svg?.isConnected) return; clearTimeout(G.wait); G.wait = setTimeout(() => { draw(); if (G.group != null) fit(false, G.areas.filter(a => a.group === G.group)); }, 150); });
  document.addEventListener?.("keydown", e => { if (e.key === "Escape" && S.view === "graph" && !$("#modalRoot")?.children.length && G.data && (G.sel || G.group != null)) { G.group = null; select(null); fit(true); } });
  return { render, open, layout, separate, pack, labels, marked };
})();
