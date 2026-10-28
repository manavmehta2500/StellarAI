"""Vision pipeline checks: the three profiles must load independently and caption locally.

The images used here are synthetic colour blocks generated in the test, so no user photo
or dataset image is required. These tests assert the pipeline works, not that the
captions are accurate.
"""
from __future__ import annotations

import base64
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from PIL import Image, ImageDraw
    import torch  # noqa: F401
    HAVE_RUNTIME = True
except Exception:  # pragma: no cover - environment without torch
    HAVE_RUNTIME = False

from vision_inference import caption_image_data, vision_status  # noqa: E402


def sample_image_bytes() -> bytes:
    image = Image.new('RGB', (160, 120), (32, 34, 40))
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 12, 78, 68), fill=(210, 120, 70))
    draw.ellipse((90, 30, 150, 100), fill=(90, 150, 220))
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


@unittest.skipUnless(HAVE_RUNTIME, 'torch and pillow are required')
class VisionTests(unittest.TestCase):
    def test_three_profiles_are_reported(self):
        status = vision_status()
        self.assertEqual(set(status), {'celeron', 'basite', 'cerix'})
        for profile, ready in status.items():
            self.assertTrue(ready, f'{profile} checkpoint is missing')

    def test_each_profile_captions_locally(self):
        encoded = base64.b64encode(sample_image_bytes()).decode('ascii')
        for profile in ('celeron', 'basite', 'cerix'):
            with self.subTest(profile=profile):
                result = caption_image_data(profile, 'data:image/png;base64,' + encoded)
                self.assertIsNotNone(result, f'{profile} returned nothing')
                self.assertEqual(result['profile'], profile)
                self.assertIsInstance(result['caption'], str)
                self.assertIsInstance(result['visual_tags'], list)
                for tag in result['visual_tags']:
                    self.assertIn('label', tag)

    def test_profiles_are_separate_checkpoints(self):
        paths = {p: (ROOT / 'vision_models' / p / 'best.pt') for p in ('celeron', 'basite', 'cerix')}
        sizes = {p: path.stat().st_size for p, path in paths.items()}
        self.assertEqual(len(set(sizes.values())), 3, f'checkpoints are not distinct: {sizes}')

    def test_unknown_profile_falls_back_safely(self):
        encoded = base64.b64encode(sample_image_bytes()).decode('ascii')
        result = caption_image_data('not-a-profile', encoded)
        self.assertIsNotNone(result)
        self.assertIn(result['profile'], {'basite', 'cerix'})


if __name__ == '__main__':
    unittest.main()
