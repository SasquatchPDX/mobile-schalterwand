"""Local Sound Board usage. One row per change, no player or device identifiers."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import time


class Usage:
    def __init__(self, mode, directory=None):
        self.path = (directory or Path.home() / ".local/state/unter-druck") / "usage.csv"
        self.mode = mode
        self.started = time.monotonic()
        self.disabled = False

    def record(self, dial, hit):
        if self.disabled:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size >= 5_000_000:
                self.path.replace(self.path.with_name("usage.previous.csv"))
            with self.path.open("a", encoding="utf-8", newline="") as log:
                if log.tell() == 0:
                    log.write("utc,elapsed_ms,mode,dial,clip,pan\n")
                stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                elapsed = round((time.monotonic() - self.started) * 1000)
                fields = f"{hit['clip']+1},{hit['pan']:.3f}" if hit else ","
                log.write(f"{stamp},{elapsed},{self.mode},{dial},{fields}\n")
        except OSError as error:
            self.disabled = True
            print(f"Usage logging disabled: {error}", file=sys.stderr)
