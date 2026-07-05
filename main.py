"""Skyframe - a desk/wall display of the aircraft flying away from you.

Run modes:
  python main.py                    # real data, fullscreen (the deployed mode)
  python main.py --mock --window    # simulated traffic in a window (dev)
  python main.py --console          # no display: print tracked traffic
"""
from __future__ import annotations

import argparse
import logging
import math
import time

from config import Settings
from flight_source import MockSource, OpenSkySource
from tracker import Tracker

log = logging.getLogger("skyframe")


def build_source(settings: Settings, mock: bool):
    lat = settings.get("observer", "lat")
    lon = settings.get("observer", "lon")
    radius = (settings.get("display", "range_km", default=60)
              + settings.get("opensky", "bbox_margin_km", default=30))
    if mock:
        return MockSource(lat, lon, radius)
    return OpenSkySource(
        lat, lon, radius,
        client_id=settings.get("opensky", "client_id"),
        client_secret=settings.get("opensky", "client_secret"),
        poll_seconds=settings.get("opensky", "poll_seconds", default=25),
    )


def run_console(source, tracker: Tracker):
    """Verify live data in a terminal before the screen arrives."""
    generation = -1
    print("Waiting for first poll... (Ctrl+C to quit)")
    while True:
        gen, states = source.snapshot()
        if gen != generation:
            generation = gen
            tracker.update(states)
            planes = sorted(tracker.all_planes(), key=lambda p: p.dist)
            print(f"\n--- poll #{gen}: {len(planes)} aircraft ---")
            print(f"{'CALLSIGN':<10}{'KIND':<7}{'DIST':>7}{'BRG':>5}"
                  f"{'FL':>6}{'KTS':>6}")
            for p in planes:
                brg = (math.degrees(math.atan2(p.x, p.y)) + 360) % 360
                print(f"{p.callsign:<10}{p.kind:<7}{p.dist:>6.1f}k"
                      f"{brg:>5.0f}{round(p.alt_km * 32.8):>6}"
                      f"{p.speed_kms * 1943.8:>6.0f}")
        time.sleep(2)


def run_display(source, tracker: Tracker, settings: Settings, windowed: bool):
    import pygame
    from renderer import Renderer

    renderer = Renderer(settings.display(), windowed=windowed)
    fps = settings.get("display", "fps", default=30)
    clock = pygame.time.Clock()
    generation = -1
    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (
                    event.type == pygame.KEYDOWN
                    and event.key in (pygame.K_ESCAPE, pygame.K_q)):
                running = False
        gen, states = source.snapshot()
        if gen != generation:
            generation = gen
            tracker.update(states)
        dt = clock.tick(fps) / 1000.0
        tracker.tick(dt)
        renderer.draw(tracker.all_planes(), settings.display())
    pygame.quit()


def main():
    parser = argparse.ArgumentParser(description="Skyframe flight display")
    parser.add_argument("--mock", action="store_true",
                        help="simulated traffic instead of OpenSky")
    parser.add_argument("--window", action="store_true",
                        help="windowed mode for development")
    parser.add_argument("--console", action="store_true",
                        help="print tracked traffic, no display")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s")

    settings = Settings()
    source = build_source(settings, mock=args.mock)
    tracker = Tracker(settings.get("observer", "lat"),
                      settings.get("observer", "lon"))
    source.start()

    if settings.get("web", "enabled", default=True) and not args.console:
        from webui import start_webui
        start_webui(settings, settings.get("web", "port", default=8080))

    try:
        if args.console:
            run_console(source, tracker)
        else:
            run_display(source, tracker, settings, windowed=args.window)
    except KeyboardInterrupt:
        pass
    finally:
        source.stop()


if __name__ == "__main__":
    main()
