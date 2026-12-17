// Model inspector: look inside a language model. Live neuron activations for a sentence (tokens x neurons),
// attention patterns per head, and weight maps of every matrix. The model runs in a CPU worker (probe_script.py).
window.Inspect = (() => {
  const I = { src: null, info: null, layer: 0, tab: "live", run: null, lay: {}, mat: null, expert: 0, nview: "top", neuron: null, head: null, text: "", busy: false };
  const root = () => $("#insp");
  const num = n => n >= 1e9 ? (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "K" : String(n);
  const tokTxt = t => t.replace(/\n/g, "⏎").replace(/ /g, "·") || "∅";

  // ---------- colours: dark -> green -> yellow -> orange ----------
  const STOPS = [[0, null], [0.12, [24, 92, 56]], [0.4, [52, 178, 100]], [0.68, [232, 212, 77]], [1, [240, 130, 30]]];
  let BASE = [32, 32, 34];
  function ramp(t) {
    t = Math.max(0, Math.min(1, t));
    for (let k = 1; k < STOPS.length; k++) {
      if (t <= STOPS[k][0]) {
        const [t0, c0] = STOPS[k - 1], [t1, c1] = STOPS[k], f = (t - t0) / (t1 - t0), a = c0 || BASE;
        return [0, 1, 2].map(j => Math.round(a[j] + (c1[j] - a[j]) * f));
      }
    }
    return STOPS[STOPS.length - 1][1];
  }
  const rgb = c => `rgb(${c[0]},${c[1]},${c[2]})`;
  // two channels: hue = how often a neuron fires (green -> orange), lightness = how strongly
  const twoCh = (freq, strength) => `hsl(${Math.round(125 - 95 * Math.min(1, freq))},75%,${Math.round(10 + 52 * Math.min(1, strength))}%)`;
  function baseColour() {
    const v = getComputedStyle(document.documentElement).getPropertyValue("--surface").trim();
    const m = v.match(/^#([0-9a-f]{6})$/i);
    if (m) BASE = [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16));
  }
  const i8 = b => { const s = atob(b), a = new Int8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = (s.charCodeAt(i) << 24) >> 24; return a; };
  const u8 = b => { const s = atob(b), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; };

  function canvas(w, h) {
    const c = el("canvas"), d = window.devicePixelRatio || 1;
    c.width = Math.max(1, Math.round(w * d)); c.height = Math.max(1, Math.round(h * d));
    c.style.width = w + "px"; c.style.height = h + "px";
    const x = c.getContext("2d"); x.scale(d, d); x.imageSmoothingEnabled = false;
    return [c, x];
  }
  let tipEl = null;
  function tip(e, html) {
    if (!tipEl) { tipEl = el("div", "insp-tip"); document.body.append(tipEl); }
    if (!html) { tipEl.style.display = "none"; return; }
    tipEl.innerHTML = html; tipEl.style.display = "block";
    const r = tipEl.getBoundingClientRect();
    tipEl.style.left = Math.min(window.innerWidth - r.width - 8, e.clientX + 14) + "px";
    tipEl.style.top = Math.min(window.innerHeight - r.height - 8, e.clientY + 14) + "px";
  }

  // ---------- what each matrix does, in plain words ----------
  const MAT = [
    [/embed_tokens|token_embd|wte/, "Embedding: one row of numbers per vocabulary token – the model's 'dictionary' of what each token means."],
    [/lm_head|output\.weight/, "Output head: turns the final hidden state into a score for every token of the vocabulary."],
    [/q_proj|attn_q\b|attn_q\./, "Query: what each token is looking for in the earlier tokens."],
    [/k_proj|attn_k\b|attn_k\./, "Key: how each token advertises itself to the others."],
    [/v_proj|attn_v\b|attn_v\./, "Value: the information a token hands over when another token attends to it."],
    [/o_proj|attn_output/, "Attention output: mixes what the heads found back into the token's hidden state."],
    [/qkv/, "Query, key and value (and a gate) in one matrix."],
    [/gate_proj|ffn_gate(?!_inp)/, "FFN gate: decides how much each FFN neuron opens for this token. Rows = neurons."],
    [/up_proj|ffn_up/, "FFN up: each row is one FFN neuron reading the token's hidden state."],
    [/down_proj|ffn_down/, "FFN down: each column is one FFN neuron writing its result back – much of the model's knowledge lives here."],
    [/ffn_gate_inp|router|\.gate\.weight/, "Router: chooses which experts handle each token (mixture of experts)."],
    [/in_proj|ssm_in/, "Linear attention input: builds the keys, values and gates of the running memory (Gated DeltaNet)."],
    [/out_proj|ssm_out/, "Linear attention output: reads the running memory back into the hidden state."],
    [/conv1d|ssm_conv/, "Short convolution: mixes each token with its 3 previous neighbours."],
    [/hc_/, "Hyper-connections: learned mixing of several parallel residual streams."],
  ];
  const matDesc = n => (MAT.find(([r]) => r.test(n)) || [0, "A weight matrix of this layer."])[1];

  // ---------- page ----------
  async function render() {
    const r = root();
    baseColour();
    if (!r.dataset.init) {
      r.dataset.init = 1;
      r.innerHTML = `<h1>Model inspector</h1>
        <p class="lead">Look inside a language model. Type a sentence and watch which neurons light up for each token, see which earlier words each attention head looks at, and view every weight matrix as a heat map. Runs on the CPU, so it never disturbs a training run.</p>
        <div class="card" id="ipSrc"></div><div id="ipModel"></div>`;
    }
    drawSrc();
  }

  async function drawSrc() {
    const box = $("#ipSrc");
    box.innerHTML = `<div class="faint">Looking for models…</div>`;
    const s = await api("/api/probe/sources").catch(e => ({ items: [], err: e.message }));
    if (s.env === false) { box.innerHTML = `<div class="note">The inspector uses the training environment. Install it first (LLM Builder → Hardware, or Flintbox LoRA → Training).</div>`; return; }
    const groups = {};
    s.items.forEach((x, k) => (groups[x.group] = groups[x.group] || []).push([k, x]));
    const cur = I.src?.path || s.opened?.path || "";
    box.innerHTML = `<div class="row" style="gap:8px;flex-wrap:wrap"><b>Model</b>
        <select class="inp grow" id="ipSel" style="min-width:260px"><option value="">Choose a model…</option>${Object.entries(groups).map(([g, xs]) => `<optgroup label="${esc(g)}">${xs.map(([k, x]) => `<option value="${k}" ${x.path === cur ? "selected" : ""}>${esc(x.label)}</option>`).join("")}</optgroup>`).join("")}</select>
        <button class="btn sm" id="ipFile">${icon("file", 13)} GGUF file…</button><button class="btn sm" id="ipDir">${icon("folder", 13)} Model folder…</button></div>
      <div class="faint" style="margin-top:6px">Hugging Face models (a folder with config.json + safetensors – built models, downloaded models) support everything. GGUF files (Ollama, llama.cpp – even huge ones) can be shown as weights only.</div>`;
    $("#ipSel").onchange = e => { const x = s.items[+e.target.value]; if (x) open(x.path, x.label); };
    $("#ipFile").onclick = async () => { const r = await api("/api/pick-files", { method: "POST", body: {} }).catch(() => ({})); if (r.paths?.[0]) open(r.paths[0]); };
    $("#ipDir").onclick = async () => { const p = await window.MyModels.pickFolder(""); if (p) open(p); };
    if (I.info) drawModel();
    else if (s.opened) open(s.opened.path, s.opened.label);
  }

  async function open(path, label) {
    I.src = { path, label }; I.info = null; I.run = null; I.lay = {}; I.mat = null; I.neuron = null; I.head = null;
    $("#ipModel").innerHTML = `<div class="card" style="margin-top:14px"><div class="row" style="gap:8px"><span class="spin"></span>Loading ${esc(label || path)} into the inspector… (a big model can take a minute)</div></div>`;
    try {
      I.info = await api("/api/probe/open", { method: "POST", body: { path, label } });
      I.layer = Math.min(I.layer, I.info.n_layers - 1);
      I.tab = I.info.live ? I.tab : "weights";
      drawModel();
    } catch (e) { $("#ipModel").innerHTML = `<div class="errbox" style="margin-top:14px">${esc(e.message)}</div>`; }
  }

  function drawModel() {
    const f = I.info;
    const types = [...new Set(f.layers.map(l => l.type))];
    $("#ipModel").innerHTML = `<div class="card" style="margin-top:14px">
        <div class="row" style="gap:10px;flex-wrap:wrap"><b>${esc(I.src?.label || f.name)}</b><span class="badge">${esc(f.arch)}</span><span class="faint">${num(f.params)} parameters · ${f.n_layers} layers${f.hidden ? ` · hidden ${f.hidden}` : ""}${f.vocab ? ` · vocabulary ${num(f.vocab)}` : ""}</span><span class="spacer"></span>${f.live ? '<span class="badge ok">live view</span>' : '<span class="badge warn">weights only</span>'}</div>
        <div class="faint" style="margin:10px 0 6px">The layers, from input (left) to output (right). ${I.run ? "Colour = how strongly the layer's neurons reacted to your text." : "Click one to look at it."}</div>
        <div class="insp-layers" id="ipLayers"></div>
        <div class="insp-legend">${types.map(t => `<span><i class="lt-${t.startsWith("attention") ? "a" : t.startsWith("linear") ? "l" : "o"}"></i>${esc(t)}</span>`).join("")}</div>
      </div>
      <div class="tabs insp-tabs" id="ipTabs">${[["live", "Live view"], ["attn", "Attention"], ["weights", "Weights"]].map(([k, n]) => `<button data-t="${k}" class="${I.tab === k ? "on" : ""}" ${!f.live && k !== "weights" ? "disabled title='Needs the original model (Hugging Face format)'" : ""}>${n}</button>`).join("")}</div>
      <div id="ipBody"></div>`;
    drawLayers();
    $("#ipTabs").querySelectorAll("button").forEach(b => b.onclick = () => { if (b.disabled) return; I.tab = b.dataset.t; drawModel(); });
    drawBody();
  }

  function drawLayers() {
    const f = I.info, box = $("#ipLayers");
    const st = I.run?.layer_strength || [], mx = Math.max(1e-9, ...st);
    box.innerHTML = f.layers.map(l => {
      const k = l.type.startsWith("attention") ? "a" : l.type.startsWith("linear") ? "l" : "o";
      const heat = st.length ? `style="background:${rgb(ramp(st[l.i] / mx))}"` : "";
      return `<button class="insp-layer lt-${k} ${l.i === I.layer ? "on" : ""}" data-i="${l.i}" ${heat} title="Layer ${l.i}: ${esc(l.type)}${l.ffn ? " · " + esc(l.ffn) : ""}${l.neurons ? ` · ${l.neurons} FFN neurons` : ""}${l.heads ? ` · ${l.heads} heads` : ""}">${l.i}</button>`;
    }).join("");
    box.querySelectorAll("button").forEach(b => b.onclick = () => { I.layer = +b.dataset.i; I.mat = null; I.neuron = null; I.head = null; drawLayers(); drawBody(); });
  }

  function drawBody() {
    const b = $("#ipBody");
    if (I.tab === "weights") return drawWeights(b);
    if (I.tab === "attn") return drawAttn(b);
    drawLive(b);
  }

  // ---------- live view ----------
  function runBox(b, hint) {
    b.innerHTML = `<div class="card"><div class="faint" style="margin-bottom:6px">${hint}</div>
      <div class="row" style="gap:8px;align-items:stretch"><textarea class="inp grow" id="ipText" rows="2" placeholder="Type a sentence, e.g. Budapest Magyarország fővárosa, amely a Duna két partján fekszik.">${esc(I.text)}</textarea><button class="btn pri" id="ipRun">${I.busy ? '<span class="spin"></span>' : icon("play", 14)} Run</button></div>
      <div id="ipToks" style="margin-top:10px"></div></div><div id="ipOut"></div>`;
    $("#ipText").oninput = e => I.text = e.target.value;
    $("#ipText").onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) doRun(); };
    $("#ipRun").onclick = doRun;
    if (I.run) drawTokens();
  }

  async function doRun() {
    if (I.busy || !I.text.trim()) return;
    I.busy = true; drawBody();
    try { I.run = await api("/api/probe/run", { method: "POST", body: { text: I.text } }); I.lay = {}; I.neuron = null; I.head = null; }
    catch (e) { toast(e.message, 5000); }
    I.busy = false; drawLayers(); drawBody();
  }

  function drawTokens() {
    const r = I.run;
    $("#ipToks").innerHTML = `<div class="faint" style="margin-bottom:4px">The text cut into tokens (${r.tokens.length}${r.truncated ? ", the first 96" : ""}). Hover a token to see what the model expected to come next.</div>
      <div class="insp-toks">${r.tokens.map((t, k) => `<span class="insp-tok" data-k="${k}">${esc(tokTxt(t))}</span>`).join("")}</div>`;
    $("#ipToks").querySelectorAll(".insp-tok").forEach(s => {
      const k = +s.dataset.k, nx = r.next[k];
      s.onmousemove = e => tip(e, `<b>after “${esc(tokTxt(r.tokens[k]))}”</b> the model expected:<br>${nx.map(([w, p]) => `<span class="mono">${esc(tokTxt(w))}</span> ${(p * 100).toFixed(1)}%`).join("<br>")}${k + 1 < r.tokens.length ? `<br><span class="faint">actually came: <span class="mono">${esc(tokTxt(r.tokens[k + 1]))}</span></span>` : ""}`);
      s.onmouseleave = e => tip(e, null);
    });
  }

  async function layerData() {
    if (!I.run) return null;
    if (!I.lay[I.layer]) I.lay[I.layer] = await api(`/api/probe/layer/${I.layer}`);
    return I.lay[I.layer];
  }

  async function drawLive(b) {
    runBox(b, "Each token of your text flows through every layer. In each layer, the FFN neurons (small detectors) light up for the patterns they learned – word endings, numbers, topics…");
    if (!I.run) return;
    const out = $("#ipOut");
    out.innerHTML = `<div class="card" style="margin-top:12px"><div class="row" style="gap:8px"><span class="spin"></span>Reading layer ${I.layer}…</div></div>`;
    const d = await layerData().catch(e => { out.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; });
    if (!d) return;
    const L = I.info.layers[I.layer];
    if (!d.neurons) { out.innerHTML = `<div class="card" style="margin-top:12px">Layer ${I.layer} has ${esc(L.ffn || "no FFN")} – its neurons cannot be shown${L.ffn === "mixture of experts" ? " (each token uses different experts)" : ""}.</div>`; return; }
    const n = d.neurons, T = n.t, N = n.n, A = i8(n.data);
    const val = (t, j) => A[t * N + j] / 127;
    // order neurons: by how strongly they reacted to this text
    const score = n.mean.map((m, j) => [j, m]).sort((a, b) => b[1] - a[1]);
    const cols = I.nview === "all" ? [...Array(N).keys()] : score.slice(0, 128).map(x => x[0]);
    const mmax = Math.max(1e-9, ...n.mean);
    const cw = I.nview === "all" ? (N > 1200 ? 2 : 3) : 7, ch = 16, lab = 96, top = 18;
    const [cv, x] = canvas(lab + cols.length * cw + 2, top + T * ch + 2);
    x.font = "11px " + getComputedStyle(document.body).fontFamily;
    x.fillStyle = getComputedStyle(document.body).color;
    cols.forEach((j, c) => { x.fillStyle = twoCh(n.freq[j], n.mean[j] / mmax); x.fillRect(lab + c * cw, 2, cw - (cw > 2 ? 1 : 0), top - 6); });
    for (let t = 0; t < T; t++) {
      x.fillStyle = getComputedStyle(document.body).color;
      x.fillText(tokTxt(d.tokens[t]).slice(0, 12), 4, top + t * ch + 12);
      cols.forEach((j, c) => { x.fillStyle = rgb(ramp(Math.abs(val(t, j)))); x.fillRect(lab + c * cw, top + t * ch, cw - (cw > 2 ? 1 : 0), ch - 1); });
    }
    if (I.neuron != null && cols.includes(I.neuron)) { const c = cols.indexOf(I.neuron); x.strokeStyle = "#fff"; x.lineWidth = 1; x.strokeRect(lab + c * cw - .5, .5, cw, top + T * ch); }
    out.innerHTML = `<div class="card" style="margin-top:12px">
        <div class="row" style="gap:10px;flex-wrap:wrap"><b>Layer ${I.layer} · FFN neurons</b><span class="faint">${N} neurons · rows = your tokens, columns = neurons</span><span class="spacer"></span>
          <div class="seg"><button class="${I.nview === "top" ? "on" : ""}" data-v="top">128 most active</button><button class="${I.nview === "all" ? "on" : ""}" data-v="all">all ${N}</button></div></div>
        <div class="insp-scroll" id="ipHeat"></div>
        <div class="insp-key"><span>quiet</span><i style="background:linear-gradient(90deg,${[0, .12, .4, .68, 1].map(t => rgb(ramp(t))).join(",")})"></i><span>strongly active</span>
          <span style="margin-left:18px">top strip – colour: </span><i style="background:linear-gradient(90deg,${twoCh(0, .7)},${twoCh(.5, .7)},${twoCh(1, .7)})"></i><span>rarely → often active · brightness = strength</span></div>
        <div id="ipNeuron"></div>
        <details class="insp-help"><summary>How to read this</summary>Each column is one neuron of the layer's feed-forward network (FFN). A bright cell means the neuron reacted strongly to that token. Neurons that light up for only a few tokens are <i>specialists</i> (a word ending, numbers, names…); ones that are bright everywhere do general work. Early layers react to spelling and word pieces, later layers to meaning and to what should come next. Click a column to see that neuron on its own.</details></div>`;
    $("#ipHeat").append(cv);
    out.querySelectorAll(".seg button").forEach(bt => bt.onclick = () => { I.nview = bt.dataset.v; drawLive(b); });
    const hit = e => { const r = cv.getBoundingClientRect(), c = Math.floor((e.clientX - r.left - lab) / cw), t = Math.floor((e.clientY - r.top - top) / ch); return [c >= 0 && c < cols.length ? cols[c] : null, t]; };
    cv.onmousemove = e => {
      const [j, t] = hit(e);
      if (j == null) return tip(e, null);
      tip(e, t >= 0 && t < T ? `neuron <b>#${j}</b> on <span class="mono">${esc(tokTxt(d.tokens[t]))}</span>: ${(val(t, j) * n.scale).toFixed(3)}` : `neuron <b>#${j}</b> – active on ${Math.round(n.freq[j] * 100)}% of the tokens, mean strength ${n.mean[j].toFixed(3)}`);
    };
    cv.onmouseleave = e => tip(e, null);
    cv.onclick = e => { const [j] = hit(e); if (j != null) { I.neuron = j; drawLive(b); } };
    if (I.neuron != null) {
      const rows = d.tokens.map((t, k) => [t, val(k, I.neuron) * n.scale]).sort((a, c) => Math.abs(c[1]) - Math.abs(a[1]));
      const m = Math.max(1e-9, ...rows.map(r => Math.abs(r[1])));
      $("#ipNeuron").innerHTML = `<div class="insp-neuron"><b>Neuron #${I.neuron}</b> <span class="faint">in layer ${I.layer} – its reaction to each token, strongest first (negative = suppressed)</span>
        ${rows.slice(0, 12).map(([t, v]) => `<div class="row" style="gap:8px"><span class="mono" style="width:120px;overflow:hidden">${esc(tokTxt(t))}</span><span class="insp-bar"><i style="width:${Math.abs(v) / m * 100}%;background:${rgb(ramp(Math.abs(v) / m))}"></i></span><span class="mono faint">${v.toFixed(3)}</span></div>`).join("")}
        <div class="faint" style="margin-top:6px">Try other sentences: if this neuron always lights up on the same kind of token, you have found what it detects.</div></div>`;
    }
  }

  // ---------- attention ----------
  function headKind(w, T, h) {
    let prev = 0, self = 0, first = 0, ent = 0;
    for (let q = 0; q < T; q++) {
      const row = k => w[(h * T + q) * T + k] / 255;
      if (q > 0) prev += row(q - 1); self += row(q); first += row(0);
      for (let k = 0; k <= q; k++) { const p = row(k); if (p > 0) ent -= p * Math.log(p); }
    }
    const nP = Math.max(1, T - 1), sc = [["previous token", prev / nP], ["itself", self / T], ["first token (resting)", first / T]];
    sc.sort((x, y) => y[1] - x[1]);
    if (sc[0][1] > 0.3) return sc[0][0];
    return ent / T > 1.0 ? "broad context" : "mixed";
  }

  async function drawAttn(b) {
    const L = I.info.layers[I.layer];
    runBox(b, "Attention is how a token gathers information from the earlier tokens. Each head is a separate 'reading strategy'. Every row is a token, and the bright cells show which earlier tokens it is looking at.");
    if (!I.run) return;
    const out = $("#ipOut");
    if (L.type !== "attention") {
      const att = I.info.layers.filter(l => l.type === "attention").map(l => l.i);
      out.innerHTML = `<div class="card" style="margin-top:12px">Layer ${I.layer} is <b>${esc(L.type)}</b>. ${L.type.startsWith("linear") ? "Instead of looking back at every earlier token, it keeps a compact running memory that it updates token by token – so there is no attention map to show. That is what makes these layers fast on long texts." : "It has no attention map."}
        ${att.length ? `<div style="margin-top:8px">Full attention layers: ${att.map(i => `<button class="btn sm" data-go="${i}">${i}</button>`).join(" ")}</div>` : ""}</div>`;
      out.querySelectorAll("[data-go]").forEach(x => x.onclick = () => { I.layer = +x.dataset.go; drawLayers(); drawBody(); });
      return;
    }
    const d = await layerData().catch(e => { out.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; });
    if (!d) return;
    if (!d.attention) { out.innerHTML = `<div class="card" style="margin-top:12px">No attention weights came back from this layer.</div>`; return; }
    const a = d.attention, T = a.t, H = a.heads, w = u8(a.data);
    out.innerHTML = `<div class="card" style="margin-top:12px"><div class="row"><b>Layer ${I.layer} · ${H} attention heads</b><span class="faint" style="margin-left:8px">click a head to enlarge it</span></div><div class="insp-heads" id="ipHeads"></div><div id="ipHead"></div>
      <details class="insp-help"><summary>How to read this</summary>Rows: the token that is reading. Columns: the earlier tokens it can read (a token never sees the future, so the upper right is always empty). Typical heads: <b>previous token</b> (a bright line just left of the diagonal – handy for word pieces and grammar), <b>first token</b> (a bright first column – the head is resting), and <b>broad context</b> heads that gather meaning from many words.</details></div>`;
    const box = $("#ipHeads"), sz = Math.max(70, Math.min(150, 8 * T));
    for (let h = 0; h < H; h++) {
      const [cv, x] = canvas(sz, sz), c = sz / T;
      for (let q = 0; q < T; q++) for (let k = 0; k < T; k++) { x.fillStyle = rgb(ramp(Math.pow(w[(h * T + q) * T + k] / 255, 0.6))); x.fillRect(k * c, q * c, Math.ceil(c), Math.ceil(c)); }
      const card = el("div", "insp-head" + (I.head === h ? " on" : ""));
      card.append(cv); card.append(el("div", "faint", `head ${h} · ${headKind(w, T, h)}`));
      card.onclick = () => { I.head = h; drawAttn(b); };
      box.append(card);
    }
    if (I.head != null) {
      const h = I.head, cell = Math.max(10, Math.min(26, Math.floor(620 / T))), lab = 92;
      const [cv, x] = canvas(lab + T * cell, lab + T * cell), fg = getComputedStyle(document.body).color;
      x.font = "11px " + getComputedStyle(document.body).fontFamily;
      for (let q = 0; q < T; q++) {
        x.fillStyle = fg; x.fillText(tokTxt(d.tokens[q]).slice(0, 12), 2, lab + q * cell + cell * 0.7);
        x.save(); x.translate(lab + q * cell + cell * 0.7, lab - 4); x.rotate(-Math.PI / 2.6); x.fillText(tokTxt(d.tokens[q]).slice(0, 12), 0, 0); x.restore();
        for (let k = 0; k < T; k++) { x.fillStyle = rgb(ramp(Math.pow(w[(h * T + q) * T + k] / 255, 0.6))); x.fillRect(lab + k * cell, lab + q * cell, cell - 1, cell - 1); }
      }
      $("#ipHead").innerHTML = `<div style="margin-top:12px"><b>Head ${h}</b> <span class="faint">– ${headKind(w, T, h)}; hover a cell</span></div><div class="insp-scroll" id="ipHeadC"></div>`;
      $("#ipHeadC").append(cv);
      cv.onmousemove = e => { const r = cv.getBoundingClientRect(), k = Math.floor((e.clientX - r.left - lab) / cell), q = Math.floor((e.clientY - r.top - lab) / cell); if (k < 0 || q < 0 || k >= T || q >= T) return tip(e, null); tip(e, `<span class="mono">${esc(tokTxt(d.tokens[q]))}</span> looks at <span class="mono">${esc(tokTxt(d.tokens[k]))}</span>: ${(w[(h * T + q) * T + k] / 2.55).toFixed(1)}%`); };
      cv.onmouseleave = e => tip(e, null);
    }
  }

  // ---------- weights ----------
  async function drawWeights(b) {
    const L = I.info.layers[I.layer], mats = [...L.matrices, ...(I.layer === 0 ? I.info.other : [])];
    if (!I.mat || !mats.some(m => m.name === I.mat.name)) I.mat = mats.find(m => /down_proj|ffn_down/.test(m.name)) || mats[0];
    b.innerHTML = `<div class="card"><div class="faint" style="margin-bottom:8px">A layer is a set of weight matrices – grids of learned numbers. Each cell below is the average size of the weights in one block of the matrix: orange blocks have the strongest connections of this matrix, dark ones the weakest. ${I.layer === 0 && I.info.other.length ? "Layer 0 also shows the embedding and the output head." : ""}</div>
      <div class="insp-mats">${mats.map(m => `<button class="btn sm ${I.mat && m.name === I.mat.name ? "pri" : ""}" data-n="${esc(m.name)}">${esc(m.name.replace(/^blk\.\d+\./, "").replace(/\.weight$/, ""))} <span class="faint">${m.shape.join("×")}</span></button>`).join("")}</div>
      <div id="ipW"></div></div>`;
    b.querySelectorAll("[data-n]").forEach(x => x.onclick = () => { I.mat = mats.find(m => m.name === x.dataset.n); I.expert = 0; drawWeights(b); });
    if (!I.mat) return;
    const m = I.mat, wb = $("#ipW");
    wb.innerHTML = `<div class="row" style="gap:8px;margin-top:12px"><span class="spin"></span>Reading ${esc(m.name)}…</div>`;
    const name = I.info.kind === "hf" && L.matrices.includes(m) ? `${I.layer}/${m.name}` : m.name;
    const r = await api("/api/probe/weights", { method: "POST", body: { name, expert: I.expert } }).catch(e => { wb.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; });
    if (!r) return;
    const g = u8(r.grid), W = Math.min(900, Math.max(320, r.cols * 3)), cw = W / r.cols, ch = Math.max(1.5, Math.min(cw, 520 / r.rows));
    const [cv, x] = canvas(W, r.rows * ch);
    for (let i = 0; i < r.rows; i++) for (let j = 0; j < r.cols; j++) { x.fillStyle = rgb(ramp(g[i * r.cols + j] / 255)); x.fillRect(j * cw, i * ch, Math.ceil(cw), Math.ceil(ch)); }
    const hm = Math.max(1, ...r.hist), sh = m.experts ? m.shape.slice(1) : m.shape;
    wb.innerHTML = `<div style="margin-top:12px"><b>${esc(m.name)}</b> <span class="faint">${m.shape.join(" × ")} · ${esc(m.type)}${r.sampled ? " · rows sampled evenly (big matrix)" : ""}</span></div>
      <div class="faint" style="margin:2px 0 8px">${esc(matDesc(m.name))} Rows (${sh[0]}) go down, columns (${sh.slice(1).reduce((a, c) => a * c, 1)}) go across${r.rows < sh[0] || r.cols < sh[1] ? `, shown in ${r.rows} × ${r.cols} blocks` : ""}.</div>
      ${m.experts ? `<div class="row" style="gap:8px;margin-bottom:8px"><span>Expert</span><input class="inp" type="number" min="0" max="${m.experts - 1}" value="${I.expert}" id="ipExp" style="width:90px"><span class="faint">of ${m.experts} – each expert is a separate small FFN; the router picks a few of them for every token</span></div>` : ""}
      <div class="insp-scroll" id="ipWc"></div>
      <div class="insp-key"><span>weakest blocks ${r.lo.toPrecision(2)}</span><i style="background:linear-gradient(90deg,${[0, .12, .4, .68, 1].map(t => rgb(ramp(t))).join(",")})"></i><span>strongest ${r.top.toPrecision(2)} (mean |weight|)</span></div>
      <div class="row" style="gap:24px;align-items:flex-end;flex-wrap:wrap;margin-top:10px">
        <div class="kv"><span>Mean |weight|</span><span class="mono">${r.stats.mean_abs.toPrecision(3)}</span><span>Spread (std)</span><span class="mono">${r.stats.std.toPrecision(3)}</span><span>Largest</span><span class="mono">${r.stats.max_abs.toPrecision(3)}</span></div>
        <div><div class="faint" style="font-size:12px">Distribution of the values (${r.hist_range[0].toFixed(3)} … ${r.hist_range[1].toFixed(3)})</div><div class="insp-hist">${r.hist.map(v => `<i style="height:${Math.max(1, v / hm * 60)}px"></i>`).join("")}</div></div></div>
      <details class="insp-help"><summary>How to read this</summary>Stripes along rows or columns are normal: a bright row is an output that is strongly connected, a bright column an input the layer listens to a lot. After training most values sit near zero (a narrow bell in the distribution) – a few large weights carry the important connections. A randomly initialised matrix looks like even noise.</details>`;
    $("#ipWc").append(cv);
    cv.onmousemove = e => { const rc = cv.getBoundingClientRect(), j = Math.floor((e.clientX - rc.left) / cw), i = Math.floor((e.clientY - rc.top) / ch); if (i < 0 || j < 0 || i >= r.rows || j >= r.cols) return tip(e, null); tip(e, `block row ${i}, column ${j}: mean |w| ≈ ${(r.lo + g[i * r.cols + j] / 255 * (r.top - r.lo)).toPrecision(3)}`); };
    cv.onmouseleave = e => tip(e, null);
    $("#ipExp")?.addEventListener("change", e => { I.expert = Math.max(0, Math.min(m.experts - 1, +e.target.value || 0)); drawWeights(b); });
  }

  function openPath(path, label) { showView("inspect"); setTimeout(() => open(path, label), 50); }

  return { render, openPath };
})();
