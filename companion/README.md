# MediaForge Companion (Browser Extension)

Send links, thumbnails, or the current tab directly from Chrome, Edge, Brave, or Firefox into **MediaForge** over an authenticated `127.0.0.1` loopback bridge — zero browser cookies accessed, zero cloud relays.

## Prerequisites
1. Open **MediaForge** → **Settings → Browser Companion**.
2. Enable **Local Browser Bridge**, click **Save Companion Settings**, and click **Copy Token**.

---

## Install in Chrome / Edge / Brave
1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`) and enable **Developer mode**.
2. Click **Load unpacked** and select this `companion/` folder (or extract `MediaForge-Companion-Extension.zip` and select the extracted folder).
3. Click the **MediaForge Companion** toolbar icon, paste your **API Token**, and click **Save & Test Connection**.

## Install in Firefox
1. Open `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on...** and select `companion/manifest.json` (or load a signed `.xpi` built from `MediaForge-Companion-Extension.zip`).
3. Click the **MediaForge Companion** toolbar icon, paste your **API Token**, and click **Save & Test Connection**.

---

## Usage
- **Right-click any link, video thumbnail, or page** → **MediaForge** → choose **Download Audio (Music M4A)**, **Download Audio (Music Opus)**, **Download Video (1080p)**, a synced custom profile, or **Open in MediaForge...**.
- **Click the toolbar icon** to check live bridge status or send the current tab with one click.
