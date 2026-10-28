# Privacy

Stellar's promise is narrow and checkable: your prompts, files, images, project context,
and memories stay on your machine, and no model inference leaves it. This document lists
every place a network call can happen.

## Data that never leaves the machine

| Data | Handling |
|---|---|
| Chat messages and titles | Browser storage (IndexedDB) on your device |
| Projects and pinned items | Browser storage |
| Attachments | Browser storage; text prefixes are read locally for context |
| Images | Decoded and captioned in-process by the selected local checkpoint |
| Memories | Browser storage; only included in the local prompt |
| `model.pt`, `vision_models/*` | Loaded from disk; inference is local CPU work |
| OCR output | Local Tesseract process, output added to the local prompt |

## The only outbound calls

1. **Optional web search** (`search_web` in `knowledge.py`) — sends the typed question to
   Bing's public results page and parses titles/snippets. It runs only when you turn on the
   *Web search* switch in the composer menu, and only the query string is sent: no images,
   no attachments, no memory, no project context, no chat history, no code from an uploaded
   file.
2. **Optional live Roblox documentation search** (`search_live_creator_docs`) — sends the
   query to `create.roblox.com`. It is triggered from the Studio plugin, the MCP tools
   `search_live_docs` / `search_live_roblox_docs`, or a question that explicitly mentions a
   Roblox term while web search is on.
3. **Dataset download** (`prepare_vizwiz_subset.py`) — only when you run it yourself to
   restore training photos.
4. **Dependency installation** — `pip` during first launch or `run_app.cmd`.

There is no analytics, crash reporting, licence check, update ping, or model download.

## Local ports

| Port | Who listens | Reachable from |
|---|---|---|
| 8766 | Stellar UI (`web_ui.py`) | `127.0.0.1` only, unless `STELLAR_UI_HOST` is set |
| 8765 | Studio bridge (`bridge.py`) | `127.0.0.1` only; requires the shared token |

The bridge rejects requests whose `X-Bridge-Token` header does not match
`bridge_token` in `settings.json`, and it refuses the placeholder value.

## Deleting your data

Chats, projects, attachments, and memories live in the browser profile used for
`http://127.0.0.1:8766/`. Clearing site data for that origin removes them. The application
itself writes nothing outside its folder except temporary OCR files, which are deleted
immediately after use.

## User-uploaded photos in this project

The maintainer's private photo archive is not part of this repository or the release ZIP,
was not used for training, and is not redistributed. Any image you attach stays in your own
browser storage.
