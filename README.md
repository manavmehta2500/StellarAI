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
| **Vision models** | Three independent CNN + spatial-attention + GRU captioners (Celeron, Basite, Cerix 5.5) |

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

| Profile | Vision parameters | State of the checkpoint | Role |
|---|---|---|---|
| **Celeron 5.5** | 842,537 (includes the 62-label auxiliary head) | Expanded-data pass finished; 14 epochs / 12,092 updates; best combined validation score 3.85012 at epoch 11 | Smallest and fastest |
| **Basite 5.5** | 1,961,609 (includes the 62-label auxiliary head) | Initial run plus expanded pass; stopped at epoch 15 (phase epoch 3 of 8); best combined validation score 3.68363 | Default profile in the UI |
| **Cerix 5.5** | 2,986,267 before its pending auxiliary head | First scratch pass finished: 12 epochs / 5,592 updates; best caption validation loss 3.84553 at epoch 4. The expanded-data continuation and new head have **not** been trained | Largest; priority for the next run |

The names `Celeron 5.5`, `Basite 5.5`, and `Cerix 5.5` are fixed product names.

**No training process is running.** The checkpoints are the saved results of earlier runs.
Resuming needs the CC BY 4.0 VizWiz subset, which is not bundled (2.44 GB); see
[Training and rebuilding](#training-and-rebuilding).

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
- The vision profiles are real image-conditioned models with poor, unreliable output. In a
  local test on three user-interface screenshots (kept private), Celeron and Basite
  produced captions such as *"A white piece of paper with a red and white label"* and weak
  tags such as `table, box, package`; Cerix produced no caption at all. These are interface
  screenshots, so the failure is expected: the training data is everyday photography.
- Never treat any caption, tag, or generated snippet as verified. Review and test
  everything.

## Training and rebuilding

The repository ships the trained checkpoints; training is optional and low priority.

```bash
# text model, from random weights (or --resume to continue model.pt)
python train.py --steps 14400 --batch-size 4 --context 512 --qa-repeats 60

# vision profiles: fetch the licensed subset first (about 2.44 GB, byte-range download)
python prepare_vizwiz_subset.py --count 5000 --workers 4
python train_vision.py --resume --continue-epochs celeron=0,basite=5,cerix=24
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
├── vision_model.py          CNN + spatial attention + GRU captioner
├── train_vision.py          independent per-profile training with resume
├── vision_inference.py      local caption inference and profile status
├── evaluate_vision.py       held-out caption smoke test
├── prepare_vizwiz_subset.py reproducible dataset subset downloader
├── model.pt                 text checkpoint (28,800 updates)
├── vision_models/           celeron/, basite/, cerix/ — best.pt, last.pt, logs, vocab.json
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
