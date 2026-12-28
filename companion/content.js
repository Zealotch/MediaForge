/* MediaForge Companion — Hover Floating Video Pill (Shadow DOM) */

(() => {
  if (window.__mediaforgePillLoaded) {
    return;
  }
  window.__mediaforgePillLoaded = true;

  const api = typeof browser !== "undefined" ? browser : chrome;

  const MIN_VIDEO_WIDTH = 420;
  const MIN_VIDEO_HEIGHT = 240;
  const MIN_VISIBLE_RATIO = 0.4;
  const HIDE_DELAY_MS = 250;
  const STATUS_DURATION_MS = 2000;

  const YOUTUBE_BLOCKED_ANCESTORS = [
    "ytd-video-preview",
    "#inline-preview-player",
    ".ytp-inline-preview-mode",
    "ytd-shorts",
    "reel-video-renderer",
    "ytd-miniplayer",
    ".ytp-miniplayer-ui",
  ].join(", ");

  const SHORT_FORM_HOSTS = new Set([
    "tiktok.com",
    "www.tiktok.com",
    "m.tiktok.com",
    "instagram.com",
    "www.instagram.com",
    "x.com",
    "twitter.com",
    "mobile.twitter.com",
    "facebook.com",
    "www.facebook.com",
    "reddit.com",
    "www.reddit.com",
  ]);

  let enabled = true;
  let hostEl = null;
  let shadowRoot = null;
  let pillEl = null;
  let buttonsWrap = null;
  let statusEl = null;

  let activeVideo = null;
  let pillHovered = false;
  let hideTimer = null;
  let statusTimer = null;
  let rafScheduled = false;
  let lastPointer = { x: -1, y: -1 };
  let lastHref = window.location.href;
  let videoCache = [];

  function isHttpPage() {
    return /^https?:\/\//i.test(window.location.href);
  }

  function isFullscreen() {
    return Boolean(document.fullscreenElement || document.webkitFullscreenElement);
  }

  function isYouTubeHost() {
    const h = window.location.hostname.toLowerCase();
    return h === "youtube.com" || h === "www.youtube.com" || h === "m.youtube.com";
  }

  function isAllowedYouTubePage() {
    const path = window.location.pathname || "";
    if (path.startsWith("/shorts")) {
      return false;
    }
    return path === "/watch" || path.startsWith("/live/");
  }

  function isShortFormSocialHost() {
    return SHORT_FORM_HOSTS.has(window.location.hostname.toLowerCase());
  }

  function refreshVideoCache() {
    if (isYouTubeHost()) {
      if (!isAllowedYouTubePage()) {
        videoCache = [];
        return;
      }
      videoCache = Array.from(
        document.querySelectorAll("#movie_player video.html5-main-video, ytd-watch-flexy #movie_player video")
      );
      return;
    }
    videoCache = Array.from(document.querySelectorAll("video"));
  }

  function getVisibleOverlapRatio(rect) {
    const visLeft = Math.max(0, rect.left);
    const visTop = Math.max(0, rect.top);
    const visRight = Math.min(window.innerWidth, rect.right);
    const visBottom = Math.min(window.innerHeight, rect.bottom);
    const visW = Math.max(0, visRight - visLeft);
    const visH = Math.max(0, visBottom - visTop);
    const totalArea = rect.width * rect.height;
    if (totalArea <= 0 || visH < 120) {
      return 0;
    }
    return (visW * visH) / totalArea;
  }

  function isQualifyingYouTubeVideo(video) {
    if (!isAllowedYouTubePage()) {
      return false;
    }
    if (video.closest(YOUTUBE_BLOCKED_ANCESTORS)) {
      return false;
    }
    const moviePlayer = video.closest("#movie_player");
    if (!moviePlayer) {
      return false;
    }
    if (
      moviePlayer.classList.contains("ad-showing") ||
      moviePlayer.classList.contains("ytp-inline-preview-mode")
    ) {
      return false;
    }
    const watchFlexy = video.closest("ytd-watch-flexy");
    if (watchFlexy && watchFlexy.hasAttribute("hidden")) {
      return false;
    }
    if (!video.matches("video.html5-main-video") && !watchFlexy) {
      return false;
    }
    return true;
  }

  function isQualifyingGenericVideo(video, rect) {
    // Decorative background videos / GIF replacements
    if (video.loop && video.muted && !video.controls) {
      return false;
    }

    // Feed / timeline cards inside <article> (X, Instagram, Reddit, etc.)
    const inArticle = Boolean(video.closest("article"));
    if (inArticle && (!video.controls || video.muted)) {
      return false;
    }

    // Vertical short-form feed players (Reels / TikTok / vertical timeline clips)
    if (isShortFormSocialHost()) {
      const path = (window.location.pathname || "").toLowerCase();
      if (path.includes("/reel") || path.includes("/shorts") || inArticle) {
        return false;
      }
      if (rect.height > rect.width * 1.15) {
        return false;
      }
    }

    return true;
  }

  function isQualifyingVideo(video) {
    if (!video || !video.isConnected) {
      return false;
    }
    const rect = video.getBoundingClientRect();
    if (rect.width < MIN_VIDEO_WIDTH || rect.height < MIN_VIDEO_HEIGHT) {
      return false;
    }
    if (getVisibleOverlapRatio(rect) < MIN_VISIBLE_RATIO) {
      return false;
    }
    const style = window.getComputedStyle(video);
    if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
      return false;
    }

    if (isYouTubeHost()) {
      return isQualifyingYouTubeVideo(video);
    }
    return isQualifyingGenericVideo(video, rect);
  }

  function findHoveredVideo(x, y) {
    if (x < 0 || y < 0) {
      return null;
    }
    let best = null;
    let bestArea = 0;
    for (const video of videoCache) {
      if (!isQualifyingVideo(video)) {
        continue;
      }
      const rect = video.getBoundingClientRect();
      if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) {
        const area = rect.width * rect.height;
        if (area >= bestArea) {
          best = video;
          bestArea = area;
        }
      }
    }
    return best;
  }

  function ensurePillMounted() {
    if (hostEl && hostEl.isConnected) {
      return;
    }
    hostEl = document.createElement("div");
    hostEl.id = "mediaforge-pill-host";
    hostEl.style.cssText =
      "position:fixed;top:0;left:0;width:0;height:0;z-index:2147483647;pointer-events:none;";
    shadowRoot = hostEl.attachShadow({ mode: "open" });

    const style = document.createElement("style");
    style.textContent = `
      .mf-pill {
        position: fixed;
        top: 0;
        left: 0;
        height: 30px;
        box-sizing: border-box;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        padding: 0 8px;
        border-radius: 999px;
        background: rgba(15, 17, 23, 0.78);
        border: 1px solid rgba(255, 255, 255, 0.12);
        box-shadow: 0 6px 20px rgba(0, 0, 0, 0.42);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        color: #f1f5f9;
        font-family: "Segoe UI Variable", "Segoe UI", system-ui, -apple-system, sans-serif;
        font-size: 11.5px;
        line-height: 1;
        pointer-events: auto;
        user-select: none;
        opacity: 0;
        transform: translateY(-4px);
        transition: opacity 160ms ease-out, transform 160ms ease-out, background-color 140ms ease;
        visibility: hidden;
      }
      .mf-pill:hover {
        background: rgba(15, 17, 23, 0.94);
      }
      .mf-pill.visible {
        opacity: 1;
        transform: translateY(0);
        visibility: visible;
      }
      .mf-brand {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 14px;
        height: 14px;
        margin-right: 2px;
        flex-shrink: 0;
      }
      .mf-actions {
        display: inline-flex;
        align-items: center;
        gap: 2px;
      }
      .mf-btn {
        appearance: none;
        border: none;
        background: transparent;
        color: #e2e8f0;
        font-family: inherit;
        font-size: 11.5px;
        font-weight: 600;
        height: 22px;
        padding: 0 7px;
        border-radius: 999px;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 4px;
        transition: background-color 140ms ease, color 140ms ease;
      }
      .mf-btn:hover {
        background: rgba(255, 255, 255, 0.13);
        color: #ffffff;
      }
      .mf-btn:active {
        background: rgba(59, 130, 246, 0.36);
      }
      .mf-btn:disabled {
        opacity: 0.5;
        cursor: wait;
      }
      .mf-btn-open {
        padding: 0 6px;
        color: #cbd5e1;
      }
      .mf-btn-open:hover {
        color: #ffffff;
      }
      .mf-sep {
        width: 1px;
        height: 12px;
        background: rgba(255, 255, 255, 0.14);
        margin: 0 1px;
      }
      .mf-status {
        display: none;
        font-size: 11.5px;
        font-weight: 600;
        height: 22px;
        padding: 0 8px;
        border-radius: 999px;
        white-space: nowrap;
      }
      .mf-status.show {
        display: inline-flex;
        align-items: center;
      }
      .mf-status.ok {
        color: #4ade80;
        background: rgba(34, 197, 94, 0.16);
      }
      .mf-status.err {
        color: #f87171;
        background: rgba(239, 68, 68, 0.16);
      }
    `;

    pillEl = document.createElement("div");
    pillEl.className = "mf-pill";
    pillEl.setAttribute("role", "toolbar");
    pillEl.setAttribute("aria-label", "MediaForge quick download");

    const brand = document.createElement("span");
    brand.className = "mf-brand";
    brand.innerHTML =
      '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">' +
      '<rect x="2" y="2" width="20" height="20" rx="6" fill="#3b82f6"/>' +
      '<path d="M12 7v7.2m0 0l-3.2-3.2M12 14.2l3.2-3.2M7.5 17h9" stroke="#ffffff" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/>' +
      "</svg>";

    buttonsWrap = document.createElement("span");
    buttonsWrap.className = "mf-actions";

    const btnAudio = makeActionButton("Audio", "audio", "Download Audio (M4A)");
    const btnVideo = makeActionButton("Video", "video", "Download Video (1080p)");
    const sep = document.createElement("span");
    sep.className = "mf-sep";
    const btnOpen = makeActionButton("", "open", "Open in MediaForge");
    btnOpen.classList.add("mf-btn-open");
    btnOpen.innerHTML =
      '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
      '<path d="M14 3h7v7"/><path d="M10 14L21 3"/><path d="M21 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5"/>' +
      "</svg>";

    buttonsWrap.append(btnAudio, btnVideo, sep, btnOpen);

    statusEl = document.createElement("span");
    statusEl.className = "mf-status";

    pillEl.append(brand, buttonsWrap, statusEl);

    pillEl.addEventListener("mouseenter", () => {
      pillHovered = true;
      cancelHideTimer();
    });
    pillEl.addEventListener("mouseleave", () => {
      pillHovered = false;
      scheduleHide();
    });
    pillEl.addEventListener("mousedown", (e) => {
      e.preventDefault();
      e.stopPropagation();
    });

    shadowRoot.append(style, pillEl);
    (document.documentElement || document.body).appendChild(hostEl);
  }

  function makeActionButton(label, action, title) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "mf-btn";
    btn.title = title;
    if (label) {
      btn.textContent = label;
    }
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      triggerAction(action);
    });
    return btn;
  }

  function showInlineStatus(text, isOk) {
    if (!statusEl || !buttonsWrap) {
      return;
    }
    if (statusTimer) {
      clearTimeout(statusTimer);
      statusTimer = null;
    }
    buttonsWrap.style.display = "none";
    statusEl.textContent = text;
    statusEl.className = `mf-status show ${isOk ? "ok" : "err"}`;
    positionPill();

    statusTimer = setTimeout(() => {
      statusTimer = null;
      if (statusEl && buttonsWrap) {
        statusEl.className = "mf-status";
        statusEl.textContent = "";
        buttonsWrap.style.display = "inline-flex";
        positionPill();
      }
    }, STATUS_DURATION_MS);
  }

  async function triggerAction(action) {
    if (!buttonsWrap) {
      return;
    }
    const buttons = buttonsWrap.querySelectorAll("button");
    buttons.forEach((b) => {
      b.disabled = true;
    });

    try {
      const resp = await api.runtime.sendMessage({
        type: "MEDIAFORGE_ACTION",
        action,
        url: window.location.href,
      });

      if (resp && resp.ok) {
        showInlineStatus(action === "open" ? "Opened \u2713" : "Queued \u2713", true);
      } else if (resp && resp.status === 401) {
        showInlineStatus("Auth Error", false);
      } else if (resp && resp.status === 0) {
        showInlineStatus("Offline", false);
      } else {
        showInlineStatus("Error", false);
      }
    } catch {
      showInlineStatus("Offline", false);
    } finally {
      buttons.forEach((b) => {
        b.disabled = false;
      });
    }
  }

  function positionPill() {
    if (!pillEl || !activeVideo || !isQualifyingVideo(activeVideo)) {
      hideImmediately();
      return;
    }
    const rect = activeVideo.getBoundingClientRect();
    const pillRect = pillEl.getBoundingClientRect();
    const pillW = pillRect.width || 162;
    const pillH = pillRect.height || 30;

    const top = Math.max(8, Math.min(window.innerHeight - pillH - 8, rect.top + 14));
    const left = Math.max(8, Math.min(window.innerWidth - pillW - 14, rect.right - pillW - 14));

    pillEl.style.top = `${Math.round(top)}px`;
    pillEl.style.left = `${Math.round(left)}px`;
  }

  function showForVideo(video) {
    if (!enabled || !isHttpPage() || isFullscreen()) {
      hideImmediately();
      return;
    }
    ensurePillMounted();
    activeVideo = video;
    cancelHideTimer();
    pillEl.classList.add("visible");
    positionPill();
  }

  function cancelHideTimer() {
    if (hideTimer) {
      clearTimeout(hideTimer);
      hideTimer = null;
    }
  }

  function scheduleHide() {
    if (pillHovered || statusTimer) {
      return;
    }
    cancelHideTimer();
    hideTimer = setTimeout(() => {
      hideTimer = null;
      if (!pillHovered && !statusTimer) {
        hideImmediately();
      }
    }, HIDE_DELAY_MS);
  }

  function hideImmediately() {
    cancelHideTimer();
    activeVideo = null;
    if (pillEl) {
      pillEl.classList.remove("visible");
    }
  }

  function removeHost() {
    hideImmediately();
    if (statusTimer) {
      clearTimeout(statusTimer);
      statusTimer = null;
    }
    if (hostEl && hostEl.isConnected) {
      hostEl.remove();
    }
    hostEl = null;
    shadowRoot = null;
    pillEl = null;
    buttonsWrap = null;
    statusEl = null;
  }

  function handleNavigation() {
    lastHref = window.location.href;
    pillHovered = false;
    if (isYouTubeHost() && !isAllowedYouTubePage()) {
      removeHost();
      videoCache = [];
      return;
    }
    hideImmediately();
    refreshVideoCache();
  }

  function evaluateHover() {
    rafScheduled = false;
    if (window.location.href !== lastHref) {
      handleNavigation();
    }
    if (!enabled || !isHttpPage() || isFullscreen()) {
      hideImmediately();
      return;
    }
    if (isYouTubeHost() && !isAllowedYouTubePage()) {
      removeHost();
      return;
    }
    if (pillHovered) {
      positionPill();
      return;
    }
    const hit = findHoveredVideo(lastPointer.x, lastPointer.y);
    if (hit) {
      showForVideo(hit);
    } else if (activeVideo) {
      scheduleHide();
    }
  }

  function queueEvaluate() {
    if (!rafScheduled) {
      rafScheduled = true;
      requestAnimationFrame(evaluateHover);
    }
  }

  document.addEventListener(
    "mousemove",
    (e) => {
      lastPointer.x = e.clientX;
      lastPointer.y = e.clientY;
      if (!enabled) {
        return;
      }
      if (window.location.href !== lastHref) {
        handleNavigation();
      }
      if (videoCache.length === 0) {
        return;
      }
      queueEvaluate();
    },
    { passive: true }
  );

  document.addEventListener(
    "mouseleave",
    () => {
      lastPointer.x = -1;
      lastPointer.y = -1;
      scheduleHide();
    },
    { passive: true }
  );

  window.addEventListener(
    "scroll",
    () => {
      if (activeVideo && pillEl && pillEl.classList.contains("visible")) {
        queueEvaluate();
      }
    },
    { passive: true, capture: true }
  );

  window.addEventListener(
    "resize",
    () => {
      if (activeVideo && pillEl && pillEl.classList.contains("visible")) {
        queueEvaluate();
      }
    },
    { passive: true }
  );

  document.addEventListener("fullscreenchange", () => {
    if (isFullscreen()) {
      hideImmediately();
    }
  });
  document.addEventListener("webkitfullscreenchange", () => {
    if (isFullscreen()) {
      hideImmediately();
    }
  });

  window.addEventListener("yt-navigate-start", () => {
    pillHovered = false;
    hideImmediately();
  });
  window.addEventListener("yt-navigate-finish", handleNavigation);
  window.addEventListener("popstate", handleNavigation);
  window.addEventListener("hashchange", handleNavigation);

  const observer = new MutationObserver(() => {
    if (window.location.href !== lastHref) {
      handleNavigation();
      return;
    }
    refreshVideoCache();
    if (activeVideo && (!activeVideo.isConnected || !isQualifyingVideo(activeVideo))) {
      hideImmediately();
    }
  });

  function startObserving() {
    refreshVideoCache();
    if (document.documentElement) {
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
  }

  api.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local" || !changes.showFloatingButton) {
      return;
    }
    enabled = changes.showFloatingButton.newValue !== false;
    if (!enabled) {
      removeHost();
    } else {
      refreshVideoCache();
    }
  });

  api.storage.local
    .get({ showFloatingButton: true })
    .then((stored) => {
      enabled = stored.showFloatingButton !== false;
      startObserving();
    })
    .catch(() => {
      enabled = true;
      startObserving();
    });
})();
