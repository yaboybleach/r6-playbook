# Scene labelling: how to start (step 4 of docs/plan_scene_model.md)

Everything is local. The frames never leave your PC.

## Once

1. Install Label Studio. It goes in a separate environment, so it doesn't mix with r6hud's:

   ```powershell
   python -m venv F:\dev\labelstudio-venv
   F:\dev\labelstudio-venv\Scripts\pip install label-studio
   ```

2. Let it read the frames straight from the project folder, then start it:

   ```powershell
   $env:LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED="true"
   $env:LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT="F:\dev\R6 Analytics"
   F:\dev\labelstudio-venv\Scripts\label-studio start
   ```

3. In the browser:
   - Create a project.
   - **Labeling Interface:** choose Code and paste `tools/labelling/scene_label_config.xml`.
   - **Data Import:** upload `datasets/scene/labelstudio_tasks.json`. That's 400 frames spread over 6 maps; Chalet is kept aside for testing.
   - **Settings → Cloud Storage → Add Source Storage → Local files:** set the path to `F:\dev\R6 Analytics\datasets\scene`.

4. Optional, for one-click outlines: add the Segment Anything ML backend (Settings → Model). You click on a doorway and it outlines it. It needs a download of about 180 MB, so ask me to set it up.

## Labelling

- Outline every visible one of these: wall, soft_wall, wall_hole, doorway, window, hatch, deployable_shield, cover, floor.
- A barricaded doorway is still a doorway. A doorway with a hole knocked in it gets both outlines.
- Smoke, flash or a blurry turn: choose "skip". Don't guess.
- The blurred bands are the HUD. Ignore them.
- Rough speed: 30–60 s a frame. 400 frames is about 4–6 hours, and it can be spread over several sessions.

## When a batch is done

1. In Label Studio, export as JSON.
2. Then:

   ```powershell
   .venv\Scripts\python tools\labelling\ls_to_yolo_seg.py export.json --out datasets\scene_yolo
   .venv\Scripts\python tools\train_scene.py
   ```

   (`yolo11s-seg.pt`, about 20 MB, downloads on the first run.)

3. Tell me it's trained. I'll use the model to pre-label the next batch, so after that you only correct its outlines.
