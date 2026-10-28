# Stellar model card

Stellar 5.5.0 ships four independent sets of weights: one small text model and three
separate image-captioning profiles. Nothing here is pretrained, distilled, or served from
the cloud.

---

## 1. Text model — Stellar-Core-Tiny

### Identity and construction

- **Name:** Stellar-Core-Tiny (byte-level causal Transformer).
- **Initialization:** random; no pretrained weights, no distillation, no external model.
- **Architecture:** decoder-only causal Transformer; width 128, 4 attention heads, 4 blocks,
  512-byte context; UTF-8 byte vocabulary (256 bytes) plus EOS/PAD; tied output embeddings.
- **Parameters:** 891,904.
- **Objective:** next-byte prediction with AdamW.
- **Training:** 14,400 updates at batch 4, then a continuation of 14,400 updates at learning
  rate 1e-4 (weights resumed, optimizer state restarted). The checkpoint reports 28,800
  total updates and a 6,126,756-byte training stream.
- **Data:** 68 curated Roblox/Luau instruction-answer examples oversampled 60×, 312 selected
  Roblox Creator Hub Markdown pages, and original hand-written notes. The retrieved general
  notes added in 5.5.0 are part of the corpus for the **next** training run, not of this
  checkpoint.
- **Runtime:** PyTorch on CPU. It sets one thread on two-core machines and two threads
  otherwise; CUDA is used only if the machine already has it.

### Intended use

Local reference and drafting help: explaining Lua/Luau and general programming concepts,
suggesting structure, summarising bundled documentation, and answering from the offline
index. MCP exposes asking, error explanation, code review, planning, documentation search,
templates, and status. Studio integration sends only what the user pastes or explicitly
selects in the plugin.

### Limitations

- It is not a frontier assistant and should never be compared to one.
- There is no held-out validation set for the text model, so the training loss is not a
  generalisation or correctness metric. Falling loss can simply mean overfitting.
- The byte vocabulary and compact size limit code reasoning and long-context behaviour. It
  may emit malformed Luau, repeat itself, or invent APIs.
- On novel free-form requests it often fails a corpus-based coherence check; when it does,
  Stellar suppresses the draft and returns reference notes instead. That guard is a
  heuristic, not proof of correctness.
- Its corpus is Roblox/Luau-heavy. General coding and design questions are answered mostly
  from the bundled notes, not from learned world knowledge.

---

## 2. Vision profiles — Celeron 5.5, Basite 5.5, Cerix 5.5

### Construction

Each profile is an independent model with its own checkpoint, configuration, vocabulary,
and training log. No weights are shared between profiles and none is pretrained.

- **Architecture:** convolutional image encoder (4 stride-2 blocks), spatial attention over
  the encoded grid, GRU caption decoder, plus an auxiliary 62-label weak visual classifier.
- **Profiles:** Celeron (channels 16/24/32/48, embedding 64, hidden 96), Basite
  (32/48/64/96, 128, 192), Cerix (48/64/96/128, 192, 256). Cerix is the largest and receives
  the longest schedule.
- **Parameters:** Celeron 842,537 and Basite 1,961,609 including the auxiliary head; Cerix
  2,986,267 for the current first-pass checkpoint, which predates the auxiliary head.
- **Data:** a deterministic 5,000-photo subset of the VizWiz-Captions 1.0 training split
  (CC BY 4.0), seed 20261028: 4,250 train / 750 validation images and 21,862 filtered
  captions. Inputs are 128×128 (some checkpoints use smaller sizes), which discards fine UI
  detail.
- **Objective:** token-level cross-entropy for the caption decoder plus auxiliary label
  classification, scored together during validation.

### Intended use

A quick, entirely local "what might this be" signal for photos, and a privacy-preserving
alternative to uploading images. They are experimental components of Stellar, not a general
visual understanding system, and they are not a Roblox scene reader.

### Evaluation to date

| Test | Result |
|---|---|
| Held-out dog photo (earlier pass) | Celeron: *"A bottle"*, tags `table, label, bottle, hand`. Basite: no sentence, tags `table, person, package, bottle`. |
| Three local user-interface screenshots (private, not published) | Celeron and Basite produced captions such as *"A white piece of paper with a red and white label"* and tags like `table, box, package, counter`. Cerix produced no caption. |
| Synthetic colour-block images (test suite) | All three profiles load and return structured output; this proves the pipeline runs, not that it is accurate. |

No held-out metric in the logs should be read as accuracy. Captions are frequently wrong,
especially for text, interfaces, and any scene the training distribution does not cover.

### Limitations

- Rough captions and weak whole-image tag guesses; no object detection, no layout parsing,
  no OCR (Stellar uses local Tesseract separately if it happens to be installed).
- 128-pixel inputs and a small caption vocabulary lose detail and nuance.
- Cerix has not yet had its expanded-data continuation or auxiliary head, so it currently
  behaves inconsistently and can return an empty caption.
- Trained on everyday photography, not Roblox gameplay or application interfaces. Do not
  claim reliable scene, UI, or mechanics understanding.

---

## 3. Privacy and safety (all models)

Prompts, images, chat history, project context, and memories are processed locally. No cloud
AI endpoint is configured and no telemetry exists. Optional live searches send only the typed
query string to a public endpoint. The Studio bridge is loopback-only and token-gated.
Generated code is never executed or published automatically. Never put secrets in a prompt.

## 4. Reproducing and continuing training

- Text: `python train.py --steps 14400 --batch-size 4 --context 512 --qa-repeats 60`
  (add `--resume` to continue `model.pt`).
- Vision data: `python prepare_vizwiz_subset.py --count 5000 --workers 4`.
- Vision training: `python train_vision.py --resume --continue-epochs celeron=0,basite=5,cerix=24`.

No training is running at the time of this release; the checkpoints are the stored results of
completed or paused runs.
