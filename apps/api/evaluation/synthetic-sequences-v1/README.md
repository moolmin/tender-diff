# Synthetic sequence dataset v1

All procurement entities and terms in this fixture are fictional. `dataset.json`, the source text files, and `scripted-predictions/extraction.json` are the hand-authored canonical data. Annotations are `synthetic_by_construction`, not human reviewed. Scripted predictions are deterministic fixtures with intentional errors, not evaluation results. The set includes three wholly correct, name-consistent scripted cases for testing reconciliation; other cases contain controlled errors for evaluation.

The `deadline-shift` ground truth records the submission deadline as metadata and its amendment updates that metadata. The current V9 resolver cannot apply metadata amendments, so this fixture measures a reconciliation limitation rather than an annotation mismatch.

Regenerate PDFs and refresh their hashes and page counts with `.venv/bin/python evaluation/synthetic-sequences-v1/generate_dataset.py` from `apps/api`. The renderer does not generate ground truth or predictions.
