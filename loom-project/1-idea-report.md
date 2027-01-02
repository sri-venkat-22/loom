# Idea report: TabTwin — a browser extension that highlights duplicate tabs and saves notes locally

**Verdict:** GO WITH CHANGES

This is a buildable, useful extension, but the two features as phrased are each already served by dedicated extensions, and the combination needs a tighter definition to be worth building. The duplicate-tab half is well-trodden (Duplicate Tab Highlighter, Duplicate Tab Detector, Prevent Duplicate Tabs, Dedupe). The notes half is also crowded (Sticky Note Per Tab, Quick Notes Overlay, Papier). What none of these do is *connect* the two: a note attached to a page that warns you, when you open a duplicate, that you already have this page open *and* you've already written something about it. That connection is the only reason to build this as one extension rather than install two existing ones. Recommend GO with the change that the notes feature be explicitly per-URL and surfaced on duplicate detection, and that the MVP ship as a Manifest V3 Chrome extension first, with Firefox as a follow-up.

## The idea

A browser extension with two local features:

1. **Duplicate-tab highlighting.** When two or more open tabs point at the same page, the extension marks them visually — e.g. a badge on the toolbar icon, a recoloured favicon, or a marker in a popup listing the duplicates — so the user can spot and close redundant tabs.
2. **Local notes.** The user can attach a short text note to the current page/tab. Notes are stored on the device (no account, no sync server) and reappear when the page is opened again.

The pitch is a lightweight, private, offline tab-organisation helper. The differentiator over doing these separately is that the notes and the duplicate detection share the same notion of "this page," so a duplicate tab can surface the note you already wrote.

## Problem and users

**Problem.** Heavy browser users accumulate many tabs and lose track. Two concrete pains:

- Opening the same article / doc / issue / product page several times because it's faster to re-click a link than to find the existing tab. This wastes memory and, worse, splits the user's context — you read half of it in one tab and half in another.
- Losing scratch thoughts about a page. Bookmarks save the URL but not "I was comparing this to the other model" or "re-read the pricing section." Existing note apps (Keep, Notion, Papier) save notes but detach them from the page that prompted them, so they're rarely reopened.

**Users.** Developers, researchers, students, and anyone who keeps 20+ tabs open across several windows and is privacy-conscious enough to prefer local storage over a synced cloud note service. This is a real, common, self-reported frustration — the number of existing "duplicate tab" and "per-tab notes" extensions, several with tens of thousands of users, is direct evidence of demand.

## Existing alternatives

Researched on 2026-12-30; URLs in **Sources**.

**Duplicate-tab extensions:**

- **Duplicate Tab Highlighter** (Microsoft Edge Add-ons) — the closest to the highlighting half: replaces the page favicon with a red exclamation mark when the same page is open more than once in a window. Highlight-only, no closing, no notes.
- **Duplicate Tab Detector** (Chrome Web Store, Firefox AMO) — auto-detects and *closes* duplicates across all windows. Aggressive (closes rather than highlights), no notes.
- **Prevent Duplicate Tabs** (Chrome Web Store, open source) — closes new duplicates and switches to the existing tab.
- **Dedupe** (github.com/BraedenSmith29/dedupe, Firefox, open source) — switches to the existing tab instead of opening a duplicate.
- **tab-dedup** (github.com/ivandrofly/tab-dedup), **Duplicate Tabs Closer**, **Close Duplicate Tabs** — variants on find-and-close.

None of these store notes. They treat a duplicate as pure waste to be removed, not as a signal that the page matters to you.

**Per-tab / local notes extensions:**

- **Sticky Note Per Tab** (Chrome Web Store) — a per-page sticky note in the popup, saved locally. Closest to the notes half; no duplicate awareness.
- **Quick Notes Overlay** (Chrome Web Store) — per-page notes saved locally, plus capture of selected text.
- **Papier** (papier.page) — a notepad on every new tab, saved locally, optional paid sync. Notes are global, not per page.
- **Note Anywhere, MemoPad, FreelyMemo, Google Keep / OneNote Web Clipper** — sticky notes or page-clipping, mostly cloud-synced or not per-URL.

