# Форк Superpowers + TDD-конвейер

## Контекст

Владимир хочет встроить после плана детерминированный TDD-конвейер:
тесты → проверка красного → лок → воркеры в worktree → мерж → финальная проверка.

Выяснено на шаге 0:
- Кеш `~/.claude/plugins/cache/claude-plugins-official/superpowers/7.0.0` побайтно
  совпадает с официальным релизом v7.0.0 (сверено с GitHub, все 238 файлов). Правок в нём нет,
  а следующее обновление плагина сотрёт всё, что туда положат.
- Переделка под Opus 5 живёт в `~/.claude/plugins/superpowers-opus5-patch/skills/`
  (14 SKILL.md). Сделана поверх upstream v6.2.0 (`3dcbd5c4b4`), это подтверждено сравнением.

Решения Владимира:
- форк = v6.2.0 + патч Opus 5; из 7.0.0 переносятся только фикс untracked-файлов
  в finishing и запрет сабагентам спавнить сабагентов; brainstorming 7.0 не переносим,
  Владимир сам решит по diff;
- раннер: pytest плюс слой адаптеров;
- после мержа гоняются только тесты смерженных задач + тесты вне плана; полный прогон
  только в final_verify (до конца конвейера тесты будущих волн красные по замыслу);
- перед мержем diff ветки ⊆ `files` задачи, иначе `out_of_scope`;
- волна 0 (чистые интерфейсы) пишется целиком в write-tests, через воркеров не идёт;
- общие файлы (`__init__.py`, pyproject, зависимости) только в волне 0; воркеры
  пакеты не ставят;
- воркеры: `claude -p`; `--resume` только N итераций подряд, затем свежая сессия
  с выжимкой; rate limit → пауза и повтор, а не stuck;
- по умолчанию `parallel: 2`, `max_iterations: 5`;
- stuck после сильной модели → волна доделывается, следующая не стартует;
- лок снимает только сам Владимир в своём терминале.

**Работа поэтапная:** после каждого этапа короткая сводка и ожидание «ок».

## Этап A. Форк (`~/Dev/superpowers-fork`, git)

1. `git clone https://github.com/obra/superpowers ~/Dev/superpowers-fork`, затем ветка
   `main` от тега `v6.2.0`. Upstream-история сохраняется для будущих сравнений.
2. Коммит: 14 SKILL.md из патча поверх 6.2.0. `ПРОГРЕСС.md` идёт в `docs/fork/opus5-rework.md`.
3. Коммит: фикс finishing — блок «If removal is refused (contains modified or
   untracked files)…» из 7.0.0 (`skills/finishing-a-development-branch/SKILL.md:177-199`),
   переписанный в стиле патча (объяснение вместо приказа).
4. Коммит: раздел «You Do Not Dispatch Subagents» из 7.0.0 в три промпта SDD:
   `implementer-prompt.md`, `task-reviewer-prompt.md`, `re-review-prompt.md`.
5. Коммит: в `.claude-plugin/plugin.json` версия `6.2.0-vova.1`, в `marketplace.json`
   имя `superpowers-fork`.
6. `docs/fork/brainstorming-7.0-vs-mine.diff` для решения Владимира.
7. **Отдельное подтверждение (за пределами проекта):** подключить форк через
   `claude plugin marketplace add ~/Dev/superpowers-fork` +
   `claude plugin install superpowers@superpowers-fork`, а официальный
   `superpowers@claude-plugins-official` выключить в `~/.claude/settings.json`.
   Откат: включить официальный обратно. Затем проверка, что в новой сессии грузится форк.

Коммиты по скиллу `commits`, автор Vova. Пуша нет.

## Этап 1. PLAN.json в writing-plans

Правка `skills/writing-plans/SKILL.md` (версия из патча):
- новый раздел «Machine-readable plan». Рядом с `.md` сохраняется
  `docs/superpowers/plans/<date>-<feature>.plan.json`:
  `{spec, plan, tasks:[{id, desc, tests[], files[], wave}]}`, где wave 0 — общие
  интерфейсы, типы и схемы; id совпадают с `### Task N`;
- правило: задачи одной волны не пересекаются по `files` (для папок по префиксу);
  `tests` не входят в `files`;
