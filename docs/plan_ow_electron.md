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
- **Game events come from Overwolf's GEP API** (below). **Siege is a supported game.**
- **Legal pages:** the GitHub repo is public now, so the Terms of Use and Privacy Policy are hosted
  there (GitHub Pages).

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
- **Ads:** `<owadview cid="…"/>` in a `<div>` sized to a supported unit, with a transparent
  background so our own fallback image shows when there's no ad.
  - Ads start muted.
  - Overwolf has to set up their backend for our app id before any ad shows.
  - See "Ads, consent, signing and release" below.

## Ads, consent, signing and release (release-your-app and the pages it links)

### Ads

**Supported container sizes:**

| Container | Video | Banners |
|---|---|---|
| 400×300 | 400×300, 300×250 | 336×280, 300×250, 250×250 |
| 400×600 | 400×300, 300×250 | 336×280, 300×600, 300×250, 250×250 |
| 300×250 | no | 300×250, 250×250 |
| 160×600 | no | 160×600, 120×600 |
| 728×90 / 970×90 | no | leaderboards |
| 400×60 | no | 400×60 (only at the top of an ad area) |

**Container rules:**
- the box is at least the size of the largest ad it can show;
- the box holds nothing but the ad;
- it's always visible; to pause ads, set the box to `display: none`;
- no lowered opacity;
- **it doesn't change between views of the same window**: if it must, close it and open a new one,
  never move or reuse it;
- it sits directly next to app content, with no empty gap between them;
- never in a window of its own, or on login, empty, error or notification screens;
- **one video ad per window at a time.** Two identical boxes in one window need unique container
  ids (`cid`, at most 20 characters, as `appname_WxH_window_position`).

**What this means for us:** the app is one window with tabs, and boxes may not change between
views.
- So there's **one ad rail in the window's frame, not an ad box on each page**:
  - it stays put across tabs;
  - each tab retags it with `customTracking` (`{"page": "match"}`, …), which updates without
    reloading the ad (ow-electron 42.7.1 or later);
  - it's hidden (`display: none`) on Settings, the editors, first run, and empty or error states.
- **Proposed layout:** a 400 px right-hand rail with one 400×600 box (video and banners),
  `cid="r6pb_400x600_dt_rt"`.
  - This is Overwolf's "Tower" family, rated high on revenue.
  - "Tower Plus" adds a 400×60 strip at the top of the rail and can come later.
  - Below about 1200 px of window width the rail hides, so small windows keep the content.
- `--test-ad` shows a test ad. **Real ads start only after Overwolf's QA tests them and turns ads
  on for our app id.**
- **This replaces the per-page ad slot in `plan_release_gui.md`:** the edit-mode grid fills the
  space left of the rail.

### Consent (CMP)

With the Overwolf installer:
- the installer shows the first consent screen during install;
- **on every launch, the app still checks** `app.overwolf.shouldShowCMPFirstLayer()` and, if true,
  calls `openCMPFirstLayerWindow({parent: mainWindow})`. Both calls are wrapped in try/catch, so
  the app always starts;
- **the ad rail is created only after that step finishes;**
- **Settings > Privacy has a "Manage" button** that opens `app.overwolf.openAdPrivacySettingsWindow()`
  (the second layer).

### Signing and dev mode

- **Dev mode:**
  - the Overwolf packages (GEP, recorder) load in local development only with `OW_CLI_EMAIL` and
    `OW_CLI_API_KEY` set;
  - the key is generated in the Developer Console under Profile > API Keys;
  - they go in a `.env` that is **never committed**, and in the VS Code launch config's `env`
    block for F5.
  - Without them the app runs, but with no game events or recorder.
- **Distributed builds:**
  - Overwolf signs the packages, and we sign the exe;
  - **without our signature, GEP and the recorder don't load**;
  - building also needs `OW_BUILD_KEY` (Console > Release management > App Keys).
- **First QA submission:**
  - goes in **unsigned**; Overwolf signs it for QA only;
  - our certificate is needed from the first real release.
  - So the certificate can be ordered while QA runs, not before phase 1.

### Installer

**Use the Overwolf installer.** It:
- downloads the app from their CDN;
- shows consent and Overwolf's terms;
- needs no signing of its own;
- is **the only way to use the Console's testing channels**, which is how the beta players move
  over.
- DevRel sets it up.

