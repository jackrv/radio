# ⚙️ Запуск і служби

[← Вікі](README.md)

## Mac: `r345`

Профіль — `--profile` або `RADIO345_PROFILE` у `.env`: `mac-dev` або `pi`. Стек однаковий: ефір, розпізнавання
Whisper tiny (`.local-data/models/whisper-tiny`), бот, панель, API Mini App; на Mac ще лабораторія. Одночасно — лише один
пристрій: другий бот зупиняє свою службу. Перед запуском на Mac зупиніть служби Pi.

| Команда | Дія |
| --- | --- |
| `./r345 up` | `RADIO345_PROFILE` і `RADIO345_ONLY` з `.env`; `--profile`, `--only node asr` — явно |
| `./r345 status` / `stop` / `restart [процес …]` | стан / зупинити / перезапустити |
| `./r345 home [pi \| mac \| off \| rollback]` | де працює система: показати, перенести, вимкнути ([команди](commands.md)) |
| `./r345 link` | посилання з ключем панелі дому — у буфер обміну |
| `./r345 check` | що запуститься й чого бракує |

`Ctrl+C` зупиняє все; падіння одного процесу не зупиняє інші. `.env` перечитується після `stop` і `up`.
API з публічним тунелем — лише явно: `./r345 up --only api tunnel`.

## Pi: systemd

Служби `radio345-node`, `-asr` (з ботом), `-panel`, `-api`, `-tunnel`: `sudo systemctl restart radio345-asr`,
`journalctl -u radio345-asr -f`. Встановлення й оновлення — [Pi](raspberry-pi.md).

## Замки

Файли `.radio345.lock`, `.radio345-owner.lock`, `.radio345-worker.lock`, `.asr-lab.lock` не видаляйте: система знімає їх сама.
