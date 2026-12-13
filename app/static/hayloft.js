// The theme: follow the computer's setting until the switch is used, then
// remember the choice in this browser. Runs before the page is drawn, so the
// wrong theme never flashes up.
const computerIsDark = matchMedia("(prefers-color-scheme: dark)");

function isDark() {
  const chosen = localStorage.getItem("theme");
  return chosen ? chosen === "dark" : computerIsDark.matches;
}

function showTheme() {
  document.documentElement.dataset.theme = isDark() ? "dark" : "light";
  const box = document.getElementById("dark");
  if (box) box.checked = isDark();
}

showTheme();
computerIsDark.addEventListener("change", showTheme);
addEventListener("storage", showTheme);
addEventListener("pageshow", showTheme);

document.addEventListener("DOMContentLoaded", () => {
  showTheme();
  document.getElementById("dark").addEventListener("change", (event) => {
    localStorage.setItem("theme", event.target.checked ? "dark" : "light");
    showTheme();
  });
});

// Show times on this computer's clock.
function showTimes() {
  for (const time of document.querySelectorAll("time")) {
    time.textContent = new Date(time.dateTime).toLocaleString([], {
      dateStyle: "long",
      timeStyle: "short",
    });
  }
}
document.addEventListener("DOMContentLoaded", showTimes);
document.addEventListener("htmx:afterSwap", showTimes);

// The Copy buttons on the Settings page. Browsers only offer the newer way of
// copying on https pages, and Hayloft usually isn't one.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  document.getElementById(button.dataset.copy).select();
  document.execCommand("copy");
  button.textContent = "Copied";
  setTimeout(() => (button.textContent = "Copy"), 1500);
});

// Picking several things in the Loft, to download as one zip or trash. What is picked
// stays picked while searching, even when it isn't in the list just now.
const picked = new Set();

function showPicked() {
  const bar = document.getElementById("picked");
  if (!bar) return;
  for (const box of document.querySelectorAll(".pick")) box.checked = picked.has(box.value);
  bar.hidden = !picked.size;
  bar.querySelector("p").textContent = `${picked.size} selected`;
  const items = picked.size === 1 ? "1 item" : `${picked.size} items`;
  bar.querySelector(".danger").setAttribute("hx-confirm", `Are you sure you want to move ${items} to the Trash?`);
  bar.querySelector("a").href = "/library/zip?" + [...picked].map((item) => `item=${item}`).join("&");
}
document.addEventListener("change", (event) => {
  if (!event.target.matches(".pick")) return;
  if (event.target.checked) picked.add(event.target.value);
  else picked.delete(event.target.value);
  showPicked();
});
document.addEventListener("click", (event) => {
  if (event.target.closest("#picked .clear")) picked.clear();
  else if (event.target.closest("li [hx-delete]")) picked.delete(event.target.closest("li").querySelector(".pick")?.value);
  else return;
  showPicked();
});
document.addEventListener("htmx:afterRequest", (event) => {
  if (!event.detail.successful || !event.target.matches("#picked .danger")) return;
  picked.clear();
  showPicked();
});
document.addEventListener("htmx:afterSwap", showPicked);
addEventListener("pageshow", showPicked);
