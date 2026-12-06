"""Development set 9: natural texts written by a local language model around generated values.

python -m bench.generator.llm_broad [--per-lang N] [--model qwen3:30b-a3b] [--out data/dev9]

Values (names, organisations, places, addresses, dates and times, contacts, documents, network
identifiers, accounts, secrets) come from Faker and the checksum generators. A local model
(Ollama) writes a text of a given genre around them and marks each value as [[value]], in the
grammatical form the sentence needs. The marks give the annotation; texts where a value is
missing or an unrequested mark appears are dropped. The taxonomy is broad: every date and
time, place, facility and organisation counts, as in the protocol of public PII benchmarks.
A value the model left out is allowed if it does not appear unmarked.
Half of the texts (by id parity) are for choosing settings, the other half for checking them.
Development only, never a held-out set.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import re
import string
import urllib.request
from collections import Counter
from pathlib import Path

from faker import Faker

from bench.generator import ids
from bench.generator.broad import ipv4, ipv6, mac, password, secret
from bench.generator.persons import phone_ru, phone_uk

DEFAULT_SEED = 20261209
OLLAMA = "http://localhost:11434/api/chat"

GENRES = {
    "ru": [
        ("переписка в мессенджере между коллегами", 4),
        ("обращение клиента в службу поддержки банка или интернет-магазина", 5),
        ("новостная заметка", 5),
        ("фрагмент договора или доверенности", 6),
        ("выписка из медицинской карты", 5),
        ("краткая биографическая справка в энциклопедическом стиле", 5),
        ("резюме соискателя", 6),
        ("комментарий в соцсети", 3),
        ("служебная записка", 5),
        ("фрагмент решения суда", 6),
        ("электронное письмо", 5),
        ("заявка в ИТ-поддержку", 5),
    ],
    "en": [
        ("chat between colleagues", 4),
        ("customer complaint to a bank or an online shop", 5),
        ("news article paragraph", 5),
        ("excerpt from a contract or power of attorney", 6),
        ("excerpt from a medical record", 5),
        ("short encyclopedic biography", 5),
        ("job applicant CV", 6),
        ("social media comment", 3),
        ("internal memo", 5),
        ("excerpt from a court judgment of a human rights court", 6),
        ("email", 5),
        ("IT helpdesk ticket", 5),
    ],
}


def _date(r: random.Random, lang: str) -> str:
    d = dt.date(1950, 1, 1) + dt.timedelta(days=r.randint(0, 27000))
    ru_m = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    en_m = "January February March April May June July August September October November December".split()
    k = r.randrange(5)
    if k == 0:
        return d.strftime("%d.%m.%Y")
    if k == 1:
        return (
            f"{d.day} {ru_m[d.month - 1]} {d.year}" + (" г." if r.random() < 0.5 else "")
            if lang == "ru"
            else f"{d.day} {en_m[d.month - 1]} {d.year}"
        )
    if k == 2:
        return d.isoformat()
    if k == 3:
        return d.strftime("%d/%m/%Y") if lang != "ru" else d.strftime("%d.%m.%y")
    return f"{d.day} {ru_m[d.month - 1]}" if lang == "ru" else f"{en_m[d.month - 1]} {d.year}"


def _time(r: random.Random) -> str:
    return r.choice(
        (
            f"{r.randint(0, 23):02d}:{r.choice((0, 15, 30, 45, r.randint(0, 59))):02d}",
            f"{r.randint(1, 12)}:{r.randint(0, 59):02d} {r.choice(('am', 'pm'))}",
        )
    )


class Values:
    def __init__(self, seed: int, lang: str):
        self.r = random.Random(seed)
        self.lang = lang
        self.f = Faker("ru_RU" if lang == "ru" else "en_GB")
        self.f.seed_instance(seed)

    def pick(self) -> list[tuple[str, str]]:
        r, f, ru = self.r, self.f, self.lang == "ru"
        pool = []
        # people: 1-3, full or partial
        for _ in range(r.randint(1, 3)):
            male = r.random() < 0.5
            if ru:
                last = f.last_name_male() if male else f.last_name_female()
                first = f.first_name_male() if male else f.first_name_female()
                mid = f.middle_name_male() if male else f.middle_name_female()
                name = r.choice(
                    (f"{last} {first} {mid}", f"{first} {last}", f"{last} {first[0]}.{mid[0]}.", first, last)
                )
            else:
                first, last = (f.first_name_male() if male else f.first_name_female()), f.last_name()
                name = r.choice((f"{first} {last}", f"{f.prefix()} {last}", f"{first[0]}. {last}", first, last))
            pool.append(("PERSON", name))
        extra = [
            ("ORG", lambda: f.company()),
            ("ADDRESS", lambda: re.sub(r"^(?:г|д|к|с|п|клх|ст|пгт|рп)\. ", "", f.city())),
            ("ADDRESS", lambda: f.address().replace("\n", ", ")),
            ("ADDRESS", lambda: f.country()),
            ("ADDRESS", lambda: f.street_address() if hasattr(f, "street_address") else f.address()),
            ("DATE", lambda: _date(r, self.lang)),
            ("DATE", lambda: _date(r, self.lang)),
            ("DATE", lambda: _time(r)),
            ("PHONE", lambda: phone_ru(r) if ru else phone_uk(r)),
            ("EMAIL", lambda: f.email()),
            ("CARD", lambda: ids.gen_card(r)),
            ("IP", lambda: r.choice((ipv4(r), ipv4(r), ipv6(r)))),
            ("URL", lambda: f"https://{f.domain_name()}/{_slug(r)}"),
            ("USERNAME", lambda: f.user_name()),
            ("SECRET", lambda: r.choice((password(r), secret(r)))),
            ("MAC", lambda: mac(r)),
        ]
        if ru:
            extra += [
                ("ID", lambda: _fmt_passport(ids.gen_passport_ru(r))),
                ("ID", lambda: ids.format_variants("snils", ids.gen_snils(r))[0]),
                ("ID", lambda: ids.gen_inn12(r)),
                ("ACCOUNT", lambda: ids.gen_rs(r, ids.gen_bik(r))),
            ]
        else:
            extra += [
                ("ID", lambda: ids.format_variants("nino", ids.gen_nino(r))[0]),
                ("ID", lambda: ids.format_variants("nhs", ids.gen_nhs(r))[0]),
                ("ACCOUNT", lambda: ids.gen_iban_gb(r)),
                ("ID", lambda: f"{r.randint(100, 899)}-{r.randint(10, 99)}-{r.randint(1000, 9999)}"),
            ]
        for t, g in r.sample(extra, r.randint(3, 7)):
            pool.append((t, g()))
        r.shuffle(pool)
        return pool


def _slug(r: random.Random) -> str:
    return "".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(4, 9)))


def _fmt_passport(v: str) -> str:
    return f"{v[:2]} {v[2:4]} {v[4:]}"


PROMPT_RU = """Напиши текст в жанре «{genre}» на русском языке, {n} предложений.
В тексте обязательно используй каждое из этих значений, каждое ровно один раз:
{items}
Каждое использованное значение оберни в двойные квадратные скобки, например [[Иванов Пётр]].
Имена, организации и места ставь в нужный по смыслу падеж, внутри скобок тоже; номера, даты, время, адреса электронной почты, ссылки и коды пиши в точности как даны.
Не добавляй никаких других имён людей, названий организаций, мест, дат, времени, телефонов, адресов и номеров документов. Никаких пояснений, только сам текст."""
PROMPT_EN = """Write a text in the genre "{genre}" in English, {n} sentences.
The text must use each of these values, each exactly once:
{items}
Wrap every value in double square brackets, for example [[Peter Smith]].
Write numbers, dates, times, email addresses, links and codes exactly as given.
Do not add any other names of people, organisations, places, dates, times, phone numbers, addresses or document numbers. No explanations, only the text itself."""


def ask(model: str, prompt: str, seed: int) -> str:
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "options": {"temperature": 0.8, "seed": seed, "num_predict": 900},
        }
    ).encode()
    req = urllib.request.Request(OLLAMA, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read())["message"]["content"]


MARK = re.compile(r"\[\[(.+?)\]\]", re.S)


def _key(s: str) -> str:
    return re.sub(r"\W", "", s.lower())


def _same(t: str, v: str, val: str) -> bool:
    kv, kw = _key(v), _key(val)
    if not kw:
        return False
    if t not in ("PERSON", "ORG", "ADDRESS"):
        return kv == kw
    if kw in kv or kv in kw:
        return True
    n = max(3, min(len(kv), len(kw)) - 3)  # an inflected form: the same stem
    return kw[:n] == kv[:n]


def annotate(raw: str, pool: list[tuple[str, str]], lang: str) -> tuple[str, list[dict]] | None:
    """Strip the marks, map each to a requested value; None if any value is missing or extra."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    text, ents, pos, used = [], [], 0, set()
    out_len = 0
    for m in MARK.finditer(raw):
        chunk = raw[pos : m.start()]
        text.append(chunk)
        out_len += len(chunk)
        val = m.group(1)
        best = None
        for i, (t, v) in enumerate(pool):
            if _same(t, v, val):
                best = i
                if i not in used:
                    break
        if best is None:
            return None
        used.add(best)
        ents.append({"type": pool[best][0], "start": out_len, "end": out_len + len(val), "value": val})
        text.append(val)
        out_len += len(val)
        pos = m.end()
    text.append(raw[pos:])
    if len(used) < max(2, len(pool) - 2) or "[[" in raw[pos:] or "]]" in raw[pos:]:
        return None
    t = "".join(text)
    covered = set()
    for e in ents:
        assert t[e["start"] : e["end"]] == e["value"]
        covered.update(range(e["start"], e["end"]))
    # a value left out of the marks must not appear unmarked either
    low = t.lower()
    for i, (_, v) in enumerate(pool):
        if i not in used and len(_key(v)) >= 3 and v.lower()[: max(3, len(v) - 3)] in low:
            return None
    # a value repeated without a mark would be unannotated personal data: drop the text
    for e in ents:
        for m in re.finditer(re.escape(e["value"]), t):
            if m.start() not in covered:
                return None
    return t, ents


