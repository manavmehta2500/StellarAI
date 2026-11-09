"""Print one markdown row per held-out image: the reference caption and every profile's caption.

The training report quotes verbatim captions, and quotes are only worth anything if they are
really the same images for every model — otherwise a flattering example from one profile sits
next to an unlucky one from another. This renders the first N images of the shared held-out set
(seed 25261031, the same one ``compare_checkpoints.py`` scores) and captions each with every
checkpoint, greedy decoding, no cherry-picking.

    python tools/caption_table.py --count 4
    python tools/caption_table.py --count 6 --out /tmp/table.md
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from synth_data import TAG_VOCAB, render_sample                                  # noqa: E402
from vision_model import TIERS, load_weights, model_from_checkpoint, tokenize   # noqa: E402

EVAL_SEED = 20261028 + 5_000_003
PROFILES = ('celeron', 'basite', 'cerix')
MAX_CAPTION_TOKENS = 44


def load(profile: str):
    path = ROOT / 'vision_models' / profile / 'best.pt'
    if not path.exists():
        return None
    checkpoint = torch.load(path, map_location='cpu', weights_only=False)
    model, _ = model_from_checkpoint(checkpoint)
    load_weights(model, {k: v.float() for k, v in checkpoint['state_dict'].items()})
    model.eval()
    return model, checkpoint


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--count', type=int, default=4)
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()

    models = {p: load(p) for p in PROFILES}
    models = {p: m for p, m in models.items() if m}
    if not models:
        raise SystemExit('No checkpoints found under vision_models/*/best.pt')

    # Render at the largest input size the models use, then let each profile resize its own way.
    size = max(int(ck.get('image_size') or 128) for _, ck in models.values())
    rng = random.Random(EVAL_SEED)
    samples = [render_sample(rng, 'mixed', size) for _ in range(args.count)]

    lines = ['| Reference | ' + ' | '.join(p.title() for p in models) + ' |',
             '|---|' + '---|' * len(models)]
    for image, reference, _tags in samples:
        row = [reference]
        for profile, (model, checkpoint) in models.items():
            own = int(checkpoint.get('image_size') or TIERS[profile]['image_size'])
            scaled = image.resize((own, own)) if image.size != (own, own) else image
            array = np.array(scaled, dtype=np.uint8, copy=True)   # writable: torch needs it
            x = torch.from_numpy(array).unsqueeze(0).permute(0, 3, 1, 2).float().div_(255.0)
            text = model.generate(x, checkpoint['vocab'], max_tokens=MAX_CAPTION_TOKENS, beam_size=3)
            row.append(' '.join(tokenize(text)))
        lines.append('| ' + ' | '.join(row) + ' |')

    table = '\n'.join(lines)
    print(table)
    if args.out:
        args.out.write_text(table + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
