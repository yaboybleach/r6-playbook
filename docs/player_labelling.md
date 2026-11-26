# Player labelling and training

The player detector finds enemies, teammates and bodies in the game view. It is for reviewing
recordings after a match only: `r6hud/guard.py` refuses it while `r6hud live` runs, and it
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
   - **Settings → Model → Connect Model:** URL `http://localhost:9090`, with "Interactive preannotations" on.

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
   .venv\Scripts\python tools\labelling\make_player_tasks.py --first 600 --val 100 --skip exports\players_1.json --model r6hud\models\players.pt --name labelstudio_tasks_2.json
   ```

   Import that file into the same project. Correct the drafts: delete wrong boxes, fix enemy/teammate, add the ones it missed.
4. Retrain on all exports together:

   ```powershell
   .venv\Scripts\python tools\labelling\ls_to_yolo_det.py exports\players_1.json exports\players_2.json
   ```
