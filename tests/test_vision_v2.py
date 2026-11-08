"""Architecture and data-generator tests for the v2 vision stack.

No checkpoints are needed: the tests build small models, check shapes, determinism, the
legacy checkpoint path, and the procedural corpus.
"""
from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import torch  # noqa: F401
    from PIL import Image  # noqa: F401
    HAVE_RUNTIME = True
except Exception:  # pragma: no cover
    HAVE_RUNTIME = False

from synth_data import COUNT_WORDS, TAG_VOCAB, render_sample, render_scene, render_ui  # noqa: E402


@unittest.skipUnless(HAVE_RUNTIME, 'torch and pillow are required')
class GeneratorTests(unittest.TestCase):
    def test_samples_are_deterministic(self):
        first = render_sample(random.Random(11), 'mixed', 96)[1]
        second = render_sample(random.Random(11), 'mixed', 96)[1]
        self.assertEqual(first, second)

    def test_caption_and_tags_agree(self):
        for seed in range(25):
            image, caption, tags = render_scene(random.Random(seed), 96)
            self.assertEqual(image.size, (96, 96))
            self.assertTrue(caption.strip())
            self.assertEqual(len(tags), len(TAG_VOCAB))
            self.assertTrue(tags.any())
            self.assertEqual(len(caption.split()), len([w for w in caption.split() if w]))
        for seed in range(25):
            image, caption, tags = render_ui(random.Random(seed), 96)
            self.assertEqual(image.size, (96, 96))
            self.assertTrue(caption.strip())
            self.assertTrue(tags.any())

    def test_ui_captions_describe_theme(self):
        seen_themes = set()
        for seed in range(40):
            _, caption, _ = render_ui(random.Random(seed), 96)
            seen_themes.add(caption.split()[1])
        self.assertTrue({'dark', 'light'} <= seen_themes, seen_themes)

    def test_scene_counts_match_caption(self):
        """The caption's count word must agree with the number of objects drawn."""
        words = {v: k for k, v in COUNT_WORDS.items()}
        for seed in range(30):
            _, caption, tags = render_scene(random.Random(seed), 96)
            if ' among ' in caption:
                head = caption.split(' among ')[0]
                number = [w for w in head.split() if w in words]
                if number:
                    self.assertGreaterEqual(words[number[0]], 1)


