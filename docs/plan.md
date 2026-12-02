# План проекта

Трекер: https://github.com/snaplyze/antigravity-fedora/issues; сверено 2026-12-02T13:54:01Z

## Этапы и сводка

- **Порядок этапов (вех трекера):**
  1. **`Аудит 2026-12-02`** ([#1](https://github.com/snaplyze/antigravity-fedora/milestone/1)) — единственный активный этап. Исходный коммит аудита: `f2acdc78fa789b46ca917b5d13c03579d194511b` (`PUBLIC`, `hasIssuesEnabled: true`, `squashMergeAllowed: true`, `branch protection` и `rulesets` отсутствуют). Проверены все 7 областей: архитектура (`antigravity-update` 2456 строк, шимы, smoke-test, AST-анализ), безопасность, данные, производительность, тесты (5 модулей, 97 тестов, `trace`), сборка/доставка (`Makefile`, конфиги, 4 workflow, `dependabot.yml`, `CODEOWNERS`, релиз `v0.1.0`, GitHub API) и документация (11 документов/шаблонов: `D-01`–`D-07` исправлены в `8c69a9c`, оставшиеся расхождения входят в `AUD-01`, `AUD-06`, `AUD-07`, `AUD-14`). Открытых задач: `20` (`AUD-01`–`AUD-20`).
- **Назначение и ключевые сценарии:** Неофициальный user-local установщик/обновлятор Antigravity 2.0 (`app`, алиас `agent`) и Antigravity IDE (`ide`) в `~/.local` для Fedora Workstation и Atomic (`install.sh` / `antigravity-update install`, `update`, `background-check` + `notify-wait` с opt-in `auto_update`, `check`, `status`, `self-update`, `timer`, `config`, легаси-миграция `/opt`/RPM/`-legacy`, `uninstall.sh` / `uninstall`, `.github/scripts/upstream-smoke-test.py`).
- **Ограничение раскрытия (правило 14):** В соответствии с правилом 14 (публичный репозиторий и трекер) 3 подтверждённые неустранённые уязвимости уровня `P1` не включены в публичный план и трекер; их полные доказательства, решения и критерии приёмки переданы владельцу напрямую в итоге аудита.
- **Порядок выполнения внутри этапа (волны по зависимостям и приоритету — порядок, не новые обязательства):**
  - **Волна 1 (готовы к запуску):** `P1`: `AUD-01`, `AUD-02`, `AUD-04`, `AUD-07`; `P2` (критический путь к `AUD-06` и тестам/CI): `AUD-11`; независимые `P2`/`P3`: `AUD-10`, `AUD-17`, `AUD-18`.
  - **Волна 2 (после волны 1):** `P1`: `AUD-03` (← `AUD-02`), `AUD-05` (← `AUD-02`), `AUD-06` (← `AUD-11`); `P2`: `AUD-08` (← `AUD-04`), `AUD-12` (← `AUD-11`), `AUD-13` (← `AUD-11`), `AUD-15` (← `AUD-02`), `AUD-16` (← `AUD-11`); `P3`: `AUD-19` (← `AUD-01`, `AUD-04`).
  - **Волна 3 (после волны 2):** `P2`: `AUD-09` (← `AUD-02`, `AUD-03`), `AUD-14` (← `AUD-06`, `AUD-11`), `AUD-20` (← `AUD-06`, `AUD-11`).
- **Базовые замеры (снимок `git archive f2acdc7` + локальный GitHub API / read-only апстрим; единый источник для задач):**
  - `python3 -B -m unittest discover -s tests` (97 тестов): медиана `843.6 мс` (`test_shims_and_transition.py` `489.1 мс` / `50.0%`; `cli.build_parser()` ×66 = `148.3 мс`); в `git archive` без `.git` падает только `test_read_only_workspace_guarantee` (exit `128`).
  - Линтеры: `ruff check --no-cache .` `9.4 мс` (пропускает `antigravity-update`), `ruff check --no-cache antigravity-update` `10.8 мс` (`0` ошибок), `shellcheck -S warning install.sh uninstall.sh` `69.1 мс`.
  - CLI/ОС: `./antigravity-update --version` `85.2 мс`, Max RSS `28.6 MiB`; `rpm -q` `33.7 мс/вызов`; `ssl.create_default_context()` `0.42 мс/вызов` (×154 в тестах).
  - Микробенчмарки в снимке: `/proc` (`2× iterdir` vs `1× os.scandir`) `200 PID` `3.11 → 0.40 мс` (`7.77×`), `2000 PID` `29.83 → 3.88 мс` (`7.69×`); `tar -xzf` vs `tarfile` `filter="data"` `10 MiB` `13.61 vs 9.24 мс`, `40 MiB` `36.84 vs 29.08 мс`; `dl_write` (`50 MiB`): чанк `64→512 KiB` `52.84 → 51.40 мс` (`<3%`), пропуск неиспользуемого `sha256` `52.84 → 25.94 мс` (`10 MiB`: `10.46 → 5.16 мс`).
  - CI/релиз/апстрим: CodeQL (run `46870274608`) анализирует `antigravity-update` (`1113 мс`); релиз `v0.1.0` (`Latest`) совпадает по SHA-256 с тегом `v0.1.0`; живой апстрим: `HUB_RELEASES` (`57` записей, `0` дублей, `Content-Length: 214070235`, `x-goog-hash: crc32c=...`), `IDE_RELEASES` (`11` записей, `0` дублей), `IDE_UPDATE_API_TMPL` (`productVersion: "1.107.0"` — версия VS Code, версия IDE в пути `url`).

## Реестр задач

| ID | Приор. | Волна | Тип | Зависимости | Оценка | Трекер | Статус | Суть |
|---|---|---|---|---|---|---|---|---|
| [`AUD-01`](#aud-01) | P1 | 1 | Сборка / Доки | — | S | [#4](https://github.com/snaplyze/antigravity-fedora/issues/4) | DONE | Включить `antigravity-update` в `ruff`, `py_compile` в `Makefile`, `shellcheck -S info`, синхронизация док |
| [`AUD-02`](#aud-02) | P1 | 1 | Данные / Архитектура | — | S | [#5](https://github.com/snaplyze/antigravity-fedora/issues/5) | DONE | Гонка `FileLock` при `_cleanup_state_dir`, `FileLock` в `timer`/`config`/установке таймера |
| [`AUD-04`](#aud-04) | P1 | 1 | Данные / Архитектура | — | M | [#7](https://github.com/snaplyze/antigravity-fedora/issues/7) | DONE | Сверка версий IDE в пути `url`, без `execution_id` для IDE, `version_key`, контракт `update --mode` |
| [`AUD-07`](#aud-07) | P1 | 1 | Безопасность / Доставка | — | M | [#10](https://github.com/snaplyze/antigravity-fedora/issues/10) | DONE | HTTPS-only, 1 тег + 1 `curl` в `install.sh`/`uninstall.sh`, `mktemp`, `BASE_URL` и `--help` |
| [`AUD-11`](#aud-11) | P2 | 1 | Тесты / Сборка | — | M | [#14](https://github.com/snaplyze/antigravity-fedora/issues/14) | DONE | Семантика workflow, запрет тихого skip `PyYAML`, `tests/support.py`, изоляция среды и `git archive` |
| [`AUD-03`](#aud-03) | P1 | 2 | Данные / Безопасность | `AUD-02` | M | [#6](https://github.com/snaplyze/antigravity-fedora/issues/6) | DONE | Полный откат свопа/интеграции, `BaseException`, `O_EXCL`+`fchmod`+`fsync`, `SIGTERM`/`SIGHUP`, `stage-*` |
| [`AUD-05`](#aud-05) | P1 | 2 | Данные / Архитектура | `AUD-02` | M | [#8](https://github.com/snaplyze/antigravity-fedora/issues/8) | DONE | `--self` при втором варианте, teardown до `sudo`, реальный предикат установки, `--purge`, Atomic RPM |
| [`AUD-06`](#aud-06) | P1 | 2 | Безопасность / Доставка | `AUD-11` | M | [#9](https://github.com/snaplyze/antigravity-fedora/issues/9) | DONE | SHA-пины Actions, `--require-hashes`, draft-first `release.yml`, `install.sh` из релиза, Rulesets владельца |
| [`AUD-08`](#aud-08) | P2 | 2 | Данные / Произв. | `AUD-04` | M | [#11](https://github.com/snaplyze/antigravity-fedora/issues/11) | DONE | Перечтение `installed` под `FileLock`, прокидка `ReleaseInfo`, ленивый `IDE_UPDATE_API_TMPL`, 2 потока, кеш `SSLContext` |
| [`AUD-10`](#aud-10) | P2 | 1 | Безопасность / Данные | — | S | [#13](https://github.com/snaplyze/antigravity-fedora/issues/13) | DONE | Лимиты чтения/скачивания HTTP, остановка сверх `Content-Length`, ASCII-версии с лимитом, обёртка I/O |
| [`AUD-12`](#aud-12) | P2 | 2 | Тесты | `AUD-11` | M | [#15](https://github.com/snaplyze/antigravity-fedora/issues/15) | DONE | Покрытие отката, `.tmp`, ошибок ASAR/`code.png`, `main(["self-update"])`, `Paths.from_env`, шимов, Day-2 |
| [`AUD-13`](#aud-13) | P2 | 2 | Runtime-проверки / Произв. | `AUD-11` | M | [#16](https://github.com/snaplyze/antigravity-fedora/issues/16) | DONE | HTTPS-редиректы и бинарник в `upstream-smoke-test.py`, `-2` `/releases`, 2 потока `app`+`ide` |
| [`AUD-15`](#aud-15) | P2 | 2 | Производительность | `AUD-02` | M | [#18](https://github.com/snaplyze/antigravity-fedora/issues/18) | DONE | Батчинг кешей/`.rpm`, идемпотентный `install_timer`, `sh`-обёртка `notify-wait` |
| [`AUD-16`](#aud-16) | P2 | 2 | Тесты / Произв. | `AUD-11` | M | [#19](https://github.com/snaplyze/antigravity-fedora/issues/19) | DONE | `sh`-стабы шимов, кеш парсера/тарболов в `tests/support.py`, консолидация 35 моков, без `argparse._*` |
| [`AUD-17`](#aud-17) | P3 | 1 | Безопасность / Данные | — | S | [#20](https://github.com/snaplyze/antigravity-fedora/issues/20) | DONE | `--` в локальных вызовах, `--timeout > 0`, экранирование `Exec=`, валидация `REPO`, строгий `save_config` |
| [`AUD-18`](#aud-18) | P3 | 1 | Производительность | — | S | [#21](https://github.com/snaplyze/antigravity-fedora/issues/21) | DONE | Однопроходный `os.scandir` по `/proc`, пропуск лишнего `sha256`, BFS в ASAR, ранний `unlink` архива |
| [`AUD-19`](#aud-19) | P3 | 2 | Архитектура / Сборка | `AUD-01`, `AUD-04` | S | [#22](https://github.com/snaplyze/antigravity-fedora/issues/22) | DONE | Удаление мёртвого кода и дублей проверок, `_temp_sibling_path`/`_maybe_lock`, `ruff` `B,UP,SIM`, `diff=python` |
| [`AUD-09`](#aud-09) | P2 | 3 | Данные / Архитектура | `AUD-02`, `AUD-03` | S | [#12](https://github.com/snaplyze/antigravity-fedora/issues/12) | DONE | Pre-swap процесс-TOCTOU в non-TTY/TTY, защита запущенных версий при pruning, статус отмены для таймера |
| [`AUD-14`](#aud-14) | P2 | 3 | CI / Доставка / Произв. | `AUD-06`, `AUD-11` | S | [#17](https://github.com/snaplyze/antigravity-fedora/issues/17) | DONE | `cache: 'pip'`, разделение `test`/`lint` зависимостей, `cancel-in-progress` для PR, `dependabot.yml` и тесты |
| [`AUD-20`](#aud-20) | P2 | 3 | CI | `AUD-06`, `AUD-11` | S | [#25](https://github.com/snaplyze/antigravity-fedora/issues/25) | DONE | `upstream-smoke-test.yml`: `setup-python`, раздельный `concurrency`, `$GITHUB_STEP_SUMMARY`, alert-issue `schedule` |

---

## Ближайшие задачи (P1 и критический путь — детально)

#### AUD-01
Трекер: [#4](https://github.com/snaplyze/antigravity-fedora/issues/4) | Приоритет: P1 | Тип: сборка / документация | Зависимости: нет | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** `ruff check .` инспектирует `antigravity-update`, `make check` полностью воспроизводит шаги CI (`py_compile` + `ruff` + усиленный `shellcheck` + `bash -n` + `unittest`), а `CONTRIBUTING.md`, `docs/RELEASING.md` и `AGENTS.md` (неточности в `AGENTS.md:8-12`) согласованы с `Makefile` и workflow.
- **Границы:** Менять только `pyproject.toml`, `Makefile`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `CONTRIBUTING.md`, `docs/RELEASING.md`, `AGENTS.md` и `tests/test_workflows_and_smoke_test.py`. Поведение CLI/шимов не менять.
- **Доказательство (`f2acdc7`):**
  - `pyproject.toml:1-8` не содержит `extend-include = ["antigravity-update"]`; `ruff check --show-files .` возвращает только 7 `.py`/`pyproject.toml` файлов без `antigravity-update` (`ruff check antigravity-update` — `10.8 мс`, 0 ошибок).
  - `Makefile:5-11` не вызывает `python3 -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py`, хотя это обязательный шаг в `.github/workflows/ci.yml:39` и `.github/workflows/release.yml:59` (расхождение также в `CONTRIBUTING.md:36-39`, `docs/RELEASING.md:26,44`, `.github/PULL_REQUEST_TEMPLATE.md:22,28`, `AGENTS.md:8-10`).
  - `Makefile:7`, `ci.yml:67`, `release.yml:62` используют `shellcheck -S warning`, пропускающий `SC2086` (локально на `rm -rf $foo` → exit `0`), хотя `install.sh` и `uninstall.sh` уже проходят `shellcheck -S info`/`-S style` с `0` замечаний.
  - `AGENTS.md:8,9,12`: строка 9 называет `.github/scripts/upstream-smoke-test.py` «скриптом без `.py`», а строка 12 опускает явную проверку `python3` в `install.sh:49`/`uninstall.sh:38` и внешний `tar` в `antigravity-update:539`.
- **Решение:**
  1. Добавить `extend-include = ["antigravity-update"]` в `[tool.ruff]` (`pyproject.toml`).
  2. Добавить `$(PYTHON) -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py` (`PYTHON ?= python3`) в `Makefile`, поднять `shellcheck` с `-S warning` до `-S info` (или `-S style`) в `Makefile`, `ci.yml`, `release.yml`, `CONTRIBUTING.md` и `tests/test_workflows_and_smoke_test.py`.
  3. Вызывать `make lint`/`make test` из `ci.yml` и `release.yml` (или проверять эквивалентность тестами) и актуализировать `CONTRIBUTING.md:11-13,36-39`, `docs/RELEASING.md:26,44`, `AGENTS.md:8-12`.
  - *Риски:* минимальные (`antigravity-update` уже чист по `ruff`, шимы чисты по `shellcheck -S info`).
- **Приёмка:** `ruff check --show-files .` включает `antigravity-update`; преднамеренный неиспользуемый импорт в `antigravity-update` и некавыченная переменная в `install.sh` проваливают `make lint`; `make check` и тесты `tests/test_workflows_and_smoke_test.py` проходят.
- **Запись:** `DONE` | решение: `extend-include = ["antigravity-update"]` в `pyproject.toml`, `PYTHON ?= python3`, `compile`/`lint`/`test`/`check` и `shellcheck -S info` в `Makefile`, `make test`/`make lint`/`make check` в `ci.yml`/`release.yml`, синхронизированы `CONTRIBUTING.md`, `docs/RELEASING.md`, `AGENTS.md` и добавлены регрессионные тесты (PR `#28`, `74e4289`) | проверка: `ruff check --show-files .`, негативный тест `F401`/`SC2086` во временном снимке, `make check` (`101` тест), CI 8/8 | далее: выполнено | неудачи: нет.

#### AUD-02
Трекер: [#5](https://github.com/snaplyze/antigravity-fedora/issues/5) | Приоритет: P1 | Тип: данные / архитектура | Зависимости: нет | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** `FileLock` сохраняет строгое взаимное исключение при удалении `state_dir` в `uninstall`, ошибки прав на lock преобразуются в `UpdaterError`, а все мутации `config.json` и systemd-таймера сериализуются через `FileLock`.
- **Границы:** Менять только `FileLock`, `_cleanup_state_dir`, `cmd_timer`, `cmd_config`, `main` в `antigravity-update` и тесты блокировок в `tests/`.
- **Доказательство (`f2acdc7`):**
  - `antigravity-update:265-278` (`FileLock.__enter__`), `2047-2055` (`_cleanup_state_dir`), `2431-2447` (`main` → `uninstall`): `_cleanup_state_dir` на `L2446` вызывается после освобождения `flock` (`L2444`) и удаляет `update.lock`/`state_dir` — при конкурирующих процессах B (inode #1) и C (inode #2) оба входят в критическую секцию; `L266-267` не оборачивают `mkdir`/`os.open` в `try/except OSError`.
  - `antigravity-update:1981-2017` (`cmd_timer`, `cmd_config`) выполняют read-modify-write на `config.json` без `FileLock`; `main:2389-2394` вызывает `install_timer` вне `with lock_ctx:`.
- **Решение:**
  1. В `FileLock.__enter__` после `flock` проверять `(st_dev, st_ino)` через `os.fstat(fd)` vs `os.stat(self.lock_path)` (с повтором при гонке пересоздания) и оборачивать `mkdir`/`os.open` в `UpdaterError`.
  2. Удалять `state.json` внутри критической секции `uninstall_variants`, а удаление `update.lock` и `rmdir(state_dir)` выполнять в `FileLock.__exit__` (по флагу `remove_on_exit`) до `os.close(fd)`.
  3. Брать `FileLock` в мутирующих ветках `cmd_timer` (`enable`/`disable`), `cmd_config` (`auto_update is not None`) и перенести проверку/установку таймера в `main("install")` внутрь `with lock_ctx:`.
  - *Риски:* минимальные; read-only `timer status` и `config --show` не должны создавать `update.lock`.
- **Приёмка:** Тесты: гонка переоткрытия при удалённом inode `lock_path` даёт `LockError` вместо двойного входа; `cmd_timer("enable")` и `cmd_config("--auto-update on")` при занятом `FileLock` падают с `LockError`; `uninstall` последнего варианта удаляет `state_dir`.
- **Запись:** `DONE` | решение: сверка `(st_dev, st_ino)` и цикл переоткрытия в `FileLock.__enter__`, `UpdaterError` при `OSError`, удаление `update.lock`/`state_dir` в `FileLock.__exit__` (`remove_on_exit`) до `flock(LOCK_UN)`/`close`, `_cleanup_state_dir(keep_lock=True)` под блокировкой, `FileLock` в `cmd_timer`/`cmd_config`/`main("install")` (PR `#30`, `0af292a`) | проверка: `make check` (`132` тестов, `0` Б stdout), CI 8/8 | далее: выполнено | неудачи: нет.

#### AUD-04
Трекер: [#7](https://github.com/snaplyze/antigravity-fedora/issues/7) | Приоритет: P1 | Тип: данные / архитектура | Зависимости: нет | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Версии IDE согласованы между `IDE_RELEASES_URL` и `IDE_UPDATE_API_TMPL` с учётом реального формата API, сравнение версий строго использует `version_key` (даунгрейд только с `--force`), убраны мёртвые поля `ReleaseInfo` и лишний `execution_id` для IDE, а контракт `update --mode <variant>` однозначен.
- **Границы:** Менять только резолвинг/модель версий (`ReleaseInfo`, `_extract_release_record`, `resolve_upstream`, `resolve_custom_url`, `version_key`, `is_update_available`) и `main("update")` в `antigravity-update` + соответствующие тесты.
- **Доказательство (`f2acdc7`):**
  - `antigravity-update:434-458` (`resolve_upstream("ide")`): берёт `version` из `IDE_RELEASES_URL`, а `url`/`sha256hash` из `IDE_UPDATE_API_TMPL` без сверки (при рассинхронизации кэша запишет новую версию в `version.txt` для старого бинарника). Проверка живого API: `productVersion="1.107.0"` — версия VS Code, а версия IDE (`2.9.0-4671306730438656`) находится в сегменте пути `url`.
  - `antigravity-update:127,131,415-417`: `ReleaseInfo.variant` и `ReleaseInfo.execution_id` имеют `0` чтений по AST, но `_extract_release_record` роняет `resolve_upstream("ide")` при отсутствии числового `execution_id`.
  - `antigravity-update:407`: `max(valid_entries, ...)` не делает tie-break по `int(execution_id)` при одинаковой `version`.
  - `antigravity-update:1246, 1871, 1937` сравнивают версии как `==`/`!=` вместо `version_key` (`self_update:1431`), допуская тихий даунгрейд при откате апстрима или `"custom"`.
  - `antigravity-update:466` (`resolve_custom_url`): `VERSION_RE.search(quoted)` захватывает IPv4-хосты (`https://10.0.0.1/...` → `"10.0.0"`).
  - `antigravity-update:2213, 2397-2406`: `update --mode all` пропускает неустановленные варианты, а `update --mode <variant>` молча устанавливает отсутствующий вариант без настройки таймера.
- **Решение:**
  1. Ввести `require_exec_id=False` в `_extract_release_record`; если в `urlsplit(quoted_url).path` встречаются семантические версии (`VERSION_RE`), требовать совпадения с `ver` из `IDE_RELEASES_URL` (НЕ проверять `productVersion`); удалить `ReleaseInfo.variant` и `ReleaseInfo.execution_id`.
  2. Выбирать максимум по `(version_key(ver), int(exec_id))` (для `app`); использовать `.removeprefix("v")` вместо `.lstrip("v")` в `version_key`.
  3. Унифицировать проверку обновлений через helper `is_update_available(installed_ver, latest_ver)` на основе `version_key` (`installed_ver == "custom"` не перезаписывать без `--force`).
  4. В `resolve_custom_url` искать версию только в `urlsplit(quoted).path`.
  5. В `main("update")` проверять наличие варианта внутри `FileLock` и для неустановленного `--mode <variant>` выходить с подсказкой `install --mode <variant>` без скачивания.
  - *Риски:* проверить, что все тесты `TestUpstreamResolution` используют валидные URL или не противоречат проверке сегмента пути `url`.
- **Приёмка:** Тесты: рассинхрон `IDE_RELEASES_URL` (`2.10.0`) и `url` (`2.9.0-...`) бросает `UpdaterError`; `IDE_RELEASES_URL` без `execution_id` проходит при `productVersion="1.107.0"`; `2.10.0` vs `2.9.0` не даунгрейдит; tie-break `execution_id` `100` vs `200` выбирает `200`; `https://10.0.0.1/Antigravity.tar.gz` даёт `"custom"`; `update --mode ide` без установленного `ide` не качает архив.
- **Запись:** `DONE` | решение: удалены `ReleaseInfo.variant`/`execution_id`, `require_exec_id=False` для IDE, сверка `VERSION_RE` по `urlsplit(url).path`, tie-break `(version_key, int(exec_id))`, `.removeprefix("v")`, `is_update_available` без тихого даунгрейда и перезаписи `"custom"`, поиск версии только в `.path` в `resolve_custom_url`, проверка установленности в `main("update")` под `FileLock` с подсказкой `install --mode <variant>` (PR `#31`, `4b27188`) | проверка: `make check` (`146` тестов, `0` Б stdout), CI 6/6 + CodeQL `Analyze Python` + SARIF `results=0` | далее: выполнено | неудачи: нет.

#### AUD-07
Трекер: [#10](https://github.com/snaplyze/antigravity-fedora/issues/10) | Приоритет: P1 | Тип: безопасность / доставка / архитектура / документация | Зависимости: нет | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Оба bootstrap-скрипта строго ограничивают транспорт HTTPS с таймаутами и валидацией `ANTIGRAVITY_RELEASE_REPO`, исключают гонку смены `latest` между двумя скачиваниями, безопасно создают staging-файл через `mktemp`, корректно уважают `ANTIGRAVITY_RELEASE_BASE_URL` и имеют точный `--help`.
- **Границы:** Менять только `install.sh`, `uninstall.sh`, help-строку `--user` в `antigravity-update:2234` и тесты в `tests/test_shims_and_transition.py` (+ проверку согласованности с `tests/test_workflows_and_smoke_test.py`).
- **Доказательство (`f2acdc7`):**
  - `install.sh:84-90`, `uninstall.sh:73-79`: `curl -fsSL` без `--proto '=https' --proto-redir '=https' --tlsv1.2`, без `--connect-timeout`/`--max-time`, `--max-filesize` и `--`; `ANTIGRAVITY_RELEASE_REPO` не валидируется; два отдельных `curl` к `releases/latest/download` открывают TOCTOU при выходе релиза и удваивают TLS-handshake (6 лишних запусков `curl` в тестах шимов).
  - `install.sh:119-123` (`cleanup` `L57`): `STAGE_CLI="$TARGET_DIR/.antigravity-update.tmp.$$"` использует PID вместо `mktemp`, а `-e "$STAGE_CLI"` не чистит висячий симлинк.
  - `uninstall.sh:59-65`: проверяет `-z "${ANTIGRAVITY_RELEASE_BASE_URL:-}"` только в ветке sibling-файла (`L61`), игнорируя переменную при CLI в `~/.local/bin` (`L59`) или `PATH` (`L63`).
  - `install.sh:10-17` (`usage()`): пропущены `--force` и `--defer-if-running` (`antigravity-update:2209-2210`, `README.md:52`).
  - `uninstall.sh:14`, `antigravity-update:2234`: help `--user` («Only remove files under ~/.local») умалчивает об удалении `~/.config/systemd/user/*` (`antigravity-update:2171-2172`).
- **Решение:**
  1. В `install.sh` и `uninstall.sh`: валидировать `REPO` (`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$` без `.`/`..`), требовать `https://` для `BASE_URL`, вызывать `curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --connect-timeout 15 --max-time 120 --max-filesize 10485760` (перевести `file://`-тесты в `tests/test_shims_and_transition.py` на мок-`curl` в `PATH`).
  2. Когда `ANTIGRAVITY_RELEASE_BASE_URL` не задан, резолвить `https://github.com/${REPO}/releases/latest` в тег через `curl ... -o /dev/null -w '%{url_effective}'` (`/releases/tag/<tag>` → `/releases/download/<tag>`) и загружать `antigravity-update` + `SHA256SUMS` **одним** `curl --fail-early <u1> -o ... <u2> -o ...` (сохраняя `grep -E` для `SHA256SUMS`).
  3. Заменить `STAGE_CLI` на `mktemp "$TARGET_DIR/.antigravity-update.tmp.XXXXXX"`, в `cleanup` проверять `-n "$STAGE_CLI"`.
  4. Обернуть локальный поиск CLI в `uninstall.sh:59-65` условием `if [[ -z "${ANTIGRAVITY_RELEASE_BASE_URL:-}" ]]; then ... fi`.
  5. Добавить `--force` и `--defer-if-running` в `install.sh:usage()` и уточнить help `--user` в `uninstall.sh:14` и `antigravity-update:2234` (`Only remove user-local files (skip legacy /opt and system paths)`).
  - *Риски:* проверить `shellcheck -S info` и все тесты в `test_shims_and_transition.py` и `test_workflows_and_smoke_test.py`.
- **Приёмка:** `install.sh` и `uninstall.sh` отклоняют `http://`, `file://` и невалидный `ANTIGRAVITY_RELEASE_REPO`; мок-`curl` подтверждает флаги HTTPS и 1 вызов на оба файла; `uninstall.sh` уважает `ANTIGRAVITY_RELEASE_BASE_URL` при установленном CLI; тест паритета `install.sh --help` и `antigravity-update install --help` проходит.
- **Запись:** `DONE` | решение: валидация `ANTIGRAVITY_RELEASE_REPO`/`BASE_URL` (строгий хост, запрет `?`/`#`/`[:cntrl:]`), `curl_opts` HTTPS/TLS1.2/`--globoff`/таймауты/лимит размера, резолв одного тега `releases/latest` с фиксацией origin `github.com/<owner>/<repo>` + одиночный `curl --fail-early`, `mktemp` + `mv -fT` + безопасный `cleanup`, `--` в командах, приоритет `ANTIGRAVITY_RELEASE_BASE_URL` в `uninstall.sh`, паритет `usage()`/`--user` и мок-`curl` (PR `#29`, `3983631`) | проверка: `make check` (`113` тестов OK, `shellcheck -S info`/`-S style` 0 замечаний), CI 8/8 | далее: выполнено | неудачи: нет.

#### AUD-11
Трекер: [#14](https://github.com/snaplyze/antigravity-fedora/issues/14) | Приоритет: P2 (блокер `AUD-06`, `AUD-12`–`AUD-14`, `AUD-16`, `AUD-20`) | Тип: тесты / сборка | Зависимости: нет | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Тесты CI проверяют семантику вместо жёстких тегов/индексов, отсутствие `PyYAML` не прячет пропуск критических проверок, все 5 модулей запускаются любым стандартным способом `unittest`, сьют изолирован от хоста и `.git`.
- **Границы:** Менять только `tests/*` (новый `tests/__init__.py`, `tests/support.py` и 5 модулей). Продакшн-код, workflow и `Makefile` не менять.
- **Доказательство (`f2acdc7`):**
  - `tests/test_workflows_and_smoke_test.py:89,98,116,137,139,154-166,221-223`: проверяет буквальные `"actions/checkout@v7"`, `"actions/setup-python@v7"`, индексы `steps[0]`/`[-1]`/`[1]`, `wf["permissions"] == {"contents": "write"}` и сырой grep в `install.sh` (игнорируя `uninstall.sh`).
  - `tests/test_workflows_and_smoke_test.py:82`: `@unittest.skipIf(yaml is None, ...)` прячет 5 тестов (в т.ч. `test_deprecated_rpm_workflow_and_files_removed` и `test_smoke_script_is_executable`, не требующие YAML; без YAML → `OK (skipped=5)`).
  - `tests/test_day2_ux.py:16-22`, `tests/test_uninstall_and_migrations.py:13-19`, `tests/test_workflows_and_smoke_test.py:25`: прямой `python3 -m unittest tests.<mod>` / `tests/<mod>.py` падает с `ModuleNotFoundError: No module named 'test_core_updater'`; `upstream-smoke-test.py:22-30` грузит отдельную копию `sys.modules["antigravity_update_cli"]`.
  - `tests/test_workflows_and_smoke_test.py:422-443`: `test_read_only_workspace_guarantee` падает с exit `128` в экспортированном `git archive` без `.git`.
  - `tests/test_core_updater.py:391,435,501,537`: утекает вывод в stdout и читаются реальные `os.environ`/`sys.stdin.isatty()`; `BaseUpdaterTestCase`/`_ShimTestCase` чистят `_tmp` в `tearDown()` вместо `addCleanup()`; `test_shims_and_transition.py:77-81` вырезает из `PATH` любой каталог с `antigravity-update` (риск вырезать `/usr/bin`).
- **Решение:**
  1. Ослабить `TestWorkflowDefinitions` до семантики (префиксы actions/SHA-пины, права по job'ам, `make`/явные шаги); заменить grep в `TestReleaseChecksumRoundTrip` на прогон обоих шимов (`install.sh` и `uninstall.sh`) с `dist/SHA256SUMS`.
  2. Вынести `test_deprecated_rpm_workflow_and_files_removed` и `test_smoke_script_is_executable` в `TestRepoInvariants`; требовать `PyYAML` (убрать тихий `skipIf`).
  3. Добавить `tests/__init__.py` и `tests/support.py` с идемпотентным загрузчиком CLI/smoke-test для всех 4 способов запуска `unittest`.
  4. В `test_read_only_workspace_guarantee` снимать дерево файлов без обязательного `.git` (или `skipIf` без `.git`), передавать `out=io.StringIO()`, `env={}`, `is_tty=False` в `test_core_updater.py`, перенести `_tmp.cleanup` на `addCleanup`, а в `_ShimTestCase` фильтровать только `~/.local/bin` (или копировать системные бинарники во временный `PATH`).
  - *Риски:* проверить совместимость импортов `tests/` на Python `3.10–3.14` через `unittest discover -s tests -v`.
- **Приёмка:** Работают все 4 способа запуска для каждого из 5 файлов; отсутствие `PyYAML` не даёт ложный `OK`; `unittest discover -s tests` проходит внутри `git archive` без `.git` и с чистым `stdout`.
- **Запись:** `DONE` | решение: `tests/__init__.py`, `tests/support.py`, семантические проверки `TestWorkflowDefinitions`, `TestRepoInvariants`, безусловный `import yaml`, прогон обоих шимов в `TestReleaseChecksumRoundTrip`, pure-Python снимок без `.git`, изоляция `out`/`env`/`is_tty`/`PATH` (`sysbin`) и `addCleanup` (PR `#27`, `d6b53b8`) | проверка: `make check` (`99` тестов, `0` Б stdout), все формы `unittest`, снимок без `.git`, отказ без `PyYAML`, CI 8/8 | далее: выполнено | неудачи: нет.

#### AUD-03
Трекер: [#6](https://github.com/snaplyze/antigravity-fedora/issues/6) | Приоритет: P1 | Тип: данные / архитектура / безопасность | Зависимости: `AUD-02` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** При любом сбое (включая `OSError` после `os.rename`, `KeyboardInterrupt`, `SIGTERM`/`SIGHUP`, сбой питания) установка либо чисто завершается, либо полностью откатывается к предыдущему состоянию без осиротевших `.bak`/`stage-*`/`.tmp`.
- **Границы:** Менять только файловый/атомарный слой, сигналы и очистку staging/`self_update` в `antigravity-update` (`_swap_versioned_bundle`, `install_or_update_variant`, `atomic_write_bytes`, `atomic_symlink`, `self_update`, `main`) и тесты в `tests/`.
- **Доказательство (`f2acdc7`):**
  - `antigravity-update:1195-1209` (`_swap_versioned_bundle`): при `--force` (`target_dir.exists()`) `L1197` переименовывает `target_dir` в `.bak-*` (окно битой `current`); если `L1200` (`os.rename(extracted_dir, target_dir)`) прошёл, а `L1201`/`L1202` (`atomic_symlink`) упал, `not target_dir.exists()` на `L1207` ложно — откат не срабатывает, `.bak-*` остаётся; битый симлинк не ловится `exists()`.
  - `antigravity-update:1332-1335`: `current` и `version.txt` переключаются до `icon_path` (`L1333`) и `write_desktop_integration` (`L1334`), из-за чего следующий `update` пропускает незавершённую интеграцию.
  - `antigravity-update:650, 661, 1206`: `except Exception:` пропускает `KeyboardInterrupt`.
  - `antigravity-update:1318, 513-520, 1457-1471`: `version.txt` и CLI в `self_update` пишутся без `os.fsync()`.
  - `antigravity-update:644-648` (`atomic_write_bytes`): создаёт временный файл по `umask` до `os.chmod(tmp_path, mode)` (`0o600` для `config.json`/`state.json`), без `O_EXCL`.
  - `antigravity-update:1295-1337, 1452-1473`: нет обработчиков `SIGTERM`/`SIGHUP` и очистки старых `staging/stage-*` / `.tmp` `self_update` при следующем запуске под `FileLock`.
- **Решение:**
  1. В `_swap_versioned_bundle`: проверять `_path_exists(target_dir)`, сохранять прежние цели `current_link`/`bin_link`, откатывать ссылки и восстанавливать `backup_dir -> target_dir` даже после `os.rename`, откатывать своп при сбое `icon_path`/`write_desktop_integration`.
  2. Ловить `BaseException` в `atomic_write_bytes`, `atomic_symlink`, `_swap_versioned_bundle`; в `atomic_write_bytes` использовать `os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)` + `os.fchmod(fd, mode)` + `os.fsync(fd)`.
  3. Писать `version.txt` через `atomic_write_bytes`, делать `fsync` перед `os.replace` в `self_update`.
  4. В `main()` переводить `SIGTERM`/`SIGHUP` в `SystemExit(128 + sig)`; под `FileLock` зачищать старые `stage-*` до `check_disk_space` и старые `.tmp` `self_update`.
  - *Риски:* умеренные; сохранить контракт `list(staging_dir.iterdir()) == []` в `TestDownloadIntegrityAndStaging`.
- **Приёмка:** Офлайн-тесты на сбой `atomic_symlink` при `--force`, сбой иконки/`.desktop`, `KeyboardInterrupt` в `atomic_write_bytes`/`_swap_versioned_bundle`, осиротевшие `stage-stale/` (удаляются до `check_disk_space`), `SIGTERM` при установке, `mode=0o600` при `umask=0o022` и `os.fsync` в `self_update`/`version.txt`.
- **Запись:** `DONE` | решение: полный откат `_swap_versioned_bundle` + `post_swap` (иконка и `.desktop`), `_path_exists`, `BaseException`, `O_EXCL`+`fchmod`+`fsync` в `atomic_write_bytes`/`version.txt`/`self_update`, очистка `stage-*` до `check_disk_space` и `.tmp` `self_update`, обработчики `SIGTERM`/`SIGHUP` с восстановлением (PR `#30`, `0af292a`) | проверка: `make check` (`132` тестов, `0` Б stdout), CI 8/8 | далее: выполнено | неудачи: нет.

#### AUD-05
Трекер: [#8](https://github.com/snaplyze/antigravity-fedora/issues/8) | Приоритет: P1 | Тип: данные / архитектура | Зависимости: `AUD-02` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** `uninstall` всегда оставляет систему в согласованном состоянии, корректно определяет установленные варианты, безопасно обрабатывает сбои `sudo` и read-only `/usr` на Fedora Atomic и полностью очищает артефакты обновлятора при `--purge`.
- **Границы:** Менять только логику удаления/легаси-очистки в `antigravity-update` (`uninstall_variants`, `_has_any_installed_variant`, `handle_legacy_system_cleanup`, help `--purge`) и тесты `tests/test_uninstall_and_migrations.py`. `~/.config/Antigravity/` не удалять.
- **Доказательство (`f2acdc7`):**
  - `antigravity-update:2171-2188` (`uninstall_variants`): `uninstall --app --self` при живом `ide` оставляет таймер и `ide` (`any_remaining=True`), но удаляет `~/.local/bin/antigravity-update`.
  - `antigravity-update:2155-2172`: `handle_legacy_system_cleanup(..., fail_on_error=True)` запускается до `uninstall_timer`, `--self` и `_cleanup_state_dir` (`main:2446`) — сбой `sudo` или `EROFS` на Fedora Atomic (без вызова `report_legacy_rpm`) прерывает локальную очистку.
  - `antigravity-update:832-840` (`_has_any_installed_variant`): проверяет `_path_exists(paths.variant_root(key))`; пустой `variant_root/staging/` после сбоя мешает полной очистке первого варианта.
  - `antigravity-update:2235-2241`: `--purge` является синонимом `--self` и не удаляет `~/.config/antigravity-update/config.json` (сохраняя `auto_update: true`) и не останавливает `antigravity-notify.service`.
- **Решение:**
  1. Запретить `uninstall --self`/`--purge` при `any_remaining=True` явной ошибкой до начала удаления.
  2. Выполнять локальный teardown (`uninstall_timer`, остановку `antigravity-notify.service`, удаление `cli_bin_path`, удаление `~/.config/antigravity-update/config.json` при `--self`/`--purge` с сохранением `~/.config/Antigravity/`, очистку `state.json`) **до** `handle_legacy_system_cleanup`, откладывая исключение `sudo` (`rc=1` при очищенном локальном состоянии).
  3. Перевести `_has_any_installed_variant` на единый предикат (`get_installed_version(key, paths)[0] is not None or _path_exists(paths.current_link(key))` + `legacy_user_dirs`) и при `not any_remaining` удалять пустые `staging/`/`variant_root/` перед `app_data_root.rmdir()`.
  4. Вызывать `report_legacy_rpm` в `uninstall_variants` и не передавать в `sudo rm -rf` read-only `/usr`-пути на Fedora Atomic или пути RPM (`rpm -qf`), рекомендуя `rpm-ostree uninstall` / `sudo dnf remove`.
  - *Риски:* сохранить все ожидания `tests/test_uninstall_and_migrations.py` (`rc=1` при сбое `sudo`, нетронутость `~/.config/Antigravity/`).
- **Приёмка:** Тесты: `uninstall --app --self` при `ide` → `rc=1` без удаления CLI/таймера; провал `sudo` на последнем варианте очищает таймер/`state_dir`/CLI и даёт `rc=1`; падающий `install --mode ide` (пустой `ide/staging/`) не срывает teardown при `uninstall --app`; `uninstall --both --purge` удаляет `config.json` обновлятора, не трогая `~/.config/Antigravity/`; Atomic + legacy RPM не запускает `sudo rm -rf` по `/usr`.
- **Запись:** `DONE` | решение: `_has_installed_variant`/`_has_any_installed_variant` по реальной установке (игнор пустого `staging/`), запрет `--self`/`--purge` при оставшихся вариантах до мутаций, локальный teardown (таймер, остановка `antigravity-notify.service` при активном teardown, `state.json`, CLI + `config.json` при сохранении `~/.config/Antigravity/`) до `handle_legacy_system_cleanup`, `report_legacy_rpms` и фильтр RPM-owned (`rpm -qf`) + read-only Atomic путей (PR `#33`, `d90b358`) | проверка: `make check` (`167` тестов, `0` Б stdout), CI 6/6 + CodeQL `Analyze (python)`/`Analyze (actions)` SARIF `results=0` (через активный Ruleset `#28596520`) | далее: выполнено | неудачи: нет.

#### AUD-06
Трекер: [#9](https://github.com/snaplyze/antigravity-fedora/issues/9) | Приоритет: P1 | Тип: безопасность / сборка и доставка / документация | Зависимости: `AUD-11` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Все workflow закреплены по SHA с минимальными правами, зависимости `pip` проверяются по хешам, `release.yml` публикует релиз атомарно через draft-first с валидацией матрицы 3.10–3.14, `origin/main` и `CHANGELOG.md`, `install.sh` доставляется из релиза с хешем в `SHA256SUMS`, а владелец включает Rulesets на `main` и `v*.*.*`.
- **Границы:** Исполнитель меняет только `.github/workflows/{ci,codeql,release,upstream-smoke-test}.yml`, `requirements-dev.txt`, `README.md`, `docs/RELEASING.md`, `docs/ARCHITECTURE.md` и тесты в `tests/`. Шаг 6 (настройки Rulesets в GitHub) выполняет только владелец (правило 20). Конкурсность/Summary/оповещения `upstream-smoke-test.yml` вынесены в `AUD-20`.
- **Доказательство (`f2acdc7`):**
  - `.github/workflows/{ci,codeql,release,upstream-smoke-test}.yml`: все 10 `uses:` закреплены на `@v7`/`@v4` вместо 40-hex SHA; во всех `actions/checkout` нет `persist-credentials: false`.
  - `.github/workflows/release.yml:8-9,16-81`: top-level `permissions: contents: write` на единственном job, ставящем `pip install -r requirements-dev.txt` (без `--require-hashes`; `requirements-dev.txt:1-2` без хешей) и тестирующем только Python `3.14`; публикация без `--draft` (риск неполного `latest`), `concurrency` не сериализует разные теги, нет проверки принадлежности тега `origin/main` и секции `CHANGELOG.md`.
  - `.github/workflows/codeql.yml:12-15,33`: `permissions` на уровне workflow, нет анализа `actions`.
  - `README.md:34`, `docs/RELEASING.md:59` берут `install.sh` с ветки `main` (`raw.githubusercontent.com`), где `branch protection = 404` и `rulesets = []`, а `release.yml` не кладёт `install.sh` в ассеты и `SHA256SUMS`.
- **Решение:**
  1. Закрепить все `uses:` на 40-hex SHA (с комментарием версии) и поставить `persist-credentials: false` на каждый `actions/checkout`.
  2. Добавить `--hash=sha256:...` в `requirements-dev.txt` и `--require-hashes` в `ci.yml`/`release.yml`.
  3. В `codeql.yml` перенести `permissions` на уровень job и добавить анализ `actions` (`languages: python, actions`).
  4. В `release.yml`: top-level `permissions: {}`; разделить на `verify` (`contents: read`, матрица `3.10–3.14`, проверка `origin/main`, `VERSION`, `CHANGELOG.md` `## [X.Y.Z] - YYYY-MM-DD`, сборка `dist/{antigravity-update,install.sh,SHA256SUMS}`) и `publish` (`needs: verify`, `contents: write`, `concurrency: group: release`, публикация `--draft` → загрузка/проверка ассетов → `gh release edit --draft=false --latest`, опционально `actions/attest-build-provenance`).
  5. Перевести каноническую команду установки в `README.md` и `docs/RELEASING.md` на `releases/latest/download/install.sh` (в `docs/RELEASING.md` добавить проверку зелёных `CI`/`CodeQL` на `main` до тега; обновить `docs/ARCHITECTURE.md`).
  6. **Действие владельца (правило 20):** включить Repository Rulesets на `main` (запрет force-push/удаления, PR + required checks) и теги `v*.*.*` (неизменяемость).
  - *Риски:* синхронное обновление `TestWorkflowDefinitions` (`AUD-11`) и совместимость ссылок для старых клиентов.
- **Приёмка:** Все `uses:` имеют 40-hex SHA; везде стоит `persist-credentials: false`; `release.yml` использует `--draft` и матрицу `3.10–3.14`; `install.sh` входит в `SHA256SUMS` релиза; доки обновлены; `make check` и CI зелёные; Rulesets включены владельцем на `main` и `v*.*.*`.
- **Запись:** `DONE` | решение: все 11 `uses:` закреплены 40-hex SHA, `persist-credentials: false`, `permissions: {}` на уровне workflow, `--require-hashes` в `requirements-{test,lint,dev}.txt`, `codeql.yml` (`python` + `actions` с отдельным `category`), 2-джобный draft-first `release.yml` с матрицей 3.10–3.14/`origin/main`/`VERSION`/`CHANGELOG.md`/`install.sh` в `SHA256SUMS`, обновлены `README.md`/`docs/RELEASING.md`/`docs/ARCHITECTURE.md` (PR `#32`, `1ce0d5c`); включены активные Rulesets `#28596520` (`Protect main`: PR + 8 required checks, запрет deletion/force-push) и `#28596522` (`Immutable release tags` `v*.*.*`) | проверка: `make check` (`151` тестов, `0` Б stdout), `pip download --require-hashes`, CI 6/6 + CodeQL `Analyze (python)`/`Analyze (actions)` SARIF `results=0`, `gh api .../rulesets` | далее: выполнено (примечание: `install.sh` появится в ассетах начиная со следующего тега релиза) | неудачи: нет.

---

## Дальние задачи (P2–P3 — компактно)

#### AUD-08
Трекер: [#11](https://github.com/snaplyze/antigravity-fedora/issues/11) | Приоритет: P2 | Тип: данные / производительность | Зависимости: `AUD-04` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** `cmd_background_check` и `update --mode all` перечитывают установленные варианты строго под `FileLock`, не повторяют запросы метаданных и кешируют `SSLContext`/`OpenerDirector`.
- **Границы:** Менять только `cmd_background_check`, `resolve_upstream`, `install_or_update_variant`, `cmd_check`, `_open_url`, `main("update")` в `antigravity-update` и сетевые/unit-тесты.
- **Доказательство (`f2acdc7`):**
  - `antigravity-update:1850-1895`, `2397-2409`: `installed` читается до `nm-online -q -t 5` (`L1858`) и до `FileLock` (`L1862`) без перечтения под блокировкой; при `auto_update=True` (`L1867`, `L1880`) `resolve_upstream` вызывается дважды (`6` HTTPS-запросов вместо `2–3`).
  - Инвариант/шаг 5: обновлять только отличающуюся от локального `version.txt` версию по валидному `ReleaseInfo`; повторный `resolve_upstream` в `L1238` избыточен, а `cmd_check:1936` и up-to-date ветки (`L1246`, `L1867`) не используют `IDE_UPDATE_API_TMPL` (`L439`).
  - `_open_url:358-365`: пересоздаёт `ssl.create_default_context()` (`0.42 мс`, ×154 в тестах) и `build_opener` на каждый запрос; опрос `app`/`ide` последовательный.
- **Производительность:**
  - *Путь и нагрузка:* `check`, `background-check`, `update --mode all` для `app`+`ide` (2–6 HTTPS RTT до апстрима).
  - *Инварианты:* обновляется только версия, подтверждённая внутри `FileLock`; валидация `IDE_UPDATE_API_TMPL` обязательна при скачивании/`--dry-run`.
  - *Базовый замер:* в тестах 3 HTTPS-вызова в `cmd_check("all")`, 6 при `background-check` с `auto_update`, `0.42 мс`/вызов на `SSLContext`; wall-time стенд измеряется в снимке с искусственным RTT `120 ms p50`.
  - *Целевой предел:* **цель не задана: нужно решение владельца**.
  - *Сравнение:* одинаковый мок-стенд (искусственный RTT `120 ms p50`) и подсчёт HTTP-вызовов в неизменяемом снимке до/после без конкурирующей нагрузки (правило 18).
  - *Удаляется:* повторный вызов `resolve_upstream`, лишний запрос `IDE_UPDATE_API_TMPL` при up-to-date/`check`, создание нового `SSLContext`/`OpenerDirector` на запрос.
- **Решение:** Перечитывать `installed`/`targets` внутри `with FileLock(...)`; прокинуть `release: ReleaseInfo | None = None` в `install_or_update_variant`; добавить `include_download: bool = True` в `resolve_upstream`; параллелить `app`+`ide` (`ThreadPoolExecutor(max_workers=2)`) в `cmd_check`/`cmd_background_check`; кешировать дефолтный `SSLContext` и `OpenerDirector` в `_open_url`. *Риски:* моки тестов со строгим набором URL.
- **Приёмка:** Тест: удаление варианта во время `nm-online` предотвращает уведомление и переустановку; `cmd_check("all")` делает 2 HTTP-вызова вместо 3; `background-check` с `auto_update=True` делает ровно 1 вызов `HUB_RELEASES_URL`/`IDE_RELEASES_URL`; сравнение p50/p95 wall-time на стенде в снимке зафиксировано.
- **Запись:** `DONE` | решение: перечтение `installed`/`targets` под `FileLock`, прокидка `release` в `install_or_update_variant`, `include_download` + ленивый `_resolve_ide_download`, 2-поточный `_resolve_upstreams`, кеш `SSLContext`/`OpenerDirector` (PR `#31`, `4b27188`) | проверка: `make check` (`146` тестов, `0` Б stdout), CI 6/6 + CodeQL SARIF `results=0`; стенд RTT `120 ms` (7 прогонов, `git archive main@0af292a` vs ветка): `cmd_check("all")` `3 -> 2` HTTP, p50 `364.89 -> 121.81 ms` (`-66.6%`), p95 `366.72 -> 123.86 ms` (`-66.2%`); `background-check` `auto_update=True` `8 -> 5` HTTP (`6 -> 3` метаданных), p50 `991.17 -> 502.89 ms` (`-49.3%`), p95 `992.83 -> 505.22 ms` (`-49.1%`) | далее: выполнено | неудачи: нет.

#### AUD-09
Трекер: [#12](https://github.com/snaplyze/antigravity-fedora/issues/12) | Приоритет: P2 | Тип: данные / архитектура | Зависимости: `AUD-02`, `AUD-03` | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Запущенные процессы перехватываются перед свопом во всех режимах (`defer_if_running`, non-TTY и интерактивно), каталоги активных версий не удаляются, отменённый/отложенный `install` не трогает таймер.
- **Границы:** Менять только `install_or_update_variant`, `_prune_old_versions`, `_cleanup_legacy_user_dirs`, `main("install")` в `antigravity-update` и тесты процессов/таймера.
- **Доказательство (`f2acdc7`):** `L1322` (`if defer_if_running and not _handle_running_processes(...)`) проверяет процессы перед свопом только при `defer_if_running` (вопреки `L1158` `defer_if_running or not is_tty`) и пропускает новые PID за время скачивания в TTY; `L1129-1138` (`_prune_old_versions`), `L1093-1098` (`_cleanup_legacy_user_dirs`), `L1335` могут удалить `versions/<old_ver>` работающего процесса (`item.unlink` на `L1138` при `OSError` роняет очистку); `main:2389-2394` включает таймер при ответе `"n"` (`"Update cancelled."`, `L1179 -> L1291 return 0`).
- **Решение:** Проверять `(defer_if_running or not tty)` и повторно вызывать `_handle_running_processes` для новых PID в TTY перед свопом; пропускать каталоги с активными `/proc/<pid>/exe` в `_prune_old_versions`/`_cleanup_legacy_user_dirs` (`contextlib.suppress(OSError)` вокруг `item.unlink`); возвращать статус выполнения внутренним хелпером (`install_or_update_variant -> int` сохраняется), чтобы при отмене/отсрочке `main("install")` не вызывал `install_timer`. *Риски:* старая версия остаётся до закрытия процесса.
- **Приёмка:** Тесты на non-TTY и новые PID в TTY перед свопом, сохранение `versions/2.35.0` при `update --yes` на `2.36.0` с активным PID, ответ `"n"` при `install` без юнитов таймера.
- **Запись:** `DONE` | решение: pre-swap проверка процессов для `(defer_if_running or not tty)` и `new_pids` в TTY, защита каталогов активных PID в `_prune_old_versions`/`_cleanup_legacy_user_dirs`/`_swap_versioned_bundle` + `suppress(OSError)` для `item.unlink`, `_install_or_update_variant -> (rc, completed)` для пропуска `install_timer` при отмене/отсрочке (PR `#30`, `0af292a`) | проверка: `make check` (`132` тестов, `0` Б stdout), CI 8/8 | далее: выполнено | неудачи: нет.

#### AUD-10
Трекер: [#13](https://github.com/snaplyze/antigravity-fedora/issues/13) | Приоритет: P2 | Тип: безопасность / данные | Зависимости: нет | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Все HTTP-чтения и скачивания ограничены (`_read_bounded`, `max_bytes`), цикл загрузки прерывается сразу сверх `Content-Length`/`max_bytes`, регэкспы версий строго ASCII с пределом длины, ошибки чтения/записи `state.json` оборачиваются в `UpdaterError`.
- **Границы:** Менять только HTTP/regex/download/state I/O хелперы (`_open_url`, `http_get_json`, `download_and_verify`, `self_update`, `save_state`, `VERSION_RE`, `EXEC_ID_RE`, `cmd_background_check`) в `antigravity-update` и unit-тесты.
- **Доказательство (`f2acdc7`):** `http_get_json:384`, `self_update:1442` вызывают `resp.read()` без лимита; `download_and_verify:514-520` не имеет `max_bytes` и дочитывает тело до проверки `bytes_written != expected_length` (`L522`; в `self_update:1461` `require_content_length=False`, `L1465` делает `read_text()` без потолка); `VERSION_RE`/`EXEC_ID_RE` (`L42-43`) без `re.ASCII` и ограничения длины (`int()` в `version_key` падает `ValueError` при >4300 цифрах, Unicode-цифры идут в URL без `quote_url_path`); `_open_url:359-374` не ловит `http.client.HTTPException` и `TimeoutError`/`ConnectionResetError`/`ssl.SSLError`/`OSError` при `resp.read()` и `save_state`.
- **Решение:** `_read_bounded(resp, max_bytes, label)` (`MAX_JSON_BYTES = 2 MiB`, `MAX_SUMS_BYTES = 64 KiB`); `max_bytes` в `download_and_verify` (`2 GiB` архивы, `2 MiB` `self_update`) с ранним разрывом цикла сверх `expected_length`/`max_bytes`; `VERSION_RE = r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}"` и `EXEC_ID_RE = r"[0-9]{1,32}"`; перехват `HTTPException`/`OSError` при чтении и в `save_state`/`cmd_background_check`. *Риски:* минимальные.
- **Приёмка:** Офлайн-тесты на превышение `MAX_JSON_BYTES`, `MAX_SUMS_BYTES`, `max_bytes`, переполнение `Content-Length`, Unicode/4500-значную версию и `IncompleteRead`/`ConnectionResetError` чисто завершаются с `UpdaterError` (и `background-check` не падает с traceback).
- **Запись:** `DONE` | решение: `_read_bounded` (`MAX_JSON_BYTES = 2 MiB`, `MAX_SUMS_BYTES = 64 KiB`), `max_bytes` (`2 GiB` архивы / `2 MiB` `self_update`) и немедленный обрыв сверх `Content-Length`/`max_bytes` в `download_and_verify`, ASCII-регэкспы с лимитом длины (`VERSION_RE`, `EXEC_ID_RE`), обёртка `HTTPException`/`OSError`/JSON `ValueError`/`RecursionError` в `UpdaterError` в HTTP/чтении/`save_state`/`cmd_background_check` и `suppress(OSError, UpdaterError)` в `_clear_notified_variant` (PR `#31`, `4b27188`) | проверка: `make check` (`146` тестов, `0` Б stdout), CI 6/6 + CodeQL SARIF `results=0` | далее: выполнено | неудачи: нет.

#### AUD-12
Трекер: [#15](https://github.com/snaplyze/antigravity-fedora/issues/15) | Приоритет: P2 | Тип: тесты | Зависимости: `AUD-11` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Покрыты все ключевые непокрытые ветки `antigravity-update`, `install.sh`, `uninstall.sh` и `upstream-smoke-test.py`.
- **Границы:** Менять только 5 тестовых модулей в `tests/` (опционально `target_script: Path | None = None` в `antigravity-update:main()` для безопасного теста `self-update`). Не ослаблять проверки, не добавлять сетевых вызовов.
- **Доказательство (`f2acdc7`, stdlib `trace` по всем 97 тестам — `0%` выполнения):**
  - `antigravity-update`: откат `_swap_versioned_bundle` (`1206-1209`), уборка `.tmp` (`650-652, 661-663`), архив без top-level / без бинарника (`552, 1312-1315`), ошибки ASAR/`code.png` (`574, 585, 591, 595, 611, 615, 617, 632, 635`), `main(["self-update"])`/GitHub JSON/`UnicodeDecodeError` (`2352-2361, 1384, 1396, 1398, 1422, 1426, 1467`), `resolve_custom_url` (`466-468`), `Paths.from_env` (`150-161`), `_refresh_desktop_caches` (`780-793`), интерактивный `install` и `update --mode app|ide|agent` (`2368, 2029, 2405`), `--yes` в TTY с PID (`1165-1170`), ошибки `background-check`/`notify` (`1893-1894, 1785, 1796, 1830`), невалидный `Content-Length`/загрузка `>64 KiB` (`507, 509, 514-520`), `parse_sha256sums` комментарии/`*`/`./`/upper hex (`1371, 1374`), `uninstall --app --self` (`2171-2188`), нетипизированный `config.json` (`1495`), а также `997-998, 1072, 1090, 668, 676`.
  - `install.sh`/`uninstall.sh`: `ANTIGRAVITY_RELEASE_REPO`, `--url -h`/`--url --dry-run`, `--force`, `command -v antigravity-update` (`uninstall.sh:63-64`), отсутствие `python3`/`curl`/`sha256sum`, `missing_sha256_entry` (`uninstall.sh:82-85`), неисполняемый CLI, `SOURCE_CLI -ef TARGET_CLI`.
  - `.github/scripts/upstream-smoke-test.py:22-30, 40, 61, 63, 66` (`load_cli_module`, ошибки `probe_url_reachable`).
- **Решение:** Параметризованные (`subTest`) офлайн-тесты в 5 модулях + опциональный `target_script: Path | None = None` в `main()`. *Риски:* сохранить быстрые прогоны и полную офлайновость.
- **Приёмка:** Все перечисленные ветки покрываются `trace`, тесты строго офлайн без деградации времени прогона (порог времени без решения владельца не задан), `make check` зелёный.
- **Запись:** `DONE` | решение: добавлен опциональный `target_script: Path | None = None` в `main()` и параметризованные (`subTest`) офлайн-тесты во всех 5 модулях, закрывающие все ветки `antigravity-update`, `install.sh`, `uninstall.sh` и `.github/scripts/upstream-smoke-test.py` | проверка: `make check` (`226` тестов за `1.198 с`, `0` Б stdout), stdlib `trace` (`antigravity-update`: `2397/2401` = `99.83%`, `upstream-smoke-test.py`: `145/146` = `99.32%`) | далее: публикация и слияние PR | неудачи: нет.

#### AUD-13
Трекер: [#16](https://github.com/snaplyze/antigravity-fedora/issues/16) | Приоритет: P2 | Тип: runtime-проверки / производительность | Зависимости: `AUD-11` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** `.github/scripts/upstream-smoke-test.py` проверяет HTTPS-редиректы и наличие бинарника в бандле, не дублирует `/releases` и проверяет `app`/`ide` параллельно. *(CI-workflow `upstream-smoke-test.yml` вынесен в [`AUD-20`](#aud-20) для разделения runtime-проверок и CI.)*
- **Границы:** Менять только `.github/scripts/upstream-smoke-test.py`, минимальные параметры `method`/`extra_headers` в `cli._open_url` (`antigravity-update`) и тесты скрипта в `tests/test_workflows_and_smoke_test.py`. Файл `.github/workflows/upstream-smoke-test.yml` не трогать (`AUD-20`).
- **Доказательство (`f2acdc7`):**
  - `.github/scripts/upstream-smoke-test.py:33-69` (`probe_url_reachable`): дублирует `cli.require_https`, `User-Agent`, `SSLContext`, вызывая `urlopen(...)` в обход `cli._HttpsOnlyRedirectHandler`.
  - `.github/scripts/upstream-smoke-test.py:19, 79-82, 100, 103-105, 140-153`: дважды запрашивает `/releases` (`6` запросов вместо `4`), дублирует `SUPPORTED_VARIANTS` и проверку `variant == "app"` (`info_x64.sha256 is None`), не проверяет `(bundle_dir / cli.VARIANTS[variant].binary_name).is_file()` и выполняется строго последовательно.
- **Производительность:**
  - *Путь и нагрузка:* `.github/scripts/upstream-smoke-test.py --variant all` (4 мета-запроса + скачивание 2 крупных `.tar.gz` по ~200 MiB).
  - *Инварианты:* обязательный HTTPS-only + проверка редиректов, наличие бинарника и SHA-256 (при его наличии у варианта), детерминированный вывод в лог.
  - *Базовый замер:* 6 мета-запросов и последовательная загрузка/проверка `app` + `ide`; сравнительный замер на локальном стенде (`2` mock `.tar.gz` по `150 MiB`, RTT `80 ms`) выполняется в снимке.
  - *Целевой предел:* **цель не задана: нужно решение владельца** (общий таймаут CI-джоба в `AGENTS.md:21` — `15 мин`).
  - *Сравнение:* единый офлайн mock-стенд в неизменяемом снимке (до и после на тех же `.tar.gz` и RTT `80 ms` без конкурирующей нагрузки).
  - *Удаляется:* 2 повторных запроса `HUB_RELEASES_URL`/`IDE_RELEASES_URL`, дублированный HTTP-стек в `probe_url_reachable`, хардкод `SUPPORTED_VARIANTS`/`variant == "app"`.
- **Решение:** Добавить `method`/`extra_headers` в `cli._open_url` и делегировать `probe_url_reachable`; проверять `(bundle_dir / cli.VARIANTS[variant].binary_name).is_file()`; заменить `variant == "app"` на `info_x64.sha256 is None`; убрать повторный `/releases` на второй архитектуре и выполнять `app`+`ide` (и `probe(aarch64)` + загрузку `x86_64`) в `ThreadPoolExecutor(max_workers=2)` с детерминированной печатью. *Риски:* пик диска `~1.2–1.6 GiB` из `>14 GiB` и потокобезопасность тестовых `calls`.
- **Приёмка:** Офлайн-тесты: отказ `probe_url_reachable` на 302 HTTPS→HTTP и при пропаже бинарника, ровно `1` вызов `HUB_RELEASES_URL` и `1` вызов `IDE_RELEASES_URL` при `--variant all`, измерение ускорения на mock-стенде (`2×150 MiB`, RTT `80 ms`) в снимке.
- **Запись:** `DONE` | решение: `method`/`extra_headers` в `cli._open_url`, `resolve_upstream_for_machines` (1 запрос `/releases` на вариант), делегирование `probe_url_reachable` в `cli._open_url` (HEAD -> 405 Range GET через `_HttpsOnlyRedirectHandler`), проверка `(bundle_dir / binary_name).is_file()`, замена `SUPPORTED_VARIANTS`/`variant == "app"` на `cli.VARIANTS`/`info_x64.sha256 is None`, 2-поточный `ThreadPoolExecutor` по вариантам и `probe(aarch64)`+загрузка `x86_64` с детерминированным выводом (PR `#34`, `0c5dbcc`) | проверка: `make check` (`174` тестов, `0` Б stdout), CI 6/6 + CodeQL `Analyze (python)`/`Analyze (actions)` SARIF `results=0` (через активный Ruleset `#28596520`); стенд `2×150 MiB` + RTT `80 ms` (`git archive 5574cde` vs ветка, 5 прогонов): `--variant all` `10 -> 8` HTTP (`6 -> 4` метаданных, `1× HUB`/`1× IDE`), p50 `2069.4 -> 843.4 ms` (`-59.2%`, `2.45x`), p95 `2158.1 -> 857.7 ms` (`-60.3%`); `--resolve-only` p50 `806.5 -> 244.8 ms` (`-69.6%`, `3.29x`) | далее: выполнено | неудачи: нет.

#### AUD-14
Трекер: [#17](https://github.com/snaplyze/antigravity-fedora/issues/17) | Приоритет: P2 | Тип: CI / доставка / производительность | Зависимости: `AUD-06`, `AUD-11` | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** CI и Release используют кеш `pip` с точными зависимостями на job, прогоны на `main` не отменяются новыми пушами (правило 21), а Dependabot следует Conventional Commits с `cooldown` и `groups`.
- **Границы:** Менять только `.github/workflows/ci.yml`, `.github/workflows/codeql.yml`, `.github/workflows/release.yml`, `.github/dependabot.yml`, `requirements-*.txt` и тесты в `tests/test_workflows_and_smoke_test.py` (с сохранением `--require-hashes` из `AUD-06`).
- **Доказательство (`f2acdc7`):** `ci.yml:13-15,24-36,52-59` и `release.yml:23-29` не задают `cache: 'pip'`; 5 `test`-джоб ставят неиспользуемый `ruff` (`~12–15 MB` ×5 ≈ `65 MB`), `lint` ставит лишний `PyYAML`; `cancel-in-progress: true` отменяет прогоны на `main` (`codeql.yml:17-19` смешивает `schedule` и `push`); `.github/dependabot.yml:15-24` использует `prefix: "deps"` (вне `CONTRIBUTING.md:48-54`) без `cooldown` и `groups`; `tests/test_workflows_and_smoke_test.py:29-31` не проверяет `codeql.yml` и `dependabot.yml`.
- **Производительность:**
  - *Путь и нагрузка:* установка dev-зависимостей в `ci.yml` (`5× test` + `lint`) и `release.yml`.
  - *Инварианты:* единый источник версий и SHA-256 хешей (`AUD-06`), полный состав `test`/`lint` проверок.
  - *Базовый замер:* каждый run скачивает ~65 MB лишнего `ruff` в 5 `test`-джобах без `cache: 'pip'`; итоговый замер длительности шага установки фиксируется в первом PR после правки (cold vs warm cache).
  - *Целевой предел:* общий таймаут джобов `10` мин (`ci.yml`, `release.yml`) и `15` мин (`codeql.yml`) по `AGENTS.md:21`; для ускорения шага установки **цель не задана: нужно решение владельца**.
  - *Сравнение:* длительность шага `Install * dependencies` и факт `Cache restored` на identical PR/branch-прогонах (cold vs warm cache).
  - *Удаляется:* установка `ruff` в `test`-джобах, `PyYAML` в `lint`, дублирующие сетевые загрузки колес без кеша.
- **Решение:** Включить `cache: 'pip'` в `setup-python`; разделить `requirements-test.txt` и `requirements-lint.txt` (подключаются из `requirements-dev.txt` с `--require-hashes`); поставить `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` в `ci.yml` и `codeql.yml` (`group` с `${{ github.event_name }}`); обновить `dependabot.yml` (`prefix: "chore"`, `include: "scope"`, `cooldown: default-days: 7`, `groups`) и добавить тесты на `codeql.yml` и `dependabot.yml`. *Риски:* согласовать `requirements-*.txt` с `--require-hashes` (`AUD-06`).
- **Приёмка:** Тесты проверяют все 4 workflow и `dependabot.yml` (`prefix` ∈ Conventional Commits, `cooldown`); в CI `ruff` не ставится в `test`, `main`-прогоны не отменяются, на warm cache фиксируется `Cache restored`.
- **Запись:** `DONE` | решение: `cache: 'pip'` с `cache-dependency-path`, разделение `requirements-test.txt` (`PyYAML`, без `ruff`) и `requirements-lint.txt` (`ruff`, без `PyYAML`), `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` в `ci.yml`/`codeql.yml`, `dependabot.yml` (`prefix: "chore"`, `include: "scope"`, `cooldown: 7d`, `groups`) и семантические тесты всех 4 workflow + `dependabot.yml` (PR `#32`, `1ce0d5c`) | проверка: `make check` (`151` тестов, `0` Б stdout); CI run `46948480599` (cold: `Install` `1–3 с`) и `46948818008` (warm: `Cache restored successfully`, `Using cached ruff-0.17.6-...whl`, `requirements-test.txt` без `ruff`) | далее: выполнено | неудачи: нет.

#### AUD-15
Трекер: [#18](https://github.com/snaplyze/antigravity-fedora/issues/18) | Приоритет: P2 | Тип: производительность | Зависимости: `AUD-02` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** При массовых операциях `_refresh_desktop_caches` и `rpm -q` вызываются 1 раз, `install_timer` идемпотентен, ожидание клика уведомления не держит Python в памяти.
- **Границы:** Менять только `install_or_update_variant`, `write_desktop_integration`, `install_timer`, `dispatch_update_notification` в `antigravity-update` и контрактные тесты в `tests/`. Исключить любую интерполяцию в `sh -c` (только `"$@"`).
- **Доказательство (`f2acdc7`):** `L1334, 1878-1892, 2409-2425`: `update --mode all` и `background-check` с `auto_update` вызывают `_refresh_desktop_caches` (`update-desktop-database` + `gtk-update-icon-cache -f -t`) и `rpm -q` (`33.7 мс`) на каждый вариант вместо 1 раза (как `uninstall_variants:2152`); `L1585-1605`: `install_timer` всегда перезаписывает идентичные юниты с `fsync` и запускает `systemctl --user daemon-reload`; `L1754-1785, 1800-1835`: `dispatch_update_notification` всегда вызывает `systemctl --user stop` перед transient `--collect` и держит Python (`28.6 MiB` Max RSS) на `timeout=300` ради `notify-send -A`.
- **Производительность:**
  - *Путь и нагрузка:* `update --mode all` (2 варианта), `install` второго варианта, `notify-wait` (до 300 с простоя в пользовательской сессии).
  - *Инварианты:* кеши перестраиваются, `rpm -q antigravity2 antigravity2-ide` ищет оба пакета, `install_timer` применяет любые изменения юнита, клик уведомления запускает `update` с тем же экранированием.
  - *Базовый замер:* 2× `_refresh_desktop_caches` и 2× `rpm -q` (`33.7 мс`/вызов), обязательный `daemon-reload` в `install_timer`, Max RSS `notify-wait` `28.6 MiB`.
  - *Целевой предел:* **цель не задана: нужно решение владельца**.
  - *Сравнение:* подсчёт вызовов подпроцессов в тестах и `/usr/bin/time -f '%M'` на ожидающем `notify-wait` в снимке при одинаковых аргументах.
  - *Удаляется:* повторные вызовы `_refresh_desktop_caches`/`rpm -q`, холостой `daemon-reload` и `systemctl stop`, 300-секундный процесс Python до клика.
- **Решение:** `refresh_caches: bool = True` в `install_or_update_variant`/`write_desktop_integration`, единый вызов `rpm -q antigravity2 antigravity2-ide`; сравнение содержимого юнитов в `install_timer` перед записью/`daemon-reload`/`enable --now`; `systemctl stop` только при конфликте; лёгкий `sh -c '...' _ "$cli" "$mode" "$summary" "$body" "$icon"` (позиционные параметры без подстановки), запускающий Python лишь при клике. *Риски:* обновление контракта в `tests/test_day2_ux.py:438-448`.
- **Приёмка:** Тесты подтверждают 1 вызов `_refresh_desktop_caches` и `rpm -q` на `update --mode all`, 0 `daemon-reload` при идентичных юнитах и корректное экранирование клика; замерен `/usr/bin/time -f '%M'` для процесса ожидания уведомления.
- **Запись:** `DONE` | решение: `refresh_caches` батчинг (1 вызов на цикл), единый `rpm -q --qf '%{NAME}\n'` с точным совпадением строк без коллизии префиксов, идемпотентный `install_timer` (`_write_if_changed`, пропуск `daemon-reload`/`enable --now` при неизменных юнитах и активном таймере), `dispatch_update_notification` на статическом POSIX `_NOTIFY_WAIT_SH` через `"$@"` с `systemctl stop` только при ошибке `systemd-run` (PR `#33`, `d90b358`) | проверка: `make check` (`167` тестов, `0` Б stdout), `shellcheck -s sh -S style` 0 замечаний, CI 6/6 + CodeQL `Analyze (python)`/`Analyze (actions)` SARIF `results=0`; замер `/usr/bin/time -f '%M'` (5 прогонов, медиана): Python `notify-wait` `31152 KiB` (`30.42 MiB`) -> `sh` `3912 KiB` (`3.82 MiB`, `-87.4%`, `7.96x`) | далее: выполнено | неудачи: нет.

#### AUD-16
Трекер: [#19](https://github.com/snaplyze/antigravity-fedora/issues/19) | Приоритет: P2 | Тип: тесты / производительность | Зависимости: `AUD-11` | Оценка: M | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Снижены накладные расходы `make test`, дублирующий boilerplate консолидирован в `tests/support.py`, хрупкие проверки приватных внутренностей и mega-тесты заменены поведенческими тестами.
- **Границы:** Менять только `tests/*` (`tests/support.py` и 5 тестовых модулей). Продакшн-код `antigravity-update` (`main()`, `build_parser()`) не менять (шаг 3, правило 19). Покрытие и все 97+ сценариев сохранить.
- **Доказательство (`f2acdc7`):** Инструментированный замер `unittest`: `test_shims_and_transition.py` занимает `489.1 мс` (`50.0%` из `843.6 мс`) из-за 11 запусков Python в `_write_stub_cli` (`L23-36`, ~25–30 мс каждый); `cli.build_parser()` вызывается 66 раз (`148.3 мс`); `TestUpstreamSmokeTestScript.setUp` (`L246-250`) пересобирает тарболы в каждом из 6 тестов. Дубли в 5 файлах: 35× `mock.patch.object(cli, "_refresh_desktop_caches")`, 2× `_fake_completed`, 5× сидинг вариантов, 4× сидинг `/proc` (расхождение `current/` в `test_day2_ux.py:44-48` vs `versions/` в остальных), 15+ роутеров, `FakeHTTPResponse` vs `FakeResponse`, `clone_dir`/`standalone_dir`. Хрупкость: `test_core_updater.py:1107-1129` (`argparse._actions`/`_SubParsersAction`), `test_day2_ux.py:439,712` (`systemd-run[:5]`/`[:6]`), `test_shims_and_transition.py:193` (grep `"snaplyze/antigravity-fedora"`), 6+ длинных stateful mega-тестов (~3622 строки тестов).
- **Производительность:**
  - *Путь и нагрузка:* полный прогон `python3 -B -m unittest discover -s tests` (97+ тестов).
  - *Инварианты:* проверяется весь внешний контракт (в т.ч. отдельный тест свежего `cli.build_parser()` и все 97+ сценариев).
  - *Базовый замер:* медиана `843.6 мс` (`test_shims_and_transition.py` `489.1 мс`, `build_parser()` `148.3 мс`).
  - *Целевой предел:* **цель не задана: нужно решение владельца**.
  - *Сравнение:* медианный wall-time `python3 -B -m unittest discover -s tests` в неизменяемом снимке (≥5 прогонов без нагрузки, правило 18).
  - *Удаляется:* 11 Python-подпроцессов шим-стабов, 5× повторная сборка фикстур-тарболов, избыточные пересоздания `build_parser()` в тестовом сьюте (кеш read-only парсера в `tests/support.py`), 35+ дублей фикстур/моков.
- **Решение:** Заменить `_write_stub_cli` на `#!/bin/sh` стаб; кешировать read-only парсер в `tests/support.py` (оставив `cli.build_parser()` и `antigravity-update:main()` нетронутыми); вынести сборку тарболов `TestUpstreamSmokeTestScript` в `setUpClass`/`lru_cache`; консолидировать `FakeResponse`, `fake_completed`, `hub_routes`/`ide_routes`, `seed_installed_variant`, `seed_running_pid` (`versions/<ver>/<bin>`), `isolate_desktop_caches=True` в `tests/support.py`; заменить инспекцию `argparse._*`, срезы `systemd-run[:N]` и grep по `REPO` на поведенческие проверки; разбить mega-тесты в `subTest`/методы. *Риски:* сохранить все 97+ граничных контрактов.
- **Приёмка:** Медиана `python3 -B -m unittest discover -s tests` сравнена до/после; `0` обращений к `argparse._*`; `0` ручных дублей `_refresh_desktop_caches`; все тесты зелёные.
- **Запись:** `DONE` | решение: POSIX `#!/bin/sh` стаб CLI и bash мок-`curl` в `tests/support.py`, кеш read-only парсера `get_cached_parser()` (с отдельным `TestFreshParserConstruction` без кеша и без правки `antigravity-update`), `lru_cache` и `setUpClass` тарболов, `isolate_desktop_caches=True` и консолидация фикстур/роутеров, поведенческие проверки `--help` и `_split_systemd_run` (0 `argparse._*`, 0 `systemd-run[:N]`, 0 source-grep `REPO`), разбиение mega-тестов | проверка: `make check` (`226` тестов, `0` Б stdout); снимки `git archive 7112b04` vs `AUD-16` (7 прогонов): полный сьют p50 `4237.2 -> 1839.6 ms` (`-56.6%`, `2.30x`), `test_shims_and_transition.py` p50 `2845.2 -> 797.9 ms` (`-72.0%`, `3.57x`) | далее: публикация и слияние PR | неудачи: нет.

#### AUD-20
Трекер: [#25](https://github.com/snaplyze/antigravity-fedora/issues/25) | Приоритет: P2 | Тип: CI | Зависимости: `AUD-06`, `AUD-11` | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** `.github/workflows/upstream-smoke-test.yml` фиксирует версию Python, не отменяет запланированный cron-запуск ручным `resolve_only` (правило 21), публикует `$GITHUB_STEP_SUMMARY` и открывает/обновляет/закрывает issue при сбое по расписанию.
- **Границы:** Менять только `.github/workflows/upstream-smoke-test.yml` и тесты workflow в `tests/test_workflows_and_smoke_test.py` (отделено от `AUD-13` для изоляции CI от `.github/scripts/upstream-smoke-test.py`). Таймаут `15 мин` (`AGENTS.md:21`) сохранить.
- **Доказательство (`f2acdc7`):** `.github/workflows/upstream-smoke-test.yml:18-38`: отсутствует `actions/setup-python`; `cancel-in-progress: true` отменяет `schedule` при ручном запуске `--resolve-only` (правило 21); не пишется `$GITHUB_STEP_SUMMARY`; нет авто-issue/уведомления при падении `schedule` (риск автоотключения cron через 60 дней).
- **Решение:** Добавить SHA-pinned `actions/setup-python`, разделить `concurrency` для `schedule` vs `resolve_only` (`cancel-in-progress: false`), писать `$GITHUB_STEP_SUMMARY`, добавить job-уведомитель (`needs: smoke-test`, `if: failure() && github.event_name == 'schedule'`, `permissions: issues: write`) для управления одним open issue `upstream-breakage` и авто-закрытия при успехе. *Риски:* проверить минимальность прав job-уведомителя и тесты workflow.
- **Приёмка:** Тесты workflow проверяют SHA-pin `setup-python`, раздельный `concurrency`, шаг summary и права/условия job-уведомителя; `make check` зелёный.
- **Запись:** `DONE` | решение: SHA-pinned `setup-python` (`3.14`), раздельный `concurrency` (`cancel-in-progress: false`), безусловная публикация `$GITHUB_STEP_SUMMARY` (`if: always()`), job `notify-schedule-failure` (`permissions: {issues: write}`, открытие/комментарий/автозакрытие `upstream-breakage` по `schedule`) и тесты workflow (PR `#32`, `1ce0d5c`) | проверка: `make check` (`151` тестов, `0` Б stdout), `shellcheck -s bash -S style` 0 замечаний, CI 6/6 + CodeQL `Analyze (actions)` SARIF `results=0` | далее: выполнено | неудачи: нет.

#### AUD-17
Трекер: [#20](https://github.com/snaplyze/antigravity-fedora/issues/20) | Приоритет: P3 | Тип: безопасность / данные | Зависимости: нет | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Локальные вызовы утилит отделяют опции через `--`, `--timeout > 0`, `Exec=` экранируется по Freedesktop Desktop Entry Spec, `ANTIGRAVITY_RELEASE_REPO` валидируется в `self_update`, а `save_config` строго требует `bool` (как `load_config`) и предупреждает о битом JSON.
- **Границы:** Менять только локальные вызовы/парсер `--timeout`, `render_desktop_entry`, валидацию `REPO` в `self_update`, `load_config`/`save_config` в `antigravity-update` и unit-тесты.
- **Доказательство (`f2acdc7`):** `notify-send` (`L1790, 1822`) и `_refresh_desktop_caches` (`L783, 790`: `update-desktop-database`, `gtk-update-icon-cache`) без `--`; `L2252` не проверяет `--timeout > 0`; `render_desktop_entry` (`L758, 770, 775`) подставляет `$HOME` в `Exec=` без запрета `\n`/`\r`/`\x00` и экранирования пробелов/`%` → `%%`/кавычек; `self_update:1417-1418` не валидирует `ANTIGRAVITY_RELEASE_REPO`; расхождение шага 5: `load_config:1495` требует `isinstance(value, bool)`, а `save_config:1502` делает `bool(config.get(...))` (`{"auto_update": "false"}` → `true`) без предупреждения о битом JSON в `stderr`.
- **Решение:** Добавить `--` в `notify-send` и утилиты кеша; проверять `timeout > 0` в `cmd_notify_wait`; ввести `_format_desktop_exec_arg(path: Path)` по спецификации Freedesktop; валидировать `ANTIGRAVITY_RELEASE_REPO` в `self_update`; проверять `isinstance(val, bool)` в `save_config` и предупреждать в `stderr` при битом `config.json`. *Риски:* проверить контракты существующих тестов `notify-send` и `Exec=`.
- **Приёмка:** Тесты на `$HOME` с пробелом/`%`/`\n`, `notify-wait --summary=--help`, `timeout <= 0`, невалидный `ANTIGRAVITY_RELEASE_REPO` и `save_config(paths, {"auto_update": "false"})` проходят.
- **Запись:** `DONE` | решение: `--` в `update-desktop-database`/`gtk-update-icon-cache`/`notify-send`, проверка `timeout > 0` (и не `bool`) в `cmd_notify_wait`, `_format_desktop_exec_arg` по Freedesktop Desktop Entry Spec, `_validate_release_repo` в `self_update`, строгий `isinstance(val, bool)` в `save_config` и предупреждение в `stderr` при битом `config.json` (PR `#33`, `d90b358`) | проверка: `make check` (`167` тестов, `0` Б stdout), round-trip проверка `GLib.KeyFile` + `GLib.shell_parse_argv`, CI 6/6 + CodeQL `Analyze (python)`/`Analyze (actions)` SARIF `results=0` | далее: выполнено | неудачи: нет.

#### AUD-18
Трекер: [#21](https://github.com/snaplyze/antigravity-fedora/issues/21) | Приоритет: P3 | Тип: производительность | Зависимости: нет | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Убраны двойные обходы `/proc`, лишний расчёт SHA-256 при `expected_sha256 is None`, глубокий DFS по `node_modules` в ASAR и лишнее удержание `package.tar.gz` на диске.
- **Границы:** Менять только `find_running_pids*`, `cmd_status`, `uninstall_variants`, `download_and_verify`, `install_or_update_variant`, `_find_asar_file`, опционально `timer_status` в `antigravity-update` и unit-тесты. Порог `500 MiB` (`MIN_FREE_BYTES`) и хеширование в `upstream-smoke-test.py` не трогать.
- **Доказательство (`f2acdc7`):** `L684-699, 1962-1964, 2121-2122`: `cmd_status` и `uninstall --both` сканируют `/proc` дважды через `Path.iterdir()`; `L498, 519, 1302`: `download_and_verify` считает SHA-256 для `app`, хотя `expected_sha256 is None` и возврат отбрасывается; `L556-569`: DFS в `_find_asar_file` может обходить `node_modules`; `archive_path` (`~204 MiB`) удаляется в `finally` (`L1337`) вместо сразу после `extract_tarball` (`L1310`); `timer_status:1643-1647` делает 2 вызова `systemctl`.
- **Производительность:**
  - *Путь и нагрузка:* скан `/proc` (`200–2000 PID`), загрузка ~`204 MiB` `App.tar.gz`, поиск `.asar`, `timer status`.
  - *Инварианты:* обязательная проверка SHA-256 при наличии эталонной суммы (`ide`, `upstream-smoke-test.py`); точный список запущенных PID обоих вариантов.
  - *Базовый замер:* в снимке `git archive`: `2× iterdir` `3.11 мс` (`200 PID`) / `29.83 мс` (`2000 PID`) vs `os.scandir` `0.40 мс` / `3.88 мс`; запись `50 MiB` с лишним `sha256` `52.84 мс` vs без него `25.94 мс`.
  - *Целевой предел:* **цель не задана: нужно решение владельца**.
  - *Сравнение:* микробенчмарк `/proc` (`200`/`2000 PID`), замер записи `50 MiB` и пикового диска во время `extract_tarball` на одном снимке без конкурирующей нагрузки.
  - *Удаляется:* повторный проход `/proc`, неиспользуемое хеширование при `expected_sha256 is None`, лишнее удержание архива на диске после распаковки, двойной вызов `systemctl` (при согласовании с тестами).
- **Решение:** Вынести `find_running_pids_by_variant` на `os.scandir` (сохранив `find_running_pids`); добавить `compute_sha256: bool = True` в `download_and_verify` (`compute_sha256=(release.sha256 is not None)` в `install_or_update_variant`); перевести `_find_asar_file` на BFS (`deque`); делать `archive_path.unlink(missing_ok=True)` сразу после `extract_tarball`; при согласовании с `test_day2_ux.py:274` объединить `timer_status` через `systemctl --user show`. *Риски:* минимальные.
- **Приёмка:** Тесты `TestRunningProcessDetection`, `TestIconExtraction`, `TestDownloadIntegrityAndStaging` зелёные; в снимке подтверждён пропуск расчёта `sha256` для `app`, раннее удаление архива и сравнение времени `cmd_status` по `/proc`.
- **Запись:** `DONE` | решение: однопроходный `find_running_pids_by_variant` на `os.scandir`, `compute_sha256` в `download_and_verify` (пропуск при `expected_sha256 is None` для `app`), BFS (`collections.deque`) в `_find_asar_file`, ранний `archive_path.unlink(missing_ok=True)` сразу после `extract_tarball`, единый `systemctl --user show` в `timer_status` (PR `#33`, `d90b358`) | проверка: `make check` (`167` тестов, `0` Б stdout), CI 6/6 + CodeQL `Analyze (python)`/`Analyze (actions)` SARIF `results=0`; снимки (`git archive`): `/proc` 200 PID `cmd_status` `6.203 -> 1.524 ms` (`-75.4%`), 2000 PID `56.479 -> 10.154 ms` (`-82.0%`); `download_and_verify` 50 MiB `70.98 -> 42.31 ms` (`-40.4%`) | далее: выполнено | неудачи: нет.

#### AUD-19
Трекер: [#22](https://github.com/snaplyze/antigravity-fedora/issues/22) | Приоритет: P3 | Тип: архитектура / сборка / качество кода | Зависимости: `AUD-01`, `AUD-04` | Оценка: S | Уверенность: высокая | Этап: Аудит 2026-12-02

- **Результат:** Удалены подтверждённый мёртвый код и дублирующие проверки без потери инвариантов, расширены правила `ruff` и настроена подсветка Python-diff для `antigravity-update`.
- **Границы:** Менять только перечисленные участки `antigravity-update`, `upstream-smoke-test.py:15`, `pyproject.toml`, `.gitattributes:8` и тесты. Правила `AGENTS.md` и внешнее поведение CLI сохраняются.
- **Доказательство (`f2acdc7`, AST-анализ и шаг 5):** Мёртвый код (`0` потребителей): `Paths.legacy_dir` (`L185-186`), fallback `xdg_config_home is None` (`L139, 229-231`), `cli_path is None` в `render_desktop_entry` (`L748, 750`), возвраты `require_https` (`L312`), `handle_legacy_system_cleanup` (`L939`), `launch_update_in_terminal` (`L1690`). Дубли проверок: `_extract_release_record:399-415` валидирует `VERSION_RE` трижды на неизменяемом JSON (оставить `_parse_release_entry`); `_update_legacy_desktop_icon:1015-1018` дважды читает `.desktop` (`_file_contains_legacy_marker` + `read_text` → проверять `LEGACY_MARKER in text`); `os.utime(desktop_file, None)` (`L802, 1025`) дублирует `mtime` от `atomic_write_bytes` + `os.replace`. Повторы: временный путь `f".{name}.{pid}.{token}.tmp"` (3 места) и условный `FileLock` (4 места). Конфиг: неиспользуемый `line-length = 120` при игноре `E501` (`pyproject.toml:2,7-8`), `ruff --select E,F,W,I,B,UP,SIM` находит `B905` (`L698`), `UP035` (`L30`, `upstream-smoke-test.py:15`), `SIM102` (`L736`); `.gitattributes:8` без `diff=python` для `antigravity-update`.
- **Решение:** Удалить мёртвый код и дубли проверок, вынести `_temp_sibling_path` / `_maybe_lock`, включить `B, UP, SIM` в `pyproject.toml` (исправив `B905`/`UP035`/`SIM102`) и добавить `diff=python` в `.gitattributes:8`. *Риски:* проверить контракты тестов перед правкой `launch_update_in_terminal` (`test_day2_ux.py:737`).
- **Приёмка:** `make check` и `git check-attr diff antigravity-update` (`python`) проходят.
- **Запись:** `DONE` | решение: удалены `Paths.legacy_dir`, `xdg_config_home is None`, `cli_path is None`, лишние возвраты `require_https`/`handle_legacy_system_cleanup`/`launch_update_in_terminal`, дубли проверок в `_extract_release_record`/`_update_legacy_desktop_icon` и лишние `os.utime`; вынесены `_temp_sibling_path` и `_maybe_lock`; в `pyproject.toml` убран неиспользуемый `line-length = 120` и включён `select = ["E", "F", "W", "I", "B", "UP", "SIM"]`; в `.gitattributes` добавлен `diff=python` | проверка: `make check` (`226` тестов, `0` Б stdout, `ruff` `E/F/W/I/B/UP/SIM` 0 замечаний), `git check-attr diff antigravity-update` -> `python` | далее: публикация и слияние PR | неудачи: нет.

---

## Гипотезы (Аудит 2026-12-02)

Неподтверждённые предположения (не переносятся в трекер и не становятся задачами до проверки/замера):

- **`HYP-01` (Произв. — `extract_tarball`):** `pigz -d` вместо gzip в `tar` на реальных ~204 MiB архивах. Факт на синтетике: `tarfile` (`filter="data"`) быстрее `tar -xzf` (`9.24` vs `13.61 мс` на `10 MiB`, `29.08` vs `36.84 мс` на `40 MiB`). *Проверка:* ≥3 замеров `tar -xzf`, `tarfile` и `pigz -dc | tar -xf -` на реальном `Antigravity.tar.gz` в снимке.
- **`HYP-02` (Произв. — холодный старт CLI `85.2 мс`):** Ленивый импорт `urllib`, `ssl`, `ast`, `struct`, `argparse` для `--version`/быстрых команд. *Проверка:* `python3 -X importtime ./antigravity-update --version` и сравнение в снимке.
- **`HYP-03` (Произв./UX — `nm-online`):** `antigravity-update:1668` `-t 5` задерживает `background-check` на 5с при работе офлайн. *Проверка:* `-t 5` vs `-t 0`/`-s` в offline namespace и после suspend (`Persistent=true`).
- **`HYP-04` (Данные/UX — потеря уведомления без daemon):** При отсутствии `org.freedesktop.Notifications` `systemd-run` даёт `0` и `cmd_background_check:1907-1914` фиксируют `last_notified`, хотя `notify-send` падает. *Проверка:* Fedora без daemon + `journalctl --user -u antigravity-notify.service`.
- **`HYP-05` (Данные/Миграции — legacy RPM на Atomic/Workstation):** `sudo rm -rf` из `find_legacy_system_paths` по `/usr/share/*` при установленных `antigravity2`/`antigravity2-ide` может дать `EROFS` на Silverblue или задеть БД RPM. *Проверка:* `rpm -ql antigravity2 antigravity2-ide` / VM Silverblue.
- **`HYP-06` (Безопасность/Произв. — `x-goog-hash` для `app`):** Верификация `crc32c=...` на `storage.googleapis.com` (заголовок подтверждён HEAD) при отсутствии SHA-256 у `app`. *Проверка:* замер стоимости CRC32C на ~204 MiB в снимке.
- **`HYP-07` (CI — fork PR в `codeql.yml`):** Корректность `github/codeql-action/analyze` (`security-events: write`) с read-only токеном внешнего форка. *Проверка:* тестовый fork PR и лог `CodeQL`.
- **`HYP-08` (Сборка — пининг `--require-hashes`):** Проверка отсутствия неучтённых транзитивных зависимостей у `PyYAML==6.0.4` и `ruff==0.17.6` перед `--no-deps --require-hashes`. *Проверка:* `pip download --dest /tmp/wheels -r requirements-dev.txt` + `pip hash` в чистом временном venv.

*(Закрыто в аудите: смена `DOWNLOAD_CHUNK_SIZE` `64→512 KiB` дала `<3%` на `50 MiB`; пропуск `antigravity-update` анализатором CodeQL опровергнут логом `46870274608`.)*

## Исправленные неточности документации (Аудит 2026-12-02)

Выполнено на коммите `8c69a9c` со статусом **описание исправлено** (без изменения поведения кода; в трекер не переносится):

1. **`D-01` [P1] (`docs/ARCHITECTURE.md`):** В `Background updates` `antigravity-update check` заменено на `antigravity-update background-check` (`L1542`).
2. **`D-02` [P2] (`README.md`):** Добавлены `ANTIGRAVITY_RELEASE_API_URL` (`self-update`), область действия `ANTIGRAVITY_RELEASE_REPO` и `ANTIGRAVITY_RELEASE_BASE_URL`, `XDG_DATA_HOME`/`XDG_CONFIG_HOME`/`XDG_STATE_HOME` и `x86_64`/`aarch64`.
3. **`D-03` [P2] (`docs/ARCHITECTURE.md`):** Из шага 3 `Install and update flow` удалено `and record the computed digest` (`L1302-1318`).
4. **`D-04` [P3] (`docs/ARCHITECTURE.md`):** В шаге 8 разделено удаление старых версий (после активации) и `staging/stage-*` (всегда в `finally`).
5. **`D-05` [P3] (`docs/ARCHITECTURE.md`):** В `Release flow` убрано противоречие с `Bootstrap shims` про загрузку `install.sh` vs локальный клон.
6. **`D-06` [P3] (`docs/RELEASING.md`):** В post-release dry-run добавлен сброс `XDG_*_HOME` (`env -u ...`) (`L150-161`).
7. **`D-07` [P3] (`docs/ARCHITECTURE.md`, `CONTRIBUTING.md`):** Уточнены `tar`/`python3` (`docs/ARCHITECTURE.md`) и `make` (`CONTRIBUTING.md`).