What we provide:
- an `.ico` with 16, 32, 48 and 256 px;
- a 144×144 PNG splash;
- a 521×145 transparent PNG shown while it downloads;
- optionally, a custom install folder (DevRel enables it).

### Legal (required before submission)

- **Public Terms of Use and Privacy Policy pages:** in English, with no login, on a stable domain.
  The installer asks players to accept them.
- **The Privacy Policy must include:** "R6 Playbook uses services provided by Overwolf Ltd.
  ("Overwolf"). Any information Overwolf processes in connection with those services is governed
  by Overwolf's privacy policy." The last words link to https://www.overwolf.com/legal/privacy/.
- **Ours must also describe:**
  - what stays on the player's PC (recordings, matches);
  - team sync through the team's own Google Drive;
  - the play inbox sending text to Claude with the player's own key;
  - Overwolf's analytics (minimum) and ads.
- **Hosting:** the code repo is private, so the pages need a public home: a GitHub Pages site
  from a separate public repo, or any simple site.

### The rest of the pre-submission checklist

- `productName` and `author` never change between versions.
- At least one desktop window; **no background-only app**.
- **First-run experience** introducing the main features (the app tour).
- **A hotkey reminder in Settings** (the open/close key and the call keys).
- **Works on a second screen** while Siege is on the first.
- Tested at various resolutions without overlap.
- Latest ow-electron version.
- Game compliance (Siege's rules).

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

## Phase 1 status (2026-12-03)

Built and run on this PC (2026-12-03):
- **`desktop/`:**
  - package.json: "R6 Playbook" by "yaboybleach", ow-electron 44.11.3, with the packages gep,
    recorder and utility;
  - `src/main.ts`: window and play caller window (sizes remembered), tray, single instance, the
    analytics opt-out, Overwolf package logging, external links in the browser;
  - `src/helper.ts`: the helper's start, ready check, event long poll and quit.
- **Python:**
  - `app --headless --parent-pid N`, with the token from `R6PLAYBOOK_TOKEN`;
  - `r6playbook/app/shell.py`;
  - `POST /api/shell/events` and `/api/shell/quit`;
  - exit code 3 when another copy runs.
- **The page loads from the helper** (`http://localhost:8766/`), not from the app's files, so
  there's one copy of page.html. Revisit in phase 7 if `<owadview/>` needs a local page and a
  preload.
- **Checked:**
  - the headless helper starts in about 1 s;
  - a second copy exits with 3;
  - quit ends it cleanly (exit 0);
  - it quits by itself when its parent process dies;
  - 527 Python tests pass; the TypeScript build is clean.
- **First run with the window:**
  - the app id is `hocdklgpgpacmkclghhgjooohmpihembagkjhebl`;
  - in dev mode, Overwolf's packages loaded: utility 2.12.10, gep 319.2.0, recorder 0.32.71;
  - the page loaded from the helper about 1 s after start.
- **The user checked** the window, the pages, the play caller, close-to-tray and Quit. Phase 1 is
  done (864a792).

## Phase 2 status (2026-12-03)

- **`desktop/src/gep.ts`:** when Siege is detected, it enables game events and turns on every feature
  Siege offers (`getFeatures`, so nothing is guessed). It logs every event and info update, plus
  `getInfo` snapshots, to `<data>/gep/<start>.jsonl` until Siege closes.
  - Only the newest 40 logs are kept.
  - The logs hold other players' in-game names, so they stay on this PC.
- **`tools/gep_log.py`:** summarises a log (counts by feature and key) and prints a timeline of the
  events and match-state keys.
- **First logged match (2026-12-03, Outback, Ranked Solo/Duo, lost 3–5):** compared with the
  app's own scan of the same recording.

  | | Game events | Our scan |
  |---|---|---|
  | Match start / end | `match_start`, `match_end`; our recording began 3 s after the start | The same match, cut by replay files |
  | Rounds | 8, each with start, end, outcome and the score | 8 |
  | Who won each round | All 8 | None yet (waits for the replay file) |
  | Sides | Attack R1–3, defense R4–7, attack R8 | The same (corrected 2026-12-04, below) |
  | Your operator per round | Every round (roster, the last pick of the round) | Not from the scan |
  | Your kills | 7 (`kill` events = roster total) | 6 (one missed in R5) |
  | Your deaths | 6 (`death` events = roster total) | 4 (R7 and R8 missed) |
  | Queue | `RANKED_SOLO_DUO`: **Solo/Duo vs Flex is known** | From the replay file |
  | Map | `OUTBACK` | Outback |

- **Findings:**
  - **Events beat the scan** on kills, deaths, outcomes and operators. Phase 4 takes these from
    events.
  - **Correction (2026-12-04):** the first comparison read each round's side and operator from
    everything up to the next round's start, which includes the next round's picks. Taken at
    `roundEnd`, the sides agree with the scan (attack R1–3, defense R4–7, attack R8), and the
    operators were Maverick, Maverick, Buck, Thorn, Mira, Valkyrie, Valkyrie, Brava.
  - **The kill feed (`match_info/kill_feed`) misses and misnames entries:** one of your deaths had
    no feed line, and one of your kills was credited to a teammate. Count your kills and deaths
    from `kill` / `death` and the roster; use the feed only for others' kills, and as a hint.
  - **The roster lags within a round:** it shows `NONE` during the operator pick, and `role`
    follows the pick. Take the values at `roundEnd`.
  - **Enemy operators aren't in the roster** (always `NONE`), so enemies are just "Enemy".
  - **`getFeatures` returned an empty list**, but info flowed once Siege was enabled. The shell
    now asks for about 20 s, then sets the documented features.
  - **Not seen:** `damage` (not in the documented list), `defuser` (no plant in this match).
    The scan still gives fights, rooms, utility and "shot first".
  - **The playlist names the queue,** so the replay reader is no longer needed for Solo/Duo vs
    Flex.
- **Phase 2 is done** (21a9192).

## Phase 3 status (2026-12-04)

Built and tested in one match (below):
- **`desktop/src/recorder.ts`:** Overwolf's recorder, OBS game capture of Siege's process (pid from
  the utility package's `game-launched`).
  - **Start:** phase `loading`, or `match_start` if loading was missed. The ban phase and the
    first round are in the file.
  - **Stop:** 5 s after `match_end`, or when Siege closes. Without a `match_start` within 5
    minutes of `loading`, the file is deleted (a dodge or a crash).
  - **Video:** the primary monitor's full resolution at the player's fps, ~0.1 bit per pixel
    per frame (12 Mb/s at 1080p60), a keyframe every 2 s, fragmented MP4. The best encoder the
    recorder finds (GPU first).
  - **Audio:** track 1 the mix, 2 Siege's process, 3 the default mic, 4 `Discord.exe`. This is
    the helper's layout, so voice and team tracks work unchanged.
  - **Files:** `<recordings>/Overwolf/R6Playbook_<date>.mp4`, apart from the helper's until
    phase 4. Each has a `.json` beside it: start time, length, the game event log, recorder stats
    and performance warnings.
  - The start and stop are also written into the game event log, on its clock.
  - On Quit, the recording is finished before the helper is stopped.
- **Opt-in while tested:** `R6PB_OW_RECORDER=1` in `desktop/.env`. The helper then starts with
  `--no-recorder`, so its own recorder doesn't start by itself or by its hotkey.
- **First recorded match (2026-12-04, Quick Match, Favela, 3 rounds, 529 s):**
  - 1920×1080 at 60 fps, NVENC H.264, 12.4 Mb/s, 857 MB;
  - **0 of 31,778 frames dropped by the encoder**, 12 of 32,031 skipped while composing, no
    performance warnings;
  - the recorder used 1% CPU and 246 MB;
  - all four tracks are there: the mix (sound 44% of the time), Siege (38%), the mic (7%, when
    the player spoke), Discord (silent);
  - recording began 12 s after `loading` (OBS start-up), so `match_start` is 10 s into the video;
    it stopped 6 s after `match_end`.
- **Findings for phase 4:**
  - when the shell starts in the lobby, Siege reports the previous match's score, map and mode.
    Trust match data only between `match_start` and `match_end`;
  - a `loading` phase also comes when leaving a match. It's harmless while recording, and a false
    start with no match is deleted after 5 minutes.
- **The player:** FPS in game felt normal. They weren't in a Discord call, so track 4 being silent
  is expected.
- **Phase 3 is done.** Left for later:
  - Discord on track 4, checked in a call;
  - the player's chosen mic and monitor (settings.json `mic`, `monitor`), in phase 6.
## Phase 4 status (2026-12-04)

- **`r6playbook/gep_match.py`:** each finished match in a game event log (`match_start` …
  `match_end`) becomes a record in the replay store's shape, `Match-<start>-gep.json` with
  `"source": "gep"`. It holds:
  - the queue, map and mode (sent while the match loads, before `match_start`);
  - each round's outcome, score, side and your operator, taken at `roundEnd`;
  - your team by name and their operators;
  - the round intel:
    - your kills and deaths from the `kill` / `death` events, named and with headshots from the
      matching feed line;
    - others' kills from the feed;
    - plants and defuses;
    - every event timed on the recording (`video_s`, from the recorder's start time);
  - team stats from the final roster.
  - The replay files' privacy rules apply: enemies are only "Enemy" (their picks aren't in the
    roster), and other players' ids and stats aren't kept.
- **The replay file wins:** `replays.stored()` drops a game-events record when Siege's replay file
  of the same match is there (same map, started within 3 minutes).
- **How it's used:**
  - `service.sync_replays()` (every 60 s) imports the logs. The match list, the match page and the
    stats use the record like a replay file's;
  - `reanalyse()` re-scores the scan with its intel (`dissect.correct_events`);
  - `dissect.place()` takes `video_s` as is.
- **Handoff:** after each saved recording, the shell calls `POST /api/recording/new {video}`. The
  helper takes only an `.mp4` in the recordings folder, reads the logs, and queues the scan.
- **Checked on the two logged matches:**
  - Outback: 7 kills and 6 deaths as on the scoreboard, Solo/Duo, lost 3–5. Siege's replay file is
    there too and is kept;
  - Favela: Quick Match, Hostage, lost 1–2, from events only.
- **Sides:** a side the scan couldn't read is filled in from the record's round role (`pipeline.compute_match`,
  for replay files too). A side the scan did read is never changed.
- **The Favela recording from phase 3, scanned as the app would:**
  - map, rounds, fights and all four audio tracks read;
  - re-scored with its game-events record: no kill/death corrections needed (they agreed);
  - round 1's side, unknown to the scan, came from the events (defense). Round 1 went from "?"
    (−1) to defense (+2, 4 moments scored).
- **Tests:** tests/test_gep_match.py and the handoff test in test_shell.py; 534 pass.
- **End to end (2026-12-04, Outback, Unranked, lost 2–4, 1,499 s):**
  - recorded by Overwolf's recorder (0 of 89,957 frames dropped), handed to the helper, scanned
    once Siege closed;
  - the match page has the right sides, results, scores and operators in all 6 rounds, and
    11 kills / 3 deaths. It matches the game events and Siege's replay file.
- **Fixed on the way:**
  - **Recordings folder:** the shell read the recordings folder from the wrong file. It now asks
    the helper (`GET /api/shell/recorder`), so both always agree.
  - **Handoff retry:** a handoff that fails (the app closed or crashed first) is retried at the
    next start. Each recording's `.json` notes `handed_over`.
  - **Missing rounds:** Siege's replay file can miss rounds (a Quick Match joined in progress
    started at round 2). The game events fill them (`replays._fill_rounds`). The scan loads its
    record the same way (`replays.load`) and is re-scored when rounds are filled
    (`replays.ref`).
  - **Round numbering:** switching events on during a match's load gives a catch-up burst
    (number, `roundStart`, then `match_start`, within milliseconds). That `roundStart` is kept,
    and rounds are numbered by Siege's own `match/number`, so a missed round leaves a gap
    instead of shifting the rest.
  - **Video link:** a recording started by `match_start` begins a few seconds after it, and
    still links (up to 30 s).
- **Phase 4 is done.** Left for phase 6: Overwolf recordings are saved in `Overwolf\` and keep the
  recording's name. In phase 6 they go in the recordings folder itself, where the app renames them
  "<date> <map>".

## Phase 5 status (2026-12-04)

- **The hotkeys stay registered by the helper.** It already uses Windows' RegisterHotKey, the same
  call Electron's `globalShortcut` makes, with Settings > Hotkeys, conflict reports and the numpad
  only while Siege runs. Moving them would change nothing for the player.
- **What changed is where the recorder keys act.** With Overwolf's recorder on (the helper runs
  `--no-recorder`), the record key (Ctrl+Alt+R), the match mark (Ctrl+Alt+M) and the page's
  recorder buttons send `record` (start / end) to the shell, through the existing event link.
  - The shell's recorder gains `manual()`: a recording started by hand is never deleted as "no
    match", and "end" saves it at once.
  - On quit, the shell finishes its recording itself.
- **The page shows Overwolf's recorder:** the shell reports `{siege, in_match, started}` on every
  change (`POST /api/shell/recorder`). The page then says "Waiting for Siege", "Siege open,
  waiting for a match" or "Recording a match" with its timer, as before.
- **Calls in game-events-only matches:** `playbook.round_windows` also takes each round's end time
  from the record (`end_epoch`), so numpad and click calls find their round.
- **Tests:** test_shell.py (keys and buttons drive the shell's recorder; the page shows its state)
  and test_gep_match.py (round windows); 538 pass.
- **Live check (2026-12-04):**
  - the page showed "Siege open, waiting for a match", then "Recording a match";
  - Ctrl+Alt+R started a recording by hand and stopped it; it was handed over at once;
  - two matches were recorded and handed over by themselves (0 frames dropped).
  - **Fixed:** the shell's start time is UTC, and the helper read it as local time (a −5 h
    timer).
- **Phase 5 is done** (the player chose to commit). Left: a numpad call confirmed in a live match.
  Its key code didn't change; the round matching behind it is tested.

## Phase 6 status (2026-12-04)

- **`python tools/build.py --overwolf`:** only the helper, into `dist/helper/R6 Playbook/`. It has no
  faster-whisper, CTranslate2, tokenizers, Hugging Face or small.en model, and no installer, release
  key or update file. 435 MB unpacked.
- **Without voice** (`r6playbook.paths.VOICE`):
  - callouts are forced "off", so scans skip listening and score without callout points;
  - Settings > Audio hides the Callouts card, and its Save button moves to the mic card.
- **`npm run build:qa` (desktop/):** the unsigned installer that Overwolf's first QA submission
  wants. `-c.overwolf.requireSigning=false` is set only there; release builds still require
  signing.
  - **`R6PlaybookOverwolf-Setup-1.0.0-beta.5.exe`: 269 MB, under the 400 MB.** Installed: 792 MB
    (the ow-electron runtime 238 MB, the helper ~420 MB, Chromium's files).
  - The frozen helper started headless in 1.2 s, reported no voice and Overwolf's recorder, and
    quit cleanly.
- **Overwolf's recorder is the only recorder:**
  - on by default (`R6PB_OW_RECORDER=0` keeps the helper's in dev);
  - it saves into the recordings folder itself, so the app renames matches "<date> <map>" after
    their scan;
  - each recording's notes go to `<data>/recordings/<name>.json`, out of the player's folder.
- **The player's settings:**
  - the mic (Settings > Audio, by name, mapped to the recorder's device id);
  - the monitor (Settings > General: 1 = main, then left to right), for the capture's resolution.
- **Data carries over:** the helper uses the same `%LOCALAPPDATA%\R6 Playbook` as beta 4 (matches,
  settings, the playbook, team).
- **Before the beta players move (phase 9):**
  - the beta's "start with Windows" entry would start the old app first, and the two can't run at
    once. The move has to uninstall beta 4 or remove that entry;
  - a settings save in the Overwolf build writes callouts "off" to the shared settings file.
- **Installed on this PC (2026-12-04):**
  - the QA installer ran silently into `%LOCALAPPDATA%\Programs\R6 Playbook` (beta 4 lives
    elsewhere);
  - the window opened, the helper started from `resources\helper` in ~3 s, and the page showed all
    61 matches;
  - as expected for an unsigned build, Overwolf's packages didn't load.
- **Found and fixed:** with voice off, the helper re-scored every scanned match without callout
  points, because the forced "off" looked like a change of setting. 12 matches were re-scored
  before it was stopped. A build without voice now leaves each match scored as it was
  (`_reanalyse`). The 12 were restored with the dev setup's voice, and a reinstall showed no
  re-scoring.
- **Shortcuts:** the installer took the desktop shortcut "R6 Playbook". It was pointed back to beta
  4 after the check. Phase 9 has to settle which app owns the name and the shortcuts.
- **Phase 6 is done.** The QA build is ready to submit:
  `desktop/build/R6PlaybookOverwolf-Setup-1.0.0-beta.5.exe`.
## Phase 7 status (2026-12-04)

- **Consent first (`main.ts consentThenAds`):** once the page has loaded, the app calls
  `shouldShowCMPFirstLayer()` and, if true, `openCMPFirstLayerWindow({parent})`, inside try/catch so
  the app always starts. The ad rail is created only after that.
- **Settings > General > Privacy > "Manage"** (shown only in the Overwolf app): the page calls
  `POST /api/shell/privacy`, and the shell opens `openAdPrivacySettingsWindow` (the CMP's second
  layer).
- **The ad rail (`desktop/src/ads.ts`, `assets/ads.html`):**
  - one 400×600 `<owadview cid="r6pb_400x600_dt_rt">` in a view of its own, docked on the right
    of the main window;
  - the page gives up that space through an inserted style (`body{margin-right:400px}`), so
    page.html is unchanged;
  - it's never recycled between tabs (the page changes tabs inside itself);
  - it shows only once the app's page has loaded: never on the start-up screen, in the play
    caller or on an error;
  - it hides when the window is narrower than 1200 px or shorter than 600 px;
  - nothing covers it, because the page's dialogs dim only the page;
  - links in an ad open in the browser.
- **Checked with Overwolf's test ad (2026-12-04):**
  - the rail showed beside the page and stayed put across tabs;
  - it hid below 1200 px and when minimized, and came back;
  - Privacy > Manage opened Overwolf's privacy window;
  - no consent first layer showed (not needed where the player is).
- **Left:** ask Overwolf to set up ads for the app id (no real ad shows before that); Tebex tiers,
  if wanted.

## The in-game playbook overlay (the player's decision, 2026-12-04)

The earlier "no overlay" rule predates the Overwolf APIs. On Overwolf the overlay uses Overwolf's own
signed injection, with no hook and no detection of ours, so the player asked for one for the release.
- **What it shows:** your starred plays for the map of the match being loaded, with their numpad keys
  and how each does on that map (`?view=overlay`, `GET /api/overlay?map=<Siege's map>&side=`).
  Read-only.
- **When (`desktop/src/overlay.ts`):**
  - shown from match found (phase `loading`) through the bans and each operator pick (`teammates`,
    `announce`, `variation_setup`, `operator_select`, `pending_round_setup`);
  - hidden when a round starts (`preparation`, `action`), at round results, in the lobby, at
    `match_end` and when Siege closes;
  - the side follows your roster line, and the map comes from `match_info/map_id`.
- **Overwolf's overlay rules** (game-compliance overview): only at natural pauses (loading,
  between rounds), never over the game's UI, never during active play, easy to dismiss.
  - It sits at the right edge, centred, 380×520, away from the ban and pick grids.
  - Clicks go through it to the game.
  - Ctrl+Shift+O (an overlay hotkey) hides it for the rest of the match or brings it back.
  - Settings > General > "In-game playbook" turns it off (settings `overlay`).
