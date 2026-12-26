// Rented GPU machines (Model Builder and Data Prep): add one, confirm its identity, see what it costs at most, stop it.
window.Machines = (() => {
  let L = { machines: [], platforms: {}, allowed: true };
  const gpuText = m => { const g = m.seen?.gpus || []; return g.length ? `${g.length > 1 ? g.length + " × " : ""}${g[0].name} · ${Math.round(g[0].vram_gb)} GB` : ""; };
  const vram = m => m?.seen?.gpus?.[0]?.vram_gb || 0;
  const money = x => x >= 100 ? x.toFixed(0) : x.toFixed(2);
  // the most one piece of work can cost: the time limit, and the idle time until the machine stops
  const most = m => m.price_hour ? money(m.price_hour * (m.max_hours + (m.stop ? m.idle_minutes / 60 : 0))) : "";
  const stopsItself = m => m.stop && (m.seen ? !!m.seen.stop_method : !!L.platforms[m.platform]?.stops);
  function limitText(m) {
    const own = stopsItself(m);  // only a machine that stops has a most it can cost
    const h = `The work ends after ${m.max_hours} h at the latest${own && most(m) ? ` (about ${most(m)} at ${m.price_hour} per hour)` : ""}, even if Flintbox or this computer fails.`;
    return h + (own ? ` The machine stops when the work is done, or ${m.idle_minutes} minutes after nothing runs on it any more.` : " The machine itself is NOT stopped: do that on the provider's page, or it goes on costing money.");
  }
  async function load() { L = await api("/api/machines"); return L.machines; }
  const byId = id => L.machines.find(m => m.id === id);
  const post = (path, body) => api("/api/machines" + path, { method: "POST", body: body || {} });

  function open(changed) {
    const { body } = modal(`<h2>Rented machines</h2><p class="lead">A GPU at RunPod, Vast.ai, Lambda or any Linux server with SSH, for training and for Data Prep. You rent it on the provider's page; Flintbox does the rest over an encrypted connection.</p><div id="rmBody"><span class="muted">…</span></div>`);
    const box = body.querySelector("#rmBody");
    const again = async () => { await load(); changed?.(); list(); };
    const fail = e => toast(e.message, 9000);

    function list() {
      if (!L.allowed) { box.innerHTML = '<div class="errbox">Your organization does not allow rented machines.</div>'; return; }
      box.innerHTML = `${L.machines.map(m => `<div class="card" style="margin-bottom:10px"><div class="row" style="gap:8px;flex-wrap:wrap"><b>${esc(m.name)}</b><span class="badge">${esc(L.platforms[m.platform]?.label || m.platform)}</span>
          <span class="badge ${m.trusted ? "ok" : "warn"}">${m.trusted ? "identity confirmed" : "not confirmed yet"}</span><span class="spacer"></span><span class="faint mono">${esc(m.user)}@${esc(m.host)}:${m.port}</span></div>
          <div class="faint" style="margin:6px 0">${gpuText(m) ? `${esc(gpuText(m))} · ${m.seen.free_gb} GB free · checked ${ago(m.seen.at)}<br>` : ""}${esc(limitText(m))}</div><div class="faint" data-res="${m.id}"></div>
          <div class="btns" style="margin-top:8px"><button class="btn sm ${m.trusted && m.seen ? "" : "pri"}" data-do="check" data-id="${m.id}">${icon("refresh", 13)} Check</button><button class="btn sm" data-do="edit" data-id="${m.id}">${icon("sliders", 13)} Edit</button>
            <button class="btn sm danger" data-do="halt" data-id="${m.id}" title="Ask the provider to stop it now">Stop the machine</button><button class="btn sm ghost" data-do="wipe" data-id="${m.id}" title="Training data, models and environments that Flintbox put there">Delete Flintbox's files there</button><button class="btn sm ghost" data-do="del" data-id="${m.id}">Remove from the list</button></div></div>`).join("") || '<div class="note" style="margin-bottom:10px">No machine yet.</div>'}
        <button class="btn pri" id="rmAdd">${icon("plus", 14)} Add a machine</button>`;
      box.querySelector("#rmAdd").onclick = () => form({ platform: "runpod", stop: true, max_hours: 8, idle_minutes: 15 });
      box.querySelectorAll("[data-do]").forEach(b => b.onclick = () => act(b, byId(b.dataset.id)));
    }
    async function act(b, m) {
      const what = b.dataset.do, res = box.querySelector(`[data-res="${m.id}"]`);
      if (what === "edit") return form(m);
      if (what === "del" && !confirm(`Remove ${m.name} from the list?\n\nThis does not stop it or end its cost: do that at the provider.`)) return;
      if (what === "halt" && !confirm(`Stop ${m.name} now?\n\nWork that runs on it ends; a training continues from its last checkpoint later.`)) return;
      if (what === "wipe" && !confirm(`Delete everything Flintbox put on ${m.name}?\n\nCheckpoints of unfinished trainings are lost too.`)) return;
      if (what === "check" && !m.trusted) return identity(m);
      b.disabled = true; res.textContent = "Connecting…";
      try {
        if (what === "del") { await api(`/api/machines/${m.id}`, { method: "DELETE" }); return again(); }
        const r = await post(`/${m.id}/${what}`);
        if (what === "check") { await load(); changed?.(); list(); box.querySelector(`[data-res="${m.id}"]`).innerHTML = checked(byId(m.id), r); return; }
        res.innerHTML = what === "wipe" ? '<span class="badge ok">deleted</span>' : r.halted ? `<span class="badge ok">stopping</span> ${esc(L.platforms[m.platform]?.billed || "")}` : '<span class="badge err">it cannot stop itself</span> Stop it on the provider\'s page.';
      } catch (e) { res.innerHTML = `<span class="badge err">problem</span> ${esc(e.message)}`; }
      b.disabled = false;
    }
    const checked = (m, r) => [r.gpus.length ? '<span class="badge ok">ready</span>' : '<span class="badge err">no NVIDIA GPU found</span>', r.busy ? `busy: ${esc(r.busy)}` : "",
      m.stop && !r.stop_method ? `<span class="badge warn">cannot stop itself</span> ${esc(L.platforms[m.platform]?.billed || "")}` : ""].filter(Boolean).join(" ");

    // the identity is shown once and pinned: from then on nobody else can answer in the machine's place unnoticed
    async function identity(m) {
      box.innerHTML = '<span class="muted">Asking the machine for its identity…</span>';
      let s;
      try { s = await post("/scan", m); } catch (e) { list(); return fail(e); }
      box.innerHTML = `<h3 style="margin-top:0">Is this your machine?</h3><p class="faint">${esc(m.user)}@${esc(m.host)}:${m.port} identifies itself with:</p>
        <pre class="logbox" style="color:var(--text);max-height:none">${s.fingerprints.map(esc).join("\n")}</pre>
        <p class="faint">To be sure, compare one line with the machine itself: in the provider's web terminal, run<br><code>for f in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf $f; done</code></p>
        <p class="faint">Flintbox keeps this identity and refuses any other one at this address.</p>
        <div class="btns"><button class="btn pri" id="rmYes">Yes, connect</button><button class="btn" id="rmNo">Cancel</button></div>`;
      box.querySelector("#rmNo").onclick = list;
      box.querySelector("#rmYes").onclick = async () => {
        try { await post("", { ...m, host_keys: s.host_keys }); await again(); act(box.querySelector(`[data-do="check"][data-id="${m.id}"]`), byId(m.id)); }
        catch (e) { fail(e); }
      };
    }

    async function form(m) {
      const P = L.platforms;
      box.innerHTML = `<div class="grid2"><div class="field"><label>Provider</label><select class="inp" id="rmP">${Object.entries(P).map(([k, v]) => `<option value="${k}" ${k === m.platform ? "selected" : ""}>${esc(v.label)}</option>`).join("")}</select></div>
          <div class="field"><label>Name</label><input class="inp" id="rmN" value="${esc(m.name || "")}" placeholder="for example H200"></div></div>
        <div class="note" id="rmHint" style="margin-bottom:10px"></div>
        <div class="field"><label>1 · Flintbox's public key <span class="faint">– add it at the provider before you start the machine</span></label><div class="row" style="gap:6px"><input class="inp mono grow" id="rmK" readonly value="…"><button class="btn sm" id="rmCopy">Copy</button></div></div>
        <div class="field"><label>2 · SSH command <span class="faint">– as the provider shows it</span></label><input class="inp mono" id="rmC" placeholder="ssh root@203.0.113.7 -p 22022 -i ~/.ssh/id_ed25519" value="${m.host ? esc(`ssh ${m.user}@${m.host} -p ${m.port}`) : ""}"></div>
        <div class="grid3"><div class="field"><label>Price per hour</label><input class="inp" type="number" min="0" step="0.01" id="rmE" value="${m.price_hour || ""}" placeholder="for the estimate"></div>
          <div class="field"><label>Time limit per run (hours)</label><input class="inp" type="number" min="0.1" max="720" step="0.5" id="rmH" value="${m.max_hours}"></div>
          <div class="field"><label>Stop when idle for (minutes)</label><input class="inp" type="number" min="5" max="1440" id="rmI" value="${m.idle_minutes}"></div></div>
        <label class="switch"><input type="checkbox" id="rmS" ${m.stop ? "checked" : ""}><span class="tr"></span>Stop the machine when the work is done or Flintbox is gone</label>
        <div class="note" id="rmCost" style="margin:6px 0 10px"></div>
        <details ${m.workdir || m.hf_token ? "open" : ""}><summary class="faint">More</summary><div class="field" style="margin-top:8px"><label>Work folder <span class="faint">(empty: /workspace when there is one, else the home folder)</span></label><input class="inp mono" id="rmW" value="${esc(m.workdir || "")}"></div>
          <label class="switch"><input type="checkbox" id="rmT" ${m.hf_token ? "checked" : ""}><span class="tr"></span>Give the machine my Hugging Face token</label><div class="faint">Only needed for models with a licence gate. Use a token that can only read.</div></details>
        <div class="btns" style="margin-top:14px"><button class="btn pri" id="rmSave">Save and check</button><button class="btn" id="rmBack">Cancel</button></div>`;
      const v = id => box.querySelector(id), read = () => ({ id: m.id, platform: v("#rmP").value, name: v("#rmN").value.trim(), command: v("#rmC").value.trim(), price_hour: v("#rmE").value, max_hours: v("#rmH").value, idle_minutes: v("#rmI").value, stop: v("#rmS").checked, workdir: v("#rmW").value.trim(), hf_token: v("#rmT").checked });
      const notes = () => {
        const p = P[v("#rmP").value], r = read();
        v("#rmHint").innerHTML = `${esc(p.hint)}${p.key_at ? ` SSH keys: <a href="${p.key_at}" target="_blank" rel="noopener noreferrer">${esc(p.key_at.replace("https://", ""))}</a>` : ""}`;
        v("#rmCost").textContent = `${limitText({ ...r, price_hour: +r.price_hour, max_hours: +r.max_hours, idle_minutes: +r.idle_minutes })} ${p.billed}`;
      };
      box.querySelectorAll("#rmP, #rmE, #rmH, #rmI, #rmS").forEach(x => { x.oninput = notes; });
      notes();
      v("#rmBack").onclick = list;
      v("#rmCopy").onclick = async () => { try { await navigator.clipboard.writeText(v("#rmK").value); toast("Copied"); } catch { v("#rmK").select(); } };
      v("#rmSave").onclick = async e => {
        e.target.disabled = true;
        try { const s = await post("", read()); await load(); changed?.(); list(); act(box.querySelector(`[data-do="check"][data-id="${s.id}"]`), byId(s.id)); }
        catch (er) { fail(er); e.target.disabled = false; }
      };
      api("/api/machines/key").then(r => { if (v("#rmK")) v("#rmK").value = r.key; }).catch(fail);
    }
    load().then(list).catch(e => { box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; });
  }
  return { open, load, byId, vram, gpuText, limitText, most, all: () => L.machines, allowed: () => L.allowed, _set: l => { L = { ...L, ...l }; } };
})();
