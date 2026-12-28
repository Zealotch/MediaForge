# MediaForge Browser Extension

Right-click any video, audio, or link in Chrome, Edge, Brave, or Firefox to download it straight into **MediaForge** — private, local-only, and zero browser cookies accessed.

## Before You Start
1. Open **MediaForge** → **Settings → Browser Companion**.
2. Turn on **Local Browser Bridge**, click **Save Companion Settings**, and click **Copy Token**.

---

## Install in Chrome / Edge / Brave
1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`) and turn on **Developer mode**.
2. Click **Load unpacked** and select this `companion/` folder (or extract `MediaForge-Companion-Extension.zip` and select the extracted folder).
3. Click the **MediaForge** toolbar icon, paste your **Pairing Key**, and click **Save & Test Connection**.

## Install in Firefox
1. Build the Firefox package with `.\scripts\build_companion.ps1 -Target firefox` (creates `dist/MediaForge-Companion-Firefox.zip` using `manifest.firefox.json`).
2. Open `about:debugging#/runtime/this-firefox`, click **Load Temporary Add-on...**, and select the generated ZIP (or its extracted `manifest.json`).
3. Click the **MediaForge** toolbar icon, paste your **Pairing Key**, and click **Save & Test Connection**.

---

## Usage
- **Hover any HTML5 video** to reveal the compact **MediaForge** floating pill (`Audio`, `Video`, `Open`) — toggle it anytime from the extension popup.
- **Right-click any link, thumbnail, or page** → **MediaForge** → choose **Download Audio (M4A)**, **Download Audio (Opus)**, **Download Video (1080p)**, a synced custom profile, or **Open in MediaForge**.
- **Click the toolbar icon** to check connection status or send the current tab with one click.
