"""Score one or more vision checkpoints on the *same* held-out images.

Why this exists
---------------
``train_vision_v2.evaluate`` is honest but small (a few dozen renders) and, before the
deterministic-validation fix, consumed a fresh slice of the held-out stream every time. That
made "did this run beat the shipped checkpoint?" a coin flip: two networks were compared on
different pictures.

This tool fixes the comparison. Every checkpoint is scored on one large, fixed held-out set,
teacher-forced (loss / token accuracy / tag F1) and also greedily decoded (exact match and
token-overlap F1), so a promotion decision is paired rather than luck.

Nothing here trains, and nothing uploads: the images are rendered locally by ``synth_data``
from a seed range training never uses, or read from a folder you point it at.

Usage
-----
    python tools/compare_checkpoints.py vision_models/cerix/best.pt
    python tools/compare_checkpoints.py vision_models/*/best.pt --count 120
    python tools/compare_checkpoints.py a=old.pt b=new.pt --count 60 --decode 40

Each argument is ``path`` or ``label=path``. A trailing ``.pt`` file is expected; the label
defaults to the file's parent folder and file name.
"""
from __future__ import annotations

import argparse
import random
import re
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from synth_data import TAG_VOCAB, render_sample               # noqa: E402
from vision_model import (COUNT_CLASSES, COUNT_NOUNS as VM_COUNT_NOUNS, EOS, PAD, TIERS,  # noqa: E402
                           counts_from_caption, encode_caption, load_weights,
                           model_from_checkpoint, tokenize)

EVAL_SEED = 20261028 + 5_000_003      # identical to evaluate_vision_v2: never used by training
MAX_CAPTION_TOKENS = 44


def held_out(count: int, size: int, family: str = 'mixed') -> list:
    """Render ``count`` held-out samples once, so every checkpoint sees the same pixels."""
    rng = random.Random(EVAL_SEED)
    return [render_sample(rng, family, size) for _ in range(count)]


def pack(samples, size: int, vocab: dict, start: int, stop: int):
    images = np.stack([np.asarray(samples[i][0], dtype=np.uint8) for i in range(start, stop)])
    x = torch.from_numpy(images).permute(0, 3, 1, 2).contiguous().float().div_(255.0)
    captions = [encode_caption(samples[i][1], vocab, MAX_CAPTION_TOKENS) for i in range(start, stop)]
    width = max(len(c) for c in captions)
    cap = torch.full((len(captions), width), PAD, dtype=torch.long)
    for row, ids in enumerate(captions):
        cap[row, :len(ids)] = torch.tensor(ids, dtype=torch.long)
    tags = torch.from_numpy(np.stack([samples[i][2] for i in range(start, stop)]))
    return x, cap, tags


# Counting is the captioners' most visible weakness ("3 input fields" -> "2"), and it hides
# inside an average token overlap, where one wrong digit costs almost nothing. These keys name
# the things the renderer counts, so a number next to one of them can be compared directly.
# Every counted noun the renderer can put in a caption. Kept as patterns so "input field" and
# "input fields" both map to one key.
COUNT_NOUNS = (
    (r'input fields?', 'fields'),
    (r'rows?', 'rows'),
    (r'buttons?', 'buttons'),
    (r'columns?', 'columns'),
    (r'toggles?', 'toggles'),
    (r'tabs?', 'tabs'),
    (r'cards?', 'cards'),
    (r'icons?', 'icons'),
    (r'items?', 'items'),
    (r'lines?', 'lines'),
    (r'steps?', 'steps'),
)


def counts_in(text: str) -> dict[str, int]:
    """Map each counted noun in a caption to the number written in front of it."""
    found = {}
    lowered = text.lower()
    for pattern, key in COUNT_NOUNS:
        match = re.search(r'\b(\d+)\s+' + pattern, lowered)
        if match:
            found.setdefault(key, int(match.group(1)))
    return found


def token_f1(prediction: str, reference: str) -> float:
    a, b = set(tokenize(prediction)), set(tokenize(reference))
    if not a or not b:
        return 0.0
    shared = len(a & b)
    precision = shared / len(a)
    recall = shared / len(b)
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


