"""Comparison of engine variants on the development sets, with cached raw detector spans.

python -m bench.eval.variants build pii_guard holdout3_ru holdout3_uk ...
python -m bench.eval.variants build fastino_en holdout3_ru ...     # threshold 0.2, scores kept
python -m bench.eval.variants score holdout3_ru holdout3_uk ...    # every variant, JSON to stdout

Each detector's raw spans are computed once per document; a variant combines them, filters the
fastino spans at its threshold and runs the rules and pipeline stages of the current code.
Development sets only: never a held-out set before its one-time run.
"""

from __future__ import annotations

import json
import pickle
import sys
import time

from bench import ROOT
from bench.eval import metrics
from bench.eval.rescore_stored import SETS
from bench.eval.run import evaluate, load_docs, text_hash

CACHE = ROOT / "build" / "variants_cache"
RAW_THRESHOLD = 0.2
# US value types of the development set (bench/generator/us.py) are scored like the others
from bench.generator.broad import TECH_TYPES  # noqa: E402
from bench.generator.us import US_NUMBERS  # noqa: E402
from bench.runners.base import TYPES  # noqa: E402

TYPES.update(US_NUMBERS + TECH_TYPES)
metrics.STRUCTURED["uk"] = tuple(dict.fromkeys(metrics.STRUCTURED["uk"] + US_NUMBERS))
US_SETS = {
    "us_dev": (str(ROOT / "data" / "us_dev" / "us.jsonl"), "us"),
    "dev8_ru": (str(ROOT / "data" / "dev8" / "ru.jsonl"), "ru"),
    "dev8_uk": (str(ROOT / "data" / "dev8" / "uk.jsonl"), "uk"),
}
SETS = {**SETS, **US_SETS}


def engine_lang(lang: str) -> str:
    return "ru" if lang == "ru" else "en-GB"


def detector(name: str):
    from pii_roundtrip.adapters import GlinerDetector, PiiGuardDetector
    from pii_roundtrip.adapters.fastino import FastinoDetector

    return {"pii_guard": PiiGuardDetector, "omni": GlinerDetector}.get(name, FastinoDetector)()


def build(name: str, ds: str) -> None:
    from pii_roundtrip.adapters import fastino

    path, lang = SETS[ds]
    elang = engine_lang(lang)
    det = detector(name)
    if name.startswith("fastino") and name not in ("fastino_en", "fastino_ru", "fastino_x"):
        sys.exit(f"unknown detector {name}")
    if name == "fastino_ru" and lang != "ru":
        return
    if name == "pii_guard" and elang not in det.languages:
        return
    labels = {"fastino_ru": fastino.LABELS_RU, "fastino_x": fastino.LABELS_X}.get(name, fastino.LABELS_EN)
    out, chars, t0 = {}, 0, time.perf_counter()
    cpu0 = time.process_time()
    for d in load_docs(path):
        if name.startswith("fastino"):
            spans = det.scored(d["text"], labels, RAW_THRESHOLD)
        else:
            spans = [(s.type, s.start, s.end, 1.0) for s in det.detect(d["text"], elang)]
        out[text_hash(d["text"])] = spans
        chars += len(d["text"])
    wall, cpu = time.perf_counter() - t0, time.process_time() - cpu0
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{name}__{ds}.pkl").write_bytes(pickle.dumps({"spans": out, "wall": wall, "cpu": cpu, "chars": chars}))
    print(
        f"cached {name} / {ds}: {len(out)} docs, {wall:.0f} s wall, {cpu / chars * 1e4:.2f} cpu s/10k chars",
        file=sys.stderr,
    )


def load(name: str, ds: str) -> dict | None:
    f = CACHE / f"{name}__{ds}.pkl"
    return pickle.loads(f.read_bytes()) if f.exists() else None


