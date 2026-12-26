# Design notes

Historical design notes and experiment write-ups. Not user documentation; for that see
the [README](../../README.md), [EDH guide](../edh-guide.md) and [changelog](../../CHANGELOG.md).

| File | What it is |
|---|---|
| [tech_spec.md](tech_spec.md) | Original technical specification (the `§` citations in source docstrings point here). |
| [template-classifier-plan.md](template-classifier-plan.md) | Plan for the rules-layer card role classifier (ramp, draw, removal, ...). |
| [template-categories.md](template-categories.md) | Strawman definitions and edge rulings for each classifier label. |
| [step5-design.md](step5-design.md) | Design for persisting and exposing predicted labels. |
| [rules-classifier-ship.md](rules-classifier-ship.md) | Ship decision for the rules-layer classifier. |
| [knn-vote-experiment.md](knn-vote-experiment.md) | KNN-vote layer over the rules residue (killed). |
| [zero-shot-classify-experiment.md](zero-shot-classify-experiment.md) | Zero-shot embedding classifier (killed). |
| [embedding-model-experiment.md](embedding-model-experiment.md) | Swapping the embedding model (killed). |
| [experiments.md](experiments.md) | Running register of all experiments with verdicts. |
| [hub.md](hub.md) | Spec for the Hub: pools of decks that share one copy of each card. |
| [archive/index.md](archive/index.md) | Retired process docs and the old work log. |
