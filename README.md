# pii-roundtrip

**Send documents to ChatGPT, Gemini or any other LLM without the names, ID numbers and addresses in them, and get the real values back in the answer.**

Runs on your machine. English (UK and US formats) with the install below; Russian needs the [full install](#install). Apache 2.0. [Русская версия](README.ru.md)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23478192.svg)](https://doi.org/10.5281/zenodo.23478192)
[![PyPI](https://img.shields.io/pypi/v/pii-roundtrip)](https://pypi.org/project/pii-roundtrip/)
[![CI](https://github.com/beskvladimir-create/pii-roundtrip/actions/workflows/ci.yml/badge.svg)](https://github.com/beskvladimir-create/pii-roundtrip/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)
[![Dataset on Hugging Face](https://img.shields.io/badge/dataset-Hugging%20Face-yellow)](https://huggingface.co/datasets/besktech/pii-roundtrip-holdout7)
[![arXiv](https://img.shields.io/badge/arXiv-2610.34012-b31b1b)](https://arxiv.org/abs/2610.34012)

```bash
pip install "pii-roundtrip[gliner]"
pii-roundtrip download-models   # once, then it works offline
```

```python
from pii_roundtrip import anonymize, deanonymize

clean, session = anonymize(text, "en-GB")   # names, NI, NHS, IBAN, email, phone, address -> [PERSON_2], [NHS_1] ...
answer = call_your_llm(clean)               # the model never sees the real values
print(deanonymize(answer, session))         # they come back here, locally
```

## What the model sees

| Your letter | What the LLM gets | The answer you read |
|---|---|---|
| I confirm that Daniel Reeve (NI number QQ 12 34 56 C, NHS number 999 000 0018) will join the team on Monday. | I confirm that [PERSON_2] (NI number [ID_1], NHS number [NHS_1]) will join the team on Monday. | Confirm that Daniel Reeve (NI number QQ 12 34 56 C, NHS number 999 000 0018) will join the team on Monday. |
| His salary will be paid to GB82 WEST 1234 5698 7654 32. | His salary will be paid to [IBAN_1]. | Ensure the salary is paid to GB82 WEST 1234 5698 7654 32. |

Output of version 1.3.0 with a local Qwen3 4B model; all values are invented. Script: [examples/roundtrip_demo.py](examples/roundtrip_demo.py).

## How it compares

On 2,333 texts from NVIDIA's Nemotron-PII with injected UK identifiers, the share of texts in which a name, address, phone number, email or ID number was left after masking (organisations are not counted, because Presidio ignores them by default):

| | Texts with a leak |
|---|---|
| Presidio, default settings | 20.2% |
| Presidio with GLiNER Guard Omni, about 30 lines of code | 0.6% |
| **pii-roundtrip 1.3.0** | **0.4%** |

The last two differ by less than their confidence intervals; what pii-roundtrip adds is the way back: consistent placeholders, an encrypted local vault and restoration of the values in the model's answer. Intervals and the other datasets: [bench/presidio_configs](bench/presidio_configs/README.md) and [REPORT.en.md](REPORT.en.md).

If pii-roundtrip is useful to you, a star on GitHub helps other developers find it.

## Description

Local reversible anonymisation of Russian and English (UK and US formats) documents for use with external LLMs, and an open, reproducible benchmark of existing tools.

pii-roundtrip replaces personal data in a document with consistent placeholders such as `[PERSON_1]` or `[NHS_1]`, keeps the mapping in an encrypted local vault, and restores the original values in the model's answer. The document can be sent to any external LLM, while the personal data stay on the machine. The desktop app includes the models and works offline from the first launch; an installation from source downloads them once and then runs offline too.

DOI 10.5281/zenodo.23478192 covers all versions and always resolves to the latest one; each release also has its own version DOI on Zenodo.

## Why

Existing open-source tools work well on short messages but leak personal data in synthetic documents such as contracts, letters, HR files and discharge summaries. The table shows the share of documents in which at least one original value remained after anonymisation. It was measured on held-out set 7: 1,000 synthetic documents per language with numbers written in digits, with dots, with typos and in words. It was generated after the changes of version 0.5, published with the rules before the first run, and run once ([HOLDOUT.en.md](HOLDOUT.en.md)). No tool, including pii-roundtrip, was developed on it.

| Tool | Russian | UK English |
|---|---|---|
| **pii-roundtrip** | **0.3% [0.1; 0.9]** | **0.2% [0.1; 0.7]** |
| pii-guard | 60.8% [57.7; 63.8] | n/a |
| GLiNER Guard Omni | 99.6% [99.0; 99.8] | 58.3% [55.2; 61.3] |
| Presidio | 87.1% [84.9; 89.0] | 61.1% [58.0; 64.1] |
| OpenAI privacy-filter | 97.0% [95.7; 97.9] | 81.1% [78.6; 83.4] |
| Prompt Anonymizer | n/a | 100.0% [99.6; 100.0] |
| Regular expressions with checksums | 100.0% [99.6; 100.0] | 100.0% [99.6; 100.0] |

Presidio runs here in the benchmark's configuration: confidence threshold 0.3 instead of the default 0, organisations kept although the defaults ignore them, and UK phone numbers only. With Presidio's own defaults its UK English share is 83.6% [81.2; 85.8]; with GLiNER Guard Omni added to Presidio in about 30 lines of code it is 30.3% [27.5; 33.2]. On the external Nemotron-PII texts the same two figures are 49.1% and 0.6%, against 0.4% for pii-roundtrip 1.3.0. On set 7 the leaks of Presidio with GLiNER are concentrated in the 420 documents whose numbers are written in words, with dots or with typos: 59.5% of them leak, against 9.1% of the other 580. Set 7 comes from the same generator that the rules of pii-roundtrip were written for. Code and all figures: [bench/presidio_configs](bench/presidio_configs/README.md); predictions: [results/presidio_configs](results/presidio_configs).

Full results, method and limitations are in [REPORT.en.md](REPORT.en.md). The complete tables in Russian are in [REPORT.md](REPORT.md).

## Results against the thresholds

The thresholds are recall of at least 99% for structured identifiers, recall of at least 95% for names, addresses and organisations, leaks in at most 2% of documents, at most 2% of documents with any value not fully masked (the strict count, added for set 6), and correct restoration of at least 99% of placeholders after an LLM answer, and, from set 7, of at least 99% of name placeholders.

Each table compares the best existing tool with pii-roundtrip on the same data: the external datasets without the tool's own (home) dataset, and held-out set 7. The best existing tool is chosen on the external datasets. External datasets: hivetrace/pii-bench and redmadrobot pii_benchmark for Russian; Nemotron-PII with UK texts and injected UK identifiers for English.

Russian:

| Threshold | pii-guard, external | pii-roundtrip, same external sets | pii-guard, held-out set 7 | pii-roundtrip, held-out set 7 |
|---|---|---|---|---|
| Structured identifiers ≥ 99% | 97.7% [96.1; 99.0] undetermined, borderline | 100.0% [99.1; 100.0], for reference | 92.4% [91.7; 93.1] not met | 100.0% [99.6; 100.0] met |
| Names, addresses, organisations ≥ 95% | 99.5% [98.7; 100.0] met | 100.0% [98.9; 100.0], for reference | 73.4% [72.8; 74.0] not met | 99.9% [99.9; 99.98] met |
| Documents with a leak ≤ 2% | 0.7% [0.4; 1.2] met | 0.0% [0.0; 0.2], for reference | 60.8% [57.7; 63.8] not met | 0.3% [0.1; 0.9] met |
| Documents with a value not fully masked ≤ 2% (strict, new) | 0.7% [0.4; 1.2], for reference | 0.0% [0.0; 0.2], for reference | 99.9% [99.4; 99.98] not met | 0.8% [0.4; 1.6] met |
| Restoration ≥ 99% (worse of two LLMs) | not measured | not measured | 99.8% [99.4; 100.0], set 5, no verdict (see below) | 98.9% [98.6; 99.1] undetermined |
| Restoration of name placeholders ≥ 99% (worse of two LLMs, new) | not measured | not measured | not measured | 94.6% [93.6; 95.6] not met |
| Masked fragments that contain personal data | 96.5% [95.5; 97.5], no threshold | 89.2% [87.7; 90.6], no threshold | 87.6% [87.5; 87.7], no threshold | 98.4% [98.3; 98.5], no threshold |

External sets: hivetrace_pii_bench.

The Russian external datasets were used for error analysis while version 0.1 was developed, so for pii-roundtrip they are not an independent check. Held-out set 7 is.

**Russian names are not restored reliably.** On set 7 the restoration of Russian name placeholders is 94.6% [93.6; 95.6] not met, below the 99% threshold. A manual check of every failure finds that most correctly stored surnames in -ов/-ин were restored in the plural ("Харитоны" for "Харитонов"), and some first names were stored wrongly ("Тимофя" for "Тимофей"); details in [REPORT.en.md](REPORT.en.md), section 11. Set 7 is the last held-out set for the paper, so its verdict stands. Version 0.5.1 fixes these errors: scored on the saved answers of set 7 (for reference only, the set was seen before the fix), Russian name placeholders are restored in 98.7% and 99.2% of cases ([REPORT.en.md](REPORT.en.md), section 8). UK English is not affected: 99.97% [99.9; 100.0] met.

No restoration verdict is given for pii-guard: its round trip was not repeated on sets 6 and 7, and on set 5 with qwen3.5:9b only 15 of its 40 answers contain placeholders, and with one failure the bootstrap interval is narrower than the zero-error bound of a cell without failures.

UK English:

| Threshold | GLiNER Guard Omni, external | pii-roundtrip, same external sets | GLiNER Guard Omni, held-out set 7 | pii-roundtrip, held-out set 7 |
|---|---|---|---|---|
| Structured identifiers ≥ 99% | 96.4% [95.7; 97.1] not met | 99.97% [99.9; 100.0] met | 95.4% [94.9; 95.8] not met | 100.0% [99.6; 100.0] met |
| Names, addresses, organisations ≥ 95% | 98.7% [98.2; 99.1] met | 98.3% [97.9; 98.8] met | 88.9% [88.4; 89.5] not met | 99.98% [99.96; 100.0] met |
| Documents with a leak ≤ 2% | 4.0% [3.4; 4.8] not met | 0.9% [0.6; 1.3] met | 58.3% [55.2; 61.3] not met | 0.2% [0.1; 0.7] met |
| Documents with a value not fully masked ≤ 2% (strict, new) | 4.9% [4.2; 5.7], for reference | 2.1% [1.7; 2.7], for reference | 83.5% [81.1; 85.7] not met | 0.2% [0.1; 0.7] met |
| Restoration ≥ 99% (worse of two LLMs) | not measured | not measured | no restore step, not met | 99.99% [99.98; 100.0] met |
| Restoration of name placeholders ≥ 99% (worse of two LLMs, new) | not measured | not measured | not measured | 99.97% [99.9; 100.0] met |
| Masked fragments that contain personal data | 89.3% [88.8; 89.9], no threshold | 93.5% [92.9; 94.0], no threshold | 94.8% [94.7; 95.0], no threshold | 99.8% [99.8; 99.9], no threshold |

External sets: nemotron_uk, nemotron_uk_ids.

A threshold is met when the whole 95% confidence interval is on the right side of it, not met when the whole interval is on the wrong side, and undetermined when the interval spans it. Restoration comes from a round trip with qwen3.5:9b and gemma4:12b at temperature 0: for pii-roundtrip 380 answers per model on documents of held-out set 7, for the other tools 40 answers per model on set 5. The last row has no threshold: it shows how much of the masked text is personal data, so that a tool cannot reach high recall by masking everything.

American English (held-out set 8, version 1.3.0, outside the paper; 1,002 documents):

| Tool | Identifiers (≥99%) | Names, addresses, organisations (≥95%) | Documents with a leak (≤2%) |
|---|---|---|---|
| **pii-roundtrip** | 100.0% [99.6; 100.0] met | 99.4% [99.2; 99.6] met | 0.1% [0.0; 0.6] met |
| OpenAI privacy-filter | 99.6% [99.4; 99.9] | 82.7% [81.7; 83.7] | 48.8% [45.7; 51.9] |
| GLiNER Guard Omni | 87.2% [86.2; 88.3] | 92.4% [91.7; 93.1] | 35.0% [32.1; 38.0] |
| Presidio | 89.3% [88.0; 90.5] | 62.6% [61.8; 63.4] | 30.0% [27.3; 33.0] |
| Prompt Anonymizer | 18.6% [17.2; 20.0] | 55.6% [54.7; 56.5] | 99.6% [99.0; 99.8] |
| Regular expressions with checksums | 13.0% [11.8; 14.2] | 0.0% [0.0; 0.0] | 100.0% [99.6; 100.00] |

Set 8 checks the US rules added in 1.1 (SSN, ITIN, bank and routing numbers, driver's licences, NANP phones, USPS addresses) on documents generated after they were fixed, with a public pre-registration ([HOLDOUT.en.md](HOLDOUT.en.md), section "Set 8"). It uses the same document templates as the US development set, so it checks new values, not new kinds of documents. The one document with a leak is a signature with a misspelt first name ("Jno V. Hill": the surname was masked, "Jno" was not). The engine also masks text that is not annotated as personal data: 82.7% of masked fragments are personal data, the rest are mostly policy, invoice and case numbers, document dates and the words "Landlord" and "Tenants". No round trip with an LLM was run on this set. Presidio runs here with its default threshold (0) and default phone regions, chosen on the US development set, and with organisations kept, as on the other sets; the first run with the British configuration (phone region GB only) gave 98.2% of documents with a leak, see the note in HOLDOUT.en.md. With Presidio's full defaults, which also ignore organisations, the share is 60.6%; with GLiNER Guard Omni added it is 0.8% ([bench/presidio_configs](bench/presidio_configs/README.md)).

## Desktop app for macOS and Windows

For people who do not use the command line: drop in a Word file, a PDF or text, send the cleaned version to any AI tool, drop or paste its answer back and get it with the real values. Formatting is kept where the file allows it, the models are inside the installer, and the app works offline. Download the installer for macOS (Apple silicon, macOS 14 or later) or Windows 10 or 11 (beta) from the [Releases page](https://github.com/beskvladimir-create/pii-roundtrip/releases); details in [desktop/README.md](desktop/README.md). On a Mac it can also be installed with Homebrew:

```sh
brew tap beskvladimir-create/tap && brew trust beskvladimir-create/tap
brew install --cask pii-roundtrip
```

## Requirements

- Python 3.12 or later and [uv](https://docs.astral.sh/uv/). The full install, with Russian NER, is from source, because pii-guard is pinned to a GitHub commit. The package on PyPI has no Russian NER (see Install). Exact dependency versions are pinned in `pyproject.toml` and `uv.lock`.
- Network access for installation and the one-time model download; after that the engine runs offline. The benchmark also downloads the external datasets and the Ollama models.
- For the benchmark in addition: [Ollama](https://ollama.com) with `qwen3.5:9b` and `gemma4:12b`, and about 20 GB of free disk. The full run takes several hours on a laptop.

## Usage

### Install

```bash
git clone https://github.com/beskvladimir-create/pii-roundtrip.git && cd pii-roundtrip
uv sync --extra all
uv run pii-roundtrip download-models          # once, needs network
```

Without Russian NER the package can also be installed from PyPI. It has the rules and GLiNER Guard Omni, which is enough for English. For Russian it lacks pii-guard, and that setup was not measured in the benchmark, so use the full install for Russian documents.

```bash
pip install "pii-roundtrip[gliner]"
pii-roundtrip download-models          # once, needs network
# the full install with pip, without cloning, at a fixed release:
pip install "pii-roundtrip[all] @ git+https://github.com/beskvladimir-create/pii-roundtrip@v1.5.0"
pii-roundtrip download-models
```

The extras: `ru` adds pii-guard (Russian NER and name inflection), `gliner` adds GLiNER Guard Omni and, for English, GLiNER2-PII, `all` adds both, `bench` adds every compared tool. Without extras only the rules run: checksum-validated identifiers, numbers, titled names and the vault.

### Command line

```bash
uv run pii-roundtrip anonymize -l en-GB -i letter.txt -o letter.clean.txt --vault letter.vault
# send letter.clean.txt to an LLM, save its answer to answer.txt
uv run pii-roundtrip restore -i answer.txt -o answer.restored.txt --vault letter.vault
```

The vault password is read from `--password-file`, from `PII_ROUNDTRIP_PASSWORD`, or asked interactively. Output files are written with mode 0600. Use `-l ru` for Russian; `-l en-US` and `-l en-GB` run the same English engine, which recognises both UK and US formats. `--append` to continue the same conversation, `--force` to overwrite an existing vault, and `--encoding cp1251` for legacy files.

### Python

```python
from pii_roundtrip import anonymize, deanonymize

clean, session = anonymize(text, "en-GB")
answer = call_your_llm(clean)          # the LLM sees only placeholders
print(deanonymize(answer, session))   # originals restored locally
```

Pass the same `session` to `anonymize` for follow-up messages so that known people and numbers keep their placeholders.

### Use with Open WebUI

[integrations/openwebui/pii_roundtrip_filter.py](integrations/openwebui/pii_roundtrip_filter.py) is a filter function for [Open WebUI](https://openwebui.com) 0.12.0 or later. Before each call to the model it replaces personal data in the chat with placeholders, and it puts the real values back into the finished answer. The model sees `[PERSON_1]` and `[PHONE_1]`, while the user gets the real names and numbers.

To install it, open **Settings > Functions** in the admin section (**Admin Panel > Functions** before 0.14), create a new function, paste the file's code and save. Open WebUI installs `pii-roundtrip[gliner]` from the `requirements` line. If package installs are disabled (`ENABLE_PIP_INSTALL_FRONTMATTER_REQUIREMENTS=False` or `OFFLINE_MODE=True`), run `pip install "pii-roundtrip[gliner]"` yourself in Open WebUI's Python environment; in `OFFLINE_MODE`, put the models into the Hugging Face cache beforehand. Then switch the function on and make it global, or select it for particular models in **Workspace > Models**. The first message downloads the detection models (about 2.3 GB) from Hugging Face and loads them into memory. It took about 14 minutes on a Mac running Open WebUI 0.14.0 in Docker. Later messages take seconds.

Every message the model receives is masked, including the text of attached files, retrieved chunks, web search results and tool results. Each chat has its own session, so the same person keeps the same placeholder across turns. The settings (valves) choose the language (`en-GB`, `en-US` or `ru`), turn restoring on or off, set how long a chat's placeholders are kept, and allow or block the model download.

What the filter does not cover:

- Open WebUI runs no filter on its background calls. Chat titles, tags, follow-up suggestions, autocomplete and context compaction are generated from the unmasked chat. If the chat model is external, point the system model at a local model in **Settings > System Model** (admin section), or switch these features off there.
- The system prompt of a workspace model is added after the filter and reaches the model as written.
- Images and audio are not masked.
- Sessions live in the memory of the Open WebUI process. After a restart, placeholders from earlier turns are no longer restored. Run Open WebUI with one worker, since with several workers a chat's request and its response can end up in different processes.
- Direct calls to `/api/chat/completions` get placeholders in the HTTP response, because Open WebUI applies the restored answer only to the saved chat.
- The PyPI package has no Russian NER (see Install). For Russian chats, install the full version into Open WebUI's Python environment.

### Use with LiteLLM

[pii_roundtrip/integrations/litellm_guardrail.py](pii_roundtrip/integrations/litellm_guardrail.py) is a guardrail for the [LiteLLM](https://github.com/BerriAI/litellm) proxy. Before a request goes to the model, it replaces personal data with placeholders in system, user, assistant and tool messages, in the other text fields of messages (such as `name`, `refusal` and reasoning), in tool call arguments, and in `system`, `instructions` and `extra_body`. It then puts the real values back into the response, including streamed responses.

Install the package into the proxy's Python environment with `pip install "pii-roundtrip[gliner]"` and add the guardrail to `config.yaml`:

```yaml
guardrails:
  - guardrail_name: pii-roundtrip
    litellm_params:
      guardrail: pii_roundtrip.integrations.litellm_guardrail.PiiRoundtripGuardrail
      mode: [pre_call, post_call]
      default_on: true
      language: en-GB   # en-GB, en-US or ru
```

The full example with every setting is in [integrations/litellm/config.yaml](integrations/litellm/config.yaml). To keep the same placeholders across the turns of a conversation, the client has to send the conversation id as `litellm_session_id` in the request body or as `session_id` in `metadata`. LiteLLM also takes the id from the `x-litellm-session-id` and `x-litellm-trace-id` headers and from `session.id` in a W3C `baggage` header, so requests that share a trace id share placeholders. Without an id, each request gets a session of its own.

Conversations are scoped to the API key, its user and team, and the end user in the `user` field. Within that scope the conversation id is the key to the conversation's stored values, so use ids that cannot be guessed. On the first request the guardrail downloads the detection models (about 2.3 GB) from Hugging Face.

Tested with LiteLLM 1.113.5 and a local Ollama model.

The proxy does not start if a guardrail setting (`language`, `restore`, `session_ttl_minutes`, `download_models`) has an invalid value. `mode` must be a list that contains `pre_call` and contains neither `during_call` nor `logging_only`. `stream_scope` must be `both`. Setting `skip_system_message_in_guardrail`, `skip_tool_message_in_guardrail`, `scan_only_tool_results`, `only_scan_new_messages` or `scan_raw_request` on this guardrail also stops the proxy from starting. If `skip_system_message_in_guardrail` or `skip_tool_message_in_guardrail` is set globally in `litellm_settings`, the guardrail ignores it and masks those messages anyway. An administrator can turn the guardrail off for a key or a team with `disable_global_guardrails` or `opted_out_global_guardrails` in the key or team metadata. A client cannot turn it off from a request. With `default_on: false`, only requests that list the guardrail in `guardrails` are masked.

What the guardrail does not cover:

- Tool definitions in `tools`, schemas in `response_format`, `prediction`, images, audio and files are sent to the model unchanged, and so are other request fields outside `messages`. Signed thinking blocks (thinking with a `signature`) in the history go unchanged too, because the provider rejects them once they are changed. Batch requests and file uploads have not been tested.
- In streamed responses, tool calls reach the client with placeholders in their arguments. In non-streamed responses the arguments are restored.
- Streamed responses are restored only on `/v1/chat/completions`, and streams with `n` above 1 have not been tested. On other routes they keep the placeholders, and those routes have not been tested.
- LiteLLM's logging callbacks receive the masked request and the restored response. If your logs go to an external service, personal data from responses ends up there too.
- Guardrails and callbacks that run before this one see the original text.
- A response that comes more than an hour after its request keeps the placeholders.
- Sessions live in the memory of the proxy process. After a restart, or when a later turn lands on a different worker, the conversation starts with new placeholders. Masking still works, but the model may see different placeholders for the same person in different turns. A process keeps at most 10,000 sessions. When there are more, it first drops sessions idle for over 10 minutes, starting with those of requests without a conversation id.
- When a new value appears in a long conversation, detection re-runs over the earlier messages, which is slow.
- Detection can mask ordinary words and miss some personal data.
- The PyPI package does not include pii-guard, the Russian module (see Install). For Russian, install the full version into the proxy's environment.

### Use with LangChain

[pii_roundtrip/integrations/langchain.py](pii_roundtrip/integrations/langchain.py) is a middleware for [LangChain](https://docs.langchain.com/oss/python/langchain/middleware/overview) agents. The model sees `[PERSON_1]` and `[EMAIL_1]`. Your tools and the user get the real names and addresses.

```bash
pip install "pii-roundtrip[gliner]" "langchain>=1.2.18"
```

```python
from langchain.agents import create_agent
from pii_roundtrip.integrations.langchain import PiiRoundtripMiddleware

agent = create_agent(
    "openai:gpt-5.5",
    tools=[find_order, send_email],
    middleware=[PiiRoundtripMiddleware(language="en-GB")],   # en-GB, en-US or ru
)
```

Before each call to the model the middleware masks the system prompt, the messages, tool results and the arguments of earlier tool calls. It restores the reply, including tool arguments and the structured response, so `send_email` is called with a real address. If masking fails, the model is not called.

The mapping is a private field of the agent's state. With a checkpointer it is saved with the messages, and the conversation keeps its placeholders after a restart. Put the middleware last in the list, so that it also masks what other middleware adds to a request. The first call downloads the detection models (about 2.3 GB) from Hugging Face.

Tested with LangChain 1.2.18 to 1.7.1.

What the middleware does not cover:

- The agent's state holds the real values. Tracing (LangSmith), checkpoints and the `updates` and `values` streams get them too. If traces go to an external service, turn tracing off or hide its inputs and outputs.
- The reply arrives in the `messages` stream as one message. Its tokens are held back, because they contain placeholders.
- Middleware that calls a model of its own, such as `SummarizationMiddleware`, sends the text unmasked. Give it a local model.
- Tool descriptions, the schema of the response, images, audio, files, URLs and the names of JSON fields go to the model unchanged. In tool arguments only strings are masked, not numbers.
- A response schema is checked before the values are restored, so a field that accepts only a valid email rejects `[EMAIL_1]`. Use a plain string there.
- When a new value appears in a long conversation, detection re-runs over the earlier messages, which is slow.
- Detection can mask ordinary words and miss some personal data.
- The PyPI package has no Russian NER (see Install). For Russian, use the full install.

### Reproduce the benchmark

```bash
ollama pull qwen3.5:9b && ollama pull gemma4:12b
scripts/reproduce.sh
```

## Code information

```
pii_roundtrip/        the engine: detection, whole-document consistency, placeholders, restoration, encrypted vault, command line
bench/generator/      generator of the synthetic Russian and UK English documents
bench/runners/        one runner per compared tool (pii-guard, GLiNER Guard, Presidio, OpenAI privacy-filter, Prompt Anonymizer, regular expressions) and for pii-roundtrip
bench/eval/           metrics, external datasets, held-out evaluation, round trip with local LLMs, confidence intervals, report
scripts/              reproduce.sh (full benchmark run), golden.py (output regression check)
data/                 synthetic held-out sets 1 to 7
results/              predictions, metrics, manual checks and run journals
desktop/              desktop app for macOS
tests/                unit tests
```

## How it works

- **Detection.** pii-guard (rules with checksums and ruBERT) for Russian, GLiNER Guard Omni for both languages, GLiNER2-PII (fastino) for English since 1.1, plus own rules: checksum-validated identifiers (SNILS, INN, passport, cards, NHS, NI, IBAN; since 1.1 also US SSN, ITIN and ABA routing numbers), US phone numbers and addresses, IP and MAC addresses, links, API keys and passwords given in context, long numbers with any separators, numbers written in words, organisations, sole proprietors, names with titles and initials, dates of birth by context.
- **Whole-document consistency.** Every name, organisation and number found once is masked everywhere in the document and in later messages of the session, including Russian case forms, capitals, ё/е, hyphenated surnames and apostrophes. Different people never share a placeholder; ambiguous mentions get their own.
- **Restoration.** Placeholders are accepted with changed case, extra spaces or a prefix added by the model. Since version 0.3 also with a lost bracket (`[PERSON_1` or `PERSON_1]`) and with words the model put inside the brackets before the label (`[Mr PERSON_1]`). Russian names are put back in the grammatical case the context requires.
- **Vault.** AES-256-GCM with a key derived by scrypt, atomic writes, file mode 0600, no symlink following.

Placeholders show the type of each value, for example `[PASSPORT_RU_1]` or `[NHS_1]`, and their numbering shows how many values of each type a document contains.

## Dataset information

- **External datasets (third-party, not redistributed).** Russian: [hivetrace/pii-bench](https://huggingface.co/datasets/hivetrace/pii-bench) and [redmadrobot-rnd/pii_benchmark](https://huggingface.co/datasets/redmadrobot-rnd/pii_benchmark). UK English: [nvidia/Nemotron-PII](https://huggingface.co/datasets/nvidia/Nemotron-PII), UK texts and UK texts with injected UK identifiers. Licences: hivetrace/pii-bench Apache 2.0, redmadrobot-rnd/pii_benchmark MIT, Nemotron-PII CC BY 4.0. In a modified subset of Nemotron-PII (`nemotron_uk_ids`), national ID, health plan and account numbers were replaced with synthetic UK NI numbers, NHS numbers and IBANs. The datasets are downloaded from Hugging Face at pinned revisions by `bench/eval/external.py`; the released predictions on them contain only character offsets, and short excerpts appear only as error examples in `results/` and the report, under the datasets' licences ([NOTICE](NOTICE)).
- **Synthetic held-out sets (released).** `data/holdout` to `data/holdout7`: synthetic documents in Russian and UK English (contracts, letters, HR files, discharge summaries and others) produced by this project's generator (`bench/generator/`), with the generator seed in a `SEED` file (all sets except set 3); the full generation command for each set is in [HOLDOUT.en.md](HOLDOUT.en.md). The SHA-256 of each set is recorded in HOLDOUT.en.md and, from set 3, checked before every run; sets 5 to 7 were published with their decision rules before the first run. All personal data in them are synthetic. Set 7 is also on Hugging Face: [besktech/pii-roundtrip-holdout7](https://huggingface.co/datasets/besktech/pii-roundtrip-holdout7).
- **Development set.** Not released; no reported number depends on it.
- **Results.** Predictions, LLM answers, metrics, manual checks and run journals are in `results/`.
- **Codebook.** Every data and result file, its fields and labels, and why some content is in Russian are described in English in [DATA_CODEBOOK.md](DATA_CODEBOOK.md).

## Methodology

- **Thresholds and verdicts.** Fixed before the runs of the sets they apply to (the strict count was added for set 6 and the name-restoration threshold for set 7); defined, with the verdict rule, in [Results against the thresholds](#results-against-the-thresholds).
- **No home datasets.** Each tool is evaluated for the verdict only on datasets its own authors did not build.
- **Held-out sets.** Synthetic sets are generated before the engine changes they test and frozen by SHA-256 ([HOLDOUT.en.md](HOLDOUT.en.md)). Each tool runs on a set once, from committed code, and every run is logged. Sets 1 and 2 checked version 0.1. Set 3 checked a candidate of version 0.2; its errors were then analysed, so sets 1 to 3 are development data. Set 4, frozen before that analysis, checked version 0.2. Set 5 checked version 0.3. Set 6 checked version 0.4. Set 7 checks version 0.5; it was generated after the changes of 0.5, published with its rules and run plan before the first run, and is the last held-out set for the paper.
- **Same data for every comparison.** pii-roundtrip is compared with each tool on exactly the datasets that tool is scored on.
- **Precision.** For every tool the report gives the share of masked fragments that contain personal data.
- **What counts as hidden.** A value counts as hidden when all of its meaningful words are masked. A leak is an original value remaining in the cleaned text, with numbers matched across any separators and Russian surnames in all cases.
- **Round trip.** Placeholders issued by the tool and placeholders invented by the LLM are counted separately, and confidence intervals are bootstrapped over answers.

## Limitations

- On short Russian messages of hivetrace the engine masks more non-personal text than pii-guard: 89.2% of its masked fragments contain personal data, against 96.5% for pii-guard. These are errors of the GLiNER component on conversational text, which takes ordinary words and slang for personal data. On documents the engine has the highest precision among the tools that find names.
- The synthetic documents come from this project's own generator. The held-out sets protect against tuning to specific documents, not to the generator's style. pii-roundtrip was developed on documents of this generator, while the other tools never saw them.
- pii-guard and GLiNER Guard, which pii-roundtrip builds on, were released by the authors of the two Russian external datasets.
- UK NHS numbers in the external set were injected into US-style contexts.
- The round trip uses two local LLMs; larger hosted models may alter placeholders differently.
- promptShield, a browser-only tool, was not measured.

## Citations

If you use pii-roundtrip or its benchmark, please cite the software (see also [CITATION.cff](CITATION.cff)):

```bibtex
@software{beskorovainyi2026piiroundtrip,
  title   = {pii-roundtrip: reversible anonymisation of Russian and English documents for external LLMs, and an open benchmark of existing tools},
  author  = {Beskorovainyi, Vladimir},
  year    = {2026},
  publisher = {Zenodo},
  doi     = {10.5281/zenodo.23478192},
  url     = {https://github.com/beskvladimir-create/pii-roundtrip}
}
```

The accompanying paper, "Reversible pseudonymisation of documents sent to external LLMs: an open bilingual benchmark and an engine", is under review.

## License and contribution

Apache License 2.0, see [LICENSE](LICENSE). pii-roundtrip uses pii-guard, GLiNER2 with the models hivetrace/gliner-guard-omni and fastino/gliner2-privacy-filter-PII-multi, and pymorphy3; see [NOTICE](NOTICE).

Contributions are welcome as GitHub issues or pull requests; see [CONTRIBUTING.md](CONTRIBUTING.md). Security issues: see [SECURITY.md](SECURITY.md).

Author: Vladimir Beskorovainyi, Besk Tech ([besk.tech](https://besk.tech)).
