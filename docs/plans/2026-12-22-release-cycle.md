# План: завершение конвейера выката Raven (release pipeline)

> Статус: фундамент (равнозначен долговременной памяти). Без временных решений: каждый
> компонент доводится до рабочего, версионированного, проверяемого состояния.

## Цель и принципы

Полностью автоматический конвейер `триггер → код → Forgejo/версия → гейт → деплой →
авто-приёмка`, человек = только эскалация. Два слоя знаний (Semantica = provenance,
RAG Raven = content) обязательны в каждом прогоне. Код выката идёт **по тегу**.

## Контур agent↔agent (параллельность, без человека)

Требование (пользователь 2026-12-22): разработка ведётся **несколькими агентами
параллельно**, контур — `agent ↔ agent ↔ agent ↔ …` без человека; человек только как
эскалация. Проверено 5 агентов одновременно, потолок не лимит.

Следствия:

- **Рабочие ≠ releaser.** N «рабочих» агентов режут ветки от `main` и ведут код независимо;
  версию и тег поднимает **один сериализованный releaser** (шаг оркестратора) — параллель
  не коллизит по bump/тегу. Правило §8 (bump в своём коммите) остаётся, но bump делает
  releaser, а не каждый агент.
- **Автономный merge.** PR ревьюится и мёржится без человека: CI green → squash-merge (опц.
  агент-ревью как вторая подпись). Обязательного human-reviewer нет.
- **Merge-очередь.** Параллельные PR сериализуются на `main` (rebase-перед-мержем);
  конфликт ветки → авто-rebase, при нерешаемом — сигнал агенту-владельцу, не человеку.
- **Координация через Semantica.** Общая память/прецеденты между агентами — решения и слайсы
  в `oh-home:`; оперативное состояние — в файле леджера.

## Целевая архитектура (итог)

```
триггер (webhook тега / merge PR / timer)
   └─ CI-гейт (Forgejo Actions на oh-home, Linux-гейты + raven doctor)
        └─ деплой по тегу: gate → reset → reinstall → restart → усиленный probe
             ├─ fail → автооткат → Semantica rollback → telegram-нотификация (эскалация)
             └─ ok   → reindex (code + memory) → подтверждение UI → Semantica accept
```

Компоненты:

1. **Канонический репозиторий** — home Forgejo `skqpzme002-cloud/raven` (single source of truth; с него же деплой).
2. **Git-поток** — ветка → PR → squash-merge; PR и merge через MCP `forgejo-h`.
3. **CI-гейт** — self-hosted Forgejo runner на oh-home; Linux-гейты блокируют деплой Linux-гейтвея; Windows-гейты — GitHub-зеркало (покрытие, не блок).
4. **Release-артефакты** — wheel + плагины + constraints + plugin-list + `ui-web/dist` как asset Forgejo release (кончает ручной `scp`).
5. **Деплой** — `scripts/ohhome_deploy.py` расширяется: `--require-ci`, авто `--reindex`/`--record`, web-ui из release-ассета, усиленный probe.
6. **Оркестратор** — `raven-release.service/timer` (и опц. webhook) на oh-home; идемпотентность через леджер + no-op guard.
7. **Леджер** — оперативное состояние (какой тег live) в версионированном файле; Semantica — только provenance.

## Фазы (порядок = зависимости)

### Фаза 0 — Инвентаризация machine-фактов
Подтвердить на oh-home (неразрушающе), до прошивки:
- путь/инвокацию code-index (`/opt/oh-home/runtime/canvas-git-code-index.py --seed --repo …`);
- CLI памяти (`everos cascade backfill`) и его имя/путь;
- наличие/работоспособность `oh-trace.py` (или эквивалент записи decision);
- node/npm (для сборки page), `forgejo-runner`/`act_runner` состояние.
**Готовность:** в `ohhome_deploy.py` нет ни одного недоподтверждённого пути.

