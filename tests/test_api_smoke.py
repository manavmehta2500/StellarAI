"""End-to-end smoke test of the loopback UI server.

Starts `web_ui.py` in a subprocess exactly as a user would, then talks to it over HTTP:
status, an ask without an image, an ask with a local image attachment, and offline search.
Skipped when torch is not installed, because the packaged model needs it.
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8788
BASE = f'http://127.0.0.1:{PORT}'

try:
    import torch  # noqa: F401
    from PIL import Image, ImageDraw
    HAVE_RUNTIME = True
except Exception:  # pragma: no cover
    HAVE_RUNTIME = False


def post(path: str, payload: dict, timeout: int = 180):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def wait_for_server(process: subprocess.Popen, seconds: float = 90):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if process.poll() is not None:
            out = process.stdout.read() if process.stdout else ''
            raise RuntimeError(f'server exited early: {out}')
        try:
            with urllib.request.urlopen(BASE + '/api/status', timeout=3) as response:
                return json.loads(response.read().decode('utf-8'))
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(0.5)
    raise RuntimeError('server did not become ready in time')


@unittest.skipUnless(HAVE_RUNTIME, 'torch and pillow are required')
class ApiSmokeTests(unittest.TestCase):
    process: subprocess.Popen | None = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, STELLAR_NO_OPEN='1', PYTHONPATH=str(ROOT), STELLAR_UI_PORT=str(PORT))
        cls.process = subprocess.Popen(
            [sys.executable, str(ROOT / 'web_ui.py')],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        cls.status = wait_for_server(cls.process)

    @classmethod
    def tearDownClass(cls):
        if cls.process and cls.process.poll() is None:
            cls.process.terminate()
            try:
                cls.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.process.kill()

    def test_status_exposes_product_and_three_models(self):
        self.assertEqual(self.status['product'], 'Stellar')
        self.assertEqual(set(self.status['vision']), {'celeron', 'basite', 'cerix'})
        self.assertEqual(len(self.status['vision_models']), 3)
        names = {model['name'] for model in self.status['vision_models']}
        self.assertEqual(names, {'Celeron 5.5', 'Basite 5.5', 'Cerix 5.5'})
        self.assertTrue(self.status['trained'])

    def test_ask_without_image(self):
        result = post('/api/ask', {'question': 'How do I split a list in Python?', 'profile': 'basite', 'effort': 'low'})
        self.assertIn('answer', result)
        self.assertTrue(result['answer'].strip())
        self.assertEqual(result['profile'], 'basite')

    def test_ask_with_local_image_never_calls_web_search(self):
        image = Image.new('RGB', (120, 90), (30, 32, 38))
        ImageDraw.Draw(image).rectangle((10, 10, 60, 50), fill=(200, 120, 80))
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        encoded = 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')
        result = post('/api/ask', {
            'question': 'What is in this image?',
            'profile': 'cerix',
            'effort': 'low',
            'web_search': False,
            'images': [{'name': 'blocks.png', 'type': 'image/png', 'data': encoded}],
        })
        self.assertTrue(result['vision'], 'vision checkpoint was not used for an attached image')
        self.assertFalse(result['searched_web'])
        self.assertIn('experimental', result['answer'].lower())

    def test_offline_search(self):
        result = post('/api/search', {'query': 'contrast and typography', 'kind': 'offline'})
        self.assertEqual(result['kind'], 'offline')
        self.assertIn('general_notes.md', result['result'])

    def test_unknown_endpoint_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            post('/api/nope', {'x': 1})
        self.assertEqual(caught.exception.code, 404)


if __name__ == '__main__':
    unittest.main()
