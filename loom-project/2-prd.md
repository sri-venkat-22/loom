# PRD: TabTwin — a Chrome extension that highlights duplicate tabs and resurfaces your per-page notes

## Overview

**Goal.** TabTwin is a Manifest V3 Chrome extension that (a) detects when two or more open tabs show the same page and marks them via a toolbar badge and popup list, and (b) lets the user keep a short plain-text note per page, stored locally. The core, differentiating feature — and the reason this is one extension rather than two existing ones — is the intersection: when the active tab is a duplicate of another open tab, the popup surfaces the note the user has already written for that page, so the user gets "you already have this open" *and* "here is what you already thought about it" in one glance.

**Target users.** Developers, researchers, students, and other heavy browser users (20+ tabs across several windows) who re-open pages they already have open, lose scratch thoughts about pages, and prefer local, no-account, no-sync storage for privacy.

**How success is measured (post-release, owner: founder):**

- **Activation:** ≥ 70% of installs that open the popup at least once within the first day (measured locally via `storage` counters; no telemetry is sent anywhere — see NFR-7; an aggregate count is only visible to the user, so this metric is assessed from opt-in user feedback, not tracking).
- **Core-loop usage:** among users who open the popup on a duplicate tab, ≥ 30% use "switch to existing tab" or "close duplicate" at least once in the first week — evidence the combined loop is used, not just one half.
- **Note stickiness:** ≥ 20% of users with at least one note return to (view) that note on a later day.
- **Store rating ≥ 4.0** after the first 100 reviews.

These are directional targets for the founder to review; the extension itself collects no analytics (NFR-7), so they are validated via a short optional in-popup feedback prompt and store reviews, not instrumentation.

## User stories

- **US-1 — Spot duplicates.** As a heavy tab user, I want to see at a glance that I have the same page open more than once, so that I can stop splitting my attention and memory across redundant tabs.
- **US-2 — Switch instead of re-opening.** As a user who just opened a page I already have open, I want to jump to the existing tab (or close the extra one) from one place, so that I keep a single copy of the page without hunting through windows.
- **US-3 — Note per page.** As a researcher, I want to attach a short note to the page I'm on and have it reappear whenever I return to that page (in any tab), so that my scratch thoughts stay tied to the page that prompted them.
- **US-4 — Note surfaces on a duplicate.** As a user, I want the note I already wrote about a page shown to me the moment I open a duplicate of it, so that I recall my prior context exactly when it matters. *(This is the headline feature.)*
- **US-5 — Local and private.** As a privacy-conscious user, I want my notes and tab data to stay on my device with no account and no server, so that I can trust the extension with my browsing.

## Functional requirements

### Duplicate detection and highlighting

- **FR-1 (US-1, US-2, US-4) — Normalise URLs.** Define one function `normalizeUrl(url)` used by *both* duplicate grouping and note keys. It must: parse the URL; drop the fragment (`#...`); remove common tracking query parameters — at minimum `utm_source`, `utm_medium`, `utm_campaign`, `utm_term`, `utm_content`, `gclid`, `fbclid`, `mc_cid`, `mc_eid`, and any parameter starting with `utm_`; sort the remaining query parameters alphabetically by name; lowercase the scheme and host; remove a single trailing `/` from a non-root path. Two URLs are "the same page" iff their normalised forms are equal. (See NFR-8 for the canonical test set.) *Note: the Design agent must specify whether port, `www.` prefix, and default ports are also normalised; the PRD takes no position beyond the rules above — see Open questions.*
- **FR-2 (US-1) — Group open tabs.** In the background service worker, compute duplicate groups by querying `chrome.tabs.query({})` (all windows, normal + incognito per NFR-6), normalising each tab's URL with FR-1, and grouping tabs that share a normalised URL. A group with ≥ 2 tabs is a *duplicate group*. Tabs with non-web URLs (`chrome://`, `chrome-extension://`, the Web Store, `about:`, empty) are excluded from grouping and from notes.
- **FR-3 (US-1) — Badge count.** Show a badge on the toolbar icon with the number of *duplicate groups* currently open (e.g. "3" if three distinct pages are each open twice). When there are no duplicates, clear the badge. Badge text and background colour are specified by the Design agent; the badge must update within 1 second of any tab create/update/remove event (see NFR-1).
- **FR-4 (US-1, US-2) — Recompute on demand, never trust memory.** Because the MV3 background is an ephemeral service worker, all duplicate state must be recomputed from `chrome.tabs.query` whenever it is needed (popup open, badge refresh) rather than held in worker memory across events. Register listeners for `tabs.onCreated`, `tabs.onUpdated` (on `status`/`url` change), `tabs.onRemoved`, and recompute on `runtime.onStartup` / `runtime.onInstalled` so highlights are correct after the worker is killed and restarted.
- **FR-5 (US-1, US-2) — Popup duplicate list.** In the popup, list each duplicate group as: the page title, the normalised URL, and one row per tab in that group showing the tab's window and title. Each row offers:
  - **Switch to this tab** — focus that tab and its window (`chrome.tabs.update(tabId, {active:true})` + `chrome.windows.update(windowId, {focused:true})`), and
  - a per-group **"Close all but this tab"** action that closes the other tabs in the group (only ever on explicit user click — never automatically, per the non-destructive decision).
  - The group containing the *active* tab is visually emphasised (styling per Design).
