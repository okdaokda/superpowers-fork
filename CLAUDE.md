# superpowers-fork

Форк Superpowers 6.2.0 Владимира: переделка скиллов под Opus 5 (`docs/fork/opus5-rework.md`)
и TDD-конвейер — скиллы `write-tests` и `orchestrate`, скрипты в `skills/orchestrate/scripts/`.
История конвейера, решения и прогресс: `docs/fork/tdd-pipeline-plan.md`.

## Эта папка — живой плагин

Claude Code грузит `superpowers@superpowers-fork` прямо из этой папки, для всех сессий
Владимира. Сессии видят то, что лежит в рабочем дереве сейчас, — включая незакоммиченные
правки и переключённую ветку. Поэтому здесь всегда `main` и чистое дерево, а в `main` — только
проверенное. Доработки — в отдельном worktree на своей ветке (`.worktrees/<ветка>`), мерж в
`main` после зелёных тестов. Worktree внутри `.worktrees/` дублей скиллов не даёт (проверено:
16 скиллов и в обычной сессии, и в сессии, открытой в этой папке).

Сессия на dev-версии — установленный плагин подменяется ею только на эту сессию, без дублей:

```bash
claude --plugin-dir ~/Dev/superpowers-fork/.worktrees/<ветка>
```

## Тесты

```bash
bash tests/claude-code/run-skill-tests.sh                 # быстрый набор, без LLM (в т.ч. конвейер)
bash tests/claude-code/run-skill-tests.sh --integration   # + живые прогоны claude -p — тратят подписку
bash tests/claude-code/test-tdd-pipeline-scripts.sh       # только конвейер, напрямую
bash scripts/lint-shell.sh --strict <файлы>               # shellcheck для bash-обёрток
```

## Remotes

`origin` — приватный github.com/okdaokda/superpowers-fork. `upstream` — obra/superpowers,
в него не пушить (push-URL отключён намеренно). При `merge upstream/main` конфликт в
`CLAUDE.md` (и `AGENTS.md` — это ссылка на него) решать в пользу нашей версии.
