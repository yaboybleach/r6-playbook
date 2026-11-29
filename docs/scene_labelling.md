# Scene labelling: how to start (step 4 of docs/plan_scene_model.md)

Everything is local. The frames never leave your PC.

## Once

Installed on 2026-11-25:
- **Label Studio 1.23** is in `F:\dev\labelstudio-venv`, on Python 3.13. It's kept separate from r6playbook's environment, and sentry-sdk is pinned below 3 because 3.x breaks Label Studio's start-up.
- **SAM 2.1** weights are in `r6playbook/models/sam2.1_b.pt` and run in r6playbook's own `.venv` on the GPU.

1. Start both with one command:

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\labelling\start_labelling.ps1
   ```

   - Label Studio opens at http://localhost:8080. Sign up there: the account is local to this PC.
   - The outline backend runs at http://127.0.0.1:9090.
   - Both listen on this PC only. Close the window to stop both.

2. In the browser:
   - Create a project.
   - **Labeling Interface:** choose Code and paste `tools/labelling/scene_label_config.xml`.
   - **Settings → Cloud Storage → Add Source Storage → Local files:** set the path to `F:\dev\R6 Analytics\datasets\scene`. Leave "Treat every bucket object as a source file" off. Add it, but don't sync it: the tasks file brings the frames in.
   - **Data Import:** upload `datasets/scene/labelstudio_tasks.json`. That's 400 frames spread over 6 maps; Chalet is kept aside for testing.
   - **Settings → Model → Connect Model:** URL `http://127.0.0.1:9090`, with "Interactive preannotations" on.

## One-click outlines

In the labelling screen:
1. Turn on **Auto-Annotation** at the bottom of the screen.
2. Pick a label under **click**, for example doorway, and click the object. After about 2 s it comes back outlined as a polygon of that label.
3. If it took too much or too little, add more clicks. **Alt+click** marks "not this part".
4. Or pick a label under **box** and drag a rectangle around the object.
5. Fix the polygon by hand if needed. Only the polygons end up in the dataset: the clicks and boxes are prompts and are ignored.

Thin things, such as barbed wire or a frame edge, give no outline. Draw those by hand, or leave them out.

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
