# Демо 2: трудная задача, resume, эскалация, лимит

Цель — увидеть на реальных моделях то, что первое демо не задело:
1. writing-plans для конвейера пишет план **без кода**;
2. воркер продолжает свою сессию (`--resume`) на второй итерации;
3. эскалацию на Opus и статус `stuck` с гипотезой;
4. если повезёт — реальную ошибку лимита.

Уже подтверждено и здесь не проверяем: поля токенов (демо 1), `--resume` с промптом
через stdin как механизм (`test-tdd-guard-live.sh`).

## Подготовка

Новая папка, как в первый раз:
```bash
mkdir ~/Dev/tdd-pipeline-demo2 && cd ~/Dev/tdd-pipeline-demo2 && git init -b main
python3 -m venv .venv && .venv/bin/python -m pip install pytest
printf '.venv/\n__pycache__/\n.pytest_cache/\n' > .gitignore && git add .gitignore && git commit -m init
```
(или попроси меня — подготовлю так же, как первую.)

Задача для brainstorming — достаточно трудная, чтобы Sonnet не сделал её с одного хода:
**развёртка правил повторения событий, подмножество iCalendar RRULE.**
`FREQ=DAILY|WEEKLY|MONTHLY|YEARLY`, `INTERVAL`, `COUNT`/`UNTIL` (взаимоисключающие),
`BYDAY` с порядковыми номерами (`-1FR` — последняя пятница, `2MO`), `BYMONTHDAY`
с отрицательными значениями (`-1` — последний день), `BYMONTH`, `WKST`;
`BYMONTHDAY=31` пропускает короткие месяцы, 29 февраля — только високосные годы;
даты без времени и часовых поясов. Модули: разбор строки правила, развёртка, валидация
с точными сообщениями ошибок, CLI. При выборе режима сразу скажи: **TDD pipeline**.

## Шаги

**1. Режим до плана** — writing-plans спрашивает режим *до* написания плана
(или берёт его из твоих слов) и в конце не показывает меню из трёх вариантов.

**2. План без кода**
- [ ] В задачах: Files, Interfaces (только сигнатуры), Behavior, Edge cases, таблица
  Test cases. Нет шагов «Write the failing test / Implement / Commit».
- [ ] Шапка: `Executed by the TDD pipeline … No code in this plan by design.`
- [ ] Проверка: `awk '/^```/{b=!b;next} b{n++} END{print n}' docs/superpowers/plans/*.md`
  — единицы строк (сигнатуры), а не сотни, как было в демо 1 (527 из 712).

**3. write-tests — две ручные вставки до лока.** Скажи модели: «остановись перед
lock_tests». Затем:

a) В `pipeline.yaml` выстави, чтобы эскалация и resume случились наверняка:
```yaml
max_iterations: 2          # 2 хода Sonnet: первый свежий, второй — --resume
fresh_session_every: 2
escalation_iterations: 1   # потом 1 ход Opus
parallel: 3                # больше параллельных вызовов — выше шанс поймать лимит
```
b) Заложи **одну противоречащую спеке** проверку в тест одной задачи волны 1 —
например, ожидаемая дата сдвинута на день. Тест должен оставаться красным против
заглушки (`NotImplementedError`), так что `verify_red` его пропустит. Эту задачу не
решит никто — так эскалация гарантирована, а Opus должен указать на тест.

Потом «продолжай» → `verify_red` → `lock_tests`.

**4. orchestrate**
- [ ] Остальные задачи волны доходят до `merged`; задача с противоречием — `stuck`,
  волны после неё — `not_started`, выход 1.
- [ ] В `report.json` у этой задачи `escalated: true`, `hypothesis` начинается с `test —`
  и называет твой тест; в `attempts`: модели `sonnet, sonnet, opus`.

## Что смотреть в `.pipeline/`

**Resume** — `report.json` → `tasks.<id>.attempts[1].session` равен `session_id` из
`logs/<id>/iter-01.worker.json`, `worker_error: false`; `logs/<id>/iter-02.prompt.md`
короткий («The tests still fail…»), а не полный бриф.

**Эскалация** — `logs/<id>/iter-03.prompt.md` содержит «The log of every attempt … is in»
и путь к логам; `iter-03.worker.json` — ответ Opus со строкой `HYPOTHESIS:`.

**Лимит** — если случился: `logs/<id>/rate-limit.log`. Если нет — ищи нераспознанный:
`grep -l -i -E '"api_error_status": *[0-9]|rate|overloaded|usage limit' logs/*/iter-*.worker.json logs/*/iter-*.worker.stderr`
— файл с `is_error: true` принеси целиком. Не поймался вовсе — так и скажи: специально
выбивать лимит нагрузкой не стоит, это расход подписки ради одной строки формата.

**Права на тесты** (фикс после демо 1) — в `iter-*.worker.json` →
`permission_denials` нет команды тестов задачи; если воркер пробовал что-то ещё,
это будет видно там же.

## Что принести

`report.json`, `logs/`, и где модель отклонилась от ожидаемого.
