## What changes / Что меняется



## Checks / Проверки

- [ ] `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q`
- [ ] A behaviour change comes with a test that fails before it / Изменение поведения идёт с тестом, который падал до него
- [ ] Refactoring: `scripts.golden check` shows no differences / Рефакторинг: `scripts.golden check` без различий
- [ ] No tuning on `data/holdout*`, no real personal data / Без подгонки под `data/holdout*` и без настоящих персональных данных
