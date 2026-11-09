# Stellar

**A privacy-first local assistant for coding, design, and understanding.**

Stellar runs on your own machine. Chats, projects, attachments, and images stay on disk.
There is no cloud inference, no subscription, no API key, and no pretrained model weight
anywhere in this repository — the text checkpoint and all three image profiles were trained
from random initialization on a small local corpus. Roblox Studio can be connected over
MCP as an optional integration; Stellar is not a Roblox-only assistant.

> **Read this before judging quality.** Stellar is an experimental, tiny-model project.
> The text model is 891,904 parameters. The three vision profiles are small experimental
> captioners that produce unreliable captions, and currently fail on interface
> screenshots. The dependable part of the product is local retrieval over bundled
> documentation, curated answers, templates, and the MCP/bridge plumbing. See
> [Capability and honesty](#capability-and-honesty).

---

## Contents

- [What it is](#what-it-is)
- [Quick start](#quick-start)
- [The three profiles](#the-three-profiles)
- [Features](#features)
- [MCP tools](#mcp-tools)
- [Optional: Roblox Studio](#optional-roblox-studio)
- [Privacy model](#privacy-model)
- [Capability and honesty](#capability-and-honesty)
- [Training and rebuilding](#training-and-rebuilding)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Data and attribution](#data-and-attribution)
- [Releases](#releases)

---

## What it is

| | |
|---|---|
| **Product** | Stellar 5.5.0 — local assistant UI, MCP server, optional Studio bridge |
| **Purpose** | Help with coding, design, and understanding |
| **Inference** | Local CPU (CUDA used only if you already have it); no network calls |
| **Weights** | Scratch-trained from random initialization; no pretrained backbone |
| **OS target** | Windows 10/11 (the UI and MCP server also run on Linux/macOS) |
| **Dependencies** | Python 3.10+, `torch` (CPU build), `numpy`, `pillow`; `mcp` for the MCP server |
| **Text model** | 891,904-parameter byte-level Transformer, 512-byte context, 28,800 trained updates |
| **Vision models** | Three independent encoder + multi-head-attention + GRU captioners, v2 (Celeron, Basite, Cerix 5.5) — 2.8 M / 5.4 M / 10.9 M parameters (Celeron now 2.81 M, v4 with count head) |

Everything runs in two processes at most: a loopback HTTP server for the browser UI, and an
MCP stdio server when a host such as an MCP client launches it.

## Quick start

### Windows

1. Install Python 3.10+ with the Windows Python launcher (`py`).
2. Extract the release ZIP anywhere you can write to.
3. Double-click **`run_app.cmd`**. On the first launch it installs the CPU-only PyTorch
   runtime, then opens the Stellar UI at `http://127.0.0.1:8766/`.

`run_app.cmd` needs no configuration. If a dependency install fails, run it again with a
working internet connection, or install manually:

```bat
py -3 -m pip install torch --index-url https://download.pytorch.org/whl/cpu
py -3 -m pip install -r requirements.txt
py -3 desktop_app.py
```

### Linux / macOS

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install torch numpy pillow "mcp>=1.9,<2"
python web_ui.py
```

Set `STELLAR_NO_OPEN=1` to stop the browser from launching automatically,
`STELLAR_UI_PORT` to change the port (default `8766`), and `STELLAR_BRIDGE_PORT` for the
Studio bridge (default `8765`). The server binds `127.0.0.1` unless you explicitly set
`STELLAR_UI_HOST`.

## The three profiles

All three are separate checkpoints with separate configuration and separate training logs.
They share the same text checkpoint for reasoning; the image work is genuinely independent.

| Profile | v2 parameters | Input | Role |
|---|---|---|---|
| **Celeron 5.5** | 2.79 M | 112 px | Smallest and fastest; runs on a weak laptop |
| **Basite 5.5** | 5.39 M | 128 px | Default profile in the UI |
| **Cerix 5.5** | 10.85 M | 144 px | Largest; always gets the longest schedule |

Each profile is a separate encoder + multi-head attention + 2-layer GRU captioner with an
auxiliary multi-label head, its own vocabulary, its own checkpoint, and its own training log.

The older, smaller v1 checkpoints are preserved untouched in `vision_models/v1/<profile>/`
together with their logs, and `vision_inference.py` loads either generation by reading the
`arch` field. Model names never change between generations.

The names `Celeron 5.5`, `Basite 5.5`, and `Cerix 5.5` are fixed product names.

See [`TRAINING_V2.md`](TRAINING_V2.md) for the corpus, schedules, metrics, and exactly how far
these models can be trusted. Current measured results are in
[`VISION_TRAINING_REPORT.md`](VISION_TRAINING_REPORT.md).

## Features

- **Local chat with projects** — persistent chats, project folders, pinned projects,
  search and sort over local history, per-chat download of old attachments.
- **Attachments** — text/code is read locally for context; images are routed to the selected
  vision checkpoint; binaries remain downloadable. Optional local Tesseract OCR when the
  `tesseract` binary happens to be installed.
- **Memory** — explicit, user-controlled notes (`Remember that …` / `Forget …`), stored
  locally and toggleable.
- **Retrieval** — offline lexical search across original notes on general coding, design,
  and understanding plus 312 Roblox Creator Hub Markdown pages and an FTS5 index.
- **Optional web search** — sends only the typed query, never attachments, memory, project
  context, or code.
- **MCP server** — 17 tools over stdio, including general assistant tools and the
  Roblox-named vision tools kept for existing clients.
- **Studio bridge + plugin** — loopback HTTP bridge and a Studio dock panel for the optional
  Roblox workflow.
- **Windows build** — `build_windows.bat` produces `Stellar.exe` and `StellarMCP.exe`.
- **Local vision training** — `train_vision_v2.py` (or `train_vision.cmd`) trains any profile
  from random weights on procedurally rendered scenes and interface mockups, with resume,
  EMA, beam-search decoding and held-out evaluation. Interrupting it never loses progress.

## MCP tools

`mcp_server.py` exposes the following tools. The display name shown by MCP hosts is
**Stellar**.

| Tool | Purpose |
|---|---|
| `ask_stellar` | Ask the local assistant (text model + offline retrieval) |
| `caption_image` | Caption a local image with Celeron, Basite, or Cerix 5.5 |
| `inspect_image` | Caption an image, then answer a question about it |
| `stellar_status` | Report the text checkpoint and the three vision profiles |
| `search_reference` | Search the bundled offline documentation index |
| `search_live_docs` | Search Roblox Creator Hub (query text only) |
| `get_code_template` | Local starter templates |
| `ask_roblox_ai`, `explain_roblox_error`, `review_luau_script`, `plan_roblox_system` | Roblox/Luau helpers on the same local engine |
| `caption_roblox_screenshot`, `inspect_roblox_screenshot` | The original image tools; identical engine, Roblox-oriented wording |
| `search_roblox_docs`, `search_live_roblox_docs`, `get_luau_template`, `local_model_status` | Original aliases kept for existing clients |

Vision tools accept **base64, a `data:` URL, or an explicit local `image_path`**. Local paths
are decoded, resized to at most 1100 px, and captioned in-process. Nothing is uploaded.

Register it with an MCP client using `mcp_config_example.json`:

```json
{
  "mcpServers": {
    "stellar": {
      "command": "C:\\Users\\YOURNAME\\path\\StellarMCP.exe",
      "args": []
    }
  }
}
```

## Optional: Roblox Studio

Roblox Studio is one integration, not the product's identity.

1. Set `bridge_token` in `settings.json` to a long private value.
2. Set the same value as `BRIDGE_TOKEN` in `RobloxStudioPlugin.lua`.
3. Save that file as a local Studio plugin and enable Studio HTTP requests if prompted.
4. Run `run_app.cmd` (or `Stellar.exe`); the bridge listens on `127.0.0.1:8765`.

The plugin only sends what you explicitly type or select, and never touches your place
automatically.

## Privacy model

| Data | Where it goes |
|---|---|
| Prompts, chat history, project names, memories | Local browser storage (IndexedDB) on your machine |
| Attachments and images | Kept local; images processed by the local vision checkpoint |
| Retrieval and model inference | Local process, no network |
| Optional web search | Only the typed question string, and only when you enable it |
| Roblox Creator Hub live search | Only the search query string |
| Telemetry | None. Stellar phones home to nothing |

There is no account, no key, no usage metering, and no remote logging. See
[`docs/PRIVACY.md`](docs/PRIVACY.md) for the exact call sites.

## Capability and honesty

- The text model is **891,904 parameters** trained on ~6.1M bytes of curated Roblox/Luau
  Q&A plus documentation. It is not a foundation model and does not generalise like one.
- For general coding and design questions, the useful output usually comes from the
  bundled reference notes. When a neural draft looks unreliable, Stellar says so and shows
  retrieval results instead of presenting invented code as working code.
- The vision profiles are real image-conditioned models trained from random weights on a
  **procedural** corpus (shape scenes and generated interface mockups), not on photographs.
  Measured on 400 held-out images from that corpus, teacher-forced token accuracy is 90 % (Celeron, v4), 89 % (Basite) and 89 % (Cerix), with tag F1 0.92 / 0.93 / 0.94 and exact whole-caption match 0.13 / 0.13 / 0.11. Celeron v4 adds a 6-noun count head (0.842 head accuracy, caption count accuracy 0.633 vs 0.532 before). Interface images come out right in structure — *"A dark list view with
  4 rows and gray text"* — and wrong in one detail: the theme, or the number of rows, fields or
  buttons. Shape scenes are weaker still: fluent sentences, often the wrong object or attribute.
  Basite is the most reliable captioner end to end and counts rows and fields far better than the
  other two; Celeron has the lowest loss but the most generic captions; Cerix has the best tags and
  the most capacity left. The v1 checkpoints, which were trained on everyday photos, produced
  captions such as *"A white piece of paper with a red and white label"* for an interface
  screenshot. Both generations are unreliable on real screenshots; do not treat a caption as fact.
  Numbers, method and the limits of the measurement are in `VISION_TRAINING_REPORT.md`.
- Never treat any caption, tag, or generated snippet as verified. Review and test
  everything.

## Training and rebuilding

The repository ships the trained checkpoints; training is optional and low priority.

```bash
# text model, from random weights (or --resume to continue model.pt)
python train.py --steps 14400 --batch-size 4 --context 512 --qa-repeats 60

# vision profiles: fetch the licensed subset first (about 2.44 GB, byte-range download)
python prepare_vizwiz_subset.py --count 5000 --workers 4
python train_vision_v2.py --plan --resume          # v2, procedural corpus, no downloads
python train_vision_v2.py --profile cerix --resume --steps 6000
python evaluate_vision_v2.py --count 12            # held-out report
# or, with the licensed photos restored:
python train_vision_v2.py --profile cerix --data vizwiz --resume
```

On Windows use `train_model.cmd`, `train_vision.cmd`, and `continue_vision.cmd`. Vision
training runs below normal priority and pauses while Roblox Player or Studio is running, so
it does not compete with gaming. Training is CPU-first and assumes no GPU.

The raw `vision_data/` directory is deliberately excluded from the repository and from the
release ZIP. Restore it only when you intend to train; see
[`VISION_DATA_RESTORE.md`](VISION_DATA_RESTORE.md).

## Project layout

```
.
├── web_ui.py                loopback UI server and /api endpoints
├── desktop_app.py           entry point used by run_app.cmd and the Windows build
├── ui/index.html            the Stellar single-page UI
├── assistant.py             local text model + retrieval answer path
├── model.py, train.py       byte-level Transformer and its training loop
├── knowledge.py             offline retrieval, live doc search, templates
├── bridge.py                loopback HTTP bridge for the Studio plugin
├── RobloxStudioPlugin.lua   optional Studio dock panel
├── mcp_server.py            MCP server (Stellar)
├── vision_model.py          v2 encoder + multi-head attention + GRU captioner (v1 kept too)
├── synth_data.py            procedural scenes and interface mockups with exact labels
├── train_vision_v2.py       long-run per-profile trainer: EMA, cosine LR, resume, beam eval
├── vision_inference.py      local caption inference, checkpoint metadata, profile status
├── evaluate_vision_v2.py    held-out evaluation, or your own image folder
├── train_vision.py          original v1 trainer (kept for the archived checkpoints)
├── evaluate_vision.py       original held-out photo smoke test
├── prepare_vizwiz_subset.py reproducible dataset subset downloader
├── model.pt                 text checkpoint (28,800 updates)
├── vision_models/           celeron/, basite/, cerix/ — v2 best.pt, last.pt, training_v2_log.jsonl
│                            v1/ — the preserved original checkpoints and logs
├── data/                    notes, curated Q&A, Creator Hub pages, FTS5 index
├── tests/                   UI, retrieval, vision, API, and MCP wire tests
├── tools/make_release_zip.py release packaging script
├── docs/                    architecture, privacy, releasing, status
└── *.cmd, *.bat             Windows launchers and build script
```

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers: HTML balance and branding, JavaScript syntax (when Node is present), no
`Stella` left in user-visible strings, retrieval routing to the right note set, checkpoint
independence and local captioning for all three profiles, a live `/api/status` + `/api/ask`
+ `/api/search` smoke test against a real server subprocess, and wire-level MCP discovery
plus tool calls over stdio with both an `image_path` and a base64 data URL.

Tests that need `torch` skip themselves when it is absent.

## Data and attribution

- VizWiz-Captions 1.0 (CC BY 4.0) — training photos for the vision profiles. Attribution and
  redistribution notes: [`DATA_LICENSES.md`](DATA_LICENSES.md).
- Roblox Creator Hub documentation — bundled Markdown pages used for retrieval and the
  training stream.
- Original notes in `data/general_notes.md` and `data/roblox_notes.md` — written for this
  project.

No user-uploaded photo is included in this repository or in the release archive, and none
was used for training.

Code licensing for this repository has not been finalised; the dataset terms above apply
regardless. Ask the maintainer before redistributing bundled documentation or models.

## Releases

Each release is cut from a tagged commit with the checks in
[`docs/RELEASING.md`](docs/RELEASING.md) and attaches a ZIP containing the source,
documentation, and all three independent checkpoints — never the raw training photos.
See [`CHANGELOG.md`](CHANGELOG.md) for what changed.