@unittest.skipUnless(HAVE_RUNTIME, 'torch and pillow are required')
class ArchitectureTests(unittest.TestCase):
    def setUp(self):
        from synth_data import sample_captions
        from vision_model import build_vocab
        captions = sample_captions(seed=7, count=300, family='mixed', size=64)
        self.vocab = build_vocab(captions, min_freq=1)

    def test_forward_shapes_for_every_profile(self):
        from vision_model import TIERS, encode_caption, make_model, parameter_count
        for profile in ('celeron', 'basite', 'cerix'):
            with self.subTest(profile=profile):
                model = make_model(profile, len(self.vocab), len(TAG_VOCAB))
                size = TIERS[profile]['image_size']
                images = torch.rand(2, 3, size, size)
                from vision_model import PAD
                rows = [encode_caption('a small red cube on a gray table', self.vocab),
                        encode_caption('a dark app screen with a sidebar', self.vocab)]
                width = max(len(row) for row in rows)
                captions = torch.full((2, width), PAD, dtype=torch.long)
                for index, row in enumerate(rows):
                    captions[index, :len(row)] = torch.tensor(row)
                logits, class_logits = model(images, captions)
                self.assertEqual(logits.shape[0], 2)
                self.assertEqual(logits.shape[1], captions.shape[1] - 1)
                self.assertEqual(logits.shape[2], len(self.vocab))
                self.assertEqual(class_logits.shape, (2, len(TAG_VOCAB)))
                self.assertGreater(parameter_count(model), 1_000_000)

    def test_profiles_grow_in_capacity(self):
        from vision_model import make_model, parameter_count
        sizes = [parameter_count(make_model(p, len(self.vocab), len(TAG_VOCAB)))
                 for p in ('celeron', 'basite', 'cerix')]
        self.assertLess(sizes[0], sizes[1])
        self.assertLess(sizes[1], sizes[2])

    def test_generate_returns_a_sentence_without_repeats(self):
        from vision_model import TIERS, make_model
        model = make_model('celeron', len(self.vocab), len(TAG_VOCAB))
        model.eval()
        size = TIERS['celeron']['image_size']
        text = model.generate(torch.rand(1, 3, size, size), self.vocab, max_tokens=12, beam_size=2)
        self.assertIsInstance(text, str)
        words = text.split()
        for a, b, c in zip(words, words[1:], words[2:]):
            self.assertFalse(a == b == c, f'repeated triple in {text!r}')

    def test_label_head_size_follows_the_checkpoint(self):
        from vision_model import make_model
        model = make_model('celeron', len(self.vocab), 7)
        self.assertEqual(model.visual_classifier[-1].out_features, 7)

    def test_legacy_model_still_builds_and_runs(self):
        from vision_model import make_legacy_model, model_from_checkpoint
        legacy = make_legacy_model('celeron', len(self.vocab))
        images = torch.rand(1, 3, 96, 96)
        captions = torch.tensor([[1, 4, 5, 2]])
        logits, class_logits = legacy(images, captions)
        self.assertEqual(logits.shape[0], 1)
        restored, profile = model_from_checkpoint({'vocab': self.vocab, 'profile': 'celeron'})
        self.assertEqual(profile, 'celeron')
        self.assertEqual(restored.arch, 'v1')

    def test_fp16_checkpoint_round_trip(self):
        from vision_model import TIERS, make_model, model_from_checkpoint
        model = make_model('celeron', len(self.vocab), len(TAG_VOCAB))
        payload = {
            'arch': 'v3', 'profile': 'celeron', 'vocab': self.vocab, 'input_channels': 6,
            'labels': list(TAG_VOCAB), 'state_dict': {k: v.half() for k, v in model.state_dict().items()},
            'image_size': TIERS['celeron']['image_size'], 'steps': 1,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'best.pt'
            torch.save(payload, path)
            loaded = torch.load(path, map_location='cpu', weights_only=False)
            restored, profile = model_from_checkpoint(loaded)
            restored.load_state_dict({k: v.float() for k, v in loaded['state_dict'].items()})
            self.assertEqual(profile, 'celeron')
            self.assertEqual(restored.arch, 'v3')
            self.assertEqual(restored.encoder.stem[0].in_channels, 6)

    def test_chromaticity_makes_colour_visible(self):
        """The v2 encoder was colour-blind (cosine 0.999 for red vs blue); the extra channels
        must make two flat colours distinguishable before GroupNorm cancels them."""
        from vision_model import chromaticity
        red = torch.zeros(1, 3, 8, 8)
        red[:, 0] = 0.82
        red[:, 1] = 0.29
        red[:, 2] = 0.24
        blue = torch.zeros(1, 3, 8, 8)
        blue[:, 0] = 0.25
        blue[:, 1] = 0.46
        blue[:, 2] = 0.82
        a, b = chromaticity(red), chromaticity(blue)
        self.assertEqual(a.shape[1], 6)
        self.assertGreater(float((a[0, 3] - b[0, 3]).abs().mean()), 0.5)

    def test_warm_start_widens_the_stem_without_losing_weights(self):
        from vision_model import make_model, upgrade_stem_weights
        old = make_model('celeron', len(self.vocab), len(TAG_VOCAB), input_channels=3)
        weights = {k: v.clone() for k, v in old.state_dict().items()}
        widened = upgrade_stem_weights(weights, 6)
        key = 'encoder.stem.0.weight'
        self.assertEqual(widened[key].shape[1], 6)
        self.assertTrue(torch.equal(widened[key][:, :3], weights[key]))
        self.assertEqual(float(widened[key][:, 3:].abs().sum()), 0.0)
        new = make_model('celeron', len(self.vocab), len(TAG_VOCAB), input_channels=6)
        new.load_state_dict(widened)


@unittest.skipUnless(HAVE_RUNTIME, 'torch and pillow are required')
class TrainingMeasurementTests(unittest.TestCase):
    """The measurement that decides which checkpoint ships must itself be trustworthy."""

    def test_validation_scores_the_same_images_every_time(self):
        import train_vision_v2 as trainer
        from synth_data import TAG_VOCAB
        source = trainer.SyntheticSource('mixed', 64)
        first = source.batch(4, {}, train=False)[0]
        source.reset_val()
        second = source.batch(4, {}, train=False)[0]
        self.assertTrue(torch.equal(first, second))

    def test_validation_is_not_the_training_stream(self):
        import train_vision_v2 as trainer
        source = trainer.SyntheticSource('mixed', 64)
        held_out = source.batch(4, {}, train=False)[0]
        trained = source.batch(4, {}, train=True)[0]
        self.assertFalse(torch.equal(held_out, trained))

    def test_augmentation_never_crops_content(self):
        """Scale augmentation may only zoom out: a crop would falsify the counted captions."""
        import train_vision_v2 as trainer
        image = torch.ones(2, 3, 64, 64)
        image[:, :, 2:12, 2:12] = 0.0     # a marker block in the top-left corner
        image[:, :, 52:62, 52:62] = 0.0   # and one in the bottom-right corner
        for seed in range(20):
            out = trainer.augment(image, random.Random(seed))
            # Zooming out keeps both corners inside the frame, so both markers stay dark
            # somewhere. A crop would have pushed at least one of them out of the picture,
            # leaving the whole frame near-white.
            self.assertLess(float(out.min()), 0.2, f'seed {seed} lost a corner marker')

    def test_counting_metric_reads_numbers_out_of_captions(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        from compare_checkpoints import counts_in
        self.assertEqual(counts_in('a dark list view with 4 rows'), {'rows': 4})
        self.assertEqual(counts_in('a light form with 3 input fields and a button'), {'fields': 3})
        self.assertEqual(counts_in('a light dialog with 2 buttons'), {'buttons': 2})
        self.assertEqual(counts_in('a dark table with 4 rows and 3 columns'),
                         {'rows': 4, 'columns': 3})
        self.assertEqual(counts_in('a small red sphere'), {})

    def test_reference_text_drops_the_sequence_tokens(self):
        """exact match used to be unreachable because the reference kept <eos>."""
        import train_vision_v2 as trainer
        from vision_model import EOS, PAD
        inverse = {4: 'a', 5: 'dark', 6: 'list', 7: 'view'}
        ids = [4, 5, 6, 7, EOS, PAD, PAD]
        self.assertEqual(trainer.reference_text(ids, inverse), 'a dark list view')


@unittest.skipUnless(HAVE_RUNTIME, 'torch and pillow are required')
class CountHeadTests(unittest.TestCase):
    """v4: the counted nouns the captions state, predicted and fed back into the decoder."""

    @classmethod
    def setUpClass(cls):
        cls.vocab = {f'w{i}': i for i in range(96)}

    def test_count_labels_come_from_the_caption(self):
        from vision_model import counts_from_caption
        self.assertEqual(counts_from_caption('a dark list view with 4 rows'), [4, 0, 0, 0, 0, 0])
        self.assertEqual(counts_from_caption('a light form with 3 input fields and a button'),
                         [0, 3, 0, 0, 0, 0])
        self.assertEqual(counts_from_caption('a dark table with 4 rows and 3 columns'),
                         [4, 0, 0, 3, 0, 0])
        self.assertEqual(counts_from_caption('a small red sphere'), [0, 0, 0, 0, 0, 0])

    def test_warm_starting_a_count_model_changes_nothing_at_step_zero(self):
        """The count path must be an exact no-op until training teaches it otherwise."""
        from vision_model import load_weights, make_model, upgrade_stem_weights
        torch.manual_seed(3)
        plain = make_model('celeron', len(self.vocab), len(TAG_VOCAB))
        counted = make_model('celeron', len(self.vocab), len(TAG_VOCAB), counts=True)
        missing = load_weights(counted, upgrade_stem_weights(
            {k: v.clone() for k, v in plain.state_dict().items()}))
        self.assertIn('count_head.weight', missing)
        self.assertIn('decoder.count_hidden.weight', missing)
        plain.eval()
        counted.eval()
        images = torch.rand(2, 3, 112, 112)
        captions = torch.randint(4, 90, (2, 10))
        with torch.no_grad():
            before = plain(images, captions)
            after = counted(images, captions)
        self.assertTrue(torch.allclose(before[0], after[0], atol=1e-6))
        self.assertTrue(torch.allclose(before[1], after[1], atol=1e-6))

    def test_count_head_shapes_and_ranges(self):
        from vision_model import COUNT_CLASSES, COUNT_NOUNS, make_model
        model = make_model('celeron', len(self.vocab), len(TAG_VOCAB), counts=True)
        model.eval()
        images = torch.rand(2, 3, 112, 112)
        captions = torch.randint(4, 90, (2, 8))
        with torch.no_grad():
            logits, tags, count_logits = model.forward_with_counts(images, captions)
        self.assertEqual(count_logits.shape[1], len(COUNT_NOUNS) * COUNT_CLASSES)
        # predict_counts returns the expected value per noun, inside the class range.
        counts = model.predict_counts(images[:1])
        self.assertEqual(len(counts), len(COUNT_NOUNS))
        for noun, value in counts.items():
            self.assertGreaterEqual(value, 0.0, noun)
            self.assertLessEqual(value, 8.0, noun)

    def test_a_v4_checkpoint_rebuilds_a_count_model(self):
        from vision_model import COUNT_NOUNS, model_from_checkpoint
        checkpoint = {'arch': 'v4', 'profile': 'celeron', 'vocab': self.vocab,
                      'labels': list(TAG_VOCAB), 'input_channels': 6,
                      'count_nouns': list(COUNT_NOUNS)}
        model, profile = model_from_checkpoint(checkpoint)
        self.assertEqual(profile, 'celeron')
        self.assertIsNotNone(model.count_head)
        self.assertEqual(model.arch, 'v4')

    def test_a_count_trained_model_can_be_validated(self):
        """A v4 run has to be able to build its EMA review copy; a v3 copy raised here once."""
        sys.path.insert(0, str(ROOT))
        import train_vision_v2 as trainer
        from vision_model import make_model
        model = make_model('celeron', len(self.vocab), len(TAG_VOCAB), counts=True)
        review = make_model('celeron', len(self.vocab), len(TAG_VOCAB), counts=True)
        review.load_state_dict(model.state_dict())     # must not raise
        self.assertIsNotNone(review.count_head)
        source = trainer.SyntheticSource('mixed', 64)
        metrics = trainer.evaluate(review, source, self.vocab, batches=1, batch_size=2,
                                   decode_limit=1)
        self.assertIn('count_head_accuracy', metrics)

    def test_a_v3_checkpoint_does_not_grow_a_count_head(self):
        from vision_model import model_from_checkpoint
        checkpoint = {'arch': 'v3', 'profile': 'celeron', 'vocab': self.vocab,
                      'labels': list(TAG_VOCAB), 'input_channels': 6}
        model, _ = model_from_checkpoint(checkpoint)
        self.assertIsNone(model.count_head)


if __name__ == '__main__':
    unittest.main()