class Combined:
    """Stands in for pii_roundtrip.detect.Models with cached spans of chosen detectors."""

    def __init__(self, parts: list[tuple[dict, float]]):
        self.parts = parts

    def detect(self, text: str, lang: str) -> list:
        from pii_roundtrip.detect import Span

        h = text_hash(text)
        out = []
        for cache, thr in self.parts:
            for t, s, e, c in cache["spans"].get(h, []):
                if c >= thr:
                    out.append(Span(t, s, e, "model"))
        return out


def run_variant(ds: str, fastino: str | None, thr: float, us_rules: bool, tech: bool = False) -> dict:
    from pii_roundtrip import rules
    from pii_roundtrip.detect import detect

    path, lang = SETS[ds]
    elang = engine_lang(lang)
    parts = [(c, 0.0) for c in (load("pii_guard", ds), load("omni", ds)) if c]
    seconds = sum(c["cpu"] for c, _ in parts)
    for f in (fastino or "").split("+"):
        if not f:
            continue
        fc = load(f"fastino_{f}", ds)
        if fc is None:
            return {}
        parts.append((fc, thr))
        seconds += fc["cpu"]
    models = Combined(parts)
    saved = rules.US_ENABLED, rules.TECH_ENABLED
    rules.US_ENABLED, rules.TECH_ENABLED = us_rules, tech
    try:
        docs = load_docs(path)
        t0 = time.process_time()
        preds = [
            [{"type": s.type, "start": s.start, "end": s.end} for s in detect(d["text"], elang, models)] for d in docs
        ]
        seconds += time.process_time() - t0
    finally:
        rules.US_ENABLED, rules.TECH_ENABLED = saved
    r = evaluate(docs, preds, "uk" if lang == "us" else lang)
    masked = sum(v["recall_masked"] * v["n"] for v in r["per_type"].values() if v["n"])
    n = sum(v["n"] for v in r["per_type"].values())
    chars = sum(len(d["text"]) for d in docs)
    return {
        "docs": r["docs"],
        "leak_docs_pct": round(100 * r["leak_rate"], 2),
        "hidden_pct": round(100 * masked / n, 2),
        "extra_pct": round(100 * (1 - r["precision_chars"]), 2),
        "cpu_s_per_10k_chars": round(seconds / chars * 1e4, 2),
        "cpu_s_per_10k_docs": round(seconds / len(docs) * 1e4, 1),
        "per_type": {t: round(100 * v["recall_masked"], 2) for t, v in r["per_type"].items() if v["n"]},
    }


VARIANTS = {
    "v1.0.1": (None, 0.0, False),
    **{f"+fastino_en@{t}": ("en", t, False) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    **{f"+fastino_ru@{t}": ("ru", t, False) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    "v1.0.1+US": (None, 0.0, True),
    **{f"+fastino_en@{t}+US": ("en", t, True) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    "v1.0.1+US+tech": (None, 0.0, True, True),
    **{f"+fastino_en@{t}+US+tech": ("en", t, True, True) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    **{f"+fastino_ru@{t}+US+tech": ("ru", t, True, True) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    **{f"+fastino_en+x@{t}+US+tech": ("en+x", t, True, True) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    **{f"+fastino_ru+x@{t}+US+tech": ("ru+x", t, True, True) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
}


def main() -> None:
    cmd, *args = sys.argv[1:]
    if cmd == "build":
        name, *sets = args
        for ds in sets:
            build(name, ds)
    elif cmd == "score":
        only = None
        if args and args[0].startswith("--variants="):
            only = args[0].split("=", 1)[1].split(",")
            args = args[1:]
        res = {}
        for ds in args:
            for v, (f, thr, us, *tech) in VARIANTS.items():
                if only and v not in only:
                    continue
                r = run_variant(ds, f, thr, us, bool(tech and tech[0]))
                if r:
                    res.setdefault(v, {})[ds] = r
                    print(
                        f"{v:20s} {ds:14s} leak {r['leak_docs_pct']:6.2f}% hidden {r['hidden_pct']:6.2f}% extra {r['extra_pct']:5.2f}%",
                        file=sys.stderr,
                    )
        json.dump(res, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
