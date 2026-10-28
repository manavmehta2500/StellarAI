"""Build the distributable Stellar release archive.

Includes source, documentation, the text checkpoint, and the three independent vision
checkpoints. Excludes anything that is regenerated, private, or too large for a release:

  vision_data/  .git/  .venv/  __pycache__/  dist/  build/  *.spec
  VISION_SMOKE_TEST.json  private user uploads  editor and OS clutter

Usage:
    python tools/make_release_zip.py --version 5.5.0 [--out dist] [--slim]

`--slim` omits the `last.pt` resume copies. `best.pt` for all three profiles is always
included; the repository keeps both files for anyone who wants to resume training.
"""
from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

EXCLUDE_DIRS = {
    '.git', '.github', '.venv', 'venv', '__pycache__', 'vision_data', 'dist', 'build',
    'node_modules', '.mypy_cache', '.pytest_cache', '.idea', '.vscode', 'google_drive',
    'user_uploads', '.arena',
}
EXCLUDE_SUFFIXES = {'.pyc', '.pyo', '.spec', '.zip', '.log', '.tmp', '.swp', '.sqlite3-journal'}
EXCLUDE_FILES = {
    'VISION_SMOKE_TEST.json', '.DS_Store', 'Thumbs.db', 'desktop.ini', '.gitignore',
}

RELEASE_NOTES_TEMPLATE = """# Stellar {version}

Stellar is a privacy-first local assistant for coding, design, and understanding. Roblox
Studio connectivity through MCP and the Studio bridge is optional.

## In this archive

- Stellar {version} source: UI, local text model, retrieval, MCP server, Studio bridge/plugin.
- `model.pt` — the 891,904-parameter text checkpoint (28,800 updates).
- Three independent vision checkpoints: Celeron 5.5, Basite 5.5, Cerix 5.5 (`best.pt`).
  `last.pt` resume copies are kept in the Git repository, not in this archive.
- Documentation: README, model card, training reports, data licences, privacy notes.

## Honest status

- Text model: tiny and experimental. Retrieval over the bundled notes does the heavy lifting.
- Vision profiles: real image-conditioned models with unreliable captions. They do not
  understand application screenshots or Roblox scenes. Cerix still awaits its expanded-data
  continuation.
- No training is running; the checkpoints are saved results of earlier runs.
- No cloud inference, no pretrained weights, no telemetry.

## Start

Windows: double-click `run_app.cmd`, then open http://127.0.0.1:8766/.
Other systems: `python web_ui.py` after installing `torch`, `numpy`, `pillow`, and `mcp`.

The raw training photos are not included. Restore them with
`python prepare_vizwiz_subset.py --count 5000 --workers 4` if you intend to train.
"""


SLIM_EXCLUDES = {'last.pt'}


def included(path: Path, slim: bool = False) -> bool:
    if any(part in EXCLUDE_DIRS for part in path.parts):
        return False
    if path.name in EXCLUDE_FILES or path.suffix.lower() in EXCLUDE_SUFFIXES:
        return False
    if slim and path.name in SLIM_EXCLUDES:
        return False
    return True


def collect(slim: bool = False) -> list[Path]:
    files = [p for p in ROOT.rglob('*') if p.is_file() and included(p.relative_to(ROOT), slim)]
    return sorted(files, key=lambda p: p.as_posix())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--version', default='5.5.0')
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    parser.add_argument('--slim', action='store_true', help='Omit last.pt resume copies to keep the archive small.')
    args = parser.parse_args()

    required = [ROOT / 'model.pt'] + [ROOT / 'vision_models' / p / 'best.pt' for p in ('celeron', 'basite', 'cerix')]
    missing = [str(p.relative_to(ROOT)) for p in required if not p.exists()]
    if missing:
        raise SystemExit('Refusing to package; missing checkpoints: ' + ', '.join(missing))

    args.out.mkdir(parents=True, exist_ok=True)
    notes = args.out / f'RELEASE_NOTES-{args.version}.md'
    notes.write_text(RELEASE_NOTES_TEMPLATE.format(version=args.version), encoding='utf-8')

    archive = args.out / f'Stellar-{args.version}.zip'
    files = collect(slim=args.slim)
    prefix = f'Stellar-{args.version}'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for path in files:
            bundle.write(path, f'{prefix}/{path.relative_to(ROOT).as_posix()}')
        bundle.write(notes, f'{prefix}/RELEASE_NOTES.md')

    raw = archive.stat().st_size
    print(f'Wrote {archive} ({raw / 1_048_576:.1f} MiB, {len(files) + 1} files)')
    for path in files:
        if path.stat().st_size > 4 * 1_048_576:
            print(f'  large: {path.relative_to(ROOT).as_posix()} ({path.stat().st_size / 1_048_576:.1f} MiB)')


if __name__ == '__main__':
    main()
