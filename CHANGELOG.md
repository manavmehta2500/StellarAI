# Changelog

All notable changes to Stellar are recorded here. The project follows
`MAJOR.MINOR.PATCH`; the model names keep their own `5.5` generation suffix.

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
