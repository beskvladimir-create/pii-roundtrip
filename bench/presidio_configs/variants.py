"""Presidio in four configurations, GLiNER Guard Omni and pii-roundtrip on English data.

python -m bench.presidio_configs.variants <tool> [<tool> ...] [--ds=holdout7_uk,...]
tools: presidio_bench, presidio_thr0, presidio_default, presidio_gliner, gliner_guard, pii_roundtrip
Predictions go to results/presidio_configs/<tool>/<dataset>.jsonl.
"""

from __future__ import annotations

import copy
import json
import sys
import time

from bench import ROOT
from bench.eval.holdout import set_langs
from bench.eval.run import load_docs, postprocess
from bench.runners.base import Span, resolve_overlaps

OUT = ROOT / "results/presidio_configs"
DATASETS = {
    "holdout7_uk": ROOT / "data/holdout7/uk.jsonl",
    "nemotron_uk": ROOT / "data/external/nemotron_uk.jsonl",
    "nemotron_uk_ids": ROOT / "data/external/nemotron_uk_ids.jsonl",
    "holdout8_us": ROOT / "data/holdout8/us.jsonl",
}
# labels_to_ignore exactly as in presidio_analyzer/conf/default.yaml
DEFAULT_IGNORE = [
    "ORGANIZATION",
    "CARDINAL",
    "EVENT",
    "LANGUAGE",
    "LAW",
    "MONEY",
    "ORDINAL",
    "PERCENT",
    "PRODUCT",
    "QUANTITY",
    "WORK_OF_ART",
]

# US identifier types count as structured, as bench/eval/holdout.py does for set 8
set_langs("holdout8")


def guard_runner():
    """GLiNER Guard Omni from the local snapshot at the pinned revision (no network)."""
    from gliner2 import GLiNER2

    from bench.runners import gliner_guard_runner as g
    from pii_roundtrip.adapters._hub import local_snapshot

    r = object.__new__(g.GlinerGuardRunner)
    r.model = GLiNER2.from_pretrained(local_snapshot(g.MODEL, g.REVISION, True))
    return r


def presidio_engine(default_ignore: bool, gliner: bool):
    from presidio_analyzer import AnalyzerEngine, EntityRecognizer, RecognizerRegistry, RecognizerResult
    from presidio_analyzer.nlp_engine import NlpEngineProvider
    from presidio_analyzer.predefined_recognizers import (
        PhoneRecognizer,
        UkDrivingLicenceRecognizer,
        UkNinoRecognizer,
        UkPassportRecognizer,
        UkPostcodeRecognizer,
    )

    from bench.runners import presidio_runner as pr

    conf = copy.deepcopy(pr.NLP_CONFIG)
    conf["models"] = [m for m in conf["models"] if m["lang_code"] == "en"]
    if default_ignore:
        conf["ner_model_configuration"]["labels_to_ignore"] = DEFAULT_IGNORE
    nlp = NlpEngineProvider(nlp_configuration=conf).create_engine()
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.load_predefined_recognizers(languages=["en"], nlp_engine=nlp)
    if not default_ignore:
        # the benchmark's configuration for the British sets: phone region GB only
        registry.remove_recognizer("PhoneRecognizer")
        registry.add_recognizer(PhoneRecognizer(supported_language="en", supported_regions=["GB"]))
    for cls in (UkNinoRecognizer, UkPostcodeRecognizer, UkPassportRecognizer, UkDrivingLicenceRecognizer):
        if cls not in {type(r) for r in registry.recognizers}:
            registry.add_recognizer(cls())
    if gliner:
        runner = guard_runner()
        to_presidio = {"PERSON": "PERSON", "ADDRESS": "LOCATION", "ORG": "ORGANIZATION"}
        # fmt: off
        ents = sorted(set(to_presidio.values()) | {
            "EMAIL", "PHONE", "CARD", "NATIONAL_ID", "DOCUMENT_ID", "DATE_OF_BIRTH", "DATE", "IBAN",
            "NHS", "NINO", "SOCIAL", "CRYPTO", "PRODUCT", "PASSPORT_UK",
        })
        # fmt: on

        class GlinerGuardRecognizer(EntityRecognizer):
            def load(self):
                pass

            def analyze(self, text, entities, nlp_artifacts=None):
                return [
                    RecognizerResult(to_presidio.get(s.type, s.type), s.start, s.end, 0.85)
                    for s in runner.detect(text, "uk")
                ]

        registry.add_recognizer(
            GlinerGuardRecognizer(supported_entities=ents, supported_language="en", name="GlinerGuardRecognizer")
        )
    return AnalyzerEngine(nlp_engine=nlp, registry=registry, supported_languages=["en"])


class PresidioVariant:
    def __init__(self, threshold: float, default_ignore: bool, gliner: bool):
        from bench.runners import presidio_runner as pr

        self.map = {**pr.TYPE_MAP, "LOCATION": "ADDRESS", "ORGANIZATION": "ORG"}
        self.engine, self.thr = presidio_engine(default_ignore, gliner), threshold

    def detect(self, text: str, lang: str) -> list[Span]:
        res = self.engine.analyze(text=text, language="en", score_threshold=self.thr)
        return resolve_overlaps([Span(self.map.get(r.entity_type, r.entity_type), r.start, r.end) for r in res])


def make(tool: str):
    from bench.runners.presidio_runner import SCORE_THRESHOLD

    if tool == "presidio_bench":  # as bench/runners/presidio_runner.py for the British sets
        return PresidioVariant(SCORE_THRESHOLD, False, False)
    if tool == "presidio_thr0":
        return PresidioVariant(0, False, False)
    if tool == "presidio_default":  # Presidio's defaults plus the UK recognisers
        return PresidioVariant(0, True, False)
    if tool == "presidio_gliner":
        return PresidioVariant(0, True, True)
    if tool == "gliner_guard":
        return guard_runner()
    if tool == "pii_roundtrip":
        from bench.runners.pii_roundtrip_runner import PiiRoundtripRunner

        return PiiRoundtripRunner()
    raise SystemExit(f"unknown tool {tool}")


def main() -> None:
    args = sys.argv[1:]
    only = [a.split("=", 1)[1].split(",") for a in args if a.startswith("--ds=")]
    for tool in [a for a in args if not a.startswith("--ds=")]:
        t = make(tool)
        for ds, path in DATASETS.items():
            if only and ds not in only[0]:
                continue
            docs = load_docs(str(path))
            out = OUT / tool / f"{ds}.jsonl"
            out.parent.mkdir(parents=True, exist_ok=True)
            t0 = time.time()
            with out.open("w", encoding="utf-8") as f:
                for d in docs:
                    # pii-roundtrip takes the document's language; the others see English
                    lang = "us" if (d.get("lang") == "us" and tool == "pii_roundtrip") else "uk"
                    p = postprocess(t.detect(d["text"], lang), d["text"])
                    f.write(json.dumps({"id": d["id"], "pred": p}, ensure_ascii=False) + "\n")
            print(f"{tool} {ds}: {len(docs)} texts in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
