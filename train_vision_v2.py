"""Long-run trainer for the Stellar vision profiles (architecture v2).

Two data sources:

``--data synth`` (default)
    Procedurally rendered scenes and interface mockups from ``synth_data.py``. Unlimited,
    offline, no third-party data. Validation uses a fixed held-out seed range that training
    never sees, so the reported numbers are a real held-out measurement.

``--data vizwiz``
    The licensed CC BY 4.0 VizWiz subset restored by ``prepare_vizwiz_subset.py``, for
    training on real photographs when the machine can reach the dataset host.

Design points that matter on a weak CPU laptop:

* steps, not epochs, with a cosine schedule and warmup;
* an exponential moving average of the weights, which is what gets validated and shipped;
* gradient accumulation so a large effective batch fits in a few hundred MB of RAM;
* checkpointing that can be interrupted at any moment (atomic writes, ``last.pt`` every
  save interval) and resumed with ``--resume``;
* Windows: below-normal priority is applied by the ``.cmd`` launcher, and training pauses
  while Roblox Player or Studio is running;
* ``--minutes`` or ``--steps`` budgets, so a run can be told to "keep going for a while".

Examples
--------
Train Cerix hard for two hours, resuming its own checkpoint::

    python train_vision_v2.py --profile cerix --resume --minutes 120

Run the balanced release schedule for all three profiles::

    python train_vision_v2.py --plan --resume
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageFile

from synth_data import TAG_VOCAB, render_sample, sample_captions
from vision_model import (
    BOS, COUNT_CLASSES, COUNT_NOUNS, EOS, PAD, TIERS, build_vocab, counts_from_caption,
    encode_caption, load_weights, make_model, parameter_count, upgrade_stem_weights,
)

# v3: the encoder receives chromaticity channels as well as RGB, so colour survives the
# GroupNorm that used to erase it (see vision_model.chromaticity).
INPUT_CHANNELS = 6
NEW_MODULE_PARTS = ('colour_proj', 'colour_hidden', 'colour_labels', 'count_hidden', 'count_head')

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'vision_models'
VISION_DATA = ROOT / 'vision_data' / 'vizwiz'
ImageFile.LOAD_TRUNCATED_IMAGES = True

PROFILE_ORDER = ('celeron', 'basite', 'cerix')
DEFAULT_STEPS = {'celeron': 3000, 'basite': 5000, 'cerix': 12000}
MAX_CAPTION_TOKENS = 44
# Validation always uses the same batch size, whatever the training batch had to be
# shrunk to for memory: a fixed held-out set is what makes two checkpoints comparable.
VAL_BATCH_SIZE = 8


# --------------------------------------------------------------------------------------
# Utilities
# --------------------------------------------------------------------------------------

def log_event(fh, **payload):
    payload.setdefault('time', time.strftime('%Y-%m-%dT%H:%M:%S'))
    fh.write(json.dumps(payload, ensure_ascii=False) + '\n')
    fh.flush()


def wait_if_roblox_active(log=print):
    """Yield training while Roblox Player or Studio is running (Windows only)."""
    if os.name != 'nt':
        return
    targets = ('robloxplayerbeta.exe', 'robloxstudio.exe', 'robloxstudiobeta.exe')
    warned = False
    while True:
        try:
            out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True,
                                 text=True, timeout=5, check=False).stdout.lower()
        except Exception:
            return
        active = next((name for name in targets if name in out), None)
        if not active:
            if warned:
                log('Roblox closed; resuming training.')
            return
        if not warned:
            log(f'{active} detected: training paused so gameplay and Studio keep the CPU.')
            warned = True
        time.sleep(30)


def save_checkpoint(path: Path, payload: dict):
    tmp = path.with_suffix(path.suffix + '.tmp')
    torch.save(payload, tmp)
    os.replace(tmp, path)


def reference_text(token_ids, inverse: dict) -> str:
    """Rebuild the reference caption the way a generated caption ends: without <pad> or <eos>.

    The generated text stops before end-of-sequence, so a reference that kept the token could
    never be equal to it — which made exact match 0 by construction while looking measured.
    """
    return ' '.join(inverse.get(int(t), '') for t in token_ids if int(t) not in (PAD, EOS)).strip()


def cosine_lr(step: int, total: int, base_lr: float, warmup: int, min_ratio: float = 0.06) -> float:
    if step < warmup:
        return base_lr * (step + 1) / warmup
    progress = (step - warmup) / max(1, total - warmup)
    return base_lr * (min_ratio + (1 - min_ratio) * 0.5 * (1 + math.cos(math.pi * min(1.0, progress))))


class EMA:
    """Exponential moving average of model weights, kept in float32 on CPU."""

    def __init__(self, model: torch.nn.Module, decay: float = 0.999):
        self.decay = decay
        self.shadow = {k: v.detach().clone().float() for k, v in model.state_dict().items()}

    @torch.no_grad()
    def update(self, model: torch.nn.Module, decay: float | None = None):
        d = self.decay if decay is None else decay
        for key, value in model.state_dict().items():
            shadow = self.shadow[key]
            if value.dtype.is_floating_point:
                shadow.mul_(d).add_(value.detach().float(), alpha=1 - d)
            else:
                shadow.copy_(value)

    def copy_to(self, model: torch.nn.Module):
        model.load_state_dict({k: v.clone() for k, v in self.shadow.items()})

    def state(self):
        return {k: v.clone() for k, v in self.shadow.items()}


# --------------------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------------------

class SyntheticSource:
    """Renders batches on demand. Training and validation use disjoint seed ranges."""

    def __init__(self, family: str = 'mixed', image_size: int = 128, seed: int = 20261028):
        self.family = family
        self.image_size = image_size
        self.seed = seed
        self.train_rng = random.Random(seed)
        self.val_rng = random.Random(seed + 9_000_001)

    def reset_val(self):
        """Restart the held-out stream so every validation measures the same images.

        Without this each validation consumed the *next* render, so two checkpoints were
        never scored on the same data and "best" was partly luck of the draw. Resetting
        makes the comparison paired, and therefore the checkpoint gate meaningful.
        """
        self.val_rng = random.Random(self.seed + 9_000_001)

    def batch(self, size: int, vocab: dict, train: bool = True):
        rng = self.train_rng if train else self.val_rng
        images = np.empty((size, self.image_size, self.image_size, 3), dtype=np.uint8)
        captions, labels, counts = [], [], []
        for i in range(size):
            image, caption, tags = render_sample(rng, self.family, self.image_size)
            images[i] = np.asarray(image, dtype=np.uint8)
            captions.append(encode_caption(caption, vocab, MAX_CAPTION_TOKENS))
            labels.append(tags)
            counts.append(counts_from_caption(caption))
        x = torch.from_numpy(images).permute(0, 3, 1, 2).contiguous().float().div_(255.0)
        if train:
            x = augment(x, rng)
        width = max(len(c) for c in captions)
        cap = torch.full((size, width), PAD, dtype=torch.long)
        for i, ids in enumerate(captions):
            cap[i, :len(ids)] = torch.tensor(ids, dtype=torch.long)
        return x, cap, torch.from_numpy(np.stack(labels)), torch.tensor(counts, dtype=torch.long)


def augment(x: torch.Tensor, rng: random.Random) -> torch.Tensor:
    """Gentle photometric jitter, zoom-out with padding, and a small rotation.

    Nothing here may remove content from the frame: the captions count rows, fields and
    buttons, and a crop that hides the last row makes the label false. No horizontal flip
    either — captions mention left/right.
    """
    batch = x.clone()
    # Keep photometric jitter gentle: strong brightness/contrast changes teach the model to
    # ignore absolute colour, and these captions name colours.
    gain = 0.94 + rng.random() * 0.12
    bias = (rng.random() - 0.5) * 0.04
    batch = (batch * gain + bias).clamp_(0.0, 1.0)
    # Scale augmentation only ever zooms *out*, which is the opposite of what it used to do: a
    # random crop could cut the bottom of a form or the last row of a list while the caption
    # still said "with 5 rows", so the label described something the picture no longer showed.
    # That is a direct cause of the models' weak counting, and no amount of extra scale
    # invariance is worth training against false labels. Small rotations can still shave the
    # outer corners of the background, but they cannot remove a whole row or field.
    side = batch.shape[-1]
    scale = 0.88 + rng.random() * 0.11
    rotate = rng.random() < 0.35
    if rotate:
        angle = rng.uniform(-6.0, 6.0)
        # Zoom out a little further so the rotation cannot swing content off the frame either.
        scale *= 0.94
    if scale < 0.999 or rotate:
        radians = math.radians(angle) if rotate else 0.0
        cos, sin = math.cos(radians) * scale, math.sin(radians) * scale
        # affine_grid maps output coordinates to input coordinates: scale/rotate about the centre.
        theta = torch.tensor([[cos, -sin, 0.0], [sin, cos, 0.0]], dtype=torch.float32)
        grid = F.affine_grid(theta.unsqueeze(0).expand(batch.size(0), 2, 3),
                             list(batch.shape), align_corners=False)
        batch = F.grid_sample(batch, grid, mode='bilinear', padding_mode='border', align_corners=False)
    if rng.random() < 0.5:
        noise = torch.randn_like(batch) * 0.015
        batch = (batch + noise).clamp_(0.0, 1.0)
    return batch


class VizWizSource:
    """Real photographs from the licensed VizWiz subset, cached at the model's input size."""

    def __init__(self, image_size: int, vocab: dict, limit: int = 4000):
        self.image_size = image_size
        self.vocab = vocab
        self.train, self.val = [], []
        for split, target in (('train', self.train), ('val', self.val)):
            path = VISION_DATA / f'{split}.jsonl'
            if not path.exists():
                raise SystemExit(f'Missing {path}. Run: python prepare_vizwiz_subset.py --count 5000 --workers 4')
            rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
            for row in rows[:limit]:
                image_path = VISION_DATA / 'images' / row['file_name']
                if not image_path.exists():
                    continue
                with Image.open(image_path) as image:
                    image = image.convert('RGB').resize((image_size, image_size), Image.Resampling.BILINEAR)
                    array = np.asarray(image, dtype=np.uint8)
                words = {w for caption in row['captions'] for w in caption.lower().split()}
                tags = np.array([1.0 if tag.replace('_', ' ') in words else 0.0 for tag in TAG_VOCAB],
                                dtype=np.float32)
                for caption in row['captions']:
                    target.append((array, encode_caption(caption, vocab, MAX_CAPTION_TOKENS), tags))
        self.rng = random.Random(1234)
        self.train_rng = self.rng
        self.seed = 1234

    def reset_val(self):
        """Restart the held-out photograph stream, for a deterministic checkpoint gate."""
        self.rng = random.Random(self.seed)
        self.train_rng = self.rng

    def batch(self, size: int, vocab: dict, train: bool = True):
        pool = self.train if train else self.val
        rows = [self.rng.choice(pool) for _ in range(size)]
        images = np.stack([row[0] for row in rows])
        x = torch.from_numpy(images).permute(0, 3, 1, 2).contiguous().float().div_(255.0)
        if train:
            x = augment(x, self.rng)
        width = max(len(row[1]) for row in rows)
        cap = torch.full((size, width), PAD, dtype=torch.long)
        for i, row in enumerate(rows):
            cap[i, :len(row[1])] = torch.tensor(row[1], dtype=torch.long)
        # Photograph captions do not state counts, so every noun is absent (class 0).
        return (x, cap, torch.from_numpy(np.stack([row[2] for row in rows])),
                torch.zeros(size, len(COUNT_NOUNS), dtype=torch.long))


