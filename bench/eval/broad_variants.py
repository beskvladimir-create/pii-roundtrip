"""Engine variants on development set 9 (broad taxonomy), with cached raw detector spans.

python -m bench.eval.broad_variants build pii_guard|omni|fastino_en|fastino_broad   # both languages
python -m bench.eval.broad_variants score [choose|check]

Metrics follow the masking protocol of public PII benchmarks: a gold span is missed when no
character of it is masked and hidden when every non-space character is masked; extra masking is
the share of masked non-space characters outside the gold spans. Words are masked whole.
Texts with an even id are for choosing settings, odd ones for checking the choice.
"""

from __future__ import annotations

import json
import pickle
import sys
import time

from bench import ROOT

CACHE = ROOT / "build" / "variants_cache"
DATA = ROOT / "data" / "dev9"
RAW_THRESHOLD = 0.2
LANGS = {"ru": "ru", "uk": "en-GB"}


def docs(lang: str, half: str | None = None) -> list[dict]:
    out = [json.loads(x) for x in (DATA / f"{lang}.jsonl").open(encoding="utf-8")]
    if half:
        out = [d for d in out if (int(d["id"].split("-")[1]) % 2 == 0) == (half == "choose")]
    return out


def _key(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()[:16]


def build(name: str) -> None:
    from pii_roundtrip.adapters import GlinerDetector, PiiGuardDetector
    from pii_roundtrip.adapters import fastino as F

    for lang, elang in LANGS.items():
        if name == "pii_guard" and elang != "ru":
            continue
        det = {"pii_guard": PiiGuardDetector, "omni": GlinerDetector}.get(name, F.FastinoDetector)()
        labels = {"fastino_en": F.LABELS_EN, "fastino_broad": F.LABELS_BROAD}.get(name)
        out, chars, cpu0 = {}, 0, time.process_time()
        for d in docs(lang):
            if labels:
                spans = det.scored(d["text"], labels, RAW_THRESHOLD)
            else:
                spans = [(s.type, s.start, s.end, 1.0) for s in det.detect(d["text"], elang)]
            out[_key(d["text"])] = spans
            chars += len(d["text"])
        cpu = time.process_time() - cpu0
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / f"dev9_{name}__{lang}.pkl").write_bytes(pickle.dumps({"spans": out, "cpu": cpu, "chars": chars}))
        print(
            f"cached {name} / dev9 {lang}: {len(out)} docs, {cpu / max(chars, 1) * 1e4:.2f} cpu s/10k chars",
            file=sys.stderr,
        )


def load(name: str, lang: str) -> dict | None:
    f = CACHE / f"dev9_{name}__{lang}.pkl"
    return pickle.loads(f.read_bytes()) if f.exists() else None


class Combined:
    def __init__(self, parts):
        self.parts = parts

    def detect(self, text, lang):
        from pii_roundtrip.detect import Span

        k = _key(text)
        return [
            Span(t, s, e, "model") for c, thr in self.parts for t, s, e, conf in c["spans"].get(k, []) if conf >= thr
        ]


def _word_mask(text: str, spans) -> set[int]:
    m = set()
    for s, e in spans:
        while s > 0 and text[s - 1].isalnum():
            s -= 1
        while e < len(text) and text[e].isalnum():
            e += 1
        m.update(i for i in range(s, e) if not text[i].isspace())
    return m


def score(ds: list[dict], preds: list[list[tuple[int, int]]]) -> dict:
    gold = missed = hidden = extra = masked_all = 0
    per = {}
    for d, p in zip(ds, preds, strict=True):
        t = d["text"]
        mask = _word_mask(t, p)
        gpos = set()
        for g in d["entities"]:
            pos = {i for i in range(g["start"], g["end"]) if not t[i].isspace()}
            gpos |= pos
            gold += 1
            hit = bool(pos & mask)
            full = pos <= mask
            missed += not hit
            hidden += full
            a = per.setdefault(g["type"], [0, 0])
            a[0] += 1
            a[1] += not hit
        masked_all += len(mask)
        extra += len(mask - gpos)
    return {
        "missed_pct": round(100 * missed / gold, 2),
        "hidden_pct": round(100 * hidden / gold, 2),
        "extra_pct": round(100 * extra / max(masked_all, 1), 2),
        "missed_by_type": {k: round(100 * v[1] / v[0], 1) for k, v in sorted(per.items())},
    }


def run(lang: str, half: str, fastino: str | None, thr: float, mask_dates: bool, fastino_ru: bool = True) -> dict:
    from pii_roundtrip.detect import detect

    elang = LANGS[lang]
    parts = [(c, 0.0) for c in (load("pii_guard", lang), load("omni", lang)) if c]
    if fastino and (lang != "ru" or fastino_ru):
        parts.append((load(fastino, lang), thr))
    m = Combined(parts)
    ds = docs(lang, half)
    preds = [[(s.start, s.end) for s in detect(d["text"], elang, m, mask_dates=mask_dates)] for d in ds]
    r = score(ds, preds)
    r["docs"] = len(ds)
    return r


VARIANTS = {
    "v1.1.0": ("fastino_en", 0.7, False, False),
    "v1.1.0+dates": ("fastino_en", 0.7, True, False),
    **{f"broad@{t}": ("fastino_broad", t, True, True) for t in (0.3, 0.4, 0.5, 0.6, 0.7)},
    **{f"en_labels_both@{t}+dates": ("fastino_en", t, True, True) for t in (0.5, 0.7)},
}


def main() -> None:
    cmd, *args = sys.argv[1:]
    if cmd == "build":
        for n in args:
            build(n)
        return
    half = args[0] if args else "choose"
    res = {}
    for v, (f, thr, md, fru) in VARIANTS.items():
        for lang in LANGS:
            r = run(lang, half, f, thr, md, fru)
            res.setdefault(v, {})[lang] = r
            print(
                f"{v:24s} {lang} missed {r['missed_pct']:6.2f}% hidden {r['hidden_pct']:6.2f}% extra {r['extra_pct']:5.2f}%  {r['missed_by_type']}",
                file=sys.stderr,
            )
    json.dump(res, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
