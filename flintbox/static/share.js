// Settings › Network sharing: this computer's models for other computers, at http://<this PC>:<port>/v1 (share.py).
window.Share = (() => {
  const ago = s => s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} days ago`;

  // the badge next to the switch: what is true now, not what was asked for
  function state(d) {
    if (!d.allowed) return { cls: "warn", text: "not allowed by your organization" };
    if (d.by_serve) return { cls: "", text: "done by Flintbox Serve" };
    if (d.error) return { cls: "err", text: "could not start" };
    if (d.running) return { cls: "ok", text: `on · port ${d.port}` };
    return { cls: "", text: "off" };
  }

  // null = "every connection to this computer", which also covers the ones added later
  function chosen(rows) {
    const same = rows.every(r => r.on === r.local);
    return same ? null : rows.filter(r => r.on).map(r => r.id);
  }

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) { const t = el("textarea"); t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); }
    toast("Copied");
  }

  async function settings(c) {
    c.innerHTML = '<span class="faint">Loading…</span>';
    let d;
    try { d = await api("/api/share"); } catch (e) { c.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    draw(c, d);
  }

  function draw(c, d) {
    const st = state(d), url = d.urls[0] || "";
    if (d.by_serve) {
      c.innerHTML = `<h2>Network sharing</h2><p class="lead">Flintbox Serve runs on this computer and offers the models to the others, at the same address and with the same key. Keys, limits and the network are set there.</p><button class="btn pri" id="shServe">Open Flintbox Serve</button>`;
      c.querySelector("#shServe").onclick = () => launchApp("serve");
      return;
    }
    c.innerHTML = `<h2>Network sharing</h2><p class="lead">Other computers on your network can use the models that run here – with the Flintbox engine, Ollama, LM Studio or any other local server – through one address. They get the models only: no chats, files or settings.</p>
      <div class="box"><div class="row"><label class="switch" style="margin:0"><input type="checkbox" id="shOn" ${d.enabled ? "checked" : ""} ${d.allowed ? "" : "disabled"}><span class="tr"></span><b>Share the models of this computer</b></label><span class="spacer"></span><span class="badge ${st.cls}" id="shState">${esc(st.text)}</span></div>
        ${d.error ? `<div class="errbox" style="margin-top:10px">${esc(d.error)}</div>` : ""}
        <div class="row" style="gap:6px;margin-top:12px;align-items:flex-end"><div class="field" style="margin:0"><label>Port</label><input class="inp mono" id="shPort" type="number" min="1024" max="65535" value="${d.port}" style="width:120px"></div><button class="btn" id="shPortS">Change port</button></div>
        <label class="switch" style="margin-top:12px"><input type="checkbox" id="shReq" ${d.require_key ? "checked" : ""} ${d.key_forced ? "disabled" : ""}><span class="tr"></span>Ask for an API key</label>
        ${d.require_key ? "" : '<div class="faint" style="margin-top:4px;color:var(--warn)">Without a key, every device on the network can use your models.</div>'}</div>
      ${d.running ? `<h2 style="margin-top:20px">On the other computer</h2><p class="lead">In Flintbox choose <b>New model connection › Flintbox on another computer</b> and enter these. Other programs take them as an OpenAI-compatible server.</p>
      <div class="box"><div class="field"><label>Address (API URL)</label>${url ? `<div class="row" style="gap:6px"><input class="inp mono" id="shUrl" readonly value="${esc(url)}"><button class="btn pri" id="shCopyU">Copy</button></div>` : '<div class="errbox">This computer has no address on a local network. Connect it to Wi-Fi or a cable.</div>'}
          ${d.urls.length > 1 ? `<div class="faint" style="margin-top:4px">If that one does not answer (another network card): ${d.urls.slice(1).map(u => `<code>${esc(u)}</code>`).join(" ")}</div>` : ""}</div>
        ${d.require_key ? `<div class="field" style="margin-bottom:0"><label>API key</label><div class="row" style="gap:6px"><input class="inp mono" id="shKey" type="password" readonly value="••••••••••••••••" autocomplete="off"><button class="btn" id="shShow">Show</button><button class="btn pri" id="shCopyK">Copy</button><button class="btn ghost" id="shNew">New key</button></div></div>` : ""}</div>
      <p class="faint">If the other computer cannot connect: this network must be set to <b>Private</b> in Windows (Settings › Network &amp; internet › Properties), and Windows Firewall must allow Flintbox on private networks – it may ask when you switch this on. This computer must stay awake with Flintbox open. The traffic is not encrypted, so use it on a network you trust.</p>
      <h2 style="margin-top:20px">Models offered</h2><div class="list" id="shModels"><div class="li"><span class="muted">Loading…</span></div></div>` : ""}
      <h2 style="margin-top:20px">Connections to share</h2><p class="lead">Cloud connections are off at first: others would use them with your API key, at your cost.</p>
      <div class="mpick" id="shProv">${d.providers.map(p => `<label><input type="checkbox" value="${esc(p.id)}" ${p.shared ? "checked" : ""}><span>${esc(p.name)}</span> <span class="faint">${p.local ? "this computer" : "not on this computer"}</span></label>`).join("") || '<span class="muted">No model connections yet.</span>'}</div>
      ${d.running ? `<h2 style="margin-top:20px">Computers that used it</h2><div class="list">${d.clients.map(x => `<div class="li"><div class="grow"><div class="nm mono">${esc(x.ip)}</div><div class="faint">${x.requests} request${x.requests === 1 ? "" : "s"}${x.model ? " · " + esc(x.model) : ""} · ${ago(x.ago)}</div></div></div>`).join("") || '<div class="li"><span class="muted">None since Flintbox started.</span></div>'}</div>` : ""}`;
    const $c = s => c.querySelector(s);
    const put = async body => {
      try { d = await api("/api/share", { method: "PUT", body }); } catch (e) { toast(e.message, 6000); }
      if (c.isConnected && $c("#shPort")) draw(c, d);
    };
    $c("#shOn").onchange = e => { const port = +$c("#shPort").value; e.target.disabled = true; put({ enabled: e.target.checked, ...(e.target.checked ? { port } : {}) }); };
    $c("#shPortS").onclick = () => put({ port: +$c("#shPort").value });
    $c("#shReq").onchange = e => {
      if (!e.target.checked && !confirm("Without a key, every device on the network can use your models. Switch the key off?")) { e.target.checked = true; return; }
      put({ require_key: e.target.checked });
    };
    $c("#shProv").onchange = () => put({ providers: chosen(d.providers.map(p => ({ id: p.id, local: p.local, on: [...c.querySelectorAll("#shProv input")].some(i => i.value === p.id && i.checked) }))) });
    if (!d.running) return;
    const key = async () => (await api("/api/share/key")).key;
    $c("#shCopyU")?.addEventListener("click", () => copy(url));
    $c("#shCopyK")?.addEventListener("click", async () => copy(await key()));
    $c("#shShow")?.addEventListener("click", async e => {
      const i = $c("#shKey"), hidden = i.type === "password";
      i.value = hidden ? await key() : "••••••••••••••••"; i.type = hidden ? "text" : "password"; e.target.textContent = hidden ? "Hide" : "Show";
    });
    $c("#shNew")?.addEventListener("click", () => { if (confirm("Make a new key? The computers that use the old one lose the connection until you enter the new key there.")) put({ new_key: true }); });
    const box = $c("#shModels");
    api("/api/share/models").then(ms => {
      box.innerHTML = ms.map(m => `<div class="li"><div class="grow"><div class="nm mono" style="overflow-wrap:anywhere">${esc(m.id)}</div><div class="faint">${esc(m.owner)}${m.ctx ? ` · ${m.ctx.toLocaleString()} token context` : ""}</div></div></div>`).join("")
        || '<div class="li"><span class="muted">None. Add a model, or start the program that runs it.</span></div>';
    }).catch(e => { box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; });
  }

  return { settings, state, chosen, ago };
})();
