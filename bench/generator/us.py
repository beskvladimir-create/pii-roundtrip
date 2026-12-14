"""US English development set: python -m bench.generator.us [--seed N] [--per-type N] [--out DIR].

Six document types (employment onboarding, patient intake, residential lease, direct deposit
authorisation, insurance claim, tax preparation engagement) with exact annotation. Identifiers
follow the public specifications: SSN structure (SSA), ITIN ranges (IRS), NANP telephone
numbers, ABA routing numbers with the 3-7-1 checksum, card numbers with Luhn, and common
state driver's licence formats. Each value has several written forms; some appear without a
hint word, and every document carries non-personal numbers (amounts, invoice and policy
numbers, dates) that must stay visible. The set is for development only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import string
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from faker import Faker

from bench.generator import ids
from bench.generator.persons import _fix_faker_now
from bench.generator.render import Doc, Noise

DEFAULT_SEED = 20261206
# The date Faker treats as today (see persons.py); the development set was made on it.
DEFAULT_NOW = dt.date(2026, 12, 6)
PER_TYPE = 50
NOISY_SHARE = 0.4

US_NUMBERS = ("SSN", "ITIN", "BANK_ACCOUNT_US", "DL_US")


def _ssn(r: random.Random) -> str:
    area = r.choice([a for a in range(1, 900) if a != 666])
    return f"{area:03d}{r.randint(1, 99):02d}{r.randint(1, 9999):04d}"


def _itin(r: random.Random) -> str:
    mid = r.choice(list(range(50, 66)) + list(range(70, 89)) + list(range(90, 93)) + list(range(94, 100)))
    return f"9{r.randint(0, 99):02d}{mid:02d}{r.randint(0, 9999):04d}"


def _ssn_form(r: random.Random, d: str, noisy: bool) -> str:
    forms = [f"{d[:3]}-{d[3:5]}-{d[5:]}"]
    if noisy:
        forms += [f"{d[:3]} {d[3:5]} {d[5:]}", d]
    return r.choice(forms)


_ABA_PREFIX = list(range(1, 13)) + list(range(21, 33)) + list(range(61, 73))


def _aba(r: random.Random) -> str:
    while True:
        body = f"{r.choice(_ABA_PREFIX):02d}" + "".join(r.choice(string.digits) for _ in range(6))
        w = (3, 7, 1, 3, 7, 1, 3, 7)
        s = sum(int(c) * k for c, k in zip(body, w, strict=True))
        check = (10 - s % 10) % 10
        return body + str(check)


def _account(r: random.Random) -> str:
    return "".join(r.choice(string.digits) for _ in range(r.randint(8, 12)))


def _phone(r: random.Random, noisy: bool) -> str:
    npa = f"{r.randint(2, 9)}{r.randint(0, 9)}{r.randint(0, 9)}"
    while npa[1:] == "11":
        npa = f"{r.randint(2, 9)}{r.randint(0, 9)}{r.randint(0, 9)}"
    nxx = f"{r.randint(2, 9)}{r.randint(0, 9)}{r.randint(0, 9)}"
    line = f"{r.randint(0, 9999):04d}"
    forms = [f"({npa}) {nxx}-{line}", f"{npa}-{nxx}-{line}"]
    if noisy:
        forms += [f"{npa}.{nxx}.{line}", f"+1 {npa} {nxx} {line}", f"1-{npa}-{nxx}-{line}"]
    return r.choice(forms)


# common driver's licence formats by state (number of letters, digits, grouping)
_DL = {
    "CA": lambda r: r.choice(string.ascii_uppercase) + _digits(r, 7),
    "NY": lambda r: _group(_digits(r, 9), (3, 3, 3), " "),
    "TX": lambda r: _digits(r, 8),
    "FL": lambda r: _group(r.choice(string.ascii_uppercase) + _digits(r, 12), (4, 3, 2, 3, 1), "-"),
    "IL": lambda r: _group(r.choice(string.ascii_uppercase) + _digits(r, 11), (4, 4, 4), "-"),
    "PA": lambda r: _group(_digits(r, 8), (2, 3, 3), " "),
    "OH": lambda r: "".join(r.choice(string.ascii_uppercase) for _ in range(2)) + _digits(r, 6),
    "MI": lambda r: _group(r.choice(string.ascii_uppercase) + _digits(r, 12), (1, 3, 3, 3, 3), " "),
    "NJ": lambda r: _group(r.choice(string.ascii_uppercase) + _digits(r, 14), (5, 5, 5), " "),
}


def _digits(r: random.Random, n: int) -> str:
    return "".join(r.choice(string.digits) for _ in range(n))


def _group(s: str, sizes: tuple[int, ...], sep: str) -> str:
    out, i = [], 0
    for k in sizes:
        out.append(s[i : i + k])
        i += k
    return sep.join(out)


@dataclass
class PersonUS:
    first: str
    middle: str
    last: str
    title: str
    dob: dt.date
    ssn: str
    itin: str
    dl_state: str
    dl: str
    street: str
    unit: str
    city: str
    state: str
    zip: str
    phone: str
    email: str
    card: str
    routing: str
    account: str
    pid: str


class WorldUS:
    def __init__(self, seed: int, now: dt.date = DEFAULT_NOW):
        _fix_faker_now(now)
        self.rng = random.Random(seed)
        self.f = Faker("en_US")
        self.f.seed_instance(seed)
        self._n = 0

    def person(self, noisy: bool) -> PersonUS:
        r, f = self.rng, self.f
        male = r.random() < 0.5
        first = f.first_name_male() if male else f.first_name_female()
        middle = f.first_name_male() if male else f.first_name_female()
        state = r.choice(list(_DL))
        self._n += 1
        unit = r.choice(
            (
                "",
                "",
                f"Apt {r.randint(1, 40)}{r.choice('ABCD')}",
                f"Unit {r.randint(100, 999)}",
                f"Suite {r.randint(100, 900)}",
            )
        )
        return PersonUS(
            first=first,
            middle=middle,
            last=f.last_name(),
            title="Mr." if male else r.choice(("Ms.", "Mrs.")),
            dob=dt.date(1950, 1, 1) + dt.timedelta(days=r.randint(0, 365 * 55)),
            ssn=_ssn(r),
            itin=_itin(r),
            dl_state=state,
            dl=_DL[state](r),
            street=f"{f.building_number()} {f.street_name()}",
            unit=unit,
            city=f.city(),
            state=state if r.random() < 0.6 else f.state_abbr(include_territories=False),
            zip=f.zipcode() if r.random() < 0.8 else f.zipcode_plus4(),
            phone=_phone(r, noisy),
            email=f.free_email(),
            card=ids.gen_card(r, r.choice(("visa", "mastercard"))),
            routing=_aba(r),
            account=_account(r),
            pid=f"us-p{self._n:05d}",
        )

    def org(self) -> tuple[str, str, str]:
        f, r = self.f, self.rng
        addr = f"{f.building_number()} {f.street_name()}, {f.city()}, {f.state_abbr(include_territories=False)} {f.zipcode()}"
        return f.company(), addr, _phone(r, False)


def _date(d: dt.date, r: random.Random) -> str:
    return r.choice((d.strftime("%m/%d/%Y"), d.strftime("%B %-d, %Y"), d.strftime("%Y-%m-%d")))


def _address(p: PersonUS, r: random.Random) -> str:
    unit = f", {p.unit}" if p.unit else ""
    sep = r.choice((", ", "\n")) if r.random() < 0.3 else ", "
    return f"{p.street}{unit}{sep}{p.city}, {p.state} {p.zip}"


def _name(d: Doc, p: PersonUS, form: str = "full") -> Doc:
    v = {
        "full": f"{p.first} {p.last}",
        "middle": f"{p.first} {p.middle[0]}. {p.last}",
        "titled": f"{p.title} {p.last}",
        "formal": f"{p.last.upper()}, {p.first}",
        "first": p.first,
    }[form]
    if form == "titled":
        d.t(p.title + " ")
        v = p.last
    return d.e("PERSON", v, canonical=f"{p.first} {p.last}", pid=p.pid)


def _ssn_line(d: Doc, p: PersonUS, r: random.Random, noisy: bool) -> None:
    hint = (
        r.choice(("SSN: ", "Social Security No. ", "SS# ", "Social Security Number: "))
        if not noisy or r.random() < 0.7
        else ""
    )
    d.t(hint).e("SSN", _ssn_form(r, p.ssn, noisy), canonical=p.ssn, pid=p.pid)


def _filler(d: Doc, r: random.Random) -> None:
    """Non-personal numbers that must stay visible."""
    d.t(
        r.choice(
            (
                f"Reference: invoice INV-{r.randint(10000, 99999)}, amount due ${r.randint(100, 9999):,}.{r.randint(0, 99):02d}.\n",
                f"Policy number POL-{r.randint(100000, 999999)}, deductible ${r.choice((250, 500, 1000, 2500))}.\n",
                f"Form W-4 (Rev. December 2025), OMB No. 1545-0074, page {r.randint(1, 4)} of {r.randint(4, 6)}.\n",
                f"Case ID {r.randint(2025, 2026)}-{r.randint(1000, 9999)}; processed on {r.randint(1, 12)}/{r.randint(1, 28)}/2026.\n",
            )
        )
    )


def employment(w: WorldUS, d: Doc, noisy: bool) -> None:
    r = w.rng
    p, (org, oaddr, ophone) = w.person(noisy), w.org()
    d.t("EMPLOYEE ONBOARDING FORM\n\nEmployer: ").e("ORG", org).t(", ").e("ADDRESS", oaddr).t(", tel. ").e(
        "PHONE", ophone
    ).t("\n\n")
    d.t("Employee name: ")
    _name(d, p, r.choice(("full", "middle", "formal")))
    d.t("\nDate of birth: ").e("DATE_OF_BIRTH", _date(p.dob, r), pid=p.pid).t("\n")
    _ssn_line(d, p, r, noisy)
    d.t("\nHome address: ").e("ADDRESS", _address(p, r), pid=p.pid)
    d.t("\nPhone: ").e("PHONE", p.phone, pid=p.pid).t("  Email: ").e("EMAIL", p.email, pid=p.pid).t("\n")
    d.t(f"Driver's license ({p.dl_state}): ").e("DL_US", p.dl, pid=p.pid).t("\n\n")
    _filler(d, r)
    d.t("Direct deposit: routing number ").e("BANK_ACCOUNT_US", p.routing, pid=p.pid).t(", account number ").e(
        "BANK_ACCOUNT_US", p.account, pid=p.pid
    ).t(".\n\n")
    d.t("I certify that the information above is correct.\nSigned: ")
    _name(d, p)
    d.t(f"\nStart date: {_date(dt.date(2026, r.randint(1, 12), r.randint(1, 28)), r)}\n")


def intake(w: WorldUS, d: Doc, noisy: bool) -> None:
    r = w.rng
    p, g = w.person(noisy), w.person(noisy)
    clinic, caddr, cphone = w.org()
    d.t("NEW PATIENT INTAKE\n").e("ORG", clinic).t("\n").e("ADDRESS", caddr).t("\n\nPatient: ")
    _name(d, p, r.choice(("full", "formal")))
    d.t(", DOB ").e("DATE_OF_BIRTH", _date(p.dob, r), pid=p.pid).t("\n")
    _ssn_line(d, p, r, noisy)
    d.t("\nAddress: ").e("ADDRESS", _address(p, r), pid=p.pid).t("\nCell: ").e("PHONE", p.phone, pid=p.pid).t("\n")
    d.t("Emergency contact: ")
    _name(d, g)
    d.t(" (spouse), ").e("PHONE", g.phone, pid=g.pid).t("\n")
    d.t(
        f"Insurance: member ID {r.choice(string.ascii_uppercase)}{r.randint(10000000, 99999999)}, group {r.randint(1000, 9999)}.\n"
    )
    d.t("Reason for visit: annual physical; blood pressure 128/82; weight 172 lb.\n\n")
    _filler(d, r)
    d.t("Payment on file: card ").e("CARD", p.card, pid=p.pid).t(".\nPatient signature: ")
    _name(d, p, "middle")
    d.t("\n")


def lease(w: WorldUS, d: Doc, noisy: bool) -> None:
    r = w.rng
    t1, t2, ll = w.person(noisy), w.person(noisy), w.person(noisy)
    rent = r.randint(9, 45) * 100
    d.t("RESIDENTIAL LEASE AGREEMENT\n\nThis lease is made between ")
    _name(d, ll)
    d.t(' ("Landlord") and ')
    _name(d, t1)
    d.t(" and ")
    _name(d, t2)
    d.t(' ("Tenants").\n\nPremises: ').e("ADDRESS", _address(t1, r), pid=t1.pid)
    d.t(f".\nMonthly rent: ${rent:,}, due on the 1st. Security deposit: ${rent * 2:,}.\n")
    d.t("Landlord's notice address: ").e("ADDRESS", _address(ll, r), pid=ll.pid).t(", phone ").e(
        "PHONE", ll.phone, pid=ll.pid
    ).t(".\n")
    d.t("Tenant contact: ")
    _name(d, t1, "titled")
    d.t(", ").e("EMAIL", t1.email, pid=t1.pid).t(", ").e("PHONE", t1.phone, pid=t1.pid).t(".\n")
    if r.random() < 0.5:
        d.t("Tenant screening: applicant SSN ").e("SSN", _ssn_form(r, t2.ssn, noisy), canonical=t2.ssn, pid=t2.pid).t(
            ".\n"
        )
    else:
        d.t("Tenant screening: applicant ITIN ").e(
            "ITIN", _ssn_form(r, t2.itin, noisy), canonical=t2.itin, pid=t2.pid
        ).t(".\n")
    _filler(d, r)
    d.t("\nSigned on ").t(_date(dt.date(2026, r.randint(1, 12), r.randint(1, 28)), r)).t(" by ")
    _name(d, t1, "middle")
    d.t(" and ")
    _name(d, ll)
    d.t(".\n")


def deposit(w: WorldUS, d: Doc, noisy: bool) -> None:
    r = w.rng
    p = w.person(noisy)
    bank, baddr, _ = w.org()
    d.t("DIRECT DEPOSIT AUTHORIZATION\n\nI, ")
    _name(d, p)
    d.t(", authorize my employer to deposit my pay into the account below.\n\n")
    d.t("Bank name: ").e("ORG", bank).t("\nBank address: ").e("ADDRESS", baddr).t("\n")
    lab = r.choice(("ABA routing number: ", "Routing #: ", "RTN ", "")) if noisy else "Routing number: "
    d.t(lab).e("BANK_ACCOUNT_US", p.routing, pid=p.pid)
    d.t(r.choice(("\nAccount number: ", "\nAcct # ", "\nChecking account "))).e("BANK_ACCOUNT_US", p.account, pid=p.pid)
    d.t(f"\nDeposit: {r.choice((100, 50, 75))}% of net pay.\n")
    _ssn_line(d, p, r, noisy)
    d.t("\nAddress: ").e("ADDRESS", _address(p, r), pid=p.pid).t("\n")
    _filler(d, r)
    d.t("Signature: ")
    _name(d, p, "middle")
    d.t("   Date: " + _date(dt.date(2026, r.randint(1, 12), r.randint(1, 28)), r) + "\n")


def claim(w: WorldUS, d: Doc, noisy: bool) -> None:
    r = w.rng
    p, o = w.person(noisy), w.person(noisy)
    ins, iaddr, iphone = w.org()
    d.e("ORG", ins).t("\nClaims Department, ").e("ADDRESS", iaddr).t("\n\nDear ")
    _name(d, p, "titled")
    d.t(",\n\nWe have received your claim for the collision of ")
    d.t(_date(dt.date(2026, r.randint(1, 11), r.randint(1, 28)), r)).t(". The other driver, ")
    _name(d, o)
    d.t(f", holds a {o.dl_state} driver's license No. ").e("DL_US", o.dl, pid=o.pid).t(" and can be reached at ").e(
        "PHONE", o.phone, pid=o.pid
    ).t(".\n")
    d.t("Your license on file: ").e("DL_US", p.dl, pid=p.pid).t(f" ({p.dl_state}).\n")
    _filler(d, r)
    d.t("Please call us at ").e("PHONE", iphone).t(" or write to ").e("EMAIL", f"claims@{w.f.domain_name()}").t(
        ".\n\nSincerely,\n"
    )
    _name(d, w.person(noisy))
    d.t("\nClaims Adjuster\n")


def tax(w: WorldUS, d: Doc, noisy: bool) -> None:
    r = w.rng
    p, s = w.person(noisy), w.person(noisy)
    firm, faddr, fphone = w.org()
    d.t("ENGAGEMENT LETTER - 2025 INDIVIDUAL INCOME TAX RETURN\n\n").e("ORG", firm).t(", ").e("ADDRESS", faddr).t(
        "\n\n"
    )
    d.t("Clients: ")
    _name(d, p)
    d.t(" and ")
    _name(d, s)
    d.t(", ").e("ADDRESS", _address(p, r), pid=p.pid).t("\n\n")
    d.t("Taxpayer identification: ")
    _ssn_line(d, p, r, noisy)
    d.t("; spouse ITIN ").e("ITIN", _ssn_form(r, s.itin, noisy), canonical=s.itin, pid=s.pid).t(".\n")
    d.t("Refund by direct deposit to routing ").e("BANK_ACCOUNT_US", p.routing, pid=p.pid).t(", account ").e(
        "BANK_ACCOUNT_US", p.account, pid=p.pid
    ).t(".\n")
    d.t(f"Our fee: ${r.randint(3, 15) * 100:,}. Estimated payments: 4 x ${r.randint(5, 40) * 100:,}.\n")
    _filler(d, r)
    d.t("Questions: ").e("PHONE", fphone).t(".\n\nAccepted by ")
    _name(d, p, "middle")
    d.t(", born ").e("DATE_OF_BIRTH", _date(p.dob, r), pid=p.pid).t(".\n")


DOC_TYPES = {
    "employment": employment,
    "intake": intake,
    "lease": lease,
    "deposit": deposit,
    "claim": claim,
    "tax": tax,
}


def generate(seed: int = DEFAULT_SEED, per_type: int = PER_TYPE, now: dt.date = DEFAULT_NOW) -> list[dict]:
    w = WorldUS(seed, now)
    docs = []
    for doc_type, build in DOC_TYPES.items():
        for i in range(per_type):
            noisy = w.rng.random() < NOISY_SHARE
            noise = Noise(double_space=0.03, typo=0.01, name_typo=0.05) if noisy else Noise()
            d = Doc(w.rng, noise, "us")
            build(w, d, noisy)
            docs.append(
                {
                    "id": f"us-{doc_type}-{i:03d}",
                    "lang": "us",
                    "doc_type": doc_type,
                    "noisy": noisy,
                    "text": d.text(),
                    "entities": d.entities,
                }
            )
    return docs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--per-type", type=int, default=PER_TYPE)
    ap.add_argument("--out", type=Path, default=Path("data/us_dev"))
    ap.add_argument(
        "--now",
        type=dt.date.fromisoformat,
        default=DEFAULT_NOW,
        help="the date Faker treats as today (YYYY-MM-DD)",
    )
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    docs = generate(a.seed, a.per_type, a.now)
    with (a.out / "us.jsonl").open("w", encoding="utf-8") as f:
        for doc in docs:
            f.write(json.dumps(doc, ensure_ascii=False) + "\n")
    (a.out / "SEED").write_text(f"{a.seed}\n")
    print(f"{a.out / 'us.jsonl'}: {len(docs)} documents")
    for t, n in sorted(Counter(e["type"] for doc in docs for e in doc["entities"]).items()):
        print(f"  {t:16s} {n:5d}")


if __name__ == "__main__":
    main()
