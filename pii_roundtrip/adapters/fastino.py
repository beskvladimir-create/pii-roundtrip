"""GLiNER2-PII (fastino) through GLiNER2: a second zero-shot detector for Russian and English.

The model is trained on synthetic texts in seven European languages and conditions on the
labels passed at inference time. The label set, the threshold and the languages it runs on were
chosen on the project's own development sets: English labels at 0.7, English documents only.
"""

from __future__ import annotations

import threading

from pii_roundtrip.adapters._hub import local_snapshot
from pii_roundtrip.adapters.gliner import chunks
from pii_roundtrip.errors import ModelsNotAvailableError

MODEL = "fastino/gliner2-privacy-filter-PII-multi"
REVISION = "c153999da5f4c509df4322b0c6a1baf3d2c284d7"
THRESHOLD = 0.7

# label -> engine type; the English labels are the model card's own taxonomy
LABELS_EN = {
    "person": "PERSON",
    "first_name": "PERSON",
    "last_name": "PERSON",
    "date_of_birth": "DATE_OF_BIRTH",
    "email": "EMAIL",
    "phone_number": "PHONE",
    "address": "ADDRESS",
    "street_address": "ADDRESS",
    "city": "ADDRESS",
    "postal_code": "ADDRESS",
    "national_id_number": "ID",
    "passport_number": "ID",
    "drivers_license_number": "ID",
    "tax_id": "ID",
    "bank_account": "ACCOUNT",
    "routing_number": "ACCOUNT",
    "iban": "IBAN",
    "card_number": "CARD",
    "username": "ACCOUNT",
    "account_id": "ACCOUNT",
}
LABELS_RU = {
    "имя человека": "PERSON",
    "имя": "PERSON",
    "фамилия": "PERSON",
    "дата рождения": "DATE_OF_BIRTH",
    "электронная почта": "EMAIL",
    "номер телефона": "PHONE",
    "адрес": "ADDRESS",
    "улица и дом": "ADDRESS",
    "город": "ADDRESS",
    "почтовый индекс": "ADDRESS",
    "номер документа, удостоверяющего личность": "ID",
    "номер паспорта": "ID",
    "номер водительского удостоверения": "ID",
    "ИНН": "ID",
    "номер банковского счёта": "ACCOUNT",
    "БИК банка": "ACCOUNT",
    "IBAN": "IBAN",
    "номер банковской карты": "CARD",
    "логин": "ACCOUNT",
    "идентификатор аккаунта": "ACCOUNT",
}
# technical and location labels, an optional addition to either set
LABELS_X = {
    "ip_address": "IP",
    "password": "SECRET",
    "api_key": "SECRET",
    "access_token": "SECRET",
    "secret": "SECRET",
    "country": "ADDRESS",
    "state_or_region": "ADDRESS",
}
# the model card's 42 labels and four generic ones (organisation, place, date, time), for the
# broad taxonomy where every organisation, place and date counts (Engine(mask_dates=True))
LABELS_BROAD = {
    **LABELS_EN,
    **LABELS_X,
    "full_name": "PERSON",
    "middle_name": "PERSON",
    "government_id": "ID",
    "license_number": "ID",
    "tax_number": "ID",
    "account_number": "ACCOUNT",
    "payment_card": "CARD",
    "card_expiry": "DATE",
    "card_cvv": "SECRET",
    "sensitive_account_id": "ACCOUNT",
    "recovery_code": "SECRET",
    "sensitive_date": "DATE",
    "document_date": "DATE",
    "expiration_date": "DATE",
    "transaction_date": "DATE",
    "organization": "ORG",
    "location": "ADDRESS",
    "date": "DATE",
    "time": "DATE",
}
# threshold for LABELS_BROAD, chosen on development set 9 (even ids; confirmed on odd ids)
BROAD_THRESHOLD = 0.5
# which label set each language uses. On the development sets 1-6 the model added extra masking
# on Russian documents (1.1% -> 3.8-5.7% of masked characters, with English or Russian labels)
# without fewer leaks, so it runs on English only; the threshold 0.7 was chosen there too
LABELS_FOR = {"en-GB": LABELS_EN}


class FastinoDetector:
    """Zero-shot span extraction with the fastino GLiNER2-PII model."""

    name = "fastino"
    languages = frozenset({"en-GB"})

    def __init__(
        self,
        offline: bool = True,
        threshold: float = THRESHOLD,
        revision: str = REVISION,
        labels: dict[str, dict[str, str]] | None = None,
    ):
        self.offline, self.threshold, self.revision = offline, threshold, revision
        self.labels = labels or LABELS_FOR
        self.languages = frozenset(self.labels)
        self._model = None
        self._lock = threading.Lock()

    def _get(self):
        with self._lock:
            if self._model is None:
                try:
                    from gliner2 import GLiNER2
                except ImportError as e:
                    raise ModelsNotAvailableError(
                        "gliner2 is not installed: pip install 'pii-roundtrip[gliner]'"
                    ) from e
                path = local_snapshot(MODEL, self.revision, self.offline)
                self._model = GLiNER2.from_pretrained(path)
        return self._model

    def scored(self, text: str, labels: dict[str, str], threshold: float) -> list[tuple[str, int, int, float]]:
        """(type, start, end, confidence) for every span at or above ``threshold``."""
        model = self._get()
        out = []
        for off, part in chunks(text):
            res = model.extract_entities(
                part, list(labels), threshold=threshold, include_spans=True, include_confidence=True
            )
            for label, items in res.get("entities", {}).items():
                for it in items:
                    if isinstance(it, dict) and "start" in it:
                        start, end = max(0, it["start"]), min(len(part), it["end"])
                        if start < end:
                            out.append(
                                (labels.get(label, "ID"), off + start, off + end, float(it.get("confidence", 1.0)))
                            )
        return out

    def detect(self, text: str, lang: str):
        from pii_roundtrip.detect import Span

        if lang not in self.labels:
            return []
        return [
            Span(t, s, e, self.name)
            for t, s, e, _ in self.scored(text, self.labels.get(lang, LABELS_EN), self.threshold)
        ]
