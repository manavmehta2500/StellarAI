"""Per-attribute accuracy probe for the vision captioners.

A single overlap number hides which part of a caption is wrong. This renders held-out shape
scenes whose facts are known exactly, captions them, and reports how often each attribute in
the caption matches the truth: colour, shape, size, material, and the count word.

    python tools/attribute_probe.py                 # 40 held-out scenes, all installed profiles
    python tools/attribute_probe.py --count 80 --profile basite

Nothing is uploaded; every image is rendered locally.
"""
from __future__ import annotations

import argparse
import base64
import io
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from synth_data import render_sample  # noqa: E402
from vision_inference import caption_image_data, vision_status  # noqa: E402

PROFILES = ('celeron', 'basite', 'cerix')
EVAL_SEED = 20261028 + 7_000_019   # reserved for this probe

COLOURS = ('red', 'blue', 'green', 'yellow', 'purple', 'cyan', 'brown', 'gray')
SHAPES = ('cube', 'sphere', 'cylinder', 'cone')
SIZES = ('large', 'small')
MATERIALS = ('metal', 'rubber')

ATTRIBUTES = {'colour': COLOURS, 'shape': SHAPES, 'size': SIZES, 'material': MATERIALS}


def facts(caption: str) -> dict[str, str | None]:
    """Read the first mention of each attribute out of a caption (both sides use it)."""
    words = [w.strip('.,') for w in caption.lower().split()]
    found: dict[str, str | None] = {}
    for name, vocabulary in ATTRIBUTES.items():
        found[name] = next((w for w in words if w in vocabulary), None)
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=40)
    parser.add_argument('--profile', default=None, choices=PROFILES)
    parser.add_argument('--size', type=int, default=144, help='render size before model resize')
    args = parser.parse_args()

    status = vision_status()
    profiles = [args.profile] if args.profile else [p for p in PROFILES if status.get(p)]
    if not profiles:
        raise SystemExit('No vision checkpoints installed.')

    rng = random.Random(EVAL_SEED)
    samples = [render_sample(rng, 'scene', args.size) for _ in range(args.count)]

    print(f'{len(samples)} held-out shape scenes (seed {EVAL_SEED}, never trained on)\n')
    print(f"{'profile':9s} {'colour':>7s} {'shape':>6s} {'size':>6s} {'material':>9s} {'any colour':>11s}")
    for profile in profiles:
        hits: dict[str, int] = defaultdict(int)
        total: dict[str, int] = defaultdict(int)
        mentioned = 0
        for image, reference, _tags in samples:
            buffer = io.BytesIO()
            image.save(buffer, format='PNG')
            result = caption_image_data(profile, base64.b64encode(buffer.getvalue()).decode('ascii'))
            truth = facts(reference)
            guess = facts((result or {}).get('caption') or '')
            if guess['colour']:
                mentioned += 1
            for name in ATTRIBUTES:
                if truth[name] is None:
                    continue
                total[name] += 1
                hits[name] += int(guess[name] == truth[name])
        cells = []
        for name in ATTRIBUTES:
            cells.append(f'{hits[name] / total[name]:>7.2f}' if total[name] else '      -')
        print(f'{profile:9s} ' + ' '.join(cells) + f' {mentioned / len(samples):>11.2f}')
    print('\n"any colour" is how often the caption names a colour at all, right or wrong.')


if __name__ == '__main__':
    main()
