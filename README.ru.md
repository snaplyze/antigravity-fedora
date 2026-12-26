<div align="center">

[English](README.md) · **Русский**

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-ru-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-ru-light.png">
  <img src="docs/assets/hero-ru-light.png" alt="Antigravity для Fedora — установщик без sudo и атомарный автообновлятор Antigravity и Antigravity IDE" width="100%">
</picture>

<h1 align="center">Antigravity для Fedora</h1>

<p align="center"><sub>Неофициальный пользовательский установщик и атомарный обновлятор <strong>Antigravity</strong> и <strong>Antigravity IDE</strong> для Fedora Workstation и Atomic (<code>x86_64</code> / <code>aarch64</code>)</sub></p>

[![Последний релиз](https://img.shields.io/github/v/release/snaplyze/antigravity-fedora?style=for-the-badge&label=Release&color=3c6eb4)](https://github.com/snaplyze/antigravity-fedora/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/snaplyze/antigravity-fedora/ci.yml?branch=main&style=for-the-badge&label=CI)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/snaplyze/antigravity-fedora/codeql.yml?branch=main&style=for-the-badge&label=CodeQL)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml)
[![Fedora Workstation & Atomic](https://img.shields.io/badge/Fedora-Workstation%20%26%20Atomic-3c6eb4?style=for-the-badge&logo=fedora&logoColor=white)](https://snaplyze.github.io/antigravity-fedora/)
[![Python 3.10+ stdlib](https://img.shields.io/badge/Python-3.10%2B%20stdlib-2ea043?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Лицензия MIT](https://img.shields.io/badge/License-MIT-6e7681?style=for-the-badge)](LICENSE)

<br>

**[Быстрый старт](#быстрый-старт)** · **[Возможности](#возможности)** · **[Варианты](#варианты-установки)** · **[Безопасность](#безопасность-и-проверка)** · **[Обновления и диагностика](#обновления-и-диагностика)** · **[Разработка](#разработка-и-релизы)** · **[Портал](https://snaplyze.github.io/antigravity-fedora/)**

</div>

---

## Быстрый старт

| Шаг | Действие |
| :---: | --- |
| **1** | Запустите проверенный контрольными суммами скрипт установки из GitHub Releases (без `sudo`, RPM и перезагрузки). |
| **2** | Выберите **Antigravity** (`app`) или **Antigravity IDE** (`ide`) интерактивно или передайте `--mode app` / `--mode ide`. |
| **3** | Запускайте приложение из меню приложений или через `antigravity` / `antigravity-ide` из `~/.local/bin`. |

```sh
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh)
```

Предварительный просмотр без изменения системы или неинтерактивная установка конкретного варианта:

```sh
# Пробный запуск без изменения файлов
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --dry-run

# Неинтерактивная установка
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode app -y
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode ide -y
```

> [!NOTE]
> Это независимый проект сообщества, не связанный с Google. Устанавливаемые бинарные сборки Antigravity являются проприетарными и распространяются на условиях Google.

<details>
<summary>Альтернатива: установка из локальной копии и флаги установщика</summary>

```sh
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
./install.sh
```

При запуске из принадлежащего пользователю локального каталога без прав записи для всех и без симлинков `./install.sh` использует соседний файл `antigravity-update`; в остальных случаях скрипт скачивает последний релиз по HTTPS и проверяет контрольную сумму по `SHA256SUMS`.

| Флаг | Назначение |
| --- | --- |
| `--mode app\|ide\|agent` | Выбор **Antigravity** (`app`, алиас `agent`) или **Antigravity IDE** (`ide`). Без флага — интерактивный выбор. |
| `--dry-run` | Показать планируемые действия без сохранения файлов и изменения ссылок. |
| `-y`, `--yes` | Автоматически подтверждать интерактивные запросы. |
| `--force` | Принудительно переустановить вариант, даже если стоит актуальная версия. |
| `--defer-if-running` | Пропустить установку или обновление, если приложение сейчас запущено. |
| `--no-timer` | Не включать пользовательский таймер обновлений `systemd`. |
| `--url URL` | Переопределить URL архива апстрима. |

Полная справка: `./install.sh --help` или `antigravity-update install --help`.

</details>

---

## Возможности

| Область | Что даёт инструмент |
| --- | --- |
| **Без root и для Fedora Atomic** | Приложения, лаунчеры, иконки и состояние хранятся строго в `~/.local` и `~/.config`. Одинаково чисто работает на Workstation, Silverblue, Kinoite и спинах без `sudo`, RPM и `rpm-ostree`. |
| **Атомарные обновления с откатом** | Распаковка под эксклюзивным `FileLock` в изолированный staging-каталог внутри директории варианта, проверка бинарника и атомарная замена симлинков с автоматическим откатом при ошибке или `SIGINT`/`SIGTERM`. |
| **Безопасная доставка и `tarfile`** | Только HTTPS (с защитой от downgrade-редиректов HTTPS → HTTP), проверка `SHA256SUMS` для релизов и SHA-256 / `Content-Length` для архивов апстрима, потоковая распаковка через Python `tarfile` без внешнего `tar`. |
| **Интеграция с рабочим столом** | Генерирует `.desktop`-ярлыки с точными метаданными, поддержкой Wayland, официальными иконками высокого разрешения, пунктом **Check for Updates** и сосуществованием с Antigravity 1.x (`-legacy`). |
| **Opt-in фоновые уведомления** | Лёгкий таймер `systemd` (через 10 мин после старта и каждые 6 ч) с проверкой сети `nm-online`, определением демона уведомлений по D-Bus и кликабельными алертами. Автоустановка выключена по умолчанию (`auto_update: false`). |
| **Ноль сторонних зависимостей** | `antigravity-update` — однофайловый CLI на стандартной библиотеке Python 3.10+. Обёртки (`install.sh`, `uninstall.sh`) используют только `bash`, `python3`, `curl`, `sha256sum` и `stat`. |

---

## Варианты установки

Оба варианта можно устанавливать независимо или рядом на архитектурах `x86_64` и `aarch64`:

| Вариант | Режим CLI | Лаунчер | Каталог установки | Назначение |
| --- | --- | --- | --- | --- |
| **Antigravity** | `--mode app` *(алиас `agent`)* | `~/.local/bin/antigravity` | `~/.local/share/antigravity-fedora/app/` | Agentic AI Workspace (`Development;IDE;`) |
| **Antigravity IDE** | `--mode ide` | `~/.local/bin/antigravity-ide` | `~/.local/share/antigravity-fedora/ide/` | AI Code Editor (`Development;IDE;`) |

**Требования:** актуальная Fedora (Workstation, Silverblue, Kinoite или другой спин), Python 3.10+ (только stdlib), `bash`, `curl`, `sha256sum`, `stat`, минимум `500 MiB` свободного места перед загрузкой архива, `~/.local/bin` в `PATH` и (опционально) пользовательская сессия `systemd` для фонового таймера.

<details>
<summary>Архитектура: процесс обновления и расположение файлов</summary>

```mermaid
flowchart LR
  A["HTTPS-метаданные + проверка места"] --> B["Загрузка + SHA-256 / размер"]
  B --> C["Распаковка tarfile в staging"]
  C --> D["Перенос в versions/release"]
  D --> E["Атомарная замена симлинков"]
  E --> F["Обновление .desktop + очистка"]
  C -.->|"Ошибка или сигнал"| R["Очистка staging + откат"]
  E -.->|"Ошибка или сигнал"| R
```

| Путь | Назначение |
| --- | --- |
| `~/.local/share/antigravity-fedora/app/` | Версии Antigravity, staging-каталог и симлинк `current`. |
| `~/.local/share/antigravity-fedora/ide/` | Версии Antigravity IDE, staging-каталог и симлинк `current`. |
| `~/.local/bin/antigravity`, `antigravity-ide` | Симлинки запуска. |
| `~/.local/bin/antigravity-update` | Однофайловый CLI-обновлятор. |
| `~/.local/share/applications/` | Сгенерированные `.desktop`-файлы (и сохранённые `-legacy` при наличии v1.x). |
| `~/.local/share/icons/hicolor/512x512/apps/` | Извлечённые официальные иконки приложений. |
| `~/.config/antigravity-update/config.json` | Настройки автообновления и таймера. |
| `~/.config/systemd/user/antigravity-update.{service,timer}` | Юниты фоновой проверки обновлений. |
| `~/.local/state/antigravity-update/` | Файл блокировки и состояние дедупликации уведомлений. |

Подробное описание архитектуры: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

</details>

---

## Безопасность и проверка

Каждый релиз публикуется через неизменяемый draft-first конвейер GitHub Actions:

- **Без root при обычной работе:** установка, обновления, ярлыки и фоновый таймер выполняются от текущего пользователя. `sudo` предлагается лишь для опциональной очистки старых каталогов в `/opt` и общесистемных файлов — точные команды показываются заранее и никогда не запускаются в non-TTY (даже с `--yes`).
- **Проверенный bootstrap из релизов:** удалённая установка скачивает `install.sh`, `antigravity-update` и `SHA256SUMS` из неизменяемых тегов GitHub Releases по HTTPS (с блокировкой downgrade-редиректов HTTPS → HTTP), а не из изменяемой ветки.
- **Защищённая распаковка и лимиты I/O:** архивы распаковываются напрямую через Python `tarfile` в staging-каталог внутри директории варианта (не в `/tmp`) с блокировкой path traversal, побега через симлинки/хардлинки/спецфайлы и sparse-записей, сбросом битов setuid/setgid и прав записи для группы/остальных, защитой от zip-бомб, лимитами чтения API/сумм/ASAR и проверкой `500 MiB` свободного места.
- **Усиленный CI/CD:** workflow работают с `permissions: {}` на верхнем уровне, минимальными правами джобов, 40-hex SHA-пинами экшенов, `persist-credentials: false` на checkout и `--require-hashes` для dev/CI-зависимостей Python.

Сообщить об уязвимости конфиденциально можно по правилам [SECURITY.md](SECURITY.md) через [GitHub Security Advisories](https://github.com/snaplyze/antigravity-fedora/security/advisories/new).

<details>
<summary>Независимая проверка файлов релиза</summary>

```sh
curl -fsSLO https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh
curl -fsSLO https://github.com/snaplyze/antigravity-fedora/releases/latest/download/antigravity-update
curl -fsSLO https://github.com/snaplyze/antigravity-fedora/releases/latest/download/SHA256SUMS
sha256sum -c --strict SHA256SUMS
```

</details>

---

## Обновления и диагностика

При установке включается `antigravity-update.timer` (`OnBootSec=10m`, `OnUnitActiveSec=6h`, `RandomizedDelaySec=15m`, `Persistent=true`). Он проверяет сеть через `nm-online`, находит активный или активируемый по D-Bus демон уведомлений и показывает кликабельное оповещение при выходе новой версии. Автоматическая установка работает строго по принципу **opt-in** (`auto_update: false` по умолчанию).

### Справочник CLI

| Команда | Назначение |
| --- | --- |
| `antigravity-update status` | Показать установленные версии, пути, запущенные PID и статус таймера. |
| `antigravity-update check [--mode app\|ide\|all] [--json]` | Проверить наличие обновлений в апстриме. |
| `antigravity-update update [--mode app\|ide]` | Обновить все установленные варианты или только выбранный. |
| `antigravity-update self-update [--dry-run] [--force]` | Обновить сам `antigravity-update` из GitHub Releases. |
| `antigravity-update timer enable\|disable\|status` | Управление фоновым таймером `systemd`. |
| `antigravity-update config --show \| --auto-update on\|off` | Просмотр или переключение opt-in автообновления. |
| `antigravity-update uninstall` | Интерактивное или явное удаление установленных вариантов. |

### Переменные окружения

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `ANTIGRAVITY_RELEASE_REPO` | `snaplyze/antigravity-fedora` | Репозиторий GitHub для `install.sh`, `uninstall.sh` и `self-update`. |
| `ANTIGRAVITY_RELEASE_BASE_URL` | Формируется из репозитория | Переопределить базовый URL загрузки для `install.sh` / `uninstall.sh` (игнорирует локальный CLI рядом). |
| `ANTIGRAVITY_RELEASE_API_URL` | `https://api.github.com/repos/<REPO>/releases/latest` | Переопределить HTTPS-endpoint GitHub Releases API для `self-update`. |

`antigravity-update` также учитывает `XDG_DATA_HOME`, `XDG_CONFIG_HOME` и `XDG_STATE_HOME` (лаунчеры всегда создаются в `~/.local/bin`).

<details>
<summary>Решение проблем</summary>

- **После обновления запускается старая сборка:** выполните `antigravity-update install --mode app --force` (или `--mode ide --force`).
- **Команда не найдена в терминале:** убедитесь, что `~/.local/bin` есть в `PATH` (`export PATH="$HOME/.local/bin:$PATH"`).
- **Не приходят уведомления или не работает таймер:** проверьте `antigravity-update timer status`, `systemctl --user status antigravity-update.timer` и `journalctl --user -u antigravity-update.service -n 30 --no-pager`.

</details>

---

## Миграция и удаление

- **Старые установки в `/opt` и RPM:** `antigravity-update install` обнаруживает каталоги `/opt` и пакеты `antigravity2`, `antigravity2-ide`. Сначала удалите устаревшие RPM (`sudo dnf remove antigravity2 antigravity2-ide` на Workstation или `rpm-ostree uninstall antigravity2 antigravity2-ide` на Atomic).
- **Совместимость с Antigravity 1.x:** при наличии `/usr/share/antigravity` его ярлык сохраняется с суффиксом `-legacy.desktop`, чтобы обе версии оставались доступны параллельно.

```sh
./uninstall.sh --app            # Удалить Antigravity
./uninstall.sh --ide            # Удалить Antigravity IDE
./uninstall.sh --both --purge   # Удалить оба варианта, CLI и конфиг обновлятора
```

Пользовательские профили в `~/.config/Antigravity/` никогда не удаляются.

---

## Разработка и релизы

### Локальные проверки

Все тесты полностью офлайн (сетевые вызовы имитируются, рабочее дерево проверяется на неизменность):

```sh
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --require-hashes -r requirements-dev.txt
make check
```

Отдельные цели: `make compile` (компиляция байткода), `make lint` (`py_compile`, `ruff`, `shellcheck -S info`, `bash -n`) и `make test` (офлайн-набор `unittest`).

### Автоматические релизы и портал

- **Релизы (`.github/workflows/release.yml`):** запускается каждые 4 часа, по `workflow_dispatch` и при push в `main`, затрагивающем входные файлы релиза. Резолвит версии Antigravity и IDE, гоняет проверки на Python `3.10`–`3.14`, штампует `VERSION`, сверяет `SHA256SUMS` и публикует draft-first релизы (`v<X.Y.Z>` или ревизии `v<X.Y.Z>.<N>`). Подробнее: [docs/RELEASING.md](docs/RELEASING.md).
- **Веб-портал (`.github/workflows/pages.yml`):** собирает `site/` скриптом `.github/scripts/build-site.py` (только stdlib) и разворачивает на [GitHub Pages](https://snaplyze.github.io/antigravity-fedora/) при правках портала, ручном запуске и успешных релизах.

---

## Участие и трекер

Задачи, аудиты, идеи, гипотезы и планирование ведутся исключительно в [GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues); порядок работы с issue/PR описан в [CONTRIBUTING.md](CONTRIBUTING.md), нормы сообщества — в [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), инварианты и структура — в [AGENTS.md](AGENTS.md). Вечная документация живёт в этом README, [README.md](README.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/RELEASING.md](docs/RELEASING.md) и `AGENTS.md`; локальные планы и аудиты не используются.

---

## Лицензия

Проект является неофициальным инструментом сообщества, поддерживаемым [snaplyze](https://github.com/snaplyze), и **не связан** с Google.

- Скрипты репозитория, тесты, документация и статический портал (`site/`, за исключением встроенного официального логотипа Antigravity) распространяются под лицензией **MIT** — см. [LICENSE](LICENSE).
- Бинарные сборки Antigravity / Antigravity IDE и официальный логотип Antigravity (в `site/assets/favicon.svg` и `docs/assets/hero-*.png`) остаются проприетарным ПО и товарными знаками Google.
