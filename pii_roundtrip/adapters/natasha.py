"""Russian NER with Natasha and document field rules."""

from pii_roundtrip import ru_documents as fields
from pii_roundtrip import rules
from pii_roundtrip.detect import Span
from pii_roundtrip.errors import ModelsNotAvailableError
from pii_roundtrip.langs import RU

_LABELS = {"PER": "PERSON", "ORG": "ORG", "LOC": "ADDRESS"}


class NatashaDetector:
    name = "natasha"
    languages = frozenset({RU})

    def __init__(self) -> None:
        try:
            from natasha import NewsEmbedding, NewsNERTagger
        except ImportError as exc:
            raise ModelsNotAvailableError('Install Natasha: pip install "pii-roundtrip[natasha]"') from exc
        self.tagger = NewsNERTagger(NewsEmbedding())

    def detect(self, text: str, lang: str) -> list[Span]:
        clean, indices = fields.normalized(text)
        if not clean.strip():
            return []
        signing = [hit.span("place_date") for hit in fields.SIGNING_PLACE.finditer(clean)]
        found: list[Span] = []

        def add(start: int, end: int, kind: str, source: str = "rules") -> None:
            if kind in {"ADDRESS", "PERSON", "ORG"} and any(a <= start and end <= b for a, b in signing):
                return
            found.append(Span(kind, indices[start], indices[end - 1] + 1, source))

        for start, end, kind in fields.document_fields(clean):
            add(start, end, kind)
        # Run identifier rules again only when normalization changed the input.
        if clean != text:
            for hit in rules.find(clean, RU):
                add(hit.start, hit.end, hit.type)

        for span in self.tagger(clean).spans:
            if span.type in _LABELS:
                for start, end, kind in fields.ner_fields(clean, span.start, span.stop, _LABELS[span.type]):
                    add(start, end, kind, self.name)
        return found
