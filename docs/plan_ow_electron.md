# Plan: building R6 Playbook on ow-electron

**Status (2026-12-03):** Overwolf approved the app; building starts. This is the build plan.
The rules, the game events and the reasons for ow-electron are in `docs/plan_overwolf.md`.
Sources are listed at the end (read 2026-12-03).

## What ow-electron is (from the technical overview and first-app pages)

- **Three npm packages:**
  - `@overwolf/ow-electron`: Electron plus Overwolf's features;
  - `@overwolf/ow-electron-builder`: electron-builder for ow-electron apps;
  - `@overwolf/electron-is-overwolf`: tells the app if it's running as ow-electron or plain Electron.
- **Overwolf packages** are switched on in `package.json` → `overwolf.packages`:
  - `gep`: game events;
  - `recorder`: OBS-based recording (still marked beta);
  - `overlay`: in-game windows;
  - `utility`.
  - **We use `gep`, `recorder` and `utility`. We leave out `overlay`:** no in-game overlay is the
    rule, and without it there's no injection into the game from our side.
- **Ads:** an `<owadview/>` tag (based on `<webview/>`) inside a `<div>` sized to a standard IAB
  ad unit. `--test-ad` shows a test ad in development.
- **Consent (CMP):** built in. It shows the consent prompt on launch where the law requires it
  (needed before ads in the EU and some other places).
- **Usage analytics:** on by default. `app.overwolf.disableAnonymousAnalytics()` cuts it to the
  minimum (launch and session signals). We call it, and name Overwolf's analytics in our privacy
  policy.
- **Distribution:** Overwolf hosts it, with:
  - a free CDN, managed in the Developers' Console;
  - a custom installer with the consent step built in;
  - an `electron-updater` endpoint.
  - Overwolf says to contact them to set these up.
- **Code signing:** our own certificate from a trusted CA, so Windows doesn't warn on install.
- **The app's id is made from `productName` and `author.name`** in `package.json`. It's fixed
  **Decided (2026-12-03): `productName` "R6 Playbook", `author.name` "yaboybleach".**
  once used, so **the final name must be in `package.json` before the first build we send**.
  - The name can't contain "bot" (ad partners filter it).
  - Read the id at runtime from `process.env.OVERWOLF_APP_UID`, after `app.whenReady()`.
- **The sample app** (github.com/overwolf/ow-electron-packages-sample, MIT) is the starting point:
  TypeScript, webpack, React, with:
  - `browser/` (main process);
  - `preload/`;
  - `renderer/`;
  - `common/`.
  It already has services for game events, the recorder (with a replay buffer driven by game
  events), the updater and ads. Its build config bundles `*.exe` files, which supports the plan
  to ship our helpers next to the app.
- **Tools:** npm or yarn. Overwolf says to run the dev build from an administrator prompt on
  Windows.
  - `@overwolf/ow-electron` 44.x (latest 44.11.3, Electron 44) needs **Node 22.12 or newer**.
    22.21 is installed here.

## Answers from Overwolf (2026-12-03)

- **Size:** they recommend keeping the app **under 400 MB**.
- **The name can contain "R6".**
- **Game events come from Overwolf's GEP API** (below).

## Installing and wiring the APIs (npm page and the Electron APIs overview)

- **Install** in `desktop/`:
  ```
  npm i -D @overwolf/ow-electron @overwolf/ow-electron-builder @overwolf/ow-electron-packages-types
  npm i @overwolf/electron-is-overwolf
  ```
  The packages can sit beside plain `electron`. Scripts:
  - `"start": "ow-electron ."`;
  - `"build:ow-electron": "ow-electron-builder --publish=never"`.
- **`package.json`:**
  - `"overwolf": {"packages": ["gep", "recorder", "utility"]}`;
  - `productName` and `author.name` (these make the app id).
- **The Overwolf packages are downloaded by the runtime**, not built into our installer, so they
  don't count against the 400 MB. They're reached through `app.overwolf.packages` once its
  ready event fires, which the sample shows.
- **Package channels:**
  - the packages manager can switch a package to a named channel (`setChannel`, `getChannel`,
    `getAvailableChannels`);
  - useful for trying a GEP or recorder beta on our own PCs before the players get it.
