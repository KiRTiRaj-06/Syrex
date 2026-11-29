/* Shared Chromium MV3 worker / Firefox MV3 background script. */
if (typeof importScripts === "function") importScripts("config.js", "page_actions.js");
const api = typeof browser !== "undefined" ? browser : chrome;
const config = globalThis.SYREX_CONFIG;
let polling = false;
let connected = false;
let timer;
let lastError = "Start SYREX on your computer.";

async function identity() {
  const data = await api.storage.local.get(["client_id", "label", "focused_at"]);
  if (!data.client_id) {
    data.client_id = crypto.randomUUID();
    data.label = /Firefox/i.test(navigator.userAgent) ? "Firefox" : /Edg/i.test(navigator.userAgent) ? "Edge" : "Chrome / Brave";
    data.focused_at = 0;
    await api.storage.local.set(data);
  }
  return data;
}

async function call(path, payload) {
  const response = await fetch(config.url + path, {
    method: "POST", headers: {"Authorization": "Bearer " + config.token, "Content-Type": "application/json"},
    body: JSON.stringify(payload), cache: "no-store", signal: AbortSignal.timeout(5000)
  });
  if (!response.ok) throw new Error(response.status === 401 ? "Pairing changed. Rebuild and reload this extension." : "SYREX connection failed.");
  return response.json();
}

async function activeTab() {
  const tabs = await api.tabs.query({active: true, lastFocusedWindow: true});
  return tabs[0] || null;
}

async function markFocused() {
  await api.storage.local.set({focused_at: Date.now()});
}

function isChatGPT(url) {
  try { return ["chatgpt.com", "chat.openai.com"].includes(new URL(url).hostname); }
  catch { return false; }
}

async function authorize(task, client_id) {
  const result = await call("/authorize", {id: task.id, client_id});
  if (!result.allowed) throw new Error("The action was cancelled or expired.");
}

async function waitReady(tabId) {
  for (let attempt = 0; attempt < 30; attempt++) {
    const tab = await api.tabs.get(tabId);
    if (tab.status === "complete") return tab;
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error("The page is still loading. Wait for it to finish, then try again.");
}

async function pageAction(tab, operation, value, previousDraft) {
  const results = await api.scripting.executeScript({
    target: {tabId: tab.id}, func: syrexPageAction,
    args: [operation, value, tab.url, previousDraft || null]
  });
  const result = results[0]?.result;
  if (!result || typeof result.text !== "string") throw new Error("The page did not confirm the action.");
  return result;
}

async function runTask(task, client_id) {
  if (task.operation === "open_chatgpt") {
    await authorize(task, client_id);
    const tab = await api.tabs.create({url: "https://chatgpt.com/", active: true});
    await api.windows.update(tab.windowId, {focused: true});
    return {ok: true, text: "Opened ChatGPT in the linked browser. If asked, sign in yourself. You can then say 'open new chat' or 'write prompt ...'."};
  }
  let tab = await activeTab();
  if (!tab || tab.id !== task.target.id || tab.url !== task.target.url) {
    throw new Error("The selected tab changed. Check the browser tab you want, then repeat the command.");
  }
  if (!/^https?:\/\//i.test(tab.url || "")) throw new Error("This browser-internal page cannot be controlled. Open a normal website first.");
  tab = await waitReady(tab.id);
  if (tab.url !== task.target.url) throw new Error("The page navigated while loading. Check the page and retry.");
  const draftKey = "draft_" + tab.id;
  if (task.operation === "new_chat") {
    if (!isChatGPT(tab.url)) throw new Error("Open ChatGPT in the selected tab before asking for a new chat.");
    await authorize(task, client_id);
    await api.tabs.update(tab.id, {url: "https://chatgpt.com/", active: true});
    await waitReady(tab.id);
    await api.storage.session.remove(draftKey);
    await api.windows.update(tab.windowId, {focused: true});
    return {ok: true, text: "Opened ChatGPT's new-chat page. Next, say 'write prompt' followed by your prompt."};
  }
  const drafts = await api.storage.session.get(draftKey);
  const draft = drafts[draftKey];
  const previousDraft = draft?.url === tab.url ? draft.text : null;
  if (["write_prompt", "send_prompt"].includes(task.operation)) {
    let ready;
    for (let attempt = 0; attempt < 12; attempt++) {
      ready = await pageAction(tab, "check_prompt", "", null);
      if (ready.ok) break;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (!ready.ok) return ready;
  }
  // Re-check immediately before a page action. The token never enters the page.
  await authorize(task, client_id);
  const current = await activeTab();
  if (current?.id !== tab.id || current?.url !== tab.url) throw new Error("The selected tab changed. No text was entered.");
  const result = await pageAction(tab, task.operation, task.value, previousDraft);
  if (result.ok && result.draft !== undefined) {
    await api.storage.session.set({[draftKey]: {url: tab.url, text: result.draft}});
  }
  if (result.sent) await api.storage.session.remove(draftKey);
  if (result.ok && task.operation !== "page_info") await api.windows.update(tab.windowId, {focused: true});
  return {ok: result.ok, text: result.text};
}

async function poll() {
  if (polling) return;
  clearTimeout(timer);
  polling = true;
  try {
    const data = await identity();
    const tab = await activeTab();
    const {task} = await call("/poll", {...data, tab: tab ? {id: tab.id, title: tab.title, url: tab.url} : {}});
    connected = true;
    lastError = "";
    if (task) {
      let result;
      try { result = await runTask(task, data.client_id); }
      catch (error) { result = {ok: false, text: error.message || "The browser action failed."}; }
      const current = await activeTab();
      await call("/result", {client_id: data.client_id, id: task.id, result,
        tab: current ? {id: current.id, title: current.title, url: current.url} : {}});
    }
  } catch (error) {
    connected = false;
    lastError = error.message || "Start SYREX on your computer.";
  } finally {
    polling = false;
    timer = setTimeout(poll, connected ? 1000 : 4000);
  }
}

api.windows.onFocusChanged.addListener(windowId => {
  if (windowId >= 0) markFocused().then(poll);
});
api.tabs.onActivated.addListener(async info => {
  const window = await api.windows.get(info.windowId);
  if (window.focused) await markFocused();
  poll();
});
api.tabs.onRemoved.addListener(tabId => api.storage.session.remove("draft_" + tabId));
api.alarms.onAlarm.addListener(() => poll());
api.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== api.runtime.id || sender.tab) return false;
  (async () => {
    if (message.action === "select") {
      if (message.label) await api.storage.local.set({label: String(message.label).slice(0, 80)});
      await markFocused();
      await poll();
    }
    return {connected, error: lastError, ...(await identity()), tab: await activeTab()};
  })().then(sendResponse).catch(error => sendResponse({connected: false, error: error.message}));
  return true;
});
api.alarms.create("syrex-link", {periodInMinutes: 0.5});
(async () => {
  const window = await api.windows.getLastFocused();
  if (window.focused) await markFocused();
  await poll();
})();
