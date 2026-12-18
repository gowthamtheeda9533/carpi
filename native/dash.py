#!/usr/bin/env python3
"""CarPi dash screen, native version (no web browser).

Same look as web/cluster.js (Version F2): the drawing code is a line-by-line port
of the canvas code to cairo. pygame/SDL puts the result straight on the screen
(KMS/DRM, no desktop, no browser), so it is up within a second or two of boot.

Data comes from the CarPi server's websocket, exactly like the browser version,
so the phone pedal, OBD, modes and settings all work the same.
"""
import asyncio
import json
import math
import os
import random
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path

T_START = time.monotonic()
HERE = Path(__file__).resolve().parent
APP = HERE.parent
SERVER = os.environ.get("CARPI_SERVER", "localhost:8000")
PI = math.pi

# fonts: let fontconfig find the bundled Inter Tight files
try:
    fdir = Path.home() / ".local/share/fonts"
    fdir.mkdir(parents=True, exist_ok=True)
    link = fdir / "carpi"
    if not link.exists():
        link.symlink_to(APP / "web" / "fonts")
except Exception:
    pass

import cairo  # noqa: E402
import numpy as np  # noqa: E402

# ------------------------------------------------------------------ geometry (same as cluster.js)
CXm, BW, DW, DH = 580, 64, 1161, 527
PL = [(356, 413), (246, 228), (326, 105)]
PR = [(2 * CXm - q[0], q[1]) for q in PL]
HEXC = [(421, 105), (739, 105), (819, 228), (709, 413), (451, 413), (341, 228)]


def lerp(a, b, f):
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)


def along(p, f):
    f = max(0.0, min(2.0, f))
    return lerp(p[0], p[1], f) if f <= 1 else lerp(p[1], p[2], f - 1)


def spdF(s):
    if s <= 80:
        return s / 80
    if s <= 120:
        return 1 + (s - 80) / 40 * .67
    return 1.67 + (min(s, 160) - 120) / 40 * .33


def rpmF(r):
    r /= 1000
    return r / 4 if r <= 4 else 1 + (r - 4) / 3 * .86


spTicks = [(spdF(v), '' if v % 20 else str(v), 1 if v % 20 else 0) for v in range(0, 121, 10)]
spTicks += [(spdF(140), '', 1), (spdF(160), '160', 0)]
rpTicks = [(rpmF(v), '' if v % 1000 else str(v // 1000), 1 if v % 1000 else 0) for v in range(0, 7001, 500)]
RED_FROM = rpmF(6500)
FONT = {200: 'Inter Tight ExtraLight', 300: 'Inter Tight Light', 400: 'Inter Tight',
        500: 'Inter Tight Medium', 600: 'Inter Tight SemiBold'}

# ------------------------------------------------------------------ state
S = {
    'tgt': {'rpm': 0, 'speed': 0, 'throttle': 0, 'load': 0, 'gear': 1, 'sport': True, 'cruise_view': False},
    'rpm': 0.0, 'speed': 0.0, 'load': 0.0,
    'sport': True, 'sweep': 1.0, 'hw': 0.0, 'road': 0.0,
    'settings': {'mode': 'sport', 'car': 'gt', 'volume': 70, 'sound': True, 'brightness': 100,
                 'speed_limit': 35, 'highway': True},
    'lastData': -99.0, 'connected': False, 'build': None, 'restart': False, 'relayout': False,
}


# ------------------------------------------------------------------ small cairo helpers
@lru_cache(maxsize=512)
def rgba(s):
    s = s.strip()
    if s.startswith('#'):
        h = s[1:]
        if len(h) == 3:
            h = ''.join(ch * 2 for ch in h)
        return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, 1.0)
    v = s[s.index('(') + 1:-1].split(',')
    a = float(v[3]) if len(v) > 3 else 1.0
    return (float(v[0]) / 255, float(v[1]) / 255, float(v[2]) / 255, a)


def src(c, col, alpha=1.0):
    r, g, b, a = rgba(col)
    c.set_source_rgba(r, g, b, a * alpha)


def lin(x0, y0, x1, y1, stops):
    p = cairo.LinearGradient(x0, y0, x1, y1)
    for o, col in stops:
        p.add_color_stop_rgba(o, *rgba(col))
    return p


def rad(x0, y0, r0, x1, y1, r1, stops):
    p = cairo.RadialGradient(x0, y0, r0, x1, y1, r1)
    for o, col in stops:
        p.add_color_stop_rgba(o, *rgba(col))
    return p


def poly(c, pts):
    c.new_path()
    c.move_to(*pts[0])
    for q in pts[1:]:
        c.line_to(*q)


def rr(c, x, y, w, h, r):
    c.new_path()
    c.arc(x + w - r, y + r, r, -PI / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, PI / 2)
    c.arc(x + r, y + h - r, r, PI / 2, PI)
    c.arc(x + r, y + r, r, PI, 1.5 * PI)
    c.close_path()


def ellipse(c, x, y, rx, ry):
    c.new_sub_path()
    c.save()
    c.translate(x, y)
    c.scale(rx, ry)
    c.arc(0, 0, 1, 0, 2 * PI)
    c.restore()


def fill_rect(c, x, y, w, h):
    c.new_path()
    c.rectangle(x, y, w, h)
    c.fill()


def stroke_line(c, pts):
    poly(c, pts)
    c.stroke()


def font(c, w, size):
    c.select_font_face(FONT[w], cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size)


def measure(c, s):
    return c.text_extents(s).x_advance


def text(c, s, x, y, align='left', base='alphabetic'):
    if align != 'left':
        w = measure(c, s)
        x -= w if align == 'right' else w / 2
    if base == 'middle':
        a, d = c.font_extents()[:2]   # canvas 'middle' = middle of the em box
        if a + d > 0:
            y += (a - d) / 2 * c.get_font_matrix().xx / (a + d)
    c.new_path()
    c.move_to(x, y)
    c.show_text(s)
    c.new_path()


def surf(w, h):
    return cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, int(w)), max(1, int(h)))


# Gaussian blur (3 box passes) of a premultiplied ARGB surface, only where it has pixels
def _box(a, r, axis):
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad), axis=axis)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return (hi - lo) / (2 * r + 1)


