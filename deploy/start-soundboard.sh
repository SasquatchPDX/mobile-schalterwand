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
set -- --pi-jack --gain 1.00 --swap --live-audio "$HOME/.config/unter-druck/soundboard.json" --confirm-isolated
if test -f random-lamps-approved; then
    serial=$(cat random-lamps-approved)
    set -- "$@" --lamp-serial "$serial" --confirm-lamp-pulses --random-lamps
    if test -f lamp-pairs-approved && test "$(cat lamp-pairs-approved)" = "$serial"; then
        set -- "$@" --lamp-pairs --lamp-burst
        if test -f lamp-quads-approved && test "$(cat lamp-quads-approved)" = "$serial"; then
            set -- "$@" --lamp-quads
        fi
    fi
fi
exec /usr/bin/python3 -B -u app.py soundboard "$@"
