#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted robot's first sourdough.

Pure-stdlib procedural illustration (no Pillow dependency, so it runs in
any pinned Python image). Shapes are signed-distance fields rasterised
with one-pixel anti-aliasing at 1024x1024, then encoded as a PNG with
zlib/struct. Composition targets the brief in order: character charm
(one huge hopeful squinting eye, proud tiptoe stance), comedic timing
(the sagging lopsided loaf, flour cloud and stance land as one joke),
visual clarity (robot + loaf centred against a pale arch), and warm
animated-film colour (peach kitchen, teal robot, golden crust).
"""
import math
import os
import random
import struct
import zlib

W = H = 1024
rng = random.Random(20261214)


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return (lerp(c1[0], c2[0], t), lerp(c1[1], c2[1], t), lerp(c1[2], c2[2], t))


class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)

    def blend(self, x, y, col, a):
        if a <= 0.0 or x < 0 or y < 0 or x >= W or y >= H:
            return
        if a > 1.0:
            a = 1.0
        i = (y * W + x) * 3
        p = self.px
        p[i] = int(p[i] + (col[0] - p[i]) * a)
        p[i + 1] = int(p[i + 1] + (col[1] - p[i + 1]) * a)
        p[i + 2] = int(p[i + 2] + (col[2] - p[i + 2]) * a)

    def vgradient(self, y0, y1, c_top, c_bot):
        for y in range(max(0, y0), min(H, y1)):
            t = (y - y0) / max(1, (y1 - y0))
            c = mix(c_top, c_bot, t)
            row = bytes((int(c[0]), int(c[1]), int(c[2]))) * W
            self.px[y * W * 3:(y + 1) * W * 3] = row

    def shape(self, bbox, sdf, c_top, c_bot=None, alpha=1.0):
        """Fill where sdf(x, y) <= 0, AA over ~1px, optional v-gradient."""
        x0, y0, x1, y1 = (int(max(0, bbox[0])), int(max(0, bbox[1])),
                          int(min(W - 1, bbox[2])), int(min(H - 1, bbox[3])))
        span = max(1.0, float(y1 - y0))
        for y in range(y0, y1 + 1):
            col = c_top if c_bot is None else mix(c_top, c_bot, (y - y0) / span)
            for x in range(x0, x1 + 1):
                d = sdf(x + 0.5, y + 0.5)
                if d < 0.5:
                    self.blend(x, y, col, alpha * min(1.0, 0.5 - d))

    def ellipse(self, cx, cy, rx, ry, c_top, c_bot=None, alpha=1.0, rot=0.0):
        cs, sn = math.cos(rot), math.sin(rot)
        r = max(rx, ry) + 2

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            u = (dx * cs + dy * sn) / rx
            v = (-dx * sn + dy * cs) / ry
            return (math.hypot(u, v) - 1.0) * min(rx, ry)

        self.shape((cx - r, cy - r, cx + r, cy + r), sdf, c_top, c_bot, alpha)

    def rrect(self, cx, cy, hw, hh, rad, c_top, c_bot=None, alpha=1.0, rot=0.0):
        cs, sn = math.cos(rot), math.sin(rot)
        r = math.hypot(hw, hh) + 2

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            u = abs(dx * cs + dy * sn) - (hw - rad)
            v = abs(-dx * sn + dy * cs) - (hh - rad)
            return math.hypot(max(u, 0.0), max(v, 0.0)) + min(max(u, v), 0.0) - rad

        self.shape((cx - r, cy - r, cx + r, cy + r), sdf, c_top, c_bot, alpha)

    def capsule(self, ax, ay, bx, by, rad, c_top, c_bot=None, alpha=1.0):
        vx, vy = bx - ax, by - ay
        ll = vx * vx + vy * vy or 1.0

        def sdf(x, y):
            t = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / ll))
            return math.hypot(x - (ax + t * vx), y - (ay + t * vy)) - rad

        self.shape((min(ax, bx) - rad - 2, min(ay, by) - rad - 2,
                    max(ax, bx) + rad + 2, max(ay, by) + rad + 2),
                   sdf, c_top, c_bot, alpha)

    def poly(self, pts, c_top, c_bot=None, alpha=1.0):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        n = len(pts)

        def sdf(x, y):
            inside = False
            dmin = 1e9
            j = n - 1
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                    inside = not inside
                vx, vy = xj - xi, yj - yi
                ll = vx * vx + vy * vy or 1.0
                t = max(0.0, min(1.0, ((x - xi) * vx + (y - yi) * vy) / ll))
                d = math.hypot(x - (xi + t * vx), y - (yi + t * vy))
                if d < dmin:
                    dmin = d
                j = i
            return -dmin if inside else dmin

        self.shape((min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2),
                   sdf, c_top, c_bot, alpha)

    def stroke(self, pts, rad, col, alpha=1.0):
        for a, b in zip(pts, pts[1:]):
            self.capsule(a[0], a[1], b[0], b[1], rad, col, None, alpha)

    def arc(self, cx, cy, r, a0, a1, rad, col, alpha=1.0, ry=None):
        steps = max(8, int(abs(a1 - a0) * r / 6))
        pts = [(cx + r * math.cos(lerp(a0, a1, i / steps)),
                cy + (ry or r) * math.sin(lerp(a0, a1, i / steps)))
               for i in range(steps + 1)]
        self.stroke(pts, rad, col, alpha)

    def glow(self, cx, cy, r, col, alpha=0.5):
        """Soft radial falloff (flour clouds, lamp light, shadows)."""
        x0, x1 = int(max(0, cx - r)), int(min(W - 1, cx + r))
        y0, y1 = int(max(0, cy - r)), int(min(H - 1, cy + r))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = math.hypot(x - cx, y - cy) / r
                if d < 1.0:
                    self.blend(x, y, col, alpha * (1.0 - d) ** 2)

    def speckles(self, cx, cy, rx, ry, n, col, alpha, rmax=3.0):
        for _ in range(n):
            a = rng.uniform(0, math.tau)
            d = math.sqrt(rng.random())
            x, y = cx + rx * d * math.cos(a), cy + ry * d * math.sin(a)
            self.ellipse(x, y, rng.uniform(0.8, rmax), rng.uniform(0.8, rmax),
                         col, None, alpha * rng.uniform(0.4, 1.0))


# Palette: warm peach kitchen, teal robot, golden crust (complementary pop).
CREAM = (255, 243, 214)
PEACH = (250, 205, 150)
TERRA = (214, 120, 78)
WOOD = (146, 90, 52)
WOOD_D = (104, 60, 34)
TEAL = (64, 168, 160)
TEAL_D = (34, 112, 112)
ENAMEL = (255, 238, 205)
RED = (206, 74, 62)
AMBER = (255, 176, 48)
CRUST = (216, 138, 58)
CRUST_D = (150, 82, 32)
FLOUR = (255, 252, 244)
INK = (62, 40, 34)


def background(cv):
    cv.vgradient(0, 800, (252, 214, 158), (232, 146, 96))
    # Pale arched window behind the hero: a halo that silhouettes robot+loaf.
    cv.rrect(512, 430, 330, 400, 320, (255, 240, 198), (255, 222, 168))
    cv.rrect(512, 430, 306, 376, 296, (255, 248, 220), (255, 232, 186))
    cv.glow(512, 360, 430, (255, 255, 235), 0.45)
    # Window mullions, kept faint so they never fight the focal point.
    cv.capsule(512, 70, 512, 790, 7, (238, 196, 140), None, 0.35)
    # Bunting across the top corners: celebration, but out of the centre.
    for side in (-1, 1):
        pts = [(512 + side * (180 + 34 * i), 26 + 26 * math.sin(i / 5 * math.pi)
                + 8 * i) for i in range(11)]
        cv.stroke(pts, 3, WOOD_D, 0.7)
        cols = [RED, TEAL, AMBER, (244, 130, 110)]
        for i in range(1, 10, 2):
            x, y = pts[i]
            cv.poly([(x - 20, y), (x + 20, y + 4), (x, y + 44)], cols[(i // 2) % 4])
    # One shelf each side, sparse: jars right, hanging ladle + whisk left.
    cv.rrect(902, 300, 104, 11, 8, WOOD, WOOD_D)
    for i, (dx, hh, col) in enumerate([(-64, 62, (240, 170, 90)),
                                       (-6, 84, (250, 230, 190)),
                                       (54, 54, (214, 110, 80))]):
        cv.rrect(902 + dx, 300 - hh / 2 - 8, 24, hh / 2, 10, col,
                 mix(col, WOOD_D, 0.25))
        cv.rrect(902 + dx, 292 - hh, 26, 9, 6, WOOD_D)
    cv.capsule(96, 210, 96, 300, 5, WOOD_D)
    cv.ellipse(96, 330, 30, 38, (198, 202, 205), (140, 148, 152))
    cv.ellipse(96, 322, 20, 26, (226, 230, 232), (170, 178, 182))
    cv.capsule(168, 210, 168, 262, 5, WOOD_D)
    cv.ellipse(168, 316, 42, 42, (196, 110, 84), (156, 76, 56))  # copper pan
    cv.ellipse(168, 316, 31, 31, (224, 148, 104), (190, 104, 72))
    # Counter: warm wood top, darker front that will carry the caption plaque.
    cv.rrect(512, 806, 540, 34, 16, (196, 130, 76), WOOD)
    cv.shape((0, 836, W, H),
             lambda x, y: -1.0 if y >= 836 else 836 - y, WOOD, WOOD_D)
    for i in range(6):  # plank seams on the front
        cv.capsule(90 + i * 170, 845, 90 + i * 170, 1018, 3, WOOD_D, None, 0.45)
    cv.capsule(0, 838, W, 838, 4, (226, 164, 104))
    # Soft contact shadow under the hero.
    cv.ellipse(512, 812, 300, 26, (90, 48, 28), None, 0.35)
    cv.glow(512, 806, 300, (80, 42, 24), 0.22)


def flour_sack(cv):
    """Tipped-over sack at left: the 'lost fight with flour' evidence."""
    cv.ellipse(168, 806, 150, 24, (90, 48, 28), None, 0.3)
    # Spilled flour pool first, sack body leaning over it.
    cv.ellipse(238, 800, 128, 22, FLOUR, (238, 226, 205))
    cv.speckles(250, 798, 150, 26, 90, FLOUR, 0.9, 4)
    # Slumped sack body: bulging sides, folded cuff at the top.
    cv.poly([(72, 806), (62, 706), (84, 646), (128, 622), (188, 630),
             (222, 668), (226, 752), (204, 806)], (238, 220, 186),
            (202, 172, 130))
    cv.rrect(148, 638, 66, 20, 12, (226, 202, 164), (196, 166, 124), 1.0,
             rot=0.06)
    cv.ellipse(150, 660, 58, 16, FLOUR, (232, 218, 192))     # flour at mouth
    # Torn corner at the base, spilling the pool.
    cv.ellipse(222, 792, 34, 16, FLOUR, (238, 226, 205), 1.0, rot=-0.3)
    # Stencilled wheat sprig on the sack.
    cv.capsule(128, 772, 140, 700, 4, (176, 128, 74))
    for i in range(5):
        y = 712 + i * 13
        cv.ellipse(124, y, 16, 7, (206, 158, 84), None, 1.0, rot=-0.7)
        cv.ellipse(150, y, 16, 7, (206, 158, 84), None, 1.0, rot=0.7)
    # Little flour footprints marching from sack to robot.
    for i, (x, y) in enumerate([(330, 812), (386, 824), (438, 812)]):
        cv.ellipse(x, y, 15, 8, FLOUR, None, 0.85, rot=0.25 if i % 2 else -0.25)
        for t in range(3):
            cv.ellipse(x + 14, y - 8 + t * 8, 4, 4, FLOUR, None, 0.85)


def loaf(cv):
    """The punchline: a huge loaf sagging off the right of its board.

    Outline is a skewed dome: proud and tall on the left, drooping in a
    soft fold past the board's edge on the right, as if about to slide.
    """
    # Two overlapping domes make the silhouette: tall and proud on the
    # left, slumped lower and heavier on the right (the lopsided joke).
    cv.ellipse(592, 208, 168, 100, (226, 148, 66), CRUST_D, 1.0, rot=0.16)
    cv.ellipse(418, 178, 158, 112, (238, 168, 82), (196, 116, 52), 1.0, rot=-0.07)
    cv.ellipse(452, 108, 150, 40, (250, 202, 124), None, 0.8, rot=-0.08)
    cv.ellipse(330, 216, 62, 62, (244, 184, 100), None, 0.28, rot=0.3)
    # Board across the loaf's base, tilted down toward the heavy side.
    cv.capsule(238, 258, 742, 316, 17, (202, 146, 88), WOOD)
    cv.capsule(238, 252, 742, 310, 6, (228, 178, 116))
    cv.ellipse(228, 256, 26, 17, WOOD, WOOD_D, 1.0, rot=0.12)
    cv.ellipse(228, 256, 9, 6, (120, 72, 40), None, 1.0, rot=0.12)
    # The sag: a soft lobe of crust drooping OVER the board's right end,
    # in front of it, one drip stretching toward the robot's hand.
    cv.ellipse(688, 292, 68, 64, (222, 142, 62), CRUST_D, 1.0, rot=0.3)
    cv.ellipse(668, 258, 46, 32, (240, 172, 88), None, 0.8, rot=0.3)
    cv.arc(660, 288, 50, 0.1, 2.4, 7, CRUST_D, 0.55, ry=58)    # fold crease
    cv.arc(690, 300, 38, 0.3, 2.2, 5, CRUST_D, 0.4, ry=44)     # second fold
    # Fingers gripping the board's front edge (hands were drawn behind).
    for hx, hy in [(316, 282), (706, 330)]:
        for f in (-1, 0, 1):
            cv.ellipse(hx + f * 20, hy + 14, 12, 18, ENAMEL, (232, 204, 160))
        cv.speckles(hx, hy + 10, 28, 14, 22, FLOUR, 0.95, 3.2)
    # Three proud scoring slashes opening pale along the crown.
    for cx, cy, rot in [(384, 142, -0.55), (496, 120, -0.4), (600, 146, -0.2)]:
        cv.ellipse(cx, cy, 58, 15, CRUST_D, None, 0.85, rot=rot)
        cv.ellipse(cx, cy - 3, 54, 12, (255, 232, 188), (244, 204, 140),
                   1.0, rot=rot)
        cv.ellipse(cx, cy - 4, 40, 6, (255, 246, 220), None, 1.0, rot=rot)
    # Crust speckle + a dusting of flour that survived the oven.
    cv.speckles(505, 185, 205, 95, 200, CRUST_D, 0.3, 3.2)
    cv.speckles(460, 112, 175, 38, 120, FLOUR, 0.7, 3.6)
    # Steam curls, one resolving into a tiny heart: it knows it's loved.
    for cx, ph in [(380, 0.0), (520, 1.6)]:
        pts = [(cx + 16 * math.sin(ph + i / 14 * math.tau), 66 - i * 3.4)
               for i in range(15)]
        cv.stroke(pts, 6, (255, 255, 255), 0.55)
    hx, hy, s = 648, 66, 15
    heart = [(hx + s * 16 * math.sin(t) ** 3 / 16,
              hy - s * (13 * math.cos(t) - 5 * math.cos(2 * t)
                        - 2 * math.cos(3 * t) - math.cos(4 * t)) / 16)
             for t in [i / 40 * math.tau for i in range(41)]]
    cv.poly(heart, (244, 130, 120), RED, 0.9)


def robot(cv):
    """Tiny earnest robot: big hopeful eye, apron, tiptoe proud stance."""
    # Arms first (behind body), straining up to the board's underside.
    for sx, hx, hy in [(428, 316, 282), (596, 706, 330)]:
        cv.capsule(sx, 612, (sx + hx) / 2 + (30 if sx < 512 else -30), 452,
                   27, TEAL_D)
        cv.capsule((sx + hx) / 2 + (30 if sx < 512 else -30), 452, hx, hy,
                   24, TEAL, TEAL_D)
        cv.ellipse(sx, 612, 34, 34, TEAL_D)                 # shoulder joint
        cv.ellipse(hx, hy, 30, 26, ENAMEL, (232, 204, 160))  # mitten hand
        for f in (-1, 0, 1):                                 # stubby fingers
            cv.ellipse(hx + f * 17, hy - 22, 9, 13, ENAMEL, (232, 204, 160))
        cv.speckles(hx, hy, 26, 20, 26, FLOUR, 0.95, 3.4)    # floury hands
    # Wobble lines by the straining arms sell the effort.
    for x, y, a in [(338, 430, 2.6), (700, 470, 0.5), (318, 520, 2.9)]:
        cv.arc(x, y, 34, a, a + 0.9, 5, WOOD_D, 0.5)
    # Legs: one planted, one on tiptoe like a ballet lift gone brave.
    cv.capsule(466, 742, 452, 792, 19, TEAL_D)
    cv.ellipse(446, 800, 40, 15, RED, (168, 52, 44))         # planted shoe
    cv.capsule(560, 742, 592, 778, 19, TEAL_D)
    cv.ellipse(606, 786, 38, 14, RED, (168, 52, 44), 1.0, rot=-0.55)  # tiptoe
    # Round body with a soft belly highlight.
    cv.ellipse(512, 664, 132, 118, (92, 196, 184), TEAL_D)
    cv.ellipse(468, 620, 66, 54, (160, 226, 214), None, 0.55, rot=-0.5)
    # Apron: cream, red gingham hem, heart pocket, flour handprint.
    apron = [(448, 586), (576, 586), (606, 700), (592, 768), (432, 768),
             (418, 700)]
    cv.poly(apron, (255, 248, 232), (238, 222, 192))
    cv.capsule(452, 588, 470, 540, 10, RED)                  # neck straps
    cv.capsule(572, 588, 554, 540, 10, RED)
    for i in range(7):                                       # gingham hem
        if i % 2 == 0:
            cv.rrect(452 + i * 20, 748, 11, 13, 4, RED, None, 0.85)
    cv.rrect(512, 700, 44, 36, 12, (255, 238, 214), (240, 216, 178))
    hx, hy, s = 512, 696, 13
    heart = [(hx + s * 16 * math.sin(t) ** 3 / 16,
              hy - s * (13 * math.cos(t) - 5 * math.cos(2 * t)
                        - 2 * math.cos(3 * t) - math.cos(4 * t)) / 16)
             for t in [i / 36 * math.tau for i in range(37)]]
    cv.poly(heart, (244, 130, 120), RED)
    cv.ellipse(462, 646, 24, 28, FLOUR, None, 0.9, rot=0.3)  # handprint palm
    for f in range(4):
        cv.ellipse(442 + f * 14, 614 - (6 if f in (1, 2) else 0), 6, 12,
                   FLOUR, None, 0.9, rot=-0.25 + f * 0.16)
    cv.speckles(512, 676, 82, 84, 130, FLOUR, 0.8, 3.6)      # apron dusting
    # Legs redrawn below the apron hem so the tiptoe stance reads.
    cv.capsule(466, 756, 456, 790, 17, TEAL_D)
    cv.ellipse(448, 800, 40, 15, RED, (168, 52, 44))
    cv.capsule(558, 756, 590, 780, 17, TEAL_D)
    cv.ellipse(606, 788, 38, 14, RED, (168, 52, 44), 1.0, rot=-0.55)
    # Head: big enamel dome, teal ear caps, antenna with a warm bulb.
    cv.capsule(512, 368, 512, 322, 7, TEAL_D)
    cv.glow(512, 308, 44, AMBER, 0.55)
    cv.ellipse(512, 308, 17, 17, (255, 206, 96), AMBER)
    cv.ellipse(506, 302, 6, 6, (255, 246, 214))
    cv.ellipse(368, 462, 30, 44, TEAL, TEAL_D)               # ears
    cv.ellipse(656, 462, 30, 44, TEAL, TEAL_D)
    cv.ellipse(368, 462, 14, 24, AMBER, (232, 140, 40))
    cv.ellipse(656, 462, 14, 24, AMBER, (232, 140, 40))
    cv.ellipse(512, 462, 156, 138, (255, 246, 224), (240, 214, 172))
    cv.ellipse(452, 398, 78, 52, (255, 255, 248), None, 0.65, rot=-0.45)
    # Face plate: deep teal visor so the one glowing eye pops.
    cv.rrect(512, 462, 118, 96, 84, (30, 66, 74), (18, 44, 54))
    # The eye: huge, amber, looking UP at the loaf, lid squinting proud.
    cv.glow(512, 448, 96, AMBER, 0.5)
    cv.ellipse(512, 450, 74, 62, (255, 214, 120), AMBER)
    cv.ellipse(512, 436, 34, 36, (84, 48, 28))               # pupil, raised
    cv.ellipse(512, 428, 17, 19, (46, 28, 20))
    cv.ellipse(500, 418, 10, 10, (255, 255, 250))            # catchlights
    cv.ellipse(526, 446, 5, 5, (255, 244, 210))
    # Squinting upper lid (visor-coloured) + three proud lashes.
    cv.ellipse(512, 398, 80, 34, (24, 56, 66), None, 1.0, rot=-0.05)
    # The squint itself: a curved lid line pressing down over the pupil,
    # with cream lashes flicking up against the dark visor.
    cv.arc(512, 452, 72, math.pi * 1.12, math.pi * 1.88, 8, (84, 48, 28),
           0.9, ry=58)
    for dx in (-52, 50):  # two short lashes at the eye's outer corners
        cv.capsule(512 + dx, 410, 512 + dx * 1.25, 392, 5, (84, 48, 28))
    # Small open smile of disbelief below the eye, rosy cheeks either side.
    cv.arc(512, 516, 30, 0.25, math.pi - 0.25, 7, (255, 214, 150))
    cv.ellipse(512, 532, 15, 10, (255, 150, 120), None, 0.9)
    cv.ellipse(416, 516, 26, 15, (248, 150, 128), None, 0.75, rot=0.2)
    cv.ellipse(608, 516, 26, 15, (248, 150, 128), None, 0.75, rot=-0.2)
    # Flour lost the fight all over the face: cap, cheek smear, nose dot.
    cv.ellipse(446, 352, 74, 30, FLOUR, None, 0.95, rot=-0.35)
    cv.speckles(470, 362, 96, 34, 90, FLOUR, 0.95, 4.2)
    cv.ellipse(612, 410, 34, 22, FLOUR, None, 0.85, rot=0.5)
    cv.speckles(600, 470, 52, 70, 70, FLOUR, 0.8, 3.6)
    cv.ellipse(512, 502, 9, 7, FLOUR, None, 0.95)
    # A tiny red neckerchief knot peeking under the chin: baker, officially.
    cv.poly([(478, 588), (546, 588), (512, 632)], RED, (168, 52, 44))
    cv.ellipse(512, 590, 16, 13, (224, 92, 78), RED)


# 5x7 bitmap glyphs for the caption plaque (only letters the plaque needs).
GLYPHS = {
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    " ": ["00000"] * 7,
}


def plaque(cv):
    """Wooden sign on the counter front: the caption that lands the joke."""
    cv.rrect(512, 928, 302, 66, 22, (120, 74, 42), WOOD_D)
    cv.rrect(512, 928, 286, 52, 16, (255, 240, 206), (250, 226, 182))
    for dx in (-288, 288):
        cv.ellipse(512 + dx, 928, 7, 7, WOOD_D)
    text, scale, gap = "LOAF ACHIEVED!", 7, 5
    width = len(text) * (5 * scale + gap) - gap
    x = 512 - width / 2
    for ch in text:
        for row, line in enumerate(GLYPHS[ch]):
            for col, bit in enumerate(line):
                if bit == "1":
                    cv.rrect(x + col * scale + scale / 2,
                             928 - 3 * scale + row * scale,
                             scale / 2 + 1.2, scale / 2 + 1.2, 3.5,
                             (150, 74, 40))
        x += 5 * scale + gap
    # A dusting of flour settled on the sign, because of course it did.
    cv.speckles(512, 884, 270, 12, 70, FLOUR, 0.9, 3.4)


def foreground(cv):
    # Rolling pin abandoned right, still floury; a cracked egg for story.
    cv.capsule(812, 792, 952, 764, 17, (222, 172, 112), (190, 138, 82))
    cv.capsule(782, 798, 816, 791, 9, WOOD_D)
    cv.capsule(948, 765, 984, 758, 9, WOOD_D)
    cv.speckles(882, 778, 70, 14, 60, FLOUR, 0.9, 3.4)
    cv.ellipse(770, 812, 26, 10, (255, 214, 110), None, 0.95)   # yolk spill
    cv.poly([(742, 800), (758, 786), (772, 798), (786, 786), (798, 802),
             (780, 810), (756, 810)], (255, 250, 238), (238, 224, 198))
    # Flour cloud still hanging in the air around the hero (soft, layered).
    for cx, cy, r, a in [(300, 560, 120, 0.34), (726, 540, 130, 0.34),
                         (252, 700, 100, 0.3), (780, 690, 105, 0.3),
                         (512, 300, 150, 0.16)]:
        cv.glow(cx, cy, r, FLOUR, a)
    cv.speckles(512, 560, 360, 280, 170, FLOUR, 0.5, 2.6)
    cv.speckles(512, 240, 330, 150, 80, FLOUR, 0.45, 2.4)
    # Warm vignette to close the frame like a film still.
    for y in range(H):
        for x in range(0, W, 4):
            d = math.hypot(x - 512, y - 470) / 760.0
            if d > 0.72:
                a = min(0.30, (d - 0.72) * 0.55)
                for dx in range(4):
                    cv.blend(x + dx, y, (94, 44, 30), a)


def save_png(cv, path):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += cv.px[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    cv = Canvas()
    background(cv)
    flour_sack(cv)
    robot(cv)      # arms/hands first...
    loaf(cv)       # ...so the board rests in the hands, loaf on top
    foreground(cv)
    plaque(cv)
    out = os.environ.get("ENTRY_OUT", "/output/entry.png")
    size = save_png(cv, out)
    print(f"wrote {out}: {W}x{H} PNG, {size} bytes")


if __name__ == "__main__":
    main()
