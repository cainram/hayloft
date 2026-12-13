// Sends YouTube's cookies to Hayloft. Used by the button and automatically.

const FIELDS = ["domain", "path", "secure", "expirationDate", "name", "value"];

export async function sendCookies() {
  const result = await trySending();
  await chrome.storage.local.set({ last: { ...result, time: Date.now() } });
  return result;
}

async function trySending() {
  const { address, key } = await chrome.storage.local.get(["address", "key"]);
  if (!address || !key) {
    return { ok: false, message: "Add Hayloft's address and secret key in Options first." };
  }

  // Only YouTube's cookies. The extension isn't allowed to see any others.
  const cookies = await chrome.cookies.getAll({ domain: "youtube.com" });
  if (!cookies.some((cookie) => cookie.name === "LOGIN_INFO")) {
    return { ok: false, message: "You're not signed in to YouTube in this browser." };
  }

  let response;
  try {
    response = await fetch(`${address}/api/cookies`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
      body: JSON.stringify(
        cookies.map((cookie) => Object.fromEntries(FIELDS.map((field) => [field, cookie[field]])))
      ),
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    return { ok: false, retry: true, message: `Couldn't reach Hayloft at ${address}.` };
  }
  try {
    return { ok: response.ok, message: (await response.json()).message };
  } catch {
    return { ok: false, message: `${address} doesn't seem to be Hayloft.` };
  }
}
