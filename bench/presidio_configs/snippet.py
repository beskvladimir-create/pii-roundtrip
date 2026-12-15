"""Presidio with its defaults plus GLiNER Guard Omni as one more recognizer.

pip install presidio-analyzer gliner2 && python -m spacy download en_core_web_lg
"""

from gliner2 import GLiNER2
from presidio_analyzer import AnalyzerEngine, EntityRecognizer, RecognizerResult

LABELS = {
    "person": "PERSON", "first_name": "PERSON", "last_name": "PERSON",
    "street": "LOCATION", "city": "LOCATION", "postal_code": "LOCATION", "address": "LOCATION",
    "company": "ORGANIZATION", "email": "EMAIL_ADDRESS", "phone": "PHONE_NUMBER",
    "national_id": "ID", "document_id": "ID", "passport": "ID",
    "card_number": "CREDIT_CARD", "bank_account": "BANK_ACCOUNT", "date_of_birth": "DATE_TIME",
}


class GlinerGuardRecognizer(EntityRecognizer):
    def load(self):
        self.model = GLiNER2.from_pretrained("hivetrace/gliner-guard-omni")

    def analyze(self, text, entities, nlp_artifacts=None):
        results, step = [], 1000  # the model reads windows of about 1,200 characters
        for off in range(0, len(text), step):
            part = text[off:off + step + 200]
            found = self.model.extract_entities(part, list(LABELS), threshold=0.4, include_spans=True)
            for label, items in found.get("entities", {}).items():
                for it in items:
                    results.append(RecognizerResult(LABELS[label], off + it["start"], off + it["end"], 0.85))
        return results


analyzer = AnalyzerEngine()  # defaults: en_core_web_lg, threshold 0
analyzer.registry.add_recognizer(
    GlinerGuardRecognizer(supported_entities=sorted(set(LABELS.values())), name="GlinerGuard")
)

if __name__ == "__main__":
    for r in analyzer.analyze("Ms June Brown, NI number KJ.71.31.02.C, lives at 9 Bell Passage.", language="en"):
        print(r.entity_type, r.start, r.end, r.score)
