// Watch list, kept in this browser only (localStorage). No account, nothing sent.
// A watched item stores a snapshot of what was seen; the Watching page compares
// it with this week's data and lists what changed.
(function () {
  const KEY = "seriescheck-watch";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
  const save = (w) => { try { localStorage.setItem(KEY, JSON.stringify(w)); } catch (e) {} paintNav(); };
  const today = () => new Date().toISOString().slice(0, 10);

  async function fetchItem(id) {
    const [kind, key] = [id.slice(0, 1), id.slice(2)];
    const dir = kind === "p" ? "d" : "c";
    const meta = await (await fetch(`/${dir}/meta.json`)).json();
    const b = kind === "c" ? Number(key) % meta.n : parseInt(key.slice(0, 8), 16) % meta.n;
    const data = await (await fetch(`/${dir}/${b}.json`)).json();
    return data[key];
  }
  // What we remember about an item: its filings (by accession) and its count of reviewed actions.
  function snapshot(id, rec) {
    if (!rec) return null;
    if (id[0] === "p") return { acc: rec[5].map((r) => r[3]), acts: rec[3], verdict: rec[4] };
    return { acc: rec[2].map((f) => f[1]), acts: rec[3].filter((p) => p[3] > 0).map((p) => p[0]), people: rec[3].length };
  }

  // ---------------------------------------------------------------- buttons
  function paintButtons() {
    const w = load();
    document.querySelectorAll("[data-watch]").forEach((b) => {
      const on = !!w[b.dataset.watch];
      b.classList.toggle("btn-blue", !on);
      b.classList.toggle("btn-line", on);
      b.setAttribute("aria-pressed", String(on));
      b.textContent = on ? "Watching ✓ (stop)" : (b.dataset.watch[0] === "p" ? "Watch this person" : "Watch this company");
    });
  }
  document.addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-watch]");
    if (!b) return;
    const id = b.dataset.watch, w = load();
    if (w[id]) { delete w[id]; save(w); paintButtons(); return; }
    b.disabled = true;
    const rec = await fetchItem(id).catch(() => null);
    b.disabled = false;
    w[id] = { name: b.dataset.name, url: b.dataset.url, since: today(), seen: today(), snap: snapshot(id, rec) };
    save(w); paintButtons();
  });
  document.addEventListener("seriescheck:rendered", paintButtons);

  // ---------------------------------------------------------------- nav count
  function paintNav() {
    const n = Object.keys(load()).length;
    const nav = document.querySelector(".nav");
    if (!nav) return;
    let a = nav.querySelector("[data-watch-nav]");
    if (!n) { if (a) a.remove(); return; }
    if (!a) {
      a = document.createElement("a");
      a.className = "link"; a.href = "/watching/"; a.dataset.watchNav = "";
      const ref = nav.querySelector(".theme");
      nav.insertBefore(a, ref);
    }
    a.innerHTML = `<span class="hide-s">Watching</span><span class="wcount" aria-label="${n} watched">${n}</span>`;
  }
  paintNav(); paintButtons();

  // ---------------------------------------------------------------- watching page
  const box = document.querySelector("main [data-watching]");
  if (!box) return;

  function changes(id, item, rec) {
    const now = snapshot(id, rec);
    if (!now) return { gone: true };
    const was = item.snap || { acc: [], acts: id[0] === "p" ? 0 : [] };
    const seen = new Set(was.acc);
    const newAcc = now.acc.filter((a) => !seen.has(a));
    let newActs = 0;
    if (id[0] === "p") newActs = Math.max(0, now.acts - (was.acts || 0));
    else newActs = now.acts.filter((p) => !(was.acts || []).includes(p)).length;
    return { newAcc, newActs, now };
  }
  function describe(id, rec, ch) {
    const out = [];
    if (ch.newAcc.length) {
      if (id[0] === "p") {
        const rows = rec[5].filter((r) => ch.newAcc.includes(r[3])).slice(0, 5)
          .map((r) => `${esc(r[2])}, filed ${esc(r[0])}`);
        out.push(`${ch.newAcc.length} new filing${ch.newAcc.length > 1 ? "s" : ""}: ${rows.join("; ")}${ch.newAcc.length > 5 ? " …" : ""}`);
      } else {
        out.push(`${ch.newAcc.length} new offering filing${ch.newAcc.length > 1 ? "s" : ""}`);
      }
    }
    if (ch.newActs) out.push(id[0] === "p" ? `${ch.newActs} new reviewed enforcement action${ch.newActs > 1 ? "s" : ""}`
      : `${ch.newActs} more ${ch.newActs > 1 ? "people" : "person"} named with a reviewed enforcement action`);
    return out;
  }
  async function render() {
    const w = load();
    const ids = Object.keys(w);
    if (!ids.length) {
      box.innerHTML = `<div class="empty">You're not watching anyone yet. Open a person or company page and press <b>Watch</b>.
        The list stays in this browser, so it won't follow you to another device unless you export it.</div>`;
      return;
    }
    box.innerHTML = '<p class="muted">Checking this week\'s data…</p>';
    const rows = await Promise.all(ids.map(async (id) => {
      const rec = await fetchItem(id).catch(() => null);
      return { id, item: w[id], rec, ch: changes(id, w[id], rec) };
    }));
    const card = ({ id, item, rec, ch }) => {
      const lines = ch.gone ? ["Not in this week's data. The record may have been regrouped; search for the name again."] : describe(id, rec, ch);
      const sub = id[0] === "p" && rec ? `${rec[1].slice(0, 2).join(" · ")} · ${rec[5].length} filing${rec[5].length === 1 ? "" : "s"}${rec[3] ? " · " + rec[4] : ""}`
        : rec ? `${rec[1] || ""} · ${rec[2].length} filing${rec[2].length === 1 ? "" : "s"} · ${rec[3].length} ${rec[3].length === 1 ? "person" : "people"} named` : "";
      const status = lines.length ? lines.map((l) => `<span class="new">${l}</span>`).join("")
        : `<span class="same">No change since ${esc(item.seen)}</span>`;
      const rss = id[0] === "p" && item.url.startsWith("/p/") && rec && rec[3] ? ` <a class="small" href="/rss/p/${esc(item.url.split("/")[2])}.xml">RSS</a>` : "";
      return `<div class="result"><div><h3><a href="${esc(item.url)}">${esc(item.name)} →</a>${rss}</h3>
        <div class="meta">${esc(id[0] === "p" ? "Person" : "Company")} · ${esc(sub)}</div>${status}</div>
        <div class="wbtns"><button class="rm" type="button" data-seen="${esc(id)}">Mark as seen</button>
        <button class="rm" type="button" data-unwatch="${esc(id)}">Stop watching</button></div></div>`;
    };
    const changed = rows.filter((r) => r.ch.gone || describe(r.id, r.rec, r.ch).length);
    const same = rows.filter((r) => !changed.includes(r));
    box.innerHTML = (changed.length ? `<h2>Changed since you last looked</h2>${changed.map(card).join("")}` : "")
      + (same.length ? `<h2 style="margin-top:${changed.length ? 48 : 0}px">No change</h2>${same.map(card).join("")}` : "")
      + '<p class="muted small" style="margin-top:28px">The data is rebuilt every week from SEC filings. People with a reviewed action also have an RSS link you can add to any feed reader.</p>';
    box._rows = rows;
  }
  box.addEventListener("click", (ev) => {
    const w = load();
    const un = ev.target.closest("[data-unwatch]");
    const seen = ev.target.closest("[data-seen]");
    if (un) { delete w[un.dataset.unwatch]; save(w); render(); }
    if (seen) {
      const r = (box._rows || []).find((x) => x.id === seen.dataset.seen);
      if (r && r.rec) { w[r.id].snap = snapshot(r.id, r.rec); w[r.id].seen = today(); save(w); render(); }
    }
  });
  document.querySelector("[data-seen-all]")?.addEventListener("click", () => {
    const w = load();
    (box._rows || []).forEach((r) => { if (r.rec && w[r.id]) { w[r.id].snap = snapshot(r.id, r.rec); w[r.id].seen = today(); } });
    save(w); render();
  });
  document.querySelector("[data-export]")?.addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(load(), null, 1)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `seriescheck-watch-list-${today()}.json` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  document.querySelector("[data-import]")?.addEventListener("change", async (ev) => {
    const f = ev.target.files[0];
    if (!f) return;
    try {
      const add = JSON.parse(await f.text());
      const w = load();
      for (const [k, v] of Object.entries(add)) if (/^[pc]:[0-9a-f]+$/.test(k) && v && v.name && v.url && v.url.startsWith("/")) w[k] = v;
      save(w); render();
    } catch (e) { alert("That file is not a Seriescheck watch list."); }
  });
  render();
})();
