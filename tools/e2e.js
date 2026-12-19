// Functional checks of the live site in a real browser, at desktop and phone size.
// Run in GitHub Actions (the build container cannot reach pages.dev):
//   node tools/e2e.js https://seriescheck.pages.dev audit
// Writes audit/e2e.json and screenshots in audit/shots/.
const { chromium, devices } = require("playwright");
const fs = require("fs");
const path = require("path");

const SITE = process.argv[2] || "https://seriescheck.pages.dev";
const OUT = process.argv[3] || "audit";
fs.mkdirSync(path.join(OUT, "shots"), { recursive: true });
let axeSrc = "";
try { axeSrc = fs.readFileSync(require.resolve("axe-core/axe.min.js"), "utf8"); } catch (e) {}

const R = { site: SITE, when: new Date().toISOString(), checks: [], pages: {}, axe: {} };
const check = (name, ok, detail) => { R.checks.push({ name, ok: !!ok, detail }); console.log(ok ? "PASS" : "FAIL", name, detail ? JSON.stringify(detail).slice(0, 300) : ""); };

async function watch(page, key) {
  const info = { console: [], failed: [], bytes: 0, requests: 0 };
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") info.console.push(m.text().slice(0, 200)); });
  page.on("pageerror", (e) => info.console.push("pageerror: " + String(e).slice(0, 200)));
  page.on("requestfailed", (r) => info.failed.push(r.url() + " " + (r.failure() || {}).errorText));
  page.on("response", async (r) => {
    info.requests++;
    if (r.status() >= 400 && !r.url().includes("no-such-page")) info.failed.push(`${r.status()} ${r.url()}`);
    try { const h = await r.headerValue("content-length"); info.bytes += +h || 0; } catch (e) {}
  });
  R.pages[key] = info;
  return info;
}

async function axe(page, key) {
  if (!axeSrc) return;
  await page.addScriptTag({ content: axeSrc });
  const res = await page.evaluate(async () => {
    const r = await window.axe.run(document, { resultTypes: ["violations"] });
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, help: v.help, sample: v.nodes.slice(0, 2).map((n) => n.target.join(" ")) }));
  });
  R.axe[key] = res;
}

