# Vision training report — Stellar 5.5.0

Status as of this release: **no training process is running.** The three checkpoints are the
saved results of earlier runs. This report records what exists, what was verified in this
release, and what is still missing.

## Model construction

Three separately initialized vision captioners: convolutional image encoder, spatial
attention, GRU caption decoder, and — for Celeron and Basite — an auxiliary 62-label weak
visual classifier. Cerix's current checkpoint predates that head. No pretrained image or
language weights, cloud inference, or paid service is involved.

| Profile | Parameters | Checkpoint state | Best recorded validation |
|---|---|---|---|
| Celeron 5.5 | 842,537 with 62-label head | Expanded-data pass complete. Log ends at epoch 14 / 12,092 updates. | Combined score 3.85012 at epoch 11 |
| Basite 5.5 | 1,961,609 with 62-label head | Initial run plus expanded pass; stopped at epoch 15 overall (phase epoch 3 of 8). | Combined score 3.68363 at epoch 15 |
| Cerix 5.5 | 2,986,267 before the new head | First scratch pass complete: 12 epochs / 5,592 updates. Expanded-data continuation and auxiliary head **not** trained. | Caption validation loss 3.84553 at epoch 4 |

Each profile keeps its own `best.pt`, `last.pt`, and `training_log.jsonl` under
`vision_models/<profile>/`; `vision_models/vocab.json` holds the shared token vocabulary
built from the training captions. The three `best.pt` files are distinct in size and
content (verified by the test suite), so the profiles are genuinely independent.

## Data

The source is the official VizWiz-Captions 1.0 training split, licensed CC BY 4.0. A
5,000-photo sample (seed `20261028`) was used: 4,250 train, 750 validation, 21,862
non-rejected captions, about 2.44 GB, fetched with HTTPS byte-range requests rather than
downloading the full 11.3 GB archive. Attribution is in `DATA_LICENSES.md`.

The images are **everyday real-world photos, not Roblox gameplay and not application
screenshots**. No user-uploaded image was used for training or published.

The raw `vision_data/` directory is not in this repository or in the release ZIP. Restoring
it (`python prepare_vizwiz_subset.py --count 5000 --workers 4`) is required before any
further training. In the environment where 5.5.0 was assembled the download host was not
reachable, so **no additional training was performed** and the schedule below remains the
next step rather than something that happened.

## What was verified in this release

Ran locally on CPU with torch 2.15:

1. `python -m unittest discover -s tests -v` — 24 tests pass, including:
   - all three `best.pt` files load;
   - each profile captions a synthetic image and returns structured output;
   - the three checkpoints are distinct;
   - the UI server exposes `/api/status` with three independent models, serves `/api/ask`
     with and without an attached image (vision path taken, no web search), and answers
     `/api/search`;
   - MCP discovery lists 17 tools and calls succeed over stdio for `ask_stellar`,
     `stellar_status`, `caption_image` (local `image_path`) and
     `caption_roblox_screenshot` (base64 data URL).
2. Manual caption check on three **private** user-interface screenshots, kept on the
   local machine and not published:

| Image | Celeron 5.5 | Basite 5.5 | Cerix 5.5 |
|---|---|---|---|
| UI screenshot 1 | no sentence; tags `table, box, package, counter` | no sentence; tags `table, bottle, container, counter` | no caption, no tags |
| UI screenshot 2 | no sentence; tags `table, bottle, package, food` | *"A white piece of paper with a red and white label."*; tags `table, paper, wall, package` | no caption, no tags |
| UI screenshot 3 | *"A white and white striped shirt with a white on it."*; tags `table, counter, package, box` | *"A white and white color paper with a red and white label."*; tags `paper, wall, table, floor` | no caption, no tags |

This confirms the models run, and confirms they do **not** understand interface screenshots.
They see generic objects from their training distribution and describe them confidently
and wrongly. Do not claim reliable visual understanding.

3. Earlier held-out check (from the previous pass, unchanged): a dog photo was captioned
   *"A bottle"* by Celeron with tags `table, label, bottle, hand`; Basite produced no
   sentence and guessed `table, person, package, bottle`.

`evaluate_vision.py --count 12` still requires `vision_data/`; it cannot run until the
subset is restored. When it does run, it writes `VISION_SMOKE_TEST.json`, which is a
generated artifact and is not committed.

## Next training run

After restoring the data and checking free disk space, RAM, and CPU:

```bash
python train_vision.py --resume --continue-epochs celeron=0,basite=5,cerix=24
```

The trainer skips a zero-epoch profile. Cerix should receive the most budget because it has
the largest architecture and the least completed work. Watch the combined validation score,
keep the best checkpoint, and let early stopping (eight stale epochs) end the run instead of
overfitting. On Windows the launcher runs below normal priority and pauses while Roblox
Player or Studio is detected; training assumes no GPU and stays low priority.

Nothing in this repository should be described as understanding images, understanding game
scenes, or being comparable to a frontier multimodal model.
