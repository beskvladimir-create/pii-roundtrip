"""Runs the code of snippet.py, unchanged, on the four datasets.

python -m bench.presidio_configs.snippet_eval
GLiNER Guard Omni is loaded from the local snapshot at the pinned revision (no network).
Predictions go to results/presidio_configs/snippet/<dataset>.jsonl.
"""

from __future__ import annotations

import json

import gliner2

from bench.eval.run import load_docs, postprocess
from bench.runners.base import Span
from bench.runners.gliner_guard_runner import MODEL, REVISION
from pii_roundtrip.adapters._hub import local_snapshot

_orig = gliner2.GLiNER2.from_pretrained.__func__


def _local(cls, name, *a, **k):
    if name == MODEL:
        name = local_snapshot(name, REVISION, True)
    return _orig(cls, name, *a, **k)


gliner2.GLiNER2.from_pretrained = classmethod(_local)

from bench.presidio_configs import snippet  # noqa: E402
from bench.presidio_configs.variants import DATASETS, OUT  # noqa: E402


def main() -> None:
    for ds, path in DATASETS.items():
        out = OUT / "snippet" / f"{ds}.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            for d in load_docs(str(path)):
                rs = snippet.analyzer.analyze(d["text"], language="en")
                p = postprocess([Span(r.entity_type, r.start, r.end) for r in rs], d["text"])
                f.write(json.dumps({"id": d["id"], "pred": p}) + "\n")
        print(ds, flush=True)


if __name__ == "__main__":
    main()
