# План: автоматизированный конвейер выката Raven на oh-home (release cycle)

## Контекст

Единая копия Raven живёт на oh-home; ноутбук — удалённая машина. Нужен сквозной
цикл: триггер → работа с кодом → Forgejo+версионирование → гейт (doctor/CI) →
автовыкат в live → приёмка.

**Целевой режим — полностью автоматизированный конвейер без человека в цикле.**
Человек подключается только как эскалация: выкат не поднялся здоровым → разбор
ситуации, или нужно менять архитектуру решений. Обычные релизы проходят сами.

## Два слоя знаний

- **Semantica — память решений/происхода**: `record_decision`/`query_decisions`/
  `find_precedents`/`ask_why`, code index по Forgejo (`search_code`). Ведёт аудит
  «кто/почему/что выкатил», каждый шаг конвейера оставляет решение.
- **RAG Raven — память содержания**: `raven.knowledge` (базы знаний), память EverOS
  (`everos cascade backfill`), docs-site search. Обновляется в том же такте, что и
  деплой, иначе retrieval расходится с live.

## Цикл (6 стадий)

| Стадия | Semantica | RAG Raven |
|---|---|---|
| 1. Триггер (авто: merge тега / cron / агент) | эпизод «запрос принят» | агент скоупит задачу через knowledge/memory |
| 2. Работа с кодом | `search_code`/`query_decisions` до grep; `OhSlice` после | knowledge_search + память во время работы |
| 3. Forgejo + версия | re-index code; `record_decision("ship vX")` | `update_document` изменённых доков |
| 4. Гейт (doctor/CI) | вердикт гейта как decision | RAG-freshness: индекс = коммиту |
| 5. Автовыкат | деплой **по тегу**; провал → rollback decision | backfill/re-index после рестарта |
| 6. Автоприёмка | auto `accepted`/`rollback` по гейтам; **эскалация** только при провале | release-нота в базу знаний |

## Решения (зафиксированы в Semantica)

- `oh-home:decision:release-cycle-arch` — 6-стадийный цикл, Semantica=provenance, RAG=content, `evolver/` как шаблон оркестратора.
- `oh-home:decision:release-cycle-git-flow` — ветка → PR → squash-merge (заменяет commit-to-main, обновить скил `git-main-flow`).
- `oh-home:decision:release-cycle-ci` — лёгкий Forgejo self-hosted runner (`make ci` + `raven doctor`), полный `ci.yml` позже.
- `oh-home:decision:release-cycle-ready-gate` — контракт «ready to live»: CI green + doctor чист + health-probe + RAG-freshness.
- `oh-home:decision:release-cycle-full-auto` — **приёмка автоматическая** по гейтам; человек = только эскалация (revises `release-cycle-acceptance`).
- `oh-home:decision:release-cycle-ledger` — Semantica = provenance/аудит; оперативный state (какой тег live) — в git/файлах.

## Этапы

### Этап 1 — versioned deploy-by-tag + авто-выбор тега

- `scripts/ohhome_deploy.py` — замена неверсионированного `raven-selfupdate.sh`:
  `--target` (явный тег/SHA) или **`--latest-tag` (высший стабильный `v*`, без
  prerelease)** → преддеплойный гейт (`raven doctor`) → capture good-SHA →
  `git fetch` → `reset --hard` → editable reinstall → restart → health-probe →
  откат на good-SHA при провале.
- `--reindex` (code index + `everos cascade backfill`) и `--record <slug>`
  (decision через `oh-trace.py`) — ножки RAG и Semantica.
- `--latest-tag` делает возможным **неподконтрольный run** из cron/conveyor:
  никто не выбирает версию руками.
- `tests/test_ohhome_deploy.py` — `classify_ref`, `is_active_line`, `latest_release_tag`.

### Этап 2 — Forgejo runner + gate-контракт

- Self-hosted Forgejo Actions runner на oh-home; workflow `forgejo-ci.yml`
  (`make ci` + `raven doctor`), статус читается гейтом перед деплоем.
- Деплой-скрипт ждёт зелёного CI по Forgejo API (для `--latest-tag` автоматически).

### Этап 3 — полностью автономный конвейер

- Склеить в один автоматический триггер: merge тега/PR → CI → `ohhome_deploy.py
  --latest-tag --reindex --record` → auto-accept/rollback → эскалация (алерт) только
  при провале.
- Web UI dist: деплой собирает/копирует `ui-web/dist` (гитигнор-артефакт), чтобы live
  не отставал.
- Обновить скилы `oh-home-vps` и `git-main-flow` под PR-поток + новый путь выката.

## Верификация end-to-end

- Тег `v0.3.x` проходит гейт и поднимается на oh-home без участия человека; при
  битом health — автооткат + алерт (эскалация), а не остановка конвейера.
- `search_code`/`knowledge_search` после деплоя отдают новый, а не старый коммит.
- `query_decisions` показывает цепочку request → ship → accepted/rollback.

## Риски

- Деплой пишет в работающий телеграм-шлюз: probe-окно должно покрывать «долгий cold start».
- Полная автономия без прогрева на реальных кейсах = риск «тихой» деградации; держать
  `--dry-run` и журнал решений как наблюдаемость.
- `ui-web/dist` — артефакт вне git; до этапа 3 остаётся ручной/отдельной копией.
- Forgejo runner на oh-home делит ресурсы с gateway; держать его лёгким (этап 2).

## Откат

Всё обратимо: новый скрипт не трогает `raven-selfupdate.sh` на диске до замены;
runner/workflow — отключаемые; решения в Semantica — только provenance.