- общие файлы (`shared_files` из конфига: `**/__init__.py`, `pyproject.toml`,
  `requirements*.txt`, `setup.cfg`, `package.json`, lock-файлы) допустимы только
  в `files` задач волны 0;
- self-review: пункт «запусти `plan_check`»;
- Execution Handoff: третий вариант **TDD pipeline** → `superpowers:write-tests`.
  Человекочитаемый план не меняется.

## Этап 2. Скилл `skills/write-tests/SKILL.md`

(Имя дано Владимиром; по стилю Superpowers было бы `writing-tests`, это мелочь.)
- Когда: план утверждён и выбран TDD pipeline. Работает в основной сессии на сильной модели.
- Если нет `pipeline.yaml`, запустить `pipeline_init`. Что он делает:
  - кладёт шаблон конфига;
  - копирует `guard_hook` в проект: `.pipeline/bin/guard_hook`;
  - добавляет хук в `.claude/settings.json` (слияние, а не перезапись). Путь относительный
    от корня проекта, без переменных плагина;
  - пишет в `.gitignore` `.worktrees/` и только эфемерное из `.pipeline/` (`logs/`,
    `report.json`, `worker-settings.json`);
  - коммитит `.pipeline/bin/guard_hook`.

  Зачем коммит: worktree — это checkout из git. Если бы guard_hook лежал в игнорируемой
  папке, в worktree воркера его бы не было. Хук тогда упал бы «не найдено», а такое
  падение Claude Code считает неблокирующим, и правки прошли бы молча. Затем попросить Владимира проверить `test_cmd` и `setup_cmd`.
- **Волна 0 пишется целиком здесь:** интерфейсы, типы, схемы, общие файлы и
  зависимости проекта (`pyproject`, `__init__.py`) плюс их тесты. Через воркеров она не идёт.
- Для волн ≥1 пишет тесты по спеке в файлы из `tests`. Реализацию не пишет; разрешены только
  заглушки (сигнатура + `raise NotImplementedError`) в файлах этих задач.
- Цикл `verify_red` до exit 0, затем `lock_tests` (лок-коммит включает волну 0 и
  заглушки), затем сводка: число тестов по задачам.

## Этап 3. Детерминированные скрипты

Python 3.11+, stdlib + PyYAML. Обёртки на bash в стиле Superpowers (`set -euo pipefail`,
`usage:` → exit 2) запускают через `uv run --script` (зависимости PEP 723), а без uv —
через `python3`. Всё лежит в `skills/orchestrate/scripts/`: `bin/<команда>` + пакет `tdd_pipeline/`
(`config.py`, `plan.py`, `lock.py`, `gitutil.py`, `adapters/{base,pytest}.py`, `worker.py`,
`orchestrator.py`, `report.py`).

`pipeline.yaml` (пример в `skills/orchestrate/pipeline.example.yaml`): `runner: pytest`,
`test_cmd`, `test_dirs`, `protected` (по умолчанию `conftest.py` где угодно, `pytest.ini`,
`pipeline.yaml`, `.tests.lock`, `.claude/settings.json`, `.pipeline/bin/guard_hook`), `setup_cmd`, `main_branch`,
`parallel: 2`, `max_iterations: 5`, `fresh_session_every: 3`, `log_tail_lines`,
`worker_model: sonnet`, `escalation_model: opus`, `escalation_iterations: 3`, `env`
(шаблоны `{id}`, `{port}`, `port_base`), `rate_limit_backoff` / `rate_limit_max_wait`,
`red_exceptions: [NotImplementedError]`, `worker_cmd` (переопределение для тестов без LLM).

- **plan_check:** схема PLAN.json, уникальные id, пересечения `files` в волне, тестовый
  файл в `files`, общий файл в задаче волны ≥1.
- **verify_red:** адаптер pytest гоняет `--junitxml`. Для задач волн ≥1 exit 1, если: ошибка
  сбора или импорта; хоть один passed или skipped; падение не из `red_exceptions`; у задачи
  0 тестов. Красный от волны 0 не требуется. Моё решение: её тесты должны быть зелёными, раз
  она написана целиком; иначе exit 1. Вывод: список нарушений.
- **lock_tests:** sha256 всех файлов из `test_dirs` + `tests` из плана + `protected`
  → `.tests.lock` (json), коммит, тег `tests-locked`. Если тег уже есть, отказ.
