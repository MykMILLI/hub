#!/bin/sh
# Run on mfin-225 by deploy-225.ps1 before `docker compose up`.
# Makes a database password for Piped the first time (kept in .env, never printed) and writes
# piped/config.properties from the template.
set -eu
cd "$(dirname "$0")/.."
touch .env
if ! grep -q '^PIPED_DB_PASSWORD=.' .env; then
  pw=$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32)
  printf '\nPIPED_DB_PASSWORD=%s\n' "$pw" >> .env
  echo "[piped] made a database password (saved in .env)"
fi
pw=$(grep '^PIPED_DB_PASSWORD=' .env | tail -n 1 | cut -d= -f2-)
mkdir -p piped
sed "s|__PIPED_DB_PASSWORD__|$pw|" piped/config.template.properties > piped/config.properties.new
chmod 644 piped/config.properties.new
mv piped/config.properties.new piped/config.properties
echo "[piped] settings ready"
