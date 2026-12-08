# Share

A **Share** button on a match page (next to Full report). It packages the rounds and plays the
player picks into a small report, saved as pictures sized for a phone so it can be sent in a text
or a group chat. Asked for on 2026-12-07.

**Status: work in progress** (2026-12-08). The button and the dialog carry a WIP tag and say what
it saves and how it looks may change. Linking Discord to send a share is held for a later update.

## How it works

- The dialog lists the match's rounds, each with its scored plays. Tick a round for the whole
  round, or tick plays on their own. The round picked on the page is ticked when it opens.
- A preview on the right shows the report as it will look.
- **GIF of each play** (on by default): 6 s before the fight to 3 s after, at most 15 s, keeping
  the end. 480 px wide, 10 frames a second, 128 colours, no sound: about 2 MB for 10 s (measured on
  the 2026-12-06 Calypso Casino recording; 256 colours made GIFs three times bigger). Saved after
  the round's picture, named in the order to send them (`1a round 3.png`, `1b round 3 play 1 at 1-38.gif`).
  Too big for plain texts (MMS, about 1 MB); fine for iMessage, WhatsApp, Discord.
- **Pictures from the recording:** a still from the recording for each play (when the recording
  is still on this PC).
- **Save pictures** writes one PNG per round, plus a summary first when there's more than one
  round, to `Pictures\R6 Playbook\<map> <date> shared <local date and time>\`. A single picture is also copied, ready to
  paste. Copy buttons for each picture and Show in folder follow.

## What's in it

| Part | Where it comes from |
|---|---|
| Map, date, queue, match result | the match report (replay) |
| Your team's operators, yours highlighted | the match report |
| Enemy operators | the match report, else the ones the scan saw revealed on the HUD |
| Result, plant time, players alive at the plant, your kills | the scan's events and the play list |
| What happened: players down, your kills and death, the plant | the scan's events (`_events.csv`) |
| Your plays with their score breakdown | `_plays.csv` (scored plays only) |

Nobody else's name is in it: players are "you", "a teammate", "an enemy" or the operator who
killed you. Names saved in the wrong encoding ("CapitÃ£o") are fixed.

## Where it lives

- `desktop/src/core/share.ts`: the data and the page. Test: `desktop/test/share.test.ts`.
- `desktop/src/api/routes/share.ts`: `GET /api/share/<id>`, `GET /share/<id>?r=&p=&pics=&part=`,
  `POST /api/share/<id>/save`, `POST /api/share/copy|show`.
- `desktop/src/scan/gif.ts`: a play's GIF, made in a scanner window (`worker.ts` job `gif`).
- `desktop/src/sharePictures.ts`: each picture drawn in a hidden window, 400 px wide at 3x (not an
  offscreen window: its capture fails in this Electron). End-to-end test, no app window needed:
  `npm run build && npx ow-electron test/electron/share-main.cjs [match id] [out folder]`.
- `r6playbook/app/page.html`: the button and the dialog (`#sh-modal`).

## Later

- **Share by link** (the end goal, 2026-12-07): a server-hosted page for the report, each play with
  its GIF embedded in it. The report page (`core/share.ts`) and the per-play GIFs are built to be
  reused for it.
- **Clip exporter** (the user's call, 2026-12-07): a "Clip play" button in the Share dialog opens it;
  MP4 clips with sound options, as the second choice after GIFs. A future update.

- The live tips window at each stage of a round, as in the Calypso Casino report (2026-12-07).
- Matches known only from the match report (Limited Match Data): no scan, so no Share yet.
- Send straight to the team folder or the phone view.
