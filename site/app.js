// Seriescheck motion: hero dash field, closing bars, scroll reveals, number
// scramble, theme toggle and step reveals. No libraries.
(function () {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------------------------------------------------------- theme toggle
  const root = document.documentElement;
  const meta = document.querySelector('meta[name="theme-color"]');
  const paintMeta = () => meta && meta.setAttribute("content", root.dataset.theme === "light" ? "#f7f7f4" : "#000000");
  paintMeta();
  document.querySelectorAll("[data-theme-toggle]").forEach((b) => b.addEventListener("click", () => {
    const next = root.dataset.theme === "light" ? "dark" : "light";
    root.classList.add("theming");
    if (next === "light") root.dataset.theme = "light"; else delete root.dataset.theme;
    try { localStorage.setItem("theme", next); } catch (e) {}
    paintMeta();
    setTimeout(() => root.classList.remove("theming"), 600);
  }));
  const BLUE = "30,110,243";

  // ---------------------------------------------------------- canvas helper
  function fitCanvas(c) {
    const r = c.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2);
    c.width = Math.round(r.width * d); c.height = Math.round(r.height * d);
    const ctx = c.getContext("2d"); ctx.setTransform(d, 0, 0, d, 0, 0);
    return { ctx, w: r.width, h: r.height };
  }
  function onScreen(el, cb) {
    let vis = true;
    new IntersectionObserver((e) => { vis = e[0].isIntersecting; cb(vis); }).observe(el);
    return () => vis;
  }

  // ---------------------------------------------------------- hero field
  // Short vertical dashes laid out on concentric ellipses around a point
  // below the fold. A pulse travels outward through the rings; some dashes
  // light up blue as it passes, like records being found.
  const hero = document.querySelector("canvas[data-field]");
  if (hero) {
    let S, dashes = [], mx = 0, my = 0;
    const build = () => {
      S = fitCanvas(hero); dashes = [];
      const cx = S.w / 2, cy = S.h * 0.62, rings = Math.ceil(Math.max(S.w, S.h) / 46) + 6;
      for (let k = 1; k < rings; k++) {
        const rx = k * 58, ry = k * 44, n = Math.round((2 * Math.PI * Math.sqrt((rx * rx + ry * ry) / 2)) / 26);
        for (let i = 0; i < n; i++) {
          const a = (i / n) * Math.PI * 2 + k * 0.37;
          const x = cx + Math.cos(a) * rx, y = cy + Math.sin(a) * ry;
          if (x < -20 || x > S.w + 20 || y < -40 || y > S.h + 40) continue;
          dashes.push({ x, y, k, len: 14 + Math.random() * 26, seed: Math.random(), hot: Math.random() < 0.012 });
        }
      }
    };
    build();
    addEventListener("resize", () => { clearTimeout(build.t); build.t = setTimeout(build, 150); });
    addEventListener("pointermove", (e) => { mx = e.clientX / innerWidth - 0.5; my = e.clientY / innerHeight - 0.5; });
    const visible = onScreen(hero, () => {});
    let t0 = performance.now();
    const draw = (now) => {
      requestAnimationFrame(draw);
      if (!visible()) return;
      const t = reduce ? 0 : (now - t0) / 1000, { ctx, w, h } = S;
      const dash = getComputedStyle(document.documentElement).getPropertyValue("--dash").trim() || "140,150,160";
      ctx.clearRect(0, 0, w, h);
      const pulse = (t * 3.2) % 26;
      for (const d of dashes) {
        const dist = Math.abs(d.k - pulse), wave = Math.max(0, 1 - dist / 2.2);
        const drift = Math.sin(t * 0.8 + d.seed * 6.28) * 4;
        const x = d.x + mx * d.k * 1.4, y = d.y + my * d.k * 1.1 + drift;
        const len = d.len * (0.55 + 0.45 * wave);
        const blue = d.hot || (wave > 0.85 && d.seed < 0.06);
        ctx.fillStyle = blue ? `rgba(${BLUE},${0.65 + wave * 0.35})` : `rgba(${dash},${0.22 + wave * 0.5})`;
        ctx.fillRect(Math.round(x), Math.round(y - len / 2), 2, len);
      }
    };
    requestAnimationFrame(draw);
  }

  // ---------------------------------------------------------- closing bars
  const bars = document.querySelector("canvas[data-bars]");
  if (bars) {
    let S; const cols = [];
    const build = () => { S = fitCanvas(bars); cols.length = 0;
      const n = Math.floor(S.w / 14);
      for (let i = 0; i < n; i++) cols.push({ s: Math.random() * 6.28, f: 0.4 + Math.random() * 0.8, w: Math.random() < 0.2 ? 6 : 3 }); };
    build(); addEventListener("resize", () => { clearTimeout(build.t); build.t = setTimeout(build, 150); });
    const visible = onScreen(bars, () => {});
    const draw = (now) => {
      requestAnimationFrame(draw);
      if (!visible()) return;
      const t = reduce ? 0 : now / 1000, { ctx, w, h } = S;
      ctx.clearRect(0, 0, w, h);
      cols.forEach((c, i) => {
        const edge = Math.pow(Math.abs(i / cols.length - 0.5) * 2, 1.6);
        const hh = h * (0.12 + edge * 0.78) * (0.75 + 0.25 * Math.sin(t * c.f + c.s));
        const g = ctx.createLinearGradient(0, h - hh, 0, h);
        g.addColorStop(0, `rgba(${BLUE},0)`); g.addColorStop(0.35, `rgba(${BLUE},${0.35 + edge * 0.5})`); g.addColorStop(1, `rgba(${BLUE},.05)`);
        ctx.fillStyle = g; ctx.fillRect(i * 14 + 4, h - hh, c.w, hh);
      });
    };
    requestAnimationFrame(draw);
  }

  // ---------------------------------------------------------- scramble
  const GLYPHS = "0123456789$%#/{}[]<>+=*";
  function scramble(el) {
    const final = el.dataset.final || el.textContent; el.dataset.final = final;
    if (reduce || el.dataset.busy) { el.textContent = final; return; }
    el.dataset.busy = "1";
    const start = performance.now(), dur = 1100;
    const step = (now) => {
      const p = Math.min(1, (now - start) / dur), keep = Math.floor(p * final.length);
      el.textContent = final.split("").map((ch, i) =>
        i < keep || ch === " " || ch === "," ? ch : GLYPHS[(Math.random() * GLYPHS.length) | 0]).join("");
      if (p < 1) requestAnimationFrame(step);
      else { el.textContent = final; delete el.dataset.busy; }
    };
    requestAnimationFrame(step);
  }

  // ---------------------------------------------------------- reveals
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      e.target.classList.add("in");
      e.target.querySelectorAll("[data-scramble]").forEach(scramble);
      if (e.target.matches("[data-scramble]")) scramble(e.target);
      io.unobserve(e.target);
    }
  }, { threshold: 0.18, rootMargin: "0px 0px -8% 0px" });
  document.querySelectorAll(".rv,[data-reveal],[data-scramble]").forEach((el) => io.observe(el));

  // hero headline: lines slide up in sequence
  document.querySelectorAll("[data-lines] .line>span").forEach((s, i) => {
    if (reduce) return;
    s.animate([{ transform: "translateY(105%)" }, { transform: "none" }],
      { duration: 1100, delay: 150 + i * 110, easing: "cubic-bezier(.16,1,.3,1)", fill: "backwards" });
  });


  // ---------------------------------------------------------- print, CSV
  // Delegated, so buttons drawn later by person.js work too.
  document.addEventListener("click", async (ev) => {
    if (ev.target.closest("[data-print]")) { window.print(); return; }
    const b = ev.target.closest("[data-csv]");
    if (!b) return;
    if (document.querySelector("table[data-capped]") && window.SeriescheckLoadAll) await window.SeriescheckLoadAll();
    const table = document.querySelector(`[data-table="${b.dataset.csv}"] table`);
    if (!table) return;
    const cell = (c) => c.innerText.replace(/\s+/g, " ").trim();
    const rows = [...table.rows].map((r) => [...r.cells].map(cell));
    // Add the EDGAR link for each filing as a last column.
    rows.forEach((r, i) => {
      if (i === 0) { r.push("SEC filing link"); return; }
      const link = [...table.rows[i].querySelectorAll("a[href]")].find((a) => a.href.includes("/Archives/edgar/"));
      r.push(link ? link.href : "");
    });
    // A cell starting with = + - @ could run as a formula in a spreadsheet; prefix it with a quote mark.
    const safe = (v) => (/^[=+@\t\r]/.test(v) || /^-[^\d.]/.test(v) ? "'" + v : v);
    const csv = rows.map((r) => r.map((v) => { v = safe(v); return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; }).join(",")).join("\n");
    const url = URL.createObjectURL(new Blob([csv + "\n"], { type: "text/csv" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: b.dataset.name || "filings.csv" });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  // ---------------------------------------------------------- phones
  // Label each table cell with its column name, so rows can stack on narrow screens.
  const labelCells = () => document.querySelectorAll("table.table").forEach((t) => {
    const heads = [...t.querySelectorAll("thead th")].map((th) => th.textContent.trim());
    t.querySelectorAll("tbody tr").forEach((tr) => [...tr.cells].forEach((td, i) => {
      if (heads[i]) td.dataset.label = heads[i];
    }));
  });
  labelCells();
  document.addEventListener("seriescheck:rendered", labelCells);
  // Wide charts scroll sideways on phones: start the issuer graph at its centre
  // and the timeline at its most recent end.
  const placeScroll = () => {
    document.querySelectorAll(".scroll-x").forEach((box) => {
      const extra = box.scrollWidth - box.clientWidth;
      if (extra <= 0) return;
      if (box.querySelector(".graph")) box.scrollLeft = extra / 2;
      else if (box.classList.contains("tl")) box.scrollLeft = extra;
    });
  };
  placeScroll();
  // Short search placeholders on narrow screens, so the hint is not cut off.
  if (window.innerWidth < 520) document.querySelectorAll("input[type=search][data-short]").forEach((i) => { i.placeholder = i.dataset.short; });
})();