- **FR-6 (US-2) — Non-destructive default.** The extension never closes, moves, or redirects a tab on its own. Every close/switch is initiated by an explicit click in the popup. There is no "auto-close duplicates" setting in the MVP.

### Per-URL notes

- **FR-7 (US-3) — Note editor for the active tab.** In the popup, show a plain-text `<textarea>` bound to the *active tab's normalised URL* (per FR-1). If a note exists for that key, prefill it; otherwise show a placeholder (e.g. "Note for this page…"). If the active tab has a non-web URL (see FR-2), the note area is disabled with a short explanation.
- **FR-8 (US-3) — Autosave, debounced.** Save the note to `chrome.storage.local` on input, debounced by ~300 ms, keyed by the normalised URL. An empty note deletes the key. On save failure (e.g. quota — see NFR-2), surface an inline error in the popup rather than failing silently.
- **FR-9 (US-3, US-4) — Note follows the URL, not the tab.** Notes are keyed by normalised URL, so a note written in one tab appears in any tab — including a duplicate — showing the same page, and survives closing and reopening the tab and the browser. There is no per-tab note.
- **FR-10 (US-3) — Unsaved-state correctness.** If the user edits a note and switches the active tab within the debounce window, the pending text must be flushed to the *original* URL's key before the popup rebinds to the new tab. Closing the popup with a pending edit must still persist it (save on popup unload as well as debounce).

### The connecting feature

- **FR-11 (US-4) — Duplicate banner with note.** In the popup, when the active tab belongs to a duplicate group (per FR-2), show a banner above the note editor reading "Already open in N other tab(s)" (with the exact count), followed by the existing note for that URL if one exists. This is the headline interaction and must be the most prominent element of the popup in that state. If the active tab is a duplicate and has a note, the note is shown even if the user opens the popup only to close the tab.

### Management

- **FR-12 (US-3, US-5) — Manage notes.** Provide a simple list of all saved notes (normalised URL + first line of the note), reachable from the popup, with per-note delete and a "Delete all notes" action with a confirmation step. (Full-text search and editing from this list are out of scope — see Out of scope.)

## Non-functional requirements

