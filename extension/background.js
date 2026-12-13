// Works quietly in the background: when YouTube's cookies change, sends the
// fresh set to Hayloft.

import { sendCookies } from "./send.js";

// YouTube changes several cookies at once, so wait a minute and send them
// together. If a send is already planned, it will include this change too.
async function plan(minutes) {
  if (!(await chrome.alarms.get("send"))) {
    await chrome.alarms.create("send", { delayInMinutes: minutes });
  }
}

chrome.cookies.onChanged.addListener(({ cookie }) => {
  if (/(^|\.)youtube\.com$/.test(cookie.domain)) plan(1);
});

chrome.runtime.onStartup.addListener(() => plan(1));

chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "install") chrome.runtime.openOptionsPage();
});

chrome.alarms.onAlarm.addListener(async () => {
  const { address } = await chrome.storage.local.get("address");
  if (!address) return;
  const { retry } = await sendCookies();
  if (retry) plan(15);
});
