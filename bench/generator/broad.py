"""Development set 8: short and technical texts in Russian and English.

python -m bench.generator.broad [--seed N] [--per-type N] [--out DIR]

Genres: support chat messages, IT service tickets, issue tracker comments, staff tables,
news paragraphs and short forms. Besides names, addresses, organisations and contacts the
texts carry network identifiers (IP, MAC, URL), credentials (passwords, API keys and tokens in
their documented formats), logins, staff numbers, cities and countries. About a quarter of the
texts contain no personal data at all and carry ordinary numbers (versions, prices, build and
ticket numbers, dates), so over-masking is measured on them. Built with Faker only; for
development, never a held-out set.
"""

from __future__ import annotations

import argparse
import base64
import json
import random
import string
from collections import Counter
from pathlib import Path

from faker import Faker

from bench.generator import ids
from bench.generator.persons import phone_ru, phone_uk
from bench.generator.render import Doc, Noise

DEFAULT_SEED = 20261208
PER_TYPE = 60
NEGATIVE_SHARE = 0.25
TECH_TYPES = ("IP", "MAC", "URL", "SECRET", "USERNAME", "STAFF_ID")


def _rand(r: random.Random, alphabet: str, n: int) -> str:
    return "".join(r.choice(alphabet) for _ in range(n))


AN = string.ascii_letters + string.digits


def secret(r: random.Random) -> str:
    kind = r.randrange(8)
    if kind == 0:
        return "AKIA" + _rand(r, string.ascii_uppercase + string.digits, 16)
    if kind == 1:
        return "ghp_" + _rand(r, AN, 36)
    if kind == 2:
        return "xoxb-" + "-".join(_rand(r, string.digits, 12) for _ in range(2)) + "-" + _rand(r, AN, 24)
    if kind == 3:
        return "sk_live_" + _rand(r, AN, 24)
    if kind == 4:
        return "AIza" + _rand(r, AN + "_-", 35)
    if kind == 5:
        head = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
        body = base64.urlsafe_b64encode(json.dumps({"sub": _rand(r, string.digits, 8)}).encode()).decode().rstrip("=")
        return f"{head}.{body}.{_rand(r, AN + '_-', 43)}"
    if kind == 6:
        return "glpat-" + _rand(r, AN, 20)
    return "sk-" + _rand(r, AN, 40)


def password(r: random.Random) -> str:
    return (
        _rand(r, string.ascii_letters, r.randint(4, 7))
        + _rand(r, string.digits, r.randint(2, 4))
        + r.choice("!#$%&*?@")
    )


def ipv4(r: random.Random) -> str:
    first = r.choice((10, 172, 192, r.randint(11, 223)))
    return ".".join(str(x) for x in (first, r.randint(0, 255), r.randint(0, 255), r.randint(1, 254)))


def ipv6(r: random.Random) -> str:
    return ":".join(f"{r.randint(0, 0xFFFF):x}" for _ in range(8))


def mac(r: random.Random) -> str:
    sep = r.choice((":", "-"))
    return sep.join(f"{r.randint(0, 255):02X}" for _ in range(6))


class World:
    def __init__(self, seed: int, lang: str):
        self.rng = random.Random(seed)
        self.lang = lang
        self.f = Faker("ru_RU" if lang == "ru" else "en_GB")
        self.f.seed_instance(seed)
        self.us = Faker("en_US")
        self.us.seed_instance(seed + 1)

    def person(self) -> dict:
        r, f = self.rng, self.f
        male = r.random() < 0.5
        if self.lang == "ru":
            last = f.last_name_male() if male else f.last_name_female()
            first = f.first_name_male() if male else f.first_name_female()
            middle = f.middle_name_male() if male else f.middle_name_female()
            login = f.user_name()
            phone = phone_ru(r)
        else:
            last, first, middle = f.last_name(), (f.first_name_male() if male else f.first_name_female()), ""
            login = f.user_name()
            phone = phone_uk(r)
        return {
            "first": first,
            "last": last,
            "middle": middle,
            "login": login,
            "email": f"{login}@{f.free_email_domain()}",
            "phone": phone,
            "city": f.city(),
            "address": f.address().replace("\n", ", "),
            "staff": r.choice(
                (f"{r.randint(1000, 99999)}", f"EMP-{r.randint(1000, 99999)}", f"TN{r.randint(100000, 999999)}")
            ),
            "card": ids.gen_card(r),
        }


def full(p: dict, lang: str, r: random.Random) -> str:
    if lang == "ru":
        return r.choice(
            (
                f"{p['last']} {p['first']} {p['middle']}",
                f"{p['first']} {p['last']}",
                f"{p['last']} {p['first'][0]}.{p['middle'][0]}.",
            )
        )
    return r.choice((f"{p['first']} {p['last']}", f"{p['first'][0]}. {p['last']}"))


# ---------- texts without personal data ----------

