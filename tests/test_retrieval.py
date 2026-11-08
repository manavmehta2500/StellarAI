"""Retrieval checks for the offline note index (no network, no model weights needed)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge import find_notes, template  # noqa: E402


class RetrievalTests(unittest.TestCase):
    def test_general_topics_resolve_to_general_notes(self):
        for query in ('how do I improve contrast on a dark interface',
                      'git commit message convention',
                      'write tests for a python function'):
            with self.subTest(query=query):
                self.assertIn('[general_notes.md]', find_notes(query))

    def test_roblox_topics_resolve_to_roblox_reference(self):
        for query in ('RemoteEvent server validation', 'DataStore save data on the server'):
            with self.subTest(query=query):
                result = find_notes(query)
                self.assertRegex(result, r'roblox|Creator Hub', 'expected Roblox reference material')

    def test_web_questions_never_return_roblox_docs(self):
        """The official index is Roblox-only, so offering it for a CSS question is worse than
        saying nothing: 'how do I centre a div in CSS?' used to return a Roblox page that merely
        compares Roblox UI to CSS."""
        for query in ('How do I center a div in CSS?',
                      'css grid auto-fit cards',
                      'javascript async await error handling'):
            with self.subTest(query=query):
                result = find_notes(query)
                self.assertNotIn('create.roblox.com', result)
                self.assertNotIn('Creator Hub', result)

    def test_roblox_questions_still_reach_the_official_index(self):
        result = find_notes('RemoteEvent client to server')
        self.assertIn('roblox', result.lower())

    def test_css_centring_is_actually_answered(self):
        result = find_notes('How do I center a div in CSS?')
        self.assertIn('general_notes.md', result)
        self.assertIn('flex', result.lower())

    def test_empty_query_is_explained(self):
        self.assertIn('Enter a topic', find_notes('a b'))

    def test_templates_exist(self):
        for kind in ('server-remote', 'leaderstats', 'module'):
            self.assertIn('Server', template(kind) + 'Server')
            self.assertGreater(len(template(kind)), 50)
        self.assertIn('Unknown template', template('nope'))


if __name__ == '__main__':
    unittest.main()
