"""Sound Board uses front panel IDs, independent of Blackout's bindings."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from hardware.uno import POSITIONS

# Faceplate x coordinates from simulator/static/instruments.js.
SPEAKERS = (104, 522)
DIALS = (104, 250, 378, 522, 104, 250, 378, 522, 104, 178, 454, 522)

try:
    BERLIN = ZoneInfo("Europe/Berlin")
except ZoneInfoNotFoundError:
    BERLIN = None


def _berlin_time(stamp):
    if BERLIN is not None:
        return datetime.fromtimestamp(stamp, BERLIN)
    # Windows Python can lack the IANA database. Current EU summer time
    # starts and ends at 01:00 UTC on the last Sundays of March and October.
    utc = datetime.fromtimestamp(stamp, timezone.utc)
    def boundary(month):
        end = datetime(utc.year, month, 31, 1, tzinfo=timezone.utc)
        return end - timedelta(days=(end.weekday() + 1) % 7)
    offset = 2 if boundary(3) <= utc < boundary(10) else 1
    return utc.astimezone(timezone(timedelta(hours=offset)))


class HourlyClock:
    """Local hours plus the daily Berlin announcement. No late catch-up."""
    def __init__(self):
        self.last = None
        self.last_2342 = None

    def due(self, timestamp=None):
        stamp = time.time() if timestamp is None else timestamp
        if 42 * 60 <= stamp % 3600 < 42 * 60 + 5:
            berlin = _berlin_time(stamp)
            if berlin.hour == 23 and self.last_2342 != berlin.date():
                self.last_2342 = berlin.date()
                return 2342
        local = time.localtime(stamp)
        if local.tm_min or local.tm_sec >= 5:
            return None
        key = (local.tm_year, local.tm_yday, local.tm_hour, local.tm_isdst)
        if self.last == key:
            return None
        self.last = key
        return local.tm_hour


def lamp_for(dial):
    """Front positions. Use the outer lamp of each close pair for the top row."""
    lamps = (1, 4, 5, 8, 2, 4, 5, 7, 2, 3, 6, 7)
    return f"L{lamps[int(dial[1:]) - 1]:02}"


def channel_map():
    path = Path(__file__).resolve().parents[1] / "simulator/static/panel-map.json"
    rotaries = json.loads(path.read_text(encoding="utf-8"))["rotaries"]
    return {entry["sw"]: name for name, entry in rotaries.items()}


class Clicks:
    """Two matching UD1 reports per change. Never play the initial snapshot."""
    def __init__(self):
        self.mapping = channel_map()
        self.last = {}
        self.stable = {}

    def feed(self, frame):
        changes = []
        for channel, raw in frame.items():
            if raw in POSITIONS and self.last.get(channel) == raw:
                if self.stable.get(channel, raw) != raw:
                    changes.append(self.mapping[channel])
                self.stable[channel] = raw
        self.last = frame.copy()
        return changes


class SoundBoard:
    def __init__(self, count):
        if count < 2:
            raise ValueError("Prepare at least two sounds with python -m audio.soundboard")
        self.count = count
        self.bag = []
        self.previous = None

    def click(self, dial):
        if not self.bag:
            self.bag = list(range(self.count))
            random.shuffle(self.bag)
            if self.bag[-1] == self.previous:
                self.bag[0], self.bag[-1] = self.bag[-1], self.bag[0]
        self.previous = self.bag.pop()
        x = DIALS[int(dial[1:]) - 1]
        left, right = SPEAKERS
        pan = 2 * (x - left) / (right - left) - 1
        return dict(dial=dial, clip=self.previous, pan=pan)
