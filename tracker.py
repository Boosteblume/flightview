"""Tracks aircraft between data updates.

Data arrives every ~25 s; the display runs at 30 fps. The tracker dead-reckons
each aircraft along its last reported track/velocity/vertical-rate so motion
is smooth, then snaps to truth when the next report lands. Positions are kept
in local ENU kilometers relative to the observer.
"""
from __future__ import annotations

import math
import re
import time
from collections import deque
from dataclasses import dataclass, field

from flight_source import StateVector

TAILS = [
    (225, 29, 72),
    (37, 99, 235),
    (245, 158, 11),
    (13, 148, 136),
    (124, 58, 237),
    (234, 88, 12),
]

STALE_SECONDS = 75  # drop aircraft not heard from in this long
TRAIL_INTERVAL = 2.0  # seconds between trail points
TRAIL_MAX = 240  # ~8 minutes of history

AIRLINE_RE = re.compile(r"^[A-Z]{3}\d")


def _classify(sv: StateVector) -> str:
    # OpenSky category: 2=Light 3=Small 4=Large 5=HighVortexLarge(757)
    # 6=Heavy 7=HighPerf 8=Rotorcraft. 0 and 1 both mean "no info",
    # so they must fall through to the heuristics below.
    if sv.category == 6:
        return "heavy"
    if sv.category in (2, 3, 8, 9, 12):
        return "prop"
    if sv.category in (4, 5, 7):
        return "jet"
    airline = bool(AIRLINE_RE.match((sv.callsign or "").strip()))
    if not airline and sv.velocity_ms < 92 and sv.alt_m < 3500:
        return "prop"
    if sv.alt_m > 9500 and sv.velocity_ms > 230:
        return "heavy" if hash(sv.icao24) % 4 == 0 else "jet"
    return "jet"


@dataclass
class Plane:
    icao24: str
    callsign: str
    kind: str
    tail: tuple
    x: float  # km east of observer
    y: float  # km north of observer
    alt_km: float
    heading: float  # degrees, direction of travel
    speed_kms: float  # km per second
    vrate_kms: float
    last_seen: float
    turn_rate: float = 0.0  # deg/s, estimated from successive reports
    trail: deque = field(default_factory=lambda: deque(maxlen=TRAIL_MAX))
    _last_trail: float = 0.0

    @property
    def dist(self) -> float:
        return math.hypot(self.x, self.y)


class Tracker:
    def __init__(self, observer_lat: float, observer_lon: float):
        self.lat0 = observer_lat
        self.lon0 = observer_lon
        self.km_per_deg_lat = 110.57
        self.km_per_deg_lon = 111.32 * math.cos(math.radians(observer_lat))
        self.planes: dict[str, Plane] = {}

    def _to_enu(self, lat: float, lon: float) -> tuple[float, float]:
        return (
            (lon - self.lon0) * self.km_per_deg_lon,
            (lat - self.lat0) * self.km_per_deg_lat,
        )

    def update(self, states: list[StateVector]):
        now = time.monotonic()
        for sv in states:
            x, y = self._to_enu(sv.lat, sv.lon)
            p = self.planes.get(sv.icao24)
            if p is None:
                p = Plane(
                    icao24=sv.icao24,
                    callsign=sv.callsign,
                    kind=_classify(sv),
                    tail=TAILS[hash(sv.icao24) % len(TAILS)],
                    x=x,
                    y=y,
                    alt_km=sv.alt_m / 1000,
                    heading=sv.heading_deg,
                    speed_kms=sv.velocity_ms / 1000,
                    vrate_kms=sv.vrate_ms / 1000,
                    last_seen=now,
                )
                self.planes[sv.icao24] = p
            else:
                dt = now - p.last_seen
                if dt > 1:  # crude turn-rate estimate for the banking animation
                    dh = (sv.heading_deg - p.heading + 540) % 360 - 180
                    p.turn_rate = dh / dt
                p.x, p.y = x, y
                p.alt_km = sv.alt_m / 1000
                p.heading = sv.heading_deg
                p.speed_kms = sv.velocity_ms / 1000
                p.vrate_kms = sv.vrate_ms / 1000
                p.callsign = sv.callsign or p.callsign
                p.last_seen = now
        # prune stale aircraft
        gone = [k for k, p in self.planes.items() if now - p.last_seen > STALE_SECONDS]
        for k in gone:
            del self.planes[k]

    def tick(self, dt: float):
        """Dead-reckon everyone forward by dt seconds and grow trails."""
        now = time.monotonic()
        for p in self.planes.values():
            h = math.radians(p.heading)
            p.x += math.sin(h) * p.speed_kms * dt
            p.y += math.cos(h) * p.speed_kms * dt
            p.alt_km = max(0.05, p.alt_km + p.vrate_kms * dt)
            if now - p._last_trail >= TRAIL_INTERVAL:
                p.trail.append((p.x, p.y, p.alt_km))
                p._last_trail = now

    def all_planes(self) -> list[Plane]:
        return list(self.planes.values())