- **NFR-1 — Responsiveness.** Popup renders and reflects current duplicate state within 500 ms of opening; badge updates within 1 s of a tab event. The service worker must stay light: recompute on demand (FR-4) and avoid work on every `tabs.onUpdated` beyond a cheap URL/status check, so the extension is imperceptible on browsers with hundreds of tabs.
- **NFR-2 — Storage limits.** Use `chrome.storage.local` (quota 10 MB; 5 MB before Chrome 113). Plain-text notes are effectively unlimited at this size, but the app must handle a rejected write gracefully (FR-8). Do not request `unlimitedStorage` in the MVP.
- **NFR-3 — Supported platform.** Chrome, Manifest V3, latest stable and the two prior stable versions. Desktop only (Windows, macOS, Linux, ChromeOS). No Firefox/Safari/Edge ports and no mobile in the MVP.
- **NFR-4 — Permissions minimality.** Request only the permissions the features need: `tabs` (to read titles/URLs and switch/close), `storage` (notes). No `host_permissions`, no content scripts, no `<all_urls>` in the MVP — this keeps the privacy story clean and the review fast, and is why the MVP uses the badge+popup rather than page modification. (The Design agent confirms the final permission set in the architecture doc.)
- **NFR-5 — Reliability of state.** Highlight/note state must be correct after service-worker sleep/restart, browser restart, and extension update (recompute from `tabs.query` and read notes from `storage.local` on demand — FR-4, FR-9).
- **NFR-6 — Incognito.** The extension does not request incognito access (`incognito: "not_allowed"`/split is acceptable); duplicate detection covers normal windows only by default. If incognito support is added later it must be opt-in. (Design to confirm the default.)
- **NFR-7 — Privacy.** All data (tab URLs, titles, notes) stays on the device. No network requests, no analytics, no telemetry, no external fonts or third-party assets loaded at runtime. The extension must function fully offline.
- **NFR-8 — Testability.** `normalizeUrl` is a pure, exported function with a canonical test table covering: fragments, each tracking param, param sorting, case-insensitive host/scheme, trailing slash, root path, and non-web schemes. (The Testing agent traces its tests to FR-1/NFR-8.)
- **NFR-9 — Accessibility.** The popup is keyboard-navigable and operable without a mouse; badge text has a non-colour cue (the count itself); colour contrast in the popup meets WCAG 2.1 AA; controls have accessible names. (Detailed tokens are the Design agent's.)
- **NFR-10 — Distribution/compliance.** Because the extension handles user data (per-page notes, even stored only locally), the Chrome Web Store listing requires an accurate, linked privacy policy stating that notes are stored locally and never transmitted. The store listing's headline must lead with the note-on-duplicate hook, not "tab manager."
- **NFR-11 — Performance footprint.** No persistent background page; idle CPU ~0. Popup and badge logic must not block tab events (async, batched recompute).

## Acceptance criteria

**US-1 — Spot duplicates.**
- *Given* two tabs open to `example.com/a` and `example.com/a#sec`, *when* I look at the toolbar icon, *then* it shows a badge count of 1 (one duplicate group).
- *Given* three distinct pages each open twice, *when* I look at the badge, *then* it shows 3.
- *Given* I close one tab of every duplicate pair, *when* the tabs finish closing, *then* the badge clears.

**US-2 — Switch instead of re-opening.**
- *Given* `example.com/x` open in window 1 and window 2, *when* I open the popup and click "Switch to this tab" on the window-2 row, *then* window 2 is focused with that tab active.
- *Given* a duplicate group of three tabs, *when* I click "Close all but this tab" on one row, *then* the other two tabs close and the group disappears from the list, and no other tab is affected.
- *Given* the same page open twice, *when* I do nothing, *then* both tabs remain open (non-destructive default).

**US-3 — Note per page.**
- *Given* a tab on `example.com/p`, *when* I type "check pricing" in the note field and wait 1 s, *then* the note is saved.
- *Given* a saved note for `example.com/p`, *when* I close the tab, open a new tab to `example.com/p#other`, and open the popup, *then* "check pricing" is shown.
- *Given* a saved note, *when* I clear the text, *then* the note is deleted and no longer appears.
- *Given* the active tab is `chrome://extensions`, *when* I open the popup, *then* the note area is disabled with an explanation and no note is saved.

**US-4 — Note surfaces on a duplicate.**
- *Given* a note "re-read methods" saved for `example.com/p` and a second tab opened to `example.com/p?utm_source=x`, *when* I activate that new tab and open the popup, *then* I see the banner "Already open in 1 other tab" **and** the note "re-read methods" above/with the editor, in the most prominent position.
- *Given* a duplicate tab for a page with no note, *when* I open the popup, *then* the banner shows the count and the note editor is empty (no error).

**US-5 — Local and private.**
- *Given* the extension installed, *when* I inspect its permissions and network activity, *then* it requests only `tabs` and `storage`, makes no network requests, and works with the network disabled.

## Out of scope

For the MVP (per the approved idea report):

- Firefox, Safari, Edge, and any cross-browser abstraction layer; mobile browsers.
- Automatic closing/redirecting/switching of duplicate tabs; any "auto-dedupe" setting.
- Favicon injection or any in-page modification/overlay (requires content scripts / host permissions; badge+popup only).
- Sync across devices, accounts, or any server; cloud backup.
- Rich-text, images, or attachments in notes; notes anchored to specific page elements; capture of selected text.
- Full-text search over notes; editing notes from the management list; tags/folders.
- Tab search, tab suspension, memory-usage display, or any general "tab manager" features.
- `storage.sync`, `unlimitedStorage`, host permissions, content scripts, optional permissions UI.
- Analytics/telemetry of any kind.
- Internationalisation (English only in MVP).

## Milestones

Smallest useful first; each milestone is independently testable against the FRs listed.

1. **M1 — Duplicate detection core.** FR-1, FR-2, FR-3, FR-4. A working extension that badges the icon with the duplicate-group count and survives service-worker restarts. No popup yet (a bare popup that says the count is acceptable scaffolding). *This proves the hardest platform risk (MV3 lifecycle) first.*
2. **M2 — Popup duplicate list + actions.** FR-5, FR-6. Users can see duplicate groups, switch to a tab, and close extras.
3. **M3 — Per-URL notes.** FR-7, FR-8, FR-9, FR-10. Notes autosave and reappear by URL.
4. **M4 — The connecting banner.** FR-11. The headline feature: duplicate banner surfacing the existing note. *This is the proof of the concept; the product is not "done" without it even though it ships after M1–M3.*
5. **M5 — Notes management + hardening.** FR-12; accessibility pass (NFR-9); privacy policy text and store listing draft (NFR-10); quota-failure handling (FR-8/NFR-2).
6. **M6 — Release readiness.** End-to-end test pass, store assets, privacy policy link, submission to the Chrome Web Store.

## Open questions

1. **Normalisation edge cases (Design to resolve):** Should `www.` be stripped? Should default ports (`:443` on https) be removed? Should the path's trailing-slash rule apply to the root? The PRD fixes only fragment/tracking-param/case/slash-sort rules (FR-1); the remaining edge cases need one documented decision so duplicate grouping and note keys stay consistent.
2. **Badge semantics (Design/founder):** badge shows *number of duplicate groups* (this PRD's choice, FR-3) vs *number of redundant tabs* (groups summed). Groups is calmer; redundant-tabs is more alarming. Confirm before Design finalises.
3. **Incognito default (Design):** NFR-6 defaults to excluded; confirm whether any incognito support is wanted later (requires `split`/`spanning` decision).
4. **Primary value (founder, from the idea report):** is the headline *memory saving* (close duplicates) or *context recall* (the note)? This PRD assumes context recall (non-destructive default, FR-6) — confirm, as it drives the popup's default emphasis and the store listing.
5. **Note size cap (Design):** is there a per-note character limit (e.g. 10,000 chars) to keep quota failure impossible in practice, or rely on the global 10 MB quota + error handling?

## Sources

- chrome.storage API — quotas (local 10 MB / 5 MB pre-Chrome 113; sync 100 KB, 8 KB/item; `unlimitedStorage`) — https://developer.chrome.com/docs/extensions/reference/api/storage
- Manifest V3 and ephemeral service workers (recompute state on demand) — https://developer.chrome.com/docs/extensions/develop/migrate/what-is-mv3 and https://developer.chrome.com/docs/extensions/develop/migrate/to-service-workers
- Chrome Web Store privacy policy requirement for extensions handling user data (linked policy in the Developer Dashboard) — https://developer.chrome.com/docs/webstore/program-policies/privacy/
- Competitive landscape and the note-on-duplicate gap (Duplicate Tab Highlighter, Duplicate Tab Detector, Prevent Duplicate Tabs, Dedupe, Sticky Note Per Tab, Papier, et al.) — see loom-project/1-idea-report.md, Sources.
