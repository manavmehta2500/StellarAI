"""Local inference for the independent scratch-trained Stellar vision checkpoints.

Supports both architectures: v2 (current) and v1 (older checkpoints), chosen by the
``arch`` field stored inside each ``best.pt``. Loading is cached per profile because the
models are small; the first call pays the load cost.

Nothing here touches the network. An image passed in is decoded, resized to the profile's
trained input size, and captioned in this process.
"""
from __future__ import annotations

import base64
import io
import os
import sys
import threading
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageFile

from vision_model import VISUAL_CLASSES, load_weights, model_from_checkpoint

ROOT = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
VISION_DIR = ROOT / 'vision_models'
PROFILES = ('celeron', 'basite', 'cerix')

_CACHE: dict[str, tuple] = {}
_LOCK = threading.Lock()
_THREADS_SET = False
ImageFile.LOAD_TRUNCATED_IMAGES = True


def normalise_profile(profile) -> str:
    """Map a display name, alias, or unknown value onto one of the three real profiles."""
    name = str(profile or '').strip().lower()
    for suffix in ('5.5', '5_5'):
        name = name.replace(suffix, '')
    name = name.strip().replace(' ', '').replace('-', '')
    if name == 'celer':
        name = 'celeron'
    return name if name in PROFILES else 'basite'


def vision_status() -> dict[str, bool]:
    return {p: (VISION_DIR / p / 'best.pt').exists() for p in PROFILES}


def checkpoint_info(profile: str) -> dict:
    """Cheap metadata read used by /api/status without loading the weights twice."""
    profile = normalise_profile(profile)
    path = VISION_DIR / profile / 'best.pt'
    if not path.exists():
        return {'ready': False, 'profile': profile}
    try:
        meta = torch.load(path, map_location='cpu', weights_only=False)
        metrics = meta.get('metrics', {}) or {}
        return {
            'ready': True,
            'profile': profile,
            'arch': meta.get('arch', 'v1'),
            'steps': int(meta.get('trained_steps', meta.get('steps', 0)) or 0),
            'params': int(sum(v.numel() for v in meta['state_dict'].values())),
            'image_size': int(meta.get('image_size', 96)),
            'data': meta.get('data', 'vizwiz'),
            'token_accuracy': metrics.get('token_accuracy'),
            'tag_f1': metrics.get('tag_f1'),
            'caption_loss': metrics.get('caption_loss', meta.get('val_loss')),
        }
    except Exception as exc:  # a corrupt checkpoint must not take the app down
        return {'ready': False, 'profile': profile, 'error': str(exc)}


_INFO_CACHE: dict[str, tuple[float, dict]] = {}


def cached_info(profile: str) -> dict:
    """Checkpoint metadata for the status endpoint, reread only when the file changes."""
    profile = normalise_profile(profile)
    path = VISION_DIR / profile / 'best.pt'
    if not path.exists():
        return {'ready': False, 'profile': profile}
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return {'ready': False, 'profile': profile}
    hit = _INFO_CACHE.get(profile)
    if hit and hit[0] == stamp:
        return hit[1]
    info = checkpoint_info(profile)
    _INFO_CACHE[profile] = (stamp, info)
    return info


def _load(profile: str):
    global _THREADS_SET
    profile = normalise_profile(profile)
    with _LOCK:
        if profile in _CACHE:
            return _CACHE[profile]
        path = VISION_DIR / profile / 'best.pt'
        if not path.exists():
            return None
        if not _THREADS_SET:
            cores = os.cpu_count() or 1
            torch.set_num_threads(1 if cores <= 2 else min(2, cores - 1))
            _THREADS_SET = True
        checkpoint = torch.load(path, map_location='cpu', weights_only=False)
        model, real_profile = model_from_checkpoint(checkpoint, fallback_profile=profile)
        weights = {k: v.float() for k, v in checkpoint['state_dict'].items()}
        # Old v1 checkpoints (archived under vision_models/v1) predate the multi-label head,
        # so load leniently and simply skip tag guesses when that head has no weight.
        model.has_tag_head = any(k.startswith('visual_classifier.') for k in weights)
        if model.has_tag_head:
            load_weights(model, weights)   # tolerates modules added after the checkpoint
        else:
            model.load_state_dict(weights, strict=False)
        model.eval()
        vocab = checkpoint['vocab']
        labels = list(checkpoint.get('labels') or checkpoint.get('visual_classes') or VISUAL_CLASSES)
        size = int(checkpoint.get('image_size', 96))
        _CACHE[profile] = (model, vocab, size, checkpoint, labels, real_profile)
        return _CACHE[profile]


def caption_image_data(profile: str, encoded: str):
    """Caption a base64 or data-URL image with the requested profile.

    Returns ``None`` when no checkpoint is installed, the image cannot be decoded, or the
    model produces neither a sentence nor any confident tag.
    """
    profile = normalise_profile(profile)
    loaded = _load(profile)
    if loaded is None:
        return None
    model, vocab, size, checkpoint, labels, real_profile = loaded
    if ',' in encoded[:128]:
        encoded = encoded.split(',', 1)[1]
    raw = base64.b64decode(encoded, validate=False)
    with Image.open(io.BytesIO(raw)) as image:
        image = image.convert('RGB').resize((size, size), Image.Resampling.BILINEAR)
        array = np.asarray(image, dtype=np.uint8)
    x = torch.from_numpy(array.copy()).permute(2, 0, 1).unsqueeze(0).float().div_(255.0)
    with torch.inference_mode():
        text = model.generate(x, vocab, max_tokens=40, beam_size=3)
        tags = []
        if getattr(model, 'has_tag_head', True):
            tags = model.predict_visual_labels(x, labels=labels, max_labels=6,
                                               threshold=0.35 if checkpoint.get('arch') == 'v2' else 0.12)
    if not text and not tags:
        return None
    metrics = checkpoint.get('metrics', {}) or {}
    return {
        'caption': text,
        'visual_tags': tags,
        'profile': real_profile,
        'arch': checkpoint.get('arch', 'v1'),
        'epoch': int(checkpoint.get('epoch', 0)),
        'steps': int(checkpoint.get('steps', 0)),
        'val_loss': float(checkpoint.get('val_loss', metrics.get('caption_loss', 0.0)) or 0.0),
        'token_accuracy': metrics.get('token_accuracy'),
        'tag_f1': metrics.get('tag_f1'),
        'dataset': checkpoint.get('data', checkpoint.get('dataset', 'unknown')),
    }