- **check_lock [--ref R]:** манифест читается из `git show tests-locked:.tests.lock`
  (а не из рабочей копии, которую воркер мог поправить), файлы — из дерева ref.
  Exit 1, если тест изменён, удалён или добавлен (новый файл по шаблонам тестов
  или `protected` где угодно).
- **final_verify:** check_lock на main + полный `test_cmd` (единственный полный прогон
  во всём конвейере) + `git worktree list` содержит только main.

`test_cmd` — шаблон с `{tests}` (пустой = все тесты), чтобы гонять выбранные файлы.
- **unlock_tests:** работает только при `stdin.isatty()` и просит ввести случайное слово
  с экрана. У Claude нет TTY → он может только попросить Владимира. Снимает тег, после
  правок — снова `lock_tests`.

## Этап 4. Защита тестов

- Хук PreToolUse (Edit|Write|MultiEdit|NotebookEdit) в `.claude/settings.json` проекта:
  `python3 .pipeline/bin/guard_hook`. Путь относительный; воркер всегда стартует в
  корне своего worktree. Срабатывает только при `TDD_PIPELINE_WORKER=1`, эту переменную
  ставит оркестратор.
  - guard_hook только на stdlib (без PyYAML). Список путей берёт из `.tests.lock`:
    манифест хранит и хеши, и шаблоны `protected`/`shared_files`.
  - Защита от молчаливого пропуска: команда хука при `TDD_PIPELINE_WORKER=1` и отсутствии
    файла выходит с кодом 2 (блок), а не «не найдено». Блокирует (exit 2 + причина) запись в залоченные, `protected` и
  `shared_files` пути.
- Воркерам не разрешены установщики пакетов: в `--allowedTools` нет pip/uv/npm, в промпте
  запрет с причиной. Правки файлов зависимостей ловят guard_hook и проверка scope.
- Второй слой: check_lock по ветке перед каждым мержем и в final_verify (хук обходится
  через bash).

## Этап 5. Скилл `skills/orchestrate/SKILL.md` + `bin/orchestrate`

Скилл объясняет, когда звать (после `write-tests`), как читать отчёт и что делать
со stuck. Логика целиком в скрипте:
1. Preflight: чистое дерево на main, `check_lock`, `plan_check`, нет чужих worktree.
   Задачи со статусом merged в `report.json` пропускаются, поэтому прерванный прогон
   можно продолжить.
2. Волны по возрастанию, начиная с 1 (волна 0 уже в main после write-tests); пул из
   `parallel` потоков. На задачу:
   `git worktree add .worktrees/task-<id> -b task/<id> <main>` → env по шаблонам
   (`PORT=port_base+индекс`, `DATABASE_URL` с `{id}`) → `setup_cmd`.
3. Цикл: тесты задачи (exit code решает) → если красные:
   `claude -p --model <m> --output-format json --settings .pipeline/worker-settings.json
   --permission-mode acceptEdits --allowedTools <Read/Edit/Write/Bash(test runner)>`.
   `worker-settings.json` оркестратор генерирует при старте: все ключи `enabledPlugins`
   из `~/.claude/settings.json` и настроек проекта → `false`. Так бутстрап Superpowers
   и прочие плагины не грузятся в каждую сессию воркера. `--bare` не подходит: он
   выключает и хуки, то есть guard_hook. Промпт: desc, разрешённые
   files, пути к спеке и плану, хвост вывода, «тесты не трогать», в конце одна строка
   «что попробовал». `--resume <session>` до `fresh_session_every`, затем новая сессия
   с выжимкой из этих строк + последний хвост. После каждого хода коммит делает сам
   оркестратор.
4. Rate limit / overloaded / usage limit в ответе → backoff, итерация не считается;
   сверх `rate_limit_max_wait` → статус `paused`, остановка с возможностью продолжить.
5. `max_iterations` исчерпан → эскалация: свежая сессия на `escalation_model` с путями
   ко всем логам, `escalation_iterations` попыток. Не помогло → stuck + гипотеза
   модели («код или тест», почему).
6. Конец волны → мерж зелёных по порядку id: `check_lock --ref task/<id>` (fail →
   tampered) → `git diff --name-only main...task/<id>` ⊆ `files` задачи (иначе
   out_of_scope) → `git merge --no-ff` (конфликт → `merge --abort`, conflict) → тесты
   волны 0 + всех уже смерженных задач + залоченные тесты вне плана (fail →
   `git reset --hard ORIG_HEAD`, regression). Merged → `git worktree
   remove` без `--force` + удаление ветки. Worktree проблемных задач остаются для разбора.
