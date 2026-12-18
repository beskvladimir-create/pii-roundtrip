"""Building REPORT and README from results/.

python -m bench.eval.report

All numbers in the documents are taken from results/metrics.json and results/cycle_metrics*.json;
the templates (docs/*.tpl.md, bench/eval/analysis*.md) contain only substitutions:

  {=tool|lang:sets|metric}  value with a 95% interval; metric: struct, names, leak, prec;
                            a trailing "+" adds the threshold verdict: {=pii_guard|ru:h3|leak+}
  {#tool|lang:sets|metric}  value only, without the interval
  {%tool|lang:sets|metric}  bare number for HTML attributes: 53.3
  metric clean / docs       number of documents without a leak and in total: {#pii_roundtrip|ru:h3|clean} of {#pii_roundtrip|ru:h3|docs}
  {~tool|lang:data|restore} restoration in the full cycle, the worse of the two models
                            (data: synthetic or holdout5); "+" adds the verdict;
                            data@model takes a single model: {~pii_guard|ru:holdout5@qwen3.5:9b|altered};
                            instead of restore a counter can be taken (altered, invented, labels_in_answer)
  tool: a tool name or best (the best existing tool for the reference's language)
  sets: h3 (the current held-out set, 5), ext (external sets without the tool's home set),
        ext-<tool> (external sets without another tool's home set),
        or set names separated by commas
  {BEST_RU}, {BEST_UK}      the best existing tool on the external sets
  {TABLE_RU_MASKING}       retrospective Russian masking comparison (results/ru_masking_comparison.json)
  {TABLE_HEADLINE}, {TABLE_PRECISION}, {TABLE_THRESHOLDS_RU}, {TABLE_THRESHOLDS_UK}
  {RU_STRUCT_CI} ... {UK_RESTORE_CI}, {ANON_PASS_SUMMARY}: the engine's verdict on set 3

The verdict rule is the same for everyone: "not met" if the whole 95% interval lies on the
wrong side of the threshold; "met" if all of it lies on the right side; otherwise "undetermined".
"""

from __future__ import annotations

import json
import math
import re
import sys

from bench import ROOT
from bench.eval.external import HOME_TOOL
from bench.eval.metrics import THRESHOLDS, wilson

RESULTS = ROOT / "results"
ENGINE = "pii_roundtrip"

EXTERNAL = {
    "ru": ["hivetrace_pii_bench", "redmadrobot_pii_benchmark"],
    "uk": ["nemotron_uk", "nemotron_uk_ids"],
}
DOWNLOAD_MAC = "https://huggingface.co/besktech/pii-roundtrip-app/resolve/main/pii-roundtrip-mac.dmg"
HOLDOUT = {"ru": "holdout7_ru", "uk": "holdout7_uk"}
HOLDOUT_NO = 7  # the number of the held-out set in the text
CYCLE_SET = "holdout7"  # the engine's round trip on that set
CYCLE_REF = "holdout5"  # the other configurations: last run on set 5 (not repeated on sets 6 and 7)
SYNTH = {"ru": "synthetic_ru", "uk": "synthetic_uk"}
TOOLS = [
    "pii_roundtrip",
    "pii_guard",
    "gliner_guard",
    "presidio",
    "privacy_filter",
    "prompt_anonymizer",
    "regex_baseline",
]
TOOL_NAME = {
    "en": {
        "pii_roundtrip": "pii-roundtrip",
        "pii_guard": "pii-guard",
        "gliner_guard": "GLiNER Guard Omni",
        "presidio": "Presidio",
        "privacy_filter": "OpenAI privacy-filter",
        "prompt_anonymizer": "Prompt Anonymizer",
        "regex_baseline": "Regular expressions with checksums",
    },
    "ru": {
        "pii_roundtrip": "pii-roundtrip",
        "pii_guard": "pii-guard",
        "gliner_guard": "GLiNER Guard Omni",
        "presidio": "Presidio",
        "privacy_filter": "OpenAI privacy-filter",
        "prompt_anonymizer": "Prompt Anonymizer",
        "regex_baseline": "Регулярные выражения с контрольными суммами",
    },
}
TOOL_NAME["tex"] = TOOL_NAME["en"]
COMPETITORS = [t for t in TOOLS if t != ENGINE]
# tools with their own restoration; the others only detect
NATIVE_RESTORE = {"pii_guard", "prompt_anonymizer", "pii_roundtrip"}
CYCLE_NAME = {
    "pii_guard": "pii-guard (свои теги)",
    "pii_guard+placeholders": "pii-guard + метки [TYPE_n]",
    "prompt_anonymizer": "Prompt Anonymizer (свои метки)",
    "gliner_guard+placeholders": "GLiNER Guard + метки [TYPE_n]",
    "pii_roundtrip": "pii-roundtrip",
    # format and prompt controls: the same answers with tolerant parsing, and runs with the
    # generic prompt
    "pii_guard~tolerant": "pii-guard (свои теги, терпимый разбор)",
    "pii_guard@generic": "pii-guard (свои теги, общий промпт)",
    "pii_guard@generic~tolerant": "pii-guard (свои теги, общий промпт, терпимый разбор)",
    "pii_guard+placeholders@generic": "pii-guard + метки [TYPE_n], общий промпт",
    "gliner_guard+placeholders@generic": "GLiNER Guard + метки [TYPE_n], общий промпт",
}
STATUS = {
    "en": {
        "met": "met",
        "not met": "not met",
        "undetermined": "undetermined",
        "borderline": "undetermined, borderline",
    },
    "ru": {
        "met": "пройден",
        "not met": "не пройден",
        "undetermined": "не определено",
        "borderline": "не определено, на границе",
    },
}
WORDS = {
    "en": {
        "na": "n/a",
        "not_measured": "not measured",
        "no_restore": "no restore step, not met",
        "reference": "for reference",
        "no_threshold": "no threshold",
        "no_verdict": "no verdict (see below)",
        "set5_no_verdict": "set 5, no verdict (see below)",
    },
    "ru": {
        "na": "нет",
        "not_measured": "не измерялось",
        "no_restore": "восстановления нет, не пройден",
        "reference": "справочно",
        "no_threshold": "без порога",
        "no_verdict": "без вердикта (см. ниже)",
        "set5_no_verdict": "набор 5, без вердикта (см. ниже)",
    },
}


# LaTeX: English wording, "%" escaped
STATUS["tex"] = STATUS["en"]
WORDS["tex"] = WORDS["en"]


# ---------- numbers ----------


