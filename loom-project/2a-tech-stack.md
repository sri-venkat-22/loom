# Tech Stack Decision

**Selected stack:** `chrome-extension-js`
**Template:** `none`
**Tested preset:** no
**Recommended:** `chrome-extension-js` — Browser extensions can only run JavaScript (so the Python preference can't apply to the core), and a zero-build Manifest V3 extension using chrome.storage.local is the fastest fully-free path for a personal, local-only, privacy-first tool.

> Warning: 'other' has no tested Loom template or automated free-tier deploy path.

## Requirements

- **Persistence:** yes
- **Priority:** speed
- **App Type:** web-fullstack
- **Expected Users:** personal
- **Languages:** python

## Options Compared

### chrome-extension-js *(recommended)* *(selected)*

- **Template:** `none`
- **Language:** javascript
- **Best fit:** Personal-use Chrome extensions with local-only storage where shipping speed matters more than type safety
- **Hosting:** Local (load unpacked) / Chrome Web Store
- **Free limits:** Unlimited local use sideloaded for free; Chrome Web Store listing requires a one-time $5 developer fee (no recurring hosting costs, no servers)
- **Card needed:** no
- **Last checked:** unverified
- **Pros:** Zero build step: manifest.json + background service worker + popup HTML/JS, edit and reload instantly — matches the speed priority; No backend at all: chrome.storage.local keeps notes on-device, satisfying the local/private NFR-7 requirement with zero hosting cost; Pure JS modules let you unit-test normalizeUrl (FR-1 canonical test set) with Node's built-in test runner or Vitest, no bundler needed; Easiest to debug with native chrome://extensions tooling and DevTools on the popup and service worker
- **Cons:** No type safety — URL normalization and tab-grouping logic must be kept disciplined by hand; Python preference is unusable for the extension itself; browsers only execute JavaScript; Cross-browser (Firefox/Edge) porting must be handled manually if ever needed; No pre-tested Loom template — Design and Building scaffold it from scratch

### chrome-extension-ts-vite

- **Template:** `none`
- **Language:** typescript
- **Best fit:** Developers who want type safety and structured tests around the URL normalization core, and may later publish cross-browser
- **Hosting:** Local (load unpacked) / Chrome Web Store
- **Free limits:** Unlimited local use sideloaded for free; Chrome Web Store one-time $5 developer fee; all build tooling (Vite/WXT/CRXJS) is open source and free
- **Card needed:** no
- **Last checked:** unverified
- **Pros:** TypeScript + typed chrome.* APIs catch tab/URL shape bugs at compile time — valuable for the tricky normalizeUrl and duplicate-grouping logic; Vitest setup is natural for the FR-1 canonical URL-normalization test set; Frameworks like WXT or CRXJS give hot-reload during development and easy MV3 builds, plus a smoother path to Firefox/Edge later; Still fully local: notes in chrome.storage.local, no server, no cost
- **Cons:** Adds a build step and npm tooling, slowing the edit-reload loop versus vanilla JS; More upfront scaffolding for a single-developer personal tool; Same constraint: no Python possible in the browser context; No pre-tested Loom template — Design and Building scaffold it from scratch

### extension-plus-python-cli

- **Template:** `none`
- **Language:** python+typescript
- **Best fit:** Only if Python is a hard requirement — pair a minimal JS extension with a local Python CLI for note export/analysis
- **Hosting:** Local only (extension sideloaded + local Python CLI)
- **Free limits:** Unlimited local execution; no hosting or accounts required at all
- **Card needed:** no
- **Last checked:** unverified
- **Pros:** Only option that honors the Python preference: a small python-cli companion (Loom preset exists) can export, back up, search, or analyze notes dumped from chrome.storage.local; Keeps the extension itself minimal while Python handles offline note management via a JSON export file; Fully local and private end to end
- **Cons:** Does NOT remove the need for JavaScript — duplicate-tab detection, the badge, and the popup must still be written in JS/TS; Python cannot run inside the browser; Two codebases and a manual export/import step add friction for a personal tool; Adds no value to the headline feature (notes surfacing on duplicate tabs), which must live in the extension; No pre-tested Loom template — Design and Building scaffold it from scratch
