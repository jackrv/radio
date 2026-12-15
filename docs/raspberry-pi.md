# 🍓 Raspberry Pi

[← Вікі](README.md) · [Рація на iPhone](iphone-radio.md)

Pi — дім системи: ефір і передача для iPhone, розпізнавання донавченою Whisper tiny на самому Pi, бот, панель, API Mini App.
Карта — USB-аудіо AB17X (профіль запису `pi-usb-audio`); з 09.12 на її вхід MIC іде вихід прийому DM4600e ([кабель](radio-cable.md)).
Без USB-карти ефір не запускається, решта працює. Вузол ефіру: [server/radio_node.py](../server/radio_node.py).

## Що потрапляє на Pi

Лише файли зі списку [deploy/profiles/pi.files](../deploy/profiles/pi.files); його будує `.venv/bin/python -m tools.profiles --write`
за імпортами процесів, повноту перевіряє `pytest`. Приватне (база, зразки сигналів) копіюється окремо.

## Система

**Raspberry Pi OS Lite (64-bit) на Debian 13 Trixie** — без робочого столу: звук напряму через ALSA, без PipeWire/PulseAudio.
Python 3.13, libgpiod 2; на Bookworm (3.11) numpy з `deploy/requirements/pi.txt` може не встановитися.

Монітор не потрібен. У Raspberry Pi Imager перед записом карти («Edit settings»):

- ім’я хоста, наприклад `radio345`; користувач — будь-який звичайний;
- SSH за ключем. Якщо ключа на Mac немає:
  `ssh-keygen -t ed25519 -C radio345`, потім `ssh-add --apple-use-keychain ~/.ssh/id_ed25519`.
  В Imager вставляйте лише `.pub`;
- Wi-Fi з країною (без неї Wi-Fi не ввімкнеться) або кабель Ethernet. Біля
  передавача кабель надійніший. Для 5 ГГц канал роутера 36–48: канали 52–144 (DFS)
  роутер мусить кидати на 1–10 хв, якщо «почує» радар, і перший запуск на них довгий.
  Налаштування мережі з Imager застосовуються лише під час першого запуску; далі —
  `nmcli` чи `sudo nmtui`;
- часовий пояс;
- Raspberry Pi Connect не вмикайте: віддалений доступ дає Tailscale.

Перший вхід із Mac у тій самій мережі: `ssh pi@radio345.local`. Після
`sudo tailscale up --ssh` Pi доступна з будь-якої мережі.

Для роботи цілодобово (стан на Trixie, перевірено 22.11.2026):

- журнал на карті, але обмежений: `/etc/systemd/journald.conf.d/90-radio345.conf` —
  `Storage=persistent`, `SystemMaxUse=200M`, `SyncIntervalSec=1min`;
- Wi-Fi без енергозбереження й нескінченні спроби перепідключення:
  `/etc/NetworkManager/conf.d/90-radio345.conf` — `wifi.powersave=2`, `autoconnect-retries-default=0`;
- апаратний watchdog уже ввімкнено: `systemctl show -p RuntimeWatchdogUSec` → `1min`;
- `sudo apt full-upgrade` після встановлення й `sudo apt install unattended-upgrades`
  (типово — лише оновлення безпеки);
- підкачка лише в пам’яті (zram), без файла `/var/swap` на карті (на 8 ГБ звільняє 2 ГБ):
  `printf '[Main]\nMechanism=zram\n' | sudo tee /etc/rpi/swap.conf.d/80-zram-only.conf`
  (спершу `sudo mkdir -p /etc/rpi/swap.conf.d`), перезавантаження, `losetup -l` порожній →
  `sudo rm -f /var/swap`;
- `swapon`, `losetup`, `iw` лежать у `/usr/sbin`: без sudo — повний шлях;
- батарейка RTC (ML2032), щоб після ввімкнення без мережі був правильний час;
- overlay FS (лише читання) — пізніше: береже карту від вимкнення живлення, але заважає оновленням.

Ці налаштування, без Raspberry Pi Connect та інструментів розробника (Bluetooth лишається), уже вбудовані
в образ: [deploy/image](../deploy/image/build.sh) — `sh deploy/image/build.sh` на Mac (Docker Desktop,
≥20 ГБ вільно); результат — у `~/Documents/Radio345-образи`. Ключів і паролів в образі немає:
користувача, SSH і Wi-Fi задає Imager, їх застосовує cloud-init під час першого запуску. Для власного образу («Use custom»)
Imager 2 цих налаштувань **не пропонує** — потрібен `.json` поруч з образом (його пише збирання, для готового образу —
`sh deploy/image/imager-json.sh <образ>.img.xz`): App Options → Content Repository → Use custom file → `.json`,
далі Raspberry Pi 5 → Radio 345. Вибір файла Imager не пам’ятає після перезапуску.

