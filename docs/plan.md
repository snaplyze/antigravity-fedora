# План проекта

Трекер: GitHub Issues (`snaplyze/antigravity-fedora`), веха этапа — `Аудит 2026-12-02` | Последняя сверка с трекером: `2026-12-02T14:55:11+03:00`

---

## Аудит 2026-12-02

- **Дата аудита:** `2026-12-02`
- **Исходный коммит:** `f2acdc78fa789b46ca917b5d13c03579d194511b` (`main`)
- **Видимость репозитория и трекера:** публичный (`PUBLIC`, `hasIssuesEnabled: true`, `squashMergeAllowed: true`, branch protection и rulesets отсутствуют)
- **Веха трекера:** `Аудит 2026-12-02` ([#1](https://github.com/snaplyze/antigravity-fedora/milestone/1))
- **Ограничение раскрытия (правило 14):** В соответствии с правилом 14 (публичный репозиторий и трекер) 3 подтверждённые неустранённые уязвимости уровня `P1` не включены в публичный план и трекер; их полные доказательства, решения и критерии приёмки переданы владельцу напрямую в итоге аудита.

### Охват и статус областей

- **Назначение и пользователи:** неофициальный user-local установщик и автообновлятор **Antigravity 2.0** (`app`, алиас `agent`) и **Antigravity IDE** (`ide`) для пользователей Fedora (Workstation и Atomic — Silverblue/Kinoite), устанавливающий приложения и лаунчеры в `~/.local` без `sudo`, RPM и `rpm-ostree`.
- **Ключевые сценарии:** первичная установка (`install.sh` / `antigravity-update install`), обновление (`update`, фоновый `background-check` с `notify-wait` и opt-in `auto_update`), проверка версий (`check`, `status`), самообновление CLI (`self-update`), управление таймером и конфигом (`timer`, `config`), легаси-миграция (`/opt`, RPM, Antigravity 1.x `-legacy`), удаление (`uninstall.sh` / `antigravity-update uninstall`), ежедневная дымовая проверка апстрима (`.github/scripts/upstream-smoke-test.py`).
- **Проверенные команды и базовые замеры (в изолированном снимке `git archive HEAD` + локальный GitHub API / read-only апстрим):**
  - `python3 -B -m unittest discover -s tests` (97 тестов): медиана `843.6 мс` (`test_shims_and_transition.py` ≈ 50%); в чистом `git archive` без `.git` падает только `test_read_only_workspace_guarantee` (`git status` exit `128`).
  - `ruff check --no-cache .`: `9.4 мс` (`antigravity-update` пропускается из-за отсутствия `.py`); `ruff check --no-cache antigravity-update`: `10.8 мс` (`0` ошибок); `shellcheck -S warning install.sh uninstall.sh`: `69.1 мс`.
  - `./antigravity-update --version`: `85.2 мс`, Max RSS `28.6 MiB`.
  - Скан `/proc` (`2× find_running_pids` vs `1× os.scandir`): `200 PID` — `3.11 мс` vs `0.40 мс` (`7.77×`), `2000 PID` — `29.83 мс` vs `3.88 мс` (`7.69×`).
  - Распаковка синтетического `.tar.gz` (`tar -xzf` vs `tarfile` `filter="data"`): `10 MiB` — `13.61 мс` vs `9.24 мс`; `40 MiB` — `36.84 мс` vs `29.08 мс`.
  - Потоковая запись + `sha256` (`dl_write`): смена чанка `64 KiB → 512 KiB` на `50 MiB` даёт `<3%` (`52.84 → 51.40 мс`); пропуск неиспользуемого `sha256` ускоряет локальный шаг вдвое (`52.84 → 25.94 мс` на `50 MiB`, `10.46 → 5.16 мс` на `10 MiB`).
  - CodeQL (run `46870274608`) извлекает и анализирует `antigravity-update` (`1113 мс`); релиз `v0.1.0` (`Latest`) соответствует SHA-256 тега `v0.1.0`; живой апстрим: `HUB_RELEASES` (57 записей, 0 дублей, `Content-Length: 214070235`, `x-goog-hash: crc32c=...`), `IDE_RELEASES` (11 записей, 0 дублей), `IDE_UPDATE_API_TMPL` (`productVersion: "1.107.0"` — версия VS Code, версия IDE в сегменте `url`).

| Область | Статус | Что проверено |
|---|---|---|
| Архитектура | проверено | Весь `antigravity-update` (2456 строк), `install.sh`, `uninstall.sh`, `upstream-smoke-test.py`, AST-анализ потребителей и дублирующих проверок |
| Безопасность | проверено | Границы доверия, сеть/HTTP, ФС, CLI-аргументы, CI/CD, логи CodeQL; 3 приватные уязвимости P1 переданы владельцу отдельно |
| Данные | проверено | Каталоги `~/.local`, `~/.config`, `~/.local/state`, `FileLock`, атомарность свопа/отката, версии, миграции, удаление |
| Производительность | проверено | Разделение продукт / runtime checks / тесты и CI + замеры в снимке `git archive` (200/2000 PID, 10/40 MiB tar, 10/50 MiB поток) |
| Тесты | проверено | Все 5 модулей (97 тестов), `trace`-покрытие, поведение в `git archive` без `.git` и с отсутствующим `PyYAML` |
| Сборка и доставка | проверено | `Makefile`, `pyproject.toml`, `requirements-dev.txt`, `.editorconfig`, `.gitattributes`, `.gitignore`, 4 workflow, `dependabot.yml`, `CODEOWNERS`, релиз `v0.1.0`, GitHub API |
| Документация | проверено | Все 11 документов и шаблонов против кода; 7 неточностей исправлены сразу (`D-01`–`D-07`), 6 неточностей/противоречий включены в задачи плана (`AUD-01`, `AUD-06`, `AUD-07`, `AUD-14`) |

---

### Исполнимая очередь исправлений (`Аудит 2026-12-02`)

| ID | Приоритет | Область / Тип | Зависимости | Оценка | Трекер | Краткая суть |
|---|---|---|---|---|---|---|
| `AUD-01` | P1 | Сборка / Документация | — | S | [#4](https://github.com/snaplyze/antigravity-fedora/issues/4) | Включить `antigravity-update` в `ruff`, `py_compile` в `Makefile`, ужесточить `shellcheck`, синхронизировать CI/доки |
| `AUD-02` | P1 | Данные / Архитектура | — | S | [#5](https://github.com/snaplyze/antigravity-fedora/issues/5) | Починить гонку `FileLock` при `_cleanup_state_dir`, добавить `FileLock` в `timer`/`config`/установку таймера |
| `AUD-03` | P1 | Данные / Безопасность | `AUD-02` | M | [#6](https://github.com/snaplyze/antigravity-fedora/issues/6) | Атомарный откат `_swap_versioned_bundle`, `BaseException`, `O_EXCL` + `fsync`, `SIGTERM`/`SIGHUP`, очистка осиротевших `staging/stage-*` |
| `AUD-04` | P1 | Данные / Архитектура | — | M | [#7](https://github.com/snaplyze/antigravity-fedora/issues/7) | Сверка версий IDE между эндпоинтами, удаление мёртвых полей `ReleaseInfo`, semver-сравнение (запрет даунгрейда), контракт `update --mode` |
| `AUD-05` | P1 | Данные / Архитектура | `AUD-02` | M | [#8](https://github.com/snaplyze/antigravity-fedora/issues/8) | Консистентность `uninstall`: запрет `--self` при втором варианте, порядок `sudo`, реальный предикат установки, `--purge` конфига, Fedora Atomic |
| `AUD-06` | P1 | Безопасность / Доставка | `AUD-11` | M | [#9](https://github.com/snaplyze/antigravity-fedora/issues/9) | SHA-пининг Actions, `persist-credentials: false`, `--require-hashes`, двухджобный draft-first `release.yml`, доставка `install.sh` из релиза |
| `AUD-07` | P1 | Безопасность / Доставка | — | M | [#10](https://github.com/snaplyze/antigravity-fedora/issues/10) | HTTPS-only/таймауты и устранение TOCTOU двух `curl` в `install.sh`/`uninstall.sh`, `mktemp` для `STAGE_CLI`, исправление флагов/help |
| `AUD-08` | P2 | Данные / Производительность | `AUD-04` | M | [#11](https://github.com/snaplyze/antigravity-fedora/issues/11) | Устранение TOCTOU по `installed` в `background-check`/`update`, передача `ReleaseInfo`, пропуск лишнего `IDE_UPDATE_API_TMPL`, параллелизм, кеш `SSLContext` |
| `AUD-09` | P2 | Данные / Архитектура | `AUD-02`, `AUD-03` | S | [#12](https://github.com/snaplyze/antigravity-fedora/issues/12) | Закрыть TOCTOU процессов для non-TTY/интерактивного режима, не удалять каталоги запущенных версий, не включать таймер при отмене |
| `AUD-10` | P2 | Безопасность / Данные | — | S | [#13](https://github.com/snaplyze/antigravity-fedora/issues/13) | Ограниченные чтения HTTP (`_read_bounded`, `max_bytes`, прерывание сверх `Content-Length`), ASCII/длина версий, перехват ошибок чтения/записи |
| `AUD-11` | P2 | Тесты / Сборка | — | M | [#14](https://github.com/snaplyze/antigravity-fedora/issues/14) | Семантические тесты workflow, запрет тихого skip без `PyYAML`, `tests/__init__.py` + `tests/support.py`, изоляция среды и `git archive` |
| `AUD-12` | P2 | Тесты | `AUD-11` | M | [#15](https://github.com/snaplyze/antigravity-fedora/issues/15) | Закрытие пробелов покрытия: откат, `.tmp`, ошибки архива/ASAR/IDE-иконки, `main(["self-update"])`, `resolve_custom_url`, `Paths.from_env`, shims, Day-2 |
| `AUD-13` | P2 | Производительность / CI | `AUD-06`, `AUD-11` | M | [#16](https://github.com/snaplyze/antigravity-fedora/issues/16) | Безопасность и параллелизм `upstream-smoke-test.py` (HTTPS-редиректы, проверка бинарника, −2 запроса, 2 потока) + алерты и `setup-python` в workflow |
| `AUD-14` | P2 | Производительность / CI | `AUD-11` | S | [#17](https://github.com/snaplyze/antigravity-fedora/issues/17) | `cache: 'pip'`, разделение `ruff`/`PyYAML` в `ci.yml`, не отменять `main`, `dependabot.yml` (`chore`, `cooldown`, `groups`) и тесты |
| `AUD-15` | P2 | Производительность | `AUD-02` | M | [#18](https://github.com/snaplyze/antigravity-fedora/issues/18) | Батчинг `_refresh_desktop_caches` и `rpm -q`, идемпотентный `install_timer`, лёгкая обёртка `notify-wait` без 28.6 MiB Python RSS |
| `AUD-16` | P2 | Тесты / Производительность | `AUD-11` | M | [#19](https://github.com/snaplyze/antigravity-fedora/issues/19) | Ускорение `make test` >2× (`sh`-стаб в `test_shims_and_transition.py`, кеш парсера/тарболов), консолидация 35 моков и отказ от приватных API в тестах |
| `AUD-17` | P3 | Безопасность / Данные | — | S | [#20](https://github.com/snaplyze/antigravity-fedora/issues/20) | Разделители `--` в `notify-send`/кеше, экранирование `Exec=` в `.desktop`, валидация `ANTIGRAVITY_RELEASE_REPO`, строгие типы в `save_config` |
| `AUD-18` | P3 | Производительность | — | S | [#21](https://github.com/snaplyze/antigravity-fedora/issues/21) | Однопроходный `os.scandir` по `/proc` (~7.7×), пропуск неиспользуемого `sha256` для `app` (−50%), BFS в ASAR, ранний `unlink` архива |
| `AUD-19` | P3 | Архитектура / Сборка | `AUD-01`, `AUD-04` | S | [#22](https://github.com/snaplyze/antigravity-fedora/issues/22) | Удаление мёртвого кода (`Paths.legacy_dir`, fallback-веток, игнорируемых возвратов), устранение дублирующих проверок, расширение `ruff` и `.gitattributes` |

---

### Карточки задач плана

#### AUD-01
- **ID:** `AUD-01`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#4](https://github.com/snaplyze/antigravity-fedora/issues/4)
- **Тип:** сборка / документация
- **Приоритет:** `P1` — 100% продакшн-кода CLI (`antigravity-update`, 2456 строк) полностью выпадает из `ruff check .` во всех гейтах, локальный `make check` расходится с CI, а `shellcheck -S warning` пропускает опасные ошибки word splitting.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** `ruff check .` инспектирует `antigravity-update`, `make check` полностью воспроизводит шаги CI (`py_compile` + `ruff` + усиленный `shellcheck` + `bash -n` + `unittest`), а `CONTRIBUTING.md`, `docs/RELEASING.md` и `AGENTS.md` (с учётом P-06) согласованы с `Makefile` и workflow.
- **Доказательство:**
  - `pyproject.toml:1-8` не содержит `extend-include = ["antigravity-update"]`; `ruff check --show-files .` возвращает только 7 `.py`/`pyproject.toml` файлов без `antigravity-update` (`antigravity-update` проверяется только при явном `ruff check antigravity-update`, `10.8 мс`).
  - `Makefile:5-11` не вызывает `python3 -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py`, хотя это обязательный шаг в `.github/workflows/ci.yml:39` и `.github/workflows/release.yml:59` (расхождение задокументировано также в `CONTRIBUTING.md:36-39`, `docs/RELEASING.md:26,44`, `.github/PULL_REQUEST_TEMPLATE.md:22,28`, `AGENTS.md:8-10`).
  - `Makefile:7`, `ci.yml:67`, `release.yml:62` используют `shellcheck -S warning`, который пропускает `SC2086` (проверено локально на `rm -rf $foo` -> exit `0`), хотя `install.sh` и `uninstall.sh` уже проходят `shellcheck -S info` / `-S style` с `0` замечаний.
  - `AGENTS.md:8,9,12`: строка 9 называет `.github/scripts/upstream-smoke-test.py` «скриптом без `.py`», а строка 12 опускает явную проверку `python3` в `install.sh:49`/`uninstall.sh:38` и внешний `tar` в `antigravity-update:539`.
- **Влияние:** Ошибки `F`/`E`/`W`/`I` (включая `F821`, `F841`) в `antigravity-update` и ошибки `SC2086` в shell-скриптах не ловятся ни локально, ни в CI и релизах.
- **Решение:**
  1. Добавить `extend-include = ["antigravity-update"]` в `[tool.ruff]` в `pyproject.toml`.
  2. Добавить `$(PYTHON) -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py` (с `PYTHON ?= python3`) в `Makefile`, поднять `shellcheck` с `-S warning` до `-S info` (или `-S style`) в `Makefile`, `ci.yml`, `release.yml`, `CONTRIBUTING.md` и `tests/test_workflows_and_smoke_test.py`.
  3. Вызывать `make lint` / `make test` из `ci.yml` и `release.yml` (либо проверять эквивалентность в тестах) и актуализировать формулировки в `CONTRIBUTING.md:11-13,36-39`, `docs/RELEASING.md:26,44`, `AGENTS.md:8-12`.
  - *Трудоёмкость:* `S`. *Риски:* минимальные (текущий `antigravity-update` уже чист по `ruff`, `install.sh`/`uninstall.sh` чисты по `shellcheck -S info`).
- **Приёмка:**
  - `ruff check --show-files .` включает `antigravity-update`;
  - преднамеренный неиспользуемый импорт в `antigravity-update` и некавыченная переменная в `install.sh` проваливают `make lint`;
  - `make check` и регрессионный тест в `tests/test_workflows_and_smoke_test.py` проходят.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять в работу как первоочередную задачу P1 | выводы неудачных попыток: нет.

---

#### AUD-02
- **ID:** `AUD-02`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#5](https://github.com/snaplyze/antigravity-fedora/issues/5)
- **Тип:** данные / архитектура
- **Приоритет:** `P1` — нарушает инвариант взаимного исключения `FileLock` при параллельных операциях и допускает lost-update в `config.json`.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** `FileLock` сохраняет строгое взаимное исключение при удалении `state_dir` в `uninstall`, ошибки прав на lock преобразуются в `UpdaterError`, а все мутации `config.json` и systemd-таймера сериализуются через `FileLock`.
- **Доказательство:**
  - `antigravity-update:265-278` (`FileLock.__enter__`), `2047-2055` (`_cleanup_state_dir`), `2431-2447` (`main` -> `uninstall`): `_cleanup_state_dir` вызывается на `L2446` **после** освобождения `flock` (`L2444`) и удаляет `update.lock` и `state_dir`. Если процесс B уже взял `flock` на старом inode #1, процесс C пересоздаёт `update.lock` (inode #2) и входит в критическую секцию одновременно с B. Кроме того, `L266-267` не оборачивают `mkdir`/`os.open` в `try/except OSError`.
  - `antigravity-update:1981-2017` (`cmd_timer`, `cmd_config`) выполняют read-modify-write на `config.json` без `FileLock`; `main:2389-2394` вызывает `install_timer` вне `with lock_ctx:`.
- **Влияние:** Параллельные `install`/`update`/`uninstall` могут одновременно изменять `versions/`, `current`, `bin_link` и ломать установку; параллельные `timer` и `config` перезаписывают настройки друг друга.
- **Решение:**
  1. В `FileLock.__enter__` после `flock` проверять `(st_dev, st_ino)` через `os.fstat(fd)` vs `os.stat(self.lock_path)` (с повтором при гонке пересоздания) и оборачивать `mkdir`/`os.open` в `UpdaterError`.
  2. Удалять `state.json` внутри критической секции `uninstall_variants`, а удаление `update.lock` и `rmdir(state_dir)` выполнять в `FileLock.__exit__` (по флагу `remove_on_exit`) до `os.close(fd)`.
  3. Брать `FileLock` в мутирующих ветках `cmd_timer` (`enable`/`disable`), `cmd_config` (`auto_update is not None`) и перенести проверку/установку таймера в `main("install")` внутрь `with lock_ctx:`.
  - *Трудоёмкость:* `S`. *Риски:* минимальные; read-only `timer status` и `config --show` не должны создавать `update.lock`.
- **Приёмка:**
  - Юнит-тесты: гонка переоткрытия при удалённом inode `lock_path` даёт `LockError` вместо двойного входа; `cmd_timer("enable")` / `cmd_config("--auto-update on")` при занятом `FileLock` падают с `LockError`; `uninstall` последнего варианта по-прежнему удаляет `state_dir`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять в работу как базовый фикс блокировок | выводы неудачных попыток: нет.

---

#### AUD-03
- **ID:** `AUD-03`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#6](https://github.com/snaplyze/antigravity-fedora/issues/6)
- **Тип:** данные / архитектура / безопасность
- **Приоритет:** `P1` — нарушает инвариант атомарной замены и отката при сбоях, допускает постоянную утечку до ~1 GiB на каждый прерванный запуск в `staging/` и краткое окно открытых прав на `0600`-файлах.
- **Уверенность:** высокая
- **Зависимости:** `AUD-02`
- **Результат:** При любом сбое (включая `OSError` после `os.rename`, `KeyboardInterrupt`, `SIGTERM`/`SIGHUP`, сбой питания) установка либо чисто завершается, либо полностью откатывается к предыдущему состоянию без осиротевших `.bak`/`stage-*`/`.tmp`.
- **Доказательство:**
  - `antigravity-update:1195-1209` (`_swap_versioned_bundle`): при `--force` (`target_dir.exists()`) `L1197` переименовывает `target_dir` в `.bak-*` (окно битой ссылки `current`). Если `L1200` (`os.rename(extracted_dir, target_dir)`) прошёл, а `L1201`/`L1202` (`atomic_symlink`) упал, условие `not target_dir.exists()` на `L1207` ложно — откат не срабатывает, `.bak-*` остаётся. Битый симлинк в `target_dir` не ловится `target_dir.exists()`.
  - `antigravity-update:1332-1335` (`install_or_update_variant`): `current` и `version.txt` уже переключены на новую версию до `icon_path` (`L1333`) и `write_desktop_integration` (`L1334`); при ошибке там следующий `update` видит совпадение версий и никогда не завершает интеграцию.
  - `antigravity-update:650, 661, 1206`: перехват `except Exception:` пропускает `KeyboardInterrupt`.
  - `antigravity-update:1318, 513-520, 1457-1471`: `version.txt` и загружаемый CLI в `self_update` пишутся без `os.fsync()`.
  - `antigravity-update:644-648` (`atomic_write_bytes`): создаёт временный файл с правами по `umask` и только потом вызывает `os.chmod(tmp_path, mode)` (`0o600` для `config.json`/`state.json`), без `O_EXCL`.
  - `antigravity-update:1295-1337, 1452-1473`: нет обработчиков `SIGTERM`/`SIGHUP` и очистки старых `staging/stage-*` / `.tmp` `self_update` при следующем запуске под `FileLock`.
- **Влияние:** Поломка установленного варианта при сбое `--force` или записи иконки/`.desktop`, утечка сотен мегабайт в `staging/` с последующим отказом `MIN_FREE_BYTES`, риск 0-байтных `version.txt`/CLI при отключении питания.
- **Решение:**
  1. В `_swap_versioned_bundle`: проверять `_path_exists(target_dir)`, сохранять прежние цели `current_link`/`bin_link`, откатывать ссылки и восстанавливать `backup_dir -> target_dir` даже после `os.rename`, а также откатывать своп при сбое записи `icon_path`/`write_desktop_integration` (либо записывать/готовить иконку с откатом при сбое).
  2. В `atomic_write_bytes`, `atomic_symlink` и `_swap_versioned_bundle` ловить `BaseException`; в `atomic_write_bytes` открывать временный файл через `os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)` + `os.fchmod(fd, mode)` + `os.fsync(fd)`.
  3. Записывать `version.txt` через `atomic_write_bytes` и делать `fsync` перед `os.replace` в `self_update`.
  4. В `main()` переводить `SIGTERM`/`SIGHUP` в `SystemExit(128 + sig)`; под `FileLock` зачищать старые `stage-*` до `check_disk_space` и старые `.tmp` `self_update`.
  - *Трудоёмкость:* `M`. *Риски:* умеренные; проверить сохранение контракта `list(staging_dir.iterdir()) == []` в тестах `TestDownloadIntegrityAndStaging`.
- **Приёмка:**
  - Офлайн-тесты на сбой `atomic_symlink` при `--force`, сбой записи иконки/`.desktop`, `KeyboardInterrupt` в `atomic_write_bytes`/`_swap_versioned_bundle`, предварительные осиротевшие `stage-stale/` (удаляются до `check_disk_space`), `SIGTERM` при установке, `mode=0o600` при `umask=0o022` и вызов `os.fsync` в `self_update`/`version.txt`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: выполнить после `AUD-02` | выводы неудачных попыток: нет.

---

#### AUD-04
- **ID:** `AUD-04`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#7](https://github.com/snaplyze/antigravity-fedora/issues/7)
- **Тип:** данные / архитектура
- **Приоритет:** `P1` — тихое рассогласование версий IDE блокирует дальнейшие обновления, а строковое сравнение `!=` допускает нежелательный даунгрейд.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** Версии IDE согласованы между `IDE_RELEASES_URL` и `IDE_UPDATE_API_TMPL` с учётом реального формата API, сравнение версий строго использует `version_key` (даунгрейд только с `--force`), убраны мёртвые поля `ReleaseInfo` и лишний `execution_id` для IDE, а контракт `update --mode <variant>` однозначен.
- **Доказательство:**
  - `antigravity-update:434-458` (`resolve_upstream("ide")`): берёт `version` из `IDE_RELEASES_URL`, а `url` и `sha256hash` — из `IDE_UPDATE_API_TMPL` без сверки (при рассинхронизации кэша запишет новую версию в `version.txt` для старого бинарника). Проверка живого `IDE_UPDATE_API_TMPL` показала: `productVersion="1.107.0"` является версией VS Code, а версия IDE (`2.9.0-4671306730438656`) находится в сегменте пути `url`.
  - `antigravity-update:127,131,415-417`: `ReleaseInfo.variant` и `ReleaseInfo.execution_id` имеют `0` чтений во всём репозитории (AST-анализ), но `_extract_release_record` роняет `resolve_upstream("ide")` при отсутствии числового `execution_id`.
  - `antigravity-update:407`: `max(valid_entries, ...)` не делает tie-break по `int(execution_id)` при одинаковой `version`.
  - `antigravity-update:1246, 1871, 1937` сравнивают версии как `==`/`!=` вместо `version_key` (в отличие от `self_update:1431`), что при откате апстрима или `"custom"`-сборке делает тихий даунгрейд.
  - `antigravity-update:466` (`resolve_custom_url`): `VERSION_RE.search(quoted)` захватывает IPv4-хосты (`https://10.0.0.1/...` -> `"10.0.0"`).
  - `antigravity-update:2213, 2397-2406`: `update --mode all` пропускает неустановленные варианты, а `update --mode <variant>` молча устанавливает отсутствующий вариант без настройки таймера.
- **Влияние:** Залипание устаревшей IDE под видом новой версии, ломкость IDE при изменении лишнего `execution_id`, тихий даунгрейд и неоднозначность CLI `update`.
- **Решение:**
  1. В `resolve_upstream("ide")`: ввести `require_exec_id=False` в `_extract_release_record`; если в пути `urlsplit(quoted_url).path` встречаются семантические версии (`VERSION_RE`), требовать совпадения с `ver` из `IDE_RELEASES_URL` (НЕ проверять `productVersion`, так как это версия базового VS Code!). Удалить неиспользуемые поля `variant` и `execution_id` из `ReleaseInfo`.
  2. Выбрать в `_extract_release_record` максимум по `(version_key(ver), int(exec_id))` (для `app`); использовать `.removeprefix("v")` вместо `.lstrip("v")` в `version_key`.
  3. Унифицировать проверку обновлений через helper `is_update_available(installed_ver, latest_ver)` на основе `version_key` (для `installed_ver == "custom"` — не перезаписывать без `--force`).
  4. В `resolve_custom_url` искать версию только в `urlsplit(quoted).path`.
  5. В `main("update")` проверять наличие варианта внутри `FileLock` и для неустановленного `--mode <variant>` выходить с информативным сообщением/подсказкой `install --mode <variant>` без установки.
  - *Трудоёмкость:* `M`. *Риски:* проверить, что все тесты `TestUpstreamResolution` используют валидные URL или не противоречат проверке сегмента пути `url`.
- **Приёмка:**
  - Тесты: рассинхрон `IDE_RELEASES_URL` (`2.10.0`) и `url` (`2.9.0-...`) бросает `UpdaterError`; `IDE_RELEASES_URL` без `execution_id` проходит (и `productVersion="1.107.0"` в `IDE_UPDATE_API_TMPL` не вызывает ложного срабатывания); `2.10.0` vs `2.9.0` не делает даунгрейд; tie-break `execution_id` `100` vs `200` выбирает `200`; `https://10.0.0.1/Antigravity.tar.gz` даёт `"custom"`; `update --mode ide` без установленного `ide` не качает архив.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: запланировать в первую очередь P1 | выводы неудачных попыток: нет.

---

#### AUD-05
- **ID:** `AUD-05`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#8](https://github.com/snaplyze/antigravity-fedora/issues/8)
- **Тип:** данные / архитектура
- **Приоритет:** `P1` — оставляет сломанный systemd-таймер (`203/EXEC`), активные службы и мусорные файлы после сбоя `sudo`, частичного `--self` или неудачной первой установки второго варианта.
- **Уверенность:** высокая
- **Зависимости:** `AUD-02`
- **Результат:** `uninstall` всегда оставляет систему в согласованном состоянии, корректно определяет установленные варианты, безопасно обрабатывает сбои `sudo` и read-only `/usr` на Fedora Atomic, и полностью очищает артефакты обновлятора при `--purge`.
- **Доказательство:**
  - `antigravity-update:2171-2188` (`uninstall_variants`): при установленных `app` + `ide` вызов `uninstall --app --self` оставляет таймер и `ide` (так как `any_remaining=True`), но удаляет `~/.local/bin/antigravity-update`.
  - `antigravity-update:2155-2172`: `handle_legacy_system_cleanup(..., fail_on_error=True)` запускается **до** `uninstall_timer`, `--self` и `_cleanup_state_dir` (`main:2446`) — провал `sudo` (или `EROFS` на Fedora Atomic для RPM-файлов в `/usr/share/*`, причём `report_legacy_rpm` в `uninstall_variants` не вызывается) прерывает локальную очистку.
  - `antigravity-update:832-840` (`_has_any_installed_variant`): проверяет `_path_exists(paths.variant_root(key))`; после сбоя первой установки второго варианта остаётся пустой `variant_root(key)/staging/`, из-за чего удаление первого варианта пропускает `uninstall_timer`, `_cleanup_state_dir` и удаление общего pixmap.
  - `antigravity-update:2235-2241`: `--purge` является синонимом `--self` и никогда не удаляет `~/.config/antigravity-update/config.json` (из-за чего `auto_update: true` сохраняется после переустановки) и не останавливает активный `antigravity-notify.service`.
- **Влияние:** Падающие юниты systemd, сохранённое `auto_update: true` после `--purge`, невозможная полная очистка при сбое `sudo`/Atomic RPM.
- **Решение:**
  1. Запретить `uninstall --self`/`--purge`, когда `any_remaining=True` (явная ошибка до начала удаления).
  2. Выполнять локальный teardown (`uninstall_timer`, остановку `antigravity-notify.service`, удаление `cli_bin_path` и `~/.config/antigravity-update/config.json` при `--self`/`--purge` с сохранением `~/.config/Antigravity/`, очистку `state.json`) **до** `handle_legacy_system_cleanup`, сохраняя ошибку `sudo` и выбрасывая её в конце (чтобы возвращался `rc=1` при очищенном локальном состоянии).
  3. Заменить проверку в `_has_any_installed_variant` на единый предикат реальной установки (`get_installed_version(key, paths)[0] is not None or _path_exists(paths.current_link(key))` + `legacy_user_dirs`) и при `not any_remaining` подчищать пустые `staging/`/`variant_root/` перед `app_data_root.rmdir()`.
  4. Вызывать `report_legacy_rpm` в `uninstall_variants` и не передавать в `sudo rm -rf` read-only `/usr`-пути на Fedora Atomic / пути, принадлежащие RPM (`rpm -qf`), рекомендуя `rpm-ostree uninstall` / `sudo dnf remove`.
  - *Трудоёмкость:* `M`. *Риски:* проверить сохранение всех ожиданий в `tests/test_uninstall_and_migrations.py` (`rc=1` при провале `sudo`, нетронутость `~/.config/Antigravity/`).
- **Приёмка:**
  - Тесты: `uninstall --app --self` при живом `ide` даёт `rc=1` без удаления CLI/таймера; провал `sudo` на последнем варианте очищает таймер/`state_dir`/CLI (при `--self`) и возвращает `rc=1`; падающий `install --mode ide` (пустой `ide/staging/`) не мешает zero-variant teardown при `uninstall --app`; `uninstall --both --purge` удаляет `config.json` обновлятора, не трогая `~/.config/Antigravity/`; сценарий Fedora Atomic + legacy RPM не пытается делать `sudo rm -rf` по `/usr`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: выполнить после `AUD-02` | выводы неудачных попыток: нет.

---

#### AUD-06
- **ID:** `AUD-06`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#9](https://github.com/snaplyze/antigravity-fedora/issues/9)
- **Тип:** безопасность / сборка и доставка / документация
- **Приоритет:** `P1` — прямая экспозиция цепочки поставок релизов (`release.yml` с `contents: write`, мутабельные теги Actions, `pip` без хешей, доставка `install.sh` из незащищённой ветки `main` вопреки `docs/ARCHITECTURE.md`) и риск неатомарной публикации `latest`.
- **Уверенность:** высокая
- **Зависимости:** `AUD-11` (сначала нужно ослабить жёсткие строковые проверки в `tests/test_workflows_and_smoke_test.py`)
- **Результат:** Все workflow закреплены по SHA с минимальными правами, зависимости `pip` проверяются по хешам, `release.yml` публикует релиз атомарно через draft-first с валидацией матрицы Python, `main` и `CHANGELOG.md`, `install.sh` доставляется из релиза с хешем в `SHA256SUMS`, а владелец включает защиту веток/тегов в GitHub.
- **Доказательство:**
  - `.github/workflows/{ci,codeql,release,upstream-smoke-test}.yml`: все 10 `uses:` закреплены на мутабельные `@v7`/`@v4` вместо 40-символьных commit SHA; у всех `actions/checkout` отсутствует `persist-credentials: false`.
  - `.github/workflows/release.yml:8-9,16-81`: top-level `permissions: contents: write` выдан единственному job, который ставит `pip install -r requirements-dev.txt` (без `--require-hashes`, `requirements-dev.txt:1-2` без хешей) и запускает тесты только на Python `3.14`; публикация сразу идёт без `--draft` (при частичном сбое остаётся неполный `latest` без `SHA256SUMS`, повтор неидемпотентен), `concurrency` не сериализует разные теги, нет проверки принадлежности тега `origin/main` и наличия секции в `CHANGELOG.md`.
  - `.github/workflows/codeql.yml:12-15,33`: `permissions` на уровне workflow, не анализируются `actions`.
  - `README.md:34` и `docs/RELEASING.md:59` запускают `install.sh` из мутабельной ветки `main` (`raw.githubusercontent.com`), при этом `branch protection = 404`, `rulesets = []`, а `release.yml` не прикладывает `install.sh` в релизные ассеты и `SHA256SUMS`.
- **Влияние:** Компрометация стороннего Action/PyPI-пакета или прямой push в `main` напрямую бьёт по всем пользователям; сбой в `release.yml` ломает `releases/latest`.
- **Решение:**
  1. Закрепить все `uses:` на 40-символьные SHA (с комментарием версии) и добавить `with: persist-credentials: false` на каждый `actions/checkout`.
  2. Добавить `--hash=sha256:...` в `requirements-dev.txt` и `--require-hashes` в `ci.yml`/`release.yml`.
  3. В `codeql.yml` перенести `permissions` на уровень job и добавить анализ `actions` (`languages: python, actions`).
  4. В `release.yml`: top-level `permissions: {}`; разделить на `verify` (`contents: read`, матрица Python `3.10–3.14`, проверка `origin/main`, `VERSION`, `CHANGELOG.md` `## [X.Y.Z] - YYYY-MM-DD`, сборка `dist/{antigravity-update,install.sh,SHA256SUMS}`) и `publish` (`needs: verify`, `contents: write`, `concurrency: group: release`, публикация через `--draft` → загрузка/проверка всех ассетов → `gh release edit --draft=false --latest`, опционально `actions/attest-build-provenance`).
  5. Перевести каноническую команду установки в `README.md` и `docs/RELEASING.md` на `releases/latest/download/install.sh` (добавить в `docs/RELEASING.md` требование дождаться зелёного `CI`/`CodeQL` на `main` до тега и обновить `docs/ARCHITECTURE.md`).
  6. **Действие владельца (правило 20 — настройки аккаунта/защит):** включить GitHub Repository Rulesets на `main` (запрет force-push/удаления, PR + required checks) и на теги `v*.*.*` (неизменяемость).
  - *Трудоёмкость:* `M`. *Риски:* потребует синхронного обновления `TestWorkflowDefinitions` (`AUD-11`) и `uninstall.sh`/обратной совместимости `main/install.sh`.
- **Приёмка:**
  - Все `uses:` имеют 40-hex SHA; у всех `checkout` стоит `persist-credentials: false`; `release.yml` использует `--draft` и матрицу 3.10–3.14; `install.sh` входит в `SHA256SUMS` релиза; документация обновлена; `make check` и CI зелёные; rulesets активны на `main` и `v*.*.*`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: дождаться `AUD-11` | выводы неудачных попыток: нет.

---

#### AUD-07
- **ID:** `AUD-07`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#10](https://github.com/snaplyze/antigravity-fedora/issues/10)
- **Тип:** безопасность / доставка / архитектура / документация
- **Приоритет:** `P1` — `install.sh` и `uninstall.sh` нарушают инвариант HTTPS-only, допускают TOCTOU-рассинхрон между `antigravity-update` и `SHA256SUMS` на `releases/latest/download`, имеют предсказуемое имя временного файла `$$` и ошибки/пропуски в обработке переменных и help.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** Оба bootstrap-скрипта строго ограничивают транспорт HTTPS с таймаутами и валидацией `ANTIGRAVITY_RELEASE_REPO`, исключают гонку смены `latest` между двумя скачиваниями, безопасно создают staging-файл через `mktemp`, корректно уважают `ANTIGRAVITY_RELEASE_BASE_URL` и имеют точный `--help`.
- **Доказательство:**
  - `install.sh:84-90`, `uninstall.sh:73-79`: `curl -fsSL` без `--proto '=https' --proto-redir '=https' --tlsv1.2`, без таймаутов (`--connect-timeout`, `--max-time`), без `--max-filesize` и без `--` перед URL; `ANTIGRAVITY_RELEASE_REPO` не валидируется; два отдельных `curl` к `releases/latest/download` открывают TOCTOU-окно при выходе нового релиза и делают двойные TCP+TLS handshake (в тестах шимов — 6 лишних запусков `curl`).
  - `install.sh:119-123` (и `cleanup` `L57`): `STAGE_CLI="$TARGET_DIR/.antigravity-update.tmp.$$"` использует PID вместо `mktemp`, а `-e "$STAGE_CLI"` не чистит висячий симлинк.
  - `uninstall.sh:59-65`: проверяет `-z "${ANTIGRAVITY_RELEASE_BASE_URL:-}"` только в ветке sibling-файла (`L61`), игнорируя переменную, если CLI уже лежит в `~/.local/bin` (`L59`) или `PATH` (`L63`).
  - `install.sh:10-17` (`usage()`): пропущены `--force` и `--defer-if-running` (`antigravity-update:2209-2210`, `README.md:52`).
  - `uninstall.sh:14`, `antigravity-update:2234`: help флага `--user` («Only remove files under ~/.local») умалчивает об удалении systemd user units в `~/.config/systemd/user/*` (`antigravity-update:2171-2172`).
- **Влияние:** Возможность downgrade на plaintext HTTP при зеркалировании/редиректе, ложные сбои `SHA256SUMS` при выпуске релиза, поломка переопределения `ANTIGRAVITY_RELEASE_BASE_URL` в `uninstall.sh`, неполная справка CLI.
- **Решение:**
  1. В `install.sh` и `uninstall.sh`: валидировать `REPO` (`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$` без `.`/`..`), требовать `https://` для `BASE_URL`, вызывать `curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --connect-timeout 15 --max-time 120 --max-filesize 10485760`. (Офлайн-тесты в `tests/test_shims_and_transition.py`, сейчас использующие `file://`, перевести на мок-обёртку `curl` в временном `PATH`, проверяющую флаги `--proto`.)
  2. Когда `ANTIGRAVITY_RELEASE_BASE_URL` не задан, предварительно резолвить `https://github.com/${REPO}/releases/latest` в конкретный тег через `curl ... -o /dev/null -w '%{url_effective}'` (`/releases/tag/<tag>` → `/releases/download/<tag>`) и загружать пару `antigravity-update` + `SHA256SUMS` **одним** вызовом `curl --fail-early <u1> -o ... <u2> -o ...` (сохраняя паттерн `grep -E` для `SHA256SUMS`).
  3. Заменить `STAGE_CLI` на `mktemp "$TARGET_DIR/.antigravity-update.tmp.XXXXXX"` и в `cleanup` проверять `-n "$STAGE_CLI"`.
  4. Обернуть локальный поиск CLI в `uninstall.sh:59-65` условием `if [[ -z "${ANTIGRAVITY_RELEASE_BASE_URL:-}" ]]; then ... fi`.
  5. Добавить `--force` и `--defer-if-running` в `install.sh:usage()` и уточнить help `--user` в `uninstall.sh:14` и `antigravity-update:2234` (`Only remove user-local files (skip legacy /opt and system paths)`).
  - *Трудоёмкость:* `M`. *Риски:* проверить, что `shellcheck -S info` и все тесты в `test_shims_and_transition.py` и `test_workflows_and_smoke_test.py` проходят.
- **Приёмка:**
  - `install.sh` и `uninstall.sh` отклоняют `http://`, `file://` и невалидный `ANTIGRAVITY_RELEASE_REPO`; мок-`curl` в тестах подтверждает передачу `--proto '=https' --proto-redir '=https' --tlsv1.2` и один вызов на оба файла; `uninstall.sh` уважает `ANTIGRAVITY_RELEASE_BASE_URL` при установленном CLI; тест паритета опций `install.sh --help` и `antigravity-update install --help` проходит.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять в работу в приоритете P1 | выводы неудачных попыток: нет.

---

#### AUD-08
- **ID:** `AUD-08`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#11](https://github.com/snaplyze/antigravity-fedora/issues/11)
- **Тип:** данные / архитектура / производительность
- **Приоритет:** `P2` — TOCTOU-гонка переустанавливает удалённый вариант при `auto_update`, а лишние и дублирующиеся HTTPS-запросы удваивают сетевые RTT и cold TLS-хендшейки.
- **Уверенность:** высокая
- **Зависимости:** `AUD-04`
- **Результат:** `cmd_background_check` и `update --mode all` перечитывают установленные варианты строго под `FileLock`, не делают лишних/повторных запросов метаданных, опрашивают `app`+`ide` параллельно и переиспользуют `SSLContext`/`OpenerDirector`.
- **Доказательство:**
  - `antigravity-update:1850-1895` (`cmd_background_check`), `2397-2409` (`main` -> `update --mode all`): `installed` читается до `nm-online -q -t 5` (`L1858`) и до `FileLock` (`L1862`), но не перечитывается внутри блокировки; затем при `auto_update=True` (`L1867`, `L1880`) `resolve_upstream` вызывается **дважды** (6 HTTPS-запросов вместо 2–3).
  - **Дублирующая проверка (шаг 5):** инвариант — обновлять только отличающуюся от установленной версию по валидному `ReleaseInfo`; граница доверия — JSON апстрима и локальный `version.txt`; под `FileLock` данные неизменны; повторный `resolve_upstream` внутри `install_or_update_variant:1238` избыточен (и открывает окно дрейфа), а `cmd_check:1936` и up-to-date ветки (`L1246`, `L1867`) вообще не используют `IDE_UPDATE_API_TMPL` (`L439`).
  - `_open_url:358-365`: на каждый запрос заново создаёт `ssl.create_default_context()` (`0.42 мс/вызов`, ×154 в тестах) и `build_opener`.
- **Влияние:** Гонка переустановки только что удалённого варианта при `auto_update: true`, до 2–3× лишних HTTPS-RTT в `check` и `background-check`.
- **Решение:**
  1. Сохранять быструю предпроверку до `nm-online`, но повторно вычислять `installed` / `targets` внутри `with FileLock(...)`.
  2. Передавать уже полученный `ReleaseInfo` из `cmd_background_check` в `install_or_update_variant(..., release: ReleaseInfo | None = None)`.
  3. Добавить `include_download: bool = True` в `resolve_upstream` (для `check`, `background-check` и начальной проверки `ide` запрашивать только `IDE_RELEASES_URL`, дозапрашивая `IDE_UPDATE_API_TMPL` лениво только при реальном скачивании или `--dry-run`).
  4. Опрашивать `app` и `ide` параллельно (`ThreadPoolExecutor(max_workers=2)`) в `cmd_check` и `cmd_background_check`, а в `_open_url` кешировать дефолтный `SSLContext` и `OpenerDirector`.
  - *Трудоёмкость:* `M`. *Риски:* проверить, чтобы при передаче `include_download=False` `IDE_RELEASES_URL` без `IDE_UPDATE_API_TMPL` не ломал моки тестов, ожидающих строгий набор URL.
- **Приёмка:**
  - Тест: удаление варианта во время `nm-online` предотвращает уведомление и авто-переустановку; `cmd_check("all")` делает 2 HTTP-вызова вместо 3; `background-check` с `auto_update=True` делает ровно 1 вызов `HUB_RELEASES_URL`/`IDE_RELEASES_URL`; замер во временном снимке с искусственным RTT 120 ms p50 подтверждает снижение p50/p95 wall-time.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять после `AUD-04` | выводы неудачных попыток: нет.

---

#### AUD-09
- **ID:** `AUD-09`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#12](https://github.com/snaplyze/antigravity-fedora/issues/12)
- **Тип:** данные / архитектура
- **Приоритет:** `P2` — при гонке может удалить каталог работающего Electron/IDE из-под активного процесса и ошибочно включить таймер после отмены установки.
- **Уверенность:** высокая
- **Зависимости:** `AUD-02`, `AUD-03`
- **Результат:** Запущенные процессы перехватываются перед swap как в `defer_if_running`/non-TTY, так и в интерактивном режиме; каталоги работающих версий не удаляются во время работы; отменённый/отложенный `install` не трогает таймер.
- **Доказательство:**
  - `antigravity-update:1322`: `if defer_if_running and not _handle_running_processes(...)` пропускает `not tty`, хотя `L1158` считает unattended-режимом `defer_if_running or not is_tty`; также при интерактивном `install`/`update` процесс, запущенный во время 1–2 минут скачивания, не проверяется перед swap.
  - `antigravity-update:1129-1138` (`_prune_old_versions`), `1093-1098` (`_cleanup_legacy_user_dirs`), `1335`: при `update --yes` или интерактивном `y` удаляется `versions/<old_ver>`, из которого работает текущий Electron-процесс (`item.unlink` на `L1138` при ошибке `OSError` также срывает очистку уведомлений и легаси-директорий).
  - `antigravity-update:2389-2394`: `install` при ответе `"n"` (`"Update cancelled."`, `L1179 -> L1291 return 0`) всё равно включает systemd-таймер.
- **Влияние:** Повреждение открытой сессии IDE/App (ошибки ленивой подгрузки `app.asar`/расширений), неожиданное включение таймера при отмене.
- **Решение:**
  1. На `L1322` учитывать `(defer_if_running or not tty)`, а в интерактивном режиме при появлении новых PID за время загрузки — повторно вызывать `_handle_running_processes` перед swap.
  2. Сопоставлять `/proc/<pid>/exe` с путями каталогов версий и пропускать активные каталоги в `_prune_old_versions` / `_cleanup_legacy_user_dirs` (с заметкой пользователю и `contextlib.suppress(OSError)` вокруг `item.unlink`).
  3. Возвращать явный статус выполнения из `install_or_update_variant` (внутренним хелпером, сохраняя публичную сигнатуру `-> int`), чтобы при отмене/отсрочке `main("install")` не вызывал `install_timer`.
  - *Трудоёмкость:* `S`. *Риски:* старая версия временно останется на диске, пока не закроется запущенный процесс (удаляется при следующем обновлении).
- **Приёмка:**
  - Тесты: non-TTY без `--defer-if-running` и интерактивный режим с появлением PID во время скачивания обрабатываются перед swap; при активном PID из `versions/2.35.0` `update --yes` на `2.36.0` сохраняет `versions/2.35.0` до закрытия процесса; ответ `"n"` при `install` не создаёт юниты таймера.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять после `AUD-02` и `AUD-03` | выводы неудачных попыток: нет.

---

#### AUD-10
- **ID:** `AUD-10`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#13](https://github.com/snaplyze/antigravity-fedora/issues/13)
- **Тип:** безопасность / данные
- **Приоритет:** `P2` — защита от OOM/переполнения диска и сырых traceback при аномальных HTTP-ответах, опечатках `--url` и сетевых обрывах.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** Все HTTP-чтения ограничены по объёму (`MAX_JSON_BYTES`, `MAX_SUMS_BYTES`, `max_bytes`), цикл скачивания немедленно останавливается при превышении `Content-Length`/`max_bytes`, регэкспы версий строго ASCII с пределом длины, а ошибки чтения потока/записи `state.json` чисто оборачиваются в `UpdaterError`.
- **Доказательство:**
  - `antigravity-update:384` (`http_get_json`), `1442` (`self_update` `SHA256SUMS`): вызывают `resp.read()` без лимита байт.
  - `antigravity-update:514-520` (`download_and_verify`): нет верхнего лимита `max_bytes`, а при превышении `expected_length` запись на диск продолжается до конца потока (`bytes_written != expected_length` проверяется только на `L522`); в `self_update` (`L1461`) `require_content_length=False` оставляет `tmp_path` без потолка, после чего `L1465` читает его целиком `read_text()`.
  - `antigravity-update:42-43` (`VERSION_RE`, `EXEC_ID_RE`): без `re.ASCII` и ограничения разрядов (`int()` в `version_key` падает с неперехваченным `ValueError` при >4300 цифрах; Unicode-цифры попадают в URL без `quote_url_path`).
  - `antigravity-update:359-374`: `try/except` в `_open_url` не покрывает `http.client.HTTPException` и ошибки (`TimeoutError`/`ConnectionResetError`/`ssl.SSLError`/`OSError`) внутри `resp.read()` и `save_state`.
- **Влияние:** Потенциальный OOM/исчерпание диска на аномальном ответе или `--url`; неперехваченные traceback в интерактивном CLI и в `antigravity-update.service`.
- **Решение:**
  1. Добавить `_read_bounded(resp, max_bytes, label)` для JSON (`2 MiB`) и `SHA256SUMS` (`64 KiB`).
  2. Добавить `max_bytes` в `download_and_verify` (`2 GiB` для архивов, `2 MiB` для `self_update`), проверять `expected_length <= max_bytes` до записи и прерывать цикл сразу при превышении `max_bytes` или `expected_length`.
  3. Заменить `VERSION_RE = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}")` и `EXEC_ID_RE = re.compile(r"[0-9]{1,32}")`, перехватывать `http.client.HTTPException`/`OSError` при чтении тела ответа и в `save_state`/`cmd_background_check`.
  - *Трудоёмкость:* `S`. *Риски:* минимальные (потолки с большим запасом).
- **Приёмка:**
  - Офлайн-тесты на превышение `MAX_JSON_BYTES`, `MAX_SUMS_BYTES`, `max_bytes`, переполнение сверх `Content-Length`, Unicode/4500-значную версию и `IncompleteRead`/`ConnectionResetError` во время `resp.read()` — все чисто завершаются с `UpdaterError` (и `background-check` не падает с traceback).
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: можно брать независимо | выводы неудачных попыток: нет.

---

#### AUD-11
- **ID:** `AUD-11`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#14](https://github.com/snaplyze/antigravity-fedora/issues/14)
- **Тип:** тесты / сборка
- **Приоритет:** `P2` — хрупкие проверки в `test_workflows_and_smoke_test.py` блокируют усиление CI (`AUD-06`), пропуск `PyYAML` тихо прячет 5 тестов, а кросс-импорт ломает прямой запуск `unittest`.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** Тесты CI проверяют семантику вместо жёстких тегов/индексов, отсутствие `PyYAML` больше не прячет пропуск критических проверок, все 5 тестовых модулей запускаются любым стандартным способом `unittest`, и сьют полностью изолирован от хоста и `.git`.
- **Доказательство:**
  - `tests/test_workflows_and_smoke_test.py:89,98,116,137,139,154-166,221-223`: проверяет буквальные строки `"actions/checkout@v7"`, `"actions/setup-python@v7"`, позиционные индексы `steps[0]`/`steps[-1]`/`steps[1]`, `wf["permissions"] == {"contents": "write"}` и сырую подстроку grep в `install.sh` (игнорируя `uninstall.sh`).
  - `tests/test_workflows_and_smoke_test.py:82`: `@unittest.skipIf(yaml is None, ...)` прячет 5 тестов (включая `test_deprecated_rpm_workflow_and_files_removed` и `test_smoke_script_is_executable`, которым `yaml` вообще не нужен; запуск с `yaml=None` даёт `OK (skipped=5)`).
  - `tests/test_day2_ux.py:16-22`, `tests/test_uninstall_and_migrations.py:13-19`, `tests/test_workflows_and_smoke_test.py:25`: прямой `python3 -m unittest tests.test_day2_ux` (и `tests/test_day2_ux.py`) падает с `ModuleNotFoundError: No module named 'test_core_updater'`; `upstream-smoke-test.py:22-30` грузит отдельную копию `sys.modules["antigravity_update_cli"]`.
  - `tests/test_workflows_and_smoke_test.py:422-443`: `test_read_only_workspace_guarantee` падает с exit `128` в экспортированном `git archive` без `.git` (подтверждено запуском).
  - `tests/test_core_updater.py:391,435,501,537`: утекает вывод в stdout и читаются реальные `os.environ`/`sys.stdin.isatty()`; `BaseUpdaterTestCase`/`_ShimTestCase` чистят `_tmp` в `tearDown()` вместо `addCleanup()`; `test_shims_and_transition.py:77-81` вырезает из `PATH` любой каталог с `antigravity-update` (риск вырезать `/usr/bin`).
- **Влияние:** Ложные падения при обновлении CI, ложный зелёный статус без `PyYAML`, падение в tarball без `.git`, шум в stdout и зависимость от терминала.
- **Решение:**
  1. Ослабить `TestWorkflowDefinitions` до семантики (префиксы actions/SHA-пины, права по job'ам, команды `make` или явные шаги); заменить grep-чек по исходнику `install.sh` в `TestReleaseChecksumRoundTrip` на прогон обоих шимов (`install.sh` и `uninstall.sh`) с `dist/SHA256SUMS`.
  2. Вынести `test_deprecated_rpm_workflow_and_files_removed` и `test_smoke_script_is_executable` в отдельный класс `TestRepoInvariants`; требовать `PyYAML` (убрать тихий `skipIf` или падать при отсутствии).
  3. Добавить `tests/__init__.py` и `tests/support.py` с идемпотентным загрузчиком CLI/smoke-test и перевести импорты так, чтобы работали `make test`, `discover`, `unittest tests.<module>` и `unittest tests/<module>.py`.
  4. В `test_read_only_workspace_guarantee` делать снимок дерева файлов без обязательного `.git` (или `skipIf` при отсутствии `.git`), передавать `out=io.StringIO()`, `env={}`, `is_tty=False` в `test_core_updater.py`, перенести `_tmp.cleanup` на `addCleanup`, и в `_ShimTestCase` фильтровать только `~/.local/bin` (или копировать системные бинарники во временный `PATH`).
  - *Трудоёмкость:* `M`. *Риски:* проверить совместимость импортов `tests/` на Python `3.10–3.14` при `python3 -m unittest discover -s tests -v`.
- **Приёмка:**
  - Работают все 4 способа запуска для каждого из 5 файлов; отсутствие `PyYAML` не даёт ложного `OK`; `unittest discover -s tests` проходит внутри `git archive` без `.git` и с чистым `stdout`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять в работу как блокер для `AUD-06`, `AUD-12`, `AUD-13`, `AUD-14`, `AUD-16` | выводы неудачных попыток: нет.

---

#### AUD-12
- **ID:** `AUD-12`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#15](https://github.com/snaplyze/antigravity-fedora/issues/15)
- **Тип:** тесты
- **Приоритет:** `P2` — критические ветки отката, `self-update`, `--url`, `Paths.from_env`, ошибок ASAR/архивов и `install.sh`/`uninstall.sh` имеют 0% покрытия по `trace`.
- **Уверенность:** высокая
- **Зависимости:** `AUD-11`
- **Результат:** Покрыты все ключевые непокрытые ветки `antigravity-update`, `install.sh`, `uninstall.sh` и `upstream-smoke-test.py`.
- **Доказательство (подтверждено трассировкой stdlib `trace` по всем 97 тестам — 0% выполнения):**
  - `antigravity-update:1206-1209` (откат `_swap_versioned_bundle`), `650-652, 661-663` (уборка `.tmp` в `atomic_write_bytes`/`atomic_symlink`), `552` (архив без top-level каталога), `1312-1315` (отсутствие целевого бинарника в архиве), `574, 585, 591, 595, 611, 615, 617` (ветки ошибок формата/размеров/смещений ASAR), `632, 635` (ошибки `code.png` IDE).
  - `antigravity-update:2352-2361` (`main(["self-update"])`, `ANTIGRAVITY_RELEASE_REPO`, `--force`, сетевые ошибки/редирект/валидация GitHub JSON `1384,1396,1398,1422,1426`, `UnicodeDecodeError` `1467`).
  - `antigravity-update:466-468` (`resolve_custom_url`), `150-161` (`Paths.from_env`), `780-793` (`_refresh_desktop_caches`), `2368, 2029` (интерактивный `install` через `main()`), `2405` (`update --mode app|ide|agent`), `1165-1170` (`--yes` при запущенном процессе в TTY), `1893-1894, 1785, 1796, 1830` (ошибки в `background-check`/`notify`), `507, 509, 514-520` (невалидный `Content-Length` и многочанковая загрузка `>64 KiB`), `1371, 1374` (`parse_sha256sums` комментарии/`*`/`./`/upper hex), `2171-2188` (`uninstall --app --self` при втором варианте), `1495` (нетипизированный `config.json`), `997-998, 1072, 1090, 668, 676`.
  - `install.sh`/`uninstall.sh`: `ANTIGRAVITY_RELEASE_REPO`, `--url -h`/`--url --dry-run`, проброс `--force`, `command -v antigravity-update` (`uninstall.sh:63-64`), отсутствие `python3`/`curl`/`sha256sum`, `missing_sha256_entry` в `uninstall.sh:82-85`, неисполняемый CLI, `SOURCE_CLI -ef TARGET_CLI`.
  - `.github/scripts/upstream-smoke-test.py:22-30, 40, 61, 63, 66` (`load_cli_module`, ошибки `probe_url_reachable`).
- **Влияние:** Регрессии в критических сценариях (`self-update`, `--url`, откат, миграции/удаление, шимы) остаются незамеченными.
- **Решение:** Добавить параметризованные табличные (`subTest`) тесты по всем перечисленным группам в 5 модулей и добавить опциональный `target_script: Path | None = None` в `main()` (для безопасного тестирования `main(["self-update"])` без риска перезаписи файла в рабочей копии).
  - *Трудоёмкость:* `M`. *Риски:* новые тесты должны оставаться быстрыми (`<0.15 с`) и строго офлайн.
- **Приёмка:** Все перечисленные ветки покрываются `trace`, суммарное время прогона остаётся `<2 с`, `make check` зелёный.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: дождаться `AUD-11` | выводы неудачных попыток: нет.

---

#### AUD-13
- **ID:** `AUD-13`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#16](https://github.com/snaplyze/antigravity-fedora/issues/16)
- **Тип:** производительность / архитектура / CI
- **Приоритет:** `P2` — ежедневный smoke-test пропускает HTTPS→HTTP редиректы и пропажу бинарника, делает 2 лишних запроса `/releases` и последовательно грузит два крупных архива, а при падении не оповещает владельца.
- **Уверенность:** высокая
- **Зависимости:** `AUD-06`, `AUD-11`
- **Результат:** `upstream-smoke-test.py` проверяет редиректы и наличие бинарника, выполняет `app` и `ide` параллельно без дублирующих запросов `/releases`, а `upstream-smoke-test.yml` фиксирует Python, пишет Step Summary и уведомляет о падении по расписанию.
- **Доказательство:**
  - `.github/scripts/upstream-smoke-test.py:33-69` (`probe_url_reachable`): дублирует `cli.require_https`, `User-Agent`, `SSLContext`, но вызывает `urlopen(...)` в обход `cli._HttpsOnlyRedirectHandler`.
  - `.github/scripts/upstream-smoke-test.py:19, 79-82, 100, 103-105, 140-153`: дважды запрашивает независимые от архитектуры `HUB_RELEASES_URL`/`IDE_RELEASES_URL` (6 запросов вместо 4), дублирует `SUPPORTED_VARIANTS` и `variant == "app"` (`info_x64.sha256 is None`), не проверяет `(bundle_dir / cli.VARIANTS[variant].binary_name).is_file()` и крутит варианты строго последовательно.
  - `.github/workflows/upstream-smoke-test.yml:18-38`: нет `actions/setup-python`, `cancel-in-progress: true` отменяет cron при ручном запуске `--resolve-only`, нет `$GITHUB_STEP_SUMMARY` и авто-issue/уведомления при падении `schedule`.
- **Влияние:** Ложно-зелёные smoke-тесты при редиректах на HTTP или поломке структуры бандла, завышенное время выполнения CI-джоба, «тихие» падения cron (риск автоотключения через 60 дней).
- **Решение:**
  1. Добавить `method`/`extra_headers` в `cli._open_url` и делегировать туда `probe_url_reachable` (удалив дублирующийся HTTP-стек; для дублирующей проверки `require_https` гарантируется внутри `_open_url` + `_HttpsOnlyRedirectHandler`).
  2. В `smoke_test_variant`: проверять `(bundle_dir / cli.VARIANTS[variant].binary_name).is_file()`, заменить `variant == "app"` на `info_x64.sha256 is None`, исключить повторный запрос `/releases` на второй архитектуре и выполнять `app` + `ide` (а также `probe_url_reachable(aarch64)` + скачивание `x86_64`) в `ThreadPoolExecutor(max_workers=2)` с детерминированной печатью вывода.
  3. В `upstream-smoke-test.yml`: добавить SHA-pinned `setup-python`, разделить `concurrency` для cron vs `resolve_only` (`cancel-in-progress: false`), писать `$GITHUB_STEP_SUMMARY`, и добавить отдельный job-уведомитель (`needs: smoke-test`, `if: failure() && github.event_name == 'schedule'`, `permissions: issues: write`) для открытия/обновления одного open issue `upstream-breakage` и авто-закрытия при успехе.
  - *Трудоёмкость:* `M`. *Риски:* проверить пик диска в CI (~1.2–1.6 GiB из >14 GiB) и потокобезопасность тестовых `calls`.
- **Приёмка:**
  - Офлайн-тесты подтверждают отказ `probe_url_reachable` на 302 HTTPS→HTTP, отказ при отсутствии бинарника, ровно по 1 вызову `HUB_RELEASES_URL` и `IDE_RELEASES_URL` на `--variant all`, и замер на стенде (2 mock `.tar.gz` по 150 MiB, RTT 80 ms) показывает ускорение ≥30%.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: дождаться `AUD-06` и `AUD-11` | выводы неудачных попыток: нет.

---

#### AUD-14
- **ID:** `AUD-14`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#17](https://github.com/snaplyze/antigravity-fedora/issues/17)
- **Тип:** производительность / CI / доставка
- **Приоритет:** `P2` — лишняя установка `ruff` в 5 матричных джобах CI без кеша `pip`, отмена прогонов `main` и нарушение Conventional Commits ботом Dependabot.
- **Уверенность:** высокая
- **Зависимости:** `AUD-11`
- **Результат:** CI и Release используют кеш `pip` с точными зависимостями на job, прогоны на `main` не отменяются новыми пушами, а Dependabot создаёт PR в стандарте `CONTRIBUTING.md` с защитным `cooldown` и группировкой.
- **Доказательство:**
  - `.github/workflows/ci.yml:13-15,24-36,52-59` и `release.yml:23-29`: нет `cache: 'pip'`; 5 `test`-джоб ставят неиспользуемый `ruff` (~12–15 MB каждый = ~65 MB), `lint` ставит неиспользуемый `PyYAML`; `cancel-in-progress: true` отменяет прогоны на `main` (`codeql.yml:17-19` дополнительно смешивает `schedule` и `push`).
  - `.github/dependabot.yml:15-24`: задаёт `prefix: "deps"` (отсутствует в `CONTRIBUTING.md:48-54` и попадает в squash-коммиты `main`), нет `cooldown` и `groups`.
  - `tests/test_workflows_and_smoke_test.py:29-31`: `codeql.yml` и `dependabot.yml` не проверяются тестами.
- **Влияние:** Лишние загрузки PyPI, потеря истории проверок `main`, дрейф формата коммитов и экспозиция к свежим скомпрометированным пакетам.
- **Решение:**
  1. Добавить `cache: 'pip'` в `setup-python` и разделить зависимости (например `requirements-test.txt` / `requirements-lint.txt`, подключаемые из `requirements-dev.txt` — сохраняя единый источник версий).
  2. Поставить `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` в `ci.yml` и `codeql.yml` (добавив `${{ github.event_name }}` в `group` `codeql.yml`).
  3. В `dependabot.yml` заменить `prefix: "deps"` на `prefix: "chore"` + `include: "scope"`, добавить `cooldown: default-days: 7` и `groups`, и добавить тесты для `codeql.yml` и `dependabot.yml`.
  - *Трудоёмкость:* `S`. *Риски:* согласовать разделение `requirements-*.txt` с `--require-hashes` из `AUD-06`.
- **Приёмка:**
  - Тесты проверяют все 4 workflow и `dependabot.yml` (`prefix` ∈ Conventional Commits, `cooldown`); в CI на warm cache срабатывает `Cache restored`, а в `test` не ставится `ruff`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: дождаться `AUD-11` | выводы неудачных попыток: нет.

---

#### AUD-15
- **ID:** `AUD-15`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#18](https://github.com/snaplyze/antigravity-fedora/issues/18)
- **Тип:** производительность
- **Приоритет:** `P2` — избыточные пересборки кешей иконок/`.desktop`, повторный `rpm -q` на каждый вариант, лишний `daemon-reload` и ~28.6 MiB RSS Python-процесса на 5 минут при уведомлениях.
- **Уверенность:** высокая
- **Зависимости:** `AUD-02`
- **Результат:** При массовых операциях кеши и `rpm -q` вызываются один раз, `install_timer` идемпотентен, а ожидание клика уведомления не держит Python-интерпретатор в памяти.
- **Доказательство:**
  - `antigravity-update:1334, 1878-1892, 2409-2425`: в `update --mode all` и `background-check` с `auto_update` `_refresh_desktop_caches` (`update-desktop-database` + `gtk-update-icon-cache -f -t`) и `rpm -q` (`33.7 мс` на вызов) запускаются отдельно на каждый вариант (в отличие от батча в `uninstall_variants:2152`).
  - `antigravity-update:1585-1605`: повторный `install_timer` (напр. при установке второго варианта) безусловно перезаписывает идентичные файлы с `fsync` и запускает `systemctl --user daemon-reload`.
  - `antigravity-update:1754-1785, 1800-1835`: `dispatch_update_notification` всегда вызывает `systemctl --user stop` перед transient `--collect` и запускает полный процесс Python (`28.6 MiB` Max RSS по замеру) на `timeout=300` ради `notify-send -A`.
- **Влияние:** Сотни миллисекунд–секунды на пересборку `icon-theme.cache`, ~29 MiB лишней резидентной памяти в сессии рабочего стола на 5 минут.
- **Решение:**
  1. Добавить `refresh_caches: bool = True` в `install_or_update_variant`/`write_desktop_integration`, чтобы `update --mode all` и `background-check` вызывали `_refresh_desktop_caches` 1 раз в конце; проверять legacy RPM одним вызовом `rpm -q antigravity2 antigravity2-ide`.
  2. В `install_timer` сравнивать содержимое текущих юнитов и пропускать запись/`daemon-reload` при отсутствии изменений (`enable --now` вызывать только если нужно).
  3. Вызывать `systemctl --user stop` только при конфликте имени юнита (либо заменить Python-обёртку в `systemd-run` на лёгкий `sh -c '...' _ "$cli" "$mode" "$summary" "$body" "$icon"` с позиционными параметрами без интерполяции, запуская Python только при реальном клике `update`).
  - *Трудоёмкость:* `M`. *Риски:* при переходе на `sh`-обёртку в `notify-wait` потребуется обновить контракт в `tests/test_day2_ux.py:438-448` и строго передавать строки через `"$@"`, никогда через подстановку в скрипт.
- **Приёмка:**
  - Тесты подтверждают 1 вызов `_refresh_desktop_caches` и `rpm -q` на `update --mode all` с 2 вариантами, отсутствие `daemon-reload` при идентичных юнитах и корректное экранирование при клике; замер `/usr/bin/time -f '%M'` подтверждает снижение RSS ожидания с ~28.6 MiB до <5 MiB.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: дождаться `AUD-02` | выводы неудачных попыток: нет.

---

#### AUD-16
- **ID:** `AUD-16`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#19](https://github.com/snaplyze/antigravity-fedora/issues/19)
- **Тип:** тесты / производительность
- **Приоритет:** `P2` — ~88% времени прогона тестов (в том числе 50% на Python-стабы шимов) тратится на накладные расходы, 35 ручных моков и дубли фикстур раздувают код тестов, а хрупкие проверки приватных внутренностей `argparse` мешают сопровождению.
- **Уверенность:** высокая
- **Зависимости:** `AUD-11`
- **Результат:** `make test` ускоряется более чем в 2 раза, дублирующий boilerplate вынесен в `tests/support.py`, а тесты проверяют публичный контракт вместо приватных атрибутов и длинных stateful-цепочек.
- **Доказательство:**
  - Инструментированный замер `unittest`: `test_shims_and_transition.py` занимает `489.1 мс` (`50.0%` сьюта), т.к. `_write_stub_cli` (`L23-36`) запускает Python (~25–30 мс ×11 раз); `cli.build_parser()` вызывается 66 раз (`148.3 мс`); `TestUpstreamSmokeTestScript.setUp` (`L246-250`) пересобирает фикстурные тарболы перед каждым из 6 тестов.
  - В 5 тестовых файлах повторены: 35× `mock.patch.object(cli, "_refresh_desktop_caches")`, 2× `_fake_completed`, 5× сидинг вариантов, 4× сидинг `/proc` с расхождением цели (`current/` в `test_day2_ux.py:44-48` vs `versions/` в остальных), 15+ роутеров, `FakeHTTPResponse` vs `FakeResponse`, `clone_dir`/`standalone_dir`.
  - Хрупкость: `test_core_updater.py:1107-1129` читает `parser._actions` и `cli.argparse._SubParsersAction`; `test_day2_ux.py:439,712` делает позиционные срезы `systemd-run[:5]`/`[:6]`; `test_shims_and_transition.py:193` грепает `"snaplyze/antigravity-fedora"` в тексте вместо проверки поведения; 6+ длинных stateful mega-тестов смешивают несколько сценариев без изоляции.
- **Влияние:** Медленный фидбек-цикл, высокий объём шаблонного кода (~3622 строки тестов) и хрупкость при изменении флагов/Python.
- **Решение:**
  1. Заменить `_write_stub_cli` в `test_shims_and_transition.py` на `#!/bin/sh` стаб (без запуска Python), кешировать read-only парсер для `main()` (оставив `build_parser()` чистой фабрикой) и вынести сборку тарболов `TestUpstreamSmokeTestScript` в `setUpClass` / `lru_cache`.
  2. Консолидировать `FakeResponse`, `fake_completed`, `hub_routes`/`ide_routes`, `seed_installed_variant`, `seed_running_pid` (с путём `versions/<ver>/<bin>`), `isolate_desktop_caches=True` в `tests/support.py`.
  3. Заменить инспекцию `argparse._*` на проверку вывода `parser.parse_args([cmd, "--help"])`, срезы `systemd-run[:N]` на проверку наличия обязательных флагов, строковый тест `REPO` на поведенческий тест с мок-`curl`, и разбить длинные stateful-тесты на изолированные методы/`subTest`.
  - *Трудоёмкость:* `M`. *Риски:* проверить, что все 97+ граничных случаев и контрактов полностью сохранены.
- **Приёмка:**
  - Медианное время `python3 -B -m unittest discover -s tests` в снимке снижается с `~844 мс` до `<420 мс`; 0 обращений к `argparse._*`; 0 ручных дублей `_refresh_desktop_caches`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: дождаться `AUD-11` | выводы неудачных попыток: нет.

---

#### AUD-17
- **ID:** `AUD-17`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#20](https://github.com/snaplyze/antigravity-fedora/issues/20)
- **Тип:** безопасность / данные
- **Приоритет:** `P3` — локальная гигиена CLI-аргументов, `.desktop`-лаунчеров и строгая валидация типов конфигурации при записи.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** Все локальные вызовы внешних утилит отделяют опции через `--`, `Exec=` экранируется по Freedesktop Desktop Entry Spec, `ANTIGRAVITY_RELEASE_REPO` валидируется в `self_update`, а `save_config` строго требует `bool` (как `load_config`) и предупреждает о битом `config.json`.
- **Доказательство:**
  - `antigravity-update:1790, 1822` (`notify-send`), `783, 790` (`update-desktop-database`, `gtk-update-icon-cache`) не передают `--` перед позиционными параметрами; `L2252` не проверяет `--timeout > 0`.
  - `antigravity-update:758, 770, 775` (`render_desktop_entry`): подставляет `$HOME`-путь в `Exec=` без запрета `\n`/`\r`/`\x00` и без экранирования пробелов, `%` → `%%`, кавычек.
  - `antigravity-update:1417-1418`: `ANTIGRAVITY_RELEASE_REPO` подставляется в GitHub API URL без проверки `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`.
  - **Дублирующая/расходящаяся проверка (шаг 5):** `load_config:1495` проверяет `isinstance(value, bool)`, тогда как `save_config:1502` делает `bool(config.get(...))` (`{"auto_update": "false"}` запишется как `true`); битый JSON/тип в `config.json` молча игнорируется без предупреждения в `stderr`.
- **Влияние:** Поломка `.desktop` при пробелах/`%` в `$HOME`, инъекция опций при прямом вызове `notify-wait`, расхождение валидации `save_config` vs `load_config`.
- **Решение:**
  1. Добавить `--` перед позиционными аргументами в `notify-send`, `update-desktop-database`, `gtk-update-icon-cache` и проверку `timeout > 0` в `cmd_notify_wait`.
  2. Добавить `_format_desktop_exec_arg(path: Path)` по спецификации Freedesktop (для стандартных путей без спецсимволов результат не изменится).
  3. Валидировать `ANTIGRAVITY_RELEASE_REPO` в `self_update`; унифицировать схему `config.json` (в `save_config` проверять `isinstance(val, bool)`, в `load_config` выводить предупреждение в `stderr` при повреждённом существующем `config.json`).
  - *Трудоёмкость:* `S`. *Риски:* проверить точные проверки команд `notify-send` и `Exec=` в существующих тестах.
- **Приёмка:**
  - Тесты на `$HOME` с пробелом/`%`/переводом строки, `notify-wait --summary=--help`, `timeout <= 0`, невалидный `ANTIGRAVITY_RELEASE_REPO` и `save_config(paths, {"auto_update": "false"})` проходят.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: можно брать независимо | выводы неудачных попыток: нет.

---

#### AUD-18
- **ID:** `AUD-18`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#21](https://github.com/snaplyze/antigravity-fedora/issues/21)
- **Тип:** производительность
- **Приоритет:** `P3` — подтверждённые локальные оптимизации скана `/proc`, лишнего хеширования и памяти диска с измеренным ускорением в снимке.
- **Уверенность:** высокая
- **Зависимости:** нет
- **Результат:** Убраны повторные обходы `/proc`, лишнее вычисление SHA-256 при отсутствии эталонной суммы, глубокий DFS по `node_modules` в ASAR и удержание `package.tar.gz` до завершения установки.
- **Доказательство:**
  - `antigravity-update:684-699, 1962-1964, 2121-2122`: `cmd_status` и `uninstall --both` сканируют `/proc` дважды через `Path.iterdir()`; в снимке `git archive` переход на единый проход `os.scandir` дал `3.11 → 0.40 мс` (`7.77×`) на 200 PID и `29.83 → 3.88 мс` (`7.69×`) на 2000 PID.
  - `antigravity-update:498, 519, 1302`: `download_and_verify` считает SHA-256 даже когда `expected_sha256 is None` и `install_or_update_variant` игнорирует возврат (в снимке отключение неиспользуемого `sha256` ускорило локальную запись на `50 MiB` с `52.84` до `25.94 мс` — ~2×).
  - `antigravity-update:556-569`: DFS в `_find_asar_file` может целиком обойти `node_modules` с аллокацией `Path` до проверки верхних папок; `archive_path` (`~204 MiB`) остаётся на диске до конца `finally` (`L1337`), хотя не нужен после `extract_tarball` (`L1310`); `timer_status:1643-1647` вызывает `systemctl` дважды вместо `show`.
- **Влияние:** Снижение CPU, системных вызовов и пикового места на диске во время обновлений и проверок.
- **Решение:**
  1. Вынести `find_running_pids_by_variant` на `os.scandir` для `cmd_status` и `uninstall_variants` (оставив `find_running_pids` совместимой обёрткой).
  2. Добавить `compute_sha256: bool = True` в `download_and_verify` и передавать `compute_sha256=(release.sha256 is not None)` из `install_or_update_variant` (сохраняя хеш для `upstream-smoke-test.py`).
  3. Перевести `_find_asar_file` на BFS (`deque`), удалять `archive_path` сразу после `extract_tarball` (`unlink(missing_ok=True)`), и при согласовании с тестами `test_day2_ux.py:274` объединить вызовы `timer_status` в `systemctl --user show`.
  - *Трудоёмкость:* `S`. *Риски:* минимальные.
- **Приёмка:**
  - Все тесты `TestRunningProcessDetection`, `TestIconExtraction`, `TestDownloadIntegrityAndStaging` зелёные; замер в снимке подтверждает ≥4× ускорение `cmd_status` по `/proc` и пропуск расчёта SHA-256 для `app`.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: можно брать независимо | выводы неудачных попыток: нет.

---

#### AUD-19
- **ID:** `AUD-19`
- **Отметка аудита:** `Аудит 2026-12-02`
- **Трекер:** [#22](https://github.com/snaplyze/antigravity-fedora/issues/22)
- **Тип:** архитектура / сборка / качество кода
- **Приоритет:** `P3` — удаление подтверждённого мёртвого кода, локальных дублирующих проверок и усиление статических инструментов.
- **Уверенность:** высокая
- **Зависимости:** `AUD-01`, `AUD-04`
- **Результат:** Из кода удалены неиспользуемые методы/поля/возвраты и избыточные проверки без потери инвариантов; расширены правила `ruff` и настроена подсветка diff для `antigravity-update`.
- **Доказательство (подтверждено AST-анализом потребителей и шагом 5):**
  - Мёртвый код (0 потребителей во всём репо): `Paths.legacy_dir` (`antigravity-update:185-186`); fallback `xdg_config_home is None` (`L139, 229-231`); fallback `cli_path is None` в `render_desktop_entry` (`L748, 750`); всегда игнорируемые возвраты `require_https` (`L312`), `handle_legacy_system_cleanup` (`L939`), `launch_update_in_terminal` (`L1690`).
  - Дублирующие проверки (шаг 5):
    - `_extract_release_record:399-415` валидирует `VERSION_RE` трижды на неизменяемом JSON после границы входа (оставить один парсинг `_parse_release_entry`);
    - `_update_legacy_desktop_icon:1015-1018` дважды читает локальный `.desktop`-файл (`_file_contains_legacy_marker` + `read_text`, микро-TOCTOU) → читать один раз и проверять `LEGACY_MARKER in text`;
    - `os.utime(desktop_file, None)` (`L802, 1025`) дублирует обновление `mtime`, уже выполненное созданием нового inode в `atomic_write_bytes` + `os.replace`.
  - Локальные повторы: генерация временного пути `f".{name}.{pid}.{token}.tmp"` (3 места) и условный `FileLock` (4 места).
  - Конфигурация: `pyproject.toml:2,7-8` задаёт неиспользуемый `line-length = 120` при игнорировании `E501`, а расширенный прогон `ruff --select E,F,W,I,B,UP,SIM` находит `B905` (`antigravity-update:698`), `UP035` (`L30`, `upstream-smoke-test.py:15`), `SIM102` (`L736`); `.gitattributes:8` не задаёт `diff=python` для `antigravity-update`.
- **Влияние:** Повышение читаемости, устранение мёртвых веток и более строгий статический контроль качества.
- **Решение:** Удалить перечисленный мёртвый код и избыточные проверки, вынести внутренние хелперы `_temp_sibling_path` / `_maybe_lock`, включить `B, UP, SIM` в `pyproject.toml` (исправив `B905`/`UP035`/`SIM102`) и добавить `diff=python` в `.gitattributes:8`.
  - *Трудоёмкость:* `S`. *Риски:* минимальные (проверить контракты тестов перед удалением возвращаемого значения `launch_update_in_terminal` — `test_day2_ux.py:737` не использует возврат, проверить ещё раз перед правкой).
- **Приёмка:**
  - `make check` и `git check-attr diff antigravity-update` (`python`) проходят.
- **Текущая запись:** статус `OPEN` | решение: не начато | проверка: не выполнялась | следующий шаг: взять после `AUD-01` и `AUD-04` | выводы неудачных попыток: нет.

---

### Гипотезы (Аудит 2026-12-02)

Ниже перечислены неподтверждённые предположения (не становятся задачами плана до подтверждения проверкой или замером).

- **`HYP-01` (Производительность — `extract_tarball`):** Опциональное использование `pigz -d` вместо однопоточного `gzip` внутри `tar` для реальных ~204 MiB архивов Electron. *Факт на синтетике в снимке:* Python `tarfile` (`filter="data"`) оказался быстрее GNU `tar -xzf` на `10 MiB` (`9.24` vs `13.61 мс`) и `40 MiB` (`29.08` vs `36.84 мс`). *Способ проверки:* замерить во временном снимке время `tar -xzf`, `tarfile` и `pigz -dc | tar -xf -` на реальном ~204 MiB архиве `Antigravity.tar.gz` (≥3 прогона, медиана).
- **`HYP-02` (Производительность — холодный старт CLI):** Ленивый импорт `urllib`, `ssl`, `ast`, `struct`, `argparse` для ускорения `--version` / быстрых команд (`85.2 мс`). *Способ проверки:* профилировать `python3 -X importtime ./antigravity-update --version` и сравнить медианный wall-time в снимке до/после.
- **`HYP-03` (Производительность / UX — `nm-online`):** В `is_online` (`antigravity-update:1668`) флаг `-t 5` блокирует `background-check` на 5 секунд при работе полностью офлайн. *Способ проверки:* измерить поведение `-t 5` vs `-t 0` / `-s` в offline network namespace и при выходе ноутбука из suspend (`Persistent=true`).
- **`HYP-04` (Данные / UX — потеря уведомления без daemon):** В сессии без запущенного `org.freedesktop.Notifications` (headless/SSH с lingering) `systemd-run` возвращает `0`, и `cmd_background_check:1907-1914` сразу фиксирует `last_notified` в `state.json`, хотя `notify-send` внутри transient-юнита упадёт. *Способ проверки:* воспроизвести в сессии Fedora без notification daemon и проверить `journalctl --user -u antigravity-notify.service` и `state.json`.
- **`HYP-05` (Данные / Миграции — старые RPM на Fedora Atomic/Workstation):** При установленных legacy RPM `antigravity2`/`antigravity2-ide` вызов `sudo rm -rf` из `find_legacy_system_paths` по `/usr/share/*` может столкнуться с read-only ostree (`EROFS`) на Silverblue или повредить БД RPM на Workstation. *Способ проверки:* проверить `rpm -ql antigravity2 antigravity2-ide` на старом пакете / воспроизвести в VM Fedora Silverblue.
- **`HYP-06` (Безопасность / Производительность — `x-goog-hash` для `app`):** Проверить целесообразность верификации CRC32C по заголовку `x-goog-hash: crc32c=...` на `storage.googleapis.com` (наличие заголовка подтверждено HEAD-запросом) при отсутствии SHA-256 у `app`. *Способ проверки:* замерить стоимость чистого Python (или табличного) CRC32C на ~204 MiB архиве во временном снимке.
- **`HYP-07` (CI — fork PR в `codeql.yml`):** Подтвердить, что `github/codeql-action/analyze` корректно завершается (не падает на `security-events: write`) при read-only токене на PR из внешних форков. *Способ проверки:* проверить на тестовом fork PR и просмотреть лог workflow `CodeQL`.
- **`HYP-08` (Сборка — пининг `--require-hashes`):** Подтвердить отсутствие неучтённых транзитивных зависимостей у `PyYAML==6.0.4` и `ruff==0.17.6` перед добавлением `--no-deps --require-hashes`. *Способ проверки:* выполнить `pip download --dest /tmp/wheels -r requirements-dev.txt` и `pip hash` в чистом временном venv.

*(Закрыто в ходе аудита: гипотеза об ускорении записи при увеличении `DOWNLOAD_CHUNK_SIZE` с `64 KiB` до `512 KiB` дала `<3%` на `50 MiB` — неактуально; гипотеза о пропуске `antigravity-update` анализатором CodeQL опровергнута логом прогона `46870274608`.)*

---

### Немедленно исправленные неточности документации (`Аудит 2026-12-02`)

Следующие документальные расхождения с подтверждённым поведением кода получили статус **описание исправлено** (без правки кода или изменения поведения продукта):

1. **`D-01` [P1] (`docs/ARCHITECTURE.md`):** В разделе `Background updates` команда `antigravity-update check` заменена на фактическую внутреннюю команду systemd-сервиса `antigravity-update background-check` (`antigravity-update:1542`).
2. **`D-02` [P2] (`README.md`):** В разделе `Configuration` добавлена переменная `ANTIGRAVITY_RELEASE_API_URL` (`self-update`), уточнена область действия `ANTIGRAVITY_RELEASE_REPO` (`install.sh`, `uninstall.sh`, `self-update`) и `ANTIGRAVITY_RELEASE_BASE_URL` (`install.sh`, `uninstall.sh`), а также упомянута поддержка `XDG_DATA_HOME`/`XDG_CONFIG_HOME`/`XDG_STATE_HOME` и поддерживаемые архитектуры CPU (`x86_64` / `aarch64`) в `Requirements`.
3. **`D-03` [P2] (`docs/ARCHITECTURE.md`):** Из шага 3 `Install and update flow` удалено несоответствующее коду утверждение `and record the computed digest` (`antigravity-update:1302-1318`).
4. **`D-04` [P3] (`docs/ARCHITECTURE.md`):** В шаге 8 разделено удаление старых версий (только после успешной активации) и удаление per-run `staging/stage-*` каталога (всегда в `finally`).
5. **`D-05` [P3] (`docs/ARCHITECTURE.md`):** В разделе `Release flow` устранено противоречие с `Bootstrap shims` про удалённую загрузку CLI через `install.sh` vs локальный клон.
6. **`D-06` [P3] (`docs/RELEASING.md`):** В команде post-release dry-run добавлен сброс `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` (`env -u ...`) для реальной изоляции (`antigravity-update:150-161`).
7. **`D-07` [P3] (`docs/ARCHITECTURE.md`, `CONTRIBUTING.md`):** Уточнены зависимости (`tar` для CLI и `python3` для shell-обёрток в `docs/ARCHITECTURE.md`; `make` в `Requirements` в `CONTRIBUTING.md`).
