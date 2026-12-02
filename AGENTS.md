# AGENTS.md

## Сведения о проекте

- **Назначение и пользователи:** Неофициальный user-local установщик и автообновлятор **Antigravity 2.0** (`app`, алиас `agent`) и **Antigravity IDE** (`ide`) для пользователей Fedora (Workstation и Atomic — Silverblue/Kinoite), устанавливающий приложения и лаунчеры в `~/.local` без `sudo`, RPM и `rpm-ostree`.
- **Быстрый узкий сигнал:**
  - один тестовый модуль: `python3 -m unittest discover -s tests -p test_core_updater.py -v` (подходит для любого из 5 файлов: `test_core_updater.py`, `test_day2_ux.py`, `test_shims_and_transition.py`, `test_uninstall_and_migrations.py`, `test_workflows_and_smoke_test.py`; запуск через `tests.<module>` без `-s tests` или `PYTHONPATH=tests` падает на кросс-импорте `test_core_updater`);
  - линтеры и проверка shell-скриптов: `make lint` (`ruff check .`, `shellcheck -S warning install.sh uninstall.sh`, `bash -n install.sh uninstall.sh`);
  - проверка синтаксиса скриптов без `.py`: `python3 -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py`.
- **Полные обязательные проверки:** `python3 -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py && make check` (эквивалент джобов `test` и `lint` в `.github/workflows/ci.yml` и пререлизного гейта в `.github/workflows/release.yml`; 97 офлайн-тестов).
- **Продуктовые инварианты и ограничения:**
  - `antigravity-update` — однофайловый Python 3.10+ CLI строго на стандартной библиотеке (зависимости из `requirements-dev.txt` — только для dev/CI); shell-обёртки (`install.sh`, `uninstall.sh`) используют только `bash`, `curl`, `sha256sum`.
  - Обычная установка и обновление никогда не требуют `root`/`sudo` и не используют `rpm-ostree`. `sudo` допустим только для опциональной миграции/очистки устаревших установок в `/opt`, с предварительным показом точных команд и никогда в non-TTY (даже с `--yes`).
  - Целостность и безопасность обновлений: только HTTPS (блокируется downgrade HTTPS→HTTP), распаковка в staging-каталог внутри каталога варианта (не `/tmp`), атомарная замена симлинков (`current` и лаунчеров), проверка `SHA256SUMS` для CLI и SHA-256 / `Content-Length` для апстрим-архивов; автообновление строго opt-in (`auto_update: false` по умолчанию).
  - Совместимость: `agent` остаётся алиасом `app`; при наличии Antigravity 1.x (`/usr/share/antigravity`) его `.desktop`-файл сохраняется с суффиксом `-legacy`; удалённые RPM-артефакты (`build.sh`, `build-ide.sh`, `*.spec`, `check-updates.yml`, `update-checker.py` и др.) возвращать нельзя (проверяется тестами).
- **Неочевидные соглашения и ловушки:**
  - Все `unittest`-тесты строго офлайн (сеть мокается, рабочая копия не модифицируется — `test_read_only_workspace_guarantee` сверяет `git status` до и после).
  - `tests/test_workflows_and_smoke_test.py` жёстко проверяет структуру `.github/workflows/{ci,release,upstream-smoke-test}.yml`, исполняемый бит `.github/scripts/upstream-smoke-test.py` и шаблон проверки `SHA256SUMS` в `install.sh`.
  - Релизы привязаны к тегам: тег `vX.Y.Z` обязан совпадать с константой `VERSION` в `antigravity-update`; опубликованные теги и ассеты неизменяемы.
  - Коммиты — в формате Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `ci:`, `refactor:`, `chore:`); в `main` включён только squash-merge.
  - Ресурсные цели: минимум `500 MiB` свободного места перед загрузкой апстрим-архива (`MIN_FREE_BYTES`); таймауты CI-джобов — `10` мин (`ci.yml`, `release.yml`) и `15` мин (`codeql.yml`, `upstream-smoke-test.yml`).
- **Место плана:** `docs/plan.md` (пока не создан; заводить при появлении плановых задач).
- **CI (обнаружено, 2026-12-02):** `hosted` (`ubuntu-latest` в `ci.yml`, `codeql.yml`, `release.yml`, `upstream-smoke-test.yml`; self-hosted раннеров репозитория нет, репозиторий вне организации).
- **Оркестрация (обнаружено, 2026-12-02):** встроенные подагенты — `agy` (`self`, `research`, `image-generator`, `/browser`, `run_workflow`; только у пользователя включён встроенный плагин `swarm` и установлены 11 пользовательских навыков + `playwright-cli`, другим участникам недоступно) и `opencode` (`primary`: `build`, `plan`; `subagent`: `explore`, `general`; только у пользователя заданы `experimental.subagent_depth=2`, 11 пользовательских навыков, плагин `opencode-mobile-notifications` и MCP `context7`/`gh_grep`/`browse`, другим участникам недоступно); кастомных ролей подагентов в проекте и у пользователя нет.
- **Доступ (обнаружено, 2026-12-02):** полный неинтерактивный в пользовательской области — `agy` (`toolPermission=always-proceed`, `agentMode=accept-edits`, `artifactReviewPolicy=always-proceed`, `allowNonWorkspaceAccess=true`, `permissions.allow=*` по всем 6 действиям) и `opencode` (`permissions` `allow` на `*`, `cli.json` `session.permissions=autoaccept`, обёртка `opencode-full` с `--auto`; `exa_agent_run` намеренно `deny`); секреты: чтение не ограничено, пользовательская область (`agy` проверено на фиктивном `.env`, `opencode` подтверждено правилами `read *.env`/`*.env.*=allow` в `opencode debug agents`); в проекте настроек прав нет.
- **Решения и исключения владельца:** специальных исключений для репозитория не зафиксировано.