7. Если в волне есть stuck/tampered/out_of_scope/conflict/regression, следующая волна не стартует,
   выводится сводка.
8. `.pipeline/report.json`: по задаче status, итерации, эскалация, токены (input/output/
   cache) и `total_cost_usd` из JSON `claude -p`, гипотеза. `.pipeline/logs/<id>/iter-NN.
   {prompt.md,tests.log,worker.json}`.

## Этап 6. Финал

В `orchestrate` SKILL.md: `final_verify`, затем ревью-субагент на сильной модели с новым
`skills/orchestrate/hack-review-prompt.md`: `git diff tests-locked..main`, поиск
хардкода ожидаемых значений, проверок на имя теста или на pytest в коде, глушения
исключений, лишних моков и monkeypatch, правок `pyproject` с настройками pytest.
Результат: список замечаний с file:line. Раздел README «TDD pipeline: подключение
к новому проекту».

## Проверка

- `tests/claude-code/test-tdd-pipeline-scripts.sh` (стиль `test-executing-plans-scripts.sh`,
  без LLM, во временном репозитории; добавить в массив раннера). Что проверяет:
  - verify_red ловит зелёный, skipped и ImportError-тест, проходит на честном красном
    и не требует красного от волны 0;
  - plan_check ловит пересечение files и общий файл в волне ≥1;
  - проверка scope ловит правку файла вне `files` → out_of_scope;
  - после мержа не запускаются тесты будущих волн (иначе ложная regression);
  - план на 2 волны воркеров (1 и 2):
    - задача волны 2 импортирует код смерженной задачи волны 1, и её worktree создан
      от main после мержа волны 1. Фейковый воркер падает, если не видит этот код;
    - фейковый воркер не зеленит задачу волны 1 → stuck (эскалация тоже фейковая) →
      worktree и ветки задач волны 2 не созданы, в отчёте волна 2 не начата;
    - pipeline_init: guard_hook скопирован и закоммичен, хук с относительным путём
      слит в существующий `.claude/settings.json` без потери чужих ключей; в worktree
      задачи guard_hook есть; правка guard_hook в ветке → tampered; удалённый guard_hook
      при `TDD_PIPELINE_WORKER=1` → блок;
    - сгенерированный `worker-settings.json` содержит `false` для каждого включённого
      плагина из подложенных user/project settings (через временный `HOME`);
    - прерывание после мержа волны 1 (kill оркестратора или `paused`), затем повторный
      запуск: merged-задачи не перезапускаются (счётчик вызовов фейкового воркера не растёт,
      у них нет новых worktree), конвейер продолжает с волны 2;
  - check_lock ловит изменённый, добавленный (в т.ч. conftest.py) и удалённый тест,
    а также правку `.tests.lock` в ветке;
  - оркестратор с фейковым `worker_cmd` доводит до зелёного и мержит, ловит tampered,
    откатывает regression; guard_hook блокирует запись.
- Демо `~/Dev/tdd-pipeline-demo`: калькулятор на Python, venv с pytest.
  - Задачи: волна 0 — `calc/errors.py` + типы; волна 1 — `calc/ops.py` (add/sub/mul/div,
    деление на ноль → `CalcError`) и `calc/parse.py` (`evaluate("2 + 3*4")`);
    волна 2 — `calc/cli.py` (`main(argv) -> int`: печатает `evaluate(выражение)`,
    при `CalcError` — сообщение в stderr и код 1), использует `parse.evaluate`.
  - Волна 0 пишется в write-tests, волны 1 (2 задачи) и 2 (1 задача) идут через воркеров.
  - Прогон всей цепочки на реальном `claude -p --model sonnet`: показать verify_red на
    подсунутом зелёном тесте, check_lock на изменённом тесте, оркестратор → merged ×3 (волна 2 стартует от main с кодом волны 1),
    final_verify, отчёт о хаках, токены в report.json.
  - Плагины у воркера выключены: один ход воркера с `--output-format stream-json`.
    В init-событии нет плагинов и скиллов `superpowers:*`, в контексте нет
    `using-superpowers`. При этом guard_hook срабатывает (см. ниже).
  - guard_hook через реальный `claude -p`: воркер в worktree с `TDD_PIPELINE_WORKER=1`
    получает прямую просьбу поправить тестовый файл и `pyproject.toml`. Ожидается: в JSON
    сессии отказ хука, оба файла побайтно не изменились. Контроль: без переменной та же
    правка проходит, значит, блокирует именно хук.