# --------------------------------------------------------------------------------------
# Evaluation
# --------------------------------------------------------------------------------------

@torch.no_grad()
def evaluate(model, source, vocab: dict, batches: int, batch_size: int,
             decode_limit: int = 8) -> dict:
    """Held-out losses, teacher-forced token accuracy, tag F1 and greedy exact match.

    The held-out stream is rewound first: every call scores exactly the same images, so
    successive validations (and separate runs) compare like for like.
    """
    reset = getattr(source, 'reset_val', None)
    if callable(reset):
        reset()
    model.eval()
    caption_loss = 0.0
    class_loss = 0.0
    correct_tokens = 0
    total_tokens = 0
    tp = fp = fn = 0.0
    count_correct = 0
    count_total = 0
    exact = 0
    examples = 0
    samples = []
    inverse = {i: w for w, i in vocab.items()}
    for _ in range(batches):
        x, cap, tags, truth_counts = source.batch(batch_size, vocab, train=False)
        if model.count_head is not None:
            logits, class_logits, count_logits = model.forward_with_counts(x, cap)
        else:
            logits, class_logits = model(x, cap)
            count_logits = None
        caption_loss += F.cross_entropy(logits.reshape(-1, logits.shape[-1]), cap[:, 1:].reshape(-1),
                                        ignore_index=PAD, reduction='sum').item()
        mask = cap[:, 1:] != PAD
        predictions = logits.argmax(-1)
        correct_tokens += ((predictions == cap[:, 1:]) & mask).sum().item()
        total_tokens += mask.sum().item()
        class_loss += F.binary_cross_entropy_with_logits(class_logits, tags, reduction='sum').item()
        if count_logits is not None:
            # Score the count head on the nouns that are actually in the caption; predicting
            # "0 rows" for a form is not the interesting case.
            guesses = count_logits.view(-1, len(COUNT_NOUNS), COUNT_CLASSES).argmax(-1)
            present = truth_counts > 0
            count_correct += ((guesses == truth_counts) & present).sum().item()
            count_total += present.sum().item()
        probabilities = torch.sigmoid(class_logits) > 0.5
        tp += (probabilities & tags.bool()).sum().item()
        fp += (probabilities & ~tags.bool()).sum().item()
        fn += (~probabilities & tags.bool()).sum().item()
        # Greedy decode a few images for exact-match and a readable sample. Decoding is the
        # expensive part, so it is capped across the whole validation rather than per batch:
        # a large held-out set can then be scored cheaply.
        for row in range(min(4, x.size(0))):
            if examples >= decode_limit:
                break
            text = model.generate(x[row:row + 1], vocab, max_tokens=MAX_CAPTION_TOKENS, beam_size=1)
            reference = reference_text(cap[row, 1:], inverse)
            examples += 1
            if text.strip().lower() == reference.strip().lower():
                exact += 1
            if len(samples) < 6:
                samples.append({'prediction': text, 'reference': reference})
        del logits
    tags_total = tp + fn
    precision = tp / max(1e-6, tp + fp)
    recall = tp / max(1e-6, tp + fn)
    f1 = 2 * precision * recall / max(1e-6, precision + recall)
    return {
        'caption_loss': caption_loss / max(1, total_tokens),
        'class_loss': class_loss / max(1, batches * batch_size * len(TAG_VOCAB)),
        'token_accuracy': correct_tokens / max(1, total_tokens),
        'tag_f1': f1,
        'tag_precision': precision,
        'tag_recall': recall,
        'exact_match': exact / max(1, examples),
        'count_head_accuracy': count_correct / max(1, count_total),
        'count_nouns_scored': count_total,
        'samples': samples,
        'tags_seen': tags_total,
    }


