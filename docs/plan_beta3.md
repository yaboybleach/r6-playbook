# Plan: beta 3 (1.0.0b3)

**Status (2026-11-30): first batch built and committed as 1.0.0b3; hotkeys, numpad calls, the play caller, the tray menu and window positions tested in the real app.** Model
training (HUD, player, scene, depth) is out of scope for this beta.

Built (the user's picks of 2026-11-30):
- Updater: after "Install now" the next start shows "Updated to x" with the notes, or why it didn't
  finish with Try again (updates.outcome, pending.json, the Inno log). The installer copy is kept
  until the new version starts.
- Window size and position remembered (data/window.json; the play caller has its own).
- GPU check: Settings > General > Graphics card (r6playbook/gpu.py, `r6playbook gpu-check`).
- Faster scans: decoding runs a few frames ahead in a second thread, and a scan reads in
  CPU threads / 4 parts (2-6; 2 while Siege runs). On 5 min of video, reading took 39.4 s at
  2 parts and 25.9 s at 6. Hardware decoding was measured and is slower here: the CPU decodes
  at 24x real time, d3d11va/cuda at 7-11x.
- Scan ETA in the Scans tab (scan timings kept per scan, progress.scan_rate).
- Matches: map and period filters, operator search, session groups with W-L.
- Hotkeys (Settings > Hotkeys; RegisterHotKey, no hooks): record, window, scans, play caller;
  Numpad 1-9 call the starred plays, 0 takes back, . switches side (only while Siege runs by
  default); tones instead of anything on screen. Tray: Call play menu. Play caller window.
- Team tab: Weekly report, Film room, Practice focus (r6playbook/teamroom.py).
- Phones watch recordings (permission "watch"): a 720p HLS stream made on request on NVENC
  (r6playbook/phonevideo.py), tap a fight or moment to jump to it.
- Fixes: a numpad take-back waits for a call still being saved; history knows a scan by its file
  name (a copied or moved scans folder no longer doubles matches); phone tests mock Tailscale (1.3).

Already there before beta 3: 2.2 (phones call plays, the "call" permission) and 3.4 (scans run at
below-normal priority).

Not started: scrim mode (explained to the user first, waiting on their answer); 1.4-1.9, 2.3,
2.4 (reorder/skip; the ETA is done), 2.5 (side/mode/squad filters, paging), 2.6, 2.7, 3.3, 3.5-3.8,
and the optional features in section 4 other than the three Team tab ones.

Beta 3 is the first version that reaches players through the in-app updater ("Install now"), so the
release itself is the end-to-end test of the updater. Everything below keeps the standing rules: no
overlay, no memory reading, no live enemy information, no auto-downloaded YouTube captions.

Sizes: S = under half a day, M = about a day, L = several days.

---

## 1. Unfinished fixes (carried over)

| # | What | Why | Size |
|---|------|-----|------|
| 1.1 | **Updater, end to end.** After relaunch, read the Inno log and show "Updated to 1.0.0b3" or the error. Keep the previous installer in `updates/` until the new version has started once. | b2 to b3 is the first real "Install now". A silent failure would leave players stuck on b2 without knowing. | M |
| 1.2 | **"What's new" after an update.** Show the signed `notes` from latest.json once, on first start. | Players see what changed without reading Drive. | S |
| 1.3 | **Phone-server tests.** 3 tests fail on this PC because they pick up the real Tailscale HTTPS name. Mock it. | A clean test run before each release. | S |
| 1.4 | **Team messages leftovers:** a Messages list on the phone view, pinned messages (IGL), quiet hours. | Listed as not built in plan_team_messages.md. Push to phones stays later. | M |
| 1.5 | **Phone offline screen** doesn't show on iPhone with Tailscale off. Check the icon's URL, service worker registration and iOS standalone mode. | Open, low priority. | S |
| 1.6 | **Recorder's in-game FPS cost.** Never measured. Needs one match with the recorder on and one with it off (your FPS counter). | Testers asked about frame rate. Needs your OK (desktop test). | S |
| 1.7 | **Team playbook leftovers:** per-map match plans; team view on phones. | Not built in the team playbook. | M |
| 1.8 | **roles.json review.** The operator-to-role table is still a draft. | Auto roles drive the tips. Needs you to look it over. | S |
| 1.9 | **Roster and editor checks are by convention.** Any app could write a team.json or claim to be the IGL. Optional: the IGL signs team.json and team plays with a key made in the app, the way releases are signed. | Fine for a trusted squad of 9. Worth it before the app spreads further. | M |

## 2. Quality of life

| # | What | Size |
|---|------|------|
| 2.1 | **Call a play from the tray.** A "Call play" submenu with Favorites. While Siege runs, the window closes when minimized (beta 2), so today calling a play means reopening WebView2. The tray costs nothing. | S |
| 2.2 | **Call a play from the phone.** The "call" permission already exists in phone pairing. Add the POST route and a call button on the phone. The phone becomes the second screen for the IGL, with no alt-tab. | M |
| 2.3 | **Recording storage limit.** Delete the oldest recordings over N GB (default 50), after they're scanned, and show disk use in Settings. Never touches Siege's MatchReplay folder. | S |
| 2.4 | **Scan queue view.** Each waiting recording, its progress and an ETA. Move one to the front or skip it. | M |
| 2.5 | **Matches: filters and search.** Map, side, mode, squad/solo, date. Load 30 rows at a time instead of all of them. | M |
| 2.6 | **First-run setup.** Three steps: team folder, profile (Siege name), recorder check (monitor, sound tracks). It replaces the install note's step 3. | M |
| 2.7 | **"Copy diagnostics" button.** Zips app.log, version, settings with paths removed, and the last update log. No video or voice. Testers attach it in the squad chat. | S |
| 2.8 | Remember the window's size and position. | S |
| 2.9 | **Optional global hotkey to call the next play.** It uses Windows' RegisterHotKey, which Discord and OBS also use, with nothing in the game. Off by default; check with you first. | S |

## 3. Speed and performance

**Measure first.** Add one log line per scan (seconds of work per minute of video, the ONNX provider,
frames read) and one at startup (time to tray, idle RAM). Then do whichever of these the numbers point
to:

| # | What | Expected gain | Size |
|---|------|---------------|------|
| 3.1 | **Check the installed app uses the GPU (DirectML) for YOLO.** onnx_yolo falls back to the CPU without saying so. Log the provider and warn in Settings. | Large if any tester is on the CPU | S |
| 3.2 | **Hardware video decode** (d3d11va through PyAV) for scans, plus decoding only at the sample rate. | Decode is often the slow part at 1440p | M |
| 3.3 | **Skip unchanged HUD regions.** Compare each region with the last sampled frame and run OCR only when it changed. Plus batched YOLO calls. | Fewer OCR calls per frame | M |
| 3.4 | **Scan at below-normal priority**, so a scan running after a match never stutters the game if Siege is reopened. | Smoother | S |
| 3.5 | **A lighter tray process.** Import onnxruntime, cv2 and Whisper only when a scan or recording needs them. | Lower idle RAM, faster start | S |
| 3.6 | **Team folder reads.** Cache each player's snapshot by its modified time instead of rereading the whole folder. Drive for desktop streams files, so every read can be slow. | Faster Team tab | S |
| 3.7 | **Page payloads.** Paginate matches (2.5), and cache built reports by their REPORT_V version. | Faster Home and Matches | S |
| 3.8 | **Installer size (1.3 GB).** List the biggest files in the build. Drop unused CUDA and Torch DLLs if any got in. Maybe fetch the Whisper model on first use. | Smaller download for each update | M |

## 4. Optional features (brainstorm)

These fit the app and the anti-cheat rules. Pick any for beta 3 or later.

- **Clip export.** One click makes an MP4 of a moment (±10 s) from your own recording, to post in
  Discord. Local ffmpeg; nothing is uploaded.
- **Film room.** The IGL picks moments from the squad's matches and adds them to a review list with
  comments. Teammates open the same moment in their own recordings: only the time and match id go
  through Drive, never video.
- **Weekly squad report.** Every Monday, a message in Messages: best plays, the weakest map and side,
  trends, the most-used and best plays.
- **Practice focus.** A player picks one habit (for example "drone before entry"), and the app tracks it
  over the next N matches with a small progress card.
- **Map ban and pick helper.** Before a match, use the squad's own history to suggest which maps to ban
  and pick. It uses only your past games, never live enemy data.
- **Operator pool.** Win rate and score per operator per player. Who should flex, and who covers which
  role.
- **Scrim mode.** Tag a match as a scrim, keep its stats apart, and add a note on the opponent.
- **Session card.** After a 1-4 game session: results, a trend, and one thing to work on.
- **Comms review.** Your mic callouts on the round timeline: info calls per round and callouts during
  fights. Tips only, never points.
- **Discord summary (opt-in).** Post the match summary to a webhook the user pastes in.
- **CSV export** of matches and fights for spreadsheets.
- **Strat board.** A simple drawing per play. Caution: Siege's map images are Ubisoft art, so the board
  would use the IGL's own screenshot or plain drawn shapes.

## 5. Suggested order

1. Measure (section 3, first line), 1.3, 1.1, 1.2: so the update itself is safe.
2. Quick wins: 2.1, 2.3, 2.7, 2.8, 3.1, 3.4, 3.5, 3.6.
3. Bigger items: 2.2, 2.4, 2.5, 2.6, 1.4, then the speed work the numbers point to (3.2, 3.3, 3.8).
4. One or two optional features.
5. Build b3, test it here, publish, and watch the first "Install now" on a tester's PC.

## Questions for you

- Which optional features, if any, go into beta 3?
- Is the phone back in scope (2.2, 1.4)? Earlier you said the app is desktop first.
- Storage limit default: 50 GB, or another number?
- Global hotkey (2.9): yes, no or later?