async function typeSearch(page, text) {
  await page.fill("#q", "");
  await page.waitForTimeout(300);
  // Clear old results so a slow first fetch is not mistaken for an answer.
  await page.evaluate(() => { document.querySelector("#results").innerHTML = ""; });
  const t0 = Date.now();
  await page.type("#q", text, { delay: 20 });
  await page.waitForTimeout(250);
  await page.waitForFunction(() => document.querySelector("#results").innerHTML.trim().length > 0, null, { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(400);
  const ms = Date.now() - t0;
  return page.evaluate((ms) => ({
    ms,
    results: document.querySelectorAll("#results .result").length,
    links: [...document.querySelectorAll("#results .result h3 a")].slice(0, 5).map((a) => a.getAttribute("href")),
    text: document.querySelector("#results").innerText.slice(0, 300),
    url: location.href,
  }), ms);
}

async function run(label, ctxOpts) {
  const b = await chromium.launch();
  const ctx = await b.newContext(ctxOpts);
  const shot = (p, n, full) => p.screenshot({ path: path.join(OUT, "shots", `${label}-${n}.png`), fullPage: !!full }).catch(() => {});

  // ------------------------------------------------------------ home + search
  let p = await ctx.newPage();
  await watch(p, `${label}:home`);
  let resp = await p.goto(SITE + "/", { waitUntil: "networkidle" });
  check(`${label} home 200`, resp.status() === 200, resp.status());
  if (label === "desktop") await axe(p, "home");
  await shot(p, "home");
  const cases = [
    ["two names", "John Smith"], ["reversed order", "Smith John"], ["famous person", "Mark Cuban"],
    ["single word", "Cuban"], ["suffix", "John Smith Jr"], ["lowercase", "mark cuban"],
    ["accent", "José Garcia"], ["hyphen", "Mary Smith-Jones"], ["typo", "Mark Cubann"],
    ["nickname", "Bob Smith"], ["middle initial", "John A. Smith"], ["no such person", "Zzqx Qqzz"],
  ];
  R.search = {};
  for (const [k, q] of cases) R.search[k] = { q, ...(await typeSearch(p, q)) };
  check(`${label} search finds Mark Cuban`, R.search["famous person"].links.some((h) => h && h.includes("cuban")), R.search["famous person"]);
  check(`${label} one-word search lists last names`, R.search["single word"].results > 0, R.search["single word"].text);
  check(`${label} typo still finds Mark Cuban`, R.search["typo"].links.some((h) => h && h.includes("cuban")), R.search["typo"].text);
  check(`${label} suffix ignored`, R.search["suffix"].results > 0, R.search["suffix"].text);
  check(`${label} search URL updates for sharing`, R.search["famous person"].url.includes("q="), R.search["famous person"].url);
  await shot(p, "search-results");
  // Company tab
  await p.click('[data-mode="co"]');
  R.search_co = {};
  for (const [k, q] of [["prefix", "Fireside"], ["the prefix", "The Fireside"], ["second word", "Capital Partners"], ["short", "Ac"], ["llc", "Acme LLC"], ["fund", "Millennium"]])
    R.search_co[k] = { q, ...(await typeSearch(p, q)) };
  check(`${label} company search finds Millennium`, R.search_co.fund.results > 0, R.search_co.fund);
  await shot(p, "search-co");
  // Keyboard: Enter submits without reload
  await p.click('[data-mode="person"]');
  await p.fill("#q", "Mark Cuban"); await p.press("#q", "Enter"); await p.waitForTimeout(800);
  check(`${label} enter key keeps page`, p.url().startsWith(SITE), p.url());
  await p.close();

  // Prefilled query
  p = await ctx.newPage(); await watch(p, `${label}:prefill`);
  await p.goto(SITE + "/?q=Mark%20Cuban#top", { waitUntil: "networkidle" }); await p.waitForTimeout(1200);
  check(`${label} ?q= prefill runs search`, await p.evaluate(() => document.querySelectorAll("#results .result").length > 0));
  await p.goto(SITE + "/?type=co&q=Millennium", { waitUntil: "networkidle" }); await p.waitForTimeout(1200);
  check(`${label} ?type=co prefill`, await p.evaluate(() => document.querySelectorAll("#results .result").length > 0));
  await p.close();

  // ------------------------------------------------------------ feed
  p = await ctx.newPage(); await watch(p, `${label}:feed`);
  resp = await p.goto(SITE + "/feed/", { waitUntil: "networkidle" });
  check(`${label} feed 200`, resp.status() === 200);
  if (label === "desktop") await axe(p, "feed");
  const feed = { total: await p.locator(".pcard").count() };
  const visible = () => p.evaluate(() => [...document.querySelectorAll(".pcard")].filter((c) => !c.hidden).length);
  const countText = () => p.evaluate(() => (document.querySelector("[data-count]") || {}).textContent);
  feed.kinds = {};
  for (const b of await p.locator(".seg button").all()) {
    await b.click(); await p.waitForTimeout(150);
    feed.kinds[(await b.textContent()).trim()] = [await visible(), await countText()];
  }
  await p.locator(".seg button").first().click();
  const years = await p.$$eval("select[name=year] option", (o) => o.map((x) => x.value));
  feed.years = {};
  for (const y of years.slice(0, 4)) { await p.selectOption("select[name=year]", y); await p.waitForTimeout(100); feed.years[y || "any"] = await visible(); if (y) feed.url_with_year = p.url(); }
  await p.selectOption("select[name=year]", "");
  const mins = await p.$$eval("select[name=min] option", (o) => o.map((x) => x.value));
  feed.mins = {};
  for (const m of mins) { await p.selectOption("select[name=min]", m); await p.waitForTimeout(100); feed.mins[m] = await visible(); }
  await p.selectOption("select[name=min]", mins[0]);
  if (await p.locator("input[name=r506]").count()) { await p.check("input[name=r506]"); await p.waitForTimeout(100); feed.r506 = await visible(); await p.uncheck("input[name=r506]"); }
  const sorts = await p.$$eval("select[name=sort] option", (o) => o.map((x) => x.value));
  feed.sorts = {};
  for (const s of sorts) { await p.selectOption("select[name=sort]", s); await p.waitForTimeout(150); feed.sorts[s] = await p.$$eval(".pcard:not([hidden]) h3", (h) => h.slice(0, 3).map((x) => x.textContent.trim())); }
  await p.fill("input[name=q]", "zzzz-nothing"); await p.waitForTimeout(150);
  feed.none_shown = await p.evaluate(() => !document.querySelector("[data-none]").hidden);
  await p.fill("input[name=q]", "");
  feed.url_after_filter = p.url();
  R.feed = feed;
  check(`${label} feed has cards`, feed.total > 0, feed.total);
  check(`${label} feed empty message`, feed.none_shown);
  check(`${label} feed filters reflected in URL`, (feed.url_with_year || "").includes("year"), feed.url_with_year);
  await shot(p, "feed");
  await p.close();

  // ------------------------------------------------------------ person pages
  const people = ["/p/mark-cuban-02b26c/", "/p/israel-a-englander-437884/"];
  p = await ctx.newPage();
  await p.goto(SITE + "/feed/", { waitUntil: "domcontentloaded" });
  const fromFeed = await p.$$eval(".pcard a[href^='/p/']", (a) => [...new Set(a.map((x) => x.getAttribute("href")))].slice(0, 3));
  people.push(...fromFeed);
  await p.close();
  R.person = {};
  for (const u of people) {
    p = await ctx.newPage(); const w = await watch(p, `${label}:${u}`);
    resp = await p.goto(SITE + u, { waitUntil: "networkidle" });
    const info = await p.evaluate(() => ({
      h1: (document.querySelector("h1") || {}).textContent,
      actions: document.querySelectorAll(".action").length,
      csv: (document.querySelector("a[href$='.csv'], a[download]") || {}).href || null,
      print: !!document.querySelector("[data-print], button[onclick*=print]"),
      sw: document.documentElement.scrollWidth, vw: innerWidth,
      edgar: [...document.querySelectorAll("a[href*='sec.gov']")].length,
      emptyHref: [...document.querySelectorAll("a")].filter((a) => !a.getAttribute("href")).length,
    }));
    info.status = resp.status();
    if (info.csv) { const r2 = await ctx.request.get(info.csv); info.csv_status = r2.status(); info.csv_type = r2.headers()["content-type"]; info.csv_head = (await r2.text()).slice(0, 160); }
    R.person[u] = info;
    check(`${label} person ${u} ok`, info.status === 200 && info.sw <= info.vw + 1 && !w.console.length, { ...info, console: w.console.slice(0, 3) });
    if (label === "desktop" && u === people[0]) await axe(p, "person");
    await shot(p, "person-" + u.split("/")[2], label === "phone");
    // issuer page from this person
    const iss = await p.$$eval("a[href^='/i/']", (a) => a.map((x) => x.getAttribute("href"))[0]);
    if (iss && !R.issuer) {
      const p2 = await ctx.newPage(); await watch(p2, `${label}:issuer`);
      const r3 = await p2.goto(SITE + iss, { waitUntil: "networkidle" });
      R.issuer = { url: iss, status: r3.status(), people: await p2.locator("a[href^='/p/']").count() };
      await shot(p2, "issuer");
      if (label === "desktop") await axe(p2, "issuer");
      await p2.close();
    }
    await p.close();
  }

  // ------------------------------------------------------------ new pages (2026-12-19)
  p = await ctx.newPage(); await watch(p, `${label}:company`);
  await p.goto(SITE + "/?q=capital&type=co", { waitUntil: "networkidle" }); await p.waitForTimeout(1500);
  const coHref = (await p.$$eval(".result h3 a", (as) => as.map((a) => a.getAttribute("href"))))[0] || "/company/?cik=0";
  await p.goto(SITE + coHref, { waitUntil: "networkidle" }); await p.waitForTimeout(800);
  const coTxt = await p.locator("main").innerText();
  check(`${label} company check renders`, /People named on its filings/.test(coTxt), coTxt.slice(0, 160));
  if (label === "desktop") await axe(p, "company");
  await shot(p, "company");
  await p.click("main [data-watch]"); await p.waitForTimeout(800);
  const navN = await p.locator("[data-watch-nav]").innerText().catch(() => "");
  check(`${label} watch adds nav count`, /1/.test(navN), navN);
  await p.goto(SITE + "/watching/", { waitUntil: "networkidle" }); await p.waitForTimeout(800);
  const wTxt = await p.locator("main [data-watching]").innerText();
  check(`${label} watching page lists item`, /No change|Changed/.test(wTxt), wTxt.slice(0, 160));
  if (label === "desktop") await axe(p, "watching");
  await shot(p, "watching");
  await p.close();
  p = await ctx.newPage(); await watch(p, `${label}:lists`);
  resp = await p.goto(SITE + "/lists/", { waitUntil: "networkidle" });
  check(`${label} lists 200`, resp.status() === 200);
  if (label === "desktop") await axe(p, "lists");
  await shot(p, "lists");
  const firstList = await p.$$eval("main a[href^='/lists/']", (as) => as.map((a) => a.getAttribute("href")).filter((h) => h !== "/lists/"));
  for (const h of firstList.slice(0, 7)) {
    const r2 = await p.goto(SITE + h, { waitUntil: "domcontentloaded" });
    check(`${label} list ${h}`, r2.status() === 200, r2.status());
  }
  await p.close();
  p = await ctx.newPage(); await watch(p, `${label}:person-dyn`);
  await p.goto(SITE + "/?q=smith", { waitUntil: "networkidle" }); await p.waitForTimeout(1500);
  const dyn = await p.$$eval(".result h3 a", (as) => as.map((a) => a.getAttribute("href")).filter((h) => h.startsWith("/person/")));
  check(`${label} search links people without a page`, dyn.length > 0, dyn.slice(0, 3));
  if (dyn.length) {
    await p.goto(SITE + dyn[0], { waitUntil: "networkidle" }); await p.waitForTimeout(800);
    const pt = await p.locator("main").innerText();
    check(`${label} shared person page renders`, /Filings that name this person/.test(pt), pt.slice(0, 160));
    if (label === "desktop") await axe(p, "person-dyn");
    await shot(p, "person-dyn");
  }
  await p.close();

  // ------------------------------------------------------------ method, 404, theme
  p = await ctx.newPage(); await watch(p, `${label}:method`);
  resp = await p.goto(SITE + "/method/", { waitUntil: "networkidle" });
  check(`${label} method 200`, resp.status() === 200);
  if (label === "desktop") await axe(p, "method");
  await shot(p, "method");
  const before = await p.evaluate(() => document.documentElement.dataset.theme || "dark");
  await p.click("[data-theme-toggle]"); await p.waitForTimeout(300);
  await p.goto(SITE + "/feed/", { waitUntil: "domcontentloaded" });
  const after = await p.evaluate(() => document.documentElement.dataset.theme || "dark");
  check(`${label} theme toggle persists`, before !== after, { before, after });
  await p.close();
  p = await ctx.newPage();
  resp = await p.goto(SITE + "/no-such-page", { waitUntil: "domcontentloaded" });
  check(`${label} 404 status`, resp.status() === 404, resp.status());
  await shot(p, "404");
  await p.close();
  await b.close();
}

(async () => {
  // Plain HTTP checks
  const b = await chromium.launch(); const ctx = await b.newContext();
  R.http = {};
  for (const u of ["/", "/feed/", "/feed.xml", "/sitemap.xml", "/robots.txt", "/data/reviewed-links.csv", "/data/raised-after-an-action.csv",
    "/search/index.json", "/search/co/index.json", "/stats.json", "/style.css", "/app.js", "/img/og.png", "/site.webmanifest", "/favicon.ico", "/p/mark-cuban-02b26c/", "/d/meta.json", "/c/meta.json", "/lists/", "/watching/", "/watch.js", "/person.js"]) {
    const r = await ctx.request.get(SITE + u);
    const h = r.headers();
    R.http[u] = { status: r.status(), type: h["content-type"], cache: h["cache-control"], bytes: (await r.body()).length, encoding: h["content-encoding"] || "" };
  }
  await b.close();
  try { await run("desktop", { viewport: { width: 1280, height: 860 } }); } catch (e) { R.error_desktop = String(e); console.error(e); }
  try { await run("phone", { ...devices["iPhone 13"] }); } catch (e) { R.error_phone = String(e); console.error(e); }
  fs.writeFileSync(path.join(OUT, "e2e.json"), JSON.stringify(R, null, 1));
})();
