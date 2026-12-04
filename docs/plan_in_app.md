# Plan: everything in the app (no Python helper)

**Status (2026-12-04):** Overwolf won't allow the Python background process (the helper) for the
scoring, so the Overwolf app has to do it itself. This is "plan B" of docs/plan_overwolf.md. The
Python code stays the reference and the test oracle, and the desktop edition keeps running on it.

## What the Python helper does today (22,400 lines)

| Part | Lines | On Overwolf |
|---|---|---|
| Old recorder, screen capture, window, tray, single instance, sounds, hotkey thread (recorder.py, capture/, app/window.py, single.py, sounds.py, hotkeys.py) | ~3,000 | **Gone:** Overwolf's recorder and Electron do it (hotkeys → `globalShortcut`, sounds → the page's audio) |
| Phone access, voice recognition, updater (app/phone.py, phonevideo.py, audio.py, updates.py) | ~1,600 | **Gone:** not in the Overwolf edition |
| The API the page talks to (app/server.py, app/service.py) | ~3,500 | **Port:** a Node HTTP server in the main process, same `/api/...` routes and JSON, so page.html barely changes |
| Match records and stats (gep_match, replays, match_stats, impact, report, history, scrims, profile, operators) | ~2,800 | **Port:** plain logic |
| Coaching and team (tips, playbook, strategy, team, teamplay, teamroom, messages, snapshot, teamfolder, layouts, boards, library, inbox, importer) | ~4,300 | **Port:** plain logic; the play inbox uses the Claude JS SDK |
| **Scoring:** turning readings into fights and plays and scoring them (events, rounds, fights, plays, score, pipeline, callouts) | ~2,300 | **Port:** no image code in it at all |
| **Reading the HUD from video frames** (reader, detectors, digits, motion, killfeed, lineup, roster_icons, scene, ocr, hud_model, onnx_yolo, frames, source, layout) | ~2,600 | **The hurdle:** built on OpenCV and NumPy (below) |
| Replay files (.rec) through r6-dissect.exe (Go) | (Go) | **A separate program too:** compile r6-dissect to WebAssembly and run it in the app, or drop it (game events cover most of it) |

## The hurdle: reading the HUD without Python

What the scan reads, and what can replace it:

