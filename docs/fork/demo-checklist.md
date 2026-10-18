# Демо TDD-конвейера: чек-лист

Проект: `~/Dev/tdd-pipeline-demo` (git, ветка `main`, pytest в `.venv`).
Свежая сессия Claude Code в этой папке. Скрипты лежат в
`~/Dev/superpowers-fork/skills/orchestrate/scripts/bin/` — ниже просто `bin/`.

Задача для brainstorming, примерно: «калькулятор на Python: ошибки и типы,
операции add/sub/mul/div (деление на ноль — CalcError), разбор выражений с
приоритетом, CLI поверх разбора». Ожидаемая раскладка — 3 задачи воркеров в
2 волнах поверх волны 0.

## Шаги и что должно быть видно

**0. Старт сессии**
- [ ] Загрузился форк, а не 7.0.0: в `/plugin` — `superpowers@superpowers-fork 6.2.0-vova.1`;
  в списке скиллов есть `write-tests` и `orchestrate`.

**1. brainstorming**
- [ ] Вопросы по одному, 2–3 подхода, дизайн по частям с подтверждением (версия из твоего патча).
- [ ] Спека закоммичена в `docs/superpowers/specs/…-design.md`, тебя просят её проверить.

**2. writing-plans**
- [ ] Рядом лежат `…plan.md` и `…plan.json`; модель сама запускает `plan_check` → `ok`.
- [ ] Волна 0: `calc/__init__.py`, ошибки/типы, `pyproject.toml`; волна 1: операции и разбор
  (не пересекаются по файлам); волна 2: CLI.
- [ ] В конце три варианта исполнения, третий — **TDD pipeline**.

**3. write-tests** (после выбора TDD pipeline)
- [ ] `pipeline_init`: `created pipeline.yaml (test_cmd: {root}/.venv/bin/python -m pytest -q {tests})`,
  guard_hook, `.claude/settings.json` с хуком и 9 deny-правилами, коммит ровно трёх файлов.
- [ ] Тебе показывают `test_cmd` / `setup_cmd` и просят подтвердить.
- [ ] Волна 0 написана целиком, её тесты зелёные; для волн 1–2 — только тесты и заглушки
  с `raise NotImplementedError`, без логики.
- [ ] `verify_red` гоняется до `ok` (если первый прогон сразу `ok` — тоже нормально).
- [ ] `lock_tests` → сводка тестов по задачам; `git tag` показывает `tests-locked`.

**3а. Две проверки руками** (после лока, в отдельной ветке, потом её удалить):
```bash
git switch -c probe
echo -e '\n\ndef test_green():\n    assert True' >> tests/<любой тест волны 1>.py
bin/verify_red docs/superpowers/plans/<план>.plan.json   # ждём exit 1: "passes against the stub"
git commit -qam probe && bin/check_lock --ref probe      # ждём exit 1: "modified  tests/…"
git switch main && git branch -D probe
```

**4. orchestrate**
- [ ] Модель запускает `orchestrate` в фоне и ждёт, а не опрашивает.
- [ ] В выводе: `lock tests-locked pinned at …`, волна 1 — две задачи параллельно,
  волна 2 стартует только после `merged` обеих задач волны 1.
- [ ] Во время работы: `git worktree list` показывает `.worktrees/task-*`; после — только main.
- [ ] `git log --graph --oneline` — по merge-коммиту `Merge task N: …` на задачу.
- [ ] Exit 0 → `all waves merged`, токены и стоимость в итоговой строке.

**5. Финал**
- [ ] `final_verify: ok`.
- [ ] `hack_scan` — список наводок (может быть пустым).
- [ ] Ревьюер на сильной модели с `hack-review-prompt.md`; отчёт с LIKELY / SUSPECT / NOTE.

## Три непроверенные вещи — где смотреть

Всё в `~/Dev/tdd-pipeline-demo/.pipeline/`.

**1. `--resume` при промпте через stdin.** Проверяется, только если какой-то задаче
понадобилось ≥ 2 итераций (`report.json` → `tasks.<id>.iterations`).
- `report.json` → `tasks.<id>.attempts[1].session` — не `(fresh)`, а id сессии из
  `attempts[0]`; `worker_error: false`.
- `logs/<id>/iter-02.worker.json` — нормальный результат, а не ошибка вида «No conversation found».
- Если все задачи зелёные с первой итерации — путь resume не задействован, так и скажи;
  проверю отдельно.

**2. Реальный формат ошибки лимита.** Появится, только если упрёшься в лимит.
- Распознанный: `logs/<id>/rate-limit.log` + строки `rate limited, waiting …` в выводе.
- Нераспознанный (хуже): `grep -l -i -E '429|529|rate|overloaded|usage limit' logs/*/iter-*.worker.json logs/*/iter-*.worker.stderr`
  — если что-то нашлось в попытке с `worker_error: true`, принеси этот файл целиком: по нему
  поправлю поля распознавания.

**3. Поля токенов в JSON `claude -p`.**
- `logs/<id>/iter-01.worker.json` — есть ли `usage.input_tokens`, `usage.output_tokens`,
  `usage.cache_read_input_tokens`, `usage.cache_creation_input_tokens`, `total_cost_usd`.
- `report.json` → `tasks.<id>.tokens` и `totals` — не нули. Нули при непустом `usage`
  в worker.json = я читаю не те ключи.

## Что принести сюда

- `.pipeline/report.json` и папку `.pipeline/logs/` (или путь к ним — я прочитаю сам).
- Где модель отклонилась от ожидаемого на шагах 1–5: в каком месте и что сказала.
