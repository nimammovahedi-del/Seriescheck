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
  const SUFFIXES = new Set(["JR", "SR", "II", "III", "IV", "V", "ESQ", "MD", "PHD", "CPA", "CFA", "DDS", "DO", "JD", "MBA", "RN", "PE", "DR", "MR", "MRS", "MS"]);
  // Common nicknames, both ways, so "Bob Smith" also finds Robert Smith.
  const NICK = {};
  [["ROBERT", "BOB", "ROB", "BOBBY", "ROBBIE"], ["WILLIAM", "BILL", "WILL", "BILLY", "WILLIE"], ["RICHARD", "RICK", "DICK", "RICH", "RICKY"],
   ["JAMES", "JIM", "JIMMY", "JAMIE"], ["MICHAEL", "MIKE", "MICKEY"], ["JOSEPH", "JOE", "JOEY"], ["THOMAS", "TOM", "TOMMY"],
   ["CHRISTOPHER", "CHRIS"], ["DANIEL", "DAN", "DANNY"], ["STEVEN", "STEVE", "STEPHEN"], ["ELIZABETH", "LIZ", "BETH", "BETSY", "LIZZIE"],
   ["KATHERINE", "KATE", "KATHY", "KATIE", "CATHERINE", "KATHRYN"], ["JONATHAN", "JON"], ["MATTHEW", "MATT"], ["ANTHONY", "TONY"],
   ["EDWARD", "ED", "EDDIE", "TED"], ["CHARLES", "CHARLIE", "CHUCK"], ["DAVID", "DAVE"], ["ANDREW", "ANDY", "DREW"], ["NICHOLAS", "NICK"],
   ["BENJAMIN", "BEN"], ["SAMUEL", "SAM"], ["ALEXANDER", "ALEX"], ["GREGORY", "GREG"], ["TIMOTHY", "TIM"], ["KENNETH", "KEN"],
   ["RONALD", "RON"], ["DONALD", "DON"], ["GERALD", "JERRY"], ["LAWRENCE", "LARRY"], ["PATRICK", "PAT"], ["PETER", "PETE"],
   ["JENNIFER", "JEN", "JENNY"], ["MARGARET", "MAGGIE", "PEGGY", "MEG"], ["SUSAN", "SUE", "SUZY"], ["DEBORAH", "DEBBIE", "DEB"],
   ["PATRICIA", "PATTY", "TRISH"], ["REBECCA", "BECKY"], ["VICTORIA", "VICKY", "TORI"], ["ZACHARY", "ZACH"], ["JEFFREY", "JEFF"],
   ["DOUGLAS", "DOUG"], ["PHILIP", "PHIL", "PHILLIP"], ["FREDERICK", "FRED"], ["RAYMOND", "RAY"], ["JOHN", "JACK", "JOHNNY"]]
    .forEach((g) => g.forEach((n) => { NICK[n] = g; }));
  // Edit distance, capped: enough to catch a slip of one or two letters.
  function close(a, b, max) {
    if (Math.abs(a.length - b.length) > max) return false;
    const d = Array.from({ length: a.length + 1 }, (_, i) => [i]);
    for (let j = 1; j <= b.length; j++) d[0][j] = j;
    for (let i = 1; i <= a.length; i++) {
      for (let j = 1; j <= b.length; j++) {
        d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
      }
    }
    return d[a.length][b.length] <= max;
  }
  let seq = 0;
  function remember(q) {
    const u = new URL(location.href);
    if (q.trim()) u.searchParams.set("q", q.trim()); else u.searchParams.delete("q");
    if (mode === "co") u.searchParams.set("type", "co"); else u.searchParams.delete("type");
    history.replaceState(null, "", u.pathname + u.search + u.hash);
  }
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
  function renderPeople(rows, query, note) {
    if (!rows.length) {
      out.innerHTML = `<div class="empty">No one named ${esc(query)} appears in the Form D data loaded so far.
        That does not mean the person has never raised money: Form D is filed by companies, and names are spelled as the filer typed them.</div>`;
      return;
    }
    out.innerHTML = rows.slice(0, 40).map((r) => {
      const [name, places, nf, ni, y0, y1, slug, issuers, nActions, pid, verdict] = r;
      const href = slug ? `/p/${esc(slug)}/` : pid ? `/person/?id=${esc(pid)}` : "";
      const title = href ? `<a href="${href}">${esc(name)} →</a>` : esc(name);
      const flag = nActions ? `<span class="flag">${nActions} reviewed enforcement action${nActions > 1 ? "s" : ""}</span>` : "<span></span>";
      const line = nActions ? (verdict ? `<div class="verdict bad">${esc(verdict)}</div>` : "")
        : `<div class="verdict ok">No reviewed enforcement action linked to this name. <a href="/method/#limits">What this does and doesn't mean</a></div>`;
      const list = issuers.map(([iss, cik, yr]) =>
        `<li>${esc(yr)} · <a href="${edgar(cik)}" rel="noopener">${esc(iss)}</a></li>`).join("");
      return `<div class="result"><div><h3>${title}</h3>
        <div class="meta">${esc(places.join(" · "))} — ${nf} filing${nf > 1 ? "s" : ""}, ${ni} issuer${ni !== 1 ? "s" : ""}, ${esc(y0)}–${esc(y1)}</div>${line}</div>
        ${flag}<ul>${list}</ul></div>`;
    }).join("") + (rows.length > 40 ? `<p class="hint">${rows.length - 40} more. Add a middle initial or a city to narrow it.</p>` : "");
    if (note) out.insertAdjacentHTML("afterbegin", `<p class="hint">${note}</p>`);
  }

  // Matching rules, in order: exact words (any order, prefixes allowed), then
  // nicknames, then names one or two letters off. Suffixes such as Jr are ignored.
  async function searchPeople(raw, my) {
    let toks = norm(raw).split(" ").filter(Boolean);
    const core = toks.filter((t) => !SUFFIXES.has(t));
    if (core.length) toks = core;
    if (!toks.length) { out.innerHTML = ""; return; }
    if (toks.length === 1 && toks[0].length < 3) { out.innerHTML = '<p class="hint">Type a first and last name, or at least three letters of a last name.</p>'; return; }
    const index = await getIndex("");
    const surnames = toks.length === 1 ? [toks[0]] : [toks[toks.length - 1], toks[0]];
    const load = async (keys, cap) => {
      const ids = [...new Set(keys.flatMap((t) => shardsFor(index, t, cap).ids))];
      const rows = [];
      for (const s of ids) rows.push(...(await getShard("", s)));
      return rows;
    };
    const words = (r) => norm(r[0] + " " + r[1].join(" ")).split(" ");
    const last = (r) => norm(r[0]).split(" ").filter((t) => !SUFFIXES.has(t)).pop() || "";
    const rank = (rows) => rows.sort((a, b) => b[8] - a[8] || b[2] - a[2]);
    let pool = await load(surnames, 3);
    if (my !== seq) return;
    if (toks.length === 1) {
      // One word: treat it as a last name.
      const rows = rank(pool.filter((r) => last(r).startsWith(toks[0])));
      return renderPeople(rows, raw, rows.length ? `Everyone whose last name starts with ${esc(toks[0][0] + toks[0].slice(1).toLowerCase())}. Add a first name to narrow it.` : "");
    }
    const hits = (alts) => pool.filter((r) => { const w = words(r); return alts.every((a) => a.some((t) => w.some((x) => x.startsWith(t)))); });
    let rows = hits(toks.map((t) => [t]));
    if (rows.length) return renderPeople(rank(rows), raw);
    // Nicknames for the first name.
    const first = toks[0];
    if (NICK[first]) {
      rows = hits([NICK[first], ...toks.slice(1).map((t) => [t])]);
      if (rows.length) return renderPeople(rank(rows), raw, `No exact match. Showing other forms of the first name (${NICK[first].map((n) => n[0] + n.slice(1).toLowerCase()).join(", ")}).`);
    }
    // Close spellings: last name within one or two letters, same first initial.
    const sur = toks[toks.length - 1];
    pool = await load([sur.slice(0, 3), sur.slice(0, 2)], 6);
    if (my !== seq) return;
    const max = sur.length > 6 ? 2 : 1;
    const firsts = NICK[first] || [first];
    rows = pool.filter((r) => {
      const w = norm(r[0]).split(" ");
      return close(last(r), sur, max) && firsts.some((f) => w[0] && (w[0].startsWith(f) || close(w[0], f, 1)));
    });
    return renderPeople(rank(rows), raw, rows.length ? "No exact match. These names are spelled a little differently. Check the city and years before relying on one." : "");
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
      const title = `<a href="/company/?cik=${Number(cik)}">${esc(name)} →</a>`;
      const flag = nFlagged ? `<span class="flag">${plural(nFlagged, "person")} with a reviewed enforcement action</span>`.replace("persons", "people") : "<span></span>";
      const span = y0 === y1 ? esc(y0) : `${esc(y0)}–${esc(y1)}`;
      return `<div class="result"><div><h3>${title}</h3>
        <div class="meta">${esc(place)}${place ? " — " : ""}${plural(nf, "offering filing")} (${esc(formNames)}), ${span}</div>
        <div class="co-meta">CIK ${cik}${nPeople ? ` · ${plural(nPeople, "person").replace("persons", "people")} named` : ""}${hasPage ? ` · <a href="/i/${cik}/">people graph</a>` : ""} · <a href="${edgar(cik)}" rel="noopener">SEC filings ↗</a></div></div>
        ${flag}</div>`;
    }).join("") + (rows.length > 40 || partial ? `<p class="hint">${rows.length > 40 ? `${(rows.length - 40).toLocaleString()} more. ` : ""}Type more of the name to narrow it.</p>` : "");
  }

  async function searchCompanies(raw, my) {
    const q = coKey(raw);
    if (q.length < 3) { out.innerHTML = raw.trim() ? '<p class="hint">Type at least three letters of the name.</p>' : ''; return; }
    const index = await getIndex("co/");
    const {ids, more: partial} = shardsFor(index, q, 6);
    const rows = [];
    for (const s of ids) {
      for (const r of await getShard("co/", s)) if (coKey(r[0]).startsWith(q)) rows.push(r);
    }
    if (my !== seq) return;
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
  const search = (raw) => { const my = ++seq; remember(raw); return mode === "co" ? searchCompanies(raw, my) : searchPeople(raw, my); };
  tabs.forEach((t) => t.addEventListener("click", () => { setMode(t.dataset.mode, true); input.focus(); }));

  let timer;
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => search(input.value), 250); });
  form.addEventListener("submit", (e) => { e.preventDefault(); search(input.value); });
  const params = new URLSearchParams(location.search);
  if (params.get("type") === "co") setMode("co", false);
  const pre = params.get("q");
  if (pre) { input.value = pre; search(pre); }
})();
