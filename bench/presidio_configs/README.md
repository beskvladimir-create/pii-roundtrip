# Presidio configurations on English data

[Русская версия](README.ru.md)

The benchmark runs Presidio in its own configuration (`bench/runners/presidio_runner.py`), which differs from Presidio's defaults in three ways: the confidence threshold is 0.3 instead of 0, organisations found by spaCy are kept although the default configuration ignores them, and English phone numbers are searched with region GB only. This folder compares that configuration with Presidio's defaults and with GLiNER Guard Omni added to Presidio as one more recogniser, on four English datasets.

## Configurations

- `presidio_bench`: the benchmark configuration, as in `bench/runners/presidio_runner.py` for the British sets.
- `presidio_thr0`: the same with threshold 0.
- `presidio_default`: Presidio's defaults (threshold 0, `labels_to_ignore` from `presidio_analyzer/conf/default.yaml`, the default phone regions) plus the UK recognisers for NI number, postcode, passport and driving licence.
- `presidio_gliner`: the defaults plus GLiNER Guard Omni as a recogniser, through the benchmark's GLiNER Guard runner (32 labels, chunking).
- `snippet`: the defaults plus GLiNER Guard Omni in about 30 lines of code (`snippet.py`, 16 labels, windows of about 1,200 characters).
- `gliner_guard`: GLiNER Guard Omni alone; `pii_roundtrip`: pii-roundtrip 1.3.0.

## Datasets

- `holdout7_uk`: held-out set 7, 1,000 synthetic UK documents.
- `nemotron_uk`: 801 UK texts from NVIDIA Nemotron-PII.
- `nemotron_uk_ids`: 2,333 Nemotron-PII texts with synthetic UK identifiers inserted.
- `holdout8_us`: held-out set 8, 1,002 synthetic US documents.

Sets 7 and 8 come from the generator of pii-roundtrip, whose rules were written for the same kinds of documents, so the external Nemotron-PII texts are the fairer comparison. Nemotron-PII is licensed under CC BY 4.0; the changes made to it are described in [NOTICE](../../NOTICE). The prediction files contain only spans, not texts.

## Results

Share of documents in which at least one original value remained after masking, with the 95% Wilson interval. The leak rule is the benchmark's own (`bench/eval/metrics.py`).

<!-- table:leak -->
| Tool | Set 7 UK | Nemotron UK | Nemotron UK + IDs | Set 8 US |
|---|---|---|---|---|
| Presidio, benchmark configuration (threshold 0.3, organisations on, phones GB) | 61.1% [58.0; 64.1] | 25.3% [22.5; 28.5] | 33.4% [31.5; 35.4] | 98.2% [97.2; 98.9] |
| the same, threshold 0 | 56.2% [53.1; 59.2] | 23.3% [20.5; 26.4] | 31.1% [29.3; 33.0] | 81.8% [79.3; 84.1] |
| Presidio defaults (plus UK recognisers) | 83.6% [81.2; 85.8] | 49.1% [45.6; 52.5] | 42.7% [40.7; 44.7] | 60.6% [57.5; 63.6] |
| Presidio defaults + GLiNER Guard Omni, full recogniser | 34.0% [31.1; 37.0] | 1.4% [0.8; 2.4] | 0.8% [0.5; 1.2] | 1.1% [0.6; 2.0] |
| Presidio defaults + GLiNER Guard Omni, code of snippet.py | 30.3% [27.5; 33.2] | 0.6% [0.3; 1.5] | 1.0% [0.7; 1.5] | 0.8% [0.4; 1.6] |
| GLiNER Guard Omni alone | 58.3% [55.2; 61.3] | 1.4% [0.8; 2.4] | 4.9% [4.1; 5.9] | 35.0% [32.1; 38.0] |
| pii-roundtrip 1.3.0 | 0.1% [0.0; 0.6] | 0.4% [0.1; 1.1] | 0.7% [0.5; 1.2] | 0.1% [0.0; 0.6] |
<!-- end -->

The same without organisations (a document counts only if a value of another type remained):

<!-- table:leak_without_org -->
| Tool | Set 7 UK | Nemotron UK | Nemotron UK + IDs | Set 8 US |
|---|---|---|---|---|
| Presidio, benchmark configuration (threshold 0.3, organisations on, phones GB) | 59.9% [56.8; 62.9] | 15.6% [13.3; 18.3] | 26.7% [24.9; 28.5] | 98.2% [97.2; 98.9] |
| the same, threshold 0 | 54.8% [51.7; 57.9] | 12.9% [10.7; 15.4] | 24.2% [22.5; 26.0] | 81.5% [79.0; 83.8] |
| Presidio defaults (plus UK recognisers) | 57.9% [54.8; 60.9] | 11.2% [9.2; 13.6] | 20.2% [18.6; 21.9] | 37.2% [34.3; 40.3] |
| Presidio defaults + GLiNER Guard Omni, full recogniser | 30.2% [27.4; 33.1] | 0.6% [0.3; 1.5] | 0.5% [0.3; 0.8] | 0.2% [0.1; 0.7] |
| Presidio defaults + GLiNER Guard Omni, code of snippet.py | 27.5% [24.8; 30.3] | 0.5% [0.2; 1.3] | 0.6% [0.3; 1.0] | 0.2% [0.1; 0.7] |
| GLiNER Guard Omni alone | 53.6% [50.5; 56.7] | 0.7% [0.3; 1.6] | 4.6% [3.8; 5.6] | 32.4% [29.6; 35.4] |
| pii-roundtrip 1.3.0 | 0.1% [0.0; 0.6] | 0.4% [0.1; 1.1] | 0.4% [0.2; 0.8] | 0.1% [0.0; 0.6] |
<!-- end -->

The pii-roundtrip figures here are from version 1.3.0. The tables of the main README and REPORT for the external datasets come from an earlier version of the engine.

## Reproduce

```
uv sync --all-extras
uv run python -m bench.eval.external            # downloads the external datasets
PYTHONHASHSEED=0 uv run python -m bench.presidio_configs.variants presidio_bench presidio_thr0 presidio_default presidio_gliner gliner_guard pii_roundtrip
PYTHONHASHSEED=0 uv run python -m bench.presidio_configs.snippet_eval
uv run python -m bench.presidio_configs.analyze  # results/presidio_configs/summary.json
uv run python -m bench.presidio_configs.readme   # the tables above
```

GLiNER Guard Omni is loaded from the local model cache at the pinned revision. With a different hash seed Presidio may report another entity type for the same span (for example `US_SSN` instead of `US_PASSPORT`); the masked spans and the leak shares do not change.
