/* MediaForge Companion — Popup Controller */

const api = typeof browser !== "undefined" ? browser : chrome;

const DEFAULT_PORT = 47821;

const statusPill = document.getElementById("status-pill");
const tabUrlEl = document.getElementById("tab-url");
const btnAudio = document.getElementById("btn-send-audio");
const btnVideo = document.getElementById("btn-send-video");
const btnOpen = document.getElementById("btn-send-open");
const actionFeedback = document.getElementById("action-feedback");

const inputPort = document.getElementById("input-port");
const inputToken = document.getElementById("input-token");
const btnToggleToken = document.getElementById("btn-toggle-token");
const btnSaveTest = document.getElementById("btn-save-test");
const connFeedback = document.getElementById("conn-feedback");
const toggleFloating = document.getElementById("toggle-floating");

let currentTabUrl = "";

function isHttpUrl(url) {
  return typeof url === "string" && /^https?:\/\//i.test(url.trim());
}

function setPill(text, variant) {
  statusPill.textContent = text;
  statusPill.className = `pill pill-${variant}`;
}

function setFeedback(el, text, ok) {
  if (!text) {
    el.hidden = true;
    el.textContent = "";
    return;
  }
  el.hidden = false;
  el.textContent = text;
  el.className = `feedback ${ok ? "feedback-ok" : "feedback-err"}`;
}

function setQuickButtonsEnabled(enabled) {
  btnAudio.disabled = !enabled;
  btnVideo.disabled = !enabled;
  btnOpen.disabled = !enabled;
}

function readFormConfig() {
  const parsed = Number.parseInt(inputPort.value, 10);
  const port =
    Number.isFinite(parsed) && parsed >= 1024 && parsed <= 65535
      ? parsed
      : DEFAULT_PORT;
  inputPort.value = String(port);
  return {
    port,
    token: inputToken.value.trim(),
  };
}

async function testConnection(configOverride = null, showResultMessage = false) {
  setPill("Checking...", "muted");
  const resp = await api.runtime.sendMessage({
    type: "HEALTH_CHECK",
    config: configOverride,
  });

  if (resp && resp.ok && resp.data) {
    const version = resp.data.version ? `v${resp.data.version}` : "Ready";
    setPill(`Connected · ${version}`, "success");
    if (showResultMessage) {
      const count = Array.isArray(resp.data.profiles) ? resp.data.profiles.length : 0;
      setFeedback(
        connFeedback,
        `Connected to MediaForge ${version} (${count} profile${count === 1 ? "" : "s"} synced).`,
        true
      );
    } else {
      setFeedback(connFeedback, "", true);
    }
    return true;
  }

  setPill("Disconnected", "danger");
  if (showResultMessage || (resp && resp.status === 401)) {
    setFeedback(
      connFeedback,
      (resp && resp.message) || "Couldn't reach MediaForge. Make sure the app is open.",
      false
    );
  }
  return false;
}

async function sendCurrentTab(action, options = {}) {
  if (!isHttpUrl(currentTabUrl)) {
    setFeedback(actionFeedback, "This page doesn't have a downloadable web link.", false);
    return;
  }

  setQuickButtonsEnabled(false);
  setFeedback(actionFeedback, "", true);
  try {
    const resp = await api.runtime.sendMessage({
      type: "BRIDGE_ACTION",
      action,
      url: currentTabUrl,
      options,
    });
    if (resp && resp.ok) {
      setFeedback(actionFeedback, resp.message || "Sent to MediaForge.", true);
    } else {
      setFeedback(
        actionFeedback,
        (resp && resp.message) || "Couldn't send link to MediaForge.",
        false
      );
    }
  } finally {
    setQuickButtonsEnabled(isHttpUrl(currentTabUrl));
  }
}

async function init() {
  const stored = await api.storage.local.get({
    port: DEFAULT_PORT,
    token: "",
    showFloatingButton: true,
  });
  inputPort.value = String(stored.port || DEFAULT_PORT);
  inputToken.value = typeof stored.token === "string" ? stored.token : "";
  toggleFloating.checked = stored.showFloatingButton !== false;

  try {
    const tabs = await api.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    if (tab && isHttpUrl(tab.url)) {
      currentTabUrl = tab.url;
      tabUrlEl.textContent = tab.title ? `${tab.title} — ${tab.url}` : tab.url;
      tabUrlEl.title = tab.url;
      setQuickButtonsEnabled(true);
    } else {
      currentTabUrl = "";
      tabUrlEl.textContent = "Open any video or music page to send it here.";
      setQuickButtonsEnabled(false);
    }
  } catch {
    tabUrlEl.textContent = "Unable to read the current tab.";
    setQuickButtonsEnabled(false);
  }

  if (inputToken.value.trim()) {
    await testConnection(null, false);
  } else {
    setPill("Not Paired", "danger");
    setFeedback(
      connFeedback,
      "Paste your Pairing Key from MediaForge → Settings → Browser Companion.",
      false
    );
  }
}

btnToggleToken.addEventListener("click", () => {
  const isHidden = inputToken.type === "password";
  inputToken.type = isHidden ? "text" : "password";
  btnToggleToken.textContent = isHidden ? "Hide" : "Show";
});

btnSaveTest.addEventListener("click", async () => {
  const cfg = readFormConfig();
  btnSaveTest.disabled = true;
  try {
    await api.storage.local.set({ port: cfg.port, token: cfg.token });
    await testConnection(cfg, true);
  } finally {
    btnSaveTest.disabled = false;
  }
});

btnAudio.addEventListener("click", () =>
  sendCurrentTab("enqueue", { profile_name: "Music M4A", media_type: "audio" })
);

btnVideo.addEventListener("click", () =>
  sendCurrentTab("enqueue", { profile_name: "Video 1080p", media_type: "video" })
);

btnOpen.addEventListener("click", () => sendCurrentTab("open"));

toggleFloating.addEventListener("change", async () => {
  await api.storage.local.set({ showFloatingButton: toggleFloating.checked });
});

init();
