# ⚙️ Запуск і служби

[← Вікі](README.md)

## Mac: `r345`

Профіль — за системою (Mac — `mac-dev`, Linux — `pi`) або `--profile`. Стек однаковий: ефір, розпізнавання
Whisper tiny (`.local-data/models/whisper-tiny`), бот, панель, API Mini App; на Mac ще лабораторія. Одночасно — лише один
пристрій: другий бот зупиняє свою службу. Перед запуском на Mac зупиніть служби Pi.

| Команда | Дія |
| --- | --- |
| `./r345 up` | профіль за системою, набір — `RADIO345_ONLY` з `.env`; `--profile`, `--only node asr bot` — явно |
| `./r345 status` / `stop` / `restart [процес …]` | стан / зупинити / перезапустити |
| `./r345 link` | посилання з ключем панелі дому — у буфер обміну |
| `./r345 check` | що запуститься й чого бракує |

`Ctrl+C` зупиняє все; падіння одного процесу не зупиняє інші. `.env` перечитується після `stop` і `up`.
API з публічним тунелем — лише явно: `./r345 up --only api tunnel`.

## Pi: systemd

Служби `radio345-node`, `-asr`, `-bot`, `-panel`, `-api`, `-tunnel`: `sudo systemctl restart radio345-bot`,
`journalctl -u radio345-bot -f`. Встановлення й оновлення — [Pi](raspberry-pi.md).

## Замки

Файли `.radio345.lock`, `.radio345-owner.lock`, `.asr-lab.lock` не видаляйте: система знімає їх сама.
