#!/bin/sh
# Один раз на Pi, без sudo: зробити ~/radio345-hub git-копією GitHub (лише файли профілю pi).
# Далі код оновлює кнопка панелі Pi «Оновлення» → «Оновити код». Приватне (.env, бази, .local-*) не зачіпається.
set -eu
[ "$(id -u)" != 0 ] || { echo "Запускайте без sudo, від звичайного користувача"; exit 1; }
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
[ ! -d .git ] || { echo "Уже git-копія: $(git rev-parse --short HEAD)"; exit 0; }
url=${1:-https://github.com/jackrv/radio.git}
command -v git >/dev/null || { echo "Немає git: sudo apt install git"; exit 1; }
git init -q -b main
trap '[ -n "${ok:-}" ] || { rm -rf .git; echo "Не вдалося; папку повернуто як була"; }' EXIT
git remote add origin "$url"
git fetch -q origin main
git config core.sparseCheckout true
git show FETCH_HEAD:deploy/profiles/pi.files | grep -v '^#' > .git/info/sparse-checkout
git checkout -q -f -B main FETCH_HEAD     # файли профілю — з GitHub; інше лишається як є
# Старі копії файлів поза профілем (від колишніх передач коду з Mac) git бачить «зміненими» — прибрати.
sh deploy/hub/git-clean-stale.sh
git branch -q -u origin/main 2>/dev/null || true
git rev-parse HEAD > "$(.venv/bin/python -c 'from shared.paths import place; print(place(".", ".local-commit"))' 2>/dev/null || echo .local-commit)"
ok=1
echo "Готово: $(git rev-parse --short HEAD). Далі: .venv/bin/pip install -q -r deploy/requirements/hub.txt і перезапуск служб"