@torch.no_grad()
def score(path: Path, label: str, samples: list, size: int, batch_size: int, decodes: int) -> dict:
    checkpoint = torch.load(path, map_location='cpu', weights_only=False)
    model, profile = model_from_checkpoint(checkpoint)
    # ``load_weights`` tolerates the colour modules that a v2 checkpoint predates (they are
    # zero-initialised, i.e. exact no-ops), so an older checkpoint can be scored honestly
    # next to a newer one instead of being skipped.
    added = load_weights(model, {k: v.float() for k, v in checkpoint['state_dict'].items()})
    model.eval()
    vocab = checkpoint['vocab']
    inverse = {i: w for w, i in vocab.items()}

    caption_sum = 0.0
    tokens_seen = 0
    correct = 0
    tp = fp = fn = 0.0
    class_sum = 0.0
    examples = 0
    exact = 0
    overlap_sum = 0.0
    count_right = 0
    count_total = 0
    head_right = 0
    head_total = 0
    shown: list[tuple[str, str]] = []
    started = time.time()

    for start in range(0, len(samples), batch_size):
        stop = min(start + batch_size, len(samples))
        x, cap, tags = pack(samples, size, vocab, start, stop)
        logits, class_logits = model(x, cap)
        caption_sum += F.cross_entropy(logits.reshape(-1, logits.shape[-1]), cap[:, 1:].reshape(-1),
                                       ignore_index=PAD, reduction='sum').item()
        mask = cap[:, 1:] != PAD
        correct += ((logits.argmax(-1) == cap[:, 1:]) & mask).sum().item()
        tokens_seen += mask.sum().item()
        class_sum += F.binary_cross_entropy_with_logits(class_logits, tags, reduction='sum').item()
        guesses = torch.sigmoid(class_logits) > 0.5
        tp += (guesses & tags.bool()).sum().item()
        fp += (guesses & ~tags.bool()).sum().item()
        fn += (~guesses & tags.bool()).sum().item()
        for row in range(x.size(0)):
            if examples >= decodes:
                break
            text = model.generate(x[row:row + 1], vocab, max_tokens=MAX_CAPTION_TOKENS, beam_size=1)
            reference = ' '.join(inverse.get(int(t), '') for t in cap[row, 1:]
                                 if int(t) not in (PAD, EOS)).strip()
            examples += 1
            exact += int(text.strip().lower() == reference.lower())
            overlap_sum += token_f1(text, reference)
            want = counts_in(reference)
            got = counts_in(text)
            for noun, number in want.items():
                count_total += 1
                count_right += int(got.get(noun) == number)
            if model.count_head is not None:
                # v4 also predicts the counts directly; score that head on the same images, so
                # "the head knows" and "the caption says it" can be compared rather than confused.
                # Use the same argmax the trainer uses, not the differentiable expectation: the
                # expectation rounds to ~4 for every noun on an untrained head and hides the
                # learning that is actually happening.
                with torch.no_grad():
                    feats = model.encoder(x[row:row + 1])
                    pooled = feats.mean(dim=(2, 3))
                    count_logits = model.count_head(pooled)
                    guesses = count_logits.view(-1, len(VM_COUNT_NOUNS), COUNT_CLASSES).argmax(-1)[0].tolist()
                truth = counts_from_caption(reference)
                for idx, (noun, number) in enumerate(zip(VM_COUNT_NOUNS, truth)):
                    if number == 0:
                        continue
                    head_total += 1
                    head_right += int(guesses[idx] == number)
            if len(shown) < 3:
                shown.append((text, reference))
        del logits

    precision = tp / max(1e-6, tp + fp)
    recall = tp / max(1e-6, tp + fn)
    f1 = 2 * precision * recall / max(1e-6, precision + recall)
    return {
        'label': label,
        'path': str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path),
        'arch': checkpoint.get('arch', 'v1'),
        'profile': profile,
        'trained_steps': int(checkpoint.get('trained_steps', checkpoint.get('steps', 0)) or 0),
        'added_modules': len(added),
        'images': len(samples),
        'decoded': examples,
        'caption_loss': caption_sum / max(1, tokens_seen),
        'token_accuracy': correct / max(1, tokens_seen),
        'tag_f1': f1,
        'tag_precision': precision,
        'tag_recall': recall,
        'tag_loss': class_sum / max(1, len(samples) * len(TAG_VOCAB)),
        'exact_match': exact / max(1, examples),
        'overlap_f1': overlap_sum / max(1, examples),
        'count_accuracy': count_right / max(1, count_total),
        'count_scored': count_total,
        'count_head_accuracy': head_right / max(1, head_total) if head_total else None,
        'count_head_scored': head_total,
        'seconds': round(time.time() - started, 1),
        'samples': shown,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('checkpoints', nargs='+', help='path, or label=path')
    parser.add_argument('--count', type=int, default=120, help='held-out images scored per checkpoint')
    parser.add_argument('--decode', type=int, default=32, help='how many of them to caption greedily')
    parser.add_argument('--batch-size', type=int, default=8)
    parser.add_argument('--family', default='mixed', choices=('mixed', 'scene', 'ui'))
    parser.add_argument('--samples', type=int, default=2, help='examples to print per checkpoint')
    parser.add_argument('--write-metrics', action='store_true',
                        help='store the freshly measured numbers inside each checkpoint, so '
                             '/api/status and the UI report this measurement instead of whatever '
                             'the training run last printed')
    args = parser.parse_args()

    torch.set_num_threads(max(1, min(2, torch.get_num_threads())))
    cache: dict[int, list] = {}
    results = []
    paths = []
    for item in args.checkpoints:
        label, _, raw = item.rpartition('=')
        path = Path(raw or item)
        if not path.exists():
            raise SystemExit(f'No checkpoint at {path}')
        if not label:
            label = f'{path.parent.name}/{path.name}'
        checkpoint = torch.load(path, map_location='cpu', weights_only=False)
        profile = checkpoint.get('profile', 'basite')
        size = int(checkpoint.get('image_size') or TIERS.get(profile, {}).get('image_size', 128))
        if size not in cache:
            print(f'rendering {args.count} held-out {size}px images ...', flush=True)
            cache[size] = held_out(args.count, size, args.family)
        print(f'scoring {label} ({size}px) ...', flush=True)
        results.append(score(path, label, cache[size], size, args.batch_size, args.decode))
        paths.append(path)

    if args.write_metrics:
        for row, path in zip(results, paths):
            checkpoint = torch.load(path, map_location='cpu', weights_only=False)
            checkpoint['metrics'] = {
                'caption_loss': row['caption_loss'],
                'token_accuracy': row['token_accuracy'],
                'tag_f1': row['tag_f1'],
                'tag_precision': row['tag_precision'],
                'tag_recall': row['tag_recall'],
                'exact_match': row['exact_match'],
                'overlap_f1': row['overlap_f1'],
                'count_accuracy': row['count_accuracy'],
            'count_head_accuracy': row['count_head_accuracy'],
                'images': row['images'],
                'decoded': row['decoded'],
                'source': f"paired held-out set, seed {EVAL_SEED}, {row['images']} images",
            }
            tmp = path.with_suffix(path.suffix + '.tmp')
            torch.save(checkpoint, tmp)
            tmp.replace(path)
            print(f"wrote measured metrics into {path}")
        print()

    header = ('| checkpoint | arch | steps | images | caption loss | token acc | tag F1 | '
              'exact match | overlap F1 | count acc |')
    print()
    print(header)
    print('| ' + ' | '.join(['---'] * 10) + ' |')
    for row in results:
        print(f"| {row['label']} | {row['arch']} | {row['trained_steps']:,} | {row['images']} | "
              f"{row['caption_loss']:.3f} | {row['token_accuracy']:.3f} | {row['tag_f1']:.3f} | "
              f"{row['exact_match']:.3f} | {row['overlap_f1']:.3f} | {row['count_accuracy']:.3f} |")
    print()
    for row in results:
        print(f"{row['label']}: {row['seconds']}s for {row['images']} images "
              f"({row['decoded']} decoded)")
        for prediction, reference in row['samples'][:args.samples]:
            print(f"    pred: {prediction}")
            print(f"    ref : {reference}")
    print()
    # Count accuracy is a rate over the counted nouns that appear in the decoded captions, so it
    # needs its denominator shown: with few decodes a single caption can move it 0.08.
    print('| checkpoint | count accuracy | counted nouns seen | count head |')
    print('| --- | --- | --- | --- |')
    for row in results:
        head = ('-' if row['count_head_accuracy'] is None
                else f"{row['count_head_accuracy']:.3f} ({row['count_head_scored']})")
        print(f"| {row['label']} | {row['count_accuracy']:.3f} | {row['count_scored']} | {head} |")
    print()
    print('The comparison is paired: every row scored the identical held-out images.')
    print('Count accuracy is noisy below ~100 decoded captions; quote the denominator with it.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
