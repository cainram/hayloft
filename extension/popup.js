import { sendCookies } from "./send.js";

const send = document.getElementById("send");
const message = document.getElementById("message");

function show({ ok, message: text }, time) {
  message.textContent = time ? `${text} (${new Date(time).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })})` : text;
  message.className = ok ? "" : "problem";
}

const { last } = await chrome.storage.local.get("last");
if (last) show(last, last.time);

send.addEventListener("click", async () => {
  send.disabled = true;
  show({ ok: true, message: "Sending…" });
  show(await sendCookies());
  send.disabled = false;
});

document.getElementById("options").addEventListener("click", () => chrome.runtime.openOptionsPage());
