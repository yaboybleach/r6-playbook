# Plan: moving R6 Playbook to Overwolf

**Status (2026-12-02):** research and plan only. The betas carry on as they are; nothing here
starts until you say so. Sources are dev.overwolf.com pages read on 2026-12-02 (listed at the
end). Overwolf's rules change, so re-check them before each step.

## The short version

- **Build on ow-electron, not ow-native.** Our UI is already a web page talking to a local
  HTTP API, which is how an Electron app works. ow-electron also gives Node.js and native modules
  (so the parts we keep from Python can run as helpers), Siege's game events, and an OBS-based
  recorder that uses Overwolf's signed game-capture hook.
- **Siege's game events replace most of the guesswork.** Overwolf reports match start and end,
  round start, end and outcome, the score, the map, the queue, the roster with operators, kills,
  deaths, plants, and a per-round damage report. Match detection by HUD or replay file isn't
  needed any more, and much of the HUD scan can go.
- **Four things change how the app works:**
  1. It must be built entirely on ow-electron.
  2. It must earn through Overwolf ads and/or Tebex subscriptions.
  3. It may only be distributed through the Overwolf Appstore, so the Google Drive installers
     stop at release.
  4. It must follow Siege's privacy rules: no tracing custom names back to players.
- **Questions for Overwolf before building:** they decide whether some of our pieces are
  allowed (section 6). Ask on the Overwolf Developers Discord before you open the account and
  pay the fee.

## 1. ow-electron or ow-native

| | ow-electron (recommended) | ow-native |
|---|---|---|
| What it is | A fork of Electron: Chromium and Node.js. A standalone app. | Overwolf's own CEF wrapper; a manifest and windows. Needs the Overwolf client. |
| Our UI | page.html carries over almost as is | Carries over, but there's no Node |
| Python and Go helpers | Node can start bundled programs (child processes), and native Node modules are supported | Only through C# plugins (there is a process manager plugin) |
| Recording | Recorder package: OBS-based, game capture, up to 6 audio tracks, per-app audio | media.replays / streaming APIs |
| Branding | White label: no Overwolf branding | Runs inside the Overwolf client |
| Code signing | **Our own certificate, paid separately** | Free, handled by Overwolf |
| Their measurements (idle CPU / RAM at peak) | 0.2% / 420 MB | 0.1% / 380 MB |
| Revenue share | Ads 70/30; Tebex 5% plus payment fees | Same |

ow-electron fits because the app is already "a web page plus a local service". The cost is
buying a code-signing certificate.

## 2. What Siege's game events give us (GEP, game id 10826)

| Feature | What it reports | Replaces or adds |
|---|---|---|
| `game_info` | Phase (lobby, operator_select, loading, round_results, …); the Steam id | Replaces the "is a match on?" guesswork |
| `match_info` | Events: match_start, match_end, kill_feed (attacker, victim, weapon, headshot). Info: map_id, game_mode (playlist / type / mode), match_id, round_outcome_type (eliminated, defused, time…) | **Replaces HUD- and replay-based start and stop.** The kill feed replaces the YOLO kill-feed tracking. |
| `match` | roundStart, roundEnd, roundOutcome (victory / defeat), matchOutcome; round number; score (you are always "blue") | Replaces round detection in the scan |
| `roster` | All 10 players: name, `is_anonymous`, suffix, player_id, team, **operator**, kills, deaths, assists, score, ping; also health | Replaces operator detection from the lineup and roster icons |
| `kill` / `death` | Your kills and headshots; knocked down, died, who killed you | Replaces your own kill pop-up reading |
| `defuser` | Planted, disabled | Replaces plant detection |
| `damage` | After each round: damage dealt to and taken from each opponent, by body part and type | New: "took damage before firing" and trading data |
| `me` | Your in-game name (or the streamer-mode name) | |

Notes:

- **The queue:** the playlist only says "RANKED". It doesn't split Ranked Flex from Solo/Duo, so
  the replay (.rec) reader stays for that. It also stays for rooms, plants and the full-team
  stats.
- **Never shown during a match:** the roster gives enemy operators and health live. Showing them
  during a match breaks Overwolf's competitive-advantage rule and our own rule. The app uses them
  only after the match.
- **The status page:** Overwolf publishes event health per game. The app should warn the player
  when Siege's events are down. Then it falls back to the replay files, which we keep.
- **For ow-electron, game events are enabled per app:** ask Overwolf to turn on Siege for ours.

## 3. Recording on Overwolf

The ow-electron recorder (built on OBS):

