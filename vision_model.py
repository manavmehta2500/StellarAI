"""Scratch-initialized vision captioners for the Stellar profiles (architecture v2).

No pretrained vision or language weights are loaded, and nothing is downloaded. Everything
here is defined locally and initialized from random values.

v2 architecture, per profile:

    image ──► stem conv ──► 4 residual stages (SE channel attention, GroupNorm, GELU)
          ──► spatial token grid (e.g. 5x5)
          ──► caption decoder: token embedding + 2-layer GRU + multi-head attention over
              the token grid, with an attention-coverage feature so the decoder does not
              stare at one patch for the whole sentence
          ──► output projection (tied-ish residual MLP)
          └──► auxiliary multi-label visual classifier (62 weak classes)

The v1 class is kept so older checkpoints still load; new checkpoints carry
``arch = "v2"`` and the inference layer dispatches on that field.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Iterable

import torch
import torch.nn.functional as F
from torch import nn

PAD, BOS, EOS, UNK = 0, 1, 2, 3
LENGTH_ALPHA = 1.0
MIN_DECODE_TOKENS = 4

VISUAL_CLASSES = (
    'person', 'hand', 'table', 'bottle', 'box', 'can', 'package', 'food', 'label', 'screen',
    'text', 'computer', 'phone', 'cup', 'bag', 'shirt', 'floor', 'wall', 'desk', 'book',
    'keyboard', 'laptop', 'glass', 'device', 'product', 'dog', 'cat', 'car', 'chair', 'bed',
    'room', 'kitchen', 'water', 'card', 'container', 'button', 'paper', 'plant', 'flower',
    'sign', 'receipt', 'remote', 'television', 'monitor', 'shoe', 'clothing', 'medicine',
    'drawer', 'refrigerator', 'fish', 'meat', 'chicken', 'bread', 'fruit', 'window', 'shelf',
    'coffee', 'soap', 'drink', 'toy', 'counter', 'cupboard',
)

TOKEN_RE = re.compile(r"[a-z0-9]+(?:['’-][a-z0-9]+)*|[^\w\s]", re.IGNORECASE)

# Profile sizing. ``image_size`` is what the model is trained and evaluated at; wider
# profiles read larger inputs because they have the capacity (and CPU cost) to do so.
TIERS = {
    'celeron': {
        'stem': 40, 'channels': (56, 80, 112, 144), 'blocks': (1, 1, 2, 2),
        'embed': 160, 'hidden': 224, 'heads': 4, 'image_size': 112,
        'dropout': 0.10, 'max_epochs': 6, 'lr': 2.0e-3,
    },
    'basite': {
        'stem': 56, 'channels': (72, 104, 144, 192), 'blocks': (2, 2, 2, 2),
        'embed': 224, 'hidden': 320, 'heads': 4, 'image_size': 128,
        'dropout': 0.12, 'max_epochs': 12, 'lr': 1.6e-3,
    },
    'cerix': {
        'stem': 72, 'channels': (96, 136, 184, 240), 'blocks': (2, 3, 3, 3),
        'embed': 288, 'hidden': 416, 'heads': 8, 'image_size': 144,
        'dropout': 0.14, 'max_epochs': 40, 'lr': 1.3e-3,
    },
}
PROFILE_ORDER = ('celeron', 'basite', 'cerix')


# --------------------------------------------------------------------------------------
# Vocabulary helpers (shared by v1 and v2)
# --------------------------------------------------------------------------------------

def tokenize(text: str) -> list[str]:
    return [x.lower() for x in TOKEN_RE.findall(text)][:48]


def build_vocab(captions: Iterable[str], min_freq: int = 1, max_size: int = 7000) -> dict[str, int]:
    counts = Counter(tok for text in captions for tok in tokenize(text))
    words = [w for w, c in counts.most_common(max_size - 4) if c >= min_freq]
    return {'<pad>': PAD, '<bos>': BOS, '<eos>': EOS, '<unk>': UNK, **{w: i + 4 for i, w in enumerate(words)}}


def encode_caption(text: str, vocab: dict[str, int], max_len: int = 44) -> list[int]:
    ids = [BOS] + [vocab.get(t, UNK) for t in tokenize(text)[:max_len - 2]] + [EOS]
    return ids


# --------------------------------------------------------------------------------------
# Shared building blocks
# --------------------------------------------------------------------------------------

def _group_norm(channels: int) -> nn.GroupNorm:
    groups = 8
    while groups > 1 and channels % groups:
        groups //= 2
    return nn.GroupNorm(groups, channels)


def _repeats(ids: list[int], index: int) -> bool:
    """Anti-loop guard for decoding: never repeat a three-gram.

    A tiny captioner trained from scratch will otherwise emit "a small a a cylinder a a
    cylinder" forever; blocking exact loops is cheaper than training the habit away. Single
    repeated words stay allowed (they are frequent and usually harmless), and are instead
    penalised in the log-probabilities.
    """
    if len(ids) >= 2:
        triple = (ids[-2], ids[-1], index)
        return any((ids[i], ids[i + 1], ids[i + 2]) == triple for i in range(len(ids) - 2))
    return False


class SEBlock(nn.Module):
    """Squeeze-and-excitation channel attention."""

    def __init__(self, channels: int, reduction: int = 4):
        super().__init__()
        hidden = max(8, channels // reduction)
        self.fc1 = nn.Conv2d(channels, hidden, 1)
        self.fc2 = nn.Conv2d(hidden, channels, 1)

    def forward(self, x):
        scale = x.mean(dim=(2, 3), keepdim=True)
        scale = torch.sigmoid(self.fc2(F.gelu(self.fc1(scale))))
        return x * scale


class ResidualBlock(nn.Module):
    def __init__(self, channels: int, dropout: float = 0.0):
        super().__init__()
        self.conv1 = nn.Conv2d(channels, channels, 3, padding=1, bias=False)
        self.norm1 = _group_norm(channels)
        self.conv2 = nn.Conv2d(channels, channels, 3, padding=1, bias=False)
        self.norm2 = _group_norm(channels)
        self.se = SEBlock(channels)
        self.drop = nn.Dropout2d(dropout) if dropout > 0 else nn.Identity()

    def forward(self, x):
        y = self.conv1(x)
        y = F.gelu(self.norm1(y))
        y = self.drop(y)
        y = self.conv2(y)
        y = self.se(self.norm2(y))
        return F.gelu(x + y)


class Downsample(nn.Module):
    def __init__(self, cin: int, cout: int):
        super().__init__()
        self.conv = nn.Conv2d(cin, cout, 3, stride=2, padding=1, bias=False)
        self.norm = _group_norm(cout)
        self.skip = nn.Conv2d(cin, cout, 1, stride=2, bias=False)

    def forward(self, x):
        return F.gelu(self.norm(self.conv(x)) + self.skip(x))


# --------------------------------------------------------------------------------------
# v2 model
# --------------------------------------------------------------------------------------

def chromaticity(x):
    """Append colour-opponent channels that GroupNorm cannot normalise away.

    GroupNorm computes statistics over the whole feature map, so a large uniformly coloured
    region — exactly what an object is — has its colour subtracted out. Measured on the v2
    encoder, a flat red image and a flat blue image gave features with cosine similarity 0.999:
    the model was effectively colour-blind, which is why captions named the wrong colour almost
    every time.

    Normalised chromaticity (r/(r+g+b), g/(r+g+b)) plus a saturation-like term keeps hue as a
    *spatial pattern* — object versus background — which survives normalisation. Input stays
    ordinary RGB; the extra channels are computed here, so no dataset change is needed.
    """
    total = x.sum(dim=1, keepdim=True).clamp_min(1e-4)
    red = (x[:, 0:1] / total - 1 / 3).mul(3.0)
    green = (x[:, 1:2] / total - 1 / 3).mul(3.0)
    chroma = x.amax(dim=1, keepdim=True) - x.amin(dim=1, keepdim=True)
    return torch.cat([x, red, green, chroma], dim=1)


PALETTE = (
    ('gray', (150, 156, 164)), ('red', (208, 74, 62)), ('blue', (64, 118, 208)),
    ('green', (86, 168, 96)), ('yellow', (222, 190, 70)), ('purple', (146, 96, 196)),
    ('cyan', (86, 186, 200)), ('brown', (150, 106, 70)),
)
COLOUR_DIM = len(PALETTE) + 3 + 3 + 1   # soft histogram, mean chroma, mean rgb, saturation


def colour_features(x):
    """A 15-number colour summary that no normalisation layer can erase.

    Two problems made the v2 models colour-blind. GroupNorm removes global colour (a flat red
    image and a flat blue image gave cosine 0.999 features), and even with chromaticity inputs
    the caption path has to discover colour through a dozen layers. This summary is computed
    directly from the pixels — saturation-weighted chromaticity, a soft match against the eight
    palette colours the captions use, plus mean RGB and saturation — and is appended to the
    encoder output as one extra spatial cell, so both the decoder and the tag head read it
    immediately.
    """
    total = x.sum(dim=1, keepdim=True).clamp_min(1e-4)
    chroma = x / total
    saturation = x.amax(dim=1, keepdim=True) - x.amin(dim=1, keepdim=True)
    weight = saturation.clamp_min(1e-3)
    mean_chroma = (chroma * weight).sum(dim=(2, 3)) / weight.sum(dim=(2, 3)).clamp_min(1e-6)
    palette = x.new_tensor([[c / sum(rgb) for c in rgb] for _name, rgb in PALETTE])
    distance = ((mean_chroma.unsqueeze(1) - palette.unsqueeze(0)) ** 2).sum(dim=-1)
    histogram = torch.softmax(-distance / 0.01, dim=-1)
    mean_rgb = x.mean(dim=(2, 3))
    mean_saturation = saturation.mean(dim=(2, 3))
    return torch.cat([histogram, mean_chroma, mean_rgb, mean_saturation], dim=-1)


# --------------------------------------------------------------------------------------
# v4: counted nouns
# --------------------------------------------------------------------------------------
# The captions count six things, and "3 input fields" for a four-field form was the single
# most common concrete error in v3. A number is an attribute that must be bound to a noun, the
# same problem colour had, and v3 showed that an image model benefits from being handed a
# summary instead of having to discover it through a dozen layers. So the counts become a
# first-class supervised output: a small head predicts, for each counted noun, how many of it
# the image contains (0 = the noun is not in the caption). The *expected* count under that
# softmax is then injected into the decoder's initial state, which makes the prediction part of
# the caption path rather than a diagnostic bolted on the side.
COUNT_NOUNS = ('rows', 'fields', 'buttons', 'columns', 'toggles', 'cards')
MAX_COUNT = 8
COUNT_CLASSES = MAX_COUNT + 1            # 0 means "this noun is not in the caption"
COUNT_DIM = len(COUNT_NOUNS) * COUNT_CLASSES

# The renderer's wording, mapped to the noun index above. "input field" is matched before
# "fields" so a form is not double counted.
COUNT_PATTERNS = (
    ('fields', r'input fields?'),
    ('rows', r'rows?'),
    ('buttons', r'buttons?'),
    ('columns', r'columns?'),
    ('toggles', r'toggles?'),
    ('cards', r'cards?'),
)


def counts_from_caption(text: str) -> list[int]:
    """Read every count out of a caption, using the renderer's own numbers.

    The captions are generated from the renderer's facts, so parsing "4 rows" out of one is an
    exact label rather than a guess. A noun that is not mentioned becomes 0.
    """
    lowered = text.lower()
    found = [0] * len(COUNT_NOUNS)
    for index, noun in enumerate(COUNT_NOUNS):
        pattern = dict(COUNT_PATTERNS)[noun]
        match = re.search(r'\b(\d+)\s+' + pattern, lowered)
        if match:
            found[index] = min(MAX_COUNT, int(match.group(1)))
    return found


class VisionEncoderV2(nn.Module):
    def __init__(self, stem: int, channels: tuple[int, ...], blocks: tuple[int, ...], dropout: float,
                 input_channels: int = 6):
        super().__init__()
        self.input_channels = input_channels
        self.stem = nn.Sequential(
            nn.Conv2d(input_channels, stem, 3, padding=1, bias=False), _group_norm(stem), nn.GELU(),
            nn.Conv2d(stem, stem, 3, padding=1, bias=False), _group_norm(stem), nn.GELU(),
        )
        stages = []
        cin = stem
        for cout, depth in zip(channels, blocks):
            stages.append(Downsample(cin, cout))
            stages.extend(ResidualBlock(cout, dropout) for _ in range(depth))
            cin = cout
        self.stages = nn.Sequential(*stages)
        self.out_channels = cin
        # Final 1x1 mixing so the decoder sees a compact, learned feature space.
        self.project = nn.Sequential(nn.Conv2d(cin, cin, 1, bias=False), _group_norm(cin), nn.GELU())
        # Colour summary injected as one extra spatial cell (see colour_features).
        self.colour_proj = nn.Linear(COLOUR_DIM, cin)
        nn.init.normal_(self.colour_proj.weight, std=0.05)
        nn.init.zeros_(self.colour_proj.bias)

    def forward(self, x):
        colour = self.colour_proj(colour_features(x))
        if self.input_channels > x.shape[1]:
            x = chromaticity(x)
        x = self.stem(x)
        x = self.stages(x)
        x = self.project(x)
        # One extra column of cells, every row carrying the same colour summary, so the token
        # grid, the attention keys and the pooled mean all see it.
        cell = colour.unsqueeze(-1).unsqueeze(-1).expand(-1, -1, x.shape[2], 1)
        return torch.cat([x, cell], dim=3)  # B, C, H, W+1


class AttentiveDecoderV2(nn.Module):
    """Embedding + 2-layer GRU + multi-head attention with coverage tracking.

    The initial hidden state also receives the colour summary directly. Appending colour to the
    token grid alone was not enough: with ~50 tokens, the colour cell's share of the pooled mean
    is about 1/50, and the decoder kept naming the most common palette colour instead of the
    object's.
    """

    def __init__(self, vocab_size: int, feat_channels: int, embed: int, hidden: int, heads: int,
                 dropout: float, count_dim: int = 0):
        super().__init__()
        self.hidden = hidden
        self.heads = heads
        self.head_dim = hidden // heads
        assert self.head_dim * heads == hidden, 'hidden must be divisible by heads'
        self.embedding = nn.Embedding(vocab_size, embed, padding_idx=PAD)
        self.input_drop = nn.Dropout(dropout)
        # the attended context is ``hidden``-dimensional (it comes from the value projection)
        self.cell1 = nn.GRUCell(embed + hidden, hidden)
        self.cell2 = nn.GRUCell(hidden, hidden)
        self.q_proj = nn.Linear(hidden, hidden, bias=False)
        self.k_proj = nn.Linear(feat_channels, hidden, bias=False)
        self.v_proj = nn.Linear(feat_channels, hidden, bias=False)
        self.coverage_proj = nn.Linear(heads, heads, bias=False)
        self.out = nn.Sequential(
            nn.Linear(hidden * 2, hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden, vocab_size),
        )
        self.init_hidden = nn.Linear(feat_channels, hidden)
        self.colour_hidden = nn.Linear(COLOUR_DIM, hidden)   # direct colour path
        # v4: the expected counts of the six counted nouns, as a direct path into the initial
        # state. Created only for count-aware models so older checkpoints keep loading.
        self.count_hidden = nn.Linear(len(COUNT_NOUNS), hidden) if count_dim else None
        self.drop = nn.Dropout(dropout)
        with torch.no_grad():
            self.embedding.weight[PAD].zero_()

    def attend(self, hidden, keys, values, coverage):
        batch, tokens, _ = keys.shape
        q = self.q_proj(hidden).view(batch, self.heads, 1, self.head_dim)
        k = keys.view(batch, tokens, self.heads, self.head_dim).transpose(1, 2)
        v = values.view(batch, tokens, self.heads, self.head_dim).transpose(1, 2)
        scores = torch.matmul(q, k.transpose(-1, -2)).squeeze(2) / math.sqrt(self.head_dim)
        # coverage is (B, heads, tokens); the 1x1 head-mixing layer expects (B, tokens, heads)
        scores = scores + self.coverage_proj(coverage.transpose(1, 2)).transpose(1, 2)
        weights = torch.softmax(scores, dim=-1)
        context = torch.matmul(weights.unsqueeze(2), v).squeeze(2)
        context = context.transpose(1, 2).reshape(batch, self.hidden)
        coverage = coverage + weights
        return context, weights, coverage

    def forward(self, features, captions, ss_prob: float = 0.0, colour=None, count=None):
        """Teacher-forced decoding step by step.

        ``ss_prob`` > 0 turns on scheduled sampling: with that probability the next input
        token is the model's own argmax instead of the reference token, so it learns to
        recover from its own mistakes instead of only from perfect prefixes.
        """
        batch, channels, h, w = features.shape
        tokens = features.flatten(2).transpose(1, 2)          # B, HW, C
        keys = self.k_proj(tokens)
        values = self.v_proj(tokens)
        pooled = tokens.mean(dim=1)
        hidden = self.init_hidden(pooled)
        if colour is not None:
            hidden = hidden + self.colour_hidden(colour)
        if count is not None and self.count_hidden is not None:
            hidden = hidden + self.count_hidden(count)
        hidden = torch.tanh(hidden)
        coverage = torch.zeros(batch, self.heads, tokens.size(1), device=features.device)
        outputs = []
        previous = captions[:, 0]
        for t in range(captions.size(1) - 1):
            context, weights, coverage = self.attend(hidden, keys, values, coverage)
            emb = self.input_drop(self.embedding(previous))
            hidden = self.cell1(torch.cat([emb, context], dim=-1), hidden)
            hidden = self.cell2(self.drop(hidden), hidden)
            logits = self.out(torch.cat([hidden, context], dim=-1))
            outputs.append(logits)
            if t + 1 >= captions.size(1) - 1:
                break
            previous = captions[:, t + 1]
            if ss_prob > 0.0 and self.training:
                guess = logits.argmax(dim=-1)
                guess = torch.where(guess == PAD, captions[:, t + 1], guess)
                mask = torch.rand(guess.shape, device=guess.device) < ss_prob
                previous = torch.where(mask, guess, previous)
        return torch.stack(outputs, dim=1), pooled


class StellarVisionV2(nn.Module):
    arch = 'v3'

    def __init__(self, profile: str, vocab_size: int, num_labels: int = len(VISUAL_CLASSES),
                 input_channels: int = 6, counts: bool = False):
        super().__init__()
        self.num_labels = num_labels
        self.counts = counts
        self.arch = 'v4' if counts else 'v3'
        cfg = TIERS[profile]
        self.profile = profile
        self.image_size = cfg['image_size']
        self.input_channels = input_channels
        self.encoder = VisionEncoderV2(cfg['stem'], cfg['channels'], cfg['blocks'], cfg['dropout'],
                                       input_channels=input_channels)
        feat = cfg['channels'][-1]
        self.decoder = AttentiveDecoderV2(
            vocab_size, feat, cfg['embed'], cfg['hidden'], cfg['heads'], cfg['dropout'],
            count_dim=len(COUNT_NOUNS) if counts else 0,
        )
        self.visual_classifier = nn.Sequential(
            nn.LayerNorm(feat), nn.Linear(feat, feat), nn.GELU(),
            nn.Dropout(cfg['dropout']), nn.Linear(feat, num_labels),
        )
        self.colour_labels = nn.Linear(COLOUR_DIM, num_labels)
        self.count_head = nn.Linear(feat, COUNT_DIM) if counts else None
        self.apply(self._init)
        # Start the colour paths as exact no-ops. A warm-started model then reproduces the old
        # behaviour at step 0 and can only change what training actually rewards, instead of a
        # random projection scrambling the caption and tag outputs.
        for module in (self.encoder.colour_proj, self.decoder.colour_hidden, self.colour_labels):
            nn.init.zeros_(module.weight)
            nn.init.zeros_(module.bias)
        # Same rule for the v4 count path: the head is trained, but its projection into the
        # decoder starts at exactly zero, so a warm start reproduces the v3 model's output
        # token for token until training decides the counts are worth using.
        if self.decoder.count_hidden is not None:
            nn.init.zeros_(self.decoder.count_hidden.weight)
            nn.init.zeros_(self.decoder.count_hidden.bias)

    @staticmethod
    def _init(module):
        if isinstance(module, (nn.Conv2d, nn.Linear)):
            nn.init.xavier_uniform_(module.weight)
            if module.bias is not None:
                nn.init.zeros_(module.bias)
        elif isinstance(module, nn.Embedding):
            nn.init.normal_(module.weight, std=0.02)

    def forward(self, images, captions, ss_prob: float = 0.0):
        logits, tag_logits, _count = self.forward_with_counts(images, captions, ss_prob=ss_prob)
        return logits, tag_logits

    def forward_with_counts(self, images, captions, ss_prob: float = 0.0):
        """Caption logits, tag logits, and (v4 only) the per-noun count logits.

        ``forward`` keeps the two-value contract every caller already relies on; training uses
        this one so the count head gets a supervised signal of its own.
        """
        colour = colour_features(images)
        feats = self.encoder(images)
        count = None
        count_logits = None
        if self.count_head is not None:
            pooled_enc = feats.mean(dim=(2, 3))
            count_logits = self.count_head(pooled_enc)
            probabilities = count_logits.view(-1, len(COUNT_NOUNS), COUNT_CLASSES).softmax(-1)
            steps = torch.arange(COUNT_CLASSES, dtype=probabilities.dtype,
                                 device=probabilities.device)
            # Expected count, scaled to [0, 1]. Using the expectation rather than an argmax keeps
            # the path differentiable and identical in training and inference.
            count = (probabilities * steps).sum(-1) / MAX_COUNT
        logits, pooled = self.decoder(feats, captions, ss_prob=ss_prob, colour=colour, count=count)
        return logits, self.visual_tag_logits(pooled, colour), count_logits

    @torch.inference_mode()
    def predict_counts(self, image) -> dict[str, float]:
        """The model's own count for each counted noun, for probes and diagnostics."""
        if self.count_head is None:
            return {}
        self.eval()
        feats = self.encoder(image)
        logits = self.count_head(feats.mean(dim=(2, 3)))
        probabilities = logits.view(-1, len(COUNT_NOUNS), COUNT_CLASSES).softmax(-1)[0]
        steps = torch.arange(COUNT_CLASSES, dtype=probabilities.dtype)
        expected = (probabilities * steps).sum(-1)
        return {noun: round(float(value), 2) for noun, value in zip(COUNT_NOUNS, expected)}

    def visual_tag_logits(self, pooled, colour=None):
        """Tag scores from the image features plus a direct linear path from the colour summary.

        The colour labels the head predicts are named exactly like the palette, so a linear map
        from the histogram can learn them in a few dozen steps instead of being rediscovered by
        the convolutional stack.
        """
        logits = self.visual_classifier(pooled)
        if colour is not None:
            logits = logits + self.colour_labels(colour)
        return logits

    # ---------------------------------------------------------------- inference helpers

    @torch.inference_mode()
    def predict_visual_labels(self, image, labels=None, max_labels: int = 6, threshold: float = 0.30):
        labels = list(labels or VISUAL_CLASSES)
        self.eval()
        colour = colour_features(image)
        feats = self.encoder(image)
        pooled = feats.flatten(2).transpose(1, 2).mean(dim=1)
        scores = torch.sigmoid(self.visual_tag_logits(pooled, colour))[0]
        values, indices = torch.topk(scores, min(max_labels, len(labels)))
        return [
            {'label': labels[int(i)], 'score': round(float(v), 3)}
            for v, i in zip(values, indices) if float(v) >= threshold
        ]

    @torch.inference_mode()
    def generate(self, image, vocab: dict[str, int], max_tokens: int = 40, beam_size: int = 3,
                 min_tokens: int = MIN_DECODE_TOKENS, repetition_penalty: float = 0.9):
        """Beam-search decoding. Returns a sentence with a capital letter and no dangling
        function words; an empty string means the model had nothing confident to say."""
        self.eval()
        inverse = {i: w for w, i in vocab.items()}
        feats = self.encoder(image)
        batch, channels, h, w = feats.shape
        tokens = feats.flatten(2).transpose(1, 2)
        keys = self.decoder.k_proj(tokens)
        values = self.decoder.v_proj(tokens)
        pooled = tokens.mean(dim=1)

        hidden = self.decoder.init_hidden(pooled) + self.decoder.colour_hidden(colour_features(image))
        if self.count_head is not None and self.decoder.count_hidden is not None:
            # Mirror forward_with_counts exactly: expectation of the count softmax, scaled.
            count_logits = self.count_head(pooled)
            probabilities = count_logits.view(-1, len(COUNT_NOUNS), COUNT_CLASSES).softmax(-1)
            steps = torch.arange(COUNT_CLASSES, dtype=probabilities.dtype, device=probabilities.device)
            hidden = hidden + self.decoder.count_hidden((probabilities * steps).sum(-1) / MAX_COUNT)
        hidden = torch.tanh(hidden)
        coverage = torch.zeros(batch, self.decoder.heads, tokens.size(1), device=feats.device)
        context, _, coverage = self.decoder.attend(hidden, keys, values, coverage)
        state = (hidden, coverage, context)

        # beam entries: (logprob, token ids, decoder state)
        beams = [(0.0, [], state)]
        finished: list[tuple[float, list[int]]] = []
        for _ in range(max_tokens):
            candidates = []
            for score, ids, (hid, cov, ctx) in beams:
                emb = self.decoder.embedding(torch.tensor([ids[-1] if ids else BOS], device=image.device))
                hid_new = self.decoder.cell1(torch.cat([emb, ctx], dim=-1), hid)
                hid_new = self.decoder.cell2(hid_new, hid_new)
                ctx_new, _, cov_new = self.decoder.attend(hid_new, keys, values, cov)
                logits = self.decoder.out(torch.cat([hid_new, ctx_new], dim=-1))[0]
                logits[PAD] = -1e9
                logits[BOS] = -1e9
                log_probs = torch.log_softmax(logits, dim=-1)
                # Soft repetition penalty: an already-used word costs a little more each time.
                if repetition_penalty:
                    for token in set(ids):
                        log_probs[token] -= repetition_penalty * min(ids.count(token), 3)
                top = torch.topk(log_probs, beam_size * 3)
                for value, index in zip(top.values.tolist(), top.indices.tolist()):
                    if index == EOS:
                        # Short fragments are almost always the model giving up; require a
                        # few real words before a caption may end.
                        if len(ids) >= min_tokens:
                            finished.append((score + value, ids))
                        continue
                    if _repeats(ids, index):
                        continue  # small decoders happily loop; never let them
                    candidates.append((score + value, ids + [index], (hid_new, cov_new, ctx_new)))
            if not candidates:
                break
            candidates.sort(key=lambda item: item[0], reverse=True)
            beams = candidates[:beam_size]
            # Length-normalised comparison keeps long captions from losing to short ones.
            if finished and -beams[0][0] / max(1, len(beams[0][1])) ** LENGTH_ALPHA > 4.0:
                break

        pool = list(finished) or [(score, ids) for score, ids, _ in beams]
        # An empty sequence wins easily early in training; prefer anything it actually said.
        spoken = [item for item in pool if item[1]]
        if spoken:
            pool = spoken
        pool.sort(key=lambda item: item[0] / max(1, len(item[1])) ** LENGTH_ALPHA, reverse=True)
        best = pool[0][1]
        words = [inverse.get(i, '') for i in best if i != UNK]
        words = [w for w in words if w]
        while words and words[-1] in {'of', 'with', 'and', 'a', 'an', 'the', 'in', 'on', 'to', 'at', 'for', 'by'}:
            words.pop()
        text = ' '.join(words)
        text = re.sub(r"\s+([.,!?;:])", r'\1', text)
        text = re.sub(r"\s+(['’])", r'\1', text).strip()
        if not text:
            return ''
        return text[0].upper() + text[1:]


