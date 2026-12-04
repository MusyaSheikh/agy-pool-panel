#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! docker compose version >/dev/null 2>&1; then
  echo "Установите Docker с Compose v2 и запустите Docker." >&2
  exit 1
fi
docker compose up -d --build --wait
url='http://127.0.0.1:8788/#accounts'
echo "$url"
if command -v open >/dev/null 2>&1; then
  open "$url" || true
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$url" >/dev/null 2>&1 || true
fi
