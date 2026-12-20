# Togi Chrome extension

Gmail sidebar (InboxSDK) that shows AI-extracted commitments and follow-ups for the open thread.
Talks to the Togi backend with the JWT the user pastes into the popup. Never does OAuth itself.

## Build

```bash
npm ci
npm run build          # store build: API pinned to prod host, no Backend URL field, dist/ + dist.zip
```

Dev build (shows the Backend URL field in the popup and adds `localhost:3001` + your API host to `host_permissions`):

```bash
# bash
TOGI_DEV=1 TOGI_API_URL=http://localhost:3001 npm run build
# PowerShell
$env:TOGI_DEV='1'; $env:TOGI_API_URL='http://localhost:3001'; npm run build
```

`TOGI_API_URL` alone (no `TOGI_DEV`) builds a store bundle against another host and adds that host to `host_permissions`.

Load `dist/` via chrome://extensions → Developer mode → Load unpacked. `dist.zip` is the Chrome Web Store upload.

Version lives in `manifest.json` only (`package.json` version is unused; leave it). Every store upload needs a strictly higher version.

## Pre-submission checks

```bash
rg -n "eval\(|new Function|importScripts\(" dist
```

Expected hits: `new Function("return this")` in `pageWorld.js` and `content/index.js` (global-object shim, library boilerplate). Anything else: investigate. InboxSDK also calls fixed Google endpoints (`people-pa.clients6.google.com`) and its own error beacon (`api.inboxsdk.com`) from the bundle; that is not remote code.

Smoke test against prod with the store build loaded unpacked: connect token → open a thread → commitments render → accept/dismiss → send a reply → badge updates → waiting-on flow.

## Chrome Web Store listing text

Single purpose: Shows AI-extracted commitments and follow-ups for the currently open Gmail thread in a sidebar.

Permission justifications:
- `storage`: keeps the user's Togi auth token and local reply-tracking state.
- `alarms`: polls the Togi backend for post-reply results and pending actions.
- `scripting`: InboxSDK injects its bundled `pageWorld.js` into the Gmail tab's main world to read the open thread. No arbitrary or remote code.
- Host `https://mail.google.com/*`: render the sidebar inside Gmail.
- Host `https://app.togi.example/*`: the Togi API.

Remote code: No. Data use: personal communications, personally identifiable information, authentication information; sent to the Togi backend and to Google Gemini for extraction. Not sold, not used for unrelated purposes, not used for creditworthiness or lending. Privacy policy: `https://app.togi.example/privacy`.

## Release flow

1. Bump `manifest.json` version, merge to `dev`.
2. Tag `ext-v<version>` → `.github/workflows/extension-publish.yml` builds and uploads `dist.zip` to the store as a draft.
3. Publish from the Chrome Web Store dashboard once review passes. Testers auto-update.

First upload is manual (creates the extension ID needed for the CI secrets). After that, optionally copy the store's public key into `manifest.json` `key` so dev unpacked builds share the store ID.

## Tester install

Unlisted store link (after approval). Remove any unpacked copy first, install from the link, paste the Togi token once in the popup.
