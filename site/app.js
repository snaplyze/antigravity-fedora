(function () {
  'use strict';

  var STORAGE_THEME = 'agf-theme';
  var STORAGE_LANG = 'agf-lang';

  var STRINGS = {
    en: {
      pageTitle: 'Antigravity for Fedora — Zero-sudo Installer & Atomic Updater',
      pageDesc: 'Unofficial user-local installer and atomic updater for Antigravity and Antigravity IDE on Fedora Workstation and Fedora Atomic desktops (x86_64 and aarch64).',
      skip: 'Skip to main content',
      langGroup: 'Language',
      themePrefix: 'Theme: ',
      themeSystem: 'Auto',
      themeLight: 'Light',
      themeDark: 'Dark',
      themeAnnounce: 'Theme set to ',
      langAnnounce: 'Language switched to English',
      heroKicker: 'User-local installer for Fedora Workstation & Atomic',
      heroTitle: 'Antigravity for Fedora',
      heroLead: 'Unofficial zero-sudo installer and atomic updater for Antigravity and Antigravity IDE. Everything lives inside ~/.local and ~/.config — no RPMs, no rpm-ostree layering, and no reboots.',
      factPlatformsLabel: 'Platforms',
      factVersionsLabel: 'Latest upstream',
      factTrustLabel: 'Verification',
      factTrustValue: 'HTTPS-only + SHA-256',
      ctaVariants: 'Variants & CLI',
      ctaVerify: 'Verify checksums',
      installTabsAria: 'Installation method',
      tabRelease: 'One-line install',
      tabReleaseFull: 'Install from GitHub Releases (Recommended)',
      tabClone: 'Local clone',
      tabCloneFull: 'Alternative: Install from a local clone',
      recommended: 'Recommended',
      flagsLabel: 'bash · direct flags',
      verifyLabel: 'bash · verification',
      copy: 'Copy',
      copied: 'Copied',
      copyFailed: 'Copy failed — select text manually',
      copiedAnnounce: 'Copied to clipboard',
      releaseNote: 'Pick a variant directly or preview every step with --dry-run (no filesystem changes):',
      cloneNote: 'From a user-owned, non-world-writable clone without symlinks, ./install.sh uses the local sibling antigravity-update script; otherwise it downloads and verifies the latest release asset over HTTPS.',
      featuresTitle: 'Engineered for Fedora Workstation & Atomic',
      featuresDesc: 'A single-file Python 3.10+ standard-library CLI with thin POSIX shell shims — no third-party runtime dependencies, no root required for normal operations.',
      feat1Title: 'Zero-root & Fedora Atomic native',
      feat1Desc: 'Installs apps, launchers, icons, and state strictly under ~/.local and ~/.config. Works identically on Workstation, Silverblue, Kinoite, and spins without sudo or rpm-ostree layering.',
      feat2Title: 'Atomic, rollback-safe swaps',
      feat2Desc: 'Extracts under FileLock into a per-run staging directory inside the variant folder, verifies the binary, and switches symlinks atomically with automatic rollback on failure or SIGINT/SIGTERM.',
      feat3Title: 'Hardened extraction & transport',
      feat3Desc: 'Enforces HTTPS-only transfers with downgrade blocking, checks SHA256SUMS and upstream SHA-256 or Content-Length, and streams archives through Python tarfile without external tar.',
      feat4Title: 'Desktop integration & opt-in timer',
      feat4Desc: 'Generates Wayland-ready .desktop launchers, high-res icons, right-click Check for Updates, -legacy coexistence for Antigravity 1.x, and a systemd timer with auto_update disabled by default.',
      variantsTitle: 'Supported variants & CLI',
      variantsDesc: 'Install Antigravity and Antigravity IDE independently or side by side on x86_64 and aarch64. At least 500 MiB free disk space is required before archive downloads.',
      thVariant: 'Variant',
      thMode: 'CLI mode',
      thLauncher: 'Launcher',
      thDir: 'Install directory',
      thCommand: 'Command',
      thPurpose: 'Purpose',
      aliasNote: '(alias agent)',
      cmdStatus: 'Show installed versions, paths, running PIDs, and timer state.',
      cmdCheck: 'Check upstream for newer releases (human-readable or JSON).',
      cmdUpdate: 'Update all installed variants or a single variant.',
      cmdSelfUpdate: 'Update the updater CLI itself from GitHub Releases.',
      cmdTimer: 'Manage the background systemd user timer (10m boot, 6h interval).',
      cmdConfig: 'Toggle opt-in automatic installation (off by default).',
      securityTitle: 'Security model & release verification',
      securityDesc: 'Releases are published automatically from immutable draft-first GitHub Actions pipelines with 40-hex commit SHA pins, minimal job permissions, and hash-pinned dev dependencies.',
      trustChainTitle: 'Verification guarantees',
      trustItem1: '<strong>Immutable GitHub Releases:</strong> remote installs fetch <code>install.sh</code>, <code>antigravity-update</code>, and <code>SHA256SUMS</code> from release tags over HTTPS, never a mutable branch.',
      trustItem2: '<strong>Bounded tarfile staging:</strong> blocks path traversal, symlink/hardlink escapes, special files, setuid/setgid bits, sparse entries, and zip-bombs inside per-variant staging (never <code>/tmp</code>).',
      trustItem3: '<strong>Strict privilege boundary:</strong> <code>sudo</code> is only offered for optional legacy <code>/opt</code> cleanup, previews exact commands first, and never runs in non-TTY environments (even with <code>--yes</code>).',
      artifactsTitle: 'Direct release assets',
      artInstall: 'Bootstrap installer shim',
      artCli: 'Single-file Python 3.10+ CLI',
      artSums: 'Release SHA-256 checksums',
      artDocs: 'Full documentation & architecture',
      verifySummary: 'Verify downloaded release assets independently',
      opsTitle: 'Updates, migration & clean removal',
      opsDesc: 'Background checks only notify out of the box. Legacy RPM packages are replaced cleanly without layering.',
      opsTimerTitle: 'Inspect timer or migrate from RPM',
      opsTimerDesc: 'Check background service logs or remove legacy antigravity2 / antigravity2-ide RPMs before installing into ~/.local.',
      opsRemoveTitle: 'Uninstall cleanly',
      opsRemoveDesc: 'Pass --self (or --purge) once no variants remain to also remove the CLI and its config. Profiles in ~/.config/Antigravity/ are never deleted.',
      disclaimer: 'Unofficial community project maintained by snaplyze; not affiliated with or endorsed by Google. Repository scripts, tests, docs, and static portal (site/, excluding the embedded official Antigravity logo) are MIT-licensed; upstream Antigravity binaries and the official Antigravity logo remain proprietary software and trademarks of Google.',
      footerRepo: 'Repository',
      footerReleases: 'Releases',
      footerIssues: 'Issues',
      footerLicense: 'License'
    },
    ru: {
      pageTitle: 'Antigravity для Fedora — установщик без sudo и атомарный обновлятор',
      pageDesc: 'Неофициальный пользовательский установщик и атомарный автообновлятор Antigravity и Antigravity IDE для Fedora Workstation и Fedora Atomic (x86_64 и aarch64).',
      skip: 'Перейти к основному содержимому',
      langGroup: 'Язык',
      themePrefix: 'Тема: ',
      themeSystem: 'Авто',
      themeLight: 'Светлая',
      themeDark: 'Тёмная',
      themeAnnounce: 'Тема переключена: ',
      langAnnounce: 'Язык переключён на русский',
      heroKicker: 'Пользовательский установщик для Fedora Workstation и Atomic',
      heroTitle: 'Antigravity для Fedora',
      heroLead: 'Неофициальный установщик без sudo и атомарный автообновлятор Antigravity и Antigravity IDE. Всё ставится в ~/.local и ~/.config — без RPM, без наслоения rpm-ostree и без перезагрузок.',
      factPlatformsLabel: 'Платформы',
      factVersionsLabel: 'Актуальный апстрим',
      factTrustLabel: 'Проверка',
      factTrustValue: 'Только HTTPS + SHA-256',
      ctaVariants: 'Варианты и CLI',
      ctaVerify: 'Проверка сумм',
      installTabsAria: 'Способ установки',
      tabRelease: 'Одна команда',
      tabReleaseFull: 'Установка из GitHub Releases (рекомендуется)',
      tabClone: 'Локальная копия',
      tabCloneFull: 'Альтернатива: установка из локальной копии',
      recommended: 'Рекомендуется',
      flagsLabel: 'bash · прямые флаги',
      verifyLabel: 'bash · проверка',
      copy: 'Копировать',
      copied: 'Скопировано',
      copyFailed: 'Не удалось скопировать — выделите текст вручную',
      copiedAnnounce: 'Скопировано в буфер обмена',
      releaseNote: 'Выберите вариант сразу или посмотрите шаги с --dry-run (без изменения файлов):',
      cloneNote: 'Из принадлежащего пользователю локального каталога без прав записи для всех и без симлинков ./install.sh использует соседний antigravity-update; иначе скачивает и проверяет последний релиз по HTTPS.',
      featuresTitle: 'Сделано для Fedora Workstation и Atomic',
      featuresDesc: 'Однофайловый CLI на стандартной библиотеке Python 3.10+ и тонкие shell-обёртки — ноль сторонних зависимостей в рантайме и без root при обычной работе.',
      feat1Title: 'Без root и нативно для Atomic',
      feat1Desc: 'Приложения, лаунчеры, иконки и состояние хранятся только в ~/.local и ~/.config. Одинаково чисто работает на Workstation, Silverblue, Kinoite и спинах без sudo и rpm-ostree.',
      feat2Title: 'Атомарное переключение и откат',
      feat2Desc: 'Распаковка под FileLock в staging внутри каталога варианта, проверка бинарника и атомарная замена симлинков с автоматическим откатом при ошибке или SIGINT/SIGTERM.',
      feat3Title: 'Защищённый транспорт и распаковка',
      feat3Desc: 'Только HTTPS с защитой от downgrade-редиректов, проверка SHA256SUMS и SHA-256 / Content-Length апстрима, потоковая распаковка через Python tarfile без внешнего tar.',
      feat4Title: 'Интеграция с рабочим столом и таймер',
      feat4Desc: 'Ярлыки .desktop с Wayland, иконки высокого разрешения, пункт Check for Updates, сосуществование с Antigravity 1.x (-legacy) и таймер systemd с opt-in автообновлением.',
      variantsTitle: 'Поддерживаемые варианты и CLI',
      variantsDesc: 'Antigravity и Antigravity IDE ставятся независимо или рядом на x86_64 и aarch64. Перед загрузкой архива требуется минимум 500 MiB свободного места.',
      thVariant: 'Вариант',
      thMode: 'Режим CLI',
      thLauncher: 'Лаунчер',
      thDir: 'Каталог установки',
      thCommand: 'Команда',
      thPurpose: 'Назначение',
      aliasNote: '(алиас agent)',
      cmdStatus: 'Показать установленные версии, пути, запущенные PID и статус таймера.',
      cmdCheck: 'Проверить обновления в апстриме (обычный вывод или JSON).',
      cmdUpdate: 'Обновить все установленные варианты или только выбранный.',
      cmdSelfUpdate: 'Обновить сам CLI-обновлятор из GitHub Releases.',
      cmdTimer: 'Управление фоновым таймером systemd (10 мин после старта, каждые 6 ч).',
      cmdConfig: 'Включение/выключение opt-in автоустановки (по умолчанию выключено).',
      securityTitle: 'Модель безопасности и проверка релизов',
      securityDesc: 'Релизы публикуются автоматически через draft-first GitHub Actions с 40-hex SHA-пинами экшенов, минимальными правами и хеш-пинингом dev-зависимостей.',
      trustChainTitle: 'Гарантии проверки',
      trustItem1: '<strong>Неизменяемые GitHub Releases:</strong> удалённая установка загружает <code>install.sh</code>, <code>antigravity-update</code> и <code>SHA256SUMS</code> из тегов релиза по HTTPS, а не из изменяемой ветки.',
      trustItem2: '<strong>Безопасный staging через tarfile:</strong> блокирует path traversal, побеги через симлинки/хардлинки, спецфайлы, setuid/setgid, sparse-записи и zip-бомбы внутри каталога варианта (не <code>/tmp</code>).',
      trustItem3: '<strong>Строгая граница привилегий:</strong> <code>sudo</code> предлагается лишь для опциональной очистки старого <code>/opt</code>, всегда с предпросмотром команд и никогда в non-TTY (даже с <code>--yes</code>).',
      artifactsTitle: 'Прямые файлы релиза',
      artInstall: 'Bootstrap-обёртка установки',
      artCli: 'Однофайловый CLI на Python 3.10+',
      artSums: 'Контрольные суммы SHA-256',
      artDocs: 'Полная документация и архитектура',
      verifySummary: 'Независимая проверка скачанных файлов релиза',
      opsTitle: 'Обновления, миграция и чистое удаление',
      opsDesc: 'По умолчанию фоновый таймер только уведомляет о новых версиях. Устаревшие RPM удаляются чисто без наслоения.',
      opsTimerTitle: 'Логи таймера и миграция с RPM',
      opsTimerDesc: 'Проверьте журнал фоновой службы или удалите устаревшие пакеты antigravity2 / antigravity2-ide перед установкой в ~/.local.',
      opsRemoveTitle: 'Чистое удаление',
      opsRemoveDesc: 'Передайте --self (или --purge), когда вариантов не осталось, чтобы удалить CLI и его конфиг. Профили в ~/.config/Antigravity/ никогда не удаляются.',
      disclaimer: 'Неофициальный проект сообщества, поддерживаемый snaplyze; не связан с Google. Скрипты репозитория, тесты, документация и статический портал (site/, кроме встроенного официального логотипа Antigravity) распространяются под лицензией MIT; бинарные сборки и официальный логотип Antigravity остаются проприетарным ПО и товарными знаками Google.',
      footerRepo: 'Репозиторий',
      footerReleases: 'Релизы',
      footerIssues: 'Задачи',
      footerLicense: 'Лицензия'
    }
  };

  var liveStatus = document.getElementById('live-status');
  var currentLang = 'en';
  var currentTheme = 'system';

  function announce(msg) {
    if (!liveStatus) return;
    liveStatus.textContent = '';
    window.setTimeout(function () {
      liveStatus.textContent = msg;
    }, 20);
  }

  function safeStorageGet(key) {
    try {
      return localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function safeStorageSet(key, val) {
    try {
      if (val === null) localStorage.removeItem(key);
      else localStorage.setItem(key, val);
    } catch (_) {}
  }

  function detectInitialLang() {
    var saved = safeStorageGet(STORAGE_LANG);
    if (saved === 'en' || saved === 'ru') return saved;
    var langs = (navigator.languages && navigator.languages.length)
      ? navigator.languages
      : [navigator.language || 'en'];
    for (var i = 0; i < langs.length; i++) {
      if (typeof langs[i] !== 'string') continue;
      var code = langs[i].toLowerCase();
      if (code === 'ru' || code.indexOf('ru-') === 0 || code.indexOf('ru_') === 0) {
        return 'ru';
      }
      if (code === 'en' || code.indexOf('en-') === 0 || code.indexOf('en_') === 0) {
        return 'en';
      }
    }
    return 'en';
  }

  function applyLang(lang, shouldAnnounce) {
    if (lang !== 'en' && lang !== 'ru') lang = 'en';
    currentLang = lang;
    var dict = STRINGS[lang];
    document.documentElement.lang = lang;
    document.title = dict.pageTitle;
    var descMeta = document.querySelector('meta[name="description"]');
    if (descMeta) descMeta.setAttribute('content', dict.pageDesc);

    var textNodes = document.querySelectorAll('[data-i18n]');
    for (var i = 0; i < textNodes.length; i++) {
      var key = textNodes[i].getAttribute('data-i18n');
      if (Object.prototype.hasOwnProperty.call(dict, key)) {
        textNodes[i].textContent = dict[key];
      }
    }

    var htmlNodes = document.querySelectorAll('[data-i18n-html]');
    for (var j = 0; j < htmlNodes.length; j++) {
      var hkey = htmlNodes[j].getAttribute('data-i18n-html');
      if (Object.prototype.hasOwnProperty.call(dict, hkey)) {
        htmlNodes[j].innerHTML = dict[hkey];
      }
    }

    var ariaNodes = document.querySelectorAll('[data-i18n-aria]');
    for (var k = 0; k < ariaNodes.length; k++) {
      var akey = ariaNodes[k].getAttribute('data-i18n-aria');
      if (Object.prototype.hasOwnProperty.call(dict, akey)) {
        ariaNodes[k].setAttribute('aria-label', dict[akey]);
      }
    }

    var langBtns = document.querySelectorAll('[data-lang]');
    for (var n = 0; n < langBtns.length; n++) {
      langBtns[n].setAttribute('aria-pressed', String(langBtns[n].getAttribute('data-lang') === lang));
    }

    var copiedBtns = document.querySelectorAll('[data-copied="true"]');
    for (var c = 0; c < copiedBtns.length; c++) {
      copiedBtns[c].removeAttribute('data-copied');
    }

    var docsLink = document.getElementById('docs-link');
    var repo = document.body.getAttribute('data-repo');
    if (docsLink && repo) {
      docsLink.href = lang === 'ru'
        ? 'https://github.com/' + repo + '/blob/main/README.ru.md#безопасность-и-проверка'
        : 'https://github.com/' + repo + '#security-and-verification';
    }

    updateThemeLabel();
    if (shouldAnnounce) announce(dict.langAnnounce);
  }

  function updateThemeLabel() {
    var label = document.getElementById('theme-label');
    if (!label) return;
    var dict = STRINGS[currentLang];
    if (currentTheme === 'light') label.textContent = dict.themeLight;
    else if (currentTheme === 'dark') label.textContent = dict.themeDark;
    else label.textContent = dict.themeSystem;
  }

  function applyTheme(theme, shouldAnnounce) {
    if (theme !== 'light' && theme !== 'dark') theme = 'system';
    currentTheme = theme;
    if (theme === 'system') {
      document.documentElement.removeAttribute('data-theme');
      safeStorageSet(STORAGE_THEME, null);
    } else {
      document.documentElement.setAttribute('data-theme', theme);
      safeStorageSet(STORAGE_THEME, theme);
    }
    updateThemeLabel();
    if (shouldAnnounce) {
      var dict = STRINGS[currentLang];
      var name = theme === 'light' ? dict.themeLight : theme === 'dark' ? dict.themeDark : dict.themeSystem;
      announce(dict.themeAnnounce + name);
    }
  }

  function initTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"]'));
    if (!tabs.length) return;

    function activateTab(tab, moveFocus) {
      for (var i = 0; i < tabs.length; i++) {
        var t = tabs[i];
        var active = t === tab;
        t.setAttribute('aria-selected', String(active));
        t.setAttribute('tabindex', active ? '0' : '-1');
        var panel = document.getElementById(t.getAttribute('aria-controls'));
        if (panel) {
          panel.hidden = !active;
          panel.classList.toggle('is-active', active);
        }
      }
      if (moveFocus) tab.focus();
    }

    for (var i = 0; i < tabs.length; i++) {
      (function (tab, index) {
        tab.addEventListener('click', function () {
          activateTab(tab, false);
        });
        tab.addEventListener('keydown', function (ev) {
          var next = null;
          if (ev.key === 'ArrowRight') next = tabs[(index + 1) % tabs.length];
          else if (ev.key === 'ArrowLeft') next = tabs[(index - 1 + tabs.length) % tabs.length];
          else if (ev.key === 'Home') next = tabs[0];
          else if (ev.key === 'End') next = tabs[tabs.length - 1];
          if (next) {
            ev.preventDefault();
            activateTab(next, true);
          }
        });
      })(tabs[i], i);
    }

    activateTab(tabs[0], false);
  }

  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var prev = document.activeElement;
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      try {
        var ok = document.execCommand('copy');
        document.body.removeChild(area);
        if (prev && typeof prev.focus === 'function') prev.focus();
        if (ok) resolve();
        else reject(new Error('execCommand copy failed'));
      } catch (err) {
        document.body.removeChild(area);
        if (prev && typeof prev.focus === 'function') prev.focus();
        reject(err);
      }
    });
  }

  function initCopyButtons() {
    var btns = document.querySelectorAll('[data-copy-target]');
    for (var i = 0; i < btns.length; i++) {
      (function (btn) {
        var resetTimer = null;
        btn.addEventListener('click', function () {
          var targetId = btn.getAttribute('data-copy-target');
          var el = document.getElementById(targetId);
          if (!el) return;
          var text = (el.textContent || '').trim();
          var labelSpan = btn.querySelector('span');
          var origKey = labelSpan ? labelSpan.getAttribute('data-i18n') : null;
          copyText(text).then(function () {
            var dict = STRINGS[currentLang];
            btn.setAttribute('data-copied', 'true');
            if (labelSpan) labelSpan.textContent = dict.copied;
            announce(dict.copiedAnnounce);
            if (resetTimer) window.clearTimeout(resetTimer);
            resetTimer = window.setTimeout(function () {
              btn.removeAttribute('data-copied');
              if (labelSpan && origKey && STRINGS[currentLang][origKey]) {
                labelSpan.textContent = STRINGS[currentLang][origKey];
              }
            }, 2200);
          }).catch(function () {
            announce(STRINGS[currentLang].copyFailed);
          });
        });
      })(btns[i]);
    }
  }

  var savedTheme = safeStorageGet(STORAGE_THEME);
  applyTheme(savedTheme === 'light' || savedTheme === 'dark' ? savedTheme : 'system', false);
  applyLang(detectInitialLang(), false);
  initTabs();
  initCopyButtons();

  var langButtons = document.querySelectorAll('[data-lang]');
  for (var i = 0; i < langButtons.length; i++) {
    langButtons[i].addEventListener('click', function () {
      var nextLang = this.getAttribute('data-lang');
      safeStorageSet(STORAGE_LANG, nextLang);
      applyLang(nextLang, true);
    });
  }

  var themeToggle = document.getElementById('theme-toggle');
  if (themeToggle) {
    themeToggle.addEventListener('click', function () {
      var order = ['system', 'dark', 'light'];
      var next = order[(order.indexOf(currentTheme) + 1) % order.length];
      applyTheme(next, true);
    });
  }
})();