# --------------------------------------------------------------------------------------
# v1 model (legacy checkpoints)
# --------------------------------------------------------------------------------------

class LegacyConvBlock(nn.Module):
    """One v1 encoder stage. The inner ``block`` name is part of the saved key layout."""

    def __init__(self, cin: int, cout: int):
        super().__init__()
        self.block = nn.Sequential(
            nn.Conv2d(cin, cout, 3, stride=2, padding=1, bias=False),
            nn.GroupNorm(min(8, cout), cout), nn.GELU(),
            nn.Conv2d(cout, cout, 3, padding=1, bias=False),
            nn.GroupNorm(min(8, cout), cout), nn.GELU(),
        )

    def forward(self, x):
        return self.block(x)


class LegacyScratchVisionCaptioner(nn.Module):
    """The original 5.5 v1 captioner, kept so old ``best.pt`` files keep loading.

    The module tree here is frozen: checkpoints saved by the v1 trainer store keys such as
    ``encoder.0.block.0.weight``, so renaming or flattening these submodules silently breaks
    every archived checkpoint.
    """

    arch = 'v1'

    def __init__(self, vocab_size: int, channels=(24, 32, 48, 64), embed=96, hidden=144, dropout=0.15):
        super().__init__()
        blocks = []
        cin = 3
        for cout in channels:
            blocks.append(LegacyConvBlock(cin, cout))
            cin = cout
        self.encoder = nn.Sequential(*blocks)
        self.image_proj = nn.Linear(cin, hidden)
        self.key_proj = nn.Linear(cin, hidden, bias=False)
        self.query_proj = nn.Linear(hidden, hidden, bias=False)
        self.attn_score = nn.Linear(hidden, 1, bias=False)
        self.embedding = nn.Embedding(vocab_size, embed, padding_idx=PAD)
        self.dropout = nn.Dropout(dropout)
        self.cell = nn.GRUCell(embed + cin, hidden)
        self.out = nn.Linear(hidden + cin, vocab_size)
        self.visual_classifier = nn.Linear(cin, len(VISUAL_CLASSES))
        self.hidden_dim = hidden
        self.apply(self._init)
        with torch.no_grad():
            self.embedding.weight[PAD].zero_()

    @staticmethod
    def _init(module):
        if isinstance(module, (nn.Conv2d, nn.Linear, nn.Embedding)):
            if module.weight.ndim >= 2:
                nn.init.xavier_uniform_(module.weight)
            else:
                nn.init.normal_(module.weight, std=0.02)
            if getattr(module, 'bias', None) is not None:
                nn.init.zeros_(module.bias)

    def encode_image(self, images):
        fmap = self.encoder(images)
        feats = fmap.flatten(2).transpose(1, 2)
        init = torch.tanh(self.image_proj(feats.mean(dim=1)))
        keys = self.key_proj(feats)
        return feats, keys, init

    def step(self, token, hidden, feats, keys):
        scores = self.attn_score(torch.tanh(keys + self.query_proj(hidden).unsqueeze(1))).squeeze(-1)
        weights = torch.softmax(scores, dim=1)
        context = torch.bmm(weights.unsqueeze(1), feats).squeeze(1)
        emb = self.dropout(self.embedding(token))
        hidden = self.cell(torch.cat([emb, context], dim=-1), hidden)
        logits = self.out(torch.cat([hidden, context], dim=-1))
        return logits, hidden

    def forward(self, images, captions):
        feats, keys, hidden = self.encode_image(images)
        outputs = []
        for t in range(captions.size(1) - 1):
            logits, hidden = self.step(captions[:, t], hidden, feats, keys)
            outputs.append(logits)
        class_logits = self.visual_classifier(feats.mean(dim=1))
        return torch.stack(outputs, dim=1), class_logits

    @torch.inference_mode()
    def predict_visual_labels(self, image, labels=None, max_labels=4, threshold=0.12):
        self.eval()
        names = list(labels) if labels else list(VISUAL_CLASSES)
        feats, _, _ = self.encode_image(image)
        scores = torch.sigmoid(self.visual_classifier(feats.mean(dim=1)))[0]
        values, indices = torch.topk(scores, min(max_labels, len(names)))
        return [{'label': names[int(i)], 'score': round(float(v), 3)}
                for v, i in zip(values, indices) if float(v) >= threshold]

    @torch.inference_mode()
    def generate(self, image, vocab, max_tokens=32, beam_size=None):
        inverse = {i: w for w, i in vocab.items()}
        self.eval()
        feats, keys, hidden = self.encode_image(image)
        token = torch.tensor([BOS], device=image.device)
        out = []
        unknown_count = 0
        generated_count = 0
        for _ in range(max_tokens):
            logits, hidden = self.step(token, hidden, feats, keys)
            logits[:, PAD] = -1e9
            logits[:, BOS] = -1e9
            token = logits.argmax(-1)
            idx = int(token.item())
            if idx == EOS:
                break
            generated_count += 1
            if idx == UNK:
                unknown_count += 1
                continue
            out.append(inverse.get(idx, ''))
        while out and out[-1].lower() in {'of', 'with', 'and', 'a', 'an', 'the', 'in', 'on', 'to', 'at', 'for', 'by'}:
            out.pop()
        text = ' '.join(out)
        text = re.sub(r"\s+([.,!?;:%])", r'\1', text)
        text = re.sub(r"\s+(['’])", r'\1', text)
        if unknown_count >= 2 and unknown_count / max(1, generated_count) > 0.20:
            return ''
        if re.search(r"\b(?:a|an|the)\s+(?:and|with|on|in|of|to)\b", text.lower()):
            return ''
        return text.strip().capitalize()


