// The catalogue remains usable as a list when JavaScript is unavailable.
const filters = document.querySelector("#filters");
if (filters) {
  const search = document.querySelector("#search");
  const category = document.querySelector("#category");
  const groups = document.querySelectorAll(".group");
  function filterLabs() {
    const query = search.value.trim().toLowerCase();
    let count = 0;
    for (const group of groups) {
      let visible = 0;
      for (const row of group.querySelectorAll("li")) {
        const terms = (row.dataset.name + " " + row.textContent).toLowerCase();
        row.hidden =
          (category.value && category.value !== group.dataset.category) ||
          !terms.includes(query);
        if (!row.hidden) visible++;
      }
      group.hidden = visible === 0;
      count += visible;
    }
    document.querySelector("#match-count").textContent =
      count + (count === 1 ? " lab" : " labs");
    document.querySelector("#empty").hidden = count !== 0;
  }
  filters.hidden = false;
  filters.addEventListener("input", filterLabs);
  document.querySelector("#clear").onclick = () => {
    search.value = category.value = "";
    filterLabs();
    search.focus();
  };
  filterLabs();
}

const outline = document.querySelector("#outline");
if (outline) {
  const headings = [...document.querySelectorAll("#reading h2")];
  const links = headings.map((heading, index) => {
    if (!heading.id) heading.id = "section-" + (index + 1);
    const link = document.createElement("a");
    link.href = "#" + encodeURIComponent(heading.id);
    link.textContent = heading.textContent;
    outline.append(link);
    return link;
  });
  outline.hidden = !headings.length;
  const main = document.querySelector("main");
  function markSection() {
    const top =
      main.getBoundingClientRect().top + (innerWidth <= 760 ? 86 : 42);
    let active = -1;
    headings.forEach((heading, index) => {
      if (heading.getBoundingClientRect().top <= top) active = index;
    });
    links.forEach((link, index) => {
      if (index === active) link.setAttribute("aria-current", "location");
      else link.removeAttribute("aria-current");
    });
  }
  main.addEventListener("scroll", markSection, { passive: true });
  window.addEventListener("resize", markSection);
  markSection();
}
