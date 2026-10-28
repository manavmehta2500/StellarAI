# Architecture

Stellar is deliberately small: one Python package directory, two long-running entry points,
and a browser UI with no build step.

```
run_app.cmd ──► desktop_app.py ──► web_ui.py  (HTTP on 127.0.0.1:8766)
                                      │
                                      ├── ui/index.html      single-page UI, localStorage + IndexedDB
                                      ├── assistant.py       text model + retrieval answer path
                                      │      ├── model.py    byte-level causal Transformer
                                      │      ├── model.pt    trained checkpoint
                                      │      └── knowledge.py offline notes, FTS5 docs, live search
                                      ├── vision_inference.py ── vision_model.py ── vision_models/*/best.pt
                                      └── bridge.py          HTTP on 127.0.0.1:8765 for the Studio plugin

MCP client ──► mcp_server.py (stdio) ──► the same assistant / vision / knowledge modules
                                      └── bridge.py (starts the Studio bridge as well)
```

## Request flow for a chat turn

1. The UI posts `{question, context, profile, effort, web_search, images[]}` to `/api/ask`.
2. Images are passed to `vision_inference.caption_image_data(profile, data)`; the model and
   vocabulary are cached per profile after the first load. Optional Tesseract OCR runs on a
   temporary file if the binary exists.
3. `web_ui.py` appends caption/OCR notes to the context and, only if the user enabled web
   search, calls the query-only search. Attachments never reach a network call.
4. `assistant.ask()` either returns a near-duplicate curated answer, runs the local model,
   or falls back to retrieval. A corpus-based coherence check can suppress the generated
   draft entirely.
5. The response includes the answer plus an explicit experimental notice for any vision
   output.

## Threading and resources

- `ThreadingHTTPServer` with daemon threads; model calls are serialized by the GIL and the
  vision cache uses a lock.
- Torch threads are limited to one on two-core machines and two otherwise.
- Checkpoints are loaded lazily so the UI can show local search results even if a vision
  file is missing.

## Profiles

`celeron`, `basite`, and `cerix` map to independent vision checkpoints and to different
response-length budgets. `vision_inference.normalise_profile` accepts aliases (`celer`,
`Celeron 5.5`) and falls back to `basite` for unknown values. The text checkpoint is shared
by all three profiles; that limitation is documented in the README and model card.

## Failure behaviour

- Missing `model.pt`: retrieval-only answers with an explicit note.
- Missing vision checkpoint: the turn continues without a caption and says so.
- Bridge port already in use: the bridge logs it and the app keeps working.
- Model output that fails the coherence check: the draft is dropped and reference notes are
  shown instead of unreliable code.

## Non-goals

No cloud inference, no telemetry, no auto-execution of generated code, no automatic reading
of a Studio place, and no silently downloaded pretrained weights.