def _digits(x: float) -> int:
    """One decimal, two just below 100% so that 99.98% is not shown as 100.0%."""
    return 2 if 0.9995 <= x < 1 else 1


def pct(x: float | None, lang: str) -> str:
    if x is None:
        return WORDS[lang]["na"]
    v = f"{100 * x:.{_digits(x)}f}%"
    if lang == "tex":
        return v.replace("%", "\\%")
    return v.replace(".", ",") if lang == "ru" else v


def interval(c, lang: str) -> str:
    if not c:
        return ""
    lo, hi = (f"{100 * c[0]:.{_digits(c[0])}f}", f"{100 * c[1]:.{_digits(c[1])}f}")
    if lang == "ru":
        lo, hi = lo.replace(".", ","), hi.replace(".", ",")
    return f" [{lo}; {hi}]"


def status_recall(rate, c, thr) -> str:
    if rate is None:
        return ""
    if c[1] < thr:
        return "not met"
    if c[0] >= thr:
        return "met"
    return "undetermined"


def status_leak(rate, c, thr) -> str:
    if rate is None:
        return ""
    if c[0] > thr:
        return "not met"
    if c[1] <= thr:
        return "met"
    return "undetermined"


def status(metric: str, rate, c) -> str:
    if metric == "leak":
        return status_leak(rate, c, THRESHOLDS["leak"])
    key = {"struct": "structured", "names": "names", "restore": "restore"}.get(metric)
    return status_recall(rate, c, THRESHOLDS[key]) if key else ""


def _result(m: dict, tool: str, ds: str) -> dict | None:
    return m.get(tool, {}).get(ds) or m.get(tool, {}).get(f"{ds}@300")


# Intervals of recall and masking precision come from the document-level cluster bootstrap
# (results/cluster_ci.json): values inside one document are not independent, so Wilson
# intervals over values are too narrow. Document-level leak rates keep Wilson intervals.
CLUSTER_METRIC = {"struct": "structured", "names": "names", "prec": "precision_fragments"}
# the home datasets of the engine's components (pii-guard and GLiNER Guard): reference only
ENGINE_HOME = {"hivetrace_pii_bench", "redmadrobot_pii_benchmark"}


def _cluster() -> dict:
    p = RESULTS / "cluster_ci.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _cluster_key(sets: list[str]) -> str:
    return "nemotron_uk+ids" if sets == ["nemotron_uk", "nemotron_uk_ids"] else "+".join(sets)


def stats(m: dict, tool: str, sets: list[str]) -> dict | None:
    """Totals across sets: recall of numbers and of names, share of documents with a leak,
    masking precision."""
    rows = [r for r in (_result(m, tool, ds) for ds in sets) if r]
    if not rows:
        return None
    acc = {"struct": [0, 0], "names": [0, 0], "leak": [0, 0], "prec": [0, 0]}
    for r in rows:
        for key, g in (("struct", "structured"), ("names", "names")):
            if r[g]["n"]:
                acc[key][0] += round(r[g]["recall"] * r[g]["n"])
                acc[key][1] += r[g]["n"]
        acc["leak"][0] += round(r["leak_rate"] * r["docs"])
        acc["leak"][1] += r["docs"]
        if r.get("masked_fragments"):
            acc["prec"][0] += r["masked_fragments_ok"]
            acc["prec"][1] += r["masked_fragments"]
    out: dict = {"sets": [ds for ds in sets if _result(m, tool, ds)]}
    cl = _cluster().get(tool, {}).get(_cluster_key(out["sets"]), {})
    for key, (k, n) in acc.items():
        boot = cl.get(CLUSTER_METRIC.get(key, ""))
        if boot and boot[0] == k and boot[1] == n:
            c = (boot[3], boot[4])
            if k == n and len(boot) > 5 and boot[5]:
                # nothing missed: the bootstrap collapses to a point, so the lower bound is the
                # one-sided 97.5% bound over documents with values, 0.025^(1/n), as for restoration
                c = (zero_error_bound(boot[5]), 1.0)
            out[key] = (k / n, c, n)
            out[key + "_seeds"] = cl.get(CLUSTER_METRIC[key] + "_seeds")
        else:
            out[key] = (k / n if n else None, wilson(k, n) if n else None, n)
    return out


def ext_sets(lang: str, tool: str) -> list[str]:
    """External sets of the language, excluding the tool's home set."""
    return [ds for ds in EXTERNAL[lang] if HOME_TOOL.get(ds) != tool]


def resolve_sets(spec: str, tool: str) -> tuple[str, list[str]]:
    lang, sets = spec.split(":", 1)
    if sets == "h3":
        return lang, [HOLDOUT[lang]]
    if sets == "ext":
        return lang, ext_sets(lang, tool)
    if sets.startswith("ext-"):
        return lang, ext_sets(lang, sets[4:])
    return lang, sets.split(",")


def best_tool(m: dict, lang: str) -> str:
    """The best of the existing tools on the external sets excluding its home set (the engine
    does not take part)."""

    def score(t: str) -> float:
        p = stats(m, t, ext_sets(lang, t))
        if not p or p["names"][0] is None:
            return -1
        leak = p["leak"][0] if p["leak"][0] is not None else 1
        return (p["struct"][0] or 0) + (p["names"][0] or 0) - leak

    return max((t for t in COMPETITORS if t in m), key=score)


def load_cycles() -> dict[str, dict]:
    out = {}
    # version 0.2 measures the round trip on the held-out set only; cycle_metrics.json holds version 0.1 runs
    for data, name in (
        ("holdout7", "cycle_metrics.holdout7.json"),
        ("holdout6", "cycle_metrics.holdout6.json"),
        ("holdout5", "cycle_metrics.holdout5.json"),
    ):
        p = RESULTS / name
        out[data] = json.loads(p.read_text()) if p.exists() else {}
    return out


def restore(cyc: dict, tool: str, lang: str, person: bool = False) -> tuple | None:
    """Restoration by the tool's own mechanism, the worse of the models: (share of occurrences,
    bootstrap interval over answers, occurrences, answers without errors, answers with labels).
    person=True: only the name placeholders [PERSON_n] (the sixth threshold, from set 7)."""
    rate = "restore_rate_person" if person else "restore_rate"
    worst = None
    for lm, a in cyc.get(tool, {}).items():
        usable = lm.startswith(lang) and a.get(rate) is not None
        if usable and (worst is None or a[rate] < worst[rate]):
            worst = a
    if not worst:
        return None
    n = worst["answers_with_person"] if person else worst["answers_with_labels"]
    return (
        worst[rate],
        tuple(worst["restore_ci_person" if person else "restore_ci"]),
        worst["person_labels" if person else "labels_in_answer"],
        n - worst["answers_with_failure"],
        n,
    )