| Read from frames today | Instead |
|---|---|
| Rounds, round outcome, score, sides | Game events (done: gep_match) |
| Your kills and deaths, the kill feed | Game events (`kill`, `death`, `kill_feed`) |
| Operators (yours and your team's) | Game events (roster) |
| Your health, damage taken | Game events: roster `health` (live), `round_damage_report` (per opponent, by body part) |
| Plant / defuse | Game events (`defuser`), to confirm in a match |
| Shots fired (ammo counter), reloads | Frames: the ammo digits |
| Where you are (room names) | Frames: the location text |
| Gadgets and drones used, prep intel | Frames: HUD icons and counts |

So the frame reading that's left is narrower: the ammo digits, the location text and a few HUD
icons, at a few frames per second, on recordings after the match.

How the app can do it without a background process:
- **Decoding:** WebCodecs in a hidden renderer (Chromium's own hardware H.264 decoder), with
  mp4box.js to read the MP4. No ffmpeg, no PyAV.
- **The HUD model:** the same `hud.onnx` with onnxruntime-web (WebGPU, WASM fallback) in that
  renderer, or onnxruntime-node in the main process.
- **Image steps** (crops, thresholds, template matching for digits): plain TypeScript on the
  decoded pixels, or opencv.js (WASM) where a port would be long.
- **OCR** (the location text): tesseract.js (WASM), or a small ONNX text model trained on the HUD
  font.
- **Checking:** each ported reader is run on the same recordings as the Python one, and must give
  the same rows (the Python scan is the oracle).

## Order of work

| # | What | Done when | Size |
|---|---|---|---|
| 1 | **The API in Node:** settings, data folder, history (SQLite: better-sqlite3 or sql.js), the replay store; page.html served by the shell | The page runs on the Node API with today's data, read-only | L |
| 2 | **Matches from game events:** gep_match, match lists and pages, stats, impact, result/sides/operators; the recorder hands over to Node | A match page built with no Python, from events and the video | L |
| 3 | **Coaching and team:** tips, playbook and play caller, team view, messages, snapshots, team folder, layouts, boards | Every tab works with no Python, except fight scoring | L |
| 4 | **Scoring logic:** events → fights → plays → scores, fed by game events plus empty frame readings first | Scores for kills/deaths/trades from events alone; tests ported from tests/ | M |
| 5 | **Frame reading:** WebCodecs + hud.onnx + the ammo, location and icon readers | The same fight rows as the Python scan on the test recordings | L |
| 6 | **Replay files:** r6-dissect as WebAssembly (or retire) | Queue and full-team stats from .rec, in the app | M |
| 7 | **Remove the helper** from the Overwolf build; the desktop edition keeps Python | The installer has no Python; size well under 400 MB | S |

After step 3 the Overwolf app is fully usable without Python apart from scoring; steps 4–5 bring
the scoring back.

## Progress

**Overwolf's answers (2026-12-04):** native Node modules in the app's process, a WebAssembly build of
r6-dissect, and decoding our own recordings in the app are all allowed.

**Step 1 started (2026-12-04): the app's own API, with the helper behind it.**
- **`desktop/src/api/server.ts`:** a Node HTTP server on port 8766, which the page talks to.
  - Ported routes are answered there; anything else is passed through to the Python helper, which
    now runs on 8768. Pass-through streams both ways, including the video's byte ranges.
  - The same rules as the Python server: only this PC (Host), and the token on every change.
- **Ported so far:**
  - the page and `/vendor/*` (`api/routes/static.ts`);
  - settings reading and the layout check (`api/settings.ts`);
  - the data folder (`api/paths.ts`).
- **Match records from game events now come from the app** (`core/gepMatch.ts`, a port of
  gep_match.py, with operators and maps from the shared data in `core/gameData.ts`).
  - The map table moved to `r6playbook/data/maps.json`, which both sides read.
  - The app imports at start, 8 s after each match ends, and when Siege closes.
  - The helper runs with `--no-gep-import`, so only one side writes those records.
- **SQLite:** Electron 44 carries Node 24 with SQLite 3.53 built in (`node:sqlite`), so the history
  database needs no native module.
- **Tests (`npm test` in desktop/, vitest):** the server rules, and gep_match's tests ported with the
  same synthetic log.
  - Parity test: `R6PB_PARITY=1 npx vitest run test/parity` compares TypeScript with Python on the
    player's real logs. Identical on every logged match.
- **Checked in the app:** the page from the Node server, status, matches, and video ranges through
  the pass-through.

**Step 2 under way: the match screens from Node.**
- **Ported routes:**
  - `GET /api/matches`, the match list (`api/routes/matches.ts`).
  - `/video/<id>` (byte ranges) and `/report/<id>` (through the callouts setting).
  - `GET /api/match/<id>` and `/api/match/rMatch-...`, the match page (`api/routes/matchDetail.ts`). This
    covers the play list with ban-phase breaks, report events placed on the video, the scan checked
    against the report, the play called in each round (click or voice), and the team table with
    impact ratings.
- **Core modules (ports of the Python ones):**
  - `history` (node:sqlite), `replays` (the store, queues, one record per match), `scrims`;
  - `matchStats` (line, rounds, team, impact), `impact`;
  - `playbook` (reading: plays, calls, round windows, uses, voice calls);
  - `dissect` (place, check), `rounds` (breaks), `csv`, `mp4` (length from the header).
- **Python's numbers, exactly (`core/py.ts`):**
  - `pyRound` rounds the double's true value and sends only true halves to even
    (round(2.675, 2) == 2.67).
  - `pySum` is the compensated float sum that Python 3.12+ uses.
- **Parity on the player's real data:**
  - the match list is identical;
  - every report page, in every callouts mode, is identical byte for byte;
  - all 189 match pages (63 matches × 3 callouts modes) are identical.
- **Live:** Node answers the match pages in under half the helper's time. The only difference from the
  dev helper is `callouts`: the Overwolf edition has no voice, so Node says "off".
- **Next:** `/api/home`, `/api/history` (match_history and trends), `/thumb`, status and settings
  writes, then the playbook tab.

## Questions for Overwolf (answered 2026-12-04: all allowed)

1. Are native Node modules running inside the app's own process allowed (onnxruntime-node,
   better-sqlite3)? Or only WebAssembly?
2. Is a WebAssembly build of r6-dissect, run in the app, fine? Is reading Siege's replay files
   allowed at all?
3. Is decoding our own recordings after the match (WebCodecs, no extra process) fine?

## Notes

- Tests: the Python suite stays for the desktop edition. The TypeScript code gets its own
  (vitest), with the same fixtures, and the readers are compared with the Python output on real
  recordings.
- Size: without Python the installer drops to the Electron runtime plus models (~100–150 MB).