- **Injection:** the `overlay` package was added to `package.json`, and Siege is injected on
  `game-launched`. Never for an elevated Siege: no admin prompt; the log says to start Siege
  normally.
- **Left:** a live check in a match (place, timing, the hotkey). Ask Overwolf's QA whether showing
  during the bans and operator picks counts as "between rounds" for Siege.

## What the Overwolf edition leaves out (the player's decision, 2026-12-04)

- **Left out:**
  - phone access (Tailscale): its Settings cards and endpoints;
  - voice calls: callout recognition (no voice in the build) and the play editor's "Voice names";
  - the team-folder updater (Overwolf delivers updates, Appstore only).
- **Kept:** the team folder (Google Drive snapshots), so the Team tab, weekly report, film room,
  messages and shared playbook all work. In the Overwolf edition the Settings tab is called "Team
  folder".
- **Team folder quick setup (`r6playbook/teamfolder.py`, Settings > Team folder):**
  - it finds Google Drive for desktop and OneDrive (personal and work) on the PC;
  - **Create:** a team folder in either, with the roster (`team.json`) and you as its first member
    and IGL. Then it shows the two sharing steps and "Show in File Explorer";
  - **Join:** lists the team folders found up to two levels inside either cloud folder (a shared
    folder shows there once its shortcut is added). One click joins;
  - with neither installed: links to download them;
  - endpoints: `GET /api/teamfolder`, `POST /api/teamfolder/create|use|open`.
  - **A team server (invite codes, no cloud app) is planned for a later update.**