def make_model(profile: str, vocab_size: int, num_labels: int = len(VISUAL_CLASSES),
               input_channels: int = 6, counts: bool = False):
    """Build the current model for a profile.

    ``input_channels=3`` rebuilds a v2 model, ``counts=False`` a v3 model, and
    ``counts=True`` the v4 model with the counted-noun head.
    """
    if profile not in TIERS:
        raise ValueError(f'unknown profile {profile!r}')
    return StellarVisionV2(profile, vocab_size, num_labels, input_channels=input_channels,
                           counts=counts)


def load_weights(model: nn.Module, weights: dict) -> list[str]:
    """Load weights, tolerating modules added after the checkpoint was written.

    Only the documented new modules may be missing (the colour summary projection); anything
    else is a genuine mismatch and raises. New modules keep their initialisation, and the
    colour projection is initialised to zeros for the bias and small for the weights, so a warm
    start behaves like the old model until training teaches it to use colour.
    """
    own = model.state_dict()
    missing = [k for k in own if k not in weights]
    unexpected = [k for k in weights if k not in own]
    bad = [k for k in weights if k in own and own[k].shape != weights[k].shape]
    NEW_PREFIXES = ('encoder.colour_proj.', 'decoder.colour_hidden.', 'colour_labels.',
                    'decoder.count_hidden.', 'count_head.')
    tolerated = all(k.startswith(NEW_PREFIXES) for k in missing)
    if unexpected or bad or not tolerated:
        raise RuntimeError(f'checkpoint mismatch: missing={missing[:4]} unexpected={unexpected[:4]} '
                           f'shape={bad[:4]}')
    model.load_state_dict(weights, strict=False)
    return missing


