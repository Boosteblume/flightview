"""Pygame renderer for Skyframe.

Draws the perspective "flying away from you" scene on a small internal
surface (e.g. 240x160) and upscales it nearest-neighbor to the panel so the
pixel-art look is preserved. This is a direct port of the design mockup:
detailed rear-view aircraft with airline-colored tails, banking rolls,
twin engine contrails, nav/beacon/strobe lights, pixel-font data tags,
callsign search with amber target brackets, and a status bar.
"""
from __future__ import annotations

import math
import os
import random

import pygame

from tracker import Plane

BLACK = (0, 0, 0)
GROUND = (4, 6, 4)
HORIZON = (18, 51, 34)
HEADER_GREEN = (0, 230, 118)
LABEL_1, LABEL_2 = (73, 209, 125), (31, 122, 72)
HIT_1, HIT_2 = (251, 191, 36), (180, 83, 9)
DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

FONT = {  # 3x5 pixel font, rows top->bottom as 3-bit ints
    "A": [2, 5, 7, 5, 5], "B": [6, 5, 6, 5, 6], "C": [3, 4, 4, 4, 3],
    "D": [6, 5, 5, 5, 6], "E": [7, 4, 6, 4, 7], "F": [7, 4, 6, 4, 4],
    "G": [3, 4, 5, 5, 3], "H": [5, 5, 7, 5, 5], "I": [7, 2, 2, 2, 7],
    "J": [1, 1, 1, 5, 2], "K": [5, 5, 6, 5, 5], "L": [4, 4, 4, 4, 7],
    "M": [5, 7, 7, 5, 5], "N": [6, 5, 5, 5, 5], "O": [7, 5, 5, 5, 7],
    "P": [7, 5, 7, 4, 4], "Q": [7, 5, 5, 7, 1], "R": [6, 5, 6, 5, 5],
    "S": [3, 4, 2, 1, 6], "T": [7, 2, 2, 2, 2], "U": [5, 5, 5, 5, 7],
    "V": [5, 5, 5, 5, 2], "W": [5, 5, 7, 7, 5], "X": [5, 5, 2, 5, 5],
    "Y": [5, 5, 2, 2, 2], "Z": [7, 1, 2, 4, 7],
    "0": [7, 5, 5, 5, 7], "1": [2, 6, 2, 2, 7], "2": [7, 1, 7, 4, 7],
    "3": [7, 1, 7, 1, 7], "4": [5, 5, 7, 1, 1], "5": [7, 4, 7, 1, 7],
    "6": [7, 4, 7, 5, 7], "7": [7, 1, 1, 2, 2], "8": [7, 5, 7, 5, 7],
    "9": [7, 5, 7, 1, 7], " ": [0, 0, 0, 0, 0],
}


def _shade(color: tuple, f: float) -> tuple:
    return tuple(int(c * f) for c in color)


