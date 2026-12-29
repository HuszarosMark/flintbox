// Small, safe markdown renderer (escapes HTML first).
(function () {
  const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  function inline(s) {
    const codes = [], tags = [];
    const put = h => { tags.push(h); return `\u0001${tags.length - 1}\u0001`; };  // finished: __ and * in an address are no emphasis
    const link = u => put(`<a href="${u}" target="_blank" rel="noopener">`);
    s = s.replace(/```+([^`\n]+)```+/g, (_, c) => { codes.push(c.trim()); return `\u0000${codes.length - 1}\u0000`; });
    s = s.replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
    s = esc(s);
    // Remote images are shown as links, never loaded by themselves: a model steered by a web page or file could
    // otherwise send data away in an image address just by answering.
    s = s.replace(/!\[([^\]]*)\]\((https?:(?:[^()\s]|\([^()\s]*\))+)\)/g, (_, alt, u) => `${link(u)}[image: ${alt || u.replace(/^https?:\/\/([^/]+).*/, "$1")}]</a>`);
    s = s.replace(/\[([^\]]+)\]\(((?:https?:|file:|\/)(?:[^()\s]|\([^()\s]*\))*)\)/g, (_, t, u) => `${link(u)}${t}</a>`);
    s = s.replace(/(^|[\s(])(https?:\/\/(?:[^\s<()\u0001]|\([^\s<()\u0001]*\))+)/g, (_, a, u) => {
      const end = u.match(/(?:&quot;|[.,;:!?*])+$/)?.[0] || "";  // the end of the sentence or of the bold text, not of the address
      u = u.slice(0, u.length - end.length); return `${a}${link(u)}${put(u)}</a>${end}`;
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*\w])\*(?=[^\s*])([^*\n]*[^\s*])\*(?![*\w])/g, "$1<em>$2</em>");  // not in 5 * 3 * 2 and *.tmp and *.log
    s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
    s = s.replace(/\u0001(\d+)\u0001/g, (_, i) => tags[+i] ?? "");
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${esc(codes[+i])}</code>`);
  }
  const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)/;
  const width = s => s.replace(/\t/g, "    ").length;
  const oneLine = l => /^\s*(```|~~~).*\1\s*\S*\s*$/.test(l.trim()) && l.trim().length > 6 || /^\s*```+[^`]+```/.test(l);  // ```npm install```: code in a line, not the start of a block
  // An item: its text, and what is indented below it (points, code, tables) as a small document of its own.
  function item(lines) {
    const plain = x => x.trim() && !/^\s*(#{1,6}\s|```|~~~|>|\||([-*+]|\d+[.)])\s)/.test(x);
    let n = 1; while (n < lines.length && plain(lines[n])) n++;
    const rest = lines.slice(n), by = Math.min(...rest.filter(x => x.trim()).map(x => width(x.match(/^\s*/)[0])));
    const cut = x => x.replace(/^\t+/, t => "    ".repeat(t.length)).replace(new RegExp(`^ {0,${by}}`), "");
    return inline(lines.slice(0, n).map((x, k) => k ? x.trim() : x).join("\n")).replace(/\n/g, "<br>") + (rest.some(x => x.trim()) ? render(rest.map(cut).join("\n")) : "");
  }
  function render(src) {
    const lines = (src || "").replace(/\r\n/g, "\n").split("\n");
    let out = [], i = 0;
    while (i < lines.length) {
      let l = lines[i];
      const fence = !oneLine(l) && l.match(/^\s*(```|~~~)\s*([\w+#.-]*)/);
      if (fence) {
        const buf = []; i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence[1])) buf.push(lines[i++]);
        i++;
        out.push(`<pre><span class="lang">${esc(fence[2] || "")}</span><button class="copy">copy</button><code>${esc(buf.join("\n"))}</code></pre>`);
        continue;
      }
      if (/^\s*$/.test(l)) { i++; continue; }
      const h = l.match(/^(#{1,6})\s+(.*)/);
      if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
      if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(l)) { out.push("<hr>"); i++; continue; }
      if (/^\s*>/.test(l)) {
        const buf = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
        out.push(`<blockquote>${render(buf.join("\n"))}</blockquote>`); continue;
      }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        const row = r => r.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
        const hd = row(l); i += 2; const rows = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(row(lines[i++]));
        out.push(`<table><tr>${hd.map(c => `<th>${inline(c)}</th>`).join("")}</tr>${rows.map(r => `<tr>${r.map(c => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</table>`);
        continue;
      }
      const li = l.match(ITEM);
      if (li) {
        const ordered = /\d/.test(li[2]), at = width(li[1]); const items = [];
        while (i < lines.length) {
          const m = lines[i].match(ITEM);
          if (m && width(m[1]) < at + 2) {
            if (/\d/.test(m[2]) !== ordered) break;  // "- x" after "1. a": a list of its own, the numbers go on after it
            items.push([m[3].replace(/^\[ \]\s/, "☐ ").replace(/^\[x\]\s/i, "☑ ")]); i++;
          } else if (width(lines[i].match(/^\s*/)[0]) >= at + 2 && lines[i].trim()) {  // belongs to the item: more text, points of its own, code
            const f = lines[i].match(/^\s*(```|~~~)/);
            items.at(-1).push(lines[i++]);
            if (f && !oneLine(lines[i - 1])) while (i < lines.length) { items.at(-1).push(lines[i++]); if (lines[i - 1].trim().startsWith(f[1])) break; }
          } else if (!lines[i].trim() && lines.slice(i).find(x => x.trim())?.match(/^\s*/)[0].replace(/\t/g, "    ").length >= at + 2) items.at(-1).push(lines[i++]);
          else break;
        }
        const tag = ordered ? "ol" : "ul", first = parseInt(li[2]);  // items with text or an empty line between them are lists of their own
        out.push(`<${tag}${ordered && first !== 1 ? ` start="${first}"` : ""}>${items.map(t => `<li>${item(t)}</li>`).join("")}</${tag}>`);
        continue;
      }
      const buf = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*```|\s*~~~|\s*>|\s*([-*+]|\d+[.)])\s)/.test(lines[i])
             && !(/^\s*\|.*\|\s*$/.test(lines[i]) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1]))) buf.push(lines[i++]);
      if (!buf.length) { buf.push(lines[i++]); }
      out.push(`<p>${inline(buf.join("\n")).replace(/\n/g, "<br>")}</p>`);
    }
    return out.join("");
  }
  window.MD = { render, esc };
  document.addEventListener("click", e => {
    if (e.target.classList.contains("copy")) {
      navigator.clipboard.writeText(e.target.parentElement.querySelector("code").innerText);
      e.target.textContent = "✓"; setTimeout(() => e.target.textContent = "copy", 1200);
    }
  });
})();
