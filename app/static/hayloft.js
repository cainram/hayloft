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

// Show times on this computer's clock. "ago" ones say how long ago, in days.
function showTimes() {
  for (const time of document.querySelectorAll("time.ago")) {
    const then = new Date(time.dateTime);
    const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(then).setHours(0, 0, 0, 0)) / 864e5);
    if (days === 0) time.textContent = then.getHours() < 7 ? "last night" : "today";
    else if (days === 1) time.textContent = then.getHours() >= 18 ? "last night" : "yesterday";
    else if (days < 7) time.textContent = `${days} days ago`;
    else time.textContent = "on " + then.toLocaleDateString([], { dateStyle: "long" });
  }
  for (const time of document.querySelectorAll("time:not(.ago)")) {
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

// Picking several things in the Loft, or all that is shown, to download as one zip
// or trash. What is picked stays picked while searching or reviewing, even when it
// isn't in the list just now. Download sends them as a form, as a whole Loft is too
// long for a link. Each pick keeps what its box says when the album is incomplete,
// such as "Paper Lanterns, 9 of 12 tracks", so the bar can say so before Download.
const picked = new Map();

function incompletePicked() {
  return [...picked].filter(([, about]) => about).map(([item]) => item);
}

function showPicked() {
  const bar = document.getElementById("picked");
  if (!bar) return;
  const boxes = [...document.querySelectorAll(".pick")];
  for (const box of boxes) {
    box.checked = picked.has(box.value);
    if (box.checked) picked.set(box.value, box.dataset.incomplete || ""); // it may be whole now
  }
  const all = document.querySelector(".pick-all");
  if (all) {
    const shown = boxes.filter((box) => box.checked).length;
    all.checked = shown > 0 && shown === boxes.length;
    all.indeterminate = shown > 0 && shown < boxes.length;
  }
  bar.hidden = !picked.size;
  bar.querySelector("p").textContent = `${picked.size} selected`;
  const items = picked.size === 1 ? "1 item" : `${picked.size} items`;
  bar.querySelector(".danger").setAttribute("hx-confirm", `Are you sure you want to move ${items} to the Trash?`);
  const incomplete = [...picked.values()].filter(Boolean);
  const line = bar.querySelector(".incomplete");
  line.hidden = !incomplete.length;
  line.textContent = incomplete.length === 1 ? `Incomplete: ${incomplete[0]}` : `${incomplete.length} incomplete albums`;
  bar.querySelector(".review").hidden = !incomplete.length || !!document.getElementById("reviewing");
  const form = bar.querySelector("form");
  form.querySelectorAll("input").forEach((input) => input.remove());
  for (const item of picked.keys()) {
    form.append(Object.assign(document.createElement("input"), { type: "hidden", name: "item", value: item }));
  }
}
function pick(box, on) {
  if (on) picked.set(box.value, box.dataset.incomplete || "");
  else picked.delete(box.value);
}
document.addEventListener("change", (event) => {
  if (event.target.matches(".pick-all")) {
    // Everything shown just now: the whole Loft, or what the search found.
    for (const box of document.querySelectorAll(".pick")) pick(box, event.target.checked);
  } else if (event.target.matches(".pick")) {
    pick(event.target, event.target.checked);
  } else return;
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

// Playing an album's tracks, to check how they sound before taking them away.
// Goes on to the next track by itself, and stops when the page is left.
document.addEventListener("DOMContentLoaded", () => {
  const bar = document.getElementById("player");
  if (!bar) return;
  const sound = new Audio();
  const buttons = [...document.querySelectorAll("[data-play]")];
  const [toggle, title, slider] = [".play", ".title", "input"].map((part) => bar.querySelector(part));
  const [passed, length] = bar.querySelectorAll(".time");
  let current = null;

  const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

  function show() {
    const playing = !sound.paused && !sound.error;
    for (const button of [...buttons, toggle]) {
      const active = playing && (button === current || button === toggle);
      const word = active ? "Pause" : "Play";
      button.classList.toggle("playing", active);
      button.title = word;
      button.setAttribute("aria-label", `${word} ${(button === toggle ? current : button)?.dataset.title ?? ""}`);
    }
    slider.max = sound.duration || 0;
    slider.value = sound.currentTime;
    passed.textContent = clock(sound.currentTime);
    length.textContent = clock(sound.duration || 0);
  }

  function play(button) {
    if (button !== current || sound.error) {
      current = button;
      sound.src = button.dataset.play;
      title.textContent = button.dataset.title;
      title.classList.remove("problem");
      bar.classList.remove("broken");
      bar.hidden = false;
    }
    sound.play().catch(() => {}); // the "error" below says what went wrong
  }

  for (const button of buttons) {
    button.addEventListener("click", () => (button === current && !sound.paused ? sound.pause() : play(button)));
  }
  toggle.addEventListener("click", () => (sound.paused ? play(current) : sound.pause()));
  bar.querySelector(".close").addEventListener("click", () => {
    sound.pause();
    sound.removeAttribute("src");
    sound.load();
    current = null;
    bar.hidden = true;
    show();
  });
  slider.addEventListener("input", () => (sound.currentTime = slider.value));
  for (const change of ["play", "pause", "timeupdate", "durationchange"]) sound.addEventListener(change, show);
  sound.addEventListener("ended", () => {
    const next = buttons[buttons.indexOf(current) + 1];
    if (next) play(next);
  });
  sound.addEventListener("error", () => {
    title.textContent = `“${current.dataset.title}” can't be played. Its file may be gone or damaged.`;
    title.classList.add("problem");
    bar.classList.add("broken");
    show();
  });
  addEventListener("pagehide", () => sound.pause());
});

// The results on the Find page are replaced every second while they are checked.
// Counting from the same moment each time keeps their spinners turning smoothly.
document.addEventListener("htmx:afterSwap", () => {
  for (const mark of document.querySelectorAll(".mark.checking")) {
    for (const turning of mark.getAnimations()) turning.startTime = 0;
  }
});