def zero_error_bound(n: int) -> float:
    """0.025^(1/n), rounded down to 0.1 percentage points so that the shown bound is never
    above the true one (40 answers: 91.1%; 380 answers: 99.0%, exactly 99.03%)."""
    return math.floor(0.025 ** (1 / n) * 1000) / 1000


def restore_interval(r: tuple) -> tuple[float, float]:
    """The interval of the restored share: bootstrap over answers. With no failed placeholder the
    bootstrap collapses to a point, so the lower bound is the one-sided 97.5% bound over answers,
    0.025^(1/n): with 40 answers it is 91.2%, and about 370 answers are needed to reach 99%."""
    rate, c, _, _, n = r
    if rate == 1.0 and n:
        return (zero_error_bound(n), 1.0)
    return c


def restore_status(r: tuple) -> str:
    """Restored share of the placeholders the tool issued, threshold 99%, judged on the interval above."""
    return status_recall(r[0], restore_interval(r), THRESHOLDS["restore"])


def restore_cell(r: tuple, lang: str, with_status: bool = True) -> str:
    st = restore_status(r) if with_status else ""
    return f"{pct(r[0], lang)}{interval(restore_interval(r), lang)}" + (f" {STATUS[lang][st]}" if st else "")


def cell(rate, c, metric: str, lang: str, with_status: bool = True) -> str:
    if rate is None:
        return WORDS[lang]["na"]
    st = status(metric, rate, c) if with_status else ""
    return f"{pct(rate, lang)}{interval(c, lang)}" + (f" {STATUS[lang][st]}" if st else "")


def status_of(s: dict, metric: str) -> str:
    """The verdict; "borderline" when it changes with the bootstrap seed (seeds 0 to 5)."""
    rate, c, _ = s[metric]
    st = status(metric, rate, c)
    seeds = s.get(metric + "_seeds")
    if seeds and len({status(metric, rate, tuple(b)) for b in seeds}) > 1:
        return "borderline"
    return st


def cell_of(s: dict, metric: str, lang: str, with_status: bool = True) -> str:
    rate, c, _ = s[metric]
    if rate is None:
        return WORDS[lang]["na"]
    st = status_of(s, metric) if with_status else ""
    return f"{pct(rate, lang)}{interval(c, lang)}" + (f" {STATUS[lang][st]}" if st else "")


# ---------- substitutions in the text ----------

_REF = re.compile(r"\{([=#~%])([a-z_+@~]+)\|([a-z]{2}:[\w,.:@\-]+)\|([a-z_]+)(\+?)\}")


def _ref(m: dict, cycles: dict, match: re.Match, lang: str) -> str:
    kind, tool, spec, metric, plus = match.groups()
    if tool == "best":  # the best existing tool for the language of the reference
        tool = best_tool(m, spec.split(":", 1)[0])
    if kind == "~":
        lang_d, data = spec.split(":", 1)
        data, _, model = data.partition("@")
        by = cycles.get(data, {}).get(tool, {})
        if model:
            a = by.get(f"{lang_d}/{model}")
            if not a:
                raise KeyError(f"no full-cycle results for {match.group(0)}")
            if metric == "restore":
                n = a["answers_with_labels"]
                r = (a["restore_rate"], tuple(a["restore_ci"]), a["labels_in_answer"], n - a["answers_with_failure"], n)
                return restore_cell(r, lang, bool(plus))
            return str(a[metric])
        if metric != "restore":  # a count summed over both models
            rows = [a for lm, a in by.items() if lm.startswith(lang_d)]
            if not rows:
                raise KeyError(f"no full-cycle results for {match.group(0)}")
            if isinstance(rows[0][metric], list):  # document ids: the number of distinct documents
                return str(len({d for a in rows for d in a[metric]}))
            return str(sum(a[metric] for a in rows))
        r = restore(cycles.get(data, {}), tool, lang_d)
        if not r:
            raise KeyError(f"no full-cycle results for {match.group(0)}")
        return restore_cell(r, lang, bool(plus))
    _, sets = resolve_sets(spec, tool)
    s = stats(m, tool, sets)
    if metric in ("clean", "docs") and s:  # whole documents: without any leak, and in total
        rate, _, n = s["leak"]
        value = n - round(rate * n) if metric == "clean" else n
        return f"{value:,}".replace(",", "\u00a0" if lang == "ru" else ",")
    if not s or s[metric][0] is None:
        raise KeyError(f"no results for {match.group(0)}")
    rate, c, _ = s[metric]
    if kind == "#":
        return pct(rate, lang)
    if kind == "%":  # a bare number for HTML attributes: "53.3"
        return f"{100 * rate:.1f}"
    return cell_of(s, metric, lang, bool(plus))


def headline_table(m: dict, lang: str) -> str:
    """Share of documents with a leak on held-out set 5 for all tools."""
    head = "| Tool | Russian | UK English |" if lang == "en" else "| Инструмент | Русский | Британский английский |"
    rows = [head, "|---|---|---|"]
    for t in TOOLS:
        cells = []
        for lg in ("ru", "uk"):
            s = stats(m, t, [HOLDOUT[lg]])
            cells.append(cell_of(s, "leak", lang, False) if s else WORDS[lang]["na"])
        name = TOOL_NAME[lang][t]
        if t == ENGINE:
            name, cells = f"**{name}**", [f"**{c}**" for c in cells]
        rows.append(f"| {name} | {cells[0]} | {cells[1]} |")
    return "\n".join(rows)


def _supplement(name: str) -> dict:
    p = RESULTS / name
    return json.loads(p.read_text()) if p.exists() else {}


