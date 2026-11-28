// Capture a reference site for design study: screenshots at several scroll
// points (to see scroll animations), the colors and fonts in use, and the
// stylesheets and scripts it loads. Output goes to ref/.
import { chromium } from "playwright";
import fs from "node:fs";

const url = process.argv[2];
const out = "ref";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch();

for (const [label, viewport] of [["desktop", { width: 1440, height: 900 }], ["mobile", { width: 390, height: 844 }]]) {
  const page = await browser.newPage({ viewport, deviceScaleFactor: 1 });
  const assets = [];
  page.on("response", (r) => {
    const t = r.request().resourceType();
    if (["stylesheet", "script", "font", "image"].includes(t)) assets.push(`${t}\t${r.status()}\t${r.url()}`);
  });
  await page.goto(url, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${out}/${label}-top.png` });
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  let i = 0;
  for (let y = 0; y < height && i < 30; y += Math.round(viewport.height * 0.8), i++) {
    await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
    await page.waitForTimeout(900);
    await page.screenshot({ path: `${out}/${label}-scroll-${String(i).padStart(2, "0")}.png` });
  }
  if (label === "desktop") {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(800);
    const btns = await page.$$("a.button, .button, a[class*=btn], button");
    for (let k = 0; k < Math.min(btns.length, 4); k++) {
      try {
        await btns[k].hover();
        await page.waitForTimeout(500);
        await btns[k].screenshot({ path: `${out}/hover-${k}.png` });
      } catch {}
    }
    await page.reload({ waitUntil: "domcontentloaded" });
    for (let f = 0; f < 8; f++) {
      await page.waitForTimeout(350);
      await page.screenshot({ path: `${out}/load-${f}.png` });
    }
    await page.waitForLoadState("networkidle");
    const styles = await page.evaluate(() => {
      const count = (m, k) => (m[k] = (m[k] || 0) + 1);
      const colors = {}, bgs = {}, fonts = {}, sizes = {}, radii = {}, transitions = {};
      for (const el of document.querySelectorAll("body *")) {
        if (el.offsetWidth === 0) continue;
        const cs = getComputedStyle(el);
        count(colors, cs.color); count(bgs, cs.backgroundColor); count(fonts, cs.fontFamily);
        count(sizes, `${cs.fontSize}/${cs.fontWeight}`); count(radii, cs.borderRadius);
        if (cs.transition && cs.transition !== "all 0s ease 0s") count(transitions, cs.transition);
        if (cs.backgroundImage !== "none") count(bgs, cs.backgroundImage.slice(0, 160));
      }
      const top = (m) => Object.entries(m).sort((a, b) => b[1] - a[1]).slice(0, 25);
      const sections = [...document.querySelectorAll("section, header, footer, [class*=section]")].slice(0, 40)
        .map((s) => ({ cls: String(s.className), h: s.offsetHeight, text: s.innerText.slice(0, 300) }));
      return { title: document.title, colors: top(colors), backgrounds: top(bgs), fonts: top(fonts),
        sizes: top(sizes), radii: top(radii), transitions: top(transitions), sections,
        webflow: !!window.Webflow, gsap: !!window.gsap, lottie: !!window.lottie };
    });
    fs.writeFileSync(`${out}/styles.json`, JSON.stringify(styles, null, 2));
    fs.writeFileSync(`${out}/page.html`, await page.content());
  }
  fs.writeFileSync(`${out}/assets-${label}.tsv`, assets.join("\n"));
  await page.close();
}
await browser.close();
