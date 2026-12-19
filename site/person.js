// Pages drawn in the browser from static JSON buckets, so every person and
// every company has a page without one file each:
//   /person/?id=<person id>   from /d/<bucket>.json
//   /company/?cik=<CIK>       from /c/<bucket>.json
// Also loads the full filing list on long static person pages.
(function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const money = (n) => {
    if (n === "" || n == null) return "";
    n = +n;
    if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
    if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
    if (n >= 1e3) return `$${Math.round(n / 1e3)}K`;
    return `$${n.toLocaleString()}`;
  };
  const plural = (n, w, ws) => `${Number(n).toLocaleString()} ${n === 1 ? w : (ws || w + "s")}`;
  const edgarFiling = (cik, acc) => `https://www.sec.gov/Archives/edgar/data/${cik}/${acc.replace(/-/g, "")}/`;
  const edgarCo = (cik) => `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik}&type=D`;
  const metaCache = {};
  async function bucket(dir, key) {
    if (!metaCache[dir]) metaCache[dir] = fetch(`/${dir}/meta.json`).then((r) => r.json());
    const { n } = await metaCache[dir];
    const b = /^\d+$/.test(key) ? Number(key) % n : parseInt(key.slice(0, 8), 16) % n;
    const data = await (await fetch(`/${dir}/${b}.json`)).json();
    return data[key];
  }
  window.SeriescheckData = { bucket };
  const personHref = (pid, slug) => (slug ? `/p/${esc(slug)}/` : `/person/?id=${esc(pid)}`);
  const params = new URLSearchParams(location.search);
  const FORM = { D: "Form D", C: "Form C", A: "Reg A" };

  function filingRows(recs, after) {
    return recs.map(([d, cik, issuer, acc, roles, form, offered, sold]) => {
      const tag = (form === "C" ? '<span class="tag gray">Form C crowdfunding</span>' : "") +
        (after && d > after ? '<span class="tag">after an enforcement action</span>' : "");
      const iss = cik ? `<a href="/company/?cik=${cik}">${esc(issuer)}</a>` : esc(issuer);
      const src = cik ? `<a href="${edgarFiling(cik, acc)}" rel="noopener">EDGAR</a>` : "";
      return `<tr><td class="num">${esc(d)}</td><td>${iss}${tag}</td><td>${esc(roles)}</td><td class="num">${money(offered)}</td><td class="num">${money(sold)}</td><td>${esc(FORM[form] || form)}</td><td>${src}</td></tr>`;
    }).join("");
  }
  const filingHead = "<thead><tr><th>Filed</th><th>Issuer</th><th>Role</th><th>Offering</th><th>Sold</th><th>Form</th><th>Source</th></tr></thead>";

  function notFound(box, what) {
    box.innerHTML = `<div class="crumbs"><a href="/">Seriescheck</a></div><span class="label">Not found</span>
      <h1 class="h-l" style="margin-top:18px">No such ${what}.</h1>
      <p class="lede">The link may be from an older build of the data. <a href="/#top">Search by name</a> instead.</p>`;
  }

  // ------------------------------------------------------------------ person
  async function renderPerson(box) {
    const pid = (params.get("id") || "").toLowerCase();
    if (!/^[0-9a-f]{8,}$/.test(pid)) return notFound(box, "person");
    const p = await bucket("d", pid).catch(() => null);
    if (!p) return notFound(box, "person");
    const [name, places, slug, nActs, verdict, recs] = p;
    if (slug) { location.replace(`/p/${slug}/`); return; }
    document.title = `${name} | Seriescheck`;
    const issuers = new Map();
    recs.forEach((r) => { if (r[1]) issuers.set(r[1], (issuers.get(r[1]) || 0) + 1); });
    const years = recs.map((r) => r[0].slice(0, 4)).sort();
    const span = years.length ? (years[0] === years[years.length - 1] ? years[0] : `${years[0]}–${years[years.length - 1].slice(2)}`) : "–";
    const sold = recs.reduce((t, r) => t + (+r[7] || 0), 0);
    box.innerHTML = `<div class="crumbs"><a href="/">Seriescheck</a> / People</div>
      <span class="label">Person</span>
      <h1 class="h-l" style="margin-top:18px">${esc(name)}</h1>
      <p class="lede">Named on ${plural(recs.length, "offering filing")} for ${plural(issuers.size, "issuer")}.${places.length ? " Addresses given: " + esc(places.join("; ")) + "." : ""}</p>
      <div class="facts">
        <div class="fact"><b>${recs.length.toLocaleString()}</b><span>Filings</span></div>
        <div class="fact"><b>${issuers.size.toLocaleString()}</b><span>Issuers</span></div>
        <div class="fact"><b>${span}</b><span>Years named</span></div>
        <div class="fact${nActs ? " hl" : ""}"><b>${nActs}</b><span>Reviewed enforcement actions</span></div>
      </div>
      <div class="notice"><p>${nActs ? esc(verdict) : `No reviewed enforcement action is linked to this person. That is not a clean bill of health: most state regulators, FINRA and the criminal courts are not checked, and links are only published after two reviews. <a href="/method/">What a link means</a>.`}</p></div>
      <div class="tools no-print">
        <button class="btn btn-blue" type="button" data-watch="p:${esc(pid)}" data-name="${esc(name)}" data-url="/person/?id=${esc(pid)}">Watch this person</button>
        <button class="btn btn-line" type="button" data-print>Print this check</button>
        <button class="btn btn-line" type="button" data-csv="filings" data-name="${esc(name.toLowerCase().replace(/[^a-z0-9]+/g, "-"))}-filings.csv">Download filings (CSV)</button>
        <a class="btn btn-line" href="mailto:contactunvault@gmail.com?subject=${encodeURIComponent("Seriescheck correction: " + name)}&body=${encodeURIComponent(location.href)}">Report a problem</a>
      </div>
      <p class="print-only small">Checked ${new Date().toISOString().slice(0, 10)} at ${esc(location.host + location.pathname + location.search)} · Sources: SEC Form D, Form C and Regulation A data sets and SEC enforcement records.</p>`;
    const body = document.querySelector("[data-person-body]");
    const top = [...issuers.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);
    const names = new Map(recs.map((r) => [r[1], r[2]]));
    body.innerHTML = `<div class="wrap">
      <h2>Issuers</h2><div class="cos">${top.map(([cik, n]) => `<a class="co" href="/company/?cik=${cik}"><b>${esc(names.get(cik))}</b><span>${plural(n, "filing")} · check this company →</span></a>`).join("")}</div>
      ${issuers.size > top.length ? `<p class="muted small" style="margin-top:12px">Showing ${top.length} of ${issuers.size}.</p>` : ""}
      <div data-table="filings" style="margin-top:56px"><h2>Filings that name this person</h2>
      <div class="scroll-x"><table class="table">${filingHead}<tbody>${filingRows(recs, "")}</tbody></table></div></div>
      <p class="muted small" style="margin-top:22px;max-width:52em">Total sold across these offerings: ${money(sold) || "$0"}, as reported by the companies.
      Form D is filed by the company, not by the person, and the SEC does not approve it. Names and addresses are as the filer typed them.
      Records were grouped into this person because the names agree and they share an issuer, a street address, or a city and middle initial. <a href="/method/">More on matching</a>.</p></div>`;
    body.hidden = false;
    document.dispatchEvent(new CustomEvent("seriescheck:rendered"));
  }

  // ------------------------------------------------------------------ company
  async function renderCompany(box) {
    const cik = String(parseInt(params.get("cik") || "", 10) || "");
    if (!cik) return notFound(box, "company");
    const c = await bucket("c", cik).catch(() => null);
    if (!c) return notFound(box, "company");
    const [name, place, filings, people, recips] = c;
    document.title = `${name} | Seriescheck company check`;
    const flagged = people.filter((p) => p[3] > 0);
    const sold = filings.reduce((t, f) => t + (+f[4] || 0), 0);
    const forms = [...new Set(filings.map((f) => FORM[f[2]] || f[2]))].join(", ");
    const span = filings.length ? `${filings[filings.length - 1][0].slice(0, 4)}–${filings[0][0].slice(0, 4)}` : "";
    const rFlag = recips.filter((r) => r[5] > 0);
    let summary;
    if (flagged.length || rFlag.length) {
      const bits = [];
      if (flagged.length) bits.push(`${plural(flagged.length, "person", "people")} named on these filings ${flagged.length === 1 ? "has" : "have"} a reviewed enforcement action`);
      if (rFlag.length) bits.push(`${plural(rFlag.length, "broker or finder", "brokers or finders")} paid to sell ${rFlag.length === 1 ? "has" : "have"} one`);
      summary = `<div class="notice"><p>${bits.join(", and ")}. Being named on a filing means holding a role in that offering, nothing more. Read each record before you decide.</p></div>`;
    } else {
      summary = `<div class="notice"><p>No one named on these filings has a reviewed enforcement action linked. That is not a clean bill of health: state regulators, FINRA and the criminal courts are mostly not checked. <a href="/method/">What we check</a>.</p></div>`;
    }
    box.innerHTML = `<div class="crumbs"><a href="/">Seriescheck</a> / Companies</div>
      <span class="label">Company check</span>
      <h1 class="h-m" style="margin-top:18px;max-width:20em">${esc(name)}</h1>
      <p class="lede">CIK ${cik}${place ? " · " + esc(place) : ""} · ${esc(forms)} · <a href="${edgarCo(cik)}" rel="noopener">All filings on EDGAR →</a></p>
      <div class="facts">
        <div class="fact"><b>${filings.length.toLocaleString()}</b><span>Offering filings${span ? ", " + span : ""}</span></div>
        <div class="fact"><b>${money(sold) || "$0"}</b><span>Sold, as reported</span></div>
        <div class="fact"><b>${people.length.toLocaleString()}</b><span>People named</span></div>
        <div class="fact${flagged.length ? " hl" : ""}"><b>${flagged.length}</b><span>With a reviewed enforcement action</span></div>
      </div>
      ${summary}
      <div class="tools no-print">
        <button class="btn btn-blue" type="button" data-watch="c:${cik}" data-name="${esc(name)}" data-url="/company/?cik=${cik}">Watch this company</button>
        <button class="btn btn-line" type="button" data-print>Print this check</button>
        <a class="btn btn-line" href="mailto:contactunvault@gmail.com?subject=${encodeURIComponent("Seriescheck correction: " + name)}&body=${encodeURIComponent(location.href)}">Report a problem</a>
      </div>
      <p class="print-only small">Checked ${new Date().toISOString().slice(0, 10)} at ${esc(location.host + location.pathname + location.search)} · Sources: SEC Form D, Form C and Regulation A data sets and SEC enforcement records.</p>`;
    const peopleRows = people.map(([pid, pname, roles, n, verdict, slug, nIss]) =>
      `<tr><td><a href="${personHref(pid, slug)}">${esc(pname)}</a>${n ? ' <span class="flag">Reviewed enforcement action</span>' : ""}</td>
       <td>${esc(roles)}</td><td class="num">${nIss}</td><td>${n ? esc(verdict) : '<span class="muted">None linked</span>'}</td></tr>`).join("");
    const recRows = recips.map(([rname, crd, bd, bdCrd, n, nAct]) => {
      const firm = crd && crd === bdCrd;
      const who = crd ? `<a href="https://brokercheck.finra.org/${firm ? "firm" : "individual"}/summary/${esc(crd)}" rel="noopener">${esc(rname)}</a> <span class="muted small mono">CRD ${esc(crd)}</span>` : `${esc(rname)} <span class="tag gray">no CRD listed</span>`;
      return `<tr><td>${who}${nAct ? ' <span class="flag">Reviewed enforcement action</span>' : ""}</td><td>${bd && bd.toUpperCase() !== rname.toUpperCase() ? esc(bd) : ""}</td><td class="num">${n}</td></tr>`;
    }).join("");
    const fRows = filings.map(([d, acc, form, offered, soldF, ex, ind]) =>
      `<tr><td class="num">${esc(d)}</td><td>${esc(FORM[form] || form)}</td><td>${esc(ind)}</td><td class="num">${money(offered)}</td><td class="num">${money(soldF)}</td><td>${esc(ex)}</td><td><a href="${edgarFiling(cik, acc)}" rel="noopener">EDGAR</a></td></tr>`).join("");
    const body = document.querySelector("[data-company-body]");
    body.innerHTML = `<div class="wrap">
      <h2>People named on its filings</h2>
      ${people.length ? `<div class="scroll-x"><table class="table"><thead><tr><th>Person</th><th>Role</th><th>Issuers overall</th><th>Record</th></tr></thead><tbody>${peopleRows}</tbody></table></div>` : '<p class="muted">Form C and Regulation A filings in our data do not list people, so none are shown.</p>'}
      <h2 style="margin-top:56px">Paid to sell these offerings</h2>
      ${recips.length ? `<div class="scroll-x"><table class="table"><thead><tr><th>Paid to</th><th>Broker-dealer</th><th>Filings</th></tr></thead><tbody>${recRows}</tbody></table></div>
        <p class="muted small" style="margin-top:14px">From the sales compensation part of Form D. Check any broker on FINRA BrokerCheck.</p>` : '<p class="muted">None of these filings name a broker or finder who was paid to sell.</p>'}
      <div data-table="filings" style="margin-top:56px"><h2>Offering filings</h2>
      <div class="scroll-x"><table class="table"><thead><tr><th>Filed</th><th>Form</th><th>Industry</th><th>Offering</th><th>Sold</th><th>Exemption</th><th>Source</th></tr></thead><tbody>${fRows}</tbody></table></div></div>
      <p class="muted small" style="margin-top:22px;max-width:52em">Amounts are as the company reported them. The SEC does not review or approve these filings.</p></div>`;
    body.hidden = false;
    document.dispatchEvent(new CustomEvent("seriescheck:rendered"));
  }

  // ------------------------------------------------------------------ long static pages
  async function loadAll(btn) {
    const table = document.querySelector("table[data-capped]");
    if (!table) return;
    btn.disabled = true; btn.textContent = "Loading…";
    const p = await bucket("d", table.dataset.pid);
    table.tBodies[0].innerHTML = filingRows(p[5], btn.dataset.after || "");
    table.removeAttribute("data-capped");
    btn.closest("[data-more-wrap]").remove();
    document.dispatchEvent(new CustomEvent("seriescheck:rendered"));
  }
  document.querySelectorAll("[data-more-filings]").forEach((b) => b.addEventListener("click", () => loadAll(b)));
  window.SeriescheckLoadAll = () => { const b = document.querySelector("[data-more-filings]"); return b ? loadAll(b) : Promise.resolve(); };

  const pBox = document.querySelector("[data-person]");
  if (pBox) renderPerson(pBox);
  const cBox = document.querySelector("[data-company]");
  if (cBox) renderCompany(cBox);
})();