- **GEP (game events):**
  1. `game-detected` fires when Siege starts; call `event.enable()` in the listener.
  2. `setRequiredFeatures(10826, [...])` with the features we use. Events only flow for
     registered features.
  3. Listen to `new-game-event` (match start, kill, death…) and `new-info-update` (score, map,
     roster…).
  4. `getInfo(10826)` reads the current state at any time, for example when the app starts
     mid-match.
  5. `game-exit` fires when Siege closes.
  - **`elevated-privileges-required`:** fires if Siege runs as administrator. Events then need
    our app to run as administrator too. We show a message telling the player to start Siege
    normally (we don't ask for admin).
  - **`error`:** GEP errors go to the log and to diagnostics.
- **utility:** `trackGames()` plus `game-launched` and `game-exit`. This is the "is Siege
  running" signal for the call keys and the recorder's buffer. `scan()` finds installed games
  (we use it to find the Siege folder for the replay reader).
- **recorder:** `app.overwolf.packages.recorder` (start, stop, replays, audio tracks). See
  `docs/plan_overwolf.md` section 3.
- **app.overwolf:**
  - `disableAnonymousAnalytics()` has to be called on **every** launch, before `whenReady`;
  - `isCMPRequired()`, `openCMPWindow()` and the first-layer window handle the consent prompt.
    It goes in first-run onboarding, styled with our colours.
- **Ads:** `<owadview/>` in a `<div>` sized to an IAB unit, with a transparent background so our
  own fallback image shows when there's no ad.
  - Ads start muted.
  - **Overwolf has to set up their backend for our app id before any ad shows.** Contact them
    once the name is fixed.

## Size budget (under 400 MB)

Today's frozen Python app is 969 MB unpacked, and its installer is 0.63 GB:

| Part | Unpacked |
|---|---|
| Voice model (whisper small.en, fp16) | 464 MB |
| OpenCV | 87 MB |
| onnxruntime (HUD and player models) | 68 MB |
| CTranslate2 (runs whisper) | 66 MB |
| PyAV / FFmpeg | 65 MB |
| Tesseract OCR | 56 MB |
| Everything else | about 160 MB |

**Decided (2026-12-03): the first Overwolf release ships without voice calls.**

The app's value is the fight and match review. Whisper only feeds callout scoring, so the
helper is built without it:
- no whisper model;
- no faster-whisper, CTranslate2, tokenizers or hf_xet.

That's about 550 MB less unpacked, leaving the helper at about 420 MB unpacked. With
Electron, the installer should be about 0.25–0.3 GB, well under 400 MB, with no first-run
download.

What goes with voice, for now:
- the callouts on match pages, and the callout points in scoring;
- "your drone located the bomb" (+1), which comes from the announcer through Whisper, unless a
  game event gives it;
- voice as the play caller's backup. Clicking a play still works; that's the main way anyway.

What stays:
- **all four audio tracks are still recorded**, so review videos keep the comms;
- voice can come back later as an optional download and run on old matches too.

The work (in phase 6):
- `tools/build.py` gets a `--no-voice` option that leaves the packages above out;
- the helper reports `voice: false`, so the page hides the callout sections and Settings >
  Audio's voice options instead of showing empty ones;
- scans skip the listening step quietly. Today it already fails safely: `scan_listen` in
  `cli.py` catches the error and keeps the match without callouts.

**Later, if more room is needed:**
- With game events giving rounds, kills and operators, much of the OCR (Tesseract) and some of
  OpenCV may go after phase 4.
- The FFmpeg recorder parts go with the old recorder.

Check the installer's size at the end of phase 6, against 400 MB.

## The shape of the app

```
R6 Playbook (ow-electron)
├─ main process (TypeScript)
│   ├─ window, tray, single instance, hotkeys, updater, consent, analytics opt-out
│   ├─ game events (gep): Siege, game id 10826 → event log per match
│   ├─ recorder: game capture + 4 audio tracks, started/stopped by game events
│   └─ helper manager: starts, watches and stops the bundled Python helper
├─ preload: a small bridge (helper URL + token, app actions, recorder status)
├─ renderer: today's page.html, plus <owadview/> ad slots
└─ resources/helper/   the frozen Python service (today's PyInstaller build, no window or tray)
    ├─ HTTP API on 127.0.0.1 with the token (server.py, service.py)
    ├─ scans, reports, scoring, voice calls, team sync, phone view, play inbox
    └─ r6-dissect (replay reader)
```

**Python stays as a helper (plan A in plan_overwolf.md).** Electron is the app: it owns the
window, the game, the recording and everything Overwolf provides. The helper does the analysis it
already does, behind the HTTP API the page uses today. That's the fastest path. If Overwolf
later asks for more to move into Node, it can move one piece at a time behind the same API.

**What the helper loses:**
- pywebview, pystray and the hotkey thread (Electron owns them);
- the FFmpeg recorder and matchwatch (the ow-electron recorder and game events replace them).

The helper gets a `--headless` mode with only the API, plus a `/api/recording/new` endpoint
Electron calls after each match.

**The page:**
- It's loaded from the app's files, not from the helper, so `<owadview/>` and the preload bridge
  work.
- The bridge gives it the helper's address and token.
- The helper accepts that one origin (CORS) on top of the token check.

## Match flow on Overwolf

1. Siege starts → `gep` game-launched → enable events for 10826 and set the required features
   (`game_info`, `match_info`, `match`, `roster`, `kill`, `death`, `defuser`, `damage`, `me`).
2. The recorder keeps a short replay buffer while Siege runs, which covers the seconds before
   `match_start`.
3. `match_start` → start a recording, carrying over the buffer. Every event goes to
   `<video>.events.jsonl`, with its time from the start of the video.
4. `match_end` (or the game closing) → stop the recording, then call the helper:
   `POST /api/recording/new {video, events}`.
5. The helper reads the event log:
   - rounds, the score, kills and deaths, operators, plants and damage replace the HUD reads;
   - the scan runs only for what the events lack;
   - the replay (.rec) reader still adds the queue, rooms and full-team stats.
   Then it writes the match page as today.
6. **If events are down** (Overwolf's status page, or no `match_start` within N minutes of Siege
   running), the app records from Siege starting to Siege closing, and the helper falls back to
   today's HUD and replay detection.

**Nothing is shown in game.** Enemy operators and health from `roster` are used only after the
match.

## Audio tracks

| Track | Today | ow-electron recorder |
|---|---|---|
| 1 | Mix | Mix of all below |
| 2 | Game + in-game voice + announcer | Output: the game process |
| 3 | Mic | Input: the default mic, or the one chosen in Settings |
| 4 | Discord | App audio by process name `Discord.exe` |

The helper's `MIC_TRACK`, `TEAM_TRACK` and `DISCORD_TRACK` don't change. The first release has
no voice calls (see the size budget), but the tracks are recorded so the comms play back in
review and voice calls can be added later.

## Phases

Each phase ends with something that runs. The betas carry on from the Python app until phase 6
replaces them.

| # | What | Done when | Size |
|---|---|---|---|
| 0 | **Before code:** name and author set ("R6 Playbook" by "yaboybleach"); buy the code-signing certificate; ask Overwolf to set up ads for the app id, and about the CDN, installer and updater | Name in `package.json`; certificate ordered | S |
| 1 | **Shell:** fork the sample into `desktop/` in this repo; strip React demo screens; window, tray, single instance, the analytics opt-out; load page.html; helper `--headless` started and stopped by main | The app opens, the page works on the helper's data, closing the app stops the helper | M |
| 2 | **Game events:** a log of every Siege event to a file; one live match logged; compare with the replay file and our scan | A logged match where events and our match page agree on rounds, score, kills and operators | M |
| 3 | **Recorder:** game capture, NVENC/AMF/x264 choice, the four tracks, the replay buffer, start/stop by events; recorder stats into diagnostics; Settings page for quality and devices | A full match recorded with four tracks, no dropped frames, FPS cost measured against today's recorder | M |
| 4 | **Handoff:** event log next to the video; `/api/recording/new`; the helper uses events for rounds, kills, deaths, operators and plants; HUD scan only for what's missing; events-down fallback | A match page built from events, scanning in a fraction of today's time | L |
| 5 | **Hotkeys and play caller:** `globalShortcut` for the call keys, active only while Siege runs (from game events); the match mark key | Calls and marks land in the match like today | S |
| 6 | **Packaging:** ow-electron-builder with the helper in `resources/helper/`, built `--no-voice`; the page hides callout sections when voice is off; signing; Overwolf's installer and updater; data folder carried over from the Python app | A signed installer under 400 MB that upgrades a beta 4 install and keeps its matches | M |
| 7 | **Monetization:** consent prompt; the fixed ad slot (Home, one match, History & trends); test with `--test-ad`; Tebex tiers if chosen | Ads show only in the desktop window, next to content, never in game | M |
| 8 | **Store assets and compliance:** assets below; privacy policy; the Siege rules check (Private Mode, names as in game, no labels); the app tour | Everything in "Store assets" ready; compliance list ticked | M |
| 9 | **Testing channel:** the beta players move to Overwolf's package channels; the Drive releases stop | The team runs the Overwolf build for a week of matches | S |

Phases 2 and 3 can run in parallel once phase 1 is in. The full-release GUI (plan_release_gui.md)
fits beside phases 7–8, and its ad slot must be in its grid from the start.

## Store assets (prepare-your-assets page)

Uploaded in the Developers' Console, which opens after the first submission.

| Asset | Format | Size |
|---|---|---|
| Store tile | JPG, 72 PPI | 258 × 198 |
| Icon | PNG; must read on dark and light backgrounds | 55 × 55 |
| Hero image (top of the store page) | PNG or WebP | 1920 × 560 |
| Creator image (beside "About the creator") | PNG or WebP | 400 × 320 |
| Screenshots | JPG, at most 100 KB each, 1 to 5 | 1200 × 675 |
| Description | Markdown, at most 2000 characters with spaces | |

Notes for ours:
- **Screenshots:**
  - start from `out/gui_screens/`, retaken after the GUI declutter;
  - Home, one match, History & trends, Playbook and Team are the five;
  - at 100 KB each, cropped to one feature per shot.
- **Art:** none from Siege or Ubisoft:
  - no operator art, map art, logos or fonts;
  - our own drawings, and our own gameplay footage only where it shows our UI.
- **Description:** what it records, what the match page shows, the playbook and caller, team
  features; no "R6" claims until Overwolf answers the naming question.

## Repo layout and tooling

- `desktop/`: the ow-electron app (package.json, src/browser, src/preload, src/renderer).
- `r6playbook/`: unchanged, plus `--headless` and the new endpoint.
- `tools/build.py`: builds the helper only (no window libraries), then `desktop/` runs
  `ow-electron-builder` and includes `dist/helper`.
- `node_modules/`, `desktop/build/` and `desktop/dist/` go in `.gitignore`.
- Tests: the helper's pytest suite stays. Main-process code gets a small test set for the
  event-log writer and the recorder state machine, run against recorded event logs.

## Open questions (for the Overwolf contact)

Answered: the size (under 400 MB), the name ("R6" is allowed) and game events (GEP).

1. Is a bundled helper exe (the headless Python service and r6-dissect) fine inside that
   400 MB?
2. Is `damage` available in ranked?
3. How do we get ads set up for our app id, the custom installer and the updater endpoint?
4. Reading Siege's own replay files after a match: allowed?
5. The play caller (numpad calls during a match, nothing on screen): acceptable?

## Sources (read 2026-12-03)

- dev.overwolf.com/ow-electron/getting-started/onboarding-resources/ow-electron-technical-overview
- dev.overwolf.com/ow-electron/getting-started/onboarding-resources/first-app
- dev.overwolf.com/ow-electron/getting-started/onboarding-resources/prepare-your-assets
- npmjs.com/package/@overwolf/ow-electron (readme and registry data: 44.11.3, Node 22.12 or newer)
- dev.overwolf.com/ow-electron/reference/Overwolf-electron-APIs/Overview, and the app, gep,
  packages and utility overviews
- github.com/overwolf/ow-electron-packages-sample: package.json, docs/packages.md,
  docs/high-elevation-helper.md (only for overlays, so not needed), the game events and replay
  services
