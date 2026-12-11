# ⌨️ Команди

[← Вікі](README.md)

**Для щоденної роботи команди майже не потрібні:** служби й звук Pi — в її панелі («Система» → «Пристрої»).
Усе нижче — на **Mac** у `~/Documents/Projects/radio`, якщо не сказано інше.

Підказка в терміналі: `./r345` без параметрів.

## Найчастіші

| Команда | Що робить |
| --- | --- |
| `./r345 up` | уся система; якщо дім на Pi — лише Whisper |
| `Ctrl+C` або `./r345 stop` | зупинити все |
| `./r345 status` | що працює |
| `./r345 link` | посилання з ключем панелі цього пристрою — у буфер обміну (без `pbcopy` — друкує) |
| `./r345 restart panel` | перезапустити одну службу (або `asr`, `node`, `api`, `tunnel`) |
| `.venv/bin/python -m server.api.local_dashboard --open` | відкрити панель |

`./r345 up` без параметрів читає з `.env` `RADIO345_PROFILE` і `RADIO345_ONLY` (що запускати; `tunnel` відкриває Mini App назовні).

## Перевірка й обслуговування

| Команда | Що робить |
| --- | --- |
| `./r345 update` | код цього пристрою з GitHub (лише вперед, за збою — попередній коміт), потім перезапуск служб. Оновлення бачить лише запушене. Під systemd — те саме кнопкою в панелі |
| `./r345 doctor` | усе одним поглядом: служби, база, діагностика цього пристрою; на macOS — ще підпис iPhone |
| `tools/ios_reinstall.sh --force` | поставити застосунок на iPhone зараз |
| `.venv/bin/python -m tools.manage_database export` | словники у файл; `restore --from …` — відновити базу |

Лабораторія — [lab.md](lab.md).

## Під systemd (наприклад, Pi: каталог `~/radio345-hub`)

| Команда | Коли |
| --- | --- |
| `./r345 status` або `./r345 doctor` | що працює |
| `journalctl -u radio345-asr -f` | журнал (Ctrl+C — вийти) |
| `sudo sh deploy/hub/install.sh --units` | лише якщо панель просить після оновлення коду |

## Що лежить поза проєктом

Лише знімок застосунку iPhone для продовження підпису: `~/Library/Application Support/radio345/ios` (до ~80 МБ; macOS не пускає фонові
процеси в `~/Documents`). Прибрати: `tools/ios_reinstall.sh --remove-agent`, потім `rm -r ~/Library/Application\ Support/radio345`.