NEG_RU = (
    "Сборка 4.12.7 выпущена, размер дистрибутива 182 МБ, время сборки 14 минут.",
    "Счёт на оплату лицензий: 24 места по 3 900 ₽, итого 93 600 ₽, срок до 15.03.2026.",
    "Тикет закрыт: после обновления драйвера до версии 535.104 ошибка не воспроизводится.",
    "Совещание перенесено на четверг, 14:30, переговорная на третьем этаже.",
    "В отчёте за квартал выручка выросла на 12,4%, маржинальность 18%.",
    "Сервис недоступен с 02:00 до 04:00 по московскому времени из-за планового обслуживания.",
    "Обновите конфигурацию: timeout=30, retries=5, pool_size=20.",
    "Задача PROJ-4821 переведена в статус «Готово к тестированию».",
)
NEG_EN = (
    "Build 4.12.7 is out; the installer is 182 MB and the build took 14 minutes.",
    "Licence invoice: 24 seats at £39 each, total £936, due 15/03/2026.",
    "Closed: after updating the driver to 535.104 the error no longer reproduces.",
    "The meeting moved to Thursday at 2:30 pm, third-floor room.",
    "Quarterly revenue grew 12.4% and the margin reached 18%.",
    "The service will be unavailable from 02:00 to 04:00 UTC for planned maintenance.",
    "Update the configuration: timeout=30, retries=5, pool_size=20.",
    "Issue PROJ-4821 moved to Ready for QA.",
)


def negative(w: World, d: Doc) -> None:
    r = w.rng
    pool = NEG_RU if w.lang == "ru" else NEG_EN
    for s in r.sample(pool, r.randint(1, 3)):
        d.t(s + " ")


# ---------- genres ----------


def chat(w: World, d: Doc) -> None:
    r, ru, p = w.rng, w.lang == "ru", w.person()
    if ru:
        d.t(r.choice(("Добрый день! Меня зовут ", "Здравствуйте, это ", "привет, я ")))
        d.e("PERSON", full(p, "ru", r)).t(r.choice((", не могу войти в личный кабинет. ", ". Не приходит код. ")))
        if r.random() < 0.6:
            d.t("Мой логин ").e("USERNAME", p["login"]).t(", ")
        d.t("телефон ").e("PHONE", p["phone"]).t(r.choice((", почта ", ". Пишите на ")))
        d.e("EMAIL", p["email"]).t(". ")
        if r.random() < 0.5:
            d.t("Живу в ").e("ADDRESS", p["city"]).t(", карта ").e("CARD", p["card"]).t(" заблокирована.")
    else:
        d.t(r.choice(("Hi, this is ", "Hello, my name is ", "hey it's ")))
        d.e("PERSON", full(p, "en", r)).t(r.choice((". I can't log in. ", ", the reset code never arrives. ")))
        if r.random() < 0.6:
            d.t("My username is ").e("USERNAME", p["login"]).t(", ")
        d.t("phone ").e("PHONE", p["phone"]).t(", email ").e("EMAIL", p["email"]).t(". ")
        if r.random() < 0.5:
            d.t("I'm in ").e("ADDRESS", p["city"]).t(" and my card ").e("CARD", p["card"]).t(" was blocked.")


def ticket(w: World, d: Doc) -> None:
    r, ru, p = w.rng, w.lang == "ru", w.person()
    host = f"srv-{_rand(r, string.ascii_lowercase, 4)}-{r.randint(1, 40):02d}"
    if ru:
        d.t(f"Заявка INC{r.randint(100000, 999999)}. Инициатор: ").e("PERSON", full(p, "ru", r)).t(", таб. № ").e(
            "STAFF_ID", p["staff"]
        ).t(".\n")
        d.t(f"Узел {host}, адрес ").e("IP", ipv4(r)).t(", MAC ").e("MAC", mac(r)).t(".\n")
        d.t("Пользователь ").e("USERNAME", p["login"]).t(" не может подключиться к VPN. ")
        d.t("Временный пароль: ").e("SECRET", password(r)).t(". ")
        if r.random() < 0.5:
            d.t("Лог: ").e("URL", f"https://{w.f.domain_name()}/logs/{r.randint(1000, 9999)}").t(".")
    else:
        d.t(f"Ticket INC{r.randint(100000, 999999)}. Raised by ").e("PERSON", full(p, "en", r)).t(", employee ID ").e(
            "STAFF_ID", p["staff"]
        ).t(".\n")
        d.t(f"Host {host}, address ").e("IP", r.choice((ipv4(r), ipv6(r)))).t(", MAC ").e("MAC", mac(r)).t(".\n")
        d.t("User ").e("USERNAME", p["login"]).t(" cannot connect to the VPN. ")
        d.t("Temporary password: ").e("SECRET", password(r)).t(". ")
        if r.random() < 0.5:
            d.t("Log: ").e("URL", f"https://{w.f.domain_name()}/logs/{r.randint(1000, 9999)}").t(".")


