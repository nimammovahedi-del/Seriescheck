// Client-side search over static JSON shards. No server, no database.
// People shards hold the people whose surname starts with the shard prefix.
// Company shards (/search/co/) hold the issuers whose name starts with it.
(function () {
  const form = document.getElementById("q-form");
  const input = document.getElementById("q");
  const out = document.getElementById("results");
  const tabs = [...document.querySelectorAll(".qmode [data-mode]")];
  let mode = "person";
  const indexes = {};
  const cache = {};

  const norm = (s) => s.normalize("NFKD").replace(/[^\x00-\x7f]/g, "")
    .toUpperCase().replace(/[^A-Z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
  const coKey = (s) => { const k = norm(s); return k.startsWith("THE ") ? k.slice(4) : k; };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const edgar = (cik) => `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik}&type=D`;
  const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? "" : "s"}`;

  async function getIndex(dir) {
    if (!indexes[dir]) indexes[dir] = await (await fetch(`/search/${dir}index.json`)).json();
    return indexes[dir];
  }
  async function getShard(dir, i) {
    const url = `/search/${dir}${i}.json`;
    if (!cache[url]) cache[url] = await (await fetch(url)).json();
    return cache[url];
  }
  // index[i] is the first key in shard i (keys sorted). Return the shards that
  // can hold keys starting with q, and whether there were more than `cap`.
  function shardsFor(index, q, cap) {
    let i = 0;
    // Keys equal to q can start in the shard before the first one named q, so use "<".
    for (let k = 0; k < index.length; k++) if (index[k] < q) i = k; else break;
    const out = [i];
    const end = q + "\uffff";
    for (let k = i + 1; k < index.length && index[k] < end; k++) out.push(k);
    return {ids: out.slice(0, cap), more: out.length > cap};
  }

  // ---------------------------------------------------------------- people
  function renderPeople(rows, query) {
    if (!rows.length) {
      out.innerHTML = `<div class="empty">No one named ${esc(query)} appears in the Form D data loaded so far.
        That does not mean the person has never raised money: Form D is filed by companies, and names are spelled as the filer typed them.</div>`;
      return;
    }
    out.innerHTML = rows.slice(0, 40).map((r) => {
      const [name, places, nf, ni, y0, y1, slug, issuers, nActions] = r;
      const title = slug ? `<a href="/p/${esc(slug)}/">${esc(name)} →</a>` : esc(name);
      const flag = nActions ? `<span class="flag">${nActions} reviewed enforcement action${nActions > 1 ? "s" : ""}</span>` : "<span></span>";
      const list = issuers.map(([iss, cik, yr]) =>
        `<li>${esc(yr)} · <a href="${edgar(cik)}" rel="noopener">${esc(iss)}</a></li>`).join("");
      return `<div class="result"><div><h3>${title}</h3>
        <div class="meta">${esc(places.join(" · "))} — ${nf} filing${nf > 1 ? "s" : ""}, ${ni} issuer${ni !== 1 ? "s" : ""}, ${esc(y0)}–${esc(y1)}</div></div>
        ${flag}<ul>${list}</ul></div>`;
    }).join("") + (rows.length > 40 ? `<p class="hint">${rows.length - 40} more. Add a middle initial or a city to narrow it.</p>` : "");
  }

  async function searchPeople(raw) {
    const q = norm(raw);
    const toks = q.split(" ").filter(Boolean);
    if (toks.length < 2) { out.innerHTML = raw.trim() ? '<p class="hint">Type a first and last name.</p>' : ''; return; }
    const index = await getIndex("");
    // Any token could be the surname ("Smith John" or "John Smith"); try the last first.
    const shards = [...new Set([toks[toks.length - 1], toks[0]].flatMap((t) => shardsFor(index, t, 3).ids))];
    const rows = [];
    for (const s of shards) {
      for (const r of await getShard("", s)) {
        const hay = norm(r[0] + " " + r[1].join(" "));
        if (toks.every((t) => hay.split(" ").some((w) => w.startsWith(t)))) rows.push(r);
      }
    }
    rows.sort((a, b) => b[8] - a[8] || b[2] - a[2]);
    renderPeople(rows, raw);
  }

  // ------------------------------------------------------------- companies
  function renderCompanies(rows, query, partial) {
    if (!rows.length) {
      out.innerHTML = `<div class="empty">No company or fund starting with ${esc(query)} appears in the Form D, Form C or Reg A data loaded so far.
        Search uses the start of the name as the issuer filed it, so try the first word of the legal name.</div>`;
      return;
    }
    out.innerHTML = rows.slice(0, 40).map((r) => {
      const [name, cik, place, nf, y0, y1, hasPage, nPeople, nFlagged, forms = "D"] = r;
      const formNames = [...forms].map((f) => ({D: "Form D", C: "Form C", A: "Reg A"}[f])).join(", ");
      const title = hasPage ? `<a href="/i/${cik}/">${esc(name)} →</a>` : `<a href="${edgar(cik)}" rel="noopener">${esc(name)} ↗</a>`;
      const flag = nFlagged ? `<span class="flag">${plural(nFlagged, "person")} with a reviewed enforcement action</span>`.replace("persons", "people") : "<span></span>";
      const span = y0 === y1 ? esc(y0) : `${esc(y0)}–${esc(y1)}`;
      return `<div class="result"><div><h3>${title}</h3>
        <div class="meta">${esc(place)}${place ? " — " : ""}${plural(nf, "offering filing")} (${esc(formNames)}), ${span}</div>
        <div class="co-meta">CIK ${cik}${nPeople ? ` · ${plural(nPeople, "person").replace("persons", "people")} named` : ""}${hasPage ? "" : " · opens on sec.gov"}</div></div>
        ${flag}</div>`;
    }).join("") + (rows.length > 40 || partial ? `<p class="hint">${rows.length > 40 ? `${(rows.length - 40).toLocaleString()} more. ` : ""}Type more of the name to narrow it.</p>` : "");
  }

  async function searchCompanies(raw) {
    const q = coKey(raw);
    if (q.length < 3) { out.innerHTML = raw.trim() ? '<p class="hint">Type at least three letters of the name.</p>' : ''; return; }
    const index = await getIndex("co/");
    const {ids, more: partial} = shardsFor(index, q, 6);
    const rows = [];
    for (const s of ids) {
      for (const r of await getShard("co/", s)) if (coKey(r[0]).startsWith(q)) rows.push(r);
    }
    rows.sort((a, b) => b[8] - a[8] || b[6] - a[6] || b[3] - a[3]);
    renderCompanies(rows, raw, partial);
  }

  // ------------------------------------------------------------------ wiring
  const placeholders = {person: "Full name, for example Jane Doe", co: "Company or fund name, for example Acme Capital"};
  const labels = {person: "Full name", co: "Company or fund name"};
  function setMode(m, run) {
    mode = m;
    tabs.forEach((t) => t.setAttribute("aria-selected", String(t.dataset.mode === m)));
    input.placeholder = placeholders[m];
    const label = form.querySelector("label");
    if (label) label.textContent = labels[m];
    if (run) search(input.value);
  }
  const search = (raw) => (mode === "co" ? searchCompanies(raw) : searchPeople(raw));
  tabs.forEach((t) => t.addEventListener("click", () => { setMode(t.dataset.mode, true); input.focus(); }));

  let timer;
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => search(input.value), 250); });
  form.addEventListener("submit", (e) => { e.preventDefault(); search(input.value); });
  const params = new URLSearchParams(location.search);
  if (params.get("type") === "co") setMode("co", false);
  const pre = params.get("q");
  if (pre) { input.value = pre; search(pre); }
})();
