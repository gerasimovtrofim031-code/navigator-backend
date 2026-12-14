#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077

if [ ! -f .env ]; then
    domain=${1:?Укажите домен staging без https://}
    case "$domain" in
        *[!a-zA-Z0-9.-]*|.*|*.|*..*) echo "Некорректный домен" >&2; exit 1 ;;
        *.*) ;;
        *) echo "Нужен полный домен" >&2; exit 1 ;;
    esac
    key=$(openssl rand -hex 32)
    (set -C; printf 'STAGING_DOMAIN=%s\nSTAGING_API_KEYS=%s\n' "$domain" "$key" > .env)
elif [ "$#" -gt 0 ]; then
    echo "Уже есть .env. Проверьте домен в нём и запустите без аргументов." >&2
    exit 1
fi

docker compose --env-file .env up -d --build --wait
