// The performance bar above the chat: writing speed, graphics memory, main memory, processor. It asks for readings only while
// it is on screen, and does nothing at all when it is switched off.
window.Perf = (() => {
  const EVERY = 1500, SPAN = 3000;  // ms between readings; ms over which the live speed is measured
  const GB = 2 ** 30;
  const P = { timer: null, marks: [], perChar: .27, chars: 0, shown: null, state: "", hist: [] };
  const on = () => S.cfg?.perf_bar !== false && !SOLO.includes(APP);
  const level = pct => pct >= 95 ? "crit" : pct >= 85 ? "hi" : "";
  const num = (x, d = 1) => x.toFixed(d);

  // tokens per second over the last SPAN ms, from [time, characters] marks; null when there is too little to measure
  function live(marks, now, perChar, span = SPAN) {
    const m = marks.filter(x => now - x[0] <= span);
    if (m.length < 3) return null;
    const secs = (now - m[0][0]) / 1000, chars = m.slice(1).reduce((s, x) => s + x[1], 0);
    return secs >= .4 ? chars * perChar / secs : null;
  }
  // the cells of a reading: [{key, label, value, sub, pct, cls, title}]
  function cells(r) {
    const out = [], g = r.gpu, m = r.ram, c = r.cpu;
    if (g) out.push({ key: "gpu", label: "VRAM", value: `${num(g.used / GB)} / ${num(g.total / GB)} GB`, sub: [g.load != null && `GPU ${g.load}%`, g.temp != null && `${g.temp} °C`].filter(Boolean).join(" · "),
      pct: g.used / g.total * 100, cls: level(g.used / g.total * 100), title: `${g.name}: ${num((g.total - g.used) / GB)} GB of graphics memory free` });
    if (m) out.push({ key: "ram", label: "RAM", value: `${num(m.used / GB)} / ${num(m.total / GB)} GB`, sub: m.mts ? `${m.mts} MT/s` : "", pct: m.used / m.total * 100, cls: level(m.used / m.total * 100),
      title: `${num((m.total - m.used) / GB)} GB free${m.mts ? `. The memory runs at ${m.mts} MT/s (often called MHz)` : ""}` });
    if (c?.load != null) out.push({ key: "cpu", label: "CPU", value: `${Math.round(c.load)}%`, sub: `${c.threads} threads`, pct: c.load, cls: "", title: "Load of the whole processor" });
    return out;
  }
  const spark = (v, w = 64, h = 20) => {
    if (v.length < 2) return "";
    const top = Math.max(...v, 1);
    return `<svg class="pspark" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${v.map((y, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - y / top * (h - 4)).toFixed(1)}`).join(" ")}"/></svg>`;
  };

  function draw(r) {
    const box = $("#perf"); if (!box) return;
    const now = live(P.marks, performance.now(), P.perChar);
    if (now != null) { P.hist.push(now); P.hist = P.hist.slice(-40); }
    const v = now ?? P.shown, busy = S.running && now == null;
    const speed = `<div class="pcell" title="How fast the model writes. Measured while it writes (~), exact when the answer is complete; reading the conversation is not counted."><div class="plab">Speed</div>
      <div class="pval">${v == null ? "–" : (now != null ? "~" : "") + num(v)}<small> tokens/s</small></div><div class="psub">${busy ? esc(P.state || "working") : now != null ? "writing" : v == null ? "" : "last answer"}</div>${spark(P.hist)}</div>`;
    box.innerHTML = speed + cells(r || {}).map(c => `<div class="pcell" data-k="${c.key}" title="${esc(c.title)}"><div class="plab">${c.label}</div><div class="pval">${esc(c.value)}</div><div class="psub">${esc(c.sub)}</div>
      <div class="pbar ${c.cls}"><i style="width:${Math.max(0, Math.min(100, c.pct)).toFixed(1)}%"></i></div></div>`).join("");
  }
  async function tick() {
    clearTimeout(P.timer); P.timer = null;
    if (!on()) return;
    if (S.view === "chat" && !document.hidden) { try { const r = await api("/api/perf"); if (on()) draw(P.last = r); } catch { /* the server restarts: the next reading works */ } }
    clearTimeout(P.timer); P.timer = setTimeout(tick, EVERY);
  }
  function apply() {
    const box = $("#perf"), b = $("#perfBtn"); if (!box) return;
    box.hidden = !on(); b?.classList.toggle("on", on()); if (b) b.title = on() ? "Hide the performance bar" : "Show speed, graphics memory, RAM and processor";
    if (on()) { draw(P.last); tick(); } else { clearTimeout(P.timer); P.timer = null; box.innerHTML = ""; }
  }
  async function toggle(v = !on()) { S.cfg.perf_bar = v; apply(); await saveCfg(true); }

  // events of the chat (app.js)
  function event(ev) {
    const e = ev.type === "subagent" ? ev.event : ev;
    if (e.type === "assistant_start") { P.marks = []; P.chars = 0; P.state = "reading"; }
    else if (e.type === "text" || e.type === "thinking") { P.marks.push([performance.now(), e.delta.length]); P.chars += e.delta.length; if (P.marks.length > 4000) P.marks.splice(0, 2000); }
    else if (e.type === "speed") { if (e.seconds) P.shown = e.tokens / e.seconds; P.exact = e.tokens; }
    else if (e.type === "assistant_end") {  // how many characters a token has differs by language: learned from complete answers
      if (P.exact && P.chars > 80 && !e.tool_calls?.length) P.perChar = Math.min(1.5, Math.max(.1, P.exact / P.chars));
      P.marks = []; P.exact = 0; P.state = "";
    } else if (e.type === "tool_call") P.state = "using a tool";
    else if (e.type === "turn_start") P.hist = [];
    else if (e.type === "turn_end") { P.marks = []; P.state = ""; }
  }
  const reset = () => { P.marks = []; P.hist = []; P.shown = null; P.state = ""; if (on()) draw(P.last); };
  document.addEventListener?.("visibilitychange", () => { if (!document.hidden && on()) tick(); });
  return { apply, toggle, event, reset, live, cells, on };
})();
