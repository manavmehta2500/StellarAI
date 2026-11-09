# Changelog

All notable changes to Stellar are recorded here. The project follows
`MAJOR.MINOR.PATCH`; the model names keep their own `5.5` generation suffix.

## Unreleased — vision architecture v2

Everything user-visible still calls itself Stellar 5.5.0; the version is not bumped here.

### Vision models

- All three profiles moved to a bigger scratch-trained architecture: SE-ResNet encoder, token
  grid, multi-head attention with coverage, two GRU layers, beam decoding, and an auxiliary
  multi-label head over 58 visual and interface tags. Celeron 2.79 M (112 px), Basite 5.38 M
  (128 px), Cerix 10.85 M (144 px). Still random initialization, CPU, offline.
- New procedural corpus (`synth_data.py`): shape scenes and twelve interface layout families
  with generated captions and exact tag vectors, plus a frozen 96-token vocabulary shared by
  every run.
- New step trainer (`train_vision_v2.py`) with warmup + cosine, EMA validation, atomic fp16
  checkpoints and scheduled sampling; `evaluate_vision_v2.py` reports held-out loss, token
  accuracy, tag precision/recall/F1 and readable samples.
- Decoding fixes: no repeated three-grams, soft repetition penalty, length-neutral ranking,
  minimum caption length. Captions went from *"A dark 3"* to full sentences.
- Measured on held-out images: Basite reached 0.706 validation caption loss, 84 % token
  accuracy and 0.87 tag F1; Celeron 2.05 / 74 % / 0.81. Numbers, samples and limits are in
  `VISION_TRAINING_REPORT.md`; `TRAINING_V2.md` documents the pipeline.

### Vision architecture v3 — colour

- Found and fixed a real defect: GroupNorm was cancelling object colour, so a flat red image
  and a flat blue image gave encoder features with cosine similarity 0.999 and both the
  captioner and the tag head were at chance on colour. The encoder now also receives
  chromaticity channels and a deterministic 15-number colour summary, injected into the feature
  grid, the decoder's initial state and the tag head.
- Warm-start helpers widen old 3-channel stems by zero-filling and zero-initialise the new
  modules, so an existing checkpoint keeps its exact behaviour until training changes it.
- `tools/attribute_probe.py` reports per-attribute accuracy (colour, shape, size, material) so
  regressions in a specific attribute are visible instead of hidden inside one overlap score.
- Trainer fixes found along the way: `best.pt` written by an older module set could block every
  later save forever; `--lr` and `--only-new` were added for warm starts; the resume/init control
  flow had been nested inside a try/except and could start from random weights while printing
  that it was resuming.

### Measurement fixes — the numbers that judge training

- Validation now scores the **same** held-out images every time. The held-out generator used to
  advance on each validation, so two checkpoints were compared on different pictures and
  `best.pt` was partly decided by luck; the stream is rewound before each validation and the
  validation batch size is fixed, so the set stays identical even when the training batch is
  shrunk for memory (120 images by default, about 1 % of run time).
- `exact_match` could never be non-zero: the generated caption stops before `<eos>` but the
  reference was rebuilt including `<eos>`, so every validation printed 0.00 for it. Fixed.
- `--rebaseline` re-measures the warm-started checkpoint on a changed yardstick, so a run cannot
  spend hours training without ever being able to save.
- New `tools/compare_checkpoints.py` scores any set of checkpoints on one large fixed held-out
  set (teacher-forced metrics plus greedy exact match and overlap) and can write the measured
  numbers back into a checkpoint, so `/api/status` and the model picker show the honest
  measurement instead of a training-side figure.
- The corrections change the reported numbers without changing a single weight: the 12-image
  validation had Celeron at 0.181 caption loss, the paired 120-image set has the same weights at
  0.366. Current paired results — Celeron 0.366 loss / 0.863 accuracy / 0.888 tag F1 / 0.641
  overlap, Basite 0.389 / 0.853 / 0.909 / 0.709, Cerix 0.479 / 0.814 / 0.879 / 0.688 — are the
  ones to quote, and the older smaller-sample figures are no longer used.

### Retrieval

- Asking a general question ("how do I center a div in CSS") returned Roblox Creator Hub pages,
  because every local document was searched as one pile and the Roblox docs were the biggest
  part of it. Queries are now classified and the Roblox corpus is only offered for Roblox
  questions (or when nothing else matched and the domain is unknown). `data/general_notes.md`
  gained the CSS layout section the query actually needed. Four regression tests cover both
  directions.

### Fixes

- Archived v1 checkpoints load again: the legacy encoder needs its original `block` submodule
  names, and checkpoints saved before the tag head existed are loaded leniently.
