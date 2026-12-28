/* MediaForge Companion — Manifest V3 Background Worker */

const api = typeof browser !== "undefined" ? browser : chrome;

const DEFAULT_PORT = 47821;
const MENU_CONTEXTS = ["page", "link", "video", "audio"];

const BUILTIN_MENU_PROFILES = [
  {
    id: "mf_audio_m4a",
    title: "Download Audio (M4A)",
    profile_name: "Music M4A",
    media_type: "audio",
  },
  {
    id: "mf_audio_opus",
    title: "Download Audio (Opus)",
    profile_name: "Music Opus",
    media_type: "audio",
  },
  {
    id: "mf_video_1080",
    title: "Download Video (1080p)",
    profile_name: "Video 1080p",
    media_type: "video",
  },
];

const BUILTIN_PROFILE_NAMES = new Set(
  BUILTIN_MENU_PROFILES.map((item) => item.profile_name.toLowerCase())
);

async function getConfig() {
  const stored = await api.storage.local.get({
    port: DEFAULT_PORT,
    token: "",
    syncedProfiles: [],
  });
  const parsedPort = Number.parseInt(String(stored.port), 10);
  const port =
    Number.isFinite(parsedPort) && parsedPort >= 1024 && parsedPort <= 65535
      ? parsedPort
      : DEFAULT_PORT;
  return {
    port,
    token: typeof stored.token === "string" ? stored.token.trim() : "",
    syncedProfiles: Array.isArray(stored.syncedProfiles) ? stored.syncedProfiles : [],
  };
}

function createMenuItem(props) {
  return new Promise((resolve) => {
    api.contextMenus.create(props, () => {
      void api.runtime.lastError;
      resolve();
    });
  });
}

async function rebuildContextMenus(syncedProfiles = []) {
  await api.contextMenus.removeAll();

  await createMenuItem({
    id: "mf_root",
    title: "MediaForge",
    contexts: MENU_CONTEXTS,
  });

  for (const item of BUILTIN_MENU_PROFILES) {
    await createMenuItem({
      id: item.id,
      parentId: "mf_root",
      title: item.title,
      contexts: MENU_CONTEXTS,
    });
  }

  const extraProfiles = syncedProfiles.filter(
    (p) =>
      p &&
      typeof p.name === "string" &&
      p.name.trim() &&
      !BUILTIN_PROFILE_NAMES.has(p.name.trim().toLowerCase())
  );

  if (extraProfiles.length > 0) {
    await createMenuItem({
      id: "mf_sep_custom",
      parentId: "mf_root",
      type: "separator",
      contexts: MENU_CONTEXTS,
    });
    for (const profile of extraProfiles.slice(0, 8)) {
      const mediaType = profile.media_type === "video" ? "video" : "audio";
      await createMenuItem({
        id: `mf_custom::${mediaType}::${profile.name}`,
        parentId: "mf_root",
        title: `Download (${profile.name})`,
        contexts: MENU_CONTEXTS,
      });
    }
  }

  await createMenuItem({
    id: "mf_sep_open",
    parentId: "mf_root",
    type: "separator",
    contexts: MENU_CONTEXTS,
  });

  await createMenuItem({
    id: "mf_open",
    parentId: "mf_root",
    title: "Open in MediaForge",
    contexts: MENU_CONTEXTS,
  });
}

async function flashBadge(text, color, durationMs = 2500) {
  try {
    await api.action.setBadgeBackgroundColor({ color });
    await api.action.setBadgeText({ text });
    setTimeout(() => {
      api.action.setBadgeText({ text: "" }).catch(() => {});
    }, durationMs);
  } catch {
    // Ignore badge errors in restricted contexts
  }
}

async function showNotification(title, message, silent = false) {
  try {
    const options = {
      type: "basic",
      iconUrl: api.runtime.getURL("icons/icon128.png"),
      title,
      message,
    };
    if (silent && typeof browser === "undefined") {
      options.silent = true;
    }
    await api.notifications.create(`mf_${Date.now()}`, options);
  } catch {
    // Notifications may be blocked by user OS/browser settings
  }
}

function isHttpUrl(url) {
  if (typeof url !== "string") {
    return false;
  }
  const trimmed = url.trim();
  if (/^(blob|data|javascript):/i.test(trimmed)) {
    return false;
  }
  return /^https?:\/\//i.test(trimmed);
}

function resolveContextUrl(info, tab) {
  const candidates = [
    info && info.linkUrl,
    info && info.srcUrl,
    info && info.pageUrl,
    tab && tab.url,
  ];
  for (const candidate of candidates) {
    if (isHttpUrl(candidate)) {
      return candidate.trim();
    }
  }
  return "";
}