None of these know about duplicate tabs.

**How this idea differs.** The gap is the intersection: an extension where *the note and the duplicate marker are keyed to the same URL*, so that opening a page you already have open shows both "you have this open" and "here's what you already thought about it." That is a coherent, defensible niche. Without that link, this is two extensions that already exist, and the idea is not worth building.

## Feasibility

**Overall: feasible with standard, well-documented extension APIs. No novel or risky technology.** The main work is state management, not algorithmic difficulty.

**Duplicate detection** is straightforward with the `tabs` API:

- Listen to `tabs.onCreated`, `tabs.onUpdated` (status/URL change), `tabs.onRemoved` in a background service worker.
- Normalise each tab's URL (strip the hash, optionally strip trailing slash and tracking query params like `utm_*`) and group tabs by the normalised URL.
- Highlight via `action.setBadgeText` / `setBadgeBackgroundColor` for a per-window or global count, and/or inject a content script that swaps the page favicon (the approach Duplicate Tab Highlighter uses). A popup can list the duplicate groups with click-to-switch (`tabs.update` / `windows.update`).

**Local notes** are straightforward with `storage`:

- Key notes by the same normalised URL, store in `chrome.storage.local`.
- `storage.local` is capped at **10 MB** (5 MB before Chrome 113); for plain-text per-page notes this is effectively unlimited (hundreds of thousands of notes), and can be raised with the `unlimitedStorage` permission if ever needed. No backend, no account — matches the "local" requirement exactly.

**Manifest V3 realities (the main technical caveat):**

- The background context is an **ephemeral service worker**, not a persistent page. It is killed when idle and restarted on events. So the duplicate-tab state must be **recomputed on demand from `tabs.query` rather than held in memory**, or rehydrated on `onStartup`/`onInstalled`. This is the single most common MV3 mistake and the main thing the build must get right; it is well documented and entirely manageable.
- Content scripts cannot touch `chrome://`, the Web Store, or other extensions' pages, and favicon injection can be affected by a strict page CSP — the badge/popup highlight is the reliable path, favicon swapping a best-effort enhancement.
- Chrome is MV3-only for new extensions; Firefox supports MV3 with some differences and still allows MV2. Cross-browser support is a port, not a rewrite.

**Technical risks are low.** The riskiest piece is the UX decision of *how* to highlight without being noisy, and the service-worker lifecycle, both of which are known quantities.

## MVP scope

The smallest version that proves the idea — specifically the *combined* idea:

1. **Chrome, Manifest V3, one browser.** No Firefox, no cross-browser abstraction yet.
2. **Duplicate detection:** group open tabs (all windows) by normalised URL; when a group has 2+ tabs, show a badge count on the toolbar icon and list the duplicate tabs in the popup with click-to-switch and a "close duplicates" button. Skip favicon injection in the MVP.
3. **Per-URL notes:** a textarea in the popup bound to the active tab's normalised URL, saved to `storage.local` on input (debounced), reloaded when that URL is active again.
4. **The connecting feature:** in the popup, if the active tab is a duplicate, show a banner — "Already open in N other tab(s)" — above the note, so the user sees their existing note at the exact moment the duplicate is detected. This is the proof of the concept and the part no competitor has.

Explicitly **out of MVP:** sync, accounts, rich text, full-page overlays, automatic tab closing, tab search, mobile, Firefox/Safari ports.

## Risks and open questions