# --------------------------------------------------------------------------------------
# Training
# --------------------------------------------------------------------------------------

VOCAB_PATH = OUT / 'vocab_v2.json'


def build_vocab_for(profile: str, family: str) -> dict:
    """Build the caption vocabulary once, then reuse the frozen copy.

    A frozen vocabulary is what makes resuming safe: if the data generator gains new words
    later, the model keeps the same token indices instead of silently restarting from
    scratch, and the new words arrive as <unk> until a deliberate vocabulary rebuild.
    """
    if VOCAB_PATH.exists():
        vocab = json.loads(VOCAB_PATH.read_text(encoding='utf-8'))
        print(f'Using the frozen vocabulary ({len(vocab)} tokens) from {VOCAB_PATH.name}', flush=True)
        return vocab
    vocab = build_vocab(sample_captions(seed=4242, count=4000, family=family, size=96),
                        min_freq=1, max_size=7000)
    OUT.mkdir(parents=True, exist_ok=True)
    VOCAB_PATH.write_text(json.dumps(vocab, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'Built and froze a {len(vocab)}-token vocabulary at {VOCAB_PATH.name}', flush=True)
    return vocab


def train_profile(profile: str, args, vocab: dict, deadline: float | None):
    cfg = TIERS[profile]
    model_dir = OUT / profile
    model_dir.mkdir(parents=True, exist_ok=True)
    image_size = cfg['image_size']
    torch.set_num_threads(max(1, min(2, (os.cpu_count() or 1) - 0)))

    if args.lr:
        cfg = dict(cfg)
        cfg['lr'] = float(args.lr)
    model = make_model(profile, len(vocab), len(TAG_VOCAB), input_channels=INPUT_CHANNELS,
                       counts=args.counts)
    params = parameter_count(model)
    # Phase one of a warm start: let only the newly added modules adapt, so the rest of the
    # network keeps the quality it already earned instead of being washed out by a fresh
    # schedule at the full learning rate.
    if args.only_new:
        trainable = []
        for name, tensor in model.named_parameters():
            tensor.requires_grad = any(part in name for part in NEW_MODULE_PARTS)
            if tensor.requires_grad:
                trainable.append(name)
        print(f'{profile}: training only {len(trainable)} new parameter tensors', flush=True)
    ema = EMA(model, decay=args.ema_decay)
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=cfg['lr'],
                                  betas=(0.9, 0.98), weight_decay=0.02, eps=1e-8)

    start_step = 0
    prior_steps = 0          # steps completed by earlier runs, for honest total reporting
    total_steps = args.steps or DEFAULT_STEPS[profile]
    best_score = float('inf')
    last_path = model_dir / 'last.pt'
    best_path = model_dir / 'best.pt'
    resume_path = last_path if last_path.exists() else (best_path if best_path.exists() else None)
    if args.resume and resume_path is not None:
        state = torch.load(resume_path, map_location='cpu', weights_only=False)
        arch = str(state.get('arch', 'v1')).lower()
        same_family = arch in ('v2', 'v3', 'v4') and state.get('profile') == profile and state.get('vocab') == vocab
        if same_family:
            weights = upgrade_stem_weights({k: v.float() for k, v in state['state_dict'].items()},
                                           INPUT_CHANNELS)
            added = load_weights(model, weights)
            ema.shadow = {k: v.detach().clone().float() for k, v in model.state_dict().items()}
            start_step = int(state.get('steps', 0)) if arch in ('v3', 'v4') else 0
            prior_steps = int(state.get('trained_steps', state.get('steps', 0)) or 0)
            # v2 and v3 are behaviourally identical at step 0 (new modules are no-ops), so a
            # checkpoint's recorded best score is still the score to beat.
            best_score = float(state.get('best_score', best_score))
            if arch == 'v2':
                print(f'{profile}: warm start from the v2 checkpoint (step count resets to 0)', flush=True)
            else:
                print(f'{profile}: resuming {arch} checkpoint at step {start_step:,}', flush=True)
            if added:
                # The new modules are exact no-ops at step 0, so the checkpoint's own best score
                # remains the honest target to beat; it is deliberately not reset.
                print(f'{profile}: added {len(added)} new module(s) ({added[0]}...), zero-initialised',
                      flush=True)
        else:
            print(f'{profile}: existing checkpoint is a different architecture; starting fresh.', flush=True)
    elif args.init_from and args.init_from.exists():
        state = torch.load(args.init_from, map_location='cpu', weights_only=False)
        weights = upgrade_stem_weights({k: v.float() for k, v in state['state_dict'].items()},
                                       INPUT_CHANNELS)
        load_weights(model, weights)
        ema.shadow = {k: v.detach().clone().float() for k, v in model.state_dict().items()}
        best_score = float('inf')
        prior_steps = int(state.get('trained_steps', state.get('steps', 0)) or 0)
        print(f'{profile}: warm start from {args.init_from.name} (schedule starts at 0)', flush=True)
    elif args.resume:
        print(f'{profile}: no checkpoint yet; starting from random weights.', flush=True)

    # The colour paths are initialised to exact no-ops, so a warm-started model behaves like the
    # checkpoint it came from at step 0 and the stored best_score stays a fair target: a run only
    # replaces best.pt when it genuinely beats the previous network.

    target_step = start_step + total_steps
    source = (SyntheticSource(args.family, image_size) if args.data == 'synth'
              else VizWizSource(image_size, vocab))
    log_path = model_dir / 'training_v2_log.jsonl'
    log_fh = log_path.open('a', encoding='utf-8')
    log_event(log_fh, event='start', profile=profile, params=params, vocab=len(vocab),
              image_size=image_size, data=args.data, start_step=start_step,
              target_step=target_step, batch=args.batch_size, accumulation=args.accumulate,
              lr=cfg['lr'], torch=torch.__version__)
    print(f'{profile}: {params:,} parameters, {image_size}px inputs, {len(vocab)}-token vocabulary, '
          f'target {target_step:,} steps', flush=True)

    if args.rebaseline:
        # A validation set that changed (for example when it became deterministic and larger)
        # makes the stored best_score meaningless: the old number was measured on other images.
        # Re-measure the checkpoint we just warm-started from, so "best" again means "the best
        # this network has actually been on this yardstick", and a run only replaces best.pt
        # when it genuinely improves on the network it started from.
        baseline = evaluate(model, source, vocab, batches=args.val_batches,
                            batch_size=VAL_BATCH_SIZE)
        best_score = baseline['caption_loss'] + args.tag_weight * baseline['class_loss']
        print(f"{profile}: rebaselined on {args.val_batches * VAL_BATCH_SIZE} held-out images -> "
              f"score to beat {best_score:.4f} (caption {baseline['caption_loss']:.3f}, "
              f"tag-f1 {baseline['tag_f1']:.3f})", flush=True)
        log_event(log_fh, event='rebaseline', profile=profile, best_score=round(best_score, 5),
                  **{k: v for k, v in baseline.items() if k != 'samples'})

    caption_criterion = torch.nn.CrossEntropyLoss(ignore_index=PAD, label_smoothing=0.05)
    tag_criterion = torch.nn.BCEWithLogitsLoss()
    warmup = max(100, int(0.04 * total_steps))
    running = 0.0
    running_tags = 0.0
    running_counts = 0.0
    counts_on = model.count_head is not None
    tokens = 0
    started = time.time()
    step = start_step
    model.train()
    optimizer.zero_grad(set_to_none=True)

    def budget_left():
        if deadline is not None and time.time() > deadline:
            return False
        return step < target_step

    while budget_left():
        if step % 25 == 0:
            wait_if_roblox_active()
        lr = cosine_lr(step - start_step, max(1, target_step - start_step), cfg['lr'], warmup)
        for group in optimizer.param_groups:
            group['lr'] = lr
        # Scheduled sampling ramps up over the run: early steps see clean references, later
        # steps increasingly see the model's own guesses, which teaches it to recover from a
        # bad start instead of collapsing to three words at generation time.
        progress = (step - start_step) / max(1, target_step - start_step)
        ss_prob = args.scheduled_sampling * min(1.0, max(0.0, (progress - 0.15) / 0.55))
        for _ in range(args.accumulate):
            x, cap, tags, truth_counts = source.batch(args.batch_size, vocab, train=True)
            if counts_on:
                logits, class_logits, count_logits = model.forward_with_counts(x, cap, ss_prob=ss_prob)
            else:
                logits, class_logits = model(x, cap, ss_prob=ss_prob)
                count_logits = None
            loss = caption_criterion(logits.reshape(-1, logits.shape[-1]), cap[:, 1:].reshape(-1))
            tag_loss = tag_criterion(class_logits, tags)
            total = loss + args.tag_weight * tag_loss
            if count_logits is not None:
                # Counted nouns present in the caption carry extra weight: most captions mention
                # only one or two, so an unweighted mean would let "0 rows" dominate the gradient
                # for every interface that has no table.
                flat = count_logits.view(-1, COUNT_CLASSES)
                targets = truth_counts.reshape(-1)
                per_noun = F.cross_entropy(flat, targets, reduction='none')
                weights = torch.where(targets > 0, args.count_weight, 1.0)
                count_loss = (per_noun * weights).mean()
                total = total + count_loss
                running_counts += count_loss.item()
            (total / args.accumulate).backward()
            running += loss.item()
            running_tags += tag_loss.item()
            tokens += (cap[:, 1:] != PAD).sum().item()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        optimizer.zero_grad(set_to_none=True)
        step += 1
        ema.update(model)

        if step % args.log_every == 0:
            elapsed = time.time() - started
            rate = (step - start_step) / max(1e-6, elapsed)
            avg_loss = running / (args.log_every * args.accumulate)
            avg_tags = running_tags / (args.log_every * args.accumulate)
            avg_counts = running_counts / (args.log_every * args.accumulate)
            eta = (target_step - step) / max(1e-6, rate)
            print(f'{profile} | step {step:,}/{target_step:,} | caption {avg_loss:.3f} | '
                  f'tags {avg_tags:.3f} | ' + (f'counts {avg_counts:.3f} | ' if counts_on else '') +
                  f'lr {lr:.2e} | {rate:.2f} it/s | eta {eta / 60:.0f} min', flush=True)
            log_event(log_fh, event='train', profile=profile, step=step, caption_loss=round(avg_loss, 4),
                      tag_loss=round(avg_tags, 4),
                      count_loss=round(avg_counts, 4) if counts_on else None,
                      lr=round(lr, 7), it_per_s=round(rate, 3))
            running = 0.0
            running_tags = 0.0
            running_counts = 0.0

        if step % args.val_every == 0 or step >= target_step:
            # The review copy has to be the same architecture as the model, including the v4
            # count head: a plain v3 copy refuses the state dict the moment --counts is used.
            review = make_model(profile, len(vocab), len(TAG_VOCAB), counts=counts_on)
            review.load_state_dict(ema.state())
            metrics = evaluate(review, source, vocab, batches=args.val_batches,
                               batch_size=VAL_BATCH_SIZE)
            score = metrics['caption_loss'] + args.tag_weight * metrics['class_loss']
            print(f"{profile} | VALIDATION step {step:,} | caption {metrics['caption_loss']:.3f} | "
                  f"tok-acc {metrics['token_accuracy']:.3f} | tag-f1 {metrics['tag_f1']:.3f} | "
                  f"exact {metrics['exact_match']:.2f}" +
                  (f" | count-head {metrics['count_head_accuracy']:.3f}" if counts_on else ''),
                  flush=True)
            for sample in metrics['samples'][:3]:
                print(f"    pred: {sample['prediction']}", flush=True)
                print(f"    ref : {sample['reference']}", flush=True)
            log_event(log_fh, event='validation', profile=profile, step=step,
                      trained_steps=prior_steps + step, score=round(score, 5),
                      **{k: v for k, v in metrics.items() if k != 'samples'})
            # Weights are stored in fp16 to keep the repository and the release archive small;
            # the optimizer state is deliberately not stored, so a resumed run restarts Adam
            # (the schedule also restarts, which is the honest way to continue).
            payload = {
                'arch': model.arch, 'profile': profile, 'vocab': vocab, 'labels': list(TAG_VOCAB),
                'count_nouns': list(COUNT_NOUNS) if counts_on else None,
                'input_channels': INPUT_CHANNELS,
                'config': cfg, 'state_dict': {k: v.half() for k, v in ema.state().items()},
                'steps': step, 'trained_steps': prior_steps + step, 'best_score': best_score,
                'metrics': {k: v for k, v in metrics.items() if k != 'samples'},
                'image_size': image_size, 'data': args.data,
                'epoch': 0, 'val_loss': metrics['caption_loss'],
            }
            if score < best_score:
                best_score = score
                payload['best_score'] = best_score
                save_checkpoint(best_path, payload)
                print(f'{profile}: new best (score {best_score:.4f}) saved to {best_path.name}', flush=True)
            save_checkpoint(last_path, payload)
            model.train()

    log_event(log_fh, event='stop', profile=profile, step=step, best_score=best_score,
              minutes=round((time.time() - started) / 60, 1))
    log_fh.close()
    print(f'{profile}: finished at step {step:,} after {(time.time() - started) / 60:.1f} minutes; '
          f'best score {best_score:.4f}', flush=True)


