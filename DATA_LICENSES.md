# Dataset attribution and redistribution notes

Applies to the vision training data bundled-by-reference in this project. Original
project notes (`data/general_notes.md`, `data/roblox_notes.md`) are written for Stellar and
are not third-party data; the Roblox Creator Hub Markdown pages under
`data/official_docs/` are quoted from Roblox public documentation for offline search.

## VizWiz-Captions 1.0

The current scratch-trained vision checkpoints use a reproducible subset of the VizWiz-Captions training split.

- **Creators:** VizWiz-Captions Consortium
- **Dataset page:** https://vizwiz.org/tasks-and-datasets/image-captioning/
- **License stated by the dataset:** Creative Commons Attribution 4.0 International (CC BY 4.0)
- **Attribution:** VizWiz-Captions Consortium, “VizWiz-Captions 1.0,” https://vizwiz.org
- **Subset selection:** 5,000 randomly selected images (seed 20261028), 4,250 train images and 750 validation images, with 21,862 non-rejected/non-precanned captions. The source photos depict varied real-world scenes and objects, not Roblox scenes.
- **Preparation:** `prepare_vizwiz_subset.py` requests only selected ZIP members through HTTPS byte ranges; it does not download the full 11.3 GB archive.

The training subset is for local experimentation. This project does not redistribute the source photos in its application ZIP. If you redistribute, reuse, or publish the photos or captions, independently follow the CC BY 4.0 terms and provide attribution. This dataset's license does not imply endorsement by the dataset creators. The trained model may still reproduce captions or reflect source-data errors; review outputs.

No pretrained model weights are used by the vision pipeline. Images and captions are used as training examples, and all three model weights are initialized from random values.


## User-uploaded images

The maintainer's private photo archive is not part of this repository, is not part of any
release archive, was not used to train any model, and is not redistributed here. Any image a
user attaches to the Stellar app stays in that user's own browser storage.

## Bundled documentation

`data/official_docs/` contains Markdown copies of public Roblox Creator Hub pages, used for
offline retrieval. They remain the property of Roblox Corporation and are included for
local reference only.
