#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    echo 'Укажите каталог ранее запущенного складского стенда' >&2
    exit 2
fi
source_stage="$1"
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
target=/opt/sklad-cd

test -s "$source_stage/.env"
getent passwd sklad-deploy >/dev/null
visudo -cf "$repo/deploy/sklad-cd.sudoers"

install -d -m 755 "$target" "$target/docker/initdb"
install -d -m 700 "$target/state"
install -m 755 "$repo/tools/stage_deploy.py" "$target/stage_deploy.py"
install -m 644 "$repo/tools/release_check.py" "$target/release_check.py"
install -m 644 "$repo/compose.yaml" "$repo/deploy/compose.cd.yaml" "$target/"
install -m 644 "$repo/docker/initdb/10-app-user.sql" "$target/docker/initdb/"
if [ ! -e "$target/.env" ]; then
    install -m 600 "$source_stage/.env" "$target/.env"
fi
install -m 440 "$repo/deploy/sklad-cd.sudoers" /etc/sudoers.d/sklad-cd
install -m 644 "$repo/deploy/sklad-cd.service" "$repo/deploy/sklad-cd.timer" /etc/systemd/system/
systemctl daemon-reload
printf 'Файлы CD установлены в %s\n' "$target"
