# Skyframe

A desk/wall display showing the real aircraft currently flying away from you,
rendered as detailed pixel art with curved green contrails. Aircraft beyond a
configurable range disappear; the viewing direction, zoom, aircraft count and
a callsign search are all adjustable live from your phone.

Hardware: Raspberry Pi 5 + any HDMI display (renders at 240x160 internally
and upscales nearest-neighbor, so the pixel look survives any panel).
Data: OpenSky Network (free) today, drop-in RTL-SDR source later.

## Setup

```bash
git init skyframe && cd skyframe    # or just copy this folder
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### OpenSky credentials

1. Create a free account at https://opensky-network.org
2. Account page -> create an **API client** -> note `client_id` and `client_secret`
3. Put both into `config.yaml` under `opensky:`

OpenSky uses OAuth2 client credentials (tokens auto-refresh in the code).
Free accounts get 4000 API credits/day. A Munich-sized bounding box costs
1 credit per poll, so the default 25 s polling uses ~3456/day. If you later
feed data from your own receiver, the allowance doubles to 8000/day.

### Configure

Edit `config.yaml`: set `observer.lat/lon` to your exact position and
`display.heading_deg` to the direction the display faces.

## Run modes

```bash
# 1. No screen or credentials needed - simulated traffic in a window:
.venv/bin/python main.py --mock --window

# 2. Verify real Munich traffic in the terminal (needs credentials):
.venv/bin/python main.py --console

# 3. Real data, windowed (dev on your desk):
.venv/bin/python main.py --window

# 4. Deployed mode - fullscreen on the panel:
.venv/bin/python main.py
```

While running (except console mode), open `http://<pi-hostname>:8080` on your
phone to adjust heading, zoom, range, max aircraft, flight search and labels.
Changes apply live and persist to config.yaml. ESC or Q quits.

## Deploy on the Pi (no desktop needed)

Runs straight on the framebuffer via SDL's kmsdrm driver - use Raspberry Pi
OS **Lite**, no X/Wayland required.

```bash
sudo apt install python3-venv libsdl2-2.0-0
# copy the project to /home/max/skyframe, create the venv as above, then:
sudo cp skyframe.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now skyframe
journalctl -u skyframe -f       # logs
```

Adjust `User=` and paths in `skyframe.service` if your username differs.

## Phase 2: your own ADS-B receiver

Add an RTL-SDR dongle + 1090 MHz antenna, run `dump1090-fa`, and implement a
`Dump1090Source(FlightSource)` that reads `http://localhost:8080/data/aircraft.json`
(same `StateVector` fields). Nothing else changes: the tracker, renderer and
web UI are source-agnostic. Bonus: feeding your data to OpenSky doubles your
API credits, and feeding Flightradar24 earns their free premium app plan.

## Project layout

```
config.yaml        settings (observer, display, opensky, web)
config.py          thread-safe settings with live update + persistence
flight_source.py   FlightSource interface, OpenSkySource, MockSource
tracker.py         per-aircraft state, dead reckoning, trail history
renderer.py        pygame perspective scene (the pixel-art part)
webui.py           phone-friendly settings page (Flask)
main.py            entry point and run modes
skyframe.service   systemd unit
```
