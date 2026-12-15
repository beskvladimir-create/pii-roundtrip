"""Writes the tables of bench/presidio_configs/README*.md from results/presidio_configs/summary.json.

python -m bench.presidio_configs.readme
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from bench import ROOT

HERE = Path(__file__).parent
SETS = ["holdout7_uk", "nemotron_uk", "nemotron_uk_ids", "holdout8_us"]
ROWS = {
    "en": [
        ("presidio_bench", "Presidio, benchmark configuration (threshold 0.3, organisations on, phones GB)"),
        ("presidio_thr0", "the same, threshold 0"),
        ("presidio_default", "Presidio defaults (plus UK recognisers)"),
        ("presidio_gliner", "Presidio defaults + GLiNER Guard Omni, full recogniser"),
        ("snippet", "Presidio defaults + GLiNER Guard Omni, code of snippet.py"),
        ("gliner_guard", "GLiNER Guard Omni alone"),
        ("pii_roundtrip", "pii-roundtrip 1.3.0"),
    ],
    "ru": [
        ("presidio_bench", "Presidio, настройка бенчмарка (порог 0,3, организации включены, телефоны GB)"),
        ("presidio_thr0", "то же, порог 0"),
        ("presidio_default", "Presidio по умолчанию (и британские распознаватели)"),
        ("presidio_gliner", "Presidio по умолчанию + GLiNER Guard Omni, полный распознаватель"),
        ("snippet", "Presidio по умолчанию + GLiNER Guard Omni, код snippet.py"),
        ("gliner_guard", "GLiNER Guard Omni отдельно"),
        ("pii_roundtrip", "pii-roundtrip 1.3.0"),
    ],
}
HEAD = {
    "en": "| Tool | Set 7 UK | Nemotron UK | Nemotron UK + IDs | Set 8 US |\n|---|---|---|---|---|\n",
    "ru": "| Инструмент | Набор 7 UK | Nemotron UK | Nemotron UK + номера | Набор 8 US |\n|---|---|---|---|---|\n",
}


def pct(x: float, lang: str) -> str:
    s = f"{100 * x:.1f}"
    return s.replace(".", ",") if lang == "ru" else s


def cell(r: dict | None, key: str, lang: str) -> str:
    if r is None:
        return "n/a" if lang == "en" else "нет"
    _, share, (lo, hi) = r[key]
    return f"{pct(share, lang)}% [{pct(lo, lang)}; {pct(hi, lang)}]"


def table(summary: dict, key: str, lang: str) -> str:
    out = HEAD[lang]
    for tool, label in ROWS[lang]:
        out += f"| {label} | " + " | ".join(cell(summary.get(tool, {}).get(ds), key, lang) for ds in SETS) + " |\n"
    return out


def main() -> None:
    summary = json.loads((ROOT / "results/presidio_configs/summary.json").read_text())
    for name, lang in (("README.md", "en"), ("README.ru.md", "ru")):
        path = HERE / name
        text = path.read_text(encoding="utf-8")
        for key in ("leak", "leak_without_org"):
            block = f"<!-- table:{key} -->\n"
            new = block + table(summary, key, lang) + "<!-- end -->"
            text = re.sub(rf"{re.escape(block)}.*?<!-- end -->", lambda _m, new=new: new, text, flags=re.S)
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