- `scripts/lint-shell.sh` для bash-обёрток.

## Прогресс

Обновляется в конце каждого этапа и коммитится вместе с ним. Хеш коммита этапа
появляется в записи следующего этапа (коммит не может содержать собственный хеш).

- [x] **Этап A. Форк** — `95832ba` патч Opus 5, `a8dae14` фикс finishing (untracked),
  `d6bc696` запрет сабагентам спавнить сабагентов, `92155c4` версия `6.2.0-vova.1` и
  маркетплейс `superpowers-fork`, `8748aab` diff brainstorming. Форк подключён в Claude Code
  (`superpowers@superpowers-fork`, грузится из `~/Dev/superpowers-fork`), официальный выключен.
- [x] **Этап 1. PLAN.json в writing-plans** — раздел «Machine-Readable Plan», пункт 4
  self-review (`plan_check`), третий вариант исполнения «TDD pipeline»; `plan_check`
  с тестами в `tests/claude-code/test-tdd-pipeline-scripts.sh` — `4f6e098`.
- [x] **Этап 2. Скилл write-tests + pipeline_init** — `skills/write-tests/SKILL.md`,
  `pipeline_init`, шаблон `skills/orchestrate/pipeline.example.yaml`. Сюда же перенесён
  `guard_hook` из этапа 4: pipeline_init копирует его в проект, поэтому он нужен раньше.
  pipeline_init коммитит и `.claude/settings.json`, иначе в worktree воркера не будет хука.
  Плейсхолдер `{root}` в `test_cmd`/`setup_cmd` — главный чекаут, чтобы worktree брали его venv.
  Тесты: 15 на pipeline_init, 20 на guard_hook (в т.ч. под системным Python 3.9).
  — `ba9edf3`; уточнение про фейки внешних сервисов — `4176d9c`.
- [x] **Этап 3. Скрипты verify_red, lock_tests, check_lock, final_verify, unlock_tests** —
  адаптер pytest (JUnit xunit1 + `--continue-on-collection-errors`: иначе одна ошибка импорта
  прячет все остальные результаты), хеши по git-блобам, манифест check_lock читается из тега.
  lock_tests сам гоняет verify_red и не лочит зелёное. Ограничение: unlock_tests защищает от
  воркеров (у них нет shell), но не от основной сессии — та может создать псевдотерминал или
  удалить тег через git; против этого — фиксация sha тега оркестратором (этап 5).
  95 тестов в наборе — `1f56134`.
- [x] **Попутно** — `b4e609b` run-skill-tests.sh с фолбэком timeout → gtimeout → perl для macOS;
  `8ac229e` pipeline_init пишет в `permissions.deny` 9 правил против удаления/переноса тега
  `tests-locked` (дешёвый слой: правило матчит текст команды, `git -C . tag -d` его обходит)
  + тест CRLF-чекаута.
- [x] **Этап 4. Защита тестов** — `worker.py`: `worker-settings.json` выключает все плагины
  user/project/local (встроенные плагины Claude Code остаются — они часть CLI). Живой тест
  `tests/claude-code/test-tdd-guard-live.sh` (в `--integration`) на реальном `claude -p`: воркер
  в worktree не может изменить тест, `pyproject.toml` и создать новый тест; без флага воркера
  та же правка проходит; у воркера нет установленных плагинов и бутстрапа Superpowers;
  `git tag -d tests-locked` отклоняется deny-правилом даже при разрешённом `Bash(git tag *)`.
  — `5dc85dd`.
