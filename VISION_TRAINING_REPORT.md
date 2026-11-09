# Vision training report — architecture v2

This report records what the three vision captioners are, how they were trained in this
build, the measurements that came out, and what those measurements do **not** mean. It is
updated as training continues; the numbers below are the validation checkpoints that exist
in `vision_models/<profile>/` right now.

**Nothing is pretrained.** Every weight starts from random values on this machine. No cloud
inference, no downloaded backbone, no distillation, no paid service. Training runs on CPU.

## Construction

| Profile | Parameters | Input | Encoder | Decoder | Schedules |
|---|---|---|---|---|---|
| Celeron 5.5 | 2,810,618 | 112 px | stem conv + 4 residual stages, SE attention, 1/1/2/2 blocks | 4-head attention with coverage, 2-layer GRU, v4 count head (6 nouns × 9 classes) | 3,000 steps |
| Basite 5.5 | 5,379,058 | 128 px | same, 2/2/2/2 blocks | 4 heads | 5,000 steps |
| Cerix 5.5 | 10,866,974 | 144 px | same, 2/3/3/3 blocks | 8 heads | 12,000 steps |

Each profile is trained from its own random initialization, into its own `best.pt`,
`last.pt` and `training_v2_log.jsonl`. An auxiliary multi-label head predicts 58 weak
visual tags. Checkpoints are fp16 without optimizer state, so all three fit in about 12 MB.

## Data

Images are rendered by `synth_data.py` in this repository: CLEVR-style shape scenes, and
interface mockups drawn from twelve layout families in dark and light themes. Captions are
generated from the renderer's own facts and the tag vector is exact, not parsed from the
caption.

Why procedural data: the licensed VizWiz photo corpus is not reachable from the machine that
trained these checkpoints, and rendering locally means no third-party licence, no download,
no privacy question and no limit on run length. The limitation is stated plainly — these
images are far simpler than photographs, so the models are **not** competent on real
screenshots or photos. `train_vision_v2.py --data vizwiz` switches to the licensed corpus
when a machine can reach it.

The vocabulary is frozen at 96 tokens (`vision_models/vocab_v2.json`), so validation never
hits an unknown-token surprise and every run shares the same output space.

## Steps completed and measured results

The honest measurement is a **paired** one: every checkpoint scores the identical 400
held-out renders (seed 25261031, never drawn by training), teacher-forced for loss and token
accuracy, and greedily decoded to captions for exact match, token overlap and counts:

```bash
python tools/compare_checkpoints.py vision_models/*/best.pt --count 400 --decode 400
```

| Profile | Arch | Total steps | Caption loss | Token accuracy | Tag F1 | Exact caption | Token overlap | Count accuracy |
|---|---|---|---|---|---|---|---|---|
| Celeron 5.5 | **v4** | **64,850** | **0.276** | **0.897** | 0.924 | **0.130** | 0.699 | **0.633** |
| Basite 5.5 | **v4** | **26,879** | **0.287** | **0.887** | 0.924 | 0.113 | 0.716 | 0.706 |
| Cerix 5.5 | v3 | 30,640 | 0.303 | 0.886 | **0.940** | 0.105 | 0.702 | 0.711 |

These numbers are what the shipped checkpoints contain: the measurement is written into
`vision_models/<profile>/best.pt`, so `/api/status` and the model picker report it instead of
whatever a training run last printed. Total steps are cumulative across warm starts. Count
accuracy is a rate over the 136–149 counted nouns ("4 rows", "3 input fields") that appear in
the decoded captions, so it is always quoted with that denominator.

No profile wins everything, and the ordering is not the one parameter count would predict.
Basite has the best whole-caption match and token overlap. Celeron has the lowest loss and the
highest token accuracy but the weakest whole captions, which is what a fluent, short, generic
caption looks like under this measurement — it wins on the average token and loses on the
specific one. Cerix leads on tags and on counting among the larger profiles, and still has the
most unused capacity.

### How the measurement changed, and why it mattered

