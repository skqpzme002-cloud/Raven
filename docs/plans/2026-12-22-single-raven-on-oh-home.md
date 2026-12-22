# План: единая копия Raven на oh-home + ноутбук как удалённая машина (CLI + окно)

## Контекст

Две копии Raven → одна на oh-home. Ноутбук управляется через существующий реверс-туннель
(`10.9.0.1:2222`, VPS). Windows-Craft вызывается как CLI (не MCP). `Raven.exe` — окно в
веб-UI oh-home. Синк памяти отключается.

## Финальная архитектура (решение пользователя)

- **Один Raven** на oh-home (`raven gateway`, telegram + веб-UI на `127.0.0.1:18792`).
- **Управление ноутбуком** = `exec(machine="laptop")` через реверс-туннель (node НЕ нужен).
- **Windows-Craft** = CLI (`designcraft-cli.exe` и др.) через тот же `exec(machine="laptop")`.
- **`Raven.exe`** = тонкое окно: local-forward к `127.0.0.1:18792` oh-home + persistent-URL.
- **Синк памяти** выключен (одна память — на oh-home).

## Ключевые факты (проверены по коду)

- `exec(machine=...)` → `machine_exec.py` → `_runner_for_connection` → SSH по registry (не node).
- `Raven.exe` → `raven_desktop.py` (pywebview): локальный `raven web --print-url` + окно.
- Persistent-вход: env `RAVEN_SERVE_TOKEN` + `raven web --print-persistent-url`.
- `raven gateway` уже слушает веб-UI на `127.0.0.1:18792`.

## Шаги

### 1. Persistent-вход на oh-home
- Сгенерировать `RAVEN_SERVE_TOKEN` (секрет, не выводить в чат), drop-in
  `/etc/systemd/system/raven.service.d/env.conf` (0600), `daemon-reload` + `restart`.
- Проверить `--print-persistent-url` → `http://127.0.0.1:18792/auth#web.v1.<hash>`.

### 2. Web-UI oh-home на ноутбуке
- Скрипт `C:\Users\Admin\.raven\raven-ui-forward.sh`:
  `ssh -N -L 127.0.0.1:18792:10.9.0.2:18792 srv536@oh-tunnel-vps` (loopback, авто-реконнект).
- Task Scheduler `RavenUIForward` (AtLogOn, RestartCount 999/1min).
- Проверка `http://127.0.0.1:18792/health`.

### 3. Переписать `raven_desktop.py` → окно в oh-home
- Убрать локальный `find_cli`/`auth_url`; URL = persistent-URL oh-home (через SSH или фикс.).
- `owned=False` (gateway живёт на oh-home, `--stop` не звать).
- Открыть URL в WebView2. Пересобрать `Raven.exe` (PyInstaller) или запускать `.py`.

### 4. Проверить управление ноутбуком
- Из oh-home: `exec(machine="laptop")` выполняет команду на ноуте (уже есть registry-запись).
- Windows-Craft CLI через `exec(machine="laptop")` (проба `designcraft-cli --version`).

### 5. Отключить локальный gateway + синк памяти
- Остановить локальный `raven web`; desktop-запуск переведён на окно (шаг 3).
- Отключить `RavenMemorySync` (ноут) и `raven-memory-sync.timer` (oh-home).

### 6. Документация
- Скил `oh-home-vps`, память Kimi `AGENTS.md`, RAG Raven (эпизод + факты).

## Верификация (end-to-end)
- `Raven.exe` открывает UI oh-home (не локальный gateway).
- `exec(machine="laptop")` читает/пишет/выполняет на ноуте; Craft-CLI отвечает.
- Синк выключен, память одна (oh-home).

## Риски
- Persistent-токен = постоянный пароль; хранить приватно (0600), не светить.
- WebSocket через local-forward — TCP, проходит; нужен стабильный forward (Task Scheduler).
- Windows-Craft через CLI — структурированные MCP-инструменты теряются (принято пользователем).

## Откат
- Всё обратимо: drop-in systemd, desktop-скрипт, таймеры синка. Локальный gateway
  поднимается заново (`raven web`). Ничего не удаляется без явной команды.
