"""One-time run on a held-out set (data/holdout*, hashes in HOLDOUT.md).

python -m bench.eval.holdout --set 3 --tools pii_roundtrip,pii_guard,gliner_guard,presidio,privacy_filter,prompt_anonymizer,regex_baseline

Before running, checks the files' SHA-256 against HOLDOUT.md. Each run is recorded in
results/holdout_runs.jsonl (tool, set, commit, time). Re-running the same tool on the same
set is forbidden; if it is needed, the reason is stated explicitly (--rerun-reason) and goes
into the log, and the report must mention it.

--rescore recomputes the metrics from already stored predictions (for example, after a
metric fix) and does not run the tools: if even one prediction for the current code version
is missing, the recomputation is not performed.

Set 8 is American English: one file us.jsonl, given to the tools as English ("uk", the
benchmark's code for English) and scored with the US identifiers (SSN, ITIN, bank account,
driver's licence) among the identifiers, as on the development set data/us_dev.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime

from bench import ROOT
from bench.eval import run

LOG = ROOT / "results" / "holdout_runs.jsonl"
SETS = {
    "1": "holdout",
    "2": "holdout2",
    "3": "holdout3",
    "4": "holdout4",
    "5": "holdout5",
    "6": "holdout6",
    "7": "holdout7",
    "8": "holdout8",
}
# file language -> language given to the tools and to the scoring
LANGS = {"holdout8": {"us": "uk"}}
DEFAULT_LANGS = {"ru": "ru", "uk": "uk"}
# tool configuration for a set's formats (results stay under the tool's name)
TOOL_CLASSES = {"holdout8": {"presidio": "bench.runners.presidio_runner:PresidioUSRunner"}}


def set_langs(name: str) -> dict[str, str]:
    langs = LANGS.get(name, DEFAULT_LANGS)
    if "us" in langs:
        from bench.eval import metrics
        from bench.generator.us import US_NUMBERS
        from bench.runners.base import TYPES

        TYPES.update(US_NUMBERS)
        metrics.STRUCTURED["uk"] = tuple(dict.fromkeys(metrics.STRUCTURED["uk"] + US_NUMBERS))
    return langs


def register(name: str, folder: str) -> list[str]:
    """Adds the set's files to run.DATASETS; returns the dataset names."""
    langs = set_langs(name)
    run.TOOLS.update(TOOL_CLASSES.get(name, {}))
    run.DATASETS.update({f"{name}_{f}": (str(ROOT / folder / f"{f}.jsonl"), t) for f, t in langs.items()})
    return [f"{name}_{f}" for f in langs]


def run_tools(name: str, argv: list[str]) -> None:
    """run.main(); a set-specific tool configuration is kept with the set, not as the tool's _config."""
    summary = ROOT / "results/metrics.json"
    before = json.loads(summary.read_text()) if summary.exists() else {}
    sys.argv = argv
    run.main()
    special = TOOL_CLASSES.get(name, {})
    if not special:
        return
    after = json.loads(summary.read_text())
    for tool, target in special.items():
        if tool not in after:
            continue
        mod, cls = target.split(":")
        # config() reads class attributes only, so the model is not loaded for it
        cfg = object.__new__(getattr(importlib.import_module(mod), cls)).config()
        for ds in after[tool]:
            if ds.startswith(f"{name}_"):
                after[tool][ds]["config"] = cfg
        if "_config" in before.get(tool, {}):
            after[tool]["_config"] = before[tool]["_config"]
    summary.write_text(json.dumps(after, ensure_ascii=False, indent=1))


def check_hashes(folder: str) -> None:
    expected = dict(
        re.findall(r"\| (" + folder + r"/\w+\.jsonl) \| `([0-9a-f]{64})` \|", (ROOT / "HOLDOUT.md").read_text())
    )
    if not expected:
        sys.exit(f"HOLDOUT.md has no hashes for {folder}")
    for path, h in expected.items():
        if hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != h:
            sys.exit(f"{path}: hash does not match HOLDOUT.md")
    print(f"Hashes of {folder} match HOLDOUT.md")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def previous_runs() -> list[dict]:
    if not LOG.exists():
        return []
    return [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line.strip()]


def rescore(name: str, folder: str, tools: list[str]) -> None:
    """Metrics from stored predictions only; refuses if any prediction is missing or stale."""
    for t in tools:
        version = run.code_version(t)
        for f, lang in set_langs(name).items():
            if not run.LazyTool(t).supports(lang):
                continue
            docs = run.load_docs(str(ROOT / folder / f"{f}.jsonl"))
            cache = ROOT / "results" / t / f"{name}_{f}.jsonl"
            have = set()
            if cache.exists():
                have = {(c["id"], c["h"]) for c in run.load_docs(str(cache)) if c.get("v") == version}
            missing = [d["id"] for d in docs if (d["id"], run.text_hash(d["text"])) not in have]
            if missing:
                sys.exit(
                    f"{t} / {name}_{f}: {len(missing)} predictions of the current version are missing; rescoring is not possible"
                )
    run_tools(name, [sys.argv[0], "--tools", ",".join(tools), "--datasets", ",".join(register(name, folder))])
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    with LOG.open("a", encoding="utf-8") as f:
        for t in tools:
            f.write(
                json.dumps(
                    {"set": name, "tool": t, "rescore": True, "commit": _git("rev-parse", "HEAD"), "time": stamp}
                )
                + "\n"
            )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", dest="set_", choices=sorted(SETS), default="1")
    ap.add_argument("--set2", action="store_true", help="same as --set 2 (old option)")
    ap.add_argument("--tools", required=True)
    ap.add_argument("--rerun-reason", default="", help="required if the tool has already been run on this set")
    ap.add_argument("--rescore", action="store_true", help="only recompute the metrics from stored predictions")
    args, rest = ap.parse_known_args()
    name = SETS["2" if args.set2 else args.set_]
    folder = f"data/{name}"
    check_hashes(folder)
    tools = args.tools.split(",")
    if args.rescore:
        rescore(name, folder, tools)
        return
    done = {r["tool"] for r in previous_runs() if r["set"] == name and not r.get("rescore")}
    again = sorted(done & set(tools))
    if again and not args.rerun_reason:
        sys.exit(f"Already run on {name}: {', '.join(again)}. A repeat run requires --rerun-reason.")
    commit, dirty = _git("rev-parse", "HEAD"), bool(_git("status", "--porcelain", "--untracked-files=no"))
    if dirty:
        sys.exit("The working tree is not committed: a run on a held-out set is made only from a clean commit.")
    run_tools(name, [sys.argv[0], "--tools", args.tools, "--datasets", ",".join(register(name, folder)), *rest])
    LOG.parent.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    with LOG.open("a", encoding="utf-8") as f:
        for t in tools:
            entry = {"set": name, "tool": t, "commit": commit, "time": stamp}
            if t in again:
                entry["rerun_reason"] = args.rerun_reason
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