async function callBridge(method, path, body = null, overrideConfig = null) {
  const cfg = overrideConfig || (await getConfig());
  if (!cfg.token) {
    return {
      ok: false,
      status: 401,
      error: "missing_token",
      message:
        "Pairing key missing — copy it from MediaForge → Settings → Browser Companion.",
    };
  }

  const endpoint = `http://127.0.0.1:${cfg.port}${path}`;
  const headers = {
    "X-MediaForge-Token": cfg.token,
  };
  const init = { method, headers };
  if (body !== null) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  try {
    const resp = await fetch(endpoint, init);
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }

    if (resp.status === 401) {
      return {
        ok: false,
        status: 401,
        error: "unauthorized",
        message:
          "Pairing key didn't match — copy it from MediaForge → Settings → Browser Companion.",
      };
    }

    if (!resp.ok) {
      const detail = (data && data.error) || `HTTP ${resp.status}`;
      return {
        ok: false,
        status: resp.status,
        error: detail,
        message: `MediaForge couldn't handle that link (${detail}).`,
      };
    }

    return { ok: true, status: resp.status, data };
  } catch {
    return {
      ok: false,
      status: 0,
      error: "connection_refused",
      message:
        "MediaForge isn't running — open MediaForge and turn on Browser Companion in Settings.",
    };
  }
}

async function syncHealthAndProfiles(overrideConfig = null) {
  const result = await callBridge("GET", "/api/v1/health", null, overrideConfig);
  if (result.ok && result.data && Array.isArray(result.data.profiles)) {
    await api.storage.local.set({ syncedProfiles: result.data.profiles });
    await rebuildContextMenus(result.data.profiles);
  }
  return result;
}

async function handleBridgeAction(action, url, options = {}) {
  if (!isHttpUrl(url)) {
    await flashBadge("ERR", "#ef4444");
    const msg = "Only web links (http/https) can be sent to MediaForge.";
    await showNotification("MediaForge", msg);
    return { ok: false, message: msg };
  }

  const cleanUrl = url.trim();
  let result;
  if (action === "open") {
    result = await callBridge("POST", "/api/v1/open", { url: cleanUrl });
  } else {
    result = await callBridge("POST", "/api/v1/enqueue", {
      url: cleanUrl,
      profile_name: options.profile_name || null,
      media_type: options.media_type || null,
      auto_start: options.auto_start !== false,
    });
  }

  if (result.ok) {
    await flashBadge("OK", "#22c55e", 2500);
    const label =
      action === "open"
        ? "Opened in MediaForge"
        : `Added to queue (${options.profile_name || "Default"})`;
    await showNotification("MediaForge", `${label}: ${cleanUrl}`, true);
    return { ok: true, status: result.status, message: label, data: result.data };
  }

  if (result.status === 401) {
    await flashBadge("KEY", "#f59e0b", 3000);
  } else {
    await flashBadge("ERR", "#ef4444", 3000);
  }
  await showNotification("MediaForge", result.message);
  return {
    ok: false,
    status: result.status,
    error: result.error,
    message: result.message,
  };
}

api.runtime.onInstalled.addListener(async () => {
  const cfg = await getConfig();
  await rebuildContextMenus(cfg.syncedProfiles);
  if (cfg.token) {
    await syncHealthAndProfiles(cfg);
  }
});

api.runtime.onStartup.addListener(async () => {
  const cfg = await getConfig();
  await rebuildContextMenus(cfg.syncedProfiles);
  if (cfg.token) {
    await syncHealthAndProfiles(cfg);
  }
});

api.contextMenus.onClicked.addListener(async (info, tab) => {
  const targetUrl = resolveContextUrl(info, tab);

  if (info.menuItemId === "mf_open") {
    await handleBridgeAction("open", targetUrl);
    return;
  }

  const builtin = BUILTIN_MENU_PROFILES.find((item) => item.id === info.menuItemId);
  if (builtin) {
    await handleBridgeAction("enqueue", targetUrl, {
      profile_name: builtin.profile_name,
      media_type: builtin.media_type,
      auto_start: true,
    });
    return;
  }

  if (typeof info.menuItemId === "string" && info.menuItemId.startsWith("mf_custom::")) {
    const parts = info.menuItemId.split("::");
    const mediaType = parts[1] || "audio";
    const profileName = parts.slice(2).join("::");
    await handleBridgeAction("enqueue", targetUrl, {
      profile_name: profileName,
      media_type: mediaType,
      auto_start: true,
    });
  }
});

api.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") {
    return false;
  }

  if (message.type === "HEALTH_CHECK") {
    syncHealthAndProfiles(message.config || null).then(sendResponse);
    return true;
  }

  if (message.type === "BRIDGE_ACTION") {
    handleBridgeAction(message.action, message.url, message.options || {}).then(sendResponse);
    return true;
  }

  if (message.type === "MEDIAFORGE_ACTION") {
    const action = message.action;
    const url = message.url;
    if (action === "audio") {
      handleBridgeAction("enqueue", url, {
        profile_name: "Music M4A",
        media_type: "audio",
        auto_start: true,
      }).then(sendResponse);
      return true;
    }
    if (action === "video") {
      handleBridgeAction("enqueue", url, {
        profile_name: "Video 1080p",
        media_type: "video",
        auto_start: true,
      }).then(sendResponse);
      return true;
    }
    if (action === "open") {
      handleBridgeAction("open", url).then(sendResponse);
      return true;
    }
    sendResponse({ ok: false, message: "Unsupported action." });
    return false;
  }

  return false;
});