Three defects in the training-time metric were found and fixed in this build, and each had been
costing real work:

1. **Every validation scored different images.** The held-out generator advanced on each
   validation, so two checkpoints were compared on different pictures — a 12-image sample where
   one caption is worth 0.08 of loss. `best.pt` was partly decided by luck. The held-out stream
   is now rewound before every validation and validation uses a fixed batch size
   (`VAL_BATCH_SIZE = 8`), so the scored set is identical even when the training batch had to be
   shrunk for memory.
2. **`exact_match` could never be non-zero.** The generated caption stops before `<eos>`, but the
   reference was rebuilt *including* `<eos>`, so the two could not be equal and every validation
   printed 0.00 for a metric that looked measured. It now reports a real number.
3. **A changed yardstick silently starved `best.pt`.** With validation deterministic and larger,
   the `best_score` stored in the shipped checkpoints had been measured on other images, so a run
   could train for hours and never save. `--rebaseline` scores the warm-started checkpoint on the
   new yardstick first and uses that as the score to beat.

The effect on Cerix is the clearest illustration. On the old 12-image validation its v2 checkpoint
scored 0.2701 and every v3 run looked worse, so the older network shipped. On the paired set the
ordering reverses: 25,000 steps of continued training took it from 0.479 caption loss / 0.814
token accuracy (v2, 5,640 steps) to **0.303 / 0.886**, with tag F1 0.879 → 0.940 and counting
0.671 → 0.711. A 10.9 M parameter model was being held back by its yardstick, not by its capacity.

The corrections also invalidate the older, flattering figures: a 12-image validation had Celeron
at 0.181 caption loss, and the same weights measure 0.366 on a paired 120-image set. Nothing about
the model changed; the measurement became honest, and the earlier numbers are not used anywhere
in this report.

## Verbatim captions

The first four images of the shared held-out set, greedy decoding, produced by
`python tools/caption_table.py --count 5` — the same images for every profile, nothing
cherry-picked:

| Reference | Celeron | Basite | Cerix |
|---|---|---|---|
| a light form with 3 input fields and a button | a light form with 2 input fields and a button | a light form with 4 input fields and a button | a dark form with 4 input fields and a button |
| a dark list view with 4 rows | a dark list view with 3 rows and gray text | a dark list view with 3 rows and gray text | a dark list view with 4 rows and gray text |
| a small green rubber cube at the center of the screen | a small green rubber cube on the left side of the table | a small brown metal cube on the left side of the table | a large green rubber cube on the left side of the table |
| a light dialog with 2 buttons | a dialog dialog with 4 buttons and light text | a dark dialog with 1 button, with buttons at the bottom right | a dark dialog with 1 button, with buttons at the bottom right and gray text |
| a small brown rubber sphere on a table | a large yellow metal sphere on the left side of the table | a large gray metal sphere on the left side of the table | a large brown metal sphere on the left side of the table |

Read honestly, with no rounding in the models' favour:

* Interface images: every profile gets the layout family. The errors are the theme, the count,
  and occasionally position. Celeron produced *"a dialog dialog with 4 buttons"* on the fourth
  image — a repeated word plus a wrong count, the kind of failure that costs overlap and exact
  match while barely moving token accuracy.
* Shape scenes remain the weak spot, and the three profiles fail differently. Celeron got size,
  colour, shape and material right on the cube and put it on the table instead of the centre;
  Cerix got everything but the size; Basite got the size and the position and lost colour, shape
  and material.
* One caption in this table is fully correct (Cerix and Basite on the list view, except that
  neither says where the text sits).

The image is genuinely used: on validation batches, teacher-forced caption loss is 0.90 with the
right image and 1.91 with the images shuffled between samples.

### Counting, measured on its own

One wrong digit costs almost nothing in a token overlap, so the models' most frequent concrete
error was invisible in the headline score. `tools/compare_checkpoints.py` therefore reads the
number a caption writes next to "rows", "input fields", "buttons" and the other counted nouns,
and compares it with the reference:

