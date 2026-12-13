import { sendCookies } from "./send.js";

const address = document.getElementById("address");
const key = document.getElementById("key");
const message = document.getElementById("message");

function show(text, ok) {
  message.textContent = text;
  message.className = ok ? "" : "problem";
}

const saved = await chrome.storage.local.get(["address", "key"]);
address.value = saved.address ?? "";
key.value = saved.key ?? "";

document.querySelector("form").addEventListener("submit", async (event) => {
  event.preventDefault();

  let url;
  try {
    const typed = address.value.trim();
    url = new URL(typed.includes("://") ? typed : `http://${typed}`);
    if (!/^https?:$/.test(url.protocol)) throw new Error();
  } catch {
    return show("That address doesn't look right.", false);
  }

  // Chrome asks you to allow this one address, and no other.
  const allowed = await chrome.permissions.request({
    origins: [`${url.protocol}//${url.hostname}/*`],
  });
  if (!allowed) return show("Chrome needs your permission to reach Hayloft. Click Save again.", false);

  address.value = url.origin;
  await chrome.storage.local.set({ address: url.origin, key: key.value.trim() });
  show("Saved. Sending your cookies…", true);
  const result = await sendCookies();
  show(result.ok ? "Saved. Cookies updated. You can close this tab." : result.message, result.ok);
});