### Фаза 1 — Канонический home Forgejo + git-доступ
- Task Scheduler `ForgejoGitForward`: `127.0.0.1:3200 → oh-home:127.0.0.1:3200` (как остальные forward'ы).
- На ноуте `git remote add forgejo http://127.0.0.1:3200/skqpzme002-cloud/raven.git`.
- PR-поток целиком: push `forgejo` → PR/создание ветки через `forgejo-h` → squash-merge.
- `git-main-flow` скил без оговорки «remote не провеён»; решить судьбу `origin` (оставить как upstream-зеркало).
**Готовность:** ветка → PR → merge проходит целиком через home Forgejo.

### Фаза 2 — CI-гейт (runner + workflow + --require-ci)
- Self-hosted runner на oh-home (systemd `forgejo-runner.service`), зарегистрирован в `skqpzme002-cloud/raven`.
- `.forgejo/workflows/ci.yml`: порт Linux-гейтов из `ci.yml` (pre-commit diff, lint-python/imports/deps/types, unit-шарды + coverage-ratchet, page, ui-rpc, tui, bridge, core-wheel, installer-Linux) + job `raven doctor`.
- Windows-гейты остаются на GitHub-зеркале (push в `origin` зеркалит), статус не блокирует Linux-деплой.
- Деплой получает `--require-ci [ref]`: запрос статуса CI по Forgejo API для коммита/тега, отказ на не-зелёном.
**Готовность:** мержить/деплоить нельзя при красном CI; прогон гейтов реальный, не «облегчённый».

### Фаза 3 — Release-артефакты + web UI dist
- `.forgejo/workflows/release.yml`: на теге собрать wheel + 4 плагина + constraints + plugin-list + **`ui-web/dist` (тарбол)** → Forgejo release (guard: тег == версия pyproject).
- Деплой при `--target <tag>` скачивает asset `ui-web-dist.tar.gz` release и распаковывает в `ui-web/dist` перед рестартом.
**Готовность:** смена `ui-web/src`/`i18n/messages.json` доезжает до live автоматически, ручного `scp` больше нет.

### Фаза 4 — RAG-свежесть как шаг деплоя
- `--reindex`: re-seed code index (Semantica `search_code` отдаёт новый коммит) + `everos cascade backfill`.
- Контракт: reindex выполняется после успешного деплоя; его провал не откатывает код, но фиксируется и алертится.
**Готовность:** `search_code`/`knowledge_search` после выката отдают актуальный коммит (проверка одним запросом).

### Фаза 5 — Provenance + леджер
- Автоматический recorder на машине (Semantica HTTP MCP или `oh-trace.py`): за деплой пишутся `slice` + `decision(accepted|rolled_back)`.
- Оперативный леджер `~/.raven/release-state.json` (live tag, last SHA, last result) — версионируется/атомарно пишется; Semantica = provenance (по решению `release-cycle-ledger`).
**Готовность:** `query_decisions` читает chain `request → ship → accept/rollback` без ручного MCP с ноута.

### Фаза 6 — Автономный оркестратор + эскалация
- `raven-release.service/timer` на oh-home: `ohhome_deploy.py --latest-tag --require-ci --reindex --record <slug>`; идемпотентно через леджер + no-op guard. Опц. Forgejo webhook на тег для мгновенного старта.
- Эскалация: провал → автооткат → `decision(rollback)` → telegram-нотификация владельцу.
**Готовность:** выкат нового тега проходит от тега до принятия без участия человека; человек получает сигнал только при провале/откате.

### Фаза 7 — Health-контракт + тестируемость
- Усилить probe: `is-active` + `NRestarts==0` + `Channels enabled: telegram` (+ `/health` 200, если endpoint есть) вместо одиночного `is-active`.
- Юнит-тесты новой чистой логики (парс CI-статуса, чтение/запись леджера, вердикт probe, semver — уже есть); `--check`/`--self-test` для связки.
**Готовность:** «ready to live» — исполняемый, проверяемый список, а не конвенция.

### Фаза 8 — Lockstep операционки
После каждой фазы — адаптация `raven-release-cycle`, `oh-home-vps`, `git-main-flow`, `~/.kimi-code/AGENTS.md` (правило `adapt-kimi-ops-after-infra`). Обновлять в том же PR, что и код.

## Ключевые решения (рекомендации)

| Развилка | Рекомендация | Почему |
|---|---|---|
| Доступ ноута к home Forgejo | SSH local-forward `:3200` + remote `forgejo` | единый паттерн c остальными forward'ами; PR-поток без SSH-хопов в git |
| CI-граница | Linux-гейты на oh-home **блокируют**; Windows — GitHub-зеркало, не блок | деплоится Linux-гейтвей; честно про то, что ставится |
| web UI dist | release-asset, деплой распаковывает | убирает ручной артефакт навсегда |
| Леджер | файл (git/версионированный) + Semantica=provenance | Semantica без node-delete/транзакций (см. `release-cycle-ledger`) |
| Эскалация | telegram-канал гейтвея | единственный уже работающий канал на oh-home |

## Риски

- Деплой пишет в работающий телеграм-гейтвей: усиленный probe + автооткат — защита; окно рестарта — как сейчас.
- Self-hosted runner делит CPU/RAM с гейтвеем: лимитировать runner (resources cgroup/systemd), не гонять на нём Windows-джобы.
- `ui-web/dist` как asset: тег без release (например, старый тег) → деплой должен отказываться явно, а не молча грузить пустую страницу.

## Что уже есть (не переделывать)

`scripts/ohhome_deploy.py` (deploy-by-tag/`--latest-tag`, gate `raven doctor`, no-op guard, откат), его юнит-тесты, скилы `raven-release-cycle`/`oh-home-vps`/`git-main-flow`, решения `release-cycle-*`, пилот `v0.3.2` на live.