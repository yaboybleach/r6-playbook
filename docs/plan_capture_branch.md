# Plan: a capture branch (beta 4 side branch `capture-experiments`)

**Goal:** find the cheapest way to record a match, measured in the game's own frame rate. The
question is whether a "game capture" approach like Outplayed's beats what the recorder does now.

**Status (2026-12-02): on hold. The current recorder stays.** The user's decision:
- No hook of our own, ever (BattlEye).
- No OBS install for players.
- The long-term route to game capture is publishing the app on Overwolf, whose signed hook and
  Siege game events come with the platform.

If the recorder's frame-rate cost needs fixing before then, do option A (zero-copy Desktop
Duplication) first. It needs no hook.

## What costs frame rate today

WebView2 (the app's window) is already shut down while Siege runs (beta 2): closing or minimizing
the window ends its process. So during a match the app's cost is the recorder's:

| Part | What it does | Likely cost |
|---|---|---|
| Video | Desktop Duplication (`ddagrab`) on the GPU, then **`hwdownload` copies every frame to the CPU as BGRA**, then NVENC uploads it back. | At 1080p60, about 500 MB/s across the bus each way, plus a CPU copy. The likely main cost. |
| Match watcher | A full-screen grab once a second (PIL ImageGrab), then the HUD model on the CPU. | Small but spiky. |
| Audio | Process loopback for the game and Discord, and the mic. | Very small. |
| AAC ahead (beta 4) | Four AAC tracks encoded live. | About 7% of one core, at the lowest priority. |

Nothing here has been measured in a real match yet (plan item 3.10). The branch starts by
measuring.

## The options

| # | Capture | Hooks the game? | Expected gain | Size |
|---|---|---|---|---|
| A | **Desktop Duplication, zero-copy:** `ddagrab` hands its D3D11 frames straight to NVENC (shared hardware frames context, no `hwdownload`). The frames never leave the graphics card, as in OBS's display capture. | No | Large: removes the CPU round trip | M |
| B | **Windows Graphics Capture** of Siege's window: the API behind OBS's "Windows 10 (1903+)" window capture. It works in borderless and fullscreen and also gives D3D11 frames. The bundled FFmpeg has no source for it, so this needs a small capture module (WinRT through `winsdk`, or a C++ helper). | No | Like A, and it captures only Siege (no notifications or other windows) | L |
| C | **OBS's game capture, driven by the app:** OBS (installed by the player) records through its own signed graphics hook. The app controls it through obs-websocket: start and stop per match, the file path, and the audio tracks. | Yes, but OBS's signed hook, which BattlEye accepts | The same as Outplayed: the copy happens inside the game's own frame | M |
| D | **Outplayed itself:** players record with Outplayed and the app reads its files, as the first prototype did (`recordings.json` still lists Outplayed files). | Yes, Overwolf's own hook | Same as C. Loses the separate mic and Discord tracks and the per-match cuts. | S |
| E | **The app's own graphics hook:** a DLL injected into Siege to copy its frames. | Yes, our own | Same as C | L |

**E is not something I'd build.** Siege runs BattlEye. A hook only goes unflagged when the
anti-cheat knows it: OBS's and Overwolf's hooks are signed and allow-listed. An unsigned hook
of ours injected into Siege looks like a cheat to BattlEye, and could get players banned. It
also breaks the standing rule for this app: no injection, no memory access, no overlays. C and
D give the same game-capture approach through hooks BattlEye already accepts.

## How to measure

Siege has a built-in benchmark (Options > Graphics > Benchmark). The same scene runs every time
and prints average FPS and frame times, so runs can be compared.

1. Same settings for every run: resolution, graphics preset, a frame cap off, 1080p60 recording at the same quality.
2. Five runs of each:
   - no recording;
   - today's recorder;
   - A;
   - B;
   - C (OBS game capture at the same NVENC settings);
   - D (Outplayed at its closest settings).
3. Record for each run:
   - average FPS and 1% lows (the benchmark's results file, plus PresentMon for frame times);
   - the app's CPU and GPU use (Task Manager's counters, logged by a script);
   - the recording's own dropped frames.
4. Also one real match per option, to check that the cuts, audio sync and HUD scan still work.

The runs need you at the PC: they show windows and record the screen. A tool,
`tools/capture_bench.py`, would read the benchmark's results files and the logs into one table.

## Branch work

1. `capture-experiments` from master after the beta 4 recorder changes.
2. The video process takes a capture backend: `dda` (today's), `dda-gpu` (A), `wgc` (B) and
   `obs` (C). They're chosen in a hidden setting, so the rest of the recorder (pieces, AAC ahead,
   cuts, sync) stays the same for A and B. For C, OBS writes the video and the app keeps its own
   audio tracks and cuts.
3. Build A first: it's the cheapest change and needs no new dependency. If A closes most of the
   gap to "no recording", B to E aren't needed.
4. Merge into beta 5 only what the numbers support. Everything else stays on the branch.

## Questions for you

- Is C acceptable? Players would install OBS, and the app would drive OBS's own signed hook.
- Should D stay possible as a fallback, at the cost of the separate audio tracks?
- Which preset and resolution should the benchmark use: yours, or the squad's most common?
