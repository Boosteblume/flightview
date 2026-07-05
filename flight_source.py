"""Flight data sources for Skyframe.

FlightSource is the swap point: OpenSkySource today, an RTL-SDR/dump1090
source in phase 2 (it only has to produce the same StateVector snapshots).
"""
from __future__ import annotations

import logging
import math
import random
import threading
import time
from dataclasses import dataclass

import requests

log = logging.getLogger("skyframe.source")

TOKEN_URL = ("https://auth.opensky-network.org/auth/realms/opensky-network/"
             "protocol/openid-connect/token")
STATES_URL = "https://opensky-network.org/api/states/all"


@dataclass
class StateVector:
    icao24: str
    callsign: str
    lat: float
    lon: float
    alt_m: float
    velocity_ms: float
    heading_deg: float
    vrate_ms: float
    category: int = 0
    ts: float = 0.0


class FlightSource:
    """Background poller exposing the latest traffic snapshot."""

    def __init__(self):
        self._lock = threading.Lock()
        self._states: list[StateVector] = []
        self._generation = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def snapshot(self) -> tuple[int, list[StateVector]]:
        with self._lock:
            return self._generation, list(self._states)

    def _publish(self, states: list[StateVector]):
        with self._lock:
            self._states = states
            self._generation += 1

    def _run(self):  # pragma: no cover - implemented by subclasses
        raise NotImplementedError


class OpenSkySource(FlightSource):
    """Polls OpenSky /states/all with a bounding box around the observer.

    Uses the OAuth2 client-credentials flow (required for new accounts);
    tokens expire after ~30 minutes and are refreshed automatically.
    A Munich-sized bbox costs 1 credit per poll, so 25 s polling stays
    under the free 4000 credits/day.
    """

    def __init__(self, lat: float, lon: float, radius_km: float,
                 client_id: str, client_secret: str, poll_seconds: int = 25):
        super().__init__()
        self.client_id = client_id
        self.client_secret = client_secret
        self.poll_seconds = max(10, poll_seconds)
        dlat = radius_km / 110.57
        dlon = radius_km / (111.32 * math.cos(math.radians(lat)))
        self.bbox = {
            "lamin": round(lat - dlat, 4), "lamax": round(lat + dlat, 4),
            "lomin": round(lon - dlon, 4), "lomax": round(lon + dlon, 4),
            "extended": 1,
        }
        self._token: str | None = None
        self._token_expiry = 0.0

    def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 30:
            return self._token
        r = requests.post(TOKEN_URL, data={
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }, timeout=15)
        r.raise_for_status()
        data = r.json()
        self._token = data["access_token"]
        self._token_expiry = time.time() + data.get("expires_in", 1800)
        log.info("obtained OpenSky access token")
        return self._token

    def _run(self):
        while not self._stop.is_set():
            wait = self.poll_seconds
            try:
                token = self._get_token()
                r = requests.get(
                    STATES_URL, params=self.bbox,
                    headers={"Authorization": f"Bearer {token}"}, timeout=20)
                if r.status_code == 401:
                    self._token = None  # expired mid-flight; refresh next loop
                    log.warning("token rejected, refreshing")
                elif r.status_code == 429:
                    retry = int(r.headers.get(
                        "X-Rate-Limit-Retry-After-Seconds", 300))
                    wait = max(wait, retry)
                    log.warning("rate limited, retrying in %ss", wait)
                else:
                    r.raise_for_status()
                    self._publish(self._parse(r.json()))
                    remaining = r.headers.get("X-Rate-Limit-Remaining")
                    if remaining is not None:
                        log.debug("credits remaining today: %s", remaining)
            except requests.RequestException as exc:
                log.warning("poll failed: %s", exc)
            self._stop.wait(wait)

    @staticmethod
    def _parse(payload: dict) -> list[StateVector]:
        now = time.time()
        out: list[StateVector] = []
        for s in payload.get("states") or []:
            # /states/all field order (see OpenSky REST docs)
            icao24, callsign = s[0], (s[1] or "").strip()
            lon, lat = s[5], s[6]
            baro_alt, on_ground = s[7], s[8]
            velocity, track, vrate = s[9], s[10], s[11]
            geo_alt = s[13]
            category = s[17] if len(s) > 17 and s[17] is not None else 0
            if on_ground or lat is None or lon is None:
                continue
            alt = geo_alt if geo_alt is not None else baro_alt
            if alt is None:
                continue
            out.append(StateVector(
                icao24=icao24,
                callsign=callsign or icao24.upper(),
                lat=lat, lon=lon, alt_m=alt,
                velocity_ms=velocity or 0.0,
                heading_deg=track or 0.0,
                vrate_ms=vrate or 0.0,
                category=category, ts=now,
            ))
        return out


class MockSource(FlightSource):
    """Simulated traffic so the whole pipeline runs before the screen ships
    (or without touching your API credits): `python main.py --mock --window`.
    """

    PFX = ["DLH", "BAW", "AFR", "RYR", "KLM", "SWR", "AUA", "EWG", "THY"]

    def __init__(self, lat: float, lon: float, radius_km: float,
                 count: int = 10, poll_seconds: int = 5):
        super().__init__()
        self.lat0, self.lon0 = lat, lon
        self.radius = radius_km
        self.poll_seconds = poll_seconds
        self.planes = [self._spawn() for _ in range(count)]

    def _spawn(self) -> dict:
        kind = random.choices(["heavy", "jet", "prop"], [0.35, 0.5, 0.15])[0]
        r = random.uniform(3, self.radius * 0.9)
        b = random.uniform(0, 360)
        if kind == "prop":
            cs = "D" + "".join(random.choices("ABCDEFGHIKLMNOPRSTUW", k=4))
            alt, spd = random.uniform(900, 3000), random.uniform(55, 90)
        else:
            cs = random.choice(self.PFX) + str(random.randint(1, 999))
            alt = random.uniform(7500, 12400)
            spd = random.uniform(190, 260)
        return {
            "icao": f"{random.randrange(16**6):06x}", "cs": cs, "kind": kind,
            "x": math.sin(math.radians(b)) * r,
            "y": math.cos(math.radians(b)) * r,
            "alt": alt, "spd": spd,
            "hdg": random.uniform(0, 360),
            "turn": random.uniform(-1, 1) ** 3 * 1.2,   # deg/s
            "vrate": random.uniform(-3, 3),
        }

    def _run(self):
        last = time.monotonic()
        while not self._stop.is_set():
            now = time.monotonic()
            dt, last = now - last, now
            states = []
            for i, p in enumerate(self.planes):
                p["hdg"] = (p["hdg"] + p["turn"] * dt) % 360
                h = math.radians(p["hdg"])
                p["x"] += math.sin(h) * p["spd"] * dt / 1000
                p["y"] += math.cos(h) * p["spd"] * dt / 1000
                p["alt"] = max(400, p["alt"] + p["vrate"] * dt)
                if math.hypot(p["x"], p["y"]) > self.radius * 1.2:
                    self.planes[i] = p = self._spawn()
                cat = {"heavy": 5, "jet": 4, "prop": 2}[p["kind"]]
                states.append(StateVector(
                    icao24=p["icao"], callsign=p["cs"],
                    lat=self.lat0 + p["y"] / 110.57,
                    lon=self.lon0 + p["x"] / (111.32 * math.cos(math.radians(self.lat0))),
                    alt_m=p["alt"], velocity_ms=p["spd"],
                    heading_deg=p["hdg"], vrate_ms=p["vrate"],
                    category=cat, ts=time.time(),
                ))
            self._publish(states)
            self._stop.wait(self.poll_seconds)
