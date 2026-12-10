#!/bin/sh
# Прибрати з git-копії Pi старі файли поза профілем pi.files: git бачить їх «зміненими», і оновлення з панелі відмовляє.
# Файли профілю не чіпає: якщо змінено щось із профілю — показує, вирішувати вручну.
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
[ -d .git ] || { echo "Не git-копія: спершу sh deploy/hub/git-setup.sh"; exit 1; }
list=$(mktemp)
trap 'rm -f "$list"' EXIT
grep -v '^#' deploy/profiles/pi.files | sed 's#^/##' > "$list"
git diff --name-only | grep -vxF -f "$list" | while IFS= read -r name; do rm -f -- "$name"; done
git sparse-checkout reapply
left=$(git status --porcelain --untracked-files=no)
[ -z "$left" ] && echo "Чисто: $(git rev-parse --short HEAD)" || { echo "Змінено файли профілю (не чіпаю):"; echo "$left"; exit 1; }
