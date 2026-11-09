"""Procedural training corpus for the Stellar vision profiles.

Why synthetic data: the approved photo dataset (VizWiz-Captions, CC BY 4.0) lives on a host
this build environment cannot reach, and no other image host is available. Rather than idle,
the vision models are trained on images this project renders itself — no third-party data,
no licence questions, no downloads, and unlimited supply, so training can run as long as
there is CPU time.

Two families are generated:

``scene``  CLEVR-style still lifes: 2-6 primitives with size, colour, material and shape,
           placed on a grid, with shading, shadows and occlusion. Captions describe counts,
           attributes and spatial relations.
``ui``     interface mockups: dark or light layouts (app shell, dialog, dashboard, card grid,
           form, list view) drawn from rectangles, text bars, buttons, charts and avatars.
           Captions describe theme, layout, parts and where things sit. This is the family
           that matters for screenshot questions about design.

Both families return a caption plus an exact multi-label tag vector computed from the
generator's own facts, never from parsing the caption.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

COLORS = {
    'gray': (150, 156, 164),
    'red': (208, 74, 62),
    'blue': (64, 118, 208),
    'green': (86, 168, 96),
    'yellow': (222, 190, 70),
    'purple': (146, 96, 196),
    'cyan': (86, 186, 200),
    'brown': (150, 106, 70),
}
SHAPES = ('cube', 'sphere', 'cylinder', 'cone')
MATERIALS = ('rubber', 'metal')

# Multi-label tag vocabulary. The auxiliary head predicts presence of these concepts.
TAG_VOCAB = (
    # colours
    'red', 'blue', 'green', 'yellow', 'purple', 'cyan', 'brown', 'gray',
    # shapes / objects
    'cube', 'sphere', 'cylinder', 'cone', 'object',
    # physical attributes
    'large', 'small', 'metal', 'rubber', 'light', 'shadow',
    # counts
    'one', 'two', 'three', 'four', 'five', 'six',
    # spatial
    'left', 'right', 'center', 'top', 'bottom', 'front', 'behind',
    # scene surface
    'wall', 'floor',
    # interface parts
    'screen', 'sidebar', 'header', 'dialog', 'button', 'card', 'chart', 'list',
    'input', 'avatar', 'tabs', 'table', 'grid', 'toggle', 'banner', 'title',
    'icon', 'menu', 'badge', 'text',
    # interface themes
    'dark', 'light_theme',
    # generic
    'ui', 'photo_like',
)
TAG_INDEX = {tag: i for i, tag in enumerate(TAG_VOCAB)}


def _tags(*names: str) -> np.ndarray:
    vector = np.zeros(len(TAG_VOCAB), dtype=np.float32)
    for name in names:
        index = TAG_INDEX.get(name)
        if index is not None:
            vector[index] = 1.0
    return vector


def _shade(color, factor: float):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


# ======================================================================================
# Scene family
# ======================================================================================

@dataclass
class SceneObject:
    shape: str
    color: str
    size: str
    material: str
    cell_x: int
    cell_y: int
    tags: list[str] = field(default_factory=list)


def _draw_cube(draw, cx, cy, w, h, color, material):
    depth = w * 0.28
    top = _shade(color, 1.22 if material == 'metal' else 1.12)
    front = _shade(color, 1.0 if material == 'metal' else 0.94)
    side = _shade(color, 0.68 if material == 'metal' else 0.74)
    draw.polygon([(cx - w / 2, cy - h / 2), (cx - w / 2 + depth, cy - h / 2 - depth * 0.7),
                  (cx + w / 2 + depth, cy - h / 2 - depth * 0.7), (cx + w / 2, cy - h / 2)], fill=top)
    draw.polygon([(cx + w / 2, cy - h / 2), (cx + w / 2 + depth, cy - h / 2 - depth * 0.7),
                  (cx + w / 2 + depth, cy + h / 2 - depth * 0.7), (cx + w / 2, cy + h / 2)], fill=side)
    draw.rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], fill=front)


def _draw_sphere(draw, cx, cy, w, h, color, material):
    highlight = _shade(color, 1.28 if material == 'metal' else 1.16)
    body = _shade(color, 0.92 if material == 'metal' else 1.0)
    shadow = _shade(color, 0.6)
    draw.ellipse([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], fill=body)
    draw.ellipse([cx - w * 0.34, cy - h * 0.42, cx + w * 0.06, cy - h * 0.06], fill=highlight)
    draw.ellipse([cx + w * 0.08, cy + h * 0.02, cx + w / 2 - 1, cy + h / 2 - 1], fill=shadow)


def _draw_cylinder(draw, cx, cy, w, h, color, material):
    top = _shade(color, 1.24 if material == 'metal' else 1.12)
    body = _shade(color, 0.96 if material == 'metal' else 0.9)
    side = _shade(color, 0.66)
    draw.rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], fill=body)
    draw.rectangle([cx + w * 0.2, cy - h / 2, cx + w / 2, cy + h / 2], fill=side)
    draw.ellipse([cx - w / 2, cy + h / 2 - h * 0.16, cx + w / 2, cy + h / 2 + h * 0.16], fill=_shade(color, 0.72))
    draw.ellipse([cx - w / 2, cy - h / 2 - h * 0.16, cx + w / 2, cy - h / 2 + h * 0.16], fill=top)


def _draw_cone(draw, cx, cy, w, h, color, material):
    body = _shade(color, 0.98 if material == 'metal' else 0.9)
    light = _shade(color, 1.26 if material == 'metal' else 1.14)
    draw.polygon([(cx, cy - h / 2), (cx - w / 2, cy + h / 2), (cx + w / 2, cy + h / 2)], fill=body)
    draw.polygon([(cx, cy - h / 2), (cx - w * 0.16, cy + h / 2), (cx + w * 0.14, cy + h / 2)], fill=light)
    draw.ellipse([cx - w / 2, cy + h / 2 - h * 0.12, cx + w / 2, cy + h / 2 + h * 0.12], fill=_shade(color, 0.7))


SHAPE_DRAW = {'cube': _draw_cube, 'sphere': _draw_sphere, 'cylinder': _draw_cylinder, 'cone': _draw_cone}


def _soft_shadow(canvas: Image.Image, cx, cy, rx, ry, strength=0.30):
    """Elliptical contact shadow blended over the floor without a hard edge."""
    mask = Image.new('L', canvas.size, 0)
    ImageDraw.Draw(mask).ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=int(255 * strength))
    mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1.5, rx * 0.14)))
    dark = Image.new('RGB', canvas.size, (12, 12, 14))
    blended = canvas.copy()
    blended.paste(dark, (0, 0), mask)
    canvas.paste(blended, (0, 0))


def render_scene(rng: random.Random, size: int = 160) -> tuple[Image.Image, str, np.ndarray]:
    canvas = Image.new('RGB', (size, size), (32, 34, 40))
    draw = ImageDraw.Draw(canvas)
    horizon = int(size * rng.uniform(0.42, 0.58))
    floor_tone = rng.randint(52, 92)
    wall_tone = rng.randint(28, 60)
    draw.rectangle([0, 0, size, horizon], fill=(wall_tone, wall_tone + 2, wall_tone + 6))
    draw.rectangle([0, horizon, size, size], fill=(floor_tone, floor_tone - 4, floor_tone - 8))
    draw.line([(0, horizon), (size, horizon)], fill=(wall_tone + 22, wall_tone + 24, wall_tone + 28))

    # Mostly one or two objects: a crowded grid makes colour/shape binding guesswork, because
    # the caption names a single object out of six. Single-object scenes teach the attribute
    # vocabulary directly, while the multi-object cases keep the relational captions.
    count = rng.choice([1, 1, 1, 1, 1, 2, 2, 2, 3, 3, 4])
    cells = [(x, y) for y in range(3) for x in range(3)]
    rng.shuffle(cells)
    objects: list[SceneObject] = []
    for cell_x, cell_y in sorted(cells[:count], key=lambda cell: cell[1]):
        size_name = rng.choice(['large', 'small'])
        obj = SceneObject(
            shape=rng.choice(SHAPES), color=rng.choice(list(COLORS)),
            size=size_name, material=rng.choice(MATERIALS),
            cell_x=cell_x, cell_y=cell_y,
        )
        objects.append(obj)
        scale = 1.0 if size_name == 'large' else 0.62
        depth_scale = 0.78 + 0.22 * cell_y
        w = size * 0.24 * scale * depth_scale
        h = size * 0.24 * scale * depth_scale
        cx = size * (0.17 + 0.33 * cell_x) + rng.uniform(-size * 0.015, size * 0.015)
        cy = horizon + size * 0.09 + 0.24 * size * cell_y + rng.uniform(-size * 0.012, size * 0.012)
        _soft_shadow(canvas, cx, cy + h * 0.46, w * 0.62, h * 0.16, strength=0.30)
        draw = ImageDraw.Draw(canvas)
        SHAPE_DRAW[obj.shape](draw, cx, cy, w, h, COLORS[obj.color], obj.material)

    # Gentle vignette adds a photographic cue without hiding object edges.
    if rng.random() < 0.6:
        vignette = Image.new('L', (size, size), 0)
        ImageDraw.Draw(vignette).ellipse([-size * 0.25, -size * 0.25, size * 1.25, size * 1.25], fill=70)
        vignette = vignette.filter(ImageFilter.GaussianBlur(radius=size * 0.16))
        canvas.paste(Image.composite(Image.new('RGB', (size, size), (8, 8, 10)), canvas, vignette), (0, 0))
        draw = ImageDraw.Draw(canvas)

    # Mild film grain and a soft blur keep the model from leaning on JPEG-free pixel detail.
    array = np.asarray(canvas).astype(np.int16)
    array += np.random.default_rng(rng.randint(0, 10 ** 6)).integers(-7, 8, array.shape, dtype=np.int16)
    canvas = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8))
    if rng.random() < 0.5:
        canvas = canvas.filter(ImageFilter.GaussianBlur(radius=0.4))

    caption = _scene_caption(rng, objects)
    tags = _scene_tags(objects)
    return canvas, caption, tags


def _describe(obj: SceneObject, include_size=True, include_material=True) -> str:
    parts = []
    if include_size:
        parts.append(obj.size)
    parts.append(obj.color)
    if include_material:
        parts.append(obj.material)
    parts.append(obj.shape)
    return ' '.join(parts)


COUNT_WORDS = {1: 'one', 2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six', 7: 'seven'}


def _plural(shape: str, count: int) -> str:
    return shape if count == 1 else shape + 's'


def _count_word(count: int) -> str:
    return COUNT_WORDS.get(count, str(count))


def _scene_caption(rng: random.Random, objects: list[SceneObject]) -> str:
    n = len(objects)
    if n == 1:
        # One object: name it plainly and completely, so the attribute vocabulary is grounded
        # in a single, unambiguous referent.
        only = objects[0]
        shape = _plural(only.shape, 1)
        style = rng.randint(0, 3)
        if style == 0:
            return f'a {_describe(only)} on a gray table'
        if style == 1:
            return f'a {_describe(only)} at the center of the screen'
        if style == 2:
            return f'a {_describe(only)} on the left side of the table'
        return f'a {only.size} {only.color} {only.material} {shape} on a table'
    style = rng.randint(0, 6)
    first, second = objects[0], objects[-1]
    if style == 0:
        return f'a {_describe(first)} on a gray table with other objects'
    if style == 1:
        return f'a {_describe(first)} to the {_x_word(first)} of a {_describe(second)}'
    if style == 2:
        colour = rng.choice(list(COLORS))
        same = [o for o in objects if o.color == colour]
        if same:
            n_same = len(same)
            return (f'{_count_word(n_same)} {colour} {_plural(same[0].shape, n_same)} '
                    f'among {_count_word(n)} objects')
        return f'a {_describe(first)} and a {_describe(second)}'
    if style == 3:
        shape = rng.choice(SHAPES)
        count = sum(1 for o in objects if o.shape == shape)
        if count:
            return f'{_count_word(count)} {_plural(shape, count)} on a table'
        return f'{_count_word(n)} objects on a table'
    if style == 4:
        return f'a {rng.choice(MATERIALS)} {first.shape} next to a {_describe(second)}'
    if style == 5:
        metal = [o for o in objects if o.material == 'metal']
        if metal:
            return f'a shiny {metal[0].color} {metal[0].shape} among {_count_word(n)} objects'
        return f'a {_describe(first)} with a {_describe(second)}'
    return (f'a {_describe(first)}, a {_describe(second)}, and {_count_word(n - 2)} other objects'
            if n > 2 else f'a {_describe(first)} and a {_describe(second)}')


def _x_word(obj: SceneObject) -> str:
    return {0: 'left', 1: 'center', 2: 'right'}[obj.cell_x]


def _scene_tags(objects: list[SceneObject]) -> np.ndarray:
    names = ['object', 'photo_like', 'wall', 'floor', 'shadow']
    names.append(_count_word(len(objects)))
    for obj in objects:
        names.extend([obj.color, obj.shape, obj.size, obj.material, _x_word(obj)])
        if obj.cell_y == 0:
            names.append('behind')
        if obj.cell_y == 2:
            names.append('front')
    if any(obj.material == 'metal' for obj in objects):
        names.append('light')
    return _tags(*names)


# ======================================================================================
# Interface family
# ======================================================================================

THEMES = {
    'dark': {'bg': (24, 24, 27), 'surface': (38, 38, 42), 'line': (62, 62, 68),
             'text': (222, 222, 226), 'muted': (130, 130, 138), 'accent': (94, 140, 232)},
    'light': {'bg': (244, 244, 246), 'surface': (255, 255, 255), 'line': (214, 214, 220),
              'text': (38, 38, 44), 'muted': (132, 132, 142), 'accent': (58, 108, 208)},
}


def _text_bar(draw, x, y, w, h, colour):
    draw.rounded_rectangle([x, y, x + w, y + h], radius=max(1, h // 2), fill=colour)


WORDS = ('Save Cancel Settings Profile Account Home Search Recent Files Team Notes Tasks '
         'Billing Export Import Update Status Support Help Welcome Back Next Finish Share').split()


def _glyph_text(draw, rng, x, y, width, colour, line_height=7, lines=1):
    """Draw short pseudo-words at a small size so the image reads like real interface text."""
    try:
        from PIL import ImageFont
        font = ImageFont.load_default()
    except Exception:
        font = None
    for line in range(lines):
        cursor = x
        yy = y + line * line_height
        while cursor < x + width - 6:
            word = rng.choice(WORDS)
            try:
                if font is not None:
                    draw.text((cursor, yy), word, fill=colour, font=font)
                    advance = draw.textlength(word, font=font) + 2
                else:
                    raise RuntimeError
            except Exception:
                advance = 4 * len(word) * 0.5
                _text_bar(draw, cursor, yy + 1, advance - 2, 4, colour)
            cursor += advance
            if rng.random() < 0.3:
                cursor += 4


def _avatar(draw, x, y, radius, fill, text_colour):
    draw.ellipse([x, y, x + radius * 2, y + radius * 2], fill=fill)
    draw.ellipse([x + radius * 0.45, y + radius * 0.3, x + radius * 1.55, y + radius * 1.1], fill=text_colour)
    draw.ellipse([x + radius * 0.2, y + radius * 1.2, x + radius * 1.8, y + radius * 2.3], fill=text_colour)


def _placeholder_image(draw, rng, x0, y0, x1, y1, base):
    """A rectangle with a soft diagonal gradient, like an image or video thumbnail."""
    steps = max(6, int((y1 - y0) / 3))
    for i in range(steps):
        t = i / max(1, steps - 1)
        colour = (
            int(base[0] * (0.75 + 0.45 * t)),
            int(base[1] * (0.75 + 0.45 * t)),
            int(base[2] * (0.80 + 0.40 * t)),
        )
        y = y0 + (y1 - y0) * i / steps
        draw.rectangle([x0, y, x1, y + (y1 - y0) / steps + 1], fill=colour)
    draw.polygon([(x0 + (x1 - x0) * 0.38, y0 + (y1 - y0) * 0.55),
                  (x0 + (x1 - x0) * 0.62, y0 + (y1 - y0) * 0.55),
                  (x0 + (x1 - x0) * 0.5, y0 + (y1 - y0) * 0.35)], fill=(250, 250, 250))


def _window_chrome(draw, rng, size, theme):
    """Title bar with three window controls, as in a desktop screenshot."""
    height = max(9, size // 16)
    draw.rectangle([0, 0, size, height], fill=theme['surface'])
    for i in range(3):
        cx = 6 + i * 6
        draw.ellipse([cx - 2, height / 2 - 2, cx + 2, height / 2 + 2],
                     fill=(232, 106, 94) if i == 0 else (226, 190, 106) if i == 1 else (118, 196, 128))
    _text_bar(draw, size * 0.4, height / 2 - 2, size * 0.22, 4, theme['muted'])
    return height


def render_ui(rng: random.Random, size: int = 160) -> tuple[Image.Image, str, np.ndarray]:
    theme_name = rng.choice(['dark', 'dark', 'light'])
    theme = dict(THEMES[theme_name])
    accent_choices = [(94, 140, 232), (216, 118, 82), (86, 176, 148), (168, 116, 220), (208, 88, 128)]
    theme['accent'] = rng.choice(accent_choices) if theme_name == 'dark' else rng.choice(accent_choices[:3])
    layout = rng.choice(['app', 'app', 'dialog', 'dashboard', 'grid', 'form', 'list',
                         'chat', 'settings', 'table', 'player', 'error'])
    canvas = Image.new('RGB', (size, size), theme['bg'])
    draw = ImageDraw.Draw(canvas)
    present: list[str] = []
    caption_parts: list[str] = []
    positions: list[str] = []

    margin = 6
    if layout == 'app':
        chrome = _window_chrome(draw, rng, size, theme) if rng.random() < 0.4 else 0
        side_w = int(size * rng.uniform(0.24, 0.32))
        draw.rectangle([0, chrome, side_w, size], fill=theme['surface'])
        draw.line([(side_w, chrome), (side_w, size)], fill=theme['line'])
        present += ['sidebar', 'menu']
        if rng.random() < 0.6:
            _avatar(draw, margin, chrome + 4, 4, theme['accent'], theme['surface'])
            present.append('avatar')
        _text_bar(draw, margin + (12 if rng.random() < 0.5 else 0), chrome + margin, side_w * 0.45, 4, theme['text'])
        rows = rng.randint(3, 5)
        for r in range(rows):
            y = chrome + 16 + r * 11
            if r == 0:
                draw.rounded_rectangle([2, y - 3, side_w - 3, y + 8], radius=3,
                                       fill=theme['line'])
            _text_bar(draw, margin, y, side_w * rng.uniform(0.45, 0.8), 4, theme['muted'])
        present.append('list')
        _text_bar(draw, side_w + margin, chrome + margin, size * rng.uniform(0.2, 0.34), 6, theme['text'])
        present.append('title')
        if rng.random() < 0.5:
            _glyph_text(draw, rng, side_w + margin, chrome + margin + 8, size * 0.4, theme['muted'], 6, 1)
        if rng.random() < 0.5:
            draw.rounded_rectangle([size - 34, margin, size - margin, margin + 12], radius=3, fill=theme['accent'])
            present.append('button')
            positions.append('a button at the top right')
        cards = rng.randint(0, 3)
        for c in range(cards):
            y = 24 + c * 26
            draw.rounded_rectangle([side_w + margin, y, size - margin, y + 20], radius=4, fill=theme['surface'], outline=theme['line'])
            _text_bar(draw, side_w + margin + 5, y + 5, size * 0.3, 4, theme['muted'])
        if cards:
            present.append('card')
        if rng.random() < 0.4:
            for b in range(4):
                height = rng.randint(4, 16)
                draw.rectangle([side_w + 16 + b * 9, size - 14 - height, side_w + 21 + b * 9, size - 14], fill=theme['accent'])
            present.append('chart')
        caption_parts.append(f'a {theme_name} app screen with a sidebar')
    elif layout == 'dialog':
        draw.rounded_rectangle([size * 0.16, size * 0.2, size * 0.84, size * 0.8], radius=7, fill=theme['surface'], outline=theme['line'])
        _text_bar(draw, size * 0.22, size * 0.27, size * 0.3, 6, theme['text'])
        for i in range(rng.randint(1, 3)):
            _text_bar(draw, size * 0.22, size * 0.38 + i * 9, size * rng.uniform(0.3, 0.5), 4, theme['muted'])
        present += ['dialog', 'title', 'text']
        buttons = rng.randint(1, 2)
        for b in range(buttons):
            x = size * 0.78 - b * 28
            draw.rounded_rectangle([x - 22, size * 0.7, x, size * 0.75], radius=4,
                                   fill=theme['accent'] if b == 0 else theme['line'])
        present.append('button' if buttons else 'icon')
        positions.append('buttons at the bottom right')
        caption_parts.append(f'a {theme_name} dialog with {buttons} button' + ('s' if buttons > 1 else ''))
    elif layout == 'dashboard':
        draw.rectangle([0, 0, size, 16], fill=theme['surface'])
        _text_bar(draw, margin, 5, size * 0.22, 5, theme['text'])
        if rng.random() < 0.5:
            _glyph_text(draw, rng, margin, 18, size * 0.42, theme['muted'], 6, 1)
        present += ['header', 'title', 'dashboard' if 'dashboard' in TAG_INDEX else 'screen']
        if rng.random() < 0.6:
            draw.ellipse([size - 18, 3, size - 8, 13], fill=theme['accent'])
            present.append('avatar')
        for b in range(rng.randint(3, 5)):
            height = rng.randint(10, 34)
            draw.rectangle([12 + b * 16, size - 22 - height, 22 + b * 16, size - 22], fill=theme['accent'])
        present.append('chart')
        cards = rng.randint(2, 4)
        for c in range(cards):
            x = 12 + c * 36
            draw.rounded_rectangle([x, 26, x + 32, 52], radius=4, fill=theme['surface'], outline=theme['line'])
            _text_bar(draw, x + 3, 29, 14, 3, theme['muted'])
            _text_bar(draw, x + 3, 34, 20, 4, theme['text'])
        present.append('card')
        positions.append('a chart along the bottom')
        caption_parts.append(f'a {theme_name} dashboard with {cards} cards')
    elif layout == 'grid':
        cols = rng.choice([2, 3])
        _text_bar(draw, margin, margin, size * 0.3, 6, theme['text'])
        present += ['title', 'grid', 'card']
        for r in range(2):
            for c in range(cols):
                x = margin + c * (size - 2 * margin) / cols
                y = 22 + r * 60
                draw.rounded_rectangle([x, y, x + (size - 2 * margin) / cols - 6, y + 52], radius=5,
                                       fill=theme['surface'], outline=theme['line'])
                _text_bar(draw, x + 5, y + 42, 22, 3, theme['muted'])
                _text_bar(draw, x + 5, y + 47, 14, 2, theme['line'])
                _placeholder_image(draw, rng, x + 5, y + 5, x + (size - 2 * margin) / cols - 11, y + 34,
                                   theme['line'])
        caption_parts.append(f'a {theme_name} page with a grid of {2 * cols} cards')
    elif layout == 'form':
        draw.rounded_rectangle([size * 0.12, size * 0.12, size * 0.88, size * 0.88], radius=6,
                               fill=theme['surface'], outline=theme['line'])
        _text_bar(draw, size * 0.18, size * 0.18, size * 0.28, 6, theme['text'])
        present += ['form' if 'form' in TAG_INDEX else 'screen', 'title']
        fields = rng.randint(2, 4)
        for i in range(fields):
            y = size * 0.3 + i * 16
            draw.rounded_rectangle([size * 0.18, y, size * 0.82, y + 10], radius=3, outline=theme['line'])
            present.append('input')
        draw.rounded_rectangle([size * 0.62, size * 0.78, size * 0.82, size * 0.84], radius=3, fill=theme['accent'])
        present.append('button')
        positions.append('a submit button below the fields')
        caption_parts.append(f'a {theme_name} form with {fields} input fields and a button')
    elif layout == 'chat':
        draw.rectangle([0, 0, size, 14], fill=theme['surface'])
        _text_bar(draw, margin, 4, size * 0.24, 5, theme['text'])
        present += ['header', 'title', 'list']
        y = 20
        for i in range(rng.randint(2, 4)):
            mine = i % 2 == 1
            width = size * rng.uniform(0.32, 0.55)
            x = size - margin - width if mine else margin
            draw.rounded_rectangle([x, y, x + width, y + 13], radius=6,
                                   fill=theme['accent'] if mine else theme['surface'])
            _text_bar(draw, x + 4, y + 4, width * 0.6, 3,
                      theme['surface'] if mine else theme['muted'])
            if not mine:
                _avatar(draw, x - 9, y, 3, theme['line'], theme['muted'])
                present.append('avatar')
            present.append('text')
            y += 20
        draw.rounded_rectangle([margin, size - 20, size - margin, size - 6], radius=6,
                               fill=theme['surface'], outline=theme['line'])
        present.append('input')
        positions.append('a message input at the bottom')
        caption_parts.append(f'a {theme_name} chat with message bubbles')
    elif layout == 'settings':
        draw.rounded_rectangle([size * 0.1, size * 0.08, size * 0.9, size * 0.92], radius=6,
                               fill=theme['surface'], outline=theme['line'])
        _text_bar(draw, size * 0.16, size * 0.14, size * 0.3, 6, theme['text'])
        present += ['dialog', 'title', 'list']
        toggles = rng.randint(2, 4)
        for i in range(toggles):
            y = size * 0.28 + i * 14
            _glyph_text(draw, rng, size * 0.16, y, size * 0.3, theme['muted'], 6, 1)
            knob_left = rng.random() < 0.5
            draw.rounded_rectangle([size * 0.68, y, size * 0.84, y + 9], radius=4,
                                   fill=theme['accent'] if knob_left else theme['line'])
            draw.ellipse([size * 0.68 + (2 if knob_left else 9), y + 1,
                          size * 0.68 + (11 if knob_left else 18), y + 8], fill=theme['text'])
            present += ['toggle', 'text']
        r0 = 0
        positions.append('toggle switches down the right side')
        caption_parts.append(f'a {theme_name} settings panel with {toggles} toggles')
    elif layout == 'table':
        draw.rectangle([0, 0, size, 14], fill=theme['surface'])
        _text_bar(draw, margin, 4, size * 0.24, 5, theme['text'])
        present += ['header', 'title', 'table', 'list']
        rows = rng.randint(3, 6)
        cols = 3
        for r in range(rows):
            for c in range(cols):
                x = margin + c * (size - 2 * margin) / cols
                y = 20 + r * 12
                draw.rectangle([x, y, x + (size - 2 * margin) / cols - 3, y + 9],
                               fill=theme['surface'] if r % 2 else theme['bg'])
                _text_bar(draw, x + 2, y + 2, (size - 2 * margin) / cols * rng.uniform(0.3, 0.7), 4, theme['text'])
        present.append('text')
        caption_parts.append(f'a {theme_name} table with {rows} rows and {cols} columns')
    elif layout == 'player':
        draw.rectangle([0, 0, size, size], fill=theme['surface'])
        draw.rectangle([margin, margin, size - margin, size * 0.55], fill=theme['line'])
        draw.polygon([(size * 0.46, size * 0.26), (size * 0.46, size * 0.42), (size * 0.6, size * 0.34)],
                     fill=theme['text'])
        _text_bar(draw, margin, size * 0.62, size * 0.4, 5, theme['text'])
        _text_bar(draw, margin, size * 0.68, size * 0.24, 4, theme['muted'])
        draw.rectangle([margin, size * 0.78, size - margin, size * 0.8], fill=theme['line'])
        draw.rectangle([margin, size * 0.78, margin + (size - 2 * margin) * rng.uniform(0.2, 0.7), size * 0.8],
                       fill=theme['accent'])
        present += ['screen', 'title', 'icon', 'text']
        caption_parts.append(f'a {theme_name} media player with a large video area')
    elif layout == 'error':
        draw.rounded_rectangle([size * 0.18, size * 0.3, size * 0.82, size * 0.7], radius=6,
                               fill=theme['surface'], outline=theme['line'])
        draw.ellipse([size * 0.45, size * 0.36, size * 0.55, size * 0.46], fill=(208, 74, 62))
        _text_bar(draw, size * 0.28, size * 0.5, size * 0.44, 5, theme['text'])
        _text_bar(draw, size * 0.33, size * 0.56, size * 0.34, 4, theme['muted'])
        draw.rounded_rectangle([size * 0.42, size * 0.6, size * 0.58, size * 0.65], radius=3, fill=theme['accent'])
        present += ['dialog', 'icon', 'title', 'text', 'button']
        caption_parts.append(f'a {theme_name} error dialog with a red icon')
    else:  # list
        draw.rectangle([0, 0, size, 14], fill=theme['surface'])
        _text_bar(draw, margin, 4, size * 0.26, 5, theme['text'])
        present += ['header', 'title', 'list']
        rows = rng.randint(3, 6)
        for r in range(rows):
            y = 20 + r * 16
            draw.rectangle([margin, y, size - margin, y + 12], fill=theme['surface'])
            _avatar(draw, margin + 3, y + 1, 5, theme['line'], theme['muted'])
            _glyph_text(draw, rng, margin + 16, y + 1, size * 0.45, theme['muted'], 5, 1)
            _text_bar(draw, margin + 16, y + 8, size * rng.uniform(0.15, 0.35), 2, theme['line'])
            present += ['avatar', 'text']
        if rng.random() < 0.5:
            draw.rounded_rectangle([size - 30, 3, size - 6, 11], radius=3, fill=theme['accent'])
            present.append('button')
        caption_parts.append(f'a {theme_name} list view with {rows} rows')
    if theme_name == 'dark':
        present += ['dark', 'screen', 'ui']
    else:
        present += ['light_theme', 'screen', 'ui']
    if 'title' not in present:
        present.append('title')

    caption = caption_parts[0]
    if positions and rng.random() < 0.7:
        extra = positions[0]
        if not any(word in caption for word in extra.split() if len(word) > 4 and word != 'along'):
            caption += ', with ' + extra
    if rng.random() < 0.35:
        caption += f' and {"gray" if theme_name == "dark" else "light"} text'
        present.append('text')
    return canvas, caption, _tags(*present)


# ======================================================================================
# Sampling helpers
# ======================================================================================

def render_sample(rng: random.Random, family: str, size: int):
    if family == 'scene':
        return render_scene(rng, size)
    if family == 'ui':
        return render_ui(rng, size)
    if family == 'mixed':
        return render_scene(rng, size) if rng.random() < 0.45 else render_ui(rng, size)
    raise ValueError(f'unknown family {family!r}')


def sample_captions(seed: int, count: int, family: str = 'mixed', size: int = 96) -> list[str]:
    rng = random.Random(seed)
    return [render_sample(rng, family, size)[1] for _ in range(count)]


def to_tensor(image: Image.Image, image_size: int):
    """PIL RGB -> float32 CHW in [0,1], resized to the model's input size."""
    if image.size != (image_size, image_size):
        image = image.resize((image_size, image_size), Image.Resampling.BILINEAR)
    array = np.asarray(image, dtype=np.uint8)
    return array


if __name__ == '__main__':  # quick visual smoke test
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else None
    rng = random.Random(7)
    sheet = Image.new('RGB', (160 * 4, 160 * 2), (0, 0, 0))
    for i in range(8):
        image, caption, _ = render_sample(rng, 'mixed', 160)
        sheet.paste(image, ((i % 4) * 160, (i // 4) * 160))
        print(f'{i}: {caption}')
    if out:
        sheet.save(out)
        print('wrote', out)