- **Differentiation risk (moderate).** Each half has mature free competitors. Mitigated only if the combined note-on-duplicate feature is genuinely the headline; otherwise users install one of each existing extension.
- **Distribution/discovery risk (moderate).** The Chrome Web Store is crowded with tab and notes extensions; reaching users needs a clear "you already wrote about this page" hook, not a generic "tab manager."
- **URL-normalisation ambiguity (low, but a real product decision).** Should `example.com/page` and `example.com/page#section2` count as duplicates? Should query params be ignored? This changes both duplicate detection *and* which note is shown, and must be one consistent, user-sensible rule.
- **Service-worker lifecycle (low).** If state is naively held in memory, highlights will be wrong after the worker sleeps. Known MV3 pitfall with a known fix (recompute from `tabs.query`).
- **Scope creep (moderate).** "Tab manager" and "notes app" both invite feature creep (sync, search, tagging). The MVP list above should be held to.
- **Open question:** is the primary user value the *memory saving* of closing duplicates, or the *context recall* of the note? The answer drives whether the default action on a duplicate is "switch to existing" or "keep both but show the note." Recommend defaulting to non-destructive (highlight + show note, never auto-close) in the MVP.

## Assumptions

Made to keep the report moving; flagged for the founder:

- "Browser extension" means **desktop Chrome first**; Firefox is a later port. Mobile browsers are out of scope.
- "Notes" are **short plain-text per page**, not rich documents, clippings, or annotations anchored to page elements.
- "Locally" means `chrome.storage.local` on the device: **no account, no server, no cross-device sync** in the MVP.
- "Highlight" means a **badge on the toolbar icon plus a popup list**, not modifying the page; favicon injection is an optional enhancement.
- A "duplicate" is two or more tabs whose **normalised URLs match**, across all windows.
- The extension is **free and open source**, consistent with the comparable tools.

## Recommended changes

1. **Make the note-on-duplicate connection the core feature, not two side-by-side features.** When a duplicate tab is detected, surface the existing note for that URL. Without this, the idea is redundant with existing extensions.
2. **Anchor notes to the normalised URL, not to a tab instance**, so notes survive tab closes and reappear on any tab — including a duplicate — showing the same page.
3. **Ship Chrome + Manifest V3 only for the MVP**; treat Firefox as a follow-up port. Do not build a cross-browser abstraction layer up front.
4. **Be non-destructive by default:** highlight and inform, never auto-close a tab in the MVP (unlike Duplicate Tab Detector / Dedupe). Closing is a user action from the popup.
5. **Define one URL-normalisation rule** (strip hash and common tracking params; keep the rest) and use it for both duplicate grouping and note keys.
6. **Skip favicon injection in the MVP** — badge + popup is reliable; favicon swapping fights page CSP for little early value.

## Sources

- Duplicate Tab Highlighter — https://microsoftedge.microsoft.com/addons/detail/duplicate-tab-highlighter/fpohoocdgjcnpjkkaacgmhkaonpobkdk
- Duplicate Tab Detector (Chrome) — https://chromewebstore.google.com/detail/duplicate-tab-detector/gkeihjnfokfjdgcdkgcpicokjmfdcbbd
- Duplicate Tab Detector (Firefox) — https://addons.mozilla.org/en-US/firefox/addon/duplicate-tab-detector/
- Prevent Duplicate Tabs (open source) — https://chromewebstore.google.com/detail/prevent-duplicate-tabs-op/ilnmljeceddiodghbgohocfbmlbmagga
- Dedupe (Firefox, open source) — https://github.com/BraedenSmith29/dedupe
- tab-dedup (Chrome, open source) — https://github.com/ivandrofly/tab-dedup
- Duplicate Tabs Closer — https://www.majorgeeks.com/files/details/duplicate_tabs_closer.html
- Sticky Note Per Tab — https://chromewebstore.google.com/detail/sticky-note-per-tab/fknkkkddfhndiigoddfddfgjjbkkapac
- Quick Notes Overlay — https://chromewebstore.google.com/detail/quick-notes-overlay/cgdpanpbmohpojjehlkhggdcangnapnm
- Papier — https://www.papier.page/
- Manifest V3 overview / service workers — https://developer.chrome.com/docs/extensions/develop/migrate/what-is-mv3 and https://developer.chrome.com/docs/extensions/develop/migrate/to-service-workers
- chrome.storage API and 10 MB local quota — https://developer.chrome.com/docs/extensions/reference/api/storage