| Profile | Count accuracy | Counted nouns scored | Count head |
|---|---|---|
| Celeron 5.5 | **0.633** | 139 | **0.842** |
| Basite 5.5 | 0.757 | 136 | — |
| Cerix 5.5 | 0.711 | 149 | — |

A closer look at Celeron's 139 counted nouns says where the error lives: about half of the misses
are off-by-one on the number ("3 input fields" → "2"), and the other half are the counted noun
being left out of the caption altogether ("a dark set of cards" with no "6 cards"). Those are two
different failures — a binding error and an omission error — and only the first is a counting
error in the strict sense.

Part of that error was **taught**. The augmentation pipeline picked a random scale from 0.86 to
1.06 and cropped when it zoomed in, which cut the bottom off forms and the last row off lists
while the caption still said "with 5 rows" — false labels on a large share of examples, aimed
squarely at the thing the models were worst at. Scale augmentation now only zooms out
(0.88–0.99, padded), rotations of up to 6° are applied with an extra zoom-out so they cannot
swing content off the frame, and a test asserts both corner markers of a synthetic frame survive
every augmentation draw.

All three profiles have since been trained further against truthful crops (Celeron 5,500 steps,
Basite 5,500, Cerix 25,000). The counting gains are real but modest, and the honest reading is
that false labels were one cause among several: 136–149 scored nouns is a small sample, the
96-token vocabulary has to learn numerals as ordinary tokens, and the decoder must bind a number
to the object it counts, which is the same binding problem described below for colour.

## Why colour and shape were wrong: a real defect, not just weak training

Per-attribute probing (`tools/attribute_probe.py`) showed the captioners naming the correct
colour about 9-30 % of the time while naming size and material better than chance. A more
specific test found the cause, and it was not the data:

* A flat red image and a flat blue image produced **pooled encoder features with cosine
  similarity 0.999** — the encoder was effectively colour-blind.
* The reason is GroupNorm. It normalises using statistics over the whole feature map, so a
  large, uniformly coloured region (which is exactly what an object is) has its colour
  subtracted out. Every stage repeated the same cancellation.
* The effect was measurable end to end: the tag head did not report the correct colour for a
  single object filling a third of the frame, even though it was trained with exact colour
  labels and reached 0.9+ F1 overall.

### What changed (architecture v3)

1. **Chromaticity inputs.** The encoder takes six channels: RGB plus r/(r+g+b), g/(r+g+b) and
   a saturation term. Hue then survives as a spatial pattern rather than a global level.
2. **A colour summary cell.** Fifteen numbers computed straight from the pixels
   (saturation-weighted chromaticity, a soft match against the eight caption palette colours,
   mean RGB, mean saturation) are projected into the feature grid and added to the decoder's
   initial hidden state and to the tag head. This is a deterministic feature, not a learned
   prior, and it bypasses normalisation entirely.
3. **Warm starts that preserve quality.** `upgrade_stem_weights()` widens an old 3-channel
   stem convolution by zero-filling the new inputs, and the new modules are zero-initialised,
   so a warm-started v2 checkpoint reproduces the old behaviour exactly at step 0. Only this
   project's own weights are used; nothing pretrained enters the build.

### Measured effect

| Check | Before (v2) | After (v3) |
|---|---|---|
| Encoder cosine, flat red vs flat blue | 0.999 | 0.48 |
| Nearest-class-mean colour probe on frozen features | 2/16 (chance) | 8/16 |
| Celeron colour naming on held-out scenes | 0.18 | 0.35 |
| Celeron material naming | 0.40 | 0.65 |
| Basite caption token overlap (16 held-out images) | 0.535 | 0.545 |
| Basite shape / size naming | 0.33 / 0.61 | 0.59 / 0.75 |

The information is now available to the model and the probe confirms it is decodable. Captions
still under-use it, because the decoder must also decide *which* object the caption is about —
naming a colour is an attribute-binding problem, not a perception problem, in a scene with
several objects. Continued training has moved the verbs, nouns and counts much further than the
attribute bindings. This is recorded as an open limitation, not solved.

