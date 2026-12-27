#!/bin/sh
# No automatic reconnect after a serial session ends.
set -eu
cd "$(dirname "$0")/.."
test -f panel-approved || { echo "Waiting for panel approval"; exit 1; }
echo "Waiting for the Pi jack and one Uno"
while ! test -d /proc/asound/Headphones ||
      ! /usr/bin/python3 -B -c 'from hardware.uno import find_uno; find_uno()' 2>/dev/null; do
    sleep 2
done
set -- --pi-jack --confirm-isolated
if test -f random-lamps-approved; then
    set -- "$@" --lamp-serial "$(cat random-lamps-approved)" --confirm-lamp-pulses --random-lamps
fi
exec /usr/bin/python3 -B -u app.py soundboard "$@"
