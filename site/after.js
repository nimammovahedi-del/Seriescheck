// Filters, search and sort for the "Raised after an SEC action" page.
// All cards are already in the page; this only hides, shows and reorders them.
(function () {
  const form = document.querySelector("[data-filters]");
  const box = document.querySelector("[data-cards]");
  if (!form || !box) return;
  const cards = [...box.querySelectorAll(".pcard")];
  const count = document.querySelector("[data-count]");
  const none = document.querySelector("[data-none]");
  let kind = "", limit = 30;
  const PAGE = 30;
  // Long lists are drawn 30 cards at a time, so phones don't lay out hundreds at once.
  const more = document.createElement("p");
  more.className = "more-row";
  more.innerHTML = '<button class="btn btn-line" type="button">Show more</button>';
  box.after(more);
  more.querySelector("button").addEventListener("click", () => { limit += PAGE; apply(true); });
  form.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
    kind = b.dataset.kind;
    form.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
    apply();
  }));
  const val = (n) => form.elements[n].value;
  function apply(keepLimit) {
    if (keepLimit !== true) limit = PAGE;
    const words = val("q").toLowerCase().split(/\s+/).filter(Boolean);
    const year = val("year"), min = +val("min"), sort = val("sort"), r506 = form.elements.r506 && form.elements.r506.checked;
    let shown = 0;
    for (const c of cards) {
      const d = c.dataset;
      const ok = words.every((w) => d.q.includes(w)) &&
        (!kind || d.kind.split(" ").includes(kind)) &&
        (!year || d.years.split(" ").includes(year)) &&
        +d.sold >= min && (!r506 || d.r506 === "1");
      c._ok = ok; if (ok) shown++;
    }
    const key = {
      latest: (c) => c.dataset.latest, sold: (c) => +c.dataset.sold,
      gap: (c) => -(+c.dataset.gap || 1e9), name: (c) => c.querySelector("h3").textContent,
    }[sort];
    const sorted = cards.slice().sort((a, b) => {
      const x = key(a), y = key(b);
      return sort === "name" ? String(x).localeCompare(y) : (x < y ? 1 : x > y ? -1 : 0);
    });
    let n = 0;
    sorted.forEach((c) => { box.appendChild(c); c.hidden = !(c._ok && n++ < limit); });
    more.hidden = shown <= limit;
    more.querySelector("button").textContent = `Show ${Math.min(PAGE, shown - limit)} more of ${shown - limit}`;
    count.textContent = shown === 1 ? "1 person" : `${shown} people`;
    none.hidden = shown > 0;
    // Keep the filters in the address so a filtered view can be shared or bookmarked.
    const u = new URL(location.href);
    const set = (k, v) => (v ? u.searchParams.set(k, v) : u.searchParams.delete(k));
    set("q", val("q").trim()); set("kind", kind); set("year", year); set("min", min ? String(min) : "");
    set("r506", r506 ? "1" : ""); set("sort", sort === "latest" ? "" : sort);
    history.replaceState(null, "", u.pathname + u.search + u.hash);
  }
  form.addEventListener("input", () => apply());
  form.addEventListener("change", () => apply());
  const params = new URLSearchParams(location.search);
  const pick = (name, v) => { const el = form.elements[name]; if (el && v != null && [...(el.options || [])].some((o) => o.value === v)) el.value = v; };
  if (params.get("q")) form.elements.q.value = params.get("q");
  pick("year", params.get("year")); pick("min", params.get("min")); pick("sort", params.get("sort"));
  if (params.get("r506") === "1" && form.elements.r506) form.elements.r506.checked = true;
  const k = params.get("kind");
  if (k) form.querySelectorAll(".seg button").forEach((x) => { if (x.dataset.kind === k) { kind = k; } x.classList.toggle("on", x.dataset.kind === kind); });
  apply();
})();
