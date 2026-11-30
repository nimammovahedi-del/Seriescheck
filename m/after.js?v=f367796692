// Filters, search and sort for the "Raised after an SEC action" page.
// All cards are already in the page; this only hides, shows and reorders them.
(function () {
  const form = document.querySelector("[data-filters]");
  const box = document.querySelector("[data-cards]");
  if (!form || !box) return;
  const cards = [...box.querySelectorAll(".pcard")];
  const count = document.querySelector("[data-count]");
  const none = document.querySelector("[data-none]");
  let kind = "";
  form.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
    kind = b.dataset.kind;
    form.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
    apply();
  }));
  const val = (n) => form.elements[n].value;
  function apply() {
    const words = val("q").toLowerCase().split(/\s+/).filter(Boolean);
    const year = val("year"), min = +val("min"), sort = val("sort"), r506 = form.elements.r506 && form.elements.r506.checked;
    let shown = 0;
    for (const c of cards) {
      const d = c.dataset;
      const ok = words.every((w) => d.q.includes(w)) &&
        (!kind || d.kind.split(" ").includes(kind)) &&
        (!year || d.years.split(" ").includes(year)) &&
        +d.sold >= min && (!r506 || d.r506 === "1");
      c.hidden = !ok; if (ok) shown++;
    }
    const key = {
      latest: (c) => c.dataset.latest, sold: (c) => +c.dataset.sold,
      gap: (c) => -(+c.dataset.gap || 1e9), name: (c) => c.querySelector("h3").textContent,
    }[sort];
    const sorted = cards.slice().sort((a, b) => {
      const x = key(a), y = key(b);
      return sort === "name" ? String(x).localeCompare(y) : (x < y ? 1 : x > y ? -1 : 0);
    });
    sorted.forEach((c) => box.appendChild(c));
    count.textContent = shown === 1 ? "1 person" : `${shown} people`;
    none.hidden = shown > 0;
  }
  form.addEventListener("input", apply);
  form.addEventListener("change", apply);
  const q = new URLSearchParams(location.search).get("q");
  if (q) { form.elements.q.value = q; }
  apply();
})();