def generate(per_lang: int, model: str, seed: int, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for li, lang in enumerate(("ru", "en")):
        vals = Values(seed + 1000 * li, lang)
        path = out / f"{'ru' if lang == 'ru' else 'uk'}.jsonl"
        done = {json.loads(x)["id"] for x in path.open()} if path.exists() else set()
        r = random.Random(seed + 7 + li)
        n_ok = len(done)
        i = 0
        with path.open("a", encoding="utf-8") as f:
            while n_ok < per_lang:
                genre, sentences = r.choice(GENRES[lang])
                pool = vals.pick()
                did = f"{lang}-{i:04d}"
                i += 1
                if did in done:
                    continue
                items = "\n".join(f"- {v}" for _, v in pool)
                prompt = (PROMPT_RU if lang == "ru" else PROMPT_EN).format(genre=genre, n=sentences, items=items)
                try:
                    raw = ask(model, prompt, seed + i)
                except Exception as e:
                    print("request failed", did, e)
                    continue
                res = annotate(raw, pool, lang)
                if res is None:
                    continue
                text, ents = res
                f.write(
                    json.dumps(
                        {"id": did, "lang": lang, "doc_type": genre, "text": text, "entities": ents}, ensure_ascii=False
                    )
                    + "\n"
                )
                f.flush()
                n_ok += 1
                if n_ok % 20 == 0:
                    print(lang, n_ok, "texts", flush=True)
        docs = [json.loads(x) for x in path.open()]
        c = Counter(e["type"] for d in docs for e in d["entities"])
        print(f"{lang}: {len(docs)} texts, {dict(sorted(c.items()))}", flush=True)
    (out / "SEED").write_text(f"{seed} {model}\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-lang", type=int, default=240)
    ap.add_argument("--model", default="qwen3:4b-instruct-2507-q4_K_M")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--out", type=Path, default=Path("data/dev9"))
    a = ap.parse_args()
    generate(a.per_lang, a.model, a.seed, a.out)


if __name__ == "__main__":
    main()
