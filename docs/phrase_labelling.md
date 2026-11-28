# Labelling your mic phrases (strategy calls)

About 150 of your own phrases, each with a short clip of your mic. Your labels become the test set
for the strategy-call parser: it has to agree with you before any strategy tip is shown.
Only your own mic is used. Teammates' voices are never cut or stored.

## Start

    powershell -ExecutionPolicy Bypass -File tools\labelling\start_labelling.ps1

Open http://localhost:8080. The first time only, set up the project:
1. **Create project:** name it "Phrases".
2. **Labeling Setup → Custom template:** paste `tools/labelling/phrase_label_config.xml`.
3. **Settings → Cloud Storage → Add Source Storage → Local files:** set the path to
   `F:\dev\R6 Analytics\datasets\phrases\audio`, and leave "Treat every bucket object as a source file" off.
4. **Import:** `datasets/phrases/labelstudio_tasks.json`.

## Each phrase

- **Context:** the top line gives the map, round, side and phase, and the round's bomb sites.
  The phrases before and after are shown too.
- **Listen** with the space bar if the words look wrong.
- **Type** (keys 0–9). Pick the one that fits best:

| Key | Type | Examples |
|---|---|---|
| 0 | not a plan | banter, "let's go!" celebrating, complaints, "hold on" |
| 1 | enemy info | "Ash in Bar", "he rotated" |
| p | pick / ban | "get rid of Mira", "time to go Goyo" |
| 2 | site / hit | "let's go Kitchen", "B site" |
| 3 | setup / hold | "garage hold", "hold the same site" |
| 4 | tempo | default, slow, wait for picks / rush, go now |
| 5 | rotate / retake | rotate, fall back, retake |
| 6 | plant / defuse | "site control, plant", "play time" |
| 7 | utility | "save your flash for Kitchen", "use your utility" |
| 8 | role | anchor, roam, "I'll hold window" |
| 9 | together / numbers | play together, trade, "we're 3v2" |

- **Who** (for a plan): the whole team, one teammate, or yourself.
- **Place** (optional): the site or room the call names, the way your team says it ("B", "Kitchen", "garage").
- **Fixed words** (optional): what you really said, if the text is wrong. This teaches the
  app the words Whisper gets wrong ("different wheel" → the real room).

A phrase that's two calls at once ("Ash in Bar, let's rotate"): pick the plan.

## A second batch (an honest score)

The first 150 were used to write the rules, so the score on them flatters the parser. A fresh
batch it has never seen gives the real number:

    python tools/labelling/make_phrase_tasks.py out/batch out/recorded out/kanal_full out/match_0325 -n 100 --seed 2 --skip datasets/phrases/labels.json --name labelstudio_tasks_2.json

Import `datasets/phrases/labelstudio_tasks_2.json` into the same project, label it, then:

    python tools/labelling/phrase_labels.py            # all your labels -> datasets/phrases/labels.json
    python tools/eval_strategy.py --show
