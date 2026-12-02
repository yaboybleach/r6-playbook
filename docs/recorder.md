# Recorder (`r6playbook record`)

r6playbook records matches itself, so it doesn't need Outplayed, OBS or NVIDIA. Everything is captured from outside the game:

| What | How | Touches the game? |
|---|---|---|
| Video | Windows Desktop Duplication of the game's monitor (like OBS "display capture"), encoded by the graphics card (NVENC) | No |
| Game sound (in-game voice, announcer) | Windows process loopback: the audio engine hands over what the game plays | No: the game isn't opened |
| Discord | process loopback of Discord | No |
| Your mic | the default recording device (or `--mic`) | No |
| Finding the game | Windows' process list and window positions (what Task Manager shows) | No |

There's no game-capture hook or injection of any kind.

## Use

```powershell
.venv\Scripts\python -m r6playbook.cli record
```

- **Start and stop:** it waits for Siege to start, records while it runs, and finishes 15 s after the game closes. It then waits for the next game. Ctrl+C stops and saves.
- **Where it saves:** `replays\r6playbook_<month-day-year_hour-minute-second>.mp4`.
- **Audio tracks:** 1 mix, 2 game, 3 mic, 4 Discord. Players like VLC let you pick a track; `r6playbook listen` reads them all.
- `--now`: start right away, without the game (for testing).
- `--scan`: scan each recording automatically when it's saved, into `out\recorded\`.
- `--devices`: list microphones and monitors. `--mic "Yeti"` and `--monitor 2` pick one.
- `--fps 30` and `--quality 26`: smaller files.

## What happens while recording

- A folder `replays\session_<date>_<time>\` fills with `video.mkv`, one raw file per audio track, and `session.json`.
- **Separate timing per track:** each audio packet is placed by the time Windows stamped on it. If Discord or the game is quiet, closed, or starts later, its track gets silence there, and nothing shifts.
- **When it stops,** the folder becomes one MP4, and the folder is deleted once that worked.
- **Saving is a copy, not a re-encode.** The video is encoded live in 10-second pieces. A low-priority thread encodes the sound to AAC
  3 s behind live (`enc_<track>.aac`). When a match ends, its MP4 is built by copying packets: a 4.3-minute test session took
  1.3 s instead of 29 s, so a 30-minute match saves in about 10-20 s instead of 3-5 minutes. The cost moves into the match:
  about 7% of one CPU core for the four AAC tracks. A session left by a crash has no enc files and is encoded at saving, as before.
- **When a match starts and ends:** Siege's own replay files decide (Match Replay on). Siege creates a
  match's folder when round 1 ends, named with the time the match began. Outside a match the recorder keeps
  the last 12 minutes, so the match is cut from 30 s before that time. It ends on a round that decides it, the
  next match's folder, 10 minutes with no new round (a forfeit), or Siege closing. The HUD model is the
  fallback when there's no replay folder, and it can't end a match the replay started.
- **By hand:** Ctrl+Alt+M (or the "Match started" / "Match over: save it now" button) marks a match the
  recorder missed, or saves the current one now.
- **What the app shows:** "Match over: saving 42%", then "last saved 2 min ago". A Windows notification appears when Siege isn't running.
- **Logs:** the recorder's messages go to `%LOCALAPPDATA%\R6 Playbook\logs\recorder.log`.
  Settings > General > Report a problem makes a zip of the logs for a bug report.
- **If the recorder is killed,** the folder stays. The next `r6playbook record` finishes it first, or run `r6playbook record --finish "replays\session_..."`.

## Measured on this PC (2026-11-27)

- **Video:** about 56 fps at 1920x1080. The capture process uses about a quarter of one CPU core; the video encoding runs on the RTX 3080's own video chip.
- **Sync:** sound lands 0–40 ms after the picture, the usual audio-output delay.
- **Not measured yet:** the frame-rate cost to the game in a real match. Compare your in-game FPS counter with the recorder on and off.
