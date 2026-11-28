#!/bin/sh
set -eu

# Seed the persistent volume once from an existing local installation. User
# data stays outside the image and later container upgrades leave it untouched.
if [ ! -f /app/data/tradedesk_pro.db ] && [ -f /seed-data/tradedesk_pro.db ]; then
    cp /seed-data/tradedesk_pro.db /app/data/tradedesk_pro.db
    if [ -d /seed-data/screenshots ]; then
        mkdir -p /app/data/screenshots
        cp -R /seed-data/screenshots/. /app/data/screenshots/
    fi
fi

exec "$@"
