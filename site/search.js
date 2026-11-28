// Client-side search over static JSON shards. No server, no database.
// Each shard holds the people whose surname starts with its prefix.
(function () {
  const form = document.getElementById("q-form");
  const input = document.getElementById("q");
  const out = document.getElementById("results");
  let index = null;
  const cache = {};

  const norm = (s) => s.normalize("NFKD").replace(/[^\x00-\x7f]/g, "")
    .toUpperCase().replace(/[^A-Z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

  async function getIndex() {
    if (!index) index = await (await fetch("/search/index.json")).json();
    return index;
  }
  function shardFor(surname) {
    let best = "";
    for (const p of index) if (surname.startsWith(p) && p.length > best.length) best = p;
    return best || (index.includes("_") ? "_" : null);
  }
  async function getShard(name) {
    if (!cache[name]) cache[name] = await (await fetch(`/search/${name}.json`)).json();
    return cache[name];
  }

  function render(rows, query) {
    if (!rows.length) {
      out.innerHTML = `<div class="empty">No one named ${esc(query)} appears in the Form D data loaded so far.
        That does not mean the person has never raised money: Form D is filed by companies, and names are spelled as the filer typed them.</div>`;
      return;
    }
    out.innerHTML = rows.slice(0, 40).map((r) => {
      const [name, places, nf, ni, y0, y1, slug, issuers, nActions] = r;
      const title = slug ? `<a href="/p/${esc(slug)}/">${esc(name)} →</a>` : esc(name);
      const flag = nActions ? `<span class="flag">${nActions} reviewed SEC action${nActions > 1 ? "s" : ""}</span>` : "<span></span>";
      const list = issuers.map(([iss, cik, yr]) =>
        `<li>${esc(yr)} · <a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik}&type=D" rel="noopener">${esc(iss)}</a></li>`).join("");
      return `<div class="result"><div><h3>${title}</h3>
        <div class="meta">${esc(places.join(" · "))} — ${nf} filing${nf > 1 ? "s" : ""}, ${ni} issuer${ni !== 1 ? "s" : ""}, ${esc(y0)}–${esc(y1)}</div></div>
        ${flag}<ul>${list}</ul></div>`;
    }).join("") + (rows.length > 40 ? `<p class="hint">${rows.length - 40} more. Add a middle initial or a city to narrow it.</p>` : "");
  }

  async function search(raw) {
    const q = norm(raw);
    const toks = q.split(" ").filter(Boolean);
    if (toks.length < 2) { out.innerHTML = raw.trim() ? '<p class="hint">Type a first and last name.</p>' : ''; return; }
    await getIndex();
    // Any token could be the surname ("Smith John" or "John Smith"); try the last first.
    const shards = [...new Set([toks[toks.length - 1], toks[0]].map(shardFor).filter(Boolean))];
    const rows = [];
    for (const s of shards) {
      for (const r of await getShard(s)) {
        const hay = norm(r[0] + " " + r[1].join(" "));
        if (toks.every((t) => hay.split(" ").some((w) => w.startsWith(t)))) rows.push(r);
      }
    }
    rows.sort((a, b) => b[8] - a[8] || b[2] - a[2]);
    render(rows, raw);
  }

  let timer;
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => search(input.value), 250); });
  form.addEventListener("submit", (e) => { e.preventDefault(); search(input.value); });
  const pre = new URLSearchParams(location.search).get("q");
  if (pre) { input.value = pre; search(pre); }
})();
