"""A round trip through a local LLM: mask a letter, ask the model, put the values back.

Needs `pip install "pii-roundtrip[gliner]"`, `pii-roundtrip download-models` and Ollama with a model:

    ollama pull qwen3:4b-instruct-2507-q4_K_M
    python examples/roundtrip_demo.py

OLLAMA_HOST and DEMO_MODEL change the server and the model. All values in the letter are invented.
"""

import json
import os
import urllib.request

from pii_roundtrip import anonymize, deanonymize

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
MODEL = os.environ.get("DEMO_MODEL", "qwen3:4b-instruct-2507-q4_K_M")

TEXT = (
    "Dear Ms Okafor,\n\n"
    "Following our call, I confirm that Daniel Reeve (NI number QQ 12 34 56 C, NHS number 999 000 0018) "
    "will join the team on Monday. His salary will be paid to GB82 WEST 1234 5698 7654 32. "
    "Please send the signed contract to daniel.reeve@example.com or call him on 07700 900123. "
    "Mr Reeve currently lives at 14 Harrow Lane, Leeds LS6 2QT.\n\n"
    "Kind regards,\nPriya Shah"
)
PROMPT = (
    "Write a three-item checklist for the HR assistant based on this letter. Keep the placeholders exactly as they are."
)


def ask(prompt: str) -> str:
    body = {"model": MODEL, "prompt": prompt, "stream": False, "options": {"temperature": 0, "num_predict": 200}}
    req = urllib.request.Request(f"{HOST}/api/generate", data=json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["response"]


def main() -> None:
    clean, session = anonymize(TEXT, "en-GB")
    print("=== What the model sees ===\n" + clean)
    answer = ask(f"{PROMPT}\n\n{clean}")
    print("\n=== The model's answer ===\n" + answer)
    print("\n=== Restored locally ===\n" + deanonymize(answer, session))


if __name__ == "__main__":
    main()
