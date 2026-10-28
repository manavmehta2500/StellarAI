# Restoring the vision training pictures

The handoff/application ZIP intentionally omits the raw photos: the selected VizWiz-Captions subset is about 2.44 GB, too large for a practical conversation attachment and unnecessary for inference with the saved `.pt` checkpoints.

To continue/fine-tune the vision models, install `torch`, `numpy`, and `pillow`, ensure at least 4 GB of free disk space, then run from this project folder:

```bash
python prepare_vizwiz_subset.py --count 5000 --workers 4
```

The script uses HTTP byte ranges to retrieve only the selected images from the official VizWiz archive, reconstructs `vision_data/vizwiz/train.jsonl`, `val.jsonl`, and `subset_manifest.json`, and skips image files already present. It does not download the full 11.3 GB archive. The deterministic subset is 5,000 photos, 4,250 train / 750 validation, with 21,862 filtered captions.

Dataset page: https://vizwiz.org/tasks-and-datasets/image-captioning/
License stated by the source: CC BY 4.0. Attribution: VizWiz-Captions Consortium, “VizWiz-Captions 1.0,” https://vizwiz.org. Full attribution/redistribution guidance is in `DATA_LICENSES.md`.

The photos are everyday real-world scenes, not Roblox gameplay. Downloading this training subset does not make the checkpoints reliable at Roblox scenes.