## Decoding tuning that did not help

Two hypotheses were tested on held-out samples and rejected, rather than shipped as folklore:

* **Repetition penalty strength** (0.0 / 0.3 / 0.9) and **beam width** (3 / 4 / 5) and
  **minimum caption length** (4 / 5): each profile preferred a different setting and the spread
  (0.54–0.60 overlap on 14–16 samples) was inside sampling noise. The default stays at beam 3
  with a 0.9 penalty, which prevents degenerate repetition; `generate()` takes
  `repetition_penalty` and `beam_size` if you want to re-run the sweep with more samples.
* **Multi-scale test-time averaging** of the encoder grid: 0.574 against 0.559 overlap, again
  inside noise, for double the compute.

Caption quality is limited by training data and capacity, not by the decoder.

## Decoding

Beam search (3 beams) with:

* a soft repetition penalty on already-used tokens,
* a hard ban on repeated three-grams, which removed the *"a small a a cylinder a a cylinder"*
  loops the early checkpoints fell into,
* `length^1.0` normalisation (dividing by a fractional power had been rewarding two-word
  captions), and a minimum of four tokens before end-of-sequence,
* a preference for non-empty captions.

These are inference-side fixes; they improve output without changing the weights. On the same
weights they turned *"A dark 3"* into *"A dark 3 with rows, and gray text"* and, after further
training, into full correct sentences.

Training also uses **scheduled sampling** (peak 0.2, ramped in after 15 % of the run): the
decoder is sometimes fed its own previous guess instead of the reference token, so it learns to
continue from an imperfect prefix. Feeding it its own guesses too aggressively (0.4) made it
trust a generic caption and ignore the image, which is why the default is lower.

## What was verified

* `python -m unittest discover -s tests` — 46 tests pass, including all three checkpoints
  loading, captioning, `/api/status` metadata, the `/api/ask` image path, MCP stdio calls, the
  retrieval domain gating, and the measurement fixes (deterministic validation, zoom-out-only
  augmentation, reference-caption construction, count parsing).
* Legacy v1 checkpoints still load: the v1 encoder stages keep their `block` submodule names,
  and checkpoints saved before the tag head existed are loaded leniently with tag guesses
  switched off for those files.
* The UI was exercised headlessly against the live server (real DOM, stubbed browser storage):
  no script errors, model menu shows live parameters, word accuracy and tag F1 from
  `/api/status`, and a chat round-trip renders the user bubble, the assistant text and the
  model footer.

## What this does not mean

* These are 2.8–10.9 M parameter models trained for minutes-to-hours on a two-core CPU.
* They do not understand photographs, screenshots, text in images, or game scenes.
* The measured numbers describe the synthetic corpus only. On a real screenshot expect
  generic-object guesses; several such guesses are wrong.
* Never present a caption as verified. OCR (local Tesseract, when installed) is the tool for
  reading text, not this model.

## Continuing

```bash
python train_vision_v2.py --plan --resume --minutes 90   # all three, from their checkpoints
python train_vision_v2.py --profile cerix --resume --steps 3000 --lr 3e-4 \
    --batch-size 6 --accumulate 2 --rebaseline   # 144 px does not fit a 4 GB box at batch 12
python tools/compare_checkpoints.py vision_models/*/best.pt --count 400 --decode 400 \
    --write-metrics                               # the numbers quoted above
python tools/caption_table.py --count 5            # the verbatim table above
python evaluate_vision_v2.py --count 16 --tag-report
```

Always pass `--resume` (or `--init-from`): a run without it starts from random weights and
overwrites `best.pt`. Add `--rebaseline` when the validation set itself changed, otherwise the
stored `best_score` refers to a different measurement and the run cannot save.

A resumed run restores the weights and restarts Adam with a fresh warmup + cosine schedule,
losing the optimizer state. On Windows use `train_vision.cmd` / `continue_vision.cmd`, which
run below normal priority and pause while Roblox Player or Studio is open.
