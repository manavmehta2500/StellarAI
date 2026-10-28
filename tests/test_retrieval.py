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

    def test_empty_query_is_explained(self):
        self.assertIn('Enter a topic', find_notes('a b'))

    def test_templates_exist(self):
        for kind in ('server-remote', 'leaderstats', 'module'):
            self.assertIn('Server', template(kind) + 'Server')
            self.assertGreater(len(template(kind)), 50)
        self.assertIn('Unknown template', template('nope'))


if __name__ == '__main__':
    unittest.main()