- **Game capture** of Siege's process, through Overwolf's signed hook, which BattlEye knows.
  This is what the capture branch wanted, without our own hook.
- **Encoders:** NVENC (H.264 / HEVC), AMD AMF (H.264 / HEVC / AV1), QuickSync and x264.
- **Audio:** up to 6 tracks.
  - Input and output can go on separate tracks, with a mix on track 1.
  - One app's sound can be captured by its process name (`Discord.exe`).
  - That keeps our layout: 1 mix, 2 game, 3 mic, 4 Discord.
- **Modes:**
  - standard (start to stop);
  - replay (a memory buffer saved on demand);
  - split files on demand or on a timer.
- **Stats while recording:** CPU, memory, FPS, dropped frames, disk space. These go straight into
  diagnostics.
- **Output:** fragmented MP4 by default, so a crash still leaves a playable file.

**The new recording flow:**
- `match_start` starts a standard recording (with a few seconds of replay buffer for the pre-match);
- `match_end` stops it.
- No cutter, no encode-ahead and no 12-minute buffer: the file is the match.

Our own FFmpeg recorder, the AAC encode-ahead, matchwatch's HUD probe and the cut logic are all
retired.

## 4. What happens to each part of today's app

| Part (today) | On Overwolf |
|---|---|
| Window (pywebview), tray (pystray), single instance, hotkeys | Electron: BrowserWindow, Tray, `requestSingleInstanceLock`, `globalShortcut`. The numpad call keys need a check: Electron registers them globally, so the "only while Siege runs" rule moves to game-running events. |
| page.html and the HTTP API (server.py, service.py) | The page carries over. The API is either kept in a Python helper first, or ported to the Electron main process (TypeScript) step by step. |
| Recorder (recorder.py, capture/*) | Replaced by the ow-electron recorder (section 3) |
| Match start and stop (matchwatch, HUD probe, ReplayWatch) | Replaced by game events. ReplayWatch stays as the fallback when events are down. |
| Replay reading (r6-dissect, a Go program) | Stays: a bundled exe started from Node |
| HUD scan (YOLO model, OCR, fights) | Much of it isn't needed: kills, deaths, operators, rounds and plants come from events. What's left (fight timing, "shot first") either keeps the model, run with onnxruntime-node, or comes from the damage report. Decide after a test match with events. |
| Voice calls (Whisper) | whisper.cpp through a Node module, or the Python helper |
| Reports, scoring, impact rating, tips | Port to TypeScript (pure logic, well tested). Or keep them in the Python helper. |
| Team sync (Google Drive), messages, snapshots | Node: Google Drive API. Allowed as an integration; the value stays in the desktop app. |
| Phone view (Tailscale, QR pairing) | Node HTTP server. Overwolf allows second-screen views. |
| Play inbox (Claude API, the player's own key) | Stays: a third-party integration, not monetization |
| Installer, updates, signed releases on Drive | **Replaced by the Overwolf Appstore and its package channels** |
| Map blueprints (the player's own imported art) | Stays local and is never shipped |

**The Python question:** Overwolf requires the app to be "built entirely" on ow-electron and
rejects apps that only partly use the Electron packages. A bundled Python helper behind an
Electron app probably counts as part of an ow-electron app, but this has to be confirmed before
building (section 6). Planning for both cases:

- **Plan A (if a helper is allowed):** Electron hosts the page, the recorder and the game events.
  Python (frozen, as today) keeps scans, reports and team sync. The move is fast: about a month
  of work.
- **Plan B (if not):** port the Python logic to TypeScript in the order of section 7, and run
  the models with onnxruntime-node and whisper.cpp. That's several months.

## 5. Rules that change the product

**Monetization** (required: ads, Tebex subscriptions, or both; nothing else):

- **Ads:**
  - only in the desktop window, never during play;
  - an ad box must always be visible and sit next to app content (not alone in a window, not on
    empty, error or login screens);
  - at most one video ad per page;
  - ad boxes are never reused across views.
- **Where ads would fit:** Home (after a match), the match page, History & trends.
- **The release GUI plan has to reserve an ad slot:** it's a fixed box that players can't drag,
  hide or resize.
- **Tebex** sells one-off purchases, subscriptions or tiers. The core can stay free, with extras
  paid. A suggestion to discuss:
  - free: recording, match pages, the playbook;
  - premium: team features (team sync, weekly report, film room), the phone view, no ads.
- **Payouts:** NET 60, at least $200, in USD through Payoneer. The registration fee comes back
  with the first payout.

**Distribution and access:**

- **Appstore only:**
  - public distribution outside Overwolf isn't permitted;
  - apps for personal use or a closed group aren't approved.
  - At release, the Drive installers and the signed-release updater are retired. Team testing
    moves to Overwolf's testing channels (package channels).
- **The name is permanent once it's submitted for review.** The app identity page doesn't say
  whether a game abbreviation like "R6" is allowed in a name. Ask before submitting.
- **Visual identity:**
  - our own look, not the game's UI;
  - no official Ubisoft logos or fonts.
  - Game visuals such as operator icons are a grey area: "when in doubt, leave it out".
  - The app already uses its own drawings and never ships map art.

**Siege's privacy rules (must be in place before submission):**

- **Private Mode:** support it, and never reveal that another player uses it. The roster's
  `is_anonymous` flag gives us this.
- **Names and avatars:**
  - show a player's custom name with its suffix exactly as in game;
  - if they hide their avatar, hide it in the app too.
- **Other players' info:** only seasonal win %, K/D, matches played and rank from their profile.
- **No labelling:** never label anyone (cheater, smurf, streamer).
- **No backtracking:** never link a custom name to a real player.
  - **Today's conflict:** the Roster pop-up joins other players across matches by profile id
    ("players you've played with").
  - **Fix:** joining by profile id is only for you and for teammates who joined the team in
    the app (that is, they agreed). Every other player only ever shows their name from that
    match, and isn't counted across matches.
  - **Done in beta 4 (2026-12-02).**
- **Ask about our own team stats:** they come from match data (replays and events), not from
  profiles. They should be fine for the team, but check that team stats count as match data.

## 6. Questions for Overwolf (Developers Discord), before the account and fee

1. Can an ow-electron app bundle and run helper programs (a frozen Python service, the
   r6-dissect Go exe) for analysis? Does that count as "built entirely on ow-electron"?
2. Is reading Siege's own match replay files (.rec, in the game folder, after a match) allowed
   for Siege?
3. May the name contain "R6" or "Siege"? Does Ubisoft need to approve the app (Siege isn't on
   the partner-approval list today)?
4. Is the play caller (team strategy, numpad calls during a match, nothing on screen) acceptable
   under the competitive-advantage rule?
5. Does local voice recognition of the player's own mic (Whisper, no upload) need anything
   special?
6. Can Siege's game events be enabled for our ow-electron app, and is the damage report available
   in ranked?
7. How should the current private beta (about six players) move to testing channels before the
   public release?

## 7. Order of work

| Phase | What | Size |
|---|---|---|
| 0 (now, in the betas) | Siege privacy rules (the profile-id fix); keep the UI talking only to the HTTP API; decide on a name | S–M |
| 1 | Ask the section 6 questions; choose plan A or B | S |
| 2 | Open the developer account (fee) and submit the idea; buy a code-signing certificate | S |
| 3 | ow-electron shell: window, tray, single instance, hotkeys, the page; plan A starts the Python helper | M |
| 4 | Game events: match and round tracking; an events-down warning with the replay fallback; one test match logging every event | M |
| 5 | Recorder: game capture and the four audio tracks, started and stopped by events; settings; stats in diagnostics | M |
| 6 | Scan rework: use events for kills, deaths, operators, rounds and plants; keep only what events lack | L |
| 7 (plan B) | Port reports, scoring, tips, team sync and the phone view to TypeScript | L |
| 8 | Monetization: an ad slot in the layout, Tebex tiers | M |
| 9 | Compliance pass (section 5), the app tour, QA, submission | M |
| 10 | Move the beta players to Overwolf testing channels, carrying their data folders over; retire the Drive releases | S |

## Sources (read 2026-12-02)

- ow-native/getting-started/guidelines-and-requirements and ow-electron/getting-started/guidelines-and-requirements
- ow-native/guides/game-compliance/per-game-requirements, …/overview, …/rainbow-6-siege
- ow-native/live-game-data-gep/supported-games/rainbow-six-siege
- ow-electron/getting-started/overview and …/onboarding-resources/frameworks-overview
- ow-electron/reference/Overwolf-electron-APIs/recorder/Overview, …/AudioTracks, …/ApplicationAudioCaptureParams,
  …/GameCaptureSourceSettings, …/ReplayOptions, …/ObsHostMode
- ow-electron/guides/product-guidelines/branding-intelectual-property/app-identity
- ow-electron/monetization/overview, …/advertising/overview, …/subscriptions/overview
- ow-electron/getting-started/become-a-developer