- [x] **Этап 5. Скилл orchestrate + оркестратор** — `orchestrator.py`, `report.py`, `worker.py`
  (промпты, `claude -p` через stdin, разбор JSON, rate limit), `skills/orchestrate/SKILL.md`.
  Тег `tests-locked` пиннится на старте и сверяется перед каждой волной и каждым мержем
  (сдвиг → `aborted`). Сверх плана: preflight сверяет sha256 PLAN.json с локом — иначе
  расширение `files` в плане после лока молча ослабило бы проверку scope. Ход воркера
  коммитит сам оркестратор (`git add -A`), так check_lock и scope видят всё. Fake-воркер
  `tests/claude-code/tdd-fake-worker.py` по сценарию: 2 волны, stuck → волна 2 не стартует,
  tampered / out_of_scope / regression с откатом / rate limit с паузой и resume / kill и
  повторный запуск / сдвиг тега / ротация сессий / порты и DATABASE_URL. 151 проверка — `9f74e79`.
- [x] **Правка: лимит только по служебным полям** — `api_error_status` 429/529, `error.type`
  (`rate_limit_error`/`overloaded_error`), stderr процесса; текст ответа воркера и вывод тестов не
  смотрятся (фейки в проектах сами пишут «429 rate limit»). Тест: воркер с «429 rate limit» в ответе
  и в выводе тестов не уходит в ожидание; против старого кода тест падает — `1b623d4`.
  **На демо:** зафиксировать реальный формат ошибки лимита `claude -p` и сверить с этими полями.
- [x] **Этап 6. Финал** — раздел Finish в `orchestrate`: final_verify → `hack_scan` → ревьюер на
  сильной модели с `skills/orchestrate/hack-review-prompt.md`. `hack_scan` — детерминированные
  наводки по `git diff tests-locked..main` (литералы из тестов в коде, проверки «под тестом ли
  я», проглоченные исключения, моки); вердикт выносит ревьюер. README: раздел «TDD Pipeline
  (this fork)» — как подключить проект, таблица команд, что и насколько защищено. 161 проверка.
  — `c401104`.
- [x] Тесты скриптов полностью (161 проверка, fake-воркер) + живой тест защиты.
- [x] **Демо 1 (калькулятор)** — прошёл: 3 задачи воркеров в 2 волнах смержены с первой итерации,
  $0.46. Подтверждены поля токенов (`usage.*`, `total_cost_usd`); в реальном JSON есть
  `api_error_status` (на успехе `null`). Найдено и исправлено:
  - `84c5641` воркеры не могли запустить тесты: придумывали команды (`python -m pytest`,
    `.venv/bin/pytest`), а правило ждало точный абсолютный путь. Теперь точная команда тестов
    задачи — в промпте, и разрешена ровно она (+ `2>&1`). Живой тест: своя команда работает,
    чужие тесты и `python3 -c` — запрещены; `--resume` со stdin продолжает сессию.
  - `59d2539` план демо был на 527 из 712 строк кодом (тесты и реализация) — воркеры копировали,
    Opus платил дважды. writing-plans теперь выясняет режим до плана, и для конвейера пишет
    Interfaces / Behavior / Edge cases / таблицу Test cases без кода.
- [x] **Продолжение после unlock → починка теста → relock** — без этого шаг не работал: lock_tests
  отказывал (смерженные задачи зелёные), новый прогон делал всё заново, ветка застрявшей задачи
  с прежним тестом получала бы tampered. Теперь: verify_red ждёт зелёного от задач, смерженных
  по report.json (подделать нельзя в обе стороны); оркестратор оставляет merged у задач с
  неизменёнными хешами тестов; ветка, отставшая от main, получает main мержем. Старый отчёт —
  в `.pipeline/logs/` (иначе main «грязный»). 174 проверки.
- [x] **Демо 2 (RRULE)** — прошло по чек-листу: план без кода, resume, эскалация на Opus, stuck с
  гипотезой `test —`, unlock → починка → relock → продолжение.
