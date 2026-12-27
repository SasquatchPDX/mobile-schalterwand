#!/bin/sh
# Run in place on Raspberry Pi OS. Never change OS settings or install packages.
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
case "${1:-}" in
    verify)
        sha256sum --quiet -c SHA256SUMS
        echo "Game and audio checksums passed."
        exit 0 ;;
    ""|simulator) exec python3 app.py simulator ;;
    devices|--mock|--confirm-isolated) ;;
    *) echo "Use verify, simulator, devices, --mock --device N or --confirm-isolated --device N" >&2
       exit 2 ;;
esac
for option in "$@"; do
    if [ "$option" = --pi-jack ]; then
        exec /usr/bin/python3 -B app.py soundboard "$@"
    fi
done
for py in .venv/bin/python "$HOME/unter-druck/.venv/bin/python" python3; do
    if "$py" -B -c "import numpy, sounddevice, serial" >/dev/null 2>&1; then
        if [ "$1" = devices ]; then
            exec "$py" -B app.py devices
        fi
        exec "$py" -B app.py soundboard "$@"
    fi
done
echo "Native playback needs NumPy, sounddevice, PortAudio and pySerial. See docs/INSTALL.md." >&2
echo "For virtual dials on the Pi desktop, run sh $PWD/run.sh simulator" >&2
exit 1