def comment(w: World, d: Doc) -> None:
    r, ru, p, q = w.rng, w.lang == "ru", w.person(), w.person()
    if ru:
        d.t("@").e("USERNAME", p["login"]).t(" ").t(
            r.choice(("посмотри, пожалуйста: в конфиге остался ключ ", "в коммите засветился токен "))
        )
        d.e("SECRET", secret(r)).t(", его надо отозвать. ")
        d.t("Доступ к стенду ").e("IP", ipv4(r)).t(" выдала ").e("PERSON", full(q, "ru", r)).t(".")
    else:
        d.t("@").e("USERNAME", p["login"]).t(" ").t(
            r.choice(("please check: the config still has the key ", "the commit leaked a token "))
        )
        d.e("SECRET", secret(r)).t(", it must be revoked. ")
        d.t("Access to the staging box ").e("IP", ipv4(r)).t(" was granted by ").e("PERSON", full(q, "en", r)).t(".")


def table(w: World, d: Doc) -> None:
    r, ru = w.rng, w.lang == "ru"
    d.t(
        "| ФИО | Таб. № | Город | Телефон | Email |\n|---|---|---|---|---|\n"
        if ru
        else "| Name | Staff ID | City | Phone | Email |\n|---|---|---|---|---|\n"
    )
    for _ in range(r.randint(2, 5)):
        p = w.person()
        d.t("| ").e("PERSON", full(p, w.lang, r)).t(" | ").e("STAFF_ID", p["staff"]).t(" | ").e("ADDRESS", p["city"])
        d.t(" | ").e("PHONE", p["phone"]).t(" | ").e("EMAIL", p["email"]).t(" |\n")


def news(w: World, d: Doc) -> None:
    r, ru, p, q = w.rng, w.lang == "ru", w.person(), w.person()
    org, org2 = w.f.company(), w.f.company()
    country = w.f.country()
    if ru:
        d.t("Генеральный директор ").e("ORG", org).t(" ").e("PERSON", full(p, "ru", r)).t(
            " заявил, что компания откроет офис в "
        )
        d.e("ADDRESS", p["city"]).t(". Партнёром проекта выступит ").e("ORG", org2).t(" из страны ").e(
            "ADDRESS", country
        )
        d.t(". Комментарий дал также ").e("PERSON", full(q, "ru", r)).t(".")
    else:
        d.t("The chief executive of ").e("ORG", org).t(", ").e("PERSON", full(p, "en", r)).t(
            ", said the company would open an office in "
        )
        d.e("ADDRESS", p["city"]).t(". The partner is ").e("ORG", org2).t(" of ").e("ADDRESS", country)
        d.t(". ").e("PERSON", full(q, "en", r)).t(" also commented.")


def form(w: World, d: Doc) -> None:
    r, ru, p = w.rng, w.lang == "ru", w.person()
    if ru:
        d.t("Анкета участника\nФИО: ").e("PERSON", f"{p['last']} {p['first']} {p['middle']}").t("\nАдрес: ").e(
            "ADDRESS", p["address"]
        )
        d.t("\nТелефон: ").e("PHONE", p["phone"]).t("\nЛогин: ").e("USERNAME", p["login"]).t("\nПароль: ").e(
            "SECRET", password(r)
        ).t("\n")
    else:
        d.t("Registration form\nName: ").e("PERSON", f"{p['first']} {p['last']}").t("\nAddress: ").e(
            "ADDRESS", p["address"]
        )
        d.t("\nPhone: ").e("PHONE", p["phone"]).t("\nUsername: ").e("USERNAME", p["login"]).t("\nPassword: ").e(
            "SECRET", password(r)
        ).t("\n")


GENRES = {"chat": chat, "ticket": ticket, "comment": comment, "table": table, "news": news, "form": form}


def generate(seed: int = DEFAULT_SEED, per_type: int = PER_TYPE) -> dict[str, list[dict]]:
    out = {}
    for li, lang in enumerate(("ru", "uk")):
        w = World(seed + 1000 * li, lang)
        docs = []
        for genre, build in GENRES.items():
            for i in range(per_type):
                noisy = w.rng.random() < 0.4
                d = Doc(w.rng, Noise(double_space=0.03, typo=0.01, name_typo=0.05) if noisy else Noise(), lang)
                if w.rng.random() < NEGATIVE_SHARE:
                    negative(w, d)
                    g = "negative"
                else:
                    build(w, d)
                    if w.rng.random() < 0.3:
                        d.t(" ")
                        negative(w, d)
                    g = genre
                docs.append(
                    {
                        "id": f"{lang}-{genre}-{i:03d}",
                        "lang": lang,
                        "doc_type": g,
                        "noisy": noisy,
                        "text": d.text(),
                        "entities": d.entities,
                    }
                )
        out[lang] = docs
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--per-type", type=int, default=PER_TYPE)
    ap.add_argument("--out", type=Path, default=Path("data/dev8"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for lang, docs in generate(a.seed, a.per_type).items():
        with (a.out / f"{lang}.jsonl").open("w", encoding="utf-8") as f:
            for doc in docs:
                f.write(json.dumps(doc, ensure_ascii=False) + "\n")
        c = Counter(e["type"] for doc in docs for e in doc["entities"])
        print(
            f"{lang}: {len(docs)} texts, {sum(1 for x in docs if not x['entities'])} without personal data, {dict(sorted(c.items()))}"
        )
    (a.out / "SEED").write_text(f"{a.seed}\n")


if __name__ == "__main__":
    main()
