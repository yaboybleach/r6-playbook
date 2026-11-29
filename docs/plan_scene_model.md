# Plan: a scene model for judging fights by their surroundings

**Goal.** Judge whether taking a fight was a good decision from the surroundings in the
seconds before it. Was the player in the open or near cover? Were they swinging past an
edge the enemy could pre-aim? Was the enemy holding an angle (sitting at a doorway, a
corner or a hole, aimed at where the player appeared)? That becomes a new "positioning"
stage in each play's score.

**Hard rule (r6playbook/guard.py).** This model reads the game world, not the HUD. Like player
detection, it runs **only on recordings, after the match**:
- It goes behind `guard.require_recording()`.
- It lives in its own module (`r6playbook/scene.py`) and its own `tools/` entry point.
- It is never imported by `r6playbook live`.
- `tests/test_guard.py` already fails if the live code reaches player detection. Add
  `scene` to the same check.

---

## What the model has to see

| Class | What it is | Why it matters |
|---|---|---|
| `wall` | Solid wall surface (reinforced or not) | No sightline through it; behind it is safe from that side |
| `soft_wall` | Destructible wall that's still intact | Can be shot through or opened: unsafe cover |
| `wall_hole` | Hole shot or blown in a wall or floor (murder hole, rotation, vertical hole) | A sightline the enemy can hold |
| `doorway` | Door frame or opening (barricaded or open) | Classic angle to hold or to swing |
| `window` | Window opening (barricaded or open) | Same as a doorway, often from outside |
| `hatch` | Floor or ceiling hatch (open or reinforced) | Vertical sightline |
| `deployable_shield` | Defender shield, Montagne/Blitz/Clash shield | Hard cover that someone placed: often marks where a defender is holding |
| `cover` | Objects you can hide behind: counters, tables, crates, sofas, cars, pillars | Cover available near the player |
| `floor` | Walkable floor | Tells open space apart from cover |

**Corners and edges** aren't separate objects. They are *the borders* between these classes
(the edge of a wall, the side of a doorway), plus jumps in depth (see Step 2). Both come
out of the model's output, so they don't need their own labels.

---

## Step 0: Pin down what "good" and "bad" mean (with you, about 1 hour)

1. Pick about 30 of your fights from the reports: some you'd call good, some bad, some unlucky.
2. For each one, write one line on why: "swung wide on a held doorway", "had a shield to
   peek off", "pushed open floor into two angles".
3. That gives the measurements the model has to support, and later the test set for the
   scoring rules (Step 8).

**Deliverable:** `docs/fight_judgements.md` with ~30 fights and your verdicts.

## Step 1: Choose the model type

- **Instance segmentation with YOLO11-seg** (Ultralytics, which you already have) for the
  objects: doorways, windows, holes, hatches, shields, cover. Each one comes out as an
  outline, not just a box, so its edges are usable.
- **Depth estimation with Depth Anything V2 (small)**, a pretrained model that needs no
  labels. It gives a "how far away" map for every frame, and edges and corners show up in
  it as sudden jumps in depth.
  - Download: ~100 MB. It runs on your 3080.
  - I'll ask before downloading.
- Surfaces (wall, soft wall, floor) go into YOLO-seg as well. One framework, one training
  setup.

## Step 2: A baseline without labels (depth only, 1–2 days)

Before any labelling, test what depth alone can do on your recordings.
1. Sample frames from the 3 s before each fight (`plays.csv` gives the times).
2. Run Depth Anything on them and measure:
   - **open space:** the share of the view more than ~8 m away;
   - **angles:** the number of strong depth edges, meaning places where the scene jumps
     from near to far, which is where someone can stand hidden;
   - **nearest cover:** how close the nearest near-object is.
3. Compare those numbers with your verdicts from Step 0. If depth alone already separates
   good fights from bad ones, the labelled model can be smaller and come later.

**Deliverable:** `tools/scene_baseline.py` and a short report of the depth measurements
against your verdicts.

## Step 3: Collect frames for labelling (1 day)

- **Where to sample:** around fights (5 s before to 1 s after), plus some droning and
  holding moments. Sample across every map and both sides.
- **How many:** start with about **400 frames**, and grow to ~2,000 through Step 5's loop.
- **Keep them varied:** skip near-duplicate frames (consecutive frames that look the same),
  and include smoke, flashes, dark rooms, and the stretched 3:2 view.
- **Hide the HUD** (blur or fill its areas) so the model learns the world, not the overlay.
  The layout files already say where every HUD element is.
- **Set aside a whole map** for testing (e.g. all Chalet frames), so the test shows whether
  it works on a map it never saw.

**Deliverable:** `tools/sample_scene_frames.py`, writing `datasets/scene/images/...`.

## Step 4: Labelling (the main effort)

