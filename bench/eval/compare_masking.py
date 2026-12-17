"""Compare cached masking predictions without running any models.

Use --run LABEL COMMIT PREDICTIONS for each configuration. The prediction file
must contain every document of the specified dataset, with matching text hashes.
The JSON output is used by the report generator for retrospective comparisons.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from bench.eval import metrics
from bench.eval.run import evaluate, load_docs, text_hash


def positions(text: str, spans: list[dict]) -> set[int]:
    return {i for span in spans for i in range(span["start"], span["end"]) if not text[i].isspace()}


def score(docs: list[dict], path: Path, lang: str) -> dict:
    rows = {(row["id"], row["h"]): row for row in load_docs(str(path))}
    ordered = [rows[(doc["id"], text_hash(doc["text"]))] for doc in docs]
    predictions = [row["pred"] for row in ordered]
    gold_chars = masked_chars = covered_chars = strict = 0
    types = metrics.STRUCTURED[lang] + metrics.NAMES
    for doc, pred in zip(docs, predictions, strict=True):
        text = doc["text"]
        gold = positions(text, doc["entities"])
        masked = positions(text, pred)
        gold_chars += len(gold)
        masked_chars += len(masked)
        covered_chars += len(gold & masked)
        strict += any(
            ent["type"] in types
            and metrics._essential_positions(text, ent["start"], ent["end"])
            and not metrics._covered_loose(text, ent["start"], ent["end"], pred)
            for ent in doc["entities"]
        )
    result = evaluate(docs, predictions, lang)
    return {
        "prediction_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "code_versions": sorted({row["v"] for row in ordered}),
        "precision": covered_chars / masked_chars if masked_chars else None,
        "recall": covered_chars / gold_chars if gold_chars else None,
        "f1": 2 * covered_chars / (gold_chars + masked_chars) if gold_chars + masked_chars else None,
        "precision_any": result["precision_any"],
        "recall_masked": {kind: value["recall_masked"] for kind, value in result["per_type"].items()},
        "leaks": round(result["leak_rate"] * len(docs)),
        "strict": strict,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--run", nargs=3, action="append", required=True, metavar=("LABEL", "COMMIT", "PREDICTIONS"))
    args = ap.parse_args()
    docs = load_docs(str(args.dataset))
    if not docs:
        ap.error("dataset is empty")
    lang = docs[0]["lang"]
    runs = [{"label": label, "commit": commit, **score(docs, Path(path), lang)} for label, commit, path in args.run]
    print(
        json.dumps(
            {
                "dataset": args.dataset.as_posix(),
                "sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
                "docs": len(docs),
                "runs": runs,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