class Renderer:
    def __init__(self, display_cfg: dict, windowed: bool = False):
        self.W = int(display_cfg.get("internal_width", 240))
        self.H = int(display_cfg.get("internal_height", 160))
        self.OX = self.W // 2
        self.HOR = int(self.H * 0.75)
        self.alt_comp = float(display_cfg.get("alt_compression", 0.25))
        self.tick = 0

        pygame.init()
        pygame.mouse.set_visible(False)
        if windowed or not display_cfg.get("fullscreen", True):
            self.screen = pygame.display.set_mode((self.W * 4, self.H * 4))
            pygame.display.set_caption("Skyframe")
        else:
            # On the Pi run with SDL_VIDEODRIVER=kmsdrm (no desktop needed)
            self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        self.surf = pygame.Surface((self.W, self.H))

        rng = random.Random(42)  # fixed scenery
        self.stars = [(rng.randrange(self.W), rng.randrange(self.HOR - 8),
                       (51, 51, 51) if rng.random() < 0.25 else (30, 30, 30))
                      for _ in range(36)]
        palette = [(61, 51, 32), (70, 57, 42), (46, 42, 28)]
        self.city = [(rng.randrange(self.W),
                      self.HOR + 2 + rng.randrange(9), rng.choice(palette))
                     for _ in range(26)]

    # ---------- low-level pixel helpers ----------

    def px(self, x: int, y: int, c: tuple):
        if 0 <= x < self.W and 0 <= y < self.H:
            self.surf.set_at((x, y), c)

    def text(self, x: int, y: int, s: str, c: tuple):
        for i, ch in enumerate(s):
            glyph = FONT.get(ch)
            if not glyph:
                continue
            for r, row in enumerate(glyph):
                for b in range(3):
                    if (row >> (2 - b)) & 1:
                        self.px(x + i * 4 + b, y + r, c)

    def line(self, a: tuple, b: tuple, c: tuple, th: int = 1):
        if abs(a[0] - b[0]) > 60 or abs(a[1] - b[1]) > 60:
            return  # projection glitch guard
        pygame.draw.line(self.surf, c, a, b, 1)
        if th > 1:
            pygame.draw.line(self.surf, c, (a[0], a[1] - 1), (b[0], b[1] - 1), 1)
        if th > 2:
            pygame.draw.line(self.surf, c, (a[0], a[1] + 1), (b[0], b[1] + 1), 1)

    # ---------- projection ----------

    def project(self, x: float, y: float, alt_km: float,
                basis: tuple, F: float):
        fx, fy, rx, ry = basis
        d = x * fx + y * fy
        if d < 0.7:
            return None
        lat = x * rx + y * ry
        return (d,
                round(self.OX + F * lat / d),
                round(self.HOR - F * (alt_km * self.alt_comp) / d))

    # ---------- aircraft ----------

    VISUAL_SPAN = {"heavy": 1.2, "jet": 0.68, "prop": 0.32}  # artistic km
    ENGINES = {"heavy": [0.4, 0.8], "jet": [0.45], "prop": []}

    def draw_plane(self, p: Plane, d: float, sx: int, sy: int,
                   heading: float, F: float) -> float:
        span = min(150.0, F * self.VISUAL_SPAN[p.kind] / d)
        if span < 2.5:
            self.px(sx, sy, (222, 222, 222))
            return span
        rel = math.radians((p.heading - heading + 540) % 360 - 180)
        fore = 0.4 + 0.6 * abs(math.cos(rel))
        half = max(2, round(span * fore / 2))
        rho = max(-0.6, min(0.6, p.turn_rate * 0.35))  # bank into turns
        cr, sr = math.cos(rho), math.sin(rho)
        blink = self.tick % 20 < 10

        # horizontal stabilizers
        st = max(2, round(half * 0.38))
        sth = 2 if span > 36 else 1
        for i in range(-st, st + 1):
            x = sx + round(i * cr)
            y = sy - 1 + round(i * sr - abs(i) * 0.1)
            col = (194, 194, 194) if abs(i) > st - 2 else (168, 168, 168)
            for k in range(sth):
                self.px(x, y - k, col)

        # wings, tapering toward the tips
        for i in range(-half, half + 1):
            frac = 1 - abs(i) / half
            th = max(1, round(frac * span / 16))
            x = sx + round(i * cr)
            y = sy + round(i * sr - abs(i) * 0.12)
            for k in range(th):
                self.px(x, y + k, (198, 198, 198) if k == 0 else (158, 158, 158))

        # flap track fairings
        if span > 40:
            for fp in (0.28, 0.58):
                for s in (-1, 1):
                    io = s * half * fp
                    x = sx + round(io * cr)
                    y = (sy + round(io * sr - abs(io) * 0.12)
                         + max(1, round((1 - fp) * span / 16)))
                    self.px(x, y, (117, 117, 117))
                    self.px(x, y + 1, (117, 117, 117))

        # winglets with airline color tips
        if span > 14:
            wl = max(2, round(span / 14))
            for s in (-1, 1):
                tx = sx + round(s * half * cr)
                ty = sy + round(s * half * sr - half * 0.12)
                for k in range(1, wl + 1):
                    col = p.tail if k > wl * 0.5 else (214, 214, 214)
                    self.px(tx + round(k * sr), ty + round(-k * cr), col)

        # nav lights (red left, green right)
        if blink:
            self.px(sx + round(-half * cr),
                    sy + round(-half * sr - half * 0.12) - 1, (239, 68, 68))
            self.px(sx + round(half * cr),
                    sy + round(half * sr - half * 0.12) - 1, (74, 222, 128))

        # engine nacelles with dark intakes and exhaust shimmer
        es = max(2, round(span / 12))
        for fp in self.ENGINES[p.kind]:
            for s in (-1, 1):
                io = s * half * fp
                ex = sx + round(io * cr)
                ey = sy + round(io * sr - abs(io) * 0.12) + 1
                self.surf.fill((138, 138, 138),
                               (ex - es // 2, ey, es, es))
                self.surf.fill((176, 176, 176), (ex - es // 2, ey, es, 1))
                if es >= 4:
                    self.surf.fill((42, 42, 42),
                                   (ex - (es - 2) // 2, ey + 1, es - 2, es - 2))
                else:
                    self.px(ex, ey + 1, (42, 42, 42))
                if span > 34:
                    shim = (77, 55, 42) if self.tick % 2 == 0 else (58, 43, 32)
                    self.px(ex, ey + es, shim)

        # fuselage cross-section with tail cone
        fr = max(1, round(span / 13))
        for yy in range(-fr, fr + 1):
            ww = round(math.sqrt(max(0, fr * fr - yy * yy)))
            if yy == -fr:
                col = (250, 250, 250)
            elif yy < 0:
                col = (240, 240, 240)
            else:
                col = (207, 207, 207)
            self.surf.fill(col, (sx - ww, sy + yy, 2 * ww + 1, 1))
        if fr >= 4:
            ir = fr - 2
            for yy in range(-ir, ir + 1):
                ww = round(math.sqrt(max(0, ir * ir - yy * yy)))
                self.surf.fill((156, 156, 156), (sx - ww, sy + yy, 2 * ww + 1, 1))
            self.surf.fill((79, 79, 79), (sx - 1, sy - 1, 2, 2))
            self.px(sx, sy + fr - 1, (63, 63, 63))
        else:
            self.px(sx, sy, (111, 111, 111))
        if self.tick % 30 < 9:  # belly beacon
            self.px(sx, sy + fr + 1, (248, 113, 113))

        # vertical fin, airline color on the upper band
        fh = max(3, round(span / 3.4))
        fw = max(1, round(span / 22))
        by = sy - fr
        for k in range(1, fh + 1):
            base = p.tail if k > fh * 0.6 else (201, 201, 201)
            for w in range(fw):
                if w == fw - 1 and fw > 1:
                    col = _shade(p.tail, 0.72) if k > fh * 0.6 else (166, 166, 166)
                else:
                    col = base
                self.px(sx + round(k * sr) + w, by + round(-k * cr), col)
        if self.tick % 24 == 0:  # fin strobe
            self.px(sx + round((fh + 1) * sr),
                    by + round(-(fh + 1) * cr), (255, 255, 255))

        return span

    def draw_brackets(self, sx: int, sy: int, span: float):
        rx = round(span / 2) + 5
        ry = max(9, round(span / 4) + 5)
        for s_x in (-1, 1):
            for s_y in (-1, 1):
                cx, cy = sx + s_x * rx, sy + s_y * ry
                for k in range(4):
                    self.px(cx - s_x * k, cy, HIT_1)
                    self.px(cx, cy - s_y * k, HIT_1)

    # ---------- frame ----------

    def draw(self, planes: list[Plane], disp: dict):
        self.tick += 1
        heading = float(disp.get("heading_deg", 180))
        fov = float(disp.get("fov_deg", 50))
        rng_km = float(disp.get("range_km", 60))
        max_ac = int(disp.get("max_aircraft", 8))
        labels = bool(disp.get("labels", True))
        query = str(disp.get("search", "")).upper().strip()

        F = (self.W / 2) / math.tan(math.radians(fov / 2))
        h = math.radians(heading)
        basis = (math.sin(h), math.cos(h), math.cos(h), -math.sin(h))

        s = self.surf
        s.fill(BLACK)
        for x, y, c in self.stars:
            s.set_at((x, y), c)
        s.fill(GROUND, (0, self.HOR + 1, self.W, self.H - self.HOR - 1))
        s.fill(HORIZON, (0, self.HOR, self.W, 1))
        for x, y, c in self.city:
            s.set_at((x, y), c)

        # visible aircraft: in front, inside range, matching search
        visible = []
        for p in planes:
            if query and query not in p.callsign.upper():
                continue
            proj = self.project(p.x, p.y, p.alt_km, basis, F)
            if proj is None:
                continue
            d, sx, sy = proj
            if d > rng_km or sx < -30 or sx > self.W + 30:
                continue
            visible.append((d, sx, sy, p))
        visible.sort(key=lambda v: v[0])
        visible = visible[:max_ac]        # "max aircraft" filter: nearest win
        visible.sort(key=lambda v: -v[0])  # draw far -> near

        for d, sx, sy, p in visible:
            # contrail: twin lines near, merging to one as it recedes
            eoff_km = self.VISUAL_SPAN[p.kind] * 0.3 if p.kind != "prop" else 0
            prev = None
            for j, (tx, ty, ta) in enumerate(p.trail):
                proj = self.project(tx, ty, ta, basis, F)
                if proj is None or proj[0] > rng_km:
                    prev = None
                    continue
                td, tsx, tsy = proj
                if tsx < -40 or tsx > self.W + 40:
                    prev = None
                    continue
                if prev is not None:
                    f = j / max(1, len(p.trail))
                    col = (0, round(60 + 190 * f), round(30 + 95 * f))
                    off = F * eoff_km / ((prev[0] + td) / 2) if eoff_km else 0
                    if off >= 1.6:
                        o = round(off)
                        th = 2 if td < 9 else 1
                        self.line((prev[1] - o, prev[2]), (tsx - o, tsy), col, th)
                        self.line((prev[1] + o, prev[2]), (tsx + o, tsy), col, th)
                    else:
                        th = 3 if td < 8 else (2 if td < 16 else 1)
                        self.line((prev[1], prev[2]), (tsx, tsy), col, th)
                prev = (td, tsx, tsy)

            span = self.draw_plane(p, d, sx, sy, heading, F)
            hit = bool(query)
            if hit and span >= 3:
                self.draw_brackets(sx, sy, span)
            if labels and span >= 5:
                l1 = p.callsign.upper()[:8]
                l2 = "FL" + str(round(p.alt_km * 32.8)).zfill(3)
                ln = max(len(l1), len(l2)) * 4
                lx = sx + round(span / 2) + 7
                if lx + ln > self.W - 2:
                    lx = sx - round(span / 2) - 7 - ln
                lx = max(2, min(self.W - 2 - ln, lx))
                ly = min(max(sy - 6, 9), self.H - 14)
                self.text(lx, ly, l1, HIT_1 if hit else LABEL_1)
                self.text(lx, ly + 7, l2, HIT_2 if hit else LABEL_2)

        # status bar
        s.fill(BLACK, (0, 0, self.W, 8))
        s.fill((16, 51, 31), (0, 8, self.W, 1))
        hdg_txt = f"HDG {int(heading):03d} {DIRS[round(heading / 45) % 8]}"
        self.text(2, 2, hdg_txt, HEADER_GREEN)
        rng_txt = f"RNG {int(rng_km)}KM"
        self.text(self.W // 2 - len(rng_txt) * 2, 2, rng_txt, HEADER_GREEN)
        trk_txt = f"TRK {len(visible)}"
        self.text(self.W - len(trk_txt) * 4 - 2, 2, trk_txt, HEADER_GREEN)

        pygame.transform.scale(self.surf, self.screen.get_size(), self.screen)
        pygame.display.flip()
