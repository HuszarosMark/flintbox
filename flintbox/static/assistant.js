// The assistants of Flintbox Data Prep and Flintbox Model Builder: a chat with Flintbox's own model that can search and
// read the web, look at images (attach or paste them) and change the page's settings. Every change is listed with an
// Undo button. The run happens on the server (assistant.py); the page polls it and shows its steps as they happen.
window.Assistant = (() => {
  const merge = (a, b) => { for (const [k, v] of Object.entries(b || {})) { if (v && typeof v === "object" && !Array.isArray(v) && a[k] && typeof a[k] === "object" && !Array.isArray(a[k])) merge(a[k], v); else a[k] = v; } return a; };
  const strip = h => h.map(m => ({ role: m.role, content: m.content, ...(m.images?.length ? { imgCount: m.images.length } : {}), ...(m.changes ? { changes: m.changes.map(c => ({ label: c.label })) } : {}), ...(m.steps ? { steps: m.steps } : {}) }));

  function mount(box, o) {
    const A = { box, o, chat: JSON.parse(localStorage.getItem(`flintbox.assist.${o.kind}`) || "[]"), imgs: [], run: null, timer: null };
    const save = () => { try { localStorage.setItem(`flintbox.assist.${o.kind}`, JSON.stringify(strip(A.chat).slice(-40))); } catch { /* full */ } };
    function draw() {
      const model = S.cfg?.active?.model || "";
      box.innerHTML = `<div class="row" style="gap:8px"><b>${icon("spark", 15)} ${esc(o.title)}</b><span class="spacer"></span>${A.chat.length && !A.run ? `<button class="ibtn" data-clr title="Clear the chat">${icon("trash", 14)}</button>` : ""}</div>
        <div class="faint" style="margin:4px 0 8px">${o.intro}${model ? ` Model: <span class="mono">${esc(model)}</span>.` : ""}</div>
        <div class="bld-msgs as-msgs" data-msgs>${A.chat.length ? "" : `<div class="faint">${o.examples.map(e => `<a href="#" class="as-ex">${esc(e)}</a>`).join("<br>")}</div>`}</div>
        <div class="thumbs as-thumbs" data-thumbs></div>
        <div class="row" style="gap:6px;margin-top:8px;align-items:flex-end"><textarea class="inp" data-in rows="2" placeholder="Ask, or paste an image…" ${A.run ? "disabled" : ""}></textarea>
          <div class="as-btns"><button class="ibtn" data-att title="Attach an image">${icon("clip", 15)}</button>${A.run ? `<button class="btn danger sm" data-stop>${icon("stop", 13)}</button>` : `<button class="btn pri" data-send>${icon("up", 15)}</button>`}</div>
          <input type="file" accept="image/*" multiple hidden data-file></div>`;
      const msgs = box.querySelector("[data-msgs]");
      A.chat.forEach((m, i) => msgs.append(bubble(m, i)));
      if (A.run) msgs.append(live());
      msgs.scrollTop = msgs.scrollHeight;
      drawThumbs();
      const inp = box.querySelector("[data-in]");
      box.querySelectorAll(".as-ex").forEach(a => a.onclick = e => { e.preventDefault(); inp.value = a.textContent; inp.focus(); });
      box.querySelector("[data-clr]")?.addEventListener("click", () => { A.chat = []; save(); draw(); });
      box.querySelector("[data-send]")?.addEventListener("click", send);
      box.querySelector("[data-stop]")?.addEventListener("click", () => A.run && api(`/api/assistant/run/${A.run.id}/stop`, { method: "POST" }).catch(() => {}));
      box.querySelector("[data-att]").onclick = () => box.querySelector("[data-file]").click();
      box.querySelector("[data-file]").onchange = e => { [...e.target.files].forEach(addImage); e.target.value = ""; };
      inp.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
      inp.onpaste = e => { const fs = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith("image/")); if (fs.length) { e.preventDefault(); fs.forEach(addImage); } };
    }
    function addImage(f) {
      if (!f.type.startsWith("image/")) return toast("Only images can be attached", 3000);
      if (f.size > 8 * 2 ** 20) return toast("The image is larger than 8 MB", 4000);
      const r = new FileReader(); r.onload = () => { A.imgs.push(r.result); drawThumbs(); }; r.readAsDataURL(f);
    }
    function drawThumbs() {
      const t = box.querySelector("[data-thumbs]"); if (!t) return;
      t.innerHTML = ""; A.imgs.forEach((u, i) => { const im = el("img"); im.src = u; im.title = "Remove"; im.onclick = () => { A.imgs.splice(i, 1); drawThumbs(); }; t.append(im); });
    }
    function steps(list) {
      if (!list?.length) return "";
      const n = list.filter(s => s.kind !== "thinking").length;
      return `<details class="as-steps"><summary>${n} step${n === 1 ? "" : "s"}</summary>${list.filter(s => s.kind !== "thinking").map(s => `<div>${s.kind === "change" ? icon("pencil", 12) : s.tool === "web_search" ? icon("search", 12) : s.tool === "view_image" ? icon("eye", 12) : icon("globe", 12)} ${esc(s.text)}</div>`).join("")}</details>`;
    }
    function bubble(m, i) {
      const d = el("div", "bld-msg " + m.role);
      if (m.role === "user") {
        d.textContent = m.content;
        const n = m.images?.length || m.imgCount || 0;
        if (m.images?.length) { const t = el("div", "as-thumbs"); m.images.forEach(u => { const im = el("img"); im.src = u; t.append(im); }); d.append(t); }
        else if (n) d.append(el("div", "faint", `${n} image${n > 1 ? "s" : ""}`));
        return d;
      }
      d.innerHTML = steps(m.steps) + MD.render(m.content || "");
      if (m.changes?.length) {
        const c = el("div", "as-changes", `<div class="faint">${m.undone ? "Undone:" : "Changed on the page:"}</div>${m.changes.map(x => `<div>${icon("check", 12)} ${esc(x.label)}</div>`).join("")}`);
        if (m.snapshot && !m.undone) {
          const b = el("button", "btn sm", `${icon("undo", 13)} Undo`);
          b.onclick = () => { o.restore(m.snapshot); m.undone = true; delete m.snapshot; save(); draw(); toast("Undone"); };
          c.append(b);
        }
        d.append(c);
      }
      return d;
    }
    function live() {
      const ev = A.run.events || [], d = el("div", "bld-msg assistant as-live");
      const last = ev[ev.length - 1];
      d.innerHTML = `<div class="row" style="gap:6px"><span class="spin">${icon("refresh", 13)}</span><span>${esc(last?.text || "Thinking")}…</span></div>${ev.filter(s => s.kind !== "thinking").map(s => `<div class="faint as-step">${esc(s.text)}</div>`).join("")}`;
      return d;
    }
    async function send() {
      const inp = box.querySelector("[data-in]"), t = inp.value.trim();
      if ((!t && !A.imgs.length) || A.run) return;
      A.chat.push({ role: "user", content: t || "(see the image)", images: A.imgs.slice() });
      A.imgs = [];
      const history = A.chat.map(m => ({ role: m.role, content: m.content, images: m.images || [] }));
      try {
        const r = await api(`/api/assistant/${o.kind}`, { method: "POST", body: { history, state: o.getState() } });
        A.run = { id: r.id, events: [] };
      } catch (e) { A.chat.push({ role: "assistant", content: `Error: ${e.message}` }); save(); draw(); return; }
      save(); draw();
      A.timer = setInterval(poll, 1000);
    }
    async function poll() {
      let r;
      try { r = await api(`/api/assistant/run/${A.run.id}`); }
      catch (e) { clearInterval(A.timer); A.chat.push({ role: "assistant", content: `Error: ${e.message}` }); A.run = null; save(); draw(); return; }
      const changed = r.events.length !== A.run.events.length;
      A.run.events = r.events;
      if (!r.done) { if (changed) draw(); return; }
      clearInterval(A.timer);
      const msg = { role: "assistant", content: r.error ? `Error: ${r.error}` : r.reply, steps: r.events.map(e => ({ kind: e.kind, tool: e.tool, text: e.text })) };
      if (r.actions?.length) {
        msg.snapshot = o.snapshot();
        for (const a of r.actions) o.apply(a.patch, a.replace);
        msg.changes = r.actions.map(a => ({ label: a.label }));
        toast(r.actions.length === 1 ? r.actions[0].label : `${r.actions.length} changes on the page`, 4000);
      }
      A.chat.push(msg); A.run = null; save(); draw();
    }
    draw();
    return { redraw: draw };
  }
  return { mount, merge };
})();