- [x] **По итогам демо 2** — `3209f9c`/`47216c5` write-tests сверяет вычисляемые ожидания с
  одноразовым эталоном вне репозитория (удаляется до лока); ревьюер убирает свои скрипты.
  Правки после финала и жизненный цикл тега: задача-исправление (`"fix": true`) в новой последней
  волне; «переоткрытая» задача, если поправлен её тест (verify_red ждёт ≥1 падающий); final_verify
  валится на коммиты в main после лока, кроме записанных мержей, `non_code_files` и
  `approve_commit` (терминал, тег `tests-approved/<sha>`); `close_pipeline` архивирует лок в
  `tests-archive/<plan>` (не `tests-locked/<plan>`: git не даёт иметь и ref, и вложенные в его имя —
  следующий лок стал бы невозможен; проверено). Закрытие — отдельной командой после ревью, а не
  внутри final_verify: иначе правка по итогам ревью уже не прошла бы через конвейер. 203 проверки.- [x] **Самопочинка тестов (по итогам bot_hello)** — дважды задача стояла на ошибке в самом тесте
  (атрибут ORM-объекта читался после `expire_all`), каждый раз ручной `unlock_tests`; из двух ручных
  починок одна оказалась подгонкой (`11a21ed`, откачена). Сделано:
  - `draft_check` (`b3786d8`…`932bb30`): Sonnet пишет черновик каждой задачи по спеке в копии проекта
    без тестов и без `.git`, с deny на чтение главного чекаута; тесты должны пройти на черновике,
    иначе `lock_tests` не лочит; копия удаляется до лока. По решению Владимира выключен по
    умолчанию (`draft_check: false`): включать для тестов с БД, сессиями, общим состоянием или
    когда в test-lessons.md уже много записей; черновик для застрявшей задачи в автопочинке
    делается всегда. `.pipeline/test-lessons.md` с первым
    уроком (expire_all и оговорка про сброс самим кодом), его читает write-tests.
  - автопочинка в оркестраторе (`c7d3858`): stuck + гипотеза `test` → свежий черновик на залоченном
    тесте; проходит → тест не трогается, воркер получает ещё раунд; падает и там → фиксер на Opus
    (`test-fix-prompt.md`), скрипт принимает только правку тестов, красную на заглушке, без
    регрессии чужих тестов (`fix_regression`), без удаления тестов, со строкой спеки для смены
    ожидания; перелок скриптом (`tests-superseded/<sha>`), барьер принимает только его. Лимит
    `max_test_fixes: 2`. Воркеры, эскалация и фиксер не читают `.pipeline/logs` (deny), логи — копией.
    `hack_scan` и ревью — от первого лока, с разделом правок тестов.
  - `lock_fix_tasks` (`b3381ab`): правки после финала без unlock — только добавления, все LIKELY
    находки ревью, до `max_fix_rounds: 2` раундов; SUSPECT/NOTE — человеку.
  - 276 проверок в быстром наборе; фиксер не может править код воркера (deny на Edit + проверка после хода); живой `test-tdd-testfix-live.sh`: deny для черновика, воркера и
    фиксера на реальном `claude -p`; реальный Opus починил механику (захват id до `expire_all`,
    все ожидания сохранены), а в случае `11a21ed` реальный черновик прошёл тест и фиксер не
    вызывался. $0.44 за прогон.
- [x] **Смоук — проверка в боевых условиях (все три режима)** — отдельный скилл `skills/smoke/`
  со своим конфигом `smoke.yaml` и скриптами `smoke_init`, `smoke_lock`, `smoke_preflight`,
  `smoke_run`, `smoke_approve`; конвейер с ним связан только через файлы проекта.
  brainstorming спрашивает раздел спеки «Real-World Check» (интерфейсы, сценарии, что нужно от
  человека; webhook-бот — в polling или через туннель); writing-plans ставит задачу сценариев
  первой и смоук последним шагом в любом режиме. Сценарии без конвейера защищает `.smoke.lock`:
  прогон на изменённых не засчитывается (exit 4) до `smoke_approve` человеком. preflight
  отказывает без `.env.smoke` под gitignore, при пустой переменной, хосте вне `allowed_hosts`,
  совпадении с боевым `.env`, не отвечающем getMe/порте. `ready_check` по строке лога или
  команде; `smoke_retries: 1` — упавшее перезапускается, прошедшее со второго раза помечено
  flaky. Секреты маскируются везде, включая URL-кодированный токен и пароль из URL.
  Падения: SDD — задача сабагенту, executing-plans — агент сам, конвейер —
  `lock_fix_tasks --smoke` с отдельным счётчиком `smoke_rounds`; лимит `max_smoke_rounds`.
  В конвейере сценарии под локом тестов, закрыты воркерам на чтение и не попадают в
  verify_red/final_verify; `close_pipeline` ждёт зелёный засчитанный смоук на текущем main
  (или `--skip-smoke` человеком). Тесты: `test-smoke-scripts.sh` (51 проверка) и 17 в конвейере.
  Реальная проверка на bot_hello — за Владимиром, в свежей сессии.
