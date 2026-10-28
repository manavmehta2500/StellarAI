# Releasing Stellar

Every release is cut from a tagged commit on `main`, after the automated checks pass, and
attaches one ZIP that contains the source, documentation, and the three independent
checkpoints. Raw training photos (`vision_data/`) and user uploads are never included.

## 1. Prepare

```bash
# 1. Branding must be consistent in user-visible strings.
grep -rn "Stella\b" --include="*.py" --include="*.html" --include="*.md" --include="*.cmd" --include="*.bat" .
# 2. Bump the version in web_ui.py (VERSION), mcp_server.py (VERSION), and CHANGELOG.md.
```

Update `CHANGELOG.md` with the release date and a summary of user-visible changes. Update
`VISION_TRAINING_REPORT.md` if any training or evaluation happened — and never claim a
paused run is ongoing.

## 2. Verify

```bash
python -m compileall -q . -x 'data|vision_models|\.venv'
node --check <(sed -n '/<script>/,/<\/script>/p' ui/index.html)   # or rely on the test below
python -m unittest discover -s tests -v
python verify_model.py
```

Required before tagging:

- [ ] `model.pt` and all three `vision_models/*/best.pt` exist and load.
- [ ] `/api/status` reports `celeron`, `basite`, `cerix` as separate entries.
- [ ] A photo attachment routes to the selected local checkpoint and stays out of web search.
- [ ] Both MCP image tools work with a base64/data URL **and** an explicit `image_path`, over
      the wire, not just by importing the module.
- [ ] Branding check shows no leftover `Stella` in titles, headings, welcome text, MCP display
      name, docs, launch scripts, or package names.
- [ ] Model names `Celeron 5.5`, `Basite 5.5`, `Cerix 5.5` are unchanged.
- [ ] No `vision_data/`, `__pycache__/`, `.venv/`, `dist/`, or private photos in the tree.

## 3. Build the archive

```bash
python tools/make_release_zip.py --version 5.5.0
# writes dist/Stellar-5.5.0.zip and prints a file manifest summary
```

## 4. Tag and publish

```bash
git tag -a v5.5.0 -m "Stellar 5.5.0"
git push origin main --follow-tags
gh release create v5.5.0 dist/Stellar-5.5.0.zip \
  --title "Stellar 5.5.0" \
  --notes-file dist/RELEASE_NOTES-5.5.0.md
```

Release notes state plainly what works, what is experimental, and what is still weak. Do not
promise visual understanding, frontier-model quality, or Roblox scene comprehension.

## Versioning

`MAJOR.MINOR.PATCH` for the product. The model names keep their own `5.5` suffix and only
change when the weights are retrained to a new generation.
