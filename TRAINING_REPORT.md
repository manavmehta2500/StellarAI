# Text model training report

## Model and data

- The model started from **randomly initialized weights**. No pretrained checkpoint, foundation model, distillation, Ollama, or external inference service was used.
- Architecture: 891,904 parameters; 4-layer causal byte-level Transformer, width 128, 4 attention heads, context 512.
- Training stream: 6,126,756 byte tokens, made from 68 curated Roblox/Luau Q&A examples repeated 60 times, 312 selected Roblox Creator Hub Markdown pages, and hand-written notes.
- The general reference notes added in 5.5.0 (`data/general_notes.md`) are **not** part of this checkpoint; they improve retrieval immediately and would enter the stream only on the next training run.
- Hardware for these runs: CPU, 2 training threads; batch size 4. PyTorch AdamW optimizer.

## Completed training

1. **Initial from-scratch run:** 14,400 optimizer updates. Last reported 100-step training loss: 1.056.
2. **Continuation:** resumed from that checkpoint for 14,400 additional updates at learning rate 0.0001. The optimizer state was restarted for the continuation; weights were resumed. Last reported 100-step training loss: 0.858.
3. **Final checkpoint:** `model.pt`, `trained_steps = 28800`, `last_session_steps = 14400`, about 3.5 MB. It contains 891,904 model parameters.

The losses are sampled from the training stream, not from held-out data. **There is no held-out validation set**, so the losses do not establish generalization, correctness, or improved code quality. Continued training on this small repeated corpus can overfit.

## Smoke tests after continuation

- `verify_model.py` loaded the final 28,800-step checkpoint successfully on CPU and confirmed the architecture and corpus metadata.
- Offline retrieval returned relevant official Creator Hub references for RemoteEvents and server validation.
- A near-example question about safely validating a RemoteEvent returned the curated answer and relevant local notes.
- A novel free-form PathfindingService code request still triggered the low-confidence draft guard; the assistant showed reference notes instead of presenting unreliable generated code as a working solution.

This is a real, from-scratch trained tiny experimental model—not a frontier coding assistant. Its dependable functions are local documentation retrieval, curated answers, templates, MCP tools, and the Studio bridge. The Studio bridge HTTP endpoints were tested earlier, but the plugin has not been exercised inside Roblox Studio. Training loss is not a correctness metric.

## Reproduce or continue

- Recreate the initial run from random weights: `py -3 train.py --steps 14400 --batch-size 4 --context 512 --qa-repeats 60 --out model.pt`
- Continue a checkpoint: `continue_training.cmd` (or the desktop app's Continue action) resumes weights for 14,400 more updates at a lower learning rate. Back up `model.pt` before retraining if you want to keep the delivered checkpoint.

## Status in 5.5.0

No text training was run for this release. The shipped `model.pt` is the same 28,800-update
checkpoint described above, verified to load in this environment (`verify_model.py`). The
Stellar rename did not change the weights. General coding and design questions are answered
from the bundled notes through retrieval, and the low-confidence guard still suppresses
unreliable free-form generations.