## Встановлення й оновлення

На Pi один раз: `sudo apt install -y git ffmpeg libportaudio2 python3-venv`, Tailscale (`sudo tailscale up --ssh`).
Код і залежності передає Mac:

```bash
cd ~/Documents/Projects/radio
L=$(mktemp); grep -v '^#' deploy/profiles/pi.files | sed 's#^/##' > $L
rsync -ar --files-from=$L ./ <користувач>@radio345:radio345-hub/
```

На Pi:

```bash
cd ~/radio345-hub
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r deploy/requirements/hub.txt
sudo sh deploy/hub/install.sh            # і після оновлення коду: змінюються команди служб
```

Модель розпізнавання — `.local-data/models/whisper-tiny` (файли CTranslate2 і `VERSION`, не в git). Образ кладе стандартну
whisper-tiny (`VERSION` = `stock`), свою донавчену переносить крок «Модель» майстра: тека `whisper-tiny` з Mac чи старої Pi.
Налаштування — у панелі (база): вхід — «Служби → Стан → Звук», профіль каналу запису
([канал запису](data.md#канал-запису-профіль), зараз `pi-usb-audio`) і PTT — «Налаштування → Пороги», токен бота — майстер. Бот має працювати
лише на одному пристрої. Бази з Mac — `deploy/hub/import.sh`.
Стан: `systemctl is-active radio345-node radio345-panel radio345-asr radio345-bot`, журнал: `journalctl -u radio345-asr -f` (бот — `-u radio345-bot`).
Доступ і Tailscale (не ставте Pi тег) — [безпека](iphone-radio.md#безпека).

**Гул чи дзижчання на вході — спершу укладка кабелю.** 28.11 USB-мікрофон дзижчав (250–550 Гц), бо його кабель
лежав у джгуті з проводами рації й приладів; відсунули — тони в паузах впали з 22–48 до 9–17 дБ над шумом.
Порядок: кабель окремо від живлення й антени → Pi від павербанка (петля через живлення) → лише потім фільтри.

Панель → «Система» → «Пристрої» → Pi → «Звук: вхід, гул»:
- **Зрізати гул нижче 200 Гц** — FIR [shared/highpass.py](../shared/highpass.py) до VAD, ефіру й архіву: 50/100/150 Гц
  −55…−70 дБ, від 300 Гц без змін, ~1 % CPU Pi. Разом із ним — вирізи ±5 Гц на 250/350/450/550 Гц (дзижчання USB-аудіо):
  піки −13 дБ, мова −0,5 дБ (потрібен scipy, ставить `./r345 update`); записи мають `input.notch_hz`. Типово вимкнено; діє після перезапуску ефіру. Записи з ним мають
  `input.highpass_hz` — порівнюйте «без правок» до/після на тому ж профілі.

## Bluetooth-маячок

На Pi потрібні ввімкнений Bluetooth, BlueZ і системні пакети `python3-dbus` та `python3-gi`. Користувацька служба `radio345-beacon` генерує UUID під час першого запуску й повторно використовує його. Після реєстрації маячка в BlueZ радіовузол передає UUID застосункам власника через звичайне з'єднання Radio 345.

Одноразове налаштування з кореня проєкту під тим самим користувачем, що запускає `radio345-node`:

```sh
mkdir -p "$HOME/.config/systemd/user"
sed "s|@ROOT@|$PWD|g" deploy/hub/radio345-beacon.user.service > "$HOME/.config/systemd/user/radio345-beacon.service"
systemctl --user daemon-reload
systemctl --user enable --now radio345-beacon.service
```

Для автозапуску після перезавантаження користувацький systemd має стартувати без входу (`loginctl show-user "$USER" -p Linger`). Стан маячка — `systemctl --user is-active radio345-beacon.service`.

Діапазон потужності адаптера показує `/usr/bin/python3 tools/home_beacon.py --power-range`. Щоб застосувати потужність, яку підтримує адаптер, додайте `--tx-power ВИБРАНЕ_ЗНАЧЕННЯ` до `ExecStart` служби та перезапустіть тільки службу маячка. `--measured-power` записує в пакет калібрувальний RSSI, виміряний за метр від маячка. Порівняйте живий RSSI біля потрібної межі після кожної зміни потужності.

Перевірте перехід туди й назад із заблокованим екраном під час прослуховування. Окремо перевірте дві ситуації — телефон бачить маячок через мобільну мережу, телефон лишається на домашньому Wi-Fi після вимкнення маячка.

## Wi-Fi без мережі

Служба `radio345-wifi` ([server/wifi_setup.py](../server/wifi_setup.py), ставить `install.sh`; окремо, без перезапуску ефіру — `install.sh --wifi`): якщо через 1 хв після ввімкнення
(чи 2 хв після обриву) немає ні Ethernet, ні Wi-Fi, Pi піднімає точку доступу **Radio345-Setup** (2,4 ГГц, канал 6).

1. Під'єднайтеся до неї з телефона. Типово точка відкрита; пароль можна задати внизу сторінки («Пароль точки Radio345-Setup»,
   діє з наступного підняття, зберігається в `/var/lib/radio345-wifi`; порожнє поле — знову відкрита).
2. Сторінка відкриється сама (інакше — `http://10.42.0.1/`): оберіть мережу зі списку чи впишіть приховану, введіть пароль.
3. Точка зникає на час під'єднання. З'явилася знову — не вдалося: причина на сторінці. Не з'явилася — Pi у мережі.

Без клієнтів точка кожні 5 хв гасне на 1 хв, щоб Pi спробувала знайомі мережі (роутер міг просто перезавантажуватися).
Список мереж знято перед підняттям точки; «Оновити список» у режимі точки може нічого не додати.
Журнал: `journalctl -u radio345-wifi`. Вимкнути: `sudo systemctl disable --now radio345-wifi`.
Країну Wi-Fi все одно задає Imager: без неї радіо заблоковане.

## Режим налаштування (до Tailscale)

Панель слухає лише адресу Tailscale, тож на свіжій Pi вона недоступна. Служба `radio345-setup`
([server/setup_mode.py](../server/setup_mode.py), ставить `install.sh`) працює, лише поки Tailscale не підключено
**і** в базі немає адміністратора: `http://radio345.local:8766` у домашній мережі — сторінка майстра без меню й без входу.
Звідти доступна лише одна дія — «Підключити Tailscale» (`tailscale up --ssh` від користувача: `install.sh` робить його
оператором Tailscale). Після входу той самий браузер отримує посилання на панель із ключем, а служба за 2 хв
завершується й звільняє порт панелі. Решта кроків — у панелі, «Налаштування → Система». Налаштована Pi з розлогіненим
Tailscale в домашню мережу не відкривається. Спробувати на налаштованій Pi:
`.venv/bin/python -m server.setup_mode --force --port 8767`.

Сторінка «Налаштування → Система» ([setup.js](../local_admin/js/pages/setup.js)) — рядки пристрою: Мережа, Tailscale,
Код, База, Модель, Telegram, Mini App, Звук. Рядок розгортається натисканням і дає змінити своє; поки щось не готово,
це майстер: кроки «потрібно» розгорнуті, «Огляд» показує «Система: не налаштовано N». «Мережа» лише запам'ятовує нову
Wi-Fi (профіль NetworkManager з автопідключенням, [server/wifi_known.py](../server/wifi_known.py)) — поточне з'єднання
не перемикається, Pi перейде на нову мережу сама, коли знайома зникне. Дозвіл змінювати профілі дає правило polkit з
`control.sh` (оновлюється службою radio345-units при оновленні коду).

Моделі — «Налаштування → Система → Модель» ([shared/model_library.py](../shared/model_library.py)). На старому пристрої «завантажити» дає архів `.zip`, на новому
«Додати модель» кладе його в бібліотеку `whisper-tiny.library/` (підійде й тека `whisper-tiny`, стиснута у Finder);
«Увімкнути» міняє чинну модель місцями з обраною й перезапускає розпізнавання (на Mac — `./r345`). Стандартна модель з образу
завжди в списку. Своя модель навчена на вашому ефірі, тож у git і образ не потрапляє.

Крок «База» в майстрі панелі: з нуля — хоча б один позивний у «Словниках»; або перенести стару `events.db`
([shared/db_import.py](../shared/db_import.py)) — лише поки в базі немає адміністратора: перевірка цілісності, копія
поточної бази в `.local-backups`, зупинка node/asr/api/tunnel, копіювання штатним `sqlite3 backup`, запуск служб.
Файл — «завантажити» біля копії в «Дані → Резервні копії» старої Pi чи Mac, або одразу з Google Drive
(вхід за кодом у тому ж кроці, [docs/data.md](data.md#google-drive)). Архів записів не переноситься.

## Перевірено на Pi

22.11.2026, без USB-карти, через `snd-aloop`: навантаження мале, без троттлінгу; на Linux — лише змінний блок
захоплення, бо фіксований втрачав ~60 % звуку ([звіт](reports/2026-11-22-pi-asr-bench.md)).

09.12.2026, з USB-картою: `arecord -l` бачить `USB Audio Device` (карта 0, пристрій 0), `radio345-node` читає
S16_LE, моно, 48 кГц; MIC Capture 89 % (+25,5 дБ), AGC вимкнено ([заміри](reports/2026-12-09-dm4600e-rx-idle.md)).
Того ж дня розмічено 186 записів ефіру з цієї карти ([WER](reports/2026-12-09-usb-audio-day-wer.md)).

Пробний ефір без карти: `sudo modprobe snd-aloop`, у панелі вхід `hw:2,1`
(номер — з `shared.audio_devices`), перезапуск ефіру, `aplay -D plughw:2,0 запис.wav`.

## Ще не перевірено на Pi

- gpiod v2 і номер чипа GPIO на Pi 5.
- Скидання лінії PTT при падінні процесу.
- PTT підключайте лише через оптопару чи транзистор, з увімкненим TOT рації.
  Схема для DM4600e: [кабель рації](radio-cable.md).

## Mini App на Pi

API слухає лише `127.0.0.1:8765`; назовні його відкриває Tailscale Funnel ([server/miniapp_tunnel.py](../server/miniapp_tunnel.py))
на адресі цього пристрою `https://<ім'я>.<мережа>.ts.net`. Панель і ефір не публікуються. Окремого облікового запису чи токена
не треба; адреса своя в кожного пристрою, бот передає її в посиланнях Mini App і в кнопці меню.

Увімкнути — Налаштування → Система → «Mini App» → «Увімкнути Mini App»: позначка `.local-data/node/miniapp-on` і запуск служб
`radio345-api` та `radio345-tunnel` (служба без позначки не стартує, тож публічно — лише явно, і це переживає перезавантаження).
Уперше Tailscale попросить дозволити Funnel у мережі: майстер покаже посилання. Те саме з терміналу —
`sudo sh deploy/hub/install.sh --miniapp`; закрити — `--no-miniapp`. На Mac — `./r345 up --only api tunnel`.

Mini App показує базу **цього** пристрою: бази Mac і Pi не синхронізуються.

## Керування

- **Панель** («Служби» → «Стан»): служби й звук лише цього пристрою. Зупинка діє до перезавантаження; автозапуску панель не міняє.
- **Вхід у панель:** на Pi `./r345 link` покаже посилання з ключем; вставити в браузер пристрою в Tailscale: `http://radio345:8766/#…`, не https.
- **Код:** `./r345 update` на Pi або кнопка «Оновити» в панелі (нижче) — Pi бере код з GitHub сама ([команди](commands.md)).
  Старі копії з часів, коли код слали файлами, прибирає `sh deploy/hub/git-clean-stale.sh`.

## Оновлення з панелі Pi

Панель Pi → «Система» → картка Pi → «Оновлення» (вирішено 10.12: код лише з GitHub, система — кнопкою):

- **radio345** — git-копія GitHub лише з файлами `pi.files`. «Оновити»: лише вперед, залежності за зміни
  `deploy/requirements/`, перевірка імпорту, за збою — попередній коміт; потім перезапуск запущених служб, панель останньою.
  Змінилися файли служб чи з'явилися нові — їх ставить root-служба `radio345-units` (те саме, що
  `sudo sh deploy/hub/install.sh --units`, разом із правилом polkit); панелі дозволено лише її запуск. Де її ще немає,
  картка й `./r345 update` один раз попросять `sudo sh deploy/hub/install.sh --units`. Оновлення бачить лише запушене на GitHub.
- **Система** — `apt full-upgrade` (Debian, Raspberry Pi, Tailscale) root-службою `radio345-upgrade`;
  перевірка — таймер раз на добу та кнопка. Список пакетів — «Що оновиться». Безпеку Debian і далі ставить unattended-upgrades.
- **Перезавантаження** — кнопка з'являється після оновлення ядра, прошивок, libc чи systemd.

Один раз на Pi (після оновлення коду до цієї версії):

```bash
cd ~/radio345-hub
sh deploy/hub/git-setup.sh                 # папка стає git-копією GitHub; бази й .local-* не зачіпаються
sudo sh deploy/hub/install.sh --updates    # служби оновлення системи й таймер перевірки
sudo sh deploy/hub/control.sh              # дозволи панелі: запуск оновлення, перезапуск wifi, перезавантаження
```

Код: [server/pi_updates.py](../server/pi_updates.py), [server/system_upgrade.py](../server/system_upgrade.py). Стан системи —
`/var/lib/radio345-upgrade/state.json`, журнал — `journalctl -u radio345-upgrade`.

Один раз на Pi: `sudo sh deploy/hub/control.sh` (прибрати — `--remove`). Правило polkit дозволяє панелі start/stop/restart служб
`radio345-*`, оновлення й перезавантаження без пароля; старе правило sudo (для SSH з Mac) скрипт прибирає.