These labels can't be made automatically like the HUD ones; someone has to draw the shapes.
To keep it fast:
1. **Tool:** Label Studio or CVAT, both of which run locally (nothing uploaded), with
   **SAM 2** (Segment Anything) assistance: click on a doorway and it outlines it.
   - Download: SAM 2 small, ~180 MB. I'll ask before downloading.
2. **Guidelines:** a one-page `docs/scene_labelling.md` with an example picture per class
   and the edge cases:
   - a barricaded doorway is still a doorway;
   - a door frame with a hole knocked in it counts as both doorway and hole;
   - smoke covering a wall: label the wall where you can see it.
3. **Rough cost:** with SAM, about 30–60 s per frame, so 400 frames is roughly 4–6 hours.
   This is the part where your game knowledge matters most: you would label, or check my
   suggested labels.
4. **Second pass:** review 10% of the frames to catch mistakes.

## Step 5: Train, then let the model help label (repeat 2–3 times)

1. Train YOLO11s-seg on the first 400 frames (1280 px, about 1 hour on the 3080).
   - Left-right flips are fine here, unlike for the HUD: the world has no text.
2. Run it on the next 400 unlabelled frames. You only correct its outlines, which is
   3–5× faster than drawing.
3. Retrain on everything, and repeat until the scores on the test map stop improving.
   That usually takes 1,500–2,000 frames.

**Deliverable:** `r6playbook/models/scene.pt`, `tools/train_scene.py`.

## Step 6: Test it

- **Scores:** outline accuracy (mask mAP) per class on the unseen map. Aim for doorways,
  holes and shields above 0.6 to start.
- **By eye:** a review video that draws the model's outlines over 2–3 fights, so you can
  judge them directly.
- **Hard cases:** smoke, flashes, quick turns (motion blur), night maps and elite skins.

## Step 7: Turn the outlines into measurements per fight

For the 3 s before each fight, and the fight itself:

| Measurement | Meaning |
|---|---|
| **exposure** | The share of the view that's open space or sightline openings (doorways, holes, windows) versus walls and cover |
| **open angles** | How many doorways, holes and depth edges were in view as the player moved: each is a place an enemy can hold |
| **peek type** | Did the player swing out past an edge (a slow "slice" vs a wide swing), or walk in from open floor? This comes from the player's own movement, which the app already reads (`r6playbook.motion`). |
| **cover nearby** | Cover or a shield within a short distance: could the player have fallen back? |
| **enemy holding** | Needs the player detector (`r6playbook/players.py`), a separate model: where the enemy appeared, compared with the outlines. Inside a doorway, hole or corner edge, already aimed at where you appeared = holding an angle. |

**Deliverable:** `r6playbook/scene.py` (behind the guard), which adds these fields to each fight.

## Step 8: Scoring rules, checked against your judgements

New stage in the play: **positioning**, added as one rule in `r6playbook/plays.py` (`@rule`).
Draft rules (weights to settle with you):
- −2 for swinging wide into 2 or more open angles with no cover nearby;
- −2 for taking a fight against an enemy holding an angle when you had other options
  (cover or a utility tool to clear it);
- +1 for taking a fight off cover or a shield;
- +2 for clearing an angle with utility, or slicing it slowly, before taking it.

Check the rules against the ~30 judged fights from Step 0. If the rules disagree with you
on more than about a quarter of them, change the rules, not your verdicts.

## Step 9: Report

- The report shows the "positioning" stage per play, with the reason: "pushed into 3 open
  angles (2 doorways, 1 hole) without cover".
- Optional: a snapshot of the moment before the fight with the angles outlined.
- **Recordings only.** The live page never shows any of this (the guard).

---

## Rough effort

| Step | Who | Time |
|---|---|---|
| 0 Fight judgements | you | ~1 h |
| 2 Depth baseline | me | 1–2 days |
| 3 Frame sampling | me | ~1 day |
| 4 Labelling, first 400 frames | you (SAM-assisted), with my pre-labels | 4–6 h |
| 5 Train and assisted relabelling ×2–3 | me + you checking | 1–2 weeks part-time |
| 6–7 Testing and measurements | me | 2–3 days |
| 8 Rules against your judgements | together | 1–2 h of your time |

## Risks

- **Map variety.** There are 20+ maps with reworks, and a model trained on 7 maps may miss
  rooms it never saw. That's why a whole map is held out for testing.
- **Destruction changes everything.** Walls get opened during the round. That's a reason to
  read the frames around the fight itself rather than a fixed map layout.
- **Smoke, flashes, motion blur.** At 2–4 frames a second, quick turns blur. Read more
  frames around fights for this model (recordings are 60 fps).
- **"Holding an angle" needs the enemy's position.** Without the player detector, the model
  can only say "you swung into open angles", not that an enemy was holding one.
- **Disk and downloads:** Depth Anything V2 small ~100 MB, SAM 2 small ~180 MB,
  datasets 2–5 GB.