- `/api/status` reports real checkpoint metadata (architecture, steps, parameters, input size,
  accuracy, tag F1) and refreshes when a checkpoint is rewritten.
- The model picker shows those numbers, keys profiles by their real ids, and no longer claims
  a checkpoint is missing when it is installed.
- The image notice names the data the checkpoint actually trained on and distinguishes
  "nothing confident to say" from "not installed".
- `train_vision_v2.py --resume` falls back to `best.pt`, so a fresh checkout continues from
  committed weights instead of starting over.
- MCP explains the `mcp>=2` incompatibility in plain language instead of failing with a bare
  `ModuleNotFoundError`.

### Tooling and tests

- 41 tests, including 10 vision-v2 tests and 4 retrieval-domain regression tests; `tools/ui_sweep.mjs`
  drives every sidebar, header and composer control in a headless DOM and fails on any error; `tools/ui_smoke.mjs` checks the real page in a
  headless DOM against a live server (greeting, chips, pill, footer, model menu, chat round
  trip) with exit code 0 on success.
- `tools/train_queue.sh` trains rounds in the background and commits each finished profile;
  Windows keeps `train_vision.cmd` and `continue_vision.cmd`.

## 5.5.0 — 2026-10-28

First GitHub release of Stellar. This release renames the product from Stella to Stellar and
reframes it as a general local assistant.

### Renamed and rebranded

- Product, browser title, sidebar brand, footer, message headers, memory toasts, and the
  welcome area now say **Stellar** throughout the UI.
- MCP server display name is **Stellar**; the package name is **Stellar** and the MCP binary
  is **StellarMCP** (`build_windows.bat`, `mcp_config_example.json`, launcher window titles).
- README, model card, training reports, data licences, and scripts updated to the new name.
- Model names **Celeron 5.5**, **Basite 5.5**, and **Cerix 5.5** are unchanged, as are the
  browser storage keys (`stella_*`) so existing local chats, projects, and memories survive
  the rename.

### Scope

- Stellar is documented and presented as a local assistant for **coding, design, and
  understanding**. Roblox Studio via MCP/plugin is now an optional integration rather than
  the product's identity.
- New `data/general_notes.md` adds offline reference material on debugging, reading code,
  Python and JavaScript pitfalls, git, testing, performance, security, API design,
  typography, spacing, colour and contrast, components, accessibility, documentation,
  explaining systems, and learning a new tool.
- Retrieval now ranks sections by how many distinct query terms they cover before term
  frequency, so general notes no longer displace domain-specific Roblox material (and vice
  versa).
- MCP exposes general tools first: `ask_stellar`, `caption_image`, `inspect_image`,
  `stellar_status`, `search_reference`, `search_live_docs`, `get_code_template`. All
  previous Roblox-named tools remain, with the same behaviour, for existing clients.

### UI

- Welcome tagline states the product's purpose and that everything runs locally.
- Five starter chips (code review, explain an error, design help, understand a topic,
  Roblox Studio) fill the composer with a prompt skeleton.
- `/api/status` now reports `product`, `version`, and a `vision_models` array listing
  Celeron 5.5, Basite 5.5, and Cerix 5.5 individually.
- Configurable `STELLAR_UI_PORT`, `STELLAR_BRIDGE_PORT`, `STELLAR_UI_HOST`, and
  `STELLAR_NO_OPEN`; the old `ROBLOX_OWN_NO_OPEN` variable still works.

### Fixes

- Vision profile names are normalised in one place; an unknown profile now reports the
  checkpoint that actually produced the caption instead of echoing the caller's string.
- Training corpus labels general notes as `Local reference` instead of `Roblox reference`.

### Verification

- 24 automated tests: UI balance/branding/JS syntax, retrieval routing, three independent
  checkpoints and local captioning, a live `/api/status` + `/api/ask` + `/api/search` smoke
  test, and wire-level MCP discovery plus tool calls over stdio with both `image_path` and
  base64 data-URL inputs.
- Vision quality re-checked on the maintainer's private UI screenshots, kept local: Celeron
  and Basite produce wrong but fluent captions, Cerix returns no caption. These results are
  recorded honestly in `VISION_TRAINING_REPORT.md`.
- No training was run for this release; the dataset host was unreachable and the checkpoints
  are unchanged. Cerix's expanded-data continuation is still the priority next run.

## Earlier history

Before 5.5.0 the project was an internal, Roblox-focused prototype with no public releases.
Its checkpoints (28,800 text updates; Celeron 12,092 / Basite epoch 15 / Cerix 5,592 vision
updates) are carried forward unchanged.