def shadowize(sf, color, sigma):
    """Turn what is drawn on sf into a canvas-style shadow: tinted, blurred."""
    sf.flush()
    w, h, st = sf.get_width(), sf.get_height(), sf.get_stride()
    arr = np.ndarray((h, st // 4, 4), np.uint8, sf.get_data())[:, :w]
    al = arr[..., 3]
    ys, xs = np.nonzero(al)
    if not len(ys):
        return
    cr, cg, cb, ca = rgba(color)
    pad = int(sigma * 3) + 2
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    a = al[y0:y1, x0:x1].astype(np.float32) * ca
    r = max(1, int(round((math.sqrt(4 * sigma * sigma + 1) - 1) / 2)))
    for _ in range(3):
        a = _box(a, r, 0)
        a = _box(a, r, 1)
    out = np.empty((y1 - y0, x1 - x0, 4), np.float32)
    out[..., 0] = a * cb  # cairo ARGB32 = B,G,R,A in memory (little endian)
    out[..., 1] = a * cg
    out[..., 2] = a * cr
    out[..., 3] = a
    arr[:] = 0
    arr[y0:y1, x0:x1] = np.clip(out + .5, 0, 255).astype(np.uint8)
    sf.mark_dirty()


def glow_draw(c, color, blur_px, fn, also_draw=True):
    """canvas shadowColor/shadowBlur: draw fn's shapes with a blurred glow under them."""
    tg = c.get_target()
    tmp = surf(tg.get_width(), tg.get_height())
    t = cairo.Context(tmp)
    t.set_matrix(c.get_matrix())
    fn(t)
    shadowize(tmp, color, blur_px / 2)
    c.save()
    c.identity_matrix()
    c.set_source_surface(tmp, 0, 0)
    c.paint()
    c.restore()
    if also_draw:
        fn(c)


# ------------------------------------------------------------------ layout
L = {}


def layout(pw, ph):
    s = ph / DH
    if DW * s > pw:
        s = pw / DW
    Wd, Hd = pw / s, ph / s
    extra = (Wd - DW) / 2
    L.update(pw=pw, ph=ph, s=s, Wd=Wd, Hd=Hd, OX=extra, OY=(Hd - DH) / 2, DX=max(0, min(extra * .7, 230)))


def T(c, g=0):
    s = L['s']
    c.set_matrix(cairo.Matrix(s, 0, 0, s, (L['OX'] + g * L['DX']) * s, L['OY'] * s))


def rectPx(x0, y0, x1, y1, g):
    s = L['s']
    ox, oy = (L['OX'] + g * L['DX']) * s, L['OY'] * s
    x, y = math.floor(x0 * s + ox), math.floor(y0 * s + oy)
    return (x, y, math.ceil(x1 * s + ox) - x, math.ceil(y1 * s + oy) - y)


# ------------------------------------------------------------------ static layers
def buildBg(sp):
    c_s = surf(L['pw'], L['ph'])
    g2 = cairo.Context(c_s)
    T(g2, 0)
    x0, y0, W, H = -L['OX'], -L['OY'], L['Wd'], L['Hd']
    g2.set_source(lin(0, 0, 0, DH, [(0, '#272b30'), (.5, '#1b1e22'), (1, '#121416')]))
    fill_rect(g2, x0, y0, W, H)

    def glow(x, y, r, col):
        g2.set_source(rad(x, y, 0, x, y, r, [(0, col), (1, 'rgba(0,0,0,0)')]))
        fill_rect(g2, x - r, y - r, r * 2, r * 2)
    glow(CXm, 470, 330 + L['DX'] * .6, 'rgba(170,25,25,.42)' if sp else 'rgba(30,80,160,.3)')
    g2.set_source(rad(CXm, 260, 200, CXm, 260, 700 + L['DX'], [(0, 'rgba(0,0,0,0)'), (1, 'rgba(0,0,0,.6)')]))
    fill_rect(g2, x0, y0, W, H)
    # honeycomb behind the speed
    hs = surf(L['pw'], L['ph'])
    hc = cairo.Context(hs)
    T(hc, 0)
    r, dx = 15, 15 * math.sqrt(3)
    src(hc, 'rgba(200,215,230,.55)')
    hc.set_line_width(.7)
    y, row = 60, 0
    while y < 480:
        x = 280 + (dx / 2 if row % 2 else 0)
        while x < 880:
            hc.new_path()
            for k in range(6):
                a = PI / 3 * k + PI / 6
                (hc.line_to if k else hc.move_to)(x + r * math.cos(a), y + r * math.sin(a))
            hc.close_path()
            hc.stroke()
            x += dx
        y += r * 1.5
        row += 1
    hc.set_operator(cairo.OPERATOR_DEST_IN)
    hc.set_source(rad(CXm, 250, 20, CXm, 250, 250, [(0, 'rgba(0,0,0,.24)'), (.6, 'rgba(0,0,0,.08)'), (1, 'rgba(0,0,0,0)')]))
    fill_rect(hc, 0, 0, DW, DH)
    g2.save()
    g2.identity_matrix()
    g2.set_source_surface(hs, 0, 0)
    g2.paint()
    g2.restore()
    T(g2, 0)
    # gauge frames
    for side in (-1, 1):
        T(g2, side)
        P = PL if side < 0 else PR
        inw = -side

        def off(q, d):
            return (q[0] + inw * d, q[1])
        src(g2, 'rgba(210,220,230,.16)')
        g2.set_line_width(1.2)
        stroke_line(g2, [off(along(P, 0), 120), off(along(P, 1), 88), off(along(P, 2), 88)])
        tl = (P[2][0] + inw * 120, P[2][1])
        src(g2, 'rgba(232,235,240,.92)')
        g2.set_line_width(4.5)
        g2.set_line_join(cairo.LINE_JOIN_ROUND)
        stroke_line(g2, [P[0], P[1], P[2], tl])
        for k, col in ((0, '#3f7fe0'), (1, '#8aa6d8'), (2, '#e0263a')):
            src(g2, col)
            fill_rect(g2, min(tl[0], tl[0] - inw * 44) + k * 15, tl[1] - 1.5, 12, 3)
        font(g2, 300, 13)
        src(g2, 'rgba(220,225,232,.85)')
        text(g2, 'mph' if side < 0 else '1/min x1000', 375 if side < 0 else 768, 97, 'center')
    # bottom rails
    T(g2, -1)
    src(g2, 'rgba(225,229,235,.75)')
    g2.set_line_width(3)
    stroke_line(g2, [(150, 398), (238, 398), (262, 415), (340, 415)])
    T(g2, 1)
    stroke_line(g2, [(1011, 398), (923, 398), (899, 415), (821, 415)])
    T(g2, 0)
    a_, b_ = ('#c8141e', '#ff8a2a') if sp else ('#1d5fd0', '#7cc4ff')
    g2.set_source(lin(448, 0, 512, 0, [(0, a_), (1, b_)]))
    fill_rect(g2, 448, 412, 64, 3.5)
    g2.set_source(lin(712, 0, 648, 0, [(0, a_), (1, b_)]))
    fill_rect(g2, 648, 412, 64, 3.5)
    # badge
    g2.save()
    g2.translate(CXm - 5, 172)
    g2.transform(cairo.Matrix(1, 0, -.35, 1, 0, 0))
    for col, x in (('#e9edf2', -26), ('#b9c3cf', -15), ('#ff3b2f' if sp else '#4d9bff', -4)):
        src(g2, col)
        fill_rect(g2, x, -9, 8, 18)
    g2.restore()
    font(g2, 600, 22)
    src(g2, '#f2f4f7')
    text(g2, 'S', CXm + 10, 173, 'left', 'middle')
    font(g2, 400, 16)
    src(g2, '#ff3d52' if sp else '#5aa2ff')
    text(g2, 'SPORT' if sp else 'COMFORT', CXm - 7, 452, 'center')
    # speed-limit sign + bottom-left info
    T(g2, -1)
    src(g2, '#f4f4f2')
    rr(g2, 405, 412, 40, 44, 3)
    g2.fill()
    src(g2, '#111')
    g2.set_line_width(1.2)
    g2.new_path()
    g2.rectangle(407.5, 414.5, 35, 39)
    g2.stroke()
    font(g2, 500, 7.5)
    text(g2, 'SPEED', 425, 423, 'center')
    text(g2, 'LIMIT', 425, 431, 'center')
    font(g2, 500, 16)
    text(g2, str(S['settings'].get('speed_limit') or 35), 425, 450, 'center')
    font(g2, 400, 13)
    src(g2, '#a8d93a')
    text(g2, 'AUTO H', 45, 428)
    font(g2, 300, 22)
    src(g2, '#eef0f3')
    text(g2, '409', 120, 440)
    font(g2, 300, 15)
    src(g2, 'rgba(215,220,226,.8)')
    text(g2, 'mi', 160, 440)
    g2.set_line_width(1.3)
    g2.new_path()
    g2.rectangle(47, 443, 9, 12)
    g2.stroke()
    stroke_line(g2, [(56, 447), (61, 449), (61, 455)])
    poly(g2, [(66, 450), (71, 447), (71, 453)])
    g2.fill()
    font(g2, 300, 12)
    text(g2, '0', 85, 454)
    text(g2, '1', 204, 454)
    for k in range(6):
        src(g2, 'rgba(235,238,242,.9)' if k < 5 else 'rgba(235,238,242,.25)')
        g2.save()
        g2.translate(96 + k * 17.5, 450)
        g2.transform(cairo.Matrix(1, 0, -.4, 1, 0, 0))
        fill_rect(g2, 0, -2, 15, 4)
        g2.restore()
    # bottom-right info
    T(g2, 1)
    font(g2, 300, 20)
    src(g2, '#eef0f3')
    text(g2, '+ 52', 866, 457)
    font(g2, 300, 15)
    src(g2, 'rgba(215,220,226,.75)')
    text(g2, '°F', 910, 457)
    for col, x in (('#3f7fe0', 948), ('#3f7fe0', 962), ('#e8ecf2', 990),
                   ('#e0263a' if sp else '#3f7fe0', 1012), ('#e0263a' if sp else '#3f7fe0', 1026)):
        g2.save()
        g2.translate(x, 453)
        g2.transform(cairo.Matrix(1, 0, -.4, 1, 0, 0))
        src(g2, col)
        fill_rect(g2, 0, -1.8, 12, 3.6)
        g2.restore()
    x, y = 1076, 450
    src(g2, 'rgba(225,229,235,.8)')
    g2.set_line_width(1.4)
    poly(g2, [(x - 24, y + 4), (x - 22, y - 2), (x - 10, y - 4), (x - 4, y - 10), (x + 4, y - 4), (x + 20, y - 3), (x + 24, y + 4)])
    g2.close_path()
    g2.stroke()
    g2.new_path()
    g2.arc(x - 13, y + 5, 4, 0, 7)
    g2.move_to(x + 18, y + 5)
    g2.arc(x + 14, y + 5, 4, 0, 7)
    g2.stroke()
    return c_s


GBOX = {-1: (180, 85, 462, 428), 1: (DW - 462, 85, DW - 180, 428)}


def buildFg(sp):
    c_s = surf(L['pw'], L['ph'])
    g = cairo.Context(c_s)
    for side in (-1, 1):
        T(g, side)
        P = PL if side < 0 else PR
        inw = -side
        ticks = spTicks if side < 0 else rpTicks
        redFrom = 0 if side < 0 else RED_FROM
        for t, lab, minor in ticks:
            a = along(P, t)
            red = redFrom and t >= redFrom
            ln = 10 if minor else 24
            src(g, '#ff2f3a' if red else 'rgba(235,238,242,.9)')
            g.set_line_width(2 if red else 1.6)
            stroke_line(g, [(a[0] + inw * 4, a[1]), (a[0] + inw * (4 + ln), a[1])])
            if lab:
                font(g, 300, 17)
                src(g, 'rgba(225,229,235,.88)')
                text(g, lab, a[0] - inw * 12, a[1], 'right' if inw > 0 else 'left', 'middle')
        if redFrom:
            src(g, '#ff2f3a')
            g.set_line_width(1.5)
            t = redFrom
            while t <= 1.98:
                a = along(P, t)
                stroke_line(g, [(a[0] + inw * 6, a[1]), (a[0] + inw * 20, a[1])])
                t += .018
        if side < 0:
            m = along(PL, spdF(S['settings'].get('speed_limit') or 35))
            src(g, 'rgba(200,205,212,.8)')
            poly(g, [(m[0] - 6, m[1]), (m[0] - 16, m[1] - 5), (m[0] - 16, m[1] + 5)])
            g.fill()
    return c_s


def bandPts(P, inw, f, N=24):
    o, i = [], []
    for k in range(N + 1):
        q = along(P, f * k / N)
        o.append(q)
        i.append((q[0] + inw * BW, q[1]))
    return o, i


def buildGlow(sp):
    c_s = surf(L['pw'], L['ph'])
    g = cairo.Context(c_s)
    for side in (-1, 1):
        T(g, side)
        P = PL if side < 0 else PR
        o, i = bandPts(P, -side, 2, 40)
        shape = o + i[::-1]

        def fn(cc):
            src(cc, '#000')
            poly(cc, shape)
            cc.close_path()
            cc.fill()
        glow_draw(g, 'rgba(255,45,25,.8)' if sp else 'rgba(50,140,255,.7)', 22 * L['s'], fn, also_draw=False)
        g.set_operator(cairo.OPERATOR_CLEAR)
        poly(g, shape)
        g.close_path()
        g.fill()
        g.set_operator(cairo.OPERATOR_OVER)
    return c_s


# ------------------------------------------------------------------ highway scene
SC = dict(x=330, y=100, w=500, h=320)
H0 = 250
KZ = 413 - H0
RW = 360
LW = RW * 2 / 3


def Pz(xw, z):
    return (CXm + xw / z, H0 + KZ / z)


TR = [dict(l=-1, z=9, v=-3), dict(l=1, z=22, v=-2), dict(l=-1, z=34, v=-1.5)]


def sceneT(c):
    s = L['s']
    c.set_matrix(cairo.Matrix(s, 0, 0, s, -SC['x'] * s, -SC['y'] * s))


def scene_px():
    return math.ceil(SC['w'] * L['s']), math.ceil(SC['h'] * L['s'])


def buildRoad(sp):
    w, h = scene_px()
    c_s = surf(w, h)
    g = cairo.Context(c_s)
    red = '255,50,35' if sp else '60,140,255'
    sceneT(g)
    g.set_source(rad(CXm, H0, 0, CXm, H0, 200, [(0, f'rgba({red},.35)'), (1, f'rgba({red},0)')]))
    fill_rect(g, 380, H0 - 60, 400, 80)
    src(g, f'rgba({red},.18)')
    g.set_line_width(1)
    for k in range(-4, 5):
        stroke_line(g, [Pz(k * RW * .4, 1), Pz(k * RW * .4, 80)])

    def fn(cc):
        src(cc, f'rgb({red})')
        cc.set_line_width(3)
        for s_ in (-1, 1):
            stroke_line(cc, [Pz(s_ * RW, 1), Pz(s_ * RW, 80)])
    glow_draw(g, f'rgba({red},.9)', 10 * L['s'], fn)
    return c_s


def makeSprite(x0, y0, x1, y1, draw):
    k = L['s']
    c_s = surf(math.ceil((x1 - x0) * k), math.ceil((y1 - y0) * k))
    g = cairo.Context(c_s)
    g.set_matrix(cairo.Matrix(k, 0, 0, k, -x0 * k, -y0 * k))
    draw(g)
    return dict(c=c_s, x0=x0, y0=y0, w=x1 - x0, h=y1 - y0)


def drawSprite(c, sp, x, y, sc=1.0):
    c.save()
    c.translate(x + sp['x0'] * sc, y + sp['y0'] * sc)
    c.scale(sp['w'] * sc / sp['c'].get_width(), sp['h'] * sc / sp['c'].get_height())
    c.set_source_surface(sp['c'], 0, 0)
    c.paint()
    c.restore()


def carTop(c, x, y, s, grey):
    c.save()
    c.translate(x, y)
    c.scale(s, s)
    src(c, 'rgba(0,0,0,.5)')
    rr(c, -33, -64, 66, 132, 26)
    c.fill()
    src(c, '#050505')
    for a, b in ((-31, -46), (25, -46), (-31, 30), (25, 30)):
        fill_rect(c, a, b, 6, 20)
    c.set_source(lin(-28, 0, 28, 0, [(0, '#6d747c'), (.5, '#9aa2ab'), (1, '#6d747c')]))
    rr(c, -28, -62, 56, 124, 22)
    c.fill()
    src(c, '#0b0d10')
    c.new_path()
    ellipse(c, -31, -12, 5, 3)
    ellipse(c, 31, -12, 5, 3)
    c.fill()
    src(c, '#5d646c')
    rr(c, -22, -18, 44, 34, 6)
    c.fill()
    c.restore()


def paint_grad(y0, y1):
    return lin(0, y0, 0, y1, [(0, '#4a5059'), (.12, '#1a1d21'), (.6, '#0b0c0e'), (1, '#040405')])


def base(c, x, y, s, hw, tw):
    src(c, 'rgba(0,0,0,.6)')
    c.new_path()
    ellipse(c, x, y + 2 * s, (hw + 10) * s, 9 * s)
    c.fill()
    src(c, '#050505')
    rr(c, x - hw * s, y - 24 * s, tw * s, 24 * s, 5 * s)
    c.fill()
    rr(c, x + (hw - tw) * s, y - 24 * s, tw * s, 24 * s, 5 * s)
    c.fill()
    src(c, '#1b1c1e')
    fill_rect(c, x - hw * s + 3 * s, y - 22 * s, tw * s - 6 * s, 2 * s)
    fill_rect(c, x + (hw - tw) * s + 3 * s, y - 22 * s, tw * s - 6 * s, 2 * s)


def shield(c, x, y, s, w, h, top):
    poly(c, [(x - w * s, y - top * s), (x - (w - 10) * s, y - (top + h) * s),
             (x + (w - 10) * s, y - (top + h) * s), (x + w * s, y - top * s)])
    c.close_path()
    src(c, 'rgba(140,160,185,.14)')
    c.fill_preserve()
    src(c, '#4d545d')
    c.set_line_width(2 * s)
    c.stroke()


def seats(c, x, y, s, d, top):
    for k in (-d, d):
        rr(c, x + (k - 9) * s, y - (top + 16) * s, 18 * s, 16 * s, 6 * s)
        src(c, '#121315')
        c.fill_preserve()
        src(c, '#3d4148')
        c.set_line_width(1.1 * s)
        c.stroke()


def glowFill(c, col, blur, fn):
    glow_draw(c, col, blur * L['s'], fn)


def pipes(c, lst, s):
    for px, py, r in lst:
        src(c, '#9aa1a9')
        c.new_path()
        ellipse(c, px, py, r * s, r * .75 * s)
        c.fill()
        src(c, '#0a0a0a')
        c.new_path()
        ellipse(c, px, py, (r - 1.6) * s, (r - 1.6) * .75 * s)
        c.fill()


PIPES = {'gt': [(-52, -16, 6), (-38, -16, 6), (38, -16, 6), (52, -16, 6)],
         'roadster': [(-9, -17, 6.5), (9, -17, 6.5)], 'track': [(0, -16, 7)]}


def carGT(c, x, y, s, sp):
    base(c, x, y, s, 80, 30)
    shield(c, x, y, s, 46, 24, 64)
    seats(c, x, y, s, 21, 66)
    c.set_source(paint_grad(y - 68 * s, y - 8 * s))
    c.new_path()
    c.move_to(x - 80 * s, y - 12 * s)
    c.line_to(x - 82 * s, y - 38 * s)
    c.curve_to(x - 82 * s, y - 58 * s, x - 70 * s, y - 66 * s, x - 50 * s, y - 68 * s)
    c.line_to(x + 50 * s, y - 68 * s)
    c.curve_to(x + 70 * s, y - 66 * s, x + 82 * s, y - 58 * s, x + 82 * s, y - 38 * s)
    c.line_to(x + 80 * s, y - 12 * s)
    quad(c, x + 80 * s, y - 12 * s, x, y - 6 * s, x - 80 * s, y - 12 * s)
    c.fill()
    src(c, '#08090a')
    poly(c, [(x - 52 * s, y - 69 * s), (x + 52 * s, y - 69 * s), (x + 56 * s, y - 73 * s), (x - 56 * s, y - 73 * s)])
    c.fill()
    src(c, 'rgba(200,208,218,.6)')
    c.set_line_width(1.2 * s)
    stroke_line(c, [(x - 55 * s, y - 73 * s), (x + 55 * s, y - 73 * s)])

    def lights(cc):
        src(cc, '#d3141e')
        fill_rect(cc, x - 76 * s, y - 52 * s, 152 * s, 3 * s)
        poly(cc, [(x - 78 * s, y - 56 * s), (x - 56 * s, y - 56 * s), (x - 56 * s, y - 44 * s), (x - 76 * s, y - 42 * s)])
        cc.fill()
        poly(cc, [(x + 78 * s, y - 56 * s), (x + 56 * s, y - 56 * s), (x + 56 * s, y - 44 * s), (x + 76 * s, y - 42 * s)])
        cc.fill()
    glowFill(c, 'rgba(255,25,25,.95)', 14 * s, lights)
    src(c, '#ff7a6e')
    fill_rect(c, x - 74 * s, y - 54 * s, 16 * s, 1.4 * s)
    fill_rect(c, x + 58 * s, y - 54 * s, 16 * s, 1.4 * s)
    src(c, 'rgba(215,218,222,.85)')
    fill_rect(c, x - 13 * s, y - 40 * s, 26 * s, 10 * s)
    src(c, '#050506')
    poly(c, [(x - 66 * s, y - 24 * s), (x + 66 * s, y - 24 * s), (x + 60 * s, y - 10 * s), (x - 60 * s, y - 10 * s)])
    c.fill()
    src(c, '#2a2d31')
    c.set_line_width(1.4 * s)
    for k in range(-3, 4):
        stroke_line(c, [(x + k * 9 * s, y - 24 * s), (x + k * 9 * s, y - 11 * s)])
    pipes(c, [(x + a * s, y + b * s, r) for a, b, r in PIPES['gt']], s)
    src(c, '#0a0b0c')
    c.new_path()
    ellipse(c, x - 86 * s, y - 60 * s, 6 * s, 4 * s)
    ellipse(c, x + 86 * s, y - 60 * s, 6 * s, 4 * s)
    c.fill()


def quad(c, x0, y0, cx_, cy_, x1, y1):
    """canvas quadraticCurveTo from (x0,y0) (the current point)"""
    c.curve_to(x0 + 2 / 3 * (cx_ - x0), y0 + 2 / 3 * (cy_ - y0),
               x1 + 2 / 3 * (cx_ - x1), y1 + 2 / 3 * (cy_ - y1), x1, y1)


def carRoadster(c, x, y, s, sp):
    base(c, x, y, s, 76, 28)
    shield(c, x, y, s, 40, 22, 66)
    seats(c, x, y, s, 19, 68)
    src(c, '#b9c0c8')
    c.set_line_width(3 * s)
    for k in (-19, 19):
        c.new_path()
        c.arc(x + k * s, y - 82 * s, 10 * s, PI, 0)
        c.stroke()
    c.set_source(paint_grad(y - 74 * s, y - 8 * s))
    c.new_path()
    c.move_to(x - 74 * s, y - 12 * s)
    c.curve_to(x - 86 * s, y - 30 * s, x - 84 * s, y - 58 * s, x - 62 * s, y - 64 * s)
    quad(c, x - 62 * s, y - 64 * s, x - 40 * s, y - 66 * s, x - 34 * s, y - 72 * s)
    c.line_to(x + 34 * s, y - 72 * s)
    quad(c, x + 34 * s, y - 72 * s, x + 40 * s, y - 66 * s, x + 62 * s, y - 64 * s)
    c.curve_to(x + 84 * s, y - 58 * s, x + 86 * s, y - 30 * s, x + 74 * s, y - 12 * s)
    quad(c, x + 74 * s, y - 12 * s, x, y - 5 * s, x - 74 * s, y - 12 * s)
    c.fill()
    src(c, 'rgba(200,208,218,.6)')
    c.set_line_width(1.3 * s)
    c.new_path()
    c.move_to(x - 34 * s, y - 72 * s)
    quad(c, x - 34 * s, y - 72 * s, x, y - 78 * s, x + 34 * s, y - 72 * s)
    c.stroke()
    c.new_path()
    c.move_to(x - 70 * s, y - 60 * s)
    quad(c, x - 70 * s, y - 60 * s, x - 80 * s, y - 50 * s, x - 79 * s, y - 36 * s)
    c.move_to(x + 70 * s, y - 60 * s)
    quad(c, x + 70 * s, y - 60 * s, x + 80 * s, y - 50 * s, x + 79 * s, y - 36 * s)
    src(c, 'rgba(160,168,178,.35)')
    c.stroke()
    L4 = [(-62, -48), (-46, -48), (46, -48), (62, -48)]

    def lights(cc):
        src(cc, '#d3141e')
        for a, b in L4:
            cc.new_path()
            cc.arc(x + a * s, y + b * s, 6.5 * s, 0, 7)
            cc.fill()
    glowFill(c, 'rgba(255,25,25,.95)', 12 * s, lights)
    src(c, '#ff8a80')
    for a, b in L4:
        c.new_path()
        c.arc(x + a * s, y + b * s, 2.4 * s, 0, 7)
        c.fill()
    src(c, 'rgba(215,218,222,.85)')
    fill_rect(c, x - 12 * s, y - 40 * s, 24 * s, 10 * s)
    src(c, '#060607')
    rr(c, x - 40 * s, y - 24 * s, 80 * s, 12 * s, 5 * s)
    c.fill()
    pipes(c, [(x + a * s, y + b * s, r) for a, b, r in PIPES['roadster']], s)
    src(c, '#0a0b0c')
    c.new_path()
    ellipse(c, x - 80 * s, y - 62 * s, 6 * s, 4 * s)
    ellipse(c, x + 80 * s, y - 62 * s, 6 * s, 4 * s)
    c.fill()


def carTrack(c, x, y, s, sp):
    base(c, x, y, s, 82, 32)
    shield(c, x, y, s, 44, 22, 64)
    seats(c, x, y, s, 20, 66)
    c.set_source(paint_grad(y - 68 * s, y - 8 * s))
    poly(c, [(x - 80 * s, y - 12 * s), (x - 84 * s, y - 44 * s), (x - 66 * s, y - 66 * s), (x + 66 * s, y - 66 * s),
             (x + 84 * s, y - 44 * s), (x + 80 * s, y - 12 * s), (x - 80 * s, y - 12 * s)])
    c.fill()
    src(c, 'rgba(200,208,218,.55)')
    c.set_line_width(1.2 * s)
    c.new_path()
    c.move_to(x - 66 * s, y - 66 * s)
    c.line_to(x + 66 * s, y - 66 * s)
    c.move_to(x - 84 * s, y - 44 * s)
    c.line_to(x - 60 * s, y - 40 * s)
    c.line_to(x + 60 * s, y - 40 * s)
    c.line_to(x + 84 * s, y - 44 * s)
    c.stroke()
    src(c, '#16181b')
    fill_rect(c, x - 40 * s, y - 86 * s, 4 * s, 20 * s)
    fill_rect(c, x + 36 * s, y - 86 * s, 4 * s, 20 * s)
    c.set_source(paint_grad(y - 96 * s, y - 84 * s))
    poly(c, [(x - 78 * s, y - 90 * s), (x + 78 * s, y - 90 * s), (x + 80 * s, y - 84 * s), (x - 80 * s, y - 84 * s)])
    c.fill()
    src(c, '#0b0c0e')
    fill_rect(c, x - 80 * s, y - 98 * s, 4 * s, 16 * s)
    fill_rect(c, x + 76 * s, y - 98 * s, 4 * s, 16 * s)
    src(c, 'rgba(210,216,224,.7)')
    stroke_line(c, [(x - 78 * s, y - 90 * s), (x + 78 * s, y - 90 * s)])

    def lights(cc):
        src(cc, '#d3141e')
        for d in (-1, 1):
            poly(cc, [(x + d * 80 * s, y - 58 * s), (x + d * 50 * s, y - 58 * s), (x + d * 58 * s, y - 50 * s),
                      (x + d * 78 * s, y - 50 * s), (x + d * 82 * s, y - 44 * s), (x + d * 84 * s, y - 48 * s)])
            cc.fill()
    glowFill(c, 'rgba(255,25,25,.95)', 13 * s, lights)
    src(c, 'rgba(215,218,222,.85)')
    fill_rect(c, x - 13 * s, y - 36 * s, 26 * s, 10 * s)
    src(c, '#050506')
    poly(c, [(x - 74 * s, y - 24 * s), (x + 74 * s, y - 24 * s), (x + 64 * s, y - 8 * s), (x - 64 * s, y - 8 * s)])
    c.fill()
    src(c, '#2b2e32')
    c.set_line_width(1.6 * s)
    for k in range(-4, 5):
        if k:
            stroke_line(c, [(x + k * 12 * s, y - 24 * s), (x + k * 13 * s, y - 9 * s)])
    src(c, '#e0262f' if sp else '#3d8bff')
    fill_rect(c, x - 74 * s, y - 25 * s, 148 * s, 1.6 * s)
    src(c, '#9aa1a9')
    poly(c, [(x + 9 * s * math.cos(PI / 3 * k), y - 16 * s + 7 * s * math.sin(PI / 3 * k)) for k in range(6)])
    c.fill()
    pipes(c, [(x + a * s, y + b * s, r) for a, b, r in PIPES['track']], s)
    src(c, '#0a0b0c')
    poly(c, [(x - 84 * s, y - 60 * s), (x - 94 * s, y - 64 * s), (x - 90 * s, y - 56 * s)])
    c.fill()
    poly(c, [(x + 84 * s, y - 60 * s), (x + 94 * s, y - 64 * s), (x + 90 * s, y - 56 * s)])
    c.fill()


CARS = {'gt': carGT, 'roadster': carRoadster, 'track': carTrack}


def buildTraffic():
    def d(g):
        s = .5
        g.save()
        g.scale(1, .55)
        carTop(g, 0, -40 * s, s, 1)
        g.restore()
        src(g, '#8b939c')
        fill_rect(g, -26 * s, -16 * s, 52 * s, 12 * s)
        src(g, '#c0262d')
        fill_rect(g, -24 * s, -14 * s, 10 * s, 3 * s)
        fill_rect(g, 14 * s, -14 * s, 10 * s, 3 * s)
    return makeSprite(-22, -34, 22, 4, d)


def buildMask():
    w, h = scene_px()
    m_s = surf(w, h)
    m = cairo.Context(m_s)
    sceneT(m)
    m.set_source(lin(0, 100, 0, 260, [(.62, 'rgba(0,0,0,0)'), (.85, 'rgba(0,0,0,.9)'), (1, '#000')]))
    fill_rect(m, SC['x'], SC['y'], SC['w'], SC['h'])
    return m_s


# ------------------------------------------------------------------ layer cache (built lazily)
class Layers:
    def __init__(self):
        self.d = {}
        self.lock = threading.Lock()

    def get(self, key):
        v = self.d.get(key)
        if v is None:
            with self.lock:
                v = self.d.get(key)
                if v is None:
                    v = self._build(key)
                    self.d[key] = v
        return v

    def _build(self, key):
        kind, _, m = key.partition(':')
        sp = m == 's'
        if kind == 'bg':
            return buildBg(sp)
        if kind == 'fg':
            return buildFg(sp)
        if kind == 'glow':
            return buildGlow(sp)
        if kind == 'road':
            return buildRoad(sp)
        if kind == 'mask':
            return buildMask()
        if kind == 'traffic':
            return buildTraffic()
        if kind in CARS:
            return makeSprite(-100, -106, 100, 14, lambda g: CARS[kind](g, 0, 0, .86, sp))
        raise KeyError(key)

    def clear(self):
        with self.lock:
            self.d = {}

    def warm(self, sport_first):
        """build everything else in the background after the first frame"""
        m1, m2 = ('s', 'c') if sport_first else ('c', 's')
        keys = [f'bg:{m2}', f'fg:{m2}', f'glow:{m2}', f'road:{m1}', 'mask:', 'traffic:',
                f'{S["settings"].get("car", "gt")}:{m1}', f'road:{m2}']
        keys += [f'{c}:{m}' for c in CARS for m in (m1, m2)]
        for k in keys:
            if S['relayout']:
                return
            self.get(k)


LY = Layers()


# ------------------------------------------------------------------ highway scene drawing
class Scene:
    def __init__(self):
        w, h = scene_px()
        self.s = surf(w, h)
        self.c = cairo.Context(self.s)


def drawScene(scn, dt, sp):
    c, k = scn.c, ('s' if sp else 'c')
    S['road'] = (S['road'] + S['speed'] * dt * .15) % 4
    for t in TR:
        t['z'] += t['v'] * dt * (S['speed'] / 65)
        if t['z'] < 1.2:
            t['z'] = 40 + random.random() * 10
            t['l'] = -1 if random.random() < .5 else 1
    c.identity_matrix()
    c.set_operator(cairo.OPERATOR_SOURCE)
    c.set_source_surface(LY.get('road:' + k), 0, 0)
    c.paint()
    c.set_operator(cairo.OPERATOR_OVER)
    sceneT(c)
    red = '255,50,35' if sp else '60,140,255'
    src(c, f'rgba({red},.18)')
    c.set_line_width(1)
    c.new_path()
    for i in range(14):
        z = 1 + ((i * 1.3 - S['road'] * .33) % 18 + 18) % 18
        a, b = Pz(-RW * 1.6, z), Pz(RW * 1.6, z)
        c.move_to(*a)
        c.line_to(*b)
    c.stroke()
    src(c, 'rgba(240,242,245,.92)')
    c.new_path()
    for xw in (-LW / 2, LW / 2):
        for i in range(14):
            z = 1 + i * 4 - S['road']
            z2 = z + 1.7
            if z2 < 1:
                continue
            za = max(1, z)
            pts = [Pz(xw - 3, za), Pz(xw + 3, za), Pz(xw + 3, z2), Pz(xw - 3, z2)]
            c.move_to(*pts[0])
            for q in pts[1:]:
                c.line_to(*q)
            c.close_path()
    c.fill()
    tr = LY.get('traffic:')
    for t in sorted(TR, key=lambda t: -t['z']):
        q = Pz(t['l'] * LW, t['z'] + 2)
        drawSprite(c, tr, q[0], q[1], (1.6 / (t['z'] + 2)) / .5)
    car = S['settings'].get('car') if S['settings'].get('car') in CARS else 'gt'
    drawSprite(c, LY.get(f'{car}:{k}'), CXm, 376)
    if S['load'] > .5 and sp:
        src(c, f'rgba(255,{120 + int(random.random() * 80)},40,{min(.6, (S["load"] - .5) * 1.2)})')
        for a, b, r in PIPES[car]:
            c.new_path()
            ellipse(c, CXm + a * .86, 376 + b * .86, (r - 2) * .86, (r - 2) * .7 * .86)
            c.fill()
    c.identity_matrix()
    c.set_operator(cairo.OPERATOR_DEST_IN)
    c.set_source_surface(LY.get('mask:'), 0, 0)
    c.paint()
    c.set_operator(cairo.OPERATOR_OVER)


# ------------------------------------------------------------------ frame
def gauge(cx, side, f, sp):
    if f <= .004:
        return
    P = PL if side < 0 else PR
    inw = -side

    def off(q, d):
        return (q[0] + inw * d, q[1])
    T(cx, side)
    if f > .02:
        a, b = along(P, 0), along(P, min(f, 1))
        cx.set_source(lin(0, 413, 0, 200, [
            (0, 'rgba(255,60,30,0)' if sp else 'rgba(40,120,255,0)'),
            (.35, 'rgba(255,70,30,.45)' if sp else 'rgba(60,140,255,.35)'),
            (1, 'rgba(0,0,0,0)')]))
        poly(cx, [off(a, BW + 20), off(b, BW + 20), off(b, BW + 62), off(a, BW + 62)])
        cx.close_path()
        cx.fill()
    fe, N = min(2, f + .05), 12
    ptsO, ptsI = [], []
    for k in range(N + 1):
        q = along(P, fe * k / N)
        ptsO.append(off(q, -30))
        ptsI.append(off(q, BW + 30))
    cx.save()
    poly(cx, ptsO + ptsI[::-1])
    cx.close_path()
    cx.clip()
    r = rectPx(*GBOX[side], side)
    cx.identity_matrix()
    cx.set_source_surface(LY.get('glow:' + ('s' if sp else 'c')), 0, 0)
    fill_rect(cx, *r)
    cx.restore()
    T(cx, side)
    o, i = bandPts(P, inw, f)
    top = o[-1]
    y1 = min(330, top[1] - 6)
    if sp:
        stops = [(0, '#c50f1c'), (.28, '#ff3b24'), (.5, '#ff8a4a'), (.75, '#ffc9a0'), (1, '#fff0e6')]
    else:
        stops = [(0, '#0f4fd0'), (.5, '#3d9bff'), (1, '#d8f0ff')]
    cx.set_source(lin(0, 413, 0, y1, stops))
    poly(cx, o + i[::-1])
    cx.close_path()
    cx.fill()
    cx.save()
    h0 = top[1]
    nx = along(P, min(2, f + .12))
    poly(cx, [top, off(top, BW), off(nx, BW), nx])
    cx.close_path()
    cx.clip()
    src(cx, 'rgba(235,240,250,.35)')
    cx.set_line_width(1)
    cx.new_path()
    x = top[0] - 80
    while x < top[0] + 120:
        cx.move_to(x, h0 + 4)
        cx.line_to(x + 24, h0 - 30)
        x += 5
    cx.stroke()
    cx.restore()
    src(cx, '#fff')
    cx.set_line_width(2.5)
    stroke_line(cx, [top, off(top, BW)])


clock = {'s': '', 'ampm': '', 't': 0}


def tickClock():
    now = time.time()
    if now - clock['t'] < 5:
        return
    clock['t'] = now
    lt = time.localtime(now)
    h = lt.tm_hour
    clock['s'] = f'{(h + 11) % 12 + 1}:{lt.tm_min:02d}'
    clock['ampm'] = 'am' if h < 12 else 'pm'


def draw(cx, scn, dt):
    sp = S['sport']
    k = 's' if sp else 'c'
    cx.identity_matrix()
    cx.set_operator(cairo.OPERATOR_SOURCE)
    cx.set_source_surface(LY.get('bg:' + k), 0, 0)
    cx.paint()
    cx.set_operator(cairo.OPERATOR_OVER)
    sw = math.sin(PI * (1 - S['sweep'])) * 2 if S['sweep'] > 0 else 0
    gauge(cx, -1, max(spdF(S['speed']), sw), sp)
    gauge(cx, 1, max(rpmF(S['rpm']), sw), sp)
    cx.identity_matrix()
    fg = LY.get('fg:' + k)
    for side in (-1, 1):
        cx.set_source_surface(fg, 0, 0)
        fill_rect(cx, *rectPx(*GBOX[side], side))
    T(cx, 0)
    h = S['hw']
    st = str(int(round(S['speed'])))
    if h > .01:
        drawScene(scn, dt, sp)
        T(cx, 0)
        cx.save()
        poly(cx, HEXC)
        cx.close_path()
        cx.clip()
        cx.translate(SC['x'], SC['y'])
        cx.scale(SC['w'] / scn.s.get_width(), SC['h'] / scn.s.get_height())
        cx.set_source_surface(scn.s, 0, 0)
        cx.paint_with_alpha(h)
        cx.restore()
        T(cx, 0)
        src(cx, 'rgba(210,220,230,.22)', h)
        cx.set_line_width(1.2)
        poly(cx, HEXC)
        cx.close_path()
        cx.stroke()
        font(cx, 300, 34)
        src(cx, '#f4f6f8', h)
        text(cx, st, CXm, 226, 'center')
        w = measure(cx, st)
        font(cx, 300, 13)
        src(cx, 'rgba(225,229,235,.85)', h)
        text(cx, 'mph', CXm + w / 2 + 5, 226)
        src(cx, '#8fd23a', h)
        cx.set_line_width(1.8)
        x, y = CXm - w / 2 - 26, 216
        cx.new_path()
        cx.arc(x, y, 8, PI * .8, PI * 2.2)
        cx.stroke()
        stroke_line(cx, [(x, y), (x + 5, y - 5)])
    if h < .99:
        al = 1 - h
        font(cx, 200, 78)
        src(cx, '#f4f6f8', al)
        text(cx, st, CXm, 272, 'center')
        sw2 = measure(cx, st)
        font(cx, 300, 19)
        src(cx, 'rgba(225,229,235,.85)', al)
        text(cx, '31', CXm + sw2 / 2 + 10, 246)
        font(cx, 300, 15)
        text(cx, 'mph', CXm, 300, 'center')
    gearTxt = ('S' + str(S['tgt'].get('gear') or 1)) if sp else 'D'
    if h < .99:
        font(cx, 300, 30)
        src(cx, '#f2f4f7', 1 - h)
        text(cx, gearTxt, CXm - 4, 399, 'center')
    if h > .01:
        font(cx, 300, 16)
        src(cx, '#f2f4f7', h)
        text(cx, gearTxt, CXm - 4, 254, 'center')
    T(cx, -1)
    font(cx, 300, 20)
    src(cx, '#eef0f3')
    text(cx, clock['s'], 233, 457)
    cw = measure(cx, clock['s'])
    font(cx, 300, 15)
    src(cx, 'rgba(215,220,226,.75)')
    text(cx, clock['ampm'], 239 + cw, 457)
    stale = time.monotonic() - S['lastData'] > 3
    if not S['connected'] or stale:
        T(cx, 0)
        font(cx, 400, 12)
        src(cx, 'rgba(255,190,80,.85)')
        text(cx, 'NO CAR DATA' if S['connected'] else 'CONNECTING…', CXm, 482, 'center')
    if S['rpm'] > 6000:
        cx.identity_matrix()
        src(cx, 'rgba(255,40,30,.3)')
        fill_rect(cx, 0, 0, L['pw'], 6 * L['s'])
    b = S['settings'].get('brightness') or 100
    dim = max(0.0, min(.85, 1 - b / 100))
    if dim > 0:
        cx.identity_matrix()
        cx.set_source_rgba(0, 0, 0, dim)
        cx.paint()


# ------------------------------------------------------------------ engine sound (light)
class Engine:
    """7 tones at the V6's firing orders + a pulsed noise band (same recipe as the browser version)."""
    ORD = [1.5, 2.5, 3, 4.5, 6, 7.5, 9]
    DB = [-15, -12.7, -2.6, -14, 0, -15.6, -15.1]

    def __init__(self, sr=44100):
        self.sr = sr
        self.ph = np.zeros(len(self.ORD))
        self.fph = 0.0
        self.base = np.array([10 ** (d / 20) * .35 for d in self.DB])
        self.tri = np.array([i % 2 == 0 for i in range(len(self.ORD))])
        self.half = np.array([o % 1 != 0 for o in self.ORD])
        self.crank = 0.0
        self.g = self.base.copy()
        self.master = 0.0
        self.eng = 0.0
        self.grit = 0.0
        # band-passed noise (around 260 Hz), made once
        n = np.random.default_rng(1).standard_normal(sr * 2)
        F = np.fft.rfft(n)
        fr = np.fft.rfftfreq(len(n), 1 / sr)
        F *= np.exp(-.5 * ((fr - 260) / 140) ** 2)
        nb = np.fft.irfft(F)
        self.noise = (nb / (np.abs(nb).max() + 1e-9)).astype(np.float32)
        self.npos = 0
        self.dev = None
        self.stopped = False

    def start(self):
        try:
            os.environ.setdefault('SDL_AUDIODRIVER', 'alsa')
            os.environ.setdefault('AUDIODEV', os.environ.get('CARPI_AUDIO', 'plughw:CARD=Headphones,DEV=0'))
            import pygame
            pygame.mixer.init(frequency=self.sr, size=-16, channels=1, buffer=1024, allowedchanges=0)
            self.dev = pygame.mixer.Channel(0)
            threading.Thread(target=self.pump, daemon=True).start()
            mark('engine sound on')
        except Exception as e:  # no sound card etc: run silently
            print('sound off:', e, flush=True)
            self.dev = None

    def pump(self):
        """keep one ~46 ms chunk queued behind the one playing"""
        import pygame
        ch = self.dev
        while not self.stopped:
            try:
                if ch.get_queue() is None:
                    y = self.render(2048)
                    snd = pygame.mixer.Sound(buffer=(y * 32767).astype('<i2').tobytes())
                    if ch.get_busy():
                        ch.queue(snd)
                    else:
                        ch.play(snd)
            except Exception:
                pass
            time.sleep(.008)

    def render(self, n):
        sr, dt = self.sr, n / self.sr
        st = S['settings']
        on = bool(st.get('sound', True)) and S['connected'] and S['tgt'].get('rpm', 0) > 300
        r, Ld, sp = S['rpm'], S['load'], S['sport']
        tgt_crank = r / 60

        def ease(cur, tgt, tau):
            return cur + (tgt - cur) * (1 - math.exp(-dt / tau))
        c0 = self.crank
        self.crank = ease(self.crank, tgt_crank, .035)
        crank = np.linspace(c0, self.crank, n, endpoint=False)
        m0, e0, g0 = self.master, self.eng, self.grit
        self.master = ease(self.master, (st.get('volume', 70) / 100) * .9 if on else 0, .08)
        self.eng = ease(self.eng, (.25 + .75 * Ld) * (.5 + .5 * min(1, r / 6500)) * (1 if sp else .6), .06)
        self.grit = ease(self.grit, (.5 if sp else .25) * (.3 + Ld), .08)
        hm = np.where(self.half, (.8 + .8 * Ld) if sp else .45, 1.0)
        self.g = self.g + (self.base * hm - self.g) * (1 - math.exp(-dt / .05))
        if m0 < 1e-4 and self.master < 1e-4:
            return np.zeros(n, np.float32)
        out = np.zeros(n)
        cut = 1400 if sp else 800
        for i, o in enumerate(self.ORD):
            inc = 2 * PI * np.maximum(1, crank * o) / sr
            ph = self.ph[i] + np.cumsum(inc)
            self.ph[i] = ph[-1] % (2 * PI)
            w = np.sin(ph)
            if self.tri[i] and self.crank * o * 3 < cut:   # a little of a triangle's 3rd harmonic
                w = w - np.sin(3 * ph) / 9
            out += self.g[i] * w
        finc = 2 * PI * np.maximum(1, crank * 3) / sr
        fph = self.fph + np.cumsum(finc)
        self.fph = fph[-1] % (2 * PI)
        saw = (fph % (2 * PI)) / PI - 1
        idx = (self.npos + np.arange(n)) % len(self.noise)
        self.npos = int((self.npos + n) % len(self.noise))
        grit = self.noise[idx] * (.5 + .5 * saw)
        eng = np.linspace(e0, self.eng, n)
        gr = np.linspace(g0, self.grit, n)
        ma = np.linspace(m0, self.master, n)
        y = (out + grit * gr) * eng * ma
        return np.clip(y, -1, 1)


# ------------------------------------------------------------------ data feed
class Feed(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__()
        self.ws = None
        self.loop = None

    def run(self):
        asyncio.run(self.main())

    async def main(self):
        import aiohttp
        url = f'http://{SERVER}/ws?role=cluster'
        while True:
            try:
                async with aiohttp.ClientSession() as ses:
                    async with ses.ws_connect(url, heartbeat=10) as ws:
                        self.ws, self.loop = ws, asyncio.get_running_loop()
                        S['connected'] = True
                        for m in list(PENDING):
                            await ws.send_str(json.dumps(m))
                        PENDING.clear()
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    on_data(json.loads(msg.data))
                                except Exception:
                                    pass
            except Exception:
                pass
            S['connected'] = False
            self.ws = None
            await asyncio.sleep(.5)

    def send(self, m):
        ws, loop = self.ws, self.loop
        if ws is not None and loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(ws.send_str(json.dumps(m)), loop)
            except Exception:
                pass
        elif m.get('t') == 'mark' and len(PENDING) < 10:
            PENDING.append(m)


PENDING = []
FEED = Feed()


def mark(m):
    FEED.send({'t': 'mark', 'm': m})


def on_data(m):
    t = m.get('t')
    if t == 'data':
        S['tgt'].update(m)
        S['lastData'] = time.monotonic()
    elif t == 'settings':
        m = dict(m)
        m.pop('t', None)
        b = m.get('build')
        if b:
            if S['build'] and S['build'] != b:
                S['restart'] = True
            S['build'] = b
        if 'speed_limit' in m and m['speed_limit'] != S['settings'].get('speed_limit'):
            S['relayout'] = True
        S['settings'].update(m)


# ------------------------------------------------------------------ main
def main():
    shot = os.environ.get('CARPI_SHOT')        # test mode: render frames to PNG files, no screen
    if shot:
        os.environ['SDL_VIDEODRIVER'] = 'dummy'
    else:
        os.environ.setdefault('SDL_VIDEODRIVER', 'kmsdrm')
    import pygame

    def open_display():
        pygame.display.init()
        if shot:
            size = tuple(int(v) for v in os.environ.get('CARPI_SIZE', '1920x720').split('x'))
            return pygame.display.set_mode(size)
        info = pygame.display.Info()
        scr = pygame.display.set_mode((info.current_w, info.current_h), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
        return scr
    screen = open_display()
    W, H = screen.get_size()
    vt0 = active_vt()
    vt_check = time.monotonic()
    layout(W, H)
    FEED.start()
    mark(f'dash program running ({time.monotonic() - T_START:.1f} s to open the screen)')
    frame = surf(W, H)
    cx = cairo.Context(frame)
    fo = cairo.FontOptions()
    fo.set_antialias(cairo.ANTIALIAS_GRAY)
    fo.set_hint_style(cairo.HINT_STYLE_NONE)
    fo.set_hint_metrics(cairo.HINT_METRICS_OFF)
    cx.set_font_options(fo)
    pyframe = pygame.image.frombuffer(frame.get_data(), (W, H), 'BGRA')
    scn = Scene()
    eng = Engine()
    if not shot:
        threading.Thread(target=eng.start, daemon=True).start()
    clk = pygame.time.Clock()
    last = time.monotonic()
    ticks = frames = 0
    fpsT = last
    lastSig = None
    idle = 0
    first = True
    warm = None
    n_shot = 0
    while True:
        if not shot:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    return
        now = time.monotonic()
        dt = min(.05, now - last) if not shot else 1 / 60
        last = now
        ticks += 1
        t = S['tgt']
        S['rpm'] += (t.get('rpm', 0) - S['rpm']) * (1 - math.exp(-dt / .09))
        S['speed'] += (t.get('speed', 0) - S['speed']) * (1 - math.exp(-dt / .22))
        S['load'] += (t.get('load', 0) / 100 - S['load']) * (1 - math.exp(-dt / .2))
        was = S['sport']
        S['sport'] = bool(t.get('sport', True))
        if S['sport'] and not was:
            S['sweep'] = 1.0
        if S['sweep'] > 0:
            S['sweep'] = max(0.0, S['sweep'] - dt / 1.1)
        hwT = 1 if (t.get('cruise_view') and S['settings'].get('highway') is not False) else 0
        S['hw'] += (hwT - S['hw']) * min(1, dt * 3)
        tickClock()
        if S['relayout']:
            if warm is not None:
                warm.join()
            S['relayout'] = False
            LY.clear()
            lastSig = None
            warm = None
        stale = now - S['lastData'] > 3
        sig = (round(S['rpm'] / 4), round(S['speed'] * 4), t.get('gear'), S['sport'], clock['s'], S['connected'],
               stale, S['settings'].get('brightness'), S['settings'].get('car'))
        if sig != lastSig or S['sweep'] > 0 or S['hw'] > .01 or idle > 30:
            draw(cx, scn, dt)
            frame.flush()
            if shot:
                n_shot += 1
                if n_shot in SHOT_FRAMES.get(shot, ()):
                    frame.write_to_png(f'{shot}-{n_shot}.png')
                if n_shot >= max(SHOT_FRAMES.get(shot, (1,))):
                    return
            else:
                screen.blit(pyframe, (0, 0))
                pygame.display.flip()
            lastSig = sig
            idle = 0
            frames += 1
            if first:
                first = False
                mark(f'first cluster frame drawn ({time.monotonic() - T_START:.1f} s after program start)')
                if not shot:
                    warm = threading.Thread(target=LY.warm, args=(S['sport'],), daemon=True)
                    warm.start()
        else:
            idle += 1
        if now - fpsT > 2:
            FEED.send({'t': 'fps', 'fps': round(ticks / (now - fpsT)), 'drawn': round(frames / (now - fpsT)), 'w': W, 'h': H})
            ticks = frames = 0
            fpsT = now
        if S['restart'] and not shot:
            eng.stopped = True
            time.sleep(.05)
            pygame.quit()
            os.execv(sys.executable, [sys.executable] + sys.argv)
        if shot:
            shot_step(n_shot)
            continue
        clk.tick(60)
        # Ctrl+Alt+F2 (text login): hand the screen back to the console until we're back on our VT
        if vt0 and now - vt_check > .4:
            vt_check = now
            if active_vt() != vt0:
                pygame.display.quit()
                while active_vt() != vt0 and not S['restart']:
                    time.sleep(.3)
                screen = open_display()
                lastSig = None


def active_vt():
    try:
        return open('/sys/class/tty/tty0/active').read().strip()
    except Exception:
        return ''


# test mode helpers: CARPI_SHOT=<name> renders a fixed scenario to PNGs
SHOT_FRAMES = {'sport': (90,), 'comfort': (90,), 'highway': (150,), 'track': (150,)}


def shot_step(n):
    name = os.environ['CARPI_SHOT']
    S['connected'] = True
    S['lastData'] = time.monotonic()
    tg = S['tgt']
    if name == 'sport':
        tg.update(rpm=4600, speed=62, load=70, gear=3, sport=True)
    elif name == 'comfort':
        tg.update(rpm=2100, speed=38, load=30, gear=3, sport=False)
    else:
        tg.update(rpm=2300, speed=68, load=20, gear=4, sport=name != 'track', cruise_view=True)
        S['settings']['car'] = 'track' if name == 'track' else 'gt'


if __name__ == '__main__':
    main()
