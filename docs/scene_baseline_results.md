# Scene plan step 2: depth baseline results (2026-11-25)

**Data.** 74 fights from 9 matches (the 8 recordings of Nov 21 plus the Villa demo export)
had on-foot frames in the 3 s before them. Each was measured with Depth Anything V2 Small
(`tools/scene_baseline.py`, per-fight numbers in `out/scene/baseline_fights.csv`). Your own
verdicts (step 0) don't exist yet, so "bad" means one of the outcomes the app already reads.

**How to read the tables.** AUC is the chance that a bad fight's value is higher than a
non-bad fight's:
- 0.5 means no signal;
- below 0.5 means bad fights had *lower* values;
- above 0.5 means *higher*.

With only 13–20 bad fights, anything between about 0.35 and 0.65 could be chance.

## Caught (took damage before firing): 13 of 74

| Measure | Caught | Other | AUC |
|---|---|---|---|
| Angles in view (near-to-far edges) | 1.4 | 2.3 | **0.32** |
| Angles near the crosshair | 1.1 | 1.8 | **0.33** |
| Near cover / walls share | 0.21 | 0.19 | 0.61 |
| Open space share | 0.49 | 0.50 | 0.49 |

The same pattern holds on both sides:

| Side | Angles in view before being caught | Before other fights |
|---|---|---|
| Attack | 1.6 | 2.7 |
| Defense | 1.0 | 1.8 |

## Died (or traded): 20 of 74

| Measure | Died | Other | AUC |
|---|---|---|---|
| How far the centre of the view is | 0.74 | 0.79 | **0.33** |
| Near cover / walls share | 0.21 | 0.18 | 0.62 |
| Angles in view | 2.0 | 2.1 | 0.46 |

## What it suggests

- **Getting caught goes with seeing fewer angles.** Before those fights the player's view
  held fewer edges and more near surfaces: they were looking at a wall or along a
  corridor, not at where the enemy came from. This is "caught looking the wrong way", the
  opposite of checking angles. It's the strongest signal in the data, but with 13 cases it
  needs confirming on more matches.
- **Deaths go with looking at nearer things.** That fits the same idea: not watching the
  sightline the fight came from.
- **Open space alone says nothing.** Fights in big open rooms didn't go worse than in tight
  ones.
- **What depth can't say:** where the enemy was, and whether they were holding an angle.
  That needs the player detector. Nor can it say what an edge *is* (doorway, hole, shield);
  that needs the labelled model (steps 3–5).

## Next

1. **More fights:** tonight's Bank match is being scanned, and every new recording adds
   about 10.
2. **Your verdicts (step 0):** about 30 fights judged good or bad. They are the real test,
   because "died" and "caught" mix bad decisions with bad luck.
3. **A per-fight check worth trying now:** "angles you weren't looking at", meaning edges
   at the side of the view while the crosshair was on a near surface. It's the closest
   depth-only proxy for being caught off guard.