def ru_masking_table(data: dict) -> str:
    """Format the retrospective comparison from the stored measurement summary."""
    runs = data["runs"]
    rows = [
        "| Метрика | " + " | ".join(run["label"] for run in runs) + " |",
        "| --- |" + " ---: |" * len(runs),
    ]
    metrics = [
        ("Precision по символам", "precision"),
        ("Recall по символам", "recall"),
        ("F1 по символам", "f1"),
        ("Точность масок", "precision_any"),
        ("Полнота ФИО", "PERSON"),
        ("Полнота паспортов", "PASSPORT_RU"),
        ("Полнота адресов", "ADDRESS"),
        ("Полнота организаций", "ORG"),
        ("Документы с утечками", "leaks"),
        ("Документы с утечками при строгой проверке", "strict"),
    ]
    for title, key in metrics:
        values = [run[key] if key in run else run["recall_masked"].get(key) for run in runs]
        counts = key in ("leaks", "strict")
        if counts:
            cells = [str(v) for v in values]
        else:
            cells = ["нет" if v is None else "100%" if v == 1 else f"{100 * v:.2f}%".replace(".", ",") for v in values]
        measured = [v for v in values if v is not None]
        if measured and len(set(cells)) > 1:
            best = min(measured) if counts else max(measured)
            cells = [f"**{cell}**" if value == best else cell for value, cell in zip(values, cells, strict=True)]
        rows.append(f"| {title} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def strict_share(tool: str, sets) -> tuple | None:
    """The strict share of documents with a leak over one or several datasets: (rate, Wilson
    interval, documents), from results/strict_leaks.json."""
    sets = [sets] if isinstance(sets, str) else sets
    data = _supplement("strict_leaks.json").get(tool, {})
    rows = [data[ds]["all"] for ds in sets if ds in data]
    if not rows:
        return None
    k, n = sum(x["strict_docs"] for x in rows), sum(x["docs"] for x in rows)
    return (k / n, wilson(k, n), n)


def strict_table(lang: str) -> str:
    """Added after review, not pre-registered (results/strict_leaks.json): the held-out set (HOLDOUT), the
    share of documents with at least one value of the threshold types not fully masked, overall
    and among the documents that contain each group of types; Wilson intervals."""
    data = _supplement("strict_leaks.json")
    groups = ["numbers", "PERSON", "ADDRESS", "ORG"]
    if lang == "ru":
        head = "| Инструмент | Набор | Все документы | Номера | Имена | Адреса | Организации |"
    else:
        head = "| Tool | Set | All documents | Identifiers | Names | Addresses | Organisations |"
    rows = [head, "|---|---|---|---|---|---|---|"]
    for t in TOOLS:
        for lg in ("ru", "uk"):
            r = data.get(t, {}).get(HOLDOUT[lg])
            if not r:
                continue
            cells = [f"{pct(r['all']['rate'], lang)}{interval(r['all']['ci'], lang)}"]
            for g in groups:
                x = r["by_group"].get(g)
                cells.append(f"{pct(x['rate'], lang)}{interval(x['ci'], lang)}" if x else WORDS[lang]["na"])
            rows.append(f"| {TOOL_NAME[lang][t]} | {HOLDOUT[lg]} | " + " | ".join(cells) + " |")
    return "\n".join(rows) if len(rows) > 2 else ""


def cycle_extras_table(lang: str, data_set: str = CYCLE_SET) -> str:
    """Added after review, not pre-registered (results/cycle_extras*.json): the held-out set, answers
    with at least one failed occurrence (Clopper-Pearson interval) and restoration without the
    occurrences whose value had leaked into the cleaned input."""
    name = "cycle_extras.json" if data_set in ("holdout4", "holdout5") else f"cycle_extras.{data_set}.json"
    data = _supplement(name).get(data_set, {})
    if lang == "ru":
        head = "| Конфигурация | Язык, модель | Ответы с провалом | Восстановление без утёкших во вход значений |"
    else:
        head = "| Configuration | Language, model | Answers with a failure | Restoration without values leaked into the input |"
    rows = [head, "|---|---|---|---|"]
    for tool, by in data.items():
        if tool.startswith("_"):
            continue
        for lm, a in sorted(by.items()):
            n, k = a["answers_with_labels"], a["answers_with_failure"]
            share = (
                f"{k}/{n}, {pct(k / n, lang)}{interval(a['answers_with_failure_ci_clopper_pearson'], lang)}"
                if n
                else WORDS[lang]["na"]
            )
            clean = a["occurrences_without_input_leaks"]
            bad = a["occurrences_without_input_leaks_failed"]
            rest = (
                f"{pct(a['restore_rate_without_input_leaks'], lang)} ({clean - bad}/{clean})"
                if clean
                else WORDS[lang]["na"]
            )
            rows.append(f"| {tool} | {lm} | {share} | {rest} |")
    return "\n".join(rows) if len(rows) > 2 else ""


def value_fidelity_text(lang: str) -> str:
    """Pre-registered companion measure for held-out set 6 (results/cycle_extras.holdout6.json)."""
    vf = _supplement(f"cycle_extras.{CYCLE_SET}.json").get(CYCLE_SET, {}).get("_value_fidelity", {})
    if not vf:
        return WORDS[lang]["na"]
    names = {"ru": ("русский", "британский английский"), "en": ("Russian", "UK English")}[
        "ru" if lang == "ru" else "en"
    ]
    word = "из" if lang == "ru" else "of"
    return "; ".join(
        f"{nm}: {vf[lg]['lost']} {word} {vf[lg]['mentions']}"
        for nm, lg in zip(names, ("ru", "uk"), strict=True)
        if lg in vf
    )


def evaluator_versions_text(lang: str) -> str:
    """Failed occurrences of the engine on the held-out set with every evaluator version
    (results/evaluator_versions.<set>.json)."""
    ev = _supplement(f"evaluator_versions.{CYCLE_SET}.json")
    parts = []
    for lm in ("ru/qwen3.5:9b", "ru/gemma4:12b", "uk/qwen3.5:9b", "uk/gemma4:12b"):
        if lm not in ev:
            continue
        vs = sorted(k for k in ev[lm] if k.startswith("evaluator_"))
        parts.append(f"{lm}: " + " / ".join(str(ev[lm][v]["occurrences_failed"]) for v in vs))
    return "; ".join(parts) or WORDS[lang]["na"]


def stored_names_text(lang: str, data_set: str = CYCLE_SET) -> str:
    """Not pre-registered (results/stored_names.<set>.json, bench/eval/stored_names.py): Russian
    names stored in a wrong form, and restoration with their occurrences counted as failures."""
    sn = _supplement(f"stored_names.{data_set}.json")
    ru = sn.get("ru")
    if not ru or "restoration" not in sn:
        return WORDS[lang]["na"]
    c = ru["categories"]
    plural, gender = c.get("plural_form", 0), c.get("gender_or_case", 0)
    other = ru["wrong"] - plural - gender
    rest = sn["restoration"]
    if not plural and not gender:
        # set 7: no surname in the plural or another gender; the errors are in first names
        if lang == "ru":
            kinds = (
                f"из {ru['names']} русских имён в документах полного цикла {ru['wrong']} сохранены неверно "
                "(каждое расхождение с разметкой проверено вручную), почти все из-за имени или отчества: "
                "«Тимофя» и «Фадя» вместо «Тимофей» и «Фадей», «Данил» и «Гаврил» вместо «Данила» и «Гаврила», "
                "имя в косвенном падеже («Фортунату»), потерянное редкое имя или отчество с опечаткой"
            )
        else:
            kinds = (
                f"of {ru['names']} Russian names in the round-trip documents {ru['wrong']} were stored wrongly "
                "(every mismatch with the annotation checked by hand), nearly all in the first name or patronymic: "
                "\"Тимофя\" and \"Фадя\" for \"Тимофей\" and \"Фадей\", \"Данил\" and \"Гаврил\" for \"Данила\" "
                "and \"Гаврила\", a first name left in an oblique case (\"Фортунату\"), a rare first name or a "
                "misspelt patronymic dropped"
            )
        plural = gender = -1

    def cellr(x: dict) -> str:
        return f"{pct(x['rate'], lang)}{interval(x['ci'], lang)}"

    models = [m for m in ("qwen3.5:9b", "gemma4:12b") if f"ru/{m}" in rest]
    if lang == "ru":
        by = "по ручной проверке" if ru.get("reviewed_by_hand") else "по правилу, без ручной проверки"
        head = (
            kinds
            if plural < 0
            else (
                f"из {ru['names']} русских имён в документах полного цикла {ru['wrong']} сохранены неверно ({by}): "
                f"{plural} во множественном числе («Абрамов» как «Абрамы»), {gender} в другом роде или падеже, "
                f"{other} прочие (потеряна фамилия или инициалы, изменён порядок)"
            )
        )
        parts = [
            f"{m}: по всем выданным меткам {cellr(rest[f'ru/{m}']['all'])}, только по меткам имён "
            f"{cellr(rest[f'ru/{m}']['person'])}, ответов хотя бы с одной неверной фамилией "
            f"{rest[f'ru/{m}']['answers_with_a_wrong_name']} из {rest[f'ru/{m}']['all']['answers']}"
            f"{interval(rest[f'ru/{m}']['answers_with_a_wrong_name_ci'], lang)}"
            for m in models
        ]
        out = head + ". Восстановление с учётом этого: " + "; ".join(parts)
        return out.replace("неверной фамилией", "неверно сохранённым именем") if plural < 0 else out
    by = "checked by hand" if ru.get("reviewed_by_hand") else "by rule, not checked by hand"
    head = (
        kinds
        if plural < 0
        else (
            f"of {ru['names']} Russian names in the round-trip documents {ru['wrong']} were stored wrongly ({by}): "
            f"{plural} in the plural (\"Абрамов\" as \"Абрамы\"), {gender} in another gender or case, "
            f"{other} other (surname or initials dropped, order changed)"
        )
    )
    parts = [
        f"{m}: over all issued placeholders {cellr(rest[f'ru/{m}']['all'])}, over name placeholders only "
        f"{cellr(rest[f'ru/{m}']['person'])}, answers with at least one wrong surname "
        f"{rest[f'ru/{m}']['answers_with_a_wrong_name']} of {rest[f'ru/{m}']['all']['answers']}"
        f"{interval(rest[f'ru/{m}']['answers_with_a_wrong_name_ci'], lang)}"
        for m in models
    ]
    out = head + ". Restoration with this taken into account: " + "; ".join(parts)
    return out.replace("wrong surname", "wrongly stored name") if plural < 0 else out


def _load_cycle_set(name: str) -> dict:
    p = RESULTS / f"cycle_metrics.{name}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def engine_versions_table(lang: str) -> str:
    """pii-roundtrip 0.3 and 0.4 on the development data (held-out sets 4 and 5, cached detector
    spans) and on the external datasets, from results/engine_dev_0.3_0.4.json and
    results/engine_external_0.3_0.4.json. For reference: these sets were development data or were
    not used for tuning; the independent check of 0.4 is held-out set 6."""
    dev, ext = _supplement("engine_dev_0.3_0.4.json"), _supplement("engine_external_0.3_0.4.json")
    if lang == "ru":
        head = "| Набор | Строгий счёт 0.3 → 0.4 | Утечки 0.3 → 0.4 | Имена, адреса, организации 0.3 → 0.4 | Точность 0.3 → 0.4 |"
    else:
        head = "| Set | Strict 0.3 → 0.4 | Leaks 0.3 → 0.4 | Names, addresses, organisations 0.3 → 0.4 | Precision 0.3 → 0.4 |"
    rows = [head, "|---|---|---|---|---|"]
    for ds in ("holdout5_ru", "holdout5_uk", "holdout4_ru", "holdout4_uk"):
        if ds not in dev:
            continue
        a, b = dev[ds]["0.3"], dev[ds]["0.4"]
        f = (lambda x: f"{x:.2f}".replace(".", ",")) if lang == "ru" else (lambda x: f"{x:.2f}")
        rows.append(
            f"| {ds} | {a['strict']} → {b['strict']} из {a['docs']} | {f(a['leak'])}% → {f(b['leak'])}% | {f(a['names'])}% → {f(b['names'])}% | {f(a['prec'])}% → {f(b['prec'])}% |"
            if lang == "ru"
            else f"| {ds} | {a['strict']} → {b['strict']} of {a['docs']} | {f(a['leak'])}% → {f(b['leak'])}% | {f(a['names'])}% → {f(b['names'])}% | {f(a['prec'])}% → {f(b['prec'])}% |"
        )
    for ds in ("hivetrace_pii_bench", "redmadrobot_pii_benchmark", "nemotron_uk", "nemotron_uk_ids"):
        if ds not in ext:
            continue
        a, b = ext[ds]["0.3"], ext[ds]["0.4"]
        p = lambda x: pct(x, lang)  # noqa: E731
        rows.append(
            f"| {ds} | {p(a['strict'])} → {p(b['strict'])} | {p(a['leak_rate'])} → {p(b['leak_rate'])} | {p(a['names'])} → {p(b['names'])} | {p(a['precision_fragments'])} → {p(b['precision_fragments'])} |"
        )
    return "\n".join(rows) if len(rows) > 2 else ""


def precision_table(m: dict, lang: str) -> str:
    """Share of hidden fragments touching personal data, on held-out set 5."""
    head = "| Tool | Russian | UK English |" if lang == "en" else "| Инструмент | Русский | Британский английский |"
    rows = [head, "|---|---|---|"]
    for t in TOOLS:
        cells = []
        for lg in ("ru", "uk"):
            s = stats(m, t, [HOLDOUT[lg]])
            cells.append(cell_of(s, "prec", lang, False) if s and s["prec"][0] is not None else WORDS[lang]["na"])
        rows.append(f"| {TOOL_NAME[lang][t]} | {cells[0]} | {cells[1]} |")
    return "\n".join(rows)


def threshold_table(m: dict, cycles: dict, lang_data: str, lang: str) -> str:
    """The best existing tool and the engine on the same data: the external sets without that
    tool's home set, and the held-out set (HOLDOUT)."""
    x = best_tool(m, lang_data)
    ext = ext_sets(lang_data, x)
    h3 = [HOLDOUT[lang_data]]
    cols = [(x, ext), (ENGINE, ext), (x, h3), (ENGINE, h3)]
    n = TOOL_NAME[lang]
    if lang == "en":
        heads = [
            f"{n[x]}, external",
            f"{n[ENGINE]}, same external sets",
            f"{n[x]}, held-out set {HOLDOUT_NO}",
            f"{n[ENGINE]}, held-out set {HOLDOUT_NO}",
        ]
        labels = {
            "struct": "Structured identifiers ≥ 99%",
            "names": "Names, addresses, organisations ≥ 95%",
            "leak": "Documents with a leak ≤ 2%",
            "restore": "Restoration ≥ 99% (worse of two LLMs)",
            "restore_person": "Restoration of name placeholders ≥ 99% (worse of two LLMs, new)",
            "strict": "Documents with a value not fully masked ≤ 2% (strict, new)",
            "prec": "Masked fragments that contain personal data",
        }
        first = "Threshold"
    else:
        heads = [
            f"{n[x]}, внешние",
            f"{n[ENGINE]}, те же внешние наборы",
            f"{n[x]}, отложенный набор {HOLDOUT_NO}",
            f"{n[ENGINE]}, отложенный набор {HOLDOUT_NO}",
        ]
        labels = {
            "struct": "Номера ≥ 99%",
            "names": "Имена, адреса, организации ≥ 95%",
            "leak": "Документы с утечкой ≤ 2%",
            "restore": "Восстановление ≥ 99% (худшая из двух нейросетей)",
            "restore_person": "Восстановление меток имён ≥ 99% (худшая из двух нейросетей, новый)",
            "strict": "Документы со значением, скрытым не полностью ≤ 2% (строгий, новый)",
            "prec": "Скрытые фрагменты, содержащие персональные данные",
        }
        first = "Порог"
    rows = [f"| {first} | " + " | ".join(heads) + " |", "|---" * (len(heads) + 1) + "|"]
    for metric in ("struct", "names", "leak", "strict", "restore", "restore_person", "prec"):
        cells = []
        for tool, sets in cols:
            if metric == "restore_person":
                r = restore(cycles.get(CYCLE_SET, {}), tool, lang_data, person=True)
                if sets is h3 and tool == ENGINE and r:
                    cells.append(restore_cell(r, lang))
                else:
                    cells.append(WORDS[lang]["not_measured"])
                continue
            if metric == "restore":
                if sets is not h3:
                    cells.append(WORDS[lang]["not_measured"])
                elif tool not in NATIVE_RESTORE:
                    cells.append(WORDS[lang]["no_restore"])
                else:
                    r = restore(cycles.get(CYCLE_SET if tool == ENGINE else CYCLE_REF, {}), tool, lang_data)
                    if r and tool != ENGINE:
                        # 40 answers per model, and with qwen3.5:9b pii-guard's prompt leaves only 15
                        # with placeholders; a cell with one failure gets a narrower interval than a
                        # cell without failures, so no verdict is given (as in the paper)
                        cells.append(f"{restore_cell(r, lang, False)}, {WORDS[lang]['set5_no_verdict']}")
                    else:
                        cells.append(restore_cell(r, lang) if r else WORDS[lang]["na"])
                continue
            if metric == "strict":
                st = strict_share(tool, sets)
                if not st:
                    cells.append(WORDS[lang]["na"])
                elif sets is h3:
                    cells.append(cell(st[0], st[1], "leak", lang))
                else:  # pre-registered for the held-out set only
                    cells.append(f"{cell(st[0], st[1], 'leak', lang, False)}, {WORDS[lang]['reference']}")
                continue
            s = stats(m, tool, sets)
            if not s or s[metric][0] is None:
                cells.append(WORDS[lang]["na"])
            elif metric == "prec":
                cells.append(f"{cell_of(s, 'prec', lang, False)}, {WORDS[lang]['no_threshold']}")
            elif tool == ENGINE and set(sets) & ENGINE_HOME:
                # home datasets of the engine's components: shown for reference, no verdict
                cells.append(f"{cell_of(s, metric, lang, False)}, {WORDS[lang]['reference']}")
            else:
                cells.append(cell_of(s, metric, lang))
        rows.append(f"| {labels[metric]} | " + " | ".join(cells) + " |")
    sets_line = ", ".join(ext)
    rows.append("")
    rows.append(("External sets: " if lang == "en" else "Внешние наборы: ") + sets_line + ".")
    return "\n".join(rows)


def engine_values(m: dict, cycles: dict) -> dict:
    """The engine's verdict on held-out set 5 (independent check) for the {RU_STRUCT_CI}, etc.
    substitutions."""
    vals: dict = {}
    for lg, key in (("ru", "RU"), ("uk", "UK")):
        s = stats(m, ENGINE, [HOLDOUT[lg]])
        if not s:
            continue
        rows = {k.upper(): (s[k][0], s[k][1], status_of(s, k)) for k in ("struct", "names", "leak")}
        r = restore(cycles.get(CYCLE_SET, {}), ENGINE, lg)
        if r:
            rows["RESTORE"] = (r[0], restore_interval(r), restore_status(r))
        r = restore(cycles.get(CYCLE_SET, {}), ENGINE, lg, person=True)
        if r:
            rows["RESTORE_PERSON"] = (r[0], restore_interval(r), restore_status(r))
        st = strict_share(ENGINE, HOLDOUT[lg])
        if st:
            rows["STRICT"] = (st[0], st[1], status("leak", st[0], st[1]))
        vals[key] = rows
    return vals


VERDICT_GROUPS = {"met": ("met",), "undetermined": ("undetermined", "borderline"), "not met": ("not met",)}


def fill(text: str, m: dict, cycles: dict, lang: str) -> str:
    vals = engine_values(m, cycles)
    names = {
        "ru": {
            "STRUCT": "номера",
            "NAMES": "имена и адреса",
            "LEAK": "утечки",
            "STRICT": "строгий счёт утечек",
            "RESTORE": "восстановление",
            "RESTORE_PERSON": "восстановление меток имён",
        },
        "en": {
            "STRUCT": "identifiers",
            "NAMES": "names and addresses",
            "LEAK": "leaks",
            "STRICT": "strict leaks",
            "RESTORE": "restoration",
            "RESTORE_PERSON": "restoration of name placeholders",
        },
    }["ru" if lang == "ru" else "en"]
    summary = []
    for key, rows in vals.items():
        for metric, (rate, c, st) in rows.items():
            text = text.replace(f"{{{key}_{metric}}}", pct(rate, lang))
            text = text.replace(
                f"{{{key}_{metric}_CI}}", f"{pct(rate, lang)}{interval(c, lang)} {STATUS[lang].get(st, '')}".rstrip()
            )
        groups = {g: [names[k] for k, (_, _, st) in rows.items() if st in sts] for g, sts in VERDICT_GROUPS.items()}
        words = {"ru": ("пройдены", "не определены", "не пройдены"), "en": ("met", "undetermined", "not met")}
        w = dict(zip(VERDICT_GROUPS, words["ru" if lang == "ru" else "en"], strict=True))
        parts = "; ".join(f"{w[g]}: {', '.join(v)}" for g, v in groups.items() if v)
        if lang == "ru":
            where = "русский" if key == "RU" else "британский английский"
        else:
            where = "Russian" if key == "RU" else "UK English"
        summary.append(f"{where}: {parts}")
    joined = "; ".join(summary)
    text = text.replace("{ANON_PASS_SUMMARY_EN}", joined).replace("{ANON_PASS_SUMMARY}", joined)
    text = text.replace("{DOWNLOAD_MAC}", DOWNLOAD_MAC)
    text = text.replace("{BEST_RU}", TOOL_NAME[lang][best_tool(m, "ru")])
    text = text.replace("{BEST_UK}", TOOL_NAME[lang][best_tool(m, "uk")])
    text = text.replace("{TABLE_HEADLINE}", headline_table(m, lang))
    text = text.replace("{TABLE_PRECISION}", precision_table(m, lang))
    text = text.replace("{TABLE_THRESHOLDS_RU}", threshold_table(m, cycles, "ru", lang))
    text = text.replace("{TABLE_THRESHOLDS_UK}", threshold_table(m, cycles, "uk", lang))
    text = text.replace("{TABLE_STRICT}", strict_table(lang))
    text = text.replace("{TABLE_CYCLE_EXTRAS}", cycle_extras_table(lang))
    text = text.replace("{TABLE_CYCLE_EXTRAS_5}", cycle_extras_table(lang, "holdout5"))
    text = text.replace("{TABLE_ENGINE_VERSIONS}", engine_versions_table(lang))
    text = text.replace("{VALUE_FIDELITY}", value_fidelity_text(lang))
    text = text.replace("{EVALUATOR_VERSIONS_SET6}", evaluator_versions_text(lang))
    text = text.replace("{STORED_NAMES}", stored_names_text(lang))
    text = text.replace("{STORED_NAMES_5}", stored_names_text(lang, "holdout5"))
    text = text.replace("{STORED_NAMES_6}", stored_names_text(lang, "holdout6"))
    text = text.replace("{TABLE_CYCLE_EXTRAS_6}", cycle_extras_table(lang, "holdout6"))
    if "{TABLE_RU_MASKING}" in text:
        text = text.replace("{TABLE_RU_MASKING}", ru_masking_table(_supplement("ru_masking_comparison.json")))
    return _REF.sub(lambda mt: _ref(m, cycles, mt, lang), text)


# ---------- appendix with the full tables ----------


def build(m: dict, cycles: dict) -> str:
    L: list[str] = []
    L.append("Воспроизведение: `scripts/reproduce.sh`. Конфигурации запусков: `results/metrics.json` (`_config`).\n")

    L.append("### П1. Сводная таблица распознавания\n")
    L.append(
        "Полнота в режиме «скрыто целиком» (masked). 95% интервалы полноты и точности: кластерный бутстреп по документам (`results/cluster_ci.json`, 2000 повторов, зерно 0); интервалы доли документов с утечкой: Уилсон (подпись «Уилсон» у полноты и точности в выпусках 0.2.2 и 0.3.0 была ошибкой, исправлено 22.10.2026). Номера: паспорт, СНИЛС, ИНН, счёт, карта (RU); "
        "NHS, NI, карта, IBAN (UK). Утечки: доля документов, где после очистки осталось исходное значение. Точность: доля "
        "скрытых фрагментов, задевающих размеченные персональные данные. Отложенные наборы 1 и 2 с версии 0.2 служат для "
        "разработки и здесь не показаны; их однократные прогоны версии 0.1 приведены в выпуске 0.1.0.\n"
    )
    for lang in ("ru", "uk"):
        L.append(f"#### {'Русский' if lang == 'ru' else 'Британский английский'}\n")
        L.append("| Инструмент | Набор | Номера | Имена, адреса, организации | Утечки | Точность |")
        L.append("|---|---|---|---|---|---|")
        for tool in TOOLS:
            for ds in [HOLDOUT[lang], *EXTERNAL[lang], SYNTH[lang]]:
                s = stats(m, tool, [ds])
                if not s:
                    continue
                home = " (домашний)" if HOME_TOOL.get(ds) == tool else ""
                c = [
                    cell_of(s, k, "ru", False) + (f" n={s[k][2]}" if k != "prec" else "")
                    for k in ("struct", "names", "leak", "prec")
                ]
                L.append(f"| {TOOL_NAME['ru'][tool]} | {ds}{home} | " + " | ".join(c) + " |")
        L.append("")

    L.append("### П2. Пороги: лучший существующий инструмент и pii-roundtrip на одних и тех же данных\n")
    L.append(
        "Лучший инструмент выбирается по внешним наборам без его домашнего набора. Движок считается на тех же наборах и на "
        "отложенном наборе 5, которого не видел ни один инструмент. Русские внешние наборы использовались для разбора ошибок "
        "при разработке движка версии 0.1, поэтому для движка они не являются независимой проверкой.\n"
    )
    verdict_gap = {}
    for lang in ("ru", "uk"):
        L.append(f"#### {'Русский' if lang == 'ru' else 'Британский английский'}\n")
        L.append(threshold_table(m, cycles, lang, "ru"))
        L.append("")
        x = best_tool(m, lang)
        gaps = []
        for metric in ("struct", "names", "leak"):
            for sets, where in ((ext_sets(lang, x), "внешние"), ([HOLDOUT[lang]], f"набор {HOLDOUT_NO}")):
                s = stats(m, x, sets)
                if s and s[metric][0] is not None and status_of(s, metric) == "not met":
                    gaps.append(f"{metric} ({where})")
        if x not in NATIVE_RESTORE:
            gaps.append("восстановление (нет своего)")
        else:
            r = restore(cycles.get(CYCLE_REF, {}), x, lang)
            if r and status("restore", r[0], r[1]) == "not met":
                gaps.append("восстановление")
        verdict_gap[lang] = (x, gaps)

    L.append("### П3. Полный цикл (очистка, ответ нейросети, восстановление)\n")
    for data, title in (
        (CYCLE_SET, f"Отложенный набор {HOLDOUT_NO}, pii-roundtrip 0.4"),
        (CYCLE_REF, "Отложенный набор 5, все конфигурации (pii-roundtrip 0.3, оценщик версии 1)"),
    ):
        cyc = cycles.get(data, {})
        L.append(f"#### {title}\n")
        if not cyc:
            L.append("Не прогнан.\n")
            continue
        L.append(
            "Интервалы бутстрепом по ответам. «Свои метки»: выданные инструментом (дословно и искажённые нейросетью). "
            "«Выдумано»: метки, которых инструмент не выдавал; в долю восстановления не входят.\n"
        )
        L.append(
            "| Инструмент | Язык / модель | Свои метки в ответах | Дословно | Искажено | Выдумано нейросетью | Восстановлено | Потеряно значений | Документов с утечкой на входе |"
        )
        L.append("|---|---|---|---|---|---|---|---|---|")
        for tool, by in cyc.items():
            for lm, a in by.items():
                L.append(
                    f"| {CYCLE_NAME.get(tool, tool)} | {lm} | {a['labels_in_answer']} | {pct(a['exact_share'], 'ru')} | {a['altered']} | "
                    f"{a.get('invented', 0)} | {pct(a['restore_rate'], 'ru')}{interval(a['restore_ci'], 'ru')} | {a['values_lost']} | "
                    f"{a['docs_with_input_leak']} из {a['answers'] // 2} |"
                )
        L.append("")

    L.append("### П4. Показательные пропуски (до 10 на инструмент)\n")
    L.append(f"Сначала отложенный набор {HOLDOUT_NO}, затем внешние наборы без домашнего.\n")
    for tool in TOOLS:
        if tool not in m:
            continue
        seen, per_lang = set(), {"ru": [], "uk": []}
        for lang in ("ru", "uk"):
            for ds in [HOLDOUT[lang], *ext_sets(lang, tool)]:
                r = _result(m, tool, ds)
                if not r:
                    continue
                for t, v in r["per_type"].items():  # one example per type per set
                    for _, value in v["misses"]:
                        if (t, value) not in seen:
                            seen.add((t, value))
                            per_lang[lang].append(f"`{t}` в {ds}: «{value[:80]}»")
                            break
        ex = [per_lang[lg][i] for i in range(10) for lg in ("ru", "uk") if i < len(per_lang[lg])][:10]
        if ex:
            L.append(f"**{TOOL_NAME['ru'][tool]}**\n")
            L.extend(f"{i}. {e}" for i, e in enumerate(ex, 1))
            L.append("")

    L.append("### П5. Вердикт по порогам для существующих инструментов\n")
    named = {"struct": "номера", "names": "имена, адреса, организации", "leak": "утечки"}
    if any(g for _, g in verdict_gap.values()):
        L.append("**Технический разрыв есть.** Лучшие существующие инструменты не проходят пороги:\n")
        for lang, (x, gaps) in verdict_gap.items():
            if gaps:
                pretty = [re.sub(r"^(\w+)", lambda mt: named.get(mt.group(1), mt.group(1)), g) for g in gaps]
                L.append(
                    f"- {'русский' if lang == 'ru' else 'британский английский'}, {TOOL_NAME['ru'][x]}: {'; '.join(pretty)}"
                )
    else:
        L.append("**Технического разрыва нет:** лучшие инструменты проходят все пороги.")
    L.append("")
    return "\n".join(L)


def render(outreach: bool = True) -> dict[str, str]:
    """outreach=False leaves out the paper, the article and the posts (edited separately)."""
    """The generated documents: file name -> text. Every number in them comes from results/."""
    m = json.loads((RESULTS / "metrics.json").read_text())
    cycles = load_cycles()

    def tpl(path: str, lang: str) -> str:
        return fill((ROOT / path).read_text(encoding="utf-8"), m, cycles, lang)

    docs = {
        "REPORT.md": tpl("bench/eval/analysis.md", "ru")
        + "\n\n---\n\n## Приложение: полные таблицы\n\n"
        + build(m, cycles),
        "REPORT.en.md": tpl("bench/eval/analysis.en.md", "en"),
        "README.md": tpl("docs/README.tpl.md", "en"),
        "README.ru.md": tpl("docs/README.ru.tpl.md", "ru"),
    }
    # the preprint and the article, when their templates are present (they are not in the public export)
    for out, src, lang in (
        ("outreach/arxiv/main.tex", "outreach/arxiv/main.tpl.tex", "tex"),
        ("outreach/arxiv/paper.ru.md", "outreach/arxiv/paper.ru.tpl.md", "ru"),
        ("outreach/habr/article.ru.md", "outreach/habr/article.ru.tpl.md", "ru"),
        ("outreach/linkedin/post-v0.2.en.md", "outreach/linkedin/post-v0.2.en.tpl.md", "en"),
        ("outreach/linkedin/post-v0.2.ru.md", "outreach/linkedin/post-v0.2.ru.tpl.md", "ru"),
        ("site/index.html", "site/index.tpl.html", "en"),
        ("site/ru/index.html", "site/ru/index.tpl.html", "ru"),
    ):
        if (ROOT / src).exists() and (outreach or not out.startswith("outreach/")):
            docs[out] = tpl(src, lang)
    return docs


def main() -> None:
    # The preprint and the article in outreach/ are frozen at the version they were published
    # with (0.2); they are rebuilt only on request, because later code changes their figures.
    docs = render(outreach="--outreach" in sys.argv)
    for name, text in docs.items():
        (ROOT / name).write_text(text, encoding="utf-8")
    left = [name for name, text in docs.items() if re.search(r"\{[A-Z_]{4,}\}|\{[=#~%][a-z_]+\|", text)]
    print(", ".join(docs) + (f"; not filled: {left}" if left else ""))


if __name__ == "__main__":
    main()
