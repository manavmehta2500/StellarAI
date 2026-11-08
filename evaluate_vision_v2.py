"""Held-out evaluation for the v2 vision profiles.

Reproducible, offline, and honest: it renders images the models have never seen (a seed
range reserved for evaluation), captions them, and reports exact-match statistics plus
readable side-by-side samples. Optionally also runs on a folder of your own images —
point ``--images`` at a local folder and nothing is uploaded.

Usage
-----
    python evaluate_vision_v2.py                     # 12 held-out synthetic samples per profile
    python evaluate_vision_v2.py --count 24 --tag-report
    python evaluate_vision_v2.py --images C:\\Users\\me\\Pictures\\shots --profile cerix
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import random
import sys
from pathlib import Path

from PIL import Image

from synth_data import TAG_VOCAB, render_sample
from vision_inference import caption_image_data, cached_info, normalise_profile, vision_status
from vision_model import TIERS, tokenize

ROOT = Path(__file__).resolve().parent
PROFILES = ('celeron', 'basite', 'cerix')
EVAL_SEED = 20261028 + 5_000_003   # never used by training


def held_out_samples(count: int, size: int, family: str = 'mixed'):
    rng = random.Random(EVAL_SEED)
    for _ in range(count):
        yield render_sample(rng, family, size)


def image_to_base64(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode('ascii')


def token_overlap(prediction: str, reference: str) -> float:
    a, b = set(tokenize(prediction)), set(tokenize(reference))
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=12)
    parser.add_argument('--profile', default=None, choices=PROFILES)
    parser.add_argument('--images', type=Path, default=None,
                        help='folder of your own images to caption instead of synthetic samples')
    parser.add_argument('--out', type=Path, default=ROOT / 'VISION_EVAL_V2.json')
    parser.add_argument('--show', type=int, default=6, help='how many samples to print')
    parser.add_argument('--tag-report', action='store_true',
                        help='also score the auxiliary tag head against the exact tag vectors')
    args = parser.parse_args()

    status = vision_status()
    profiles = [args.profile] if args.profile else [p for p in PROFILES if status.get(p)]
    if not profiles:
        raise SystemExit('No vision checkpoints found. Train first, or restore vision_models/*/best.pt.')

    rows = []
    if args.images:
        files = sorted(p for p in args.images.expanduser().iterdir()
                       if p.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp', '.bmp'})[:args.count]
        for path in files:
            image = Image.open(path).convert('RGB')
            encoded = base64.b64encode(path.read_bytes()).decode('ascii')
            entry = {'source': str(path), 'reference': '', 'predictions': {}}
            for profile in profiles:
                entry['predictions'][profile] = caption_image_data(profile, encoded) or {}
            rows.append(entry)
            print(f'{path.name}')
            for profile, result in entry['predictions'].items():
                print(f"  {profile:8s} {result.get('caption') or '(no caption)'}  "
                      f"tags: {', '.join(t['label'] for t in result.get('visual_tags', [])) or '-'}")
    else:
        samples = list(held_out_samples(args.count, max(TIERS[p]['image_size'] for p in profiles)))
        for image, reference, truth_tags in samples:
            encoded = image_to_base64(image)
            entry = {'source': 'synthetic-heldout', 'reference': reference,
                     'reference_tags': [TAG_VOCAB[i] for i, v in enumerate(truth_tags) if v > 0.5],
                     'predictions': {}}
            for profile in profiles:
                entry['predictions'][profile] = caption_image_data(profile, encoded) or {}
            rows.append(entry)

        print(f'Held-out synthetic samples: {len(rows)} (seed {EVAL_SEED}, never trained on)\n')
        print(f"{'profile':9s} {'exact':>6s} {'mean overlap':>13s} {'no caption':>11s} {'arch':>4s} {'params':>9s}")
        for profile in profiles:
            exact = overlap = missing = 0
            for row in rows:
                result = row['predictions'][profile] or {}
                caption = (result.get('caption') or '').strip()
                if not caption:
                    missing += 1
                    continue
                if caption.lower() == row['reference'].strip().lower():
                    exact += 1
                overlap += token_overlap(caption, row['reference'])
            info = cached_info(profile)
            n = max(1, len(rows) - missing)
            print(f"{profile:9s} {exact / len(rows):6.2f} {overlap / n:13.2f} {missing:11d} "
                  f"{str(info.get('arch', '?')):>4s} {(info.get('params') or 0) / 1e6:8.2f}M")
        if args.tag_report:
            print(f"\n{'profile':9s} {'tag P':>6s} {'tag R':>6s} {'tag F1':>7s} {'exact set':>10s}")
            for profile in profiles:
                hits = predicted = truth = whole = 0
                for row in rows:
                    got = {t['label'] for t in (row['predictions'][profile] or {}).get('visual_tags', [])}
                    want = set(row['reference_tags'])
                    hits += len(got & want)
                    predicted += len(got)
                    truth += len(want)
                    whole += 1 if got == want else 0
                precision = hits / predicted if predicted else 0.0
                recall = hits / truth if truth else 0.0
                f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
                print(f'{profile:9s} {precision:6.2f} {recall:6.2f} {f1:7.2f} {whole / len(rows):10.2f}')
        print()
        for index, row in enumerate(rows[:args.show]):
            print(f'[{index}] reference : {row["reference"]}')
            for profile, result in row['predictions'].items():
                caption = (result or {}).get('caption') or '(no caption)'
                tags = ', '.join(t['label'] for t in (result or {}).get('visual_tags', [])) or '-'
                print(f'    {profile:8s}: {caption}   | tags: {tags}')
            print()

    args.out.write_text(json.dumps(rows, indent=1, ensure_ascii=False, default=float), encoding='utf-8')
    print(f'Wrote {args.out.name} (local file, safe to delete; it is git-ignored).')


if __name__ == '__main__':
    main()
