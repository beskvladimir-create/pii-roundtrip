"""Leak shares from the saved predictions: all types, without organisations, and without
organisations and addresses; plus masking precision.

python -m bench.presidio_configs.analyze  -> results/presidio_configs/summary.json and a table
"""

from __future__ import annotations

import json

from bench.eval import metrics
from bench.eval.run import evaluate, load_docs
from bench.presidio_configs.variants import DATASETS, OUT

TOOLS = [
    "presidio_bench",
    "presidio_thr0",
    "presidio_default",
    "presidio_gliner",
    "snippet",
    "gliner_guard",
    "pii_roundtrip",
]


def main() -> None:
    res: dict = {}
    for tool in TOOLS:
        for ds, path in DATASETS.items():
            f = OUT / tool / f"{ds}.jsonl"
            if not f.exists():
                continue
            docs = load_docs(str(path))
            preds = {p["id"]: p["pred"] for p in load_docs(str(f))}
            ordered = [preds[d["id"]] for d in docs]
            n = all_ = no_org = names_ids = 0
            for d, p in zip(docs, ordered, strict=True):
                leaked = set(metrics.leaked_values(d, metrics.mask_text(d["text"], p)))
                types = {e["type"] for e in d["entities"] if e["value"] in leaked}
                n += 1
                all_ += bool(types)
                no_org += bool(types - {"ORG"})
                names_ids += bool(types - {"ORG", "ADDRESS"})
            ev = evaluate(docs, ordered, "uk")
            r = {
                "docs": n,
                "leak": [all_, all_ / n, metrics.wilson(all_, n)],
                "leak_without_org": [no_org, no_org / n, metrics.wilson(no_org, n)],
                "leak_without_org_address": [names_ids, names_ids / n, metrics.wilson(names_ids, n)],
                "precision_any": ev["precision_any"],
            }
            res.setdefault(tool, {})[ds] = r
            print(
                f"{tool:17} {ds:16} leak {r['leak'][1]:.3f}  no-org {r['leak_without_org'][1]:.3f}"
                f"  no-org-address {r['leak_without_org_address'][1]:.3f}  precision {r['precision_any']:.3f}"
            )
    (OUT / "summary.json").write_text(json.dumps(res, indent=1, default=float) + "\n")


if __name__ == "__main__":
    main()