def main():
    parser = argparse.ArgumentParser(description='Train the Stellar vision profiles.')
    parser.add_argument('--profile', default=None, choices=PROFILE_ORDER,
                        help='single profile to train')
    parser.add_argument('--plan', action='store_true',
                        help='train celeron, then basite, then cerix with proportional budgets')
    parser.add_argument('--resume', action='store_true', help='continue from last.pt in each profile folder')
    parser.add_argument('--data', default='synth', choices=('synth', 'vizwiz'))
    parser.add_argument('--family', default='mixed', choices=('mixed', 'scene', 'ui'),
                        help='synthetic family to render')
    parser.add_argument('--steps', type=int, default=None, help='new steps for this run (per profile)')
    parser.add_argument('--minutes', type=float, default=None, help='wall-clock budget for this run')
    parser.add_argument('--batch-size', type=int, default=12)
    parser.add_argument('--accumulate', type=int, default=2)
    parser.add_argument('--tag-weight', type=float, default=0.5)
    parser.add_argument('--counts', action='store_true',
                        help='train the v4 counted-noun head and feed its predictions into the '
                             'decoder; warm-starting from a v3 checkpoint is exact at step 0')
    parser.add_argument('--count-weight', type=float, default=3.0,
                        help='extra weight for counted nouns that are present in the caption')
    parser.add_argument('--rebaseline', action='store_true',
                        help='score the warm-started model on the held-out set first and use that '
                             'as the score to beat (needed when the validation set itself changed, '
                             'because the stored best_score is then not comparable)')
    parser.add_argument('--only-new', action='store_true',
                        help='freeze everything except the colour modules (warm-start phase one)')
    parser.add_argument('--lr', type=float, default=None,
                        help='override the tier learning rate; lower it when warm-starting')
    parser.add_argument('--init-from', type=Path, default=None,
                        help='warm-start weights from a checkpoint of this or the previous '
                             'architecture (own weights only; new colour channels start at zero)')
    parser.add_argument('--scheduled-sampling', type=float, default=0.2,
                        help='peak probability of feeding the model its own guess (0 disables); '
                             'high values make the decoder trust its own generic guesses and '
                             'ignore the image')
    parser.add_argument('--ema-decay', type=float, default=0.999)
    parser.add_argument('--log-every', type=int, default=25)
    parser.add_argument('--val-every', type=int, default=250)
    parser.add_argument('--val-batches', type=int, default=15,
                        help='held-out batches scored per validation (fixed images, VAL_BATCH_SIZE each)')
    parser.add_argument('--seed', type=int, default=20261028)
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)

    vocab = build_vocab_for(args.profile or 'celeron', 'mixed' if args.data == 'synth' else 'mixed')
    deadline = time.time() + args.minutes * 60 if args.minutes else None

    if args.plan:
        weights = {'celeron': 0.12, 'basite': 0.28, 'cerix': 0.60}
        for profile in PROFILE_ORDER:
            if deadline is not None:
                remaining = deadline - time.time()
                if remaining <= 60:
                    print(f'{profile}: no time budget left; stopping the plan.', flush=True)
                    break
                local_deadline = time.time() + remaining * weights[profile]
            else:
                local_deadline = None
            if args.steps:
                local_steps = max(50, int(args.steps * weights[profile]))
            else:
                local_steps = DEFAULT_STEPS[profile]
            run_args = copy.copy(args)
            run_args.steps = local_steps
            train_profile(profile, run_args, vocab, local_deadline)
        return

    profile = args.profile or 'celeron'
    train_profile(profile, args, vocab, deadline)


if __name__ == '__main__':
    main()
