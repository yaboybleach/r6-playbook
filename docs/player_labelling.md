# Player labelling and training

The player detector finds enemies, teammates and bodies in the game view. It is for reviewing
recordings after a match only: `r6playbook/guard.py` refuses it while `r6playbook live` runs, and it
takes only a recording file, never the screen. Frames stay on this PC.

## Frames

`tools/sample_player_frames.py` took 1,891 frames from the 9 analysed matches. They come from:
- the 3 s before each fight to 1 s after it, every 0.5 s, on foot only;
- 0.25 and 0.5 s before each "Kill" pop-up;
- just before each "Enemy Identified" pop-up.

The HUD is left as it is, because the model will see real frames. The Bank match of Nov 25
(`3-12-29`) is held back as the test match.

## Batch 1 (by hand, about 260 frames)

1. Start the tools if they aren't running:

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\labelling\start_labelling.ps1
   ```

2. In Label Studio (http://localhost:8080), create a **new project**, for example "Players". The scene project stays separate.
   - **Labeling Interface:** choose Code and paste `tools/labelling/player_label_config.xml`.
   - **Settings → Cloud Storage → Add Source Storage → Local files:** set the path to `F:\dev\R6 Analytics\datasets\players`. Leave "Treat every bucket object as a source file" off. Add it, but don't sync it.
   - **Data Import:** upload `datasets/players/labelstudio_tasks.json`. That's 200 training frames and 60 from the test match. Kill and spot frames come first.
   - **Settings → Model → Connect Model:** URL `http://127.0.0.1:9090`, with "Interactive preannotations" on.

3. Label:
   - Box **every player in view**:
     - **enemy:** any visible part, even a head over cover or a leg round a corner;
     - **teammate:** name tag or blue outline;
     - **body:** downed or dead.
   - **No players in view:** just Submit. Empty frames teach the model too, so don't skip them.
   - **Smoke, flash, heavy blur, or can't tell:** tick **skip**.
   - **Don't box:** your own gun or hands, drones, or gadgets. Players on a drone or camera feed *do* get boxed. Batch 1 is on-foot frames, so few will show up; feed frames get a batch of their own later.
   - **One-click boxes:** turn on **Auto-Annotation**, pick a label under the second row of labels, then click the player. A box comes back in about 2 s. If it only took part of the player, drag the edges, or draw the box yourself with the first row.
   - **Speed:** about 10–20 s a frame. Many fight frames have nobody in view.

## When batch 1 is done

1. In Label Studio, export as JSON, for example `exports\players_1.json`.
2. Then:

   ```powershell
   .venv\Scripts\python tools\labelling\ls_to_yolo_det.py exports\players_1.json --out datasets\players_yolo
   .venv\Scripts\python tools\train_players.py
   ```

3. Batch 2 is the remaining frames, with the first model's boxes already drawn:

   ```powershell
   .venv\Scripts\python tools\labelling\make_player_tasks.py --first 600 --val 100 --skip exports\players_1.json --model r6playbook\models\players.pt --name labelstudio_tasks_2.json
   ```

   Import that file into the same project. Correct the drafts: delete wrong boxes, fix enemy/teammate, add the ones it missed.
4. Retrain on all exports together:

   ```powershell
   .venv\Scripts\python tools\labelling\ls_to_yolo_det.py exports\players_1.json exports\players_2.json
   ```

## Batch 2: frames from the moment of each kill

The first batch's "Enemy Identified" frames (1 in 53 had a player) and fight-window frames were
almost all empty, and its kill frames were often a second early, because the scan's pop-up time
can be half a second late. `tools/sample_kill_frames.py` reads the second before each Kill pop-up
frame by frame with the HUD model to find exactly when it appears. The side pop-up shows ~0.4 s
after the kill (the +N score at the crosshair comes first), so it saves frames 0.50, 0.75 and
1.00 s before it. About half show the enemy you shot; the rest are kills through walls or out
of view, which no timing can fix: submit those empty (an empty frame teaches "no one here").

    python tools/sample_kill_frames.py out/batch out/recorded out/match_0325 out/kanal_full
    python tools/labelling/make_player_tasks.py datasets/players/kills --first 200 --val 60 --name labelstudio_tasks_kills.json

Import `datasets/players/kills/labelstudio_tasks_kills.json` into the Players project. The frames
sit inside `datasets\players`, so the project's file storage already serves them.

A generic person detector (COCO) doesn't help here: on your labelled frames it found a person in
11 of 36 frames with players and in 30 of 114 without. Once a few dozen more players are boxed, a
first model trained on your boxes can pick the frames with players instead.

## Batch 3: your kills and deaths, with the model's drafts

The match report places your kills, knock-downs and deaths on each recording (r6playbook.dissect), to
within about a second. `tools/sample_report_frames.py` saves the frames around them: 1 s, 0.5 s and
0 s before each kill or knock-down (the enemy you shot), and 1.5 s, 1 s and 0.5 s before each death
(the enemy who shot you is usually on screen then). Only recordings scanned with real frame times
are used; the held-out test match (`full`) is left out, so scores stay comparable.

    python tools/sample_report_frames.py
    python tools/labelling/make_player_tasks.py datasets/players/report --first 300 --val 0 --skip datasets/players/export.json --model r6playbook/models/players.pt --rank --name labelstudio_tasks_3.json

`--rank` puts the frames the model most likely sees a player in first, with its boxes already
drawn, and every fifth frame is one it saw no one in (its misses). Import
`datasets/players/report/labelstudio_tasks_3.json` into the Players project. For each frame:
fix or delete the drafts, add the players it missed (teammates matter most: the model has seen
very few), and submit frames with nobody in them empty.

When it's done, export (or `tools/labelling/ls_db_export.py Players --out datasets/players/export.json`),
then rebuild the dataset and retrain from the pretrained weights:

    python tools/labelling/ls_to_yolo_det.py datasets/players/export.json --out datasets/players_yolo
    python tools/train_players.py --model runs/players_pre/weights/best.pt --epochs 60 --hours 0.4 --name players_ft2

## Batch 4: a second test match, prep frames, more moments per kill

Pretraining on the public sets (tools/merge_public.py) didn't help: their images are squashed,
flipped or old footage, unlike these recordings, and the 34 boxes of the one test match were too
few to tell a better model from noise. So batch 4 adds labels from these recordings and a second
held-out match (Lair, 11-28 03:43), whose frames go to `images/val`:

    python tools/sample_report_frames.py --out datasets/players/batch4 --val "2026-11-28_03-43 Lair" --prep-every 8 --extra
    python tools/labelling/make_player_tasks.py datasets/players/batch4 --first 300 --val 64 --skip datasets/players/export.json --model r6playbook/models/players.pt --rank --name labelstudio_tasks_4.json

`--prep-every 8`: a frame every 8 s of prep on foot, where teammates are usually in view (the model
has seen very few). `--extra`: kills at -1.5 s and +0.5 s, deaths at -2 s and 0 s too.

Import `datasets/players/batch4/labelstudio_tasks_4.json` into the Players project and label as
before. `tools/train_when_labelled.py` waits for the batch to be done, then rebuilds the dataset,
trains until it stops improving (1.5 h cap, never while Siege runs) and installs the new model
only if it beats the current one on the held-out frames.
