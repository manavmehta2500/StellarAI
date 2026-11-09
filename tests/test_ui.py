"""Static checks for the Stellar UI shell.

These run without a browser: they parse the HTML, confirm the document is balanced,
check the branding, and confirm the inline script parses as JavaScript when Node is
available.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / 'ui' / 'index.html'
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
        'param', 'source', 'track', 'wbr'}


class Balance(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.errors.append(f'unexpected closing </{tag}>')
            return
        if self.stack[-1] != tag:
            self.errors.append(f'closing </{tag}> while <{self.stack[-1]}> was open')
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
            return
        self.stack.pop()


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding='utf-8')

    def test_document_is_balanced(self):
        parser = Balance()
        parser.feed(self.html)
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [], f'unclosed tags: {parser.stack}')

    def test_branding_is_stellar(self):
        self.assertTrue('<title>Stellar · Local AI</title>' in self.html)
        self.assertTrue('<div class="brandname">Stellar</div>' in self.html)
        self.assertTrue('id="userLine"' in self.html)
        self.assertTrue('Local · Free' in self.html)
        self.assertNotRegex(self.html, r'\bStella\b')

    def test_server_product_names(self):
        web = (ROOT / 'web_ui.py').read_text(encoding='utf-8')
        mcp = (ROOT / 'mcp_server.py').read_text(encoding='utf-8')
        self.assertIn("PRODUCT='Stellar'", web)
        self.assertIn("PRODUCT = 'Stellar'", mcp)
        self.assertIn('FastMCP(PRODUCT)', mcp)

    def test_product_scope_is_not_roblox_only(self):
        self.assertIn('coding, design, and understanding', self.html)
        self.assertIn('Everything runs on this machine', self.html)

    def test_model_names_are_preserved(self):
        for name in ('Celeron 5.5', 'Basite 5.5', 'Cerix 5.5'):
            self.assertIn(name, self.html)

    def test_reference_layout_pieces(self):
        for marker in ('class="welcomeTitle"', 'class="sun"', 'class="suggestions"',
                       "bubble.className='userBubble'", "foot.className='assistantFoot'",
                       'id="quickAttach"', 'id="openModels"', 'class="planPill"',
                       'id="userLine"'):
            with self.subTest(marker=marker):
                self.assertTrue(marker in self.html, f'missing {marker}')

    def test_suggestion_prompts_start_a_request(self):
        prompts = re.findall(r'data-prompt="([^"]+)"', self.html)
        self.assertGreaterEqual(len(prompts), 4)
        for prompt in prompts:
            self.assertTrue(prompt.strip(), 'empty suggestion prompt')
            self.assertNotIn('"', prompt)
        self.assertIn("$$('.suggestion[data-prompt]')", self.html)

    def test_inline_script_parses(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is not installed')
        scripts = re.findall(r'<script>(.*?)</script>', self.html, flags=re.S)
        self.assertTrue(scripts, 'no inline script found')
        with tempfile.TemporaryDirectory() as tmp:
            for index, source in enumerate(scripts):
                path = Path(tmp) / f'script{index}.js'
                path.write_text(source, encoding='utf-8')
                proc = subprocess.run([node, '--check', str(path)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == '__main__':
    unittest.main()
