<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-ru-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-ru-light.svg">
  <img alt="Antigravity Fedora — Установщик и атомарный автообновлятор Antigravity и Antigravity IDE для Fedora без sudo и RPM" src="docs/assets/banner-ru-dark.svg" width="100%">
</picture>

<br>

[English](README.md) &nbsp;·&nbsp; **Русский**

<br>

[![CI](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml/badge.svg)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/ci.yml)
[![CodeQL](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml/badge.svg)](https://github.com/snaplyze/antigravity-fedora/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/snaplyze/antigravity-fedora?display_name=tag&color=38BDF8)](https://github.com/snaplyze/antigravity-fedora/releases/latest)
[![Fedora Workstation & Atomic](https://img.shields.io/badge/Fedora-Workstation%20%26%20Atomic-3C6EB4?logo=fedora&logoColor=white)](https://fedoraproject.org/)
[![Python 3.10+ stdlib](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10B981.svg)](LICENSE)

<p>
  Неофициальный пользовательский установщик и автообновлятор <strong>Antigravity</strong> и <strong>Antigravity IDE</strong> для Fedora Workstation и Fedora Atomic (Silverblue, Kinoite и других редакций).<br>
  Всё устанавливается в домашний каталог (<code>~/.local</code> и <code>~/.config</code>) — без <code>sudo</code>, без RPM-пакетов, без наслоения <code>rpm-ostree</code> и без перезагрузок.
</p>

<p>
  <a href="#быстрый-старт">Быстрый старт</a> &nbsp;·&nbsp;
  <a href="#ключевые-возможности">Возможности</a> &nbsp;·&nbsp;
  <a href="#варианты-установки">Варианты</a> &nbsp;·&nbsp;
  <a href="#справочник-cli">CLI</a> &nbsp;·&nbsp;
  <a href="#фоновые-обновления">Обновления</a> &nbsp;·&nbsp;
  <a href="#безопасность">Безопасность</a> &nbsp;·&nbsp;
  <a href="#решение-проблем">Решение проблем</a>
</p>

</div>

> [!NOTE]
> Это независимый проект сообщества, не связанный с Google. Устанавливаемые бинарные сборки Antigravity являются проприетарными и распространяются на условиях Google.

---

## Быстрый старт

Установите актуальный проверенный релиз `antigravity-update` и запустите интерактивную настройку одной командой:

```bash
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh)
```

Предварительный просмотр без изменения системы или неинтерактивная установка конкретного варианта:

```bash
# Пробный запуск без записи файлов и изменения симлинков
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --dry-run

# Прямая установка Antigravity или Antigravity IDE
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode app -y
bash <(curl -fsSL https://github.com/snaplyze/antigravity-fedora/releases/latest/download/install.sh) --mode ide -y
```

<details>
<summary><strong>Установка из локальной копии репозитория</strong></summary>

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
./install.sh
```

При запуске из принадлежащего пользователю локального каталога без прав на запись для всех и без симлинков `./install.sh` использует соседний файл `antigravity-update`; в остальных случаях скрипт скачивает последний релиз по HTTPS и проверяет его контрольную сумму по `SHA256SUMS`.

</details>

<details>
<summary><strong>Основные флаги установки (<code>install.sh</code> / <code>antigravity-update install</code>)</strong></summary>

| Флаг | Назначение |
| --- | --- |
| `--mode app\|ide\|agent` | Выбор **Antigravity** (`app`, алиас `agent`) или **Antigravity IDE** (`ide`). Если не указан — запрашивается интерактивно. |
| `--dry-run` | Показать планируемые действия без сохранения файлов и изменения ссылок. |
| `-y`, `--yes` | Автоматически подтверждать интерактивные запросы. |
| `--force` | Принудительно переустановить вариант, даже если уже стоит последняя версия. |
| `--defer-if-running` | Пропустить установку или обновление, если приложение сейчас запущено. |
| `--no-timer` | Не включать пользовательский таймер обновлений `systemd`. |
| `--url URL` | Переопределить URL архива апстрима. |

Полный список параметров: `./install.sh --help` или `antigravity-update install --help`.

</details>

---

## Ключевые возможности

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Без root и нативно для Fedora Atomic</h3>
      Приложения, лаунчеры, иконки и конфигурация хранятся только в <code>~/.local</code> и <code>~/.config</code>. Одинаково чисто работает в Fedora Workstation, Silverblue, Kinoite и других спинах без <code>sudo</code>, RPM и <code>rpm-ostree</code>.
    </td>
    <td width="50%" valign="top">
      <h3>Атомарные обновления с откатом</h3>
      Архив распаковывается в изолированный staging-каталог внутри директории варианта, проверяется исполняемый файл, после чего симлинки переключаются атомарно. При ошибке или прерывании (<code>SIGINT</code>/<code>SIGTERM</code>) выполняется автоматический откат.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Усиленная безопасность и распаковка</h3>
      Только HTTPS (с защитой от downgrade-редиректов), проверка релизных артефактов по <code>SHA256SUMS</code>, проверка SHA-256 или <code>Content-Length</code> архивов апстрима и защищённая потоковая распаковка через Python <code>tarfile</code> без внешнего <code>tar</code>.
    </td>
    <td width="50%" valign="top">
      <h3>Полноценная интеграция с рабочим столом</h3>
      Генерирует точные <code>.desktop</code>-файлы с поддержкой Wayland, иконки высокого разрешения, пункт контекстного меню <strong>Check for Updates</strong> и автоматическое сосуществование с Antigravity 1.x через суффикс <code>-legacy</code>.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Фоновые уведомления и opt-in автообновление</h3>
      Лёгкий пользовательский таймер <code>systemd</code> (через 10 минут после загрузки и каждые 6 часов) проверяет сеть через <code>nm-online</code> и отправляет кликабельные уведомления. Автоустановка обновлений выключена по умолчанию (<code>auto_update: false</code>).
    </td>
    <td width="50%" valign="top">
      <h3>Ноль внешних Python-зависимостей</h3>
      <code>antigravity-update</code> — однофайловый CLI на стандартной библиотеке Python 3.10+. Обёртки <code>install.sh</code> и <code>uninstall.sh</code> используют только <code>bash</code>, <code>python3</code>, <code>curl</code>, <code>sha256sum</code> и <code>stat</code>.
    </td>
  </tr>
</table>

---

## Варианты установки

Оба варианта можно устанавливать независимо или одновременно на архитектурах `x86_64` и `aarch64`:

| Вариант | Режим CLI | Лаунчер | Каталог установки | Назначение в меню приложений |
| --- | --- | --- | --- | --- |
| **Antigravity** | `--mode app` *(алиас `agent`)* | `~/.local/bin/antigravity` | `~/.local/share/antigravity-fedora/app/` | Agentic AI Workspace (`Development;IDE;`) |
| **Antigravity IDE** | `--mode ide` | `~/.local/bin/antigravity-ide` | `~/.local/share/antigravity-fedora/ide/` | AI Code Editor (`Development;IDE;`) |

### Требования

- **ОС:** Актуальный выпуск Fedora (Workstation, Silverblue, Kinoite или другой десктопный спин) на `x86_64` или `aarch64`.
- **Среда выполнения:** Python 3.10 или новее (только стандартная библиотека).
- **Утилиты для скриптов-обёрток:** `bash`, `curl`, `sha256sum` и `stat`.
- **Диск и PATH:** Минимум `500 MiB` свободного места перед загрузкой архива и наличие `~/.local/bin` в переменной `PATH`.
- **Опционально:** Пользовательская сессия `systemd` для фонового таймера и уведомлений рабочего стола.

---

## Как это работает

Каждая установка и обновление защищены эксклюзивной блокировкой `FileLock` и никогда не изменяют активную версию «на месте»:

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

<details>
<summary><strong>Структура файлов в домашнем каталоге</strong></summary>

| Путь | Назначение |
| --- | --- |
| `~/.local/share/antigravity-fedora/app/` | Версии Antigravity, временный staging-каталог и симлинк `current`. |
| `~/.local/share/antigravity-fedora/ide/` | Версии Antigravity IDE, временный staging-каталог и симлинк `current`. |
| `~/.local/bin/antigravity` | Симлинк запуска Antigravity. |
| `~/.local/bin/antigravity-ide` | Симлинк запуска Antigravity IDE. |
| `~/.local/bin/antigravity-update` | Однофайловый CLI-обновлятор. |
| `~/.local/share/applications/` | Сгенерированные `.desktop`-файлы (и сохранённые `-legacy` при наличии v1.x). |
| `~/.local/share/icons/hicolor/512x512/apps/` | Извлечённые иконки приложений. |
| `~/.config/antigravity-update/config.json` | Настройки автообновления и таймера. |
| `~/.config/systemd/user/antigravity-update.{service,timer}` | Юниты фоновой проверки обновлений. |
| `~/.local/state/antigravity-update/` | Файл блокировки и состояние дедупликации уведомлений. |

Подробное описание архитектуры доступно в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

</details>

---

## Справочник CLI

| Команда | Описание |
| --- | --- |
| `antigravity-update install` | Установка Antigravity (`--mode app`) или Antigravity IDE (`--mode ide`). |
| `antigravity-update status` | Показать установленные версии, пути, запущенные PID и статус таймера. |
| `antigravity-update check` | Проверить наличие обновлений в апстриме (`--mode app\|ide\|all`, `--json`). |
| `antigravity-update update` | Обновить все установленные варианты или один выбранный (`--mode app\|ide`). |
| `antigravity-update self-update` | Обновить сам `antigravity-update` из GitHub Releases (`--dry-run`, `--force`). |
| `antigravity-update timer` | Управление фоновым таймером (`enable`, `disable`, `status`). |
| `antigravity-update config` | Просмотр или изменение конфигурации (`--show`, `--auto-update on\|off`). |
| `antigravity-update uninstall` | Интерактивное или явное удаление приложений и (опционально) самого CLI. |

```bash
# Проверить установленные версии и запущенные процессы
antigravity-update status

# Проверить обновления (обычный вывод или JSON)
antigravity-update check
antigravity-update check --json

# Обновить все установленные варианты или только один
antigravity-update update
antigravity-update update --mode app
antigravity-update update --mode ide

# Обновить сам инструмент antigravity-update
antigravity-update self-update
```

---

## Фоновые обновления

При установке по умолчанию включается `antigravity-update.timer` (`OnBootSec=10m`, `OnUnitActiveSec=6h`, `RandomizedDelaySec=15m`, `Persistent=true`). Служба проверяет наличие сети через `nm-online`, убеждается в доступности демона уведомлений по D-Bus и показывает кликабельное уведомление при выходе новой версии. Также проверить обновления можно вручную через правый клик по ярлыку приложения (**Check for Updates**).

```bash
antigravity-update timer status
antigravity-update timer enable
antigravity-update timer disable

antigravity-update config --show
antigravity-update config --auto-update on|off
```

> [!TIP]
> Автоматическая установка обновлений работает строго по принципу **opt-in** (`auto_update: false` по умолчанию). Из коробки фоновый таймер только уведомляет о выходе новой версии.

---

## Конфигурация

Скрипты-обёртки и `antigravity-update` поддерживают следующие переменные окружения:

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `ANTIGRAVITY_RELEASE_REPO` | `snaplyze/antigravity-fedora` | Репозиторий GitHub для `install.sh`, `uninstall.sh` и `antigravity-update self-update`. |
| `ANTIGRAVITY_RELEASE_BASE_URL` | Формируется из репозитория | Переопределить базовый URL загрузки релизов для `install.sh` и `uninstall.sh` (игнорирует локальный CLI рядом; удобно для зеркал и тестов). |
| `ANTIGRAVITY_RELEASE_API_URL` | `https://api.github.com/repos/<ANTIGRAVITY_RELEASE_REPO>/releases/latest` | Переопределить endpoint GitHub Releases API (только HTTPS) для `antigravity-update self-update`. |

`antigravity-update` также учитывает `XDG_DATA_HOME`, `XDG_CONFIG_HOME` и `XDG_STATE_HOME` (лаунчеры всегда размещаются в `~/.local/bin`).

---

## Безопасность

Инструмент спроектирован с защитой от компрометации сети и некорректных архивов:

- **Без root при обычной работе:** установка, обновления, интеграция с рабочим столом и фоновый таймер выполняются исключительно от имени текущего пользователя.
- **Проверенный bootstrap из релизов:** удалённая установка загружает `install.sh`, `antigravity-update` и `SHA256SUMS` из неизменяемых GitHub Releases по HTTPS с блокировкой downgrade-редиректов HTTPS → HTTP.
- **Защищённая потоковая распаковка:** архивы распаковываются напрямую через Python `tarfile` в staging-каталог внутри директории варианта (не в `/tmp`) с блокировкой path traversal, побега через симлинки/хардлинки/спецфайлы, битов setuid/setgid, sparse-записей и zip-бомб.
- **Ограничения размеров и места:** строгие лимиты размера ответов API, контрольных сумм и метаданных, ограниченный разбор Electron ASAR при извлечении иконок и проверка наличия минимум `500 MiB` свободного места перед загрузкой.
- **Строгая граница привилегий:** `sudo` предлагается только для опциональной очистки устаревших каталогов в `/opt` и системных файлов — точные команды всегда показываются заранее (с запросом подтверждения, если в TTY не передан `--yes`), а в non-TTY режиме `sudo` не вызывается никогда (даже с `--yes`).

Сообщить об уязвимости конфиденциально можно по правилам [SECURITY.md](SECURITY.md) через [GitHub Security Advisories](https://github.com/snaplyze/antigravity-fedora/security/advisories/new).

---

## Миграция и удаление

### Миграция с устаревших установок

- **Старые установки в `/opt` и RPM-пакеты:** `antigravity-update install` автоматически обнаруживает прежние каталоги в `/opt` и устаревшие RPM-пакеты (`antigravity2`, `antigravity2-ide`) и помогает перенести установку в `~/.local`.
- **Совместимость с Antigravity 1.x:** если в системе установлен Antigravity 1.x (`/usr/share/antigravity`), его ярлык сохраняется с суффиксом `-legacy.desktop`, чтобы обе версии оставались доступны параллельно.

При переходе с устаревших RPM-пакетов сначала удалите их:

```bash
# Fedora Workstation
sudo dnf remove antigravity2 antigravity2-ide

# Fedora Atomic (Silverblue / Kinoite)
rpm-ostree uninstall antigravity2 antigravity2-ide
```

### Полное удаление

```bash
antigravity-update uninstall         # Интерактивное удаление
./uninstall.sh --app                 # Удалить Antigravity
./uninstall.sh --ide                 # Удалить Antigravity IDE
./uninstall.sh --both                # Удалить оба варианта
```

Добавьте флаг `--self` (или `--purge`), чтобы дополнительно удалить `~/.local/bin/antigravity-update` и `~/.config/antigravity-update`, когда не останется установленных вариантов. Пользовательские профили приложений в `~/.config/Antigravity/` никогда не удаляются. Полная справка: `antigravity-update uninstall --help` или `./uninstall.sh --help`.

---

## Решение проблем

<details>
<summary><strong><code>antigravity-update status</code> показывает новую версию, но запускается старая сборка</strong></summary>

Выполните принудительную переустановку нужного варианта:

```bash
antigravity-update install --mode app --force
# или для Antigravity IDE:
antigravity-update install --mode ide --force
```

</details>

<details>
<summary><strong>Команды <code>antigravity-update</code>, <code>antigravity</code> или <code>antigravity-ide</code> не находятся в терминале</strong></summary>

Убедитесь, что `~/.local/bin` добавлен в переменную `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Добавьте эту строку в `~/.bashrc`, `~/.zshrc` или профиль вашей оболочки, чтобы настройка сохранялась между сессиями.

</details>

<details>
<summary><strong>Не приходят фоновые уведомления об обновлениях</strong></summary>

Проверьте состояние пользовательского таймера `systemd` и журнал службы:

```bash
antigravity-update timer status
systemctl --user status antigravity-update.timer
journalctl --user -u antigravity-update.service -n 30 --no-pager
```

Для показа кликабельных уведомлений требуется запущенный или активируемый через D-Bus демон уведомлений рабочего стола.

</details>

---

## Разработка

Все тесты полностью офлайн (сетевые вызовы имитируются, а состояние рабочего дерева проверяется на неизменность):

```bash
git clone https://github.com/snaplyze/antigravity-fedora.git
cd antigravity-fedora
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --require-hashes -r requirements-dev.txt
make check
```

Отдельные цели `Makefile`:

```bash
make compile   # Проверка компиляции байткода Python
make lint      # py_compile, ruff, shellcheck -S info, bash -n
make test      # Полный набор офлайн-тестов unittest
```

---

## Документация

| Документ | Описание |
| --- | --- |
| [README (English)](README.md) | Основная документация на английском языке. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Компоненты, структура установки, процесс обновления и модель безопасности (EN). |
| [docs/RELEASING.md](docs/RELEASING.md) | Автоматическая публикация релизов по версии апстрима, правила ревизий и проверки (EN). |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Настройка окружения, правила коммитов и процесс PR (EN). |
| [SECURITY.md](SECURITY.md) | Политика сообщения об уязвимостях и область действия (EN). |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | Нормы поведения в сообществе (EN). |
| [GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues) | Трекер задач: планы, аудиты, идеи, гипотезы и сообщения об ошибках. |

---

## Участие и лицензия

Вклад в проект приветствуется — ознакомьтесь с [CONTRIBUTING.md](CONTRIBUTING.md) и правилами [Code of Conduct](CODE_OF_CONDUCT.md). Задачи, планы и аудиты проекта ведутся в [GitHub Issues](https://github.com/snaplyze/antigravity-fedora/issues); в репозитории остаются вечные документы, а устаревшие плановые файлы заморожены и удаляются после снятия зависимостей.

Проект распространяется под лицензией [MIT License](LICENSE). Проприетарные бинарные файлы Antigravity, устанавливаемые инструментом, регулируются условиями Google.

<div align="center">
  <sub>Поддерживается <a href="https://github.com/snaplyze">@snaplyze</a> · <a href="README.md">Read in English</a></sub>
</div>