def upgrade_stem_weights(weights: dict, input_channels: int = 6) -> dict:
    """Widen a 3-channel stem convolution to ``input_channels`` by zero-filling the new inputs.

    The new chromaticity channels therefore start with no effect, so a warm-started model
    behaves exactly like the old one at step 0 and can learn to use colour without losing what
    it already knows. This uses only this project's own weights — nothing pretrained.
    """
    out = {}
    for key, tensor in weights.items():
        if key.endswith('stem.0.weight') and tensor.shape[1] == 3 and input_channels > 3:
            padded = tensor.new_zeros((tensor.shape[0], input_channels, *tensor.shape[2:]))
            padded[:, :3] = tensor
            out[key] = padded
        else:
            out[key] = tensor
    return out


def make_legacy_model(profile: str, vocab_size: int):
    """Build the v1 model for a legacy checkpoint. v1 tiers were smaller and uniform."""
    legacy = {
        'celeron': dict(channels=(16, 24, 32, 48), embed=64, hidden=96),
        'basite': dict(channels=(32, 48, 64, 96), embed=128, hidden=192),
        'cerix': dict(channels=(48, 64, 96, 128), embed=192, hidden=256),
    }[profile]
    return LegacyScratchVisionCaptioner(vocab_size, **legacy)


def model_from_checkpoint(checkpoint, fallback_profile: str = 'basite'):
    """Rebuild the right architecture for a checkpoint dict (arch field defaults to v1)."""
    profile = checkpoint.get('profile', fallback_profile)
    if profile not in TIERS:
        profile = fallback_profile
    vocab = checkpoint['vocab']
    arch = str(checkpoint.get('arch', 'v1')).lower()
    if arch in ('v2', 'v3', 'v4'):
        labels = checkpoint.get('labels') or list(VISUAL_CLASSES)
        # v2 checkpoints were trained on plain RGB; v3 adds chromaticity channels; v4 adds the
        # counted-noun head on top of v3.
        channels = int(checkpoint.get('input_channels', 3 if arch == 'v2' else 6))
        return make_model(profile, len(vocab), len(labels), input_channels=channels,
                          counts=arch == 'v4'), profile
    return make_legacy_model(profile, len(vocab)), profile


def parameter_count(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())
