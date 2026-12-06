"""Date and time rules and the broad engine: dates are found always and masked only on request."""

from pii_roundtrip import Engine, rules
from pii_roundtrip.adapters import fastino
from pii_roundtrip.detect import Models


def dates(text: str, lang: str) -> set[str]:
    return {text[h.start : h.end] for h in rules.find(text, lang) if h.type == "DATE"}


def test_russian_dates():
    t = "Договор от 05.03.2021 г., продлён «5» мая 2019 г., оплачен в 2020 году в 14:30."
    found = dates(t, "ru")
    assert any("05.03.2021" in d for d in found)
    assert any("мая 2019" in d for d in found)
    assert any("2020" in d for d in found)
    assert "14:30" in found


def test_english_dates():
    t = "Signed on 3 March 2020, renewed March 5, 2019, started June 2015, call at 7 pm or 2024-01-31T10:00."
    found = " | ".join(dates(t, "en-GB"))
    for part in ("3 March 2020", "March 5, 2019", "June 2015", "7 pm", "2024-01-31"):
        assert part in found, part


def test_decimal_is_not_time():
    assert not dates("Pi is about 3.14 and the rate is 12.50.", "en-GB")


def test_dates_masked_only_on_request():
    t = "Встреча 05.03.2021 в 14:30."
    plain = Engine(Models(use_pii_guard=False, use_gliner=False))
    masked = Engine(Models(use_pii_guard=False, use_gliner=False), mask_dates=True)
    assert not [s for s in plain.spans(t, "ru") if s.type == "DATE"]
    assert {t[s.start : s.end] for s in masked.spans(t, "ru") if s.type == "DATE"} >= {"05.03.2021", "14:30"}


def test_broad_engine_config():
    e = Engine.broad()
    assert e.mask_dates
    assert e.models.fastino_threshold == fastino.BROAD_THRESHOLD
    assert e.models.fastino_labels["ru"] is fastino.LABELS_BROAD