- **In code:** these are switched off by the edition (`service.overwolf`: the app runs as the
  shell's helper; `paths.VOICE`), not deleted. A separate edition that keeps phone and voice is
  planned as its own project.

## Phases

Each phase ends with something that runs. The betas carry on from the Python app until phase 6
replaces them.

| # | What | Done when | Size |
|---|---|---|---|
| 0 | **Before code:** name and author set ("R6 Playbook" by "yaboybleach"); generate the Console API key for dev mode (in a git-ignored `.env`); ask DevRel the open questions below | Dev mode loads GEP and the recorder on this PC | S |
| 1 | **Shell:** fork the sample into `desktop/` in this repo; strip React demo screens; window, tray, single instance, the analytics opt-out; load page.html; helper `--headless` started and stopped by main | The app opens, the page works on the helper's data, closing the app stops the helper | M |
| 2 | **Game events:** a log of every Siege event to a file; one live match logged; compare with the replay file and our scan | A logged match where events and our match page agree on rounds, score, kills and operators | M |
| 3 | **Recorder:** game capture, NVENC/AMF/x264 choice, the four tracks, the replay buffer, start/stop by events; recorder stats into diagnostics; Settings page for quality and devices | A full match recorded with four tracks, no dropped frames, FPS cost measured against today's recorder | M |
| 4 | **Handoff:** event log next to the video; `/api/recording/new`; the helper uses events for rounds, kills, deaths, operators and plants; HUD scan only for what's missing; events-down fallback | A match page built from events, scanning in a fraction of today's time | L |
| 5 | **Hotkeys and play caller:** `globalShortcut` for the call keys, active only while Siege runs (from game events); the match mark key | Calls and marks land in the match like today | S |
| 6 | **Packaging:** ow-electron-builder with the helper in `resources/helper/`, built `--no-voice`; the page hides callout sections when voice is off; Overwolf installer assets (.ico, splash, download image); the data folder in %LOCALAPPDATA% is reused as is | An unsigned build under 400 MB that finds a beta 4 install's matches (the first QA submission is unsigned) | M |
| 7 | **Monetization:** the consent check on every launch and Settings > Privacy > Manage; the 400×600 ad rail in the window frame, retagged per tab and hidden on Settings, editors and empty states; test with `--test-ad`; Tebex tiers if chosen | Test ads show only in the desktop window, next to content, never in game | M |
| 8 | **Submission:** public Terms of Use and Privacy Policy pages (with Overwolf's statement); store assets; the Siege rules check (Private Mode, names as in game, no labels); the app tour; the hotkey reminder; second-screen and resolution checks; submit to QA unsigned; order the code-signing certificate while QA runs | QA passes; the Console unlocks releasing | M |
| 9 | **Testing channel and first release:** signed builds (`OW_BUILD_KEY` and our certificate); the beta players install through the Overwolf installer on a Console testing channel; the Drive releases stop | The team runs the signed build for a week of matches | S |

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
3. Setting up ads for our app id and the Overwolf installer (we'll use it).
4. Reading Siege's own replay files after a match: allowed?
5. The play caller (numpad calls during a match, nothing on screen): acceptable?
6. Is the single 400×600 rail, hidden on settings and empty pages and retagged per tab, fine
   under the ad policy?

## Sources (read 2026-12-03)

- dev.overwolf.com/ow-electron/getting-started/onboarding-resources/ow-electron-technical-overview
- dev.overwolf.com/ow-electron/getting-started/onboarding-resources/first-app
- dev.overwolf.com/ow-electron/getting-started/onboarding-resources/prepare-your-assets
- npmjs.com/package/@overwolf/ow-electron (readme and registry data: 44.11.3, Node 22.12 or newer)
- dev.overwolf.com/ow-electron/reference/Overwolf-electron-APIs/Overview, and the app, gep,
  packages and utility overviews
- dev.overwolf.com/ow-electron/getting-started/release-your-app, and from it: monetization/advertising/overview,
  …/standard-ads/working-with-ads, …/standard-ads/recommended-ads-layouts,
  reference/ads/ads-sdk-api/overwolf-ad-view, reference/ads/consent-management-platform,
  guides/dev-tools/app-signing, …/dev-mode, …/overwolf-installer, live-game-data-gep/supported-environment
- github.com/overwolf/ow-electron-packages-sample: package.json, docs/packages.md,
  docs/high-elevation-helper.md (only for overlays, so not needed), the game events and replay
  services
