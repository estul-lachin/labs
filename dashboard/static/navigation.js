// The catalogue remains usable as a list when JavaScript is unavailable.
const filters = document.querySelector("#filters");
if (filters) {
  const search = document.querySelector("#search");
  const category = document.querySelector("#category");
  const progress = document.querySelector("#progress");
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
          (progress.value === "passed" && row.dataset.passed !== "yes") ||
          (progress.value === "todo" && row.dataset.passed === "yes") ||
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
    search.value = category.value = progress.value = "";
    filterLabs();
    search.focus();
  };
  filterLabs();
}

const outline = document.querySelector("#outline");
if (outline) {
  const main = document.querySelector("main");
  let headings = [];
  let links = [];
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
  // Built once on load, and again when notes.js swaps in a freshly rendered README.
  function buildOutline() {
    headings = [...document.querySelectorAll("#reading h2")];
    for (const link of links) link.remove();
    links = headings.map((heading, index) => {
      if (!heading.id) heading.id = "section-" + (index + 1);
      const link = document.createElement("a");
      link.href = "#" + encodeURIComponent(heading.id);
      link.textContent = heading.textContent;
      outline.append(link);
      return link;
    });
    outline.hidden = !headings.length;
    markSection();
  }
  main.addEventListener("scroll", markSection, { passive: true });
  window.addEventListener("resize", markSection);
  document.addEventListener("reading-updated", buildOutline);
  buildOutline();
}

// Home page: labs with running containers, so they are easy to find and stop.
const runningSection = document.querySelector("#running");
if (runningSection) {
  const list = document.querySelector("#running-list");
  const problem = document.querySelector("#running-error");
  async function showRunning() {
    if (document.hidden) return;
    try {
      const response = await fetch("/running", { cache: "no-store" });
      const data = await response.json().catch(() => null);
      if (!response.ok || !Array.isArray(data))
        throw new Error((data && data.detail) || "Could not list running labs.");
      list.replaceChildren(
        ...data.map(({ name, title }) => {
          const item = document.createElement("li");
          const link = document.createElement("a");
          link.href = "/labs/" + encodeURIComponent(name) + "/";
          const label = document.createElement("span");
          label.className = "category";
          label.textContent = "● Running";
          const heading = document.createElement("h3");
          heading.textContent = title;
          const action = document.createElement("span");
          action.className = "card-action";
          action.textContent = "Continue ↗";
          link.append(label, heading, action);
          item.append(link);
          return item;
        }),
      );
      runningSection.hidden = data.length === 0;
      for (const row of document.querySelectorAll(".library li"))
        row.classList.toggle("is-running", data.some((lab) => lab.name === row.dataset.name));
      problem.hidden = true;
    } catch (error) {
      problem.textContent = error.message;
      problem.hidden = false;
    }
  }
  showRunning();
  setInterval(showRunning, 10000);
  document.addEventListener("visibilitychange", showRunning);
}
