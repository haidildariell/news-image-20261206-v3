"""The World in One Day - Sunday 6 December 2026.

Draws a one-page illustrated news summary of Sunday 6 December 2026
and writes it to /output/entry.png. Pure Python standard library.
"""
import base64
import math
import os
import struct
import zlib

import struct, zlib, math

# ---------------- TrueType ----------------

def _u16(b, o): return struct.unpack_from('>H', b, o)[0]
def _i16(b, o): return struct.unpack_from('>h', b, o)[0]
def _u32(b, o): return struct.unpack_from('>I', b, o)[0]

class Font:
    def __init__(self, data):
        self.data = data
        n = _u16(data, 4)
        self.tables = {}
        for i in range(n):
            off = 12 + i * 16
            tag = data[off:off+4].decode('latin1')
            self.tables[tag] = (_u32(data, off+8), _u32(data, off+12))
        ho, _ = self.tables['head']
        self.units = _u16(data, self.tables['head'][0] + 18)
        self.locfmt = _i16(data, ho + 50)
        mo, _ = self.tables['maxp']
        self.nglyphs = _u16(data, mo + 4)
        hao, _ = self.tables['hhea']
        self.nhmetrics = _u16(data, hao + 34)
        self._adv = []
        hmo, _ = self.tables['hmtx']
        for g in range(self.nglyphs):
            if g < self.nhmetrics:
                self._adv.append(_u16(data, hmo + g * 4))
            else:
                self._adv.append(self._adv[-1])
        self._parse_cmap()
        self._cache = {}

    def _parse_cmap(self):
        co, _ = self.tables['cmap']
        n = _u16(self.data, co + 2)
        sub = None
        for i in range(n):
            plat = _u16(self.data, co + 4 + i * 8)
            off = _u32(self.data, co + 8 + i * 8)
            fmt = _u16(self.data, co + off)
            if fmt == 4 and (sub is None or plat == 3):
                sub = co + off
        d = self.data
        self.cmap = sub
        self.seg2 = _u16(d, sub + 6) // 2
        self.endc = sub + 14
        self.startc = self.endc + self.seg2 * 2 + 2
        self.delta = self.startc + self.seg2 * 2
        self.rangeoff = self.delta + self.seg2 * 2

    def glyph_id(self, ch):
        cp = ord(ch)
        if cp > 0xFFFF:
            return 0
        d = self.data
        lo, hi = 0, self.seg2 - 1
        seg = None
        while lo <= hi:
            mid = (lo + hi) // 2
            if _u16(d, self.endc + mid * 2) >= cp:
                seg = mid
                hi = mid - 1
            else:
                lo = mid + 1
        if seg is None:
            return 0
        if _u16(d, self.startc + seg * 2) > cp:
            return 0
        delta = _i16(d, self.delta + seg * 2)
        ro = _u16(d, self.rangeoff + seg * 2)
        if ro == 0:
            return (cp + delta) & 0xFFFF
        addr = self.rangeoff + seg * 2 + ro + (cp - _u16(d, self.startc + seg * 2)) * 2
        gid = _u16(d, addr)
        if gid:
            gid = (gid + delta) & 0xFFFF
        return gid

    def _glyph_offset(self, gid):
        lo, _ = self.tables['loca']
        if self.locfmt == 1:
            a = _u32(self.data, lo + gid * 4)
            b = _u32(self.data, lo + (gid + 1) * 4)
        else:
            a = _u16(self.data, lo + gid * 2) * 2
            b = _u16(self.data, lo + (gid + 1) * 2) * 2
        return a, b

    def outline(self, gid):
        go, _ = self.tables['glyf']
        a, b = self._glyph_offset(gid)
        if a == b:
            return []
        d = self.data
        o = go + a
        ncon = _i16(d, o)
        if ncon < 0:
            return self._composite(o)
        ends = [_u16(d, o + 10 + i * 2) for i in range(ncon)]
        p = o + 10 + ncon * 2
        ilen = _u16(d, p)
        p += 2 + ilen
        total = ends[-1] + 1
        flags = []
        while len(flags) < total:
            f = d[p]; p += 1
            flags.append(f)
            if f & 0x08:
                rep = d[p]; p += 1
                flags.extend([f] * rep)
        xs = []
        x = 0
        for f in flags:
            if f & 0x02:
                v = d[p]; p += 1
                x += v if (f & 0x10) else -v
            elif not (f & 0x10):
                x += _i16(d, p); p += 2
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 0x04:
                v = d[p]; p += 1
                y += v if (f & 0x20) else -v
            elif not (f & 0x20):
                y += _i16(d, p); p += 2
            ys.append(y)
        contours = []
        start = 0
        for e in ends:
            pts = [(xs[i], ys[i], bool(flags[i] & 0x01)) for i in range(start, e + 1)]
            contours.append(pts)
            start = e + 1
        return contours

    def _composite(self, o):
        d = self.data
        p = o + 10
        out = []
        while True:
            flags = _u16(d, p)
            gid = _u16(d, p + 2)
            p += 4
            if flags & 0x0001:
                dx = _i16(d, p); dy = _i16(d, p + 2); p += 4
            else:
                dx = struct.unpack_from('>b', d, p)[0]; dy = struct.unpack_from('>b', d, p + 1)[0]; p += 2
            sx = sy = 1.0
            if flags & 0x0008:
                sx = sy = _i16(d, p) / 16384.0; p += 2
            elif flags & 0x0040:
                sx = _i16(d, p) / 16384.0; sy = _i16(d, p + 2) / 16384.0; p += 4
            elif flags & 0x0080:
                p += 8
            for con in self.outline(gid):
                out.append([(int(x * sx) + dx, int(y * sy) + dy, on) for (x, y, on) in con])
            if not (flags & 0x0020):
                break
        return out

    def render(self, ch, size):
        key = (ch, size)
        if key in self._cache:
            return self._cache[key]
        gid = self.glyph_id(ch)
        adv = self._adv[gid] * size / self.units if gid < len(self._adv) else size * 0.5
        contours = self.outline(gid)
        if not contours:
            res = (None, 0, 0, 0, 0, adv)
            self._cache[key] = res
            return res
        sc = size / self.units
        polys = []
        minx = miny = 10 ** 9
        maxx = maxy = -10 ** 9
        for con in contours:
            pts = []
            n = len(con)
            # build full point ring with implied on-curve points
            ring = []
            for i in range(n):
                x, y, on = con[i]
                ring.append((x, y, on))
                nx, ny, non = con[(i + 1) % n]
                if not on and not non:
                    ring.append(((x + nx) / 2.0, (y + ny) / 2.0, True))
            # start at an on-curve point
            si = 0
            for i, pt in enumerate(ring):
                if pt[2]:
                    si = i
                    break
            ring = ring[si:] + ring[:si]
            cur = (ring[0][0] * sc, -ring[0][1] * sc)
            poly = [cur]
            i = 1
            while i <= len(ring):
                x, y, on = ring[i % len(ring)]
                px, py = x * sc, -y * sc
                if on:
                    poly.append((px, py))
                    cur = (px, py)
                    i += 1
                else:
                    cx, cy = px, py
                    x2, y2, _ = ring[(i + 1) % len(ring)]
                    ex, ey = x2 * sc, -y2 * sc
                    for t in (0.2, 0.4, 0.6, 0.8):
                        mx = (1-t)**2 * cur[0] + 2*(1-t)*t * cx + t*t * ex
                        my = (1-t)**2 * cur[1] + 2*(1-t)*t * cy + t*t * ey
                        poly.append((mx, my))
                    poly.append((ex, ey))
                    cur = (ex, ey)
                    i += 2
            polys.append(poly)
            for (px, py) in poly:
                minx = min(minx, px); maxx = max(maxx, px)
                miny = min(miny, py); maxy = max(maxy, py)
        SS = 3
        x0 = math.floor(minx); y0 = math.floor(miny)
        w = int(math.ceil(maxx)) - x0
        h = int(math.ceil(maxy)) - y0
        if w <= 0 or h <= 0:
            res = (None, 0, 0, 0, 0, adv)
            self._cache[key] = res
            return res
        sw, sh = w * SS, h * SS
        mask = bytearray(sw * sh)
        edges = []
        for poly in polys:
            m = len(poly)
            for i in range(m):
                xa, ya = poly[i]
                xb, yb = poly[(i + 1) % m]
                if ya == yb:
                    continue
                edges.append((xa - x0, ya - y0, xb - x0, yb - y0))
        for sy in range(sh):
            yc = (sy + 0.5) / SS
            xs = []
            for (xa, ya, xb, yb) in edges:
                if (ya <= yc < yb) or (yb <= yc < ya):
                    t = (yc - ya) / (yb - ya)
                    xs.append((xa + t * (xb - xa), 1 if yb > ya else -1))
            xs.sort()
            wind = 0
            row = sy * sw
            for j in range(len(xs) - 1):
                wind += xs[j][1]
                if wind != 0:
                    a = int(math.ceil(xs[j][0] * SS))
                    b = int(math.ceil(xs[j + 1][0] * SS))
                    a = max(a, 0); b = min(b, sw)
                    if b > a:
                        mask[row + a:row + b] = b'\xff' * (b - a)
        out = bytearray(w * h)
        for yy in range(h):
            orow = yy * w
            for xx in range(w):
                s = 0
                for dy in range(SS):
                    base = (yy * SS + dy) * sw + xx * SS
                    s += sum(mask[base:base + SS])
                out[orow + xx] = s // (SS * SS)
        res = (bytes(out), w, h, x0, y0, adv)
        self._cache[key] = res
        return res

# ---------------- Canvas ----------------

class Canvas:
    def __init__(self, w, h, bg):
        self.w = w
        self.h = h
        self.buf = bytearray(bytes(bg) * (w * h))

    def fill_rect(self, x, y, w, h, color):
        x = int(x); y = int(y); w = int(w); h = int(h)
        x1 = max(x, 0); y1 = max(y, 0)
        x2 = min(x + w, self.w); y2 = min(y + h, self.h)
        if x2 <= x1 or y2 <= y1:
            return
        row = bytes(color) * (x2 - x1)
        for yy in range(y1, y2):
            o = (yy * self.w + x1) * 3
            self.buf[o:o + len(row)] = row

    def rect_outline(self, x, y, w, h, color, t=1):
        self.fill_rect(x, y, w, t, color)
        self.fill_rect(x, y + h - t, w, t, color)
        self.fill_rect(x, y, t, h, color)
        self.fill_rect(x + w - t, y, t, h, color)

    def disc(self, cx, cy, r, color):
        cx = int(cx); cy = int(cy); r = int(r)
        cb = bytes(color)
        for yy in range(cy - r, cy + r + 1):
            if yy < 0 or yy >= self.h:
                continue
            dx = int(math.sqrt(max(r * r - (yy - cy) ** 2, 0)))
            x1 = max(cx - dx, 0); x2 = min(cx + dx, self.w - 1)
            if x2 < x1:
                continue
            o = (yy * self.w + x1) * 3
            self.buf[o:o + (x2 - x1 + 1) * 3] = cb * (x2 - x1 + 1)

    def ellipse(self, cx, cy, rx, ry, color):
        cx = int(cx); cy = int(cy)
        cb = bytes(color)
        for yy in range(cy - int(ry), cy + int(ry) + 1):
            if yy < 0 or yy >= self.h:
                continue
            t = (yy - cy) / ry if ry else 0
            if abs(t) > 1:
                continue
            dx = int(rx * math.sqrt(1 - t * t))
            x1 = max(cx - dx, 0); x2 = min(cx + dx, self.w - 1)
            if x2 < x1:
                continue
            o = (yy * self.w + x1) * 3
            self.buf[o:o + (x2 - x1 + 1) * 3] = cb * (x2 - x1 + 1)

    def polygon(self, pts, color):
        ys = [p[1] for p in pts]
        y1 = max(int(min(ys)), 0); y2 = min(int(max(ys)), self.h - 1)
        cb = bytes(color)
        n = len(pts)
        for yy in range(y1, y2 + 1):
            yc = yy + 0.5
            xs = []
            for i in range(n):
                xa, ya = pts[i]
                xb, yb = pts[(i + 1) % n]
                if (ya <= yc < yb) or (yb <= yc < ya):
                    xs.append(xa + (yc - ya) / (yb - ya) * (xb - xa))
            xs.sort()
            for j in range(0, len(xs) - 1, 2):
                a = max(int(math.ceil(xs[j])), 0)
                b = min(int(math.floor(xs[j + 1])), self.w - 1)
                if b < a:
                    continue
                o = (yy * self.w + a) * 3
                self.buf[o:o + (b - a + 1) * 3] = cb * (b - a + 1)

    def line(self, x1, y1, x2, y2, color, t=2):
        steps = int(max(abs(x2 - x1), abs(y2 - y1))) + 1
        r = max(t // 2, 1)
        for i in range(steps + 1):
            x = x1 + (x2 - x1) * i / steps
            y = y1 + (y2 - y1) * i / steps
            if t <= 2:
                self.fill_rect(x - 1, y - 1, t, t, color)
            else:
                self.disc(x, y, r, color)

    def blend(self, mask, w, h, x, y, color):
        cr, cg, cb = color
        cb3 = bytes(color)
        buf = self.buf
        W = self.w
        for yy in range(h):
            ty = y + yy
            if ty < 0 or ty >= self.h:
                continue
            base = yy * w
            orow = ty * W
            xx = 0
            while xx < w:
                a = mask[base + xx]
                if a == 0:
                    xx += 1
                    continue
                tx = x + xx
                if a == 255:
                    # run of full-alpha pixels -> slice copy
                    j = xx + 1
                    while j < w and mask[base + j] == 255:
                        j += 1
                    n = j - xx
                    sx = tx
                    if sx < 0:
                        n += sx
                        sx = 0
                    if sx + n > W:
                        n = W - sx
                    if n > 0:
                        o = (orow + sx) * 3
                        buf[o:o + n * 3] = cb3 * n
                    xx = j
                    continue
                if 0 <= tx < W:
                    o = (orow + tx) * 3
                    ia = 255 - a
                    buf[o] = (cr * a + buf[o] * ia) // 255
                    buf[o + 1] = (cg * a + buf[o + 1] * ia) // 255
                    buf[o + 2] = (cb * a + buf[o + 2] * ia) // 255
                xx += 1

    def png(self):
        raw = bytearray()
        stride = self.w * 3
        for yy in range(self.h):
            raw.append(0)
            raw += self.buf[yy * stride:(yy + 1) * stride]
        comp = zlib.compress(bytes(raw), 9)
        def chunk(tag, data):
            c = struct.pack('>I', len(data)) + tag + data
            c += struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)
            return c
        ihdr = struct.pack('>IIBBBBB', self.w, self.h, 8, 2, 0, 0, 0)
        return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) +
                chunk(b'IDAT', comp) + chunk(b'IEND', b''))

# ---------------- Text ----------------

def text_w(font, s, size, tracking=0):
    total = 0.0
    for ch in s:
        total += font.render(ch, size)[5] + tracking
    return total - (tracking if s else 0)

def draw_text(cv, font, s, x, ybase, size, color, tracking=0):
    cx = x
    for ch in s:
        mask, w, h, xo, yo, adv = font.render(ch, size)
        if mask is not None:
            cv.blend(mask, w, h, int(round(cx)) + xo, int(round(ybase)) + yo, color)
        cx += adv + tracking
    return cx

def wrap(font, s, size, maxw, tracking=0):
    words = s.split()
    lines = []
    cur = ''
    for wd in words:
        t = (cur + ' ' + wd).strip()
        if text_w(font, t, size, tracking) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines

def fit_lines(font, s, size, maxw, maxlines, tracking=0):
    lines = wrap(font, s, size, maxw, tracking)
    if len(lines) <= maxlines:
        return lines
    lines = lines[:maxlines]
    last = lines[-1]
    while last and text_w(font, last + '…', size, tracking) > maxw:
        last = last[:-1]
    lines[-1] = last + '…'
    return lines


FONT_SERIF_B64 = (
    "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"
)

FONT_SANS_B64 = (
    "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"
)

FONT_SANSB_B64 = (
    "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"
)



NAVY = (18, 33, 71)
INK = (26, 26, 26)
PAPER = (250, 247, 238)
RED = (178, 34, 34)
GRAY = (105, 100, 92)
CARDLINE = (208, 198, 178)
GREEN = (28, 108, 58)
AMBER = (178, 108, 8)
WHITE = (255, 255, 255)

CARDS = [
    # num, kicker, headline, detail, why, source, chip, scene
    (1, 'SPORT · ABU DHABI', 'Norris champion by two points',
     "Verstappen won the finale and Piastri was second, but Norris's third place sealed the title 423-421 - McLaren's first drivers' crown since 2008.",
     None,
     'Al Jazeera / BBC', 'CONFIRMED', 'f1'),
    (2, 'ELECTION · THE GAMBIA', 'Barrow leads as the marbles are counted',
     'Partial results from 10 of 53 constituencies put Barrow near 49%, ahead of Darboe and Bensouda - a rare democratic bright spot for West Africa.',
     None,
     'IEC via Alkamba Times', 'REPORTED', 'gambia'),
    (3, 'WAR & PEACE · DOHA', 'Four foreign ministers meet on the region',
     'Saudi Arabia, Egypt, Pakistan and Turkiye sent their top diplomats to Doha as regional tensions rise - four rival capitals fearing a wider war.',
     None,
     'Arab News', 'CONFIRMED', 'doha'),
    (4, 'WAR · UKRAINE', "Missiles 'hit Russian chemical plant'",
     'Ukraine reportedly struck a chemical plant in Redkino, in the Tver region, overnight with missiles and drones.',
     None, 'Kyiv Independent', 'REPORTED', 'plant'),
    (5, 'SPACE · ORBIT', "First weapon 'fired from a satellite'",
     'A US Pacific commander says China has fired a weapon from an orbiting satellite for the first time.',
     None, 'US Pacific Command', 'REPORTED', 'orbit'),
    (6, 'POLITICS · ISRAEL', 'Eisenkot sets a deadline',
     'Form an emergency minority government, he tells Netanyahu, or call elections.',
     None, 'Arab News', 'CONFIRMED', 'israel'),
    (7, 'LAW · INDIA', 'Delimitation bill clears Parliament',
     "The redraw of India's constituencies, tied to the women's quota, now goes to the state assemblies.",
     None, 'Indian Parliament', 'CONFIRMED', 'india'),
    (8, 'PROTESTS · LEBANON', 'Hezbollah backers block Beirut roads',
     'For a fifth day, supporters protested the disarmament plan, choking traffic across the capital.',
     None, 'Arab News', 'CONFIRMED', 'beirut'),
    (9, 'DIPLOMACY · SYRIA', "Al-Sharaa waits on Israel's next government",
     'Damascus wants a security deal and a pullback to the 1974 disengagement lines before signing.',
     None, 'Arab News', 'CONFIRMED', 'syria'),
    (10, 'CONSTITUTION · ETHIOPIA', 'New constitution, new presidency',
     "Ethiopia's first constitutional overhaul since 1995 puts Abiy Ahmed in the presidency.",
     None, 'Ethiopian reports', 'CONFIRMED', 'ethiopia'),
    (11, 'TECH · UNITED STATES', "AI labs' findings trigger encryption alert",
     'Discoveries shared by OpenAI and Anthropic prompted a US encryption warning, disclosed to the NSA.',
     None, 'US reports', 'REPORTED', 'tech'),
    (12, 'TRADE · CANADA-INDIA', "Trade pact 'very close', $70bn target",
     'Ottawa and New Delhi are near a trade deal aiming for $70 billion in trade by 2030.',
     None, 'Canada reports', 'REPORTED', 'trade'),
    (13, 'DISASTER · KENYA', 'Building collapse kills one worker',
     'A building under construction came down in Kaptebswet, Kericho. Five workers were injured.',
     None, 'Kenyan reports', 'CONFIRMED', 'kenya'),
]

NUMBERS = [
    ('2', 'points in the title margin, 423-421'),
    ('49%', "Barrow's share of partial results"),
    ('53', 'Gambian constituencies voting'),
    ('1.14m', 'registered voters in The Gambia'),
    ('1974', 'disengagement lines Syria cites'),
    ('$70bn', 'Canada-India trade target, 2030'),
]

TIMELINE = [
    ('03:00 GMT', 'Gambia count: Barrow near 49%'),
    ('OVERNIGHT', 'Reported strike on the Redkino plant'),
    ('SUNDAY', 'IEC declaration due in Banjul'),
    ('DOHA', 'Four foreign ministers convene'),
    ('ABU DHABI', 'Verstappen wins, Norris champion'),
]

ALSO = [
    ('THIS WEEK', 'Five held after the Fujian tunnel fire (4 Dec)'),
    ('THIS WEEK', 'Europa Clipper flies by Earth (3 Dec)'),
    ('THIS WEEK', 'US F-16 down near Hormuz; pilot safe (4 Dec)'),
    ('THIS WEEK', "Russia's 123-drone wave (5 Dec)"),
    ('THIS WEEK', 'Fort Hood execution carried out (5 Dec)'),
    ('THIS WEEK', 'Reko Diq siege ends (5 Dec)'),
]

PINS = [  # lon, lat, card number
    (54.4, 24.4, 1), (-16.6, 13.2, 2), (51.5, 25.3, 3), (35.9, 56.9, 4),
    (105.0, 35.0, 5), (34.9, 31.8, 6), (77.2, 28.6, 7), (35.5, 33.9, 8),
    (36.3, 33.5, 9), (38.8, 9.0, 10), (-77.0, 38.9, 11), (-75.7, 45.4, 12),
    (35.3, -0.4, 13),
]

LAND = [
    "                                                                ",
    "      o                                                         ",
    "   #######                                                      ",
    "  #########     #            ###  ##########                    ",
    " ###########  #####        #########################            ",
    "  #########  #######      #############################  ##     ",
    "   ########   #####        ########################### #####    ",
    "    ######     ###          ########################  ######    ",
    "     ####                   ######################    ####     ",
    "      ##        ##           ####################               ",
    "                ###           #################               ",
    "                ####           ###############    ##           ",
    "                #####           #############    ####          ",
    "                #####            ##########      ######        ",
    "                ####              ########        ####         ",
    "                ###                ######          ##          ",
    "                ##                  ####                       ",
    "                #                   ###                        ",
    "                                   ##        #                 ",
    "                                   #        ###       ##       ",
    "                                            ###      ####      ",
    "                                            ##        ##       ",
    "                                                                ",
    "                                                                ",
]

_LW = max(len(r) for r in LAND)
LAND = [r.ljust(_LW) for r in LAND]

# ---------------- scenes ----------------

def _sky(cv, x, y, w, h, top, bot):
    steps = 8
    for i in range(steps):
        t = i / steps
        c = tuple(int(top[k] + (bot[k] - top[k]) * t) for k in range(3))
        cv.fill_rect(x, y + h * i // steps, w, h // steps + 1, c)

def sc_f1(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (250, 214, 150), (244, 164, 96))
    cv.disc(x + w * 0.82, y + h * 0.3, h * 0.16, (255, 236, 170))
    cv.fill_rect(x, y + h * 0.62, w, h * 0.38, (196, 142, 84))
    cv.polygon([(x, y + h), (x + w * 0.3, y + h * 0.66), (x + w * 0.72, y + h * 0.66), (x + w, y + h)], (52, 52, 58))
    for i in range(5):
        t = i / 5
        cv.fill_rect(x + w * (0.06 + 0.17 * i), y + h * (0.78 + 0.02 * i), w * 0.08, 3, (240, 240, 240))
    # papaya car
    cx, cy = x + w * 0.30, y + h * 0.60
    cv.polygon([(cx, cy), (cx + w * 0.10, cy - h * 0.10), (cx + w * 0.26, cy - h * 0.10), (cx + w * 0.34, cy), (cx + w * 0.30, cy + h * 0.06), (cx + w * 0.04, cy + h * 0.06)], (240, 128, 20))
    cv.disc(cx + w * 0.07, cy + h * 0.07, h * 0.055, (20, 20, 20)); cv.disc(cx + w * 0.28, cy + h * 0.07, h * 0.055, (20, 20, 20))
    # red car behind
    cx2, cy2 = x + w * 0.62, y + h * 0.55
    cv.polygon([(cx2, cy2), (cx2 + w * 0.08, cy2 - h * 0.08), (cx2 + w * 0.20, cy2 - h * 0.08), (cx2 + w * 0.26, cy2), (cx2 + w * 0.22, cy2 + h * 0.05), (cx2 + w * 0.03, cy2 + h * 0.05)], (200, 30, 30))
    cv.disc(cx2 + w * 0.05, cy2 + h * 0.05, h * 0.045, (20, 20, 20)); cv.disc(cx2 + w * 0.21, cy2 + h * 0.05, h * 0.045, (20, 20, 20))
    # checkered flag
    fx = x + w * 0.90
    cv.line(fx, y + h * 0.08, fx, y + h * 0.52, (40, 40, 40), 3)
    for r in range(3):
        for c in range(4):
            col = (20, 20, 20) if (r + c) % 2 == 0 else (245, 245, 245)
            cv.fill_rect(fx + 2 + c * w * 0.022, y + h * 0.08 + r * h * 0.055, w * 0.022, h * 0.055, col)

def sc_gambia(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (168, 208, 235), (226, 240, 248))
    cv.disc(x + w * 0.12, y + h * 0.24, h * 0.14, (255, 224, 110))
    cv.fill_rect(x, y + h * 0.78, w, h * 0.22, (206, 178, 128))
    # flag pole with Gambia stripes
    px = x + w * 0.78
    cv.line(px, y + h * 0.10, px, y + h * 0.78, (70, 60, 50), 3)
    fw, fh = w * 0.17, h * 0.11
    cv.fill_rect(px + 2, y + h * 0.10, fw, fh, (206, 17, 38))
    cv.fill_rect(px + 2, y + h * 0.10 + fh + 2, fw, fh, (12, 28, 140))
    cv.fill_rect(px + 2, y + h * 0.10 + 2 * fh + 4, fw, fh, (28, 140, 60))
    # ballot jar with marbles
    jx, jy = x + w * 0.38, y + h * 0.44
    cv.ellipse(jx, jy + h * 0.18, w * 0.16, h * 0.30, (225, 238, 245))
    cv.rect_outline(jx - w * 0.16, jy - h * 0.12, w * 0.32, h * 0.60, (120, 150, 170), 2)
    cols = [(206, 17, 38), (12, 28, 140), (28, 140, 60), (250, 200, 40), (240, 240, 240)]
    for i in range(14):
        mx = jx + ((i * 37) % 24 - 12) * w * 0.008
        my = jy + h * (0.18 + (i % 4) * 0.09)
        cv.disc(mx, my, h * 0.052, cols[i % 5])
    cv.fill_rect(jx - w * 0.07, jy - h * 0.20, w * 0.14, h * 0.09, (90, 90, 90))

def sc_doha(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (36, 48, 96), (96, 84, 130))
    cv.disc(x + w * 0.86, y + h * 0.22, h * 0.13, (240, 238, 210))
    cv.disc(x + w * 0.83, y + h * 0.19, h * 0.12, (52, 62, 108))
    towers = [(0.04, 0.34, 0.09), (0.15, 0.52, 0.08), (0.26, 0.42, 0.10), (0.40, 0.62, 0.07), (0.52, 0.38, 0.09), (0.64, 0.55, 0.08)]
    for (tx, th, tw) in towers:
        cv.fill_rect(x + w * tx, y + h * (0.72 - th), w * tw, h * th, (24, 30, 56))
        for r in range(3):
            for c in range(2):
                cv.fill_rect(x + w * (tx + 0.015 + c * 0.03), y + h * (0.72 - th + 0.06 + r * 0.1), 3, 4, (250, 220, 130))
    cv.fill_rect(x, y + h * 0.72, w, h * 0.28, (30, 36, 66))
    # table + four flags
    cv.ellipse(x + w * 0.5, y + h * 0.86, w * 0.30, h * 0.10, (16, 20, 40))
    flagcols = [(20, 120, 60), (200, 30, 30), (30, 90, 160), (170, 20, 40)]
    for i, fc in enumerate(flagcols):
        fx = x + w * (0.36 + i * 0.09)
        cv.line(fx, y + h * 0.86, fx, y + h * 0.64, (200, 200, 200), 2)
        cv.fill_rect(fx + 1, y + h * 0.64, w * 0.05, h * 0.09, fc)

def sc_plant(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (14, 20, 44), (44, 54, 88))
    for i in range(18):
        cv.fill_rect(x + (i * 53) % int(w), y + (i * 29) % int(h * 0.5), 2, 2, (230, 235, 250))
    cv.fill_rect(x, y + h * 0.74, w, h * 0.26, (16, 20, 34))
    # factory
    cv.fill_rect(x + w * 0.06, y + h * 0.50, w * 0.34, h * 0.24, (52, 58, 76))
    cv.fill_rect(x + w * 0.12, y + h * 0.18, w * 0.055, h * 0.32, (52, 58, 76))
    cv.fill_rect(x + w * 0.23, y + h * 0.12, w * 0.055, h * 0.38, (52, 58, 76))
    cv.ellipse(x + w * 0.54, y + h * 0.62, w * 0.11, h * 0.12, (52, 58, 76))
    cv.ellipse(x + w * 0.72, y + h * 0.62, w * 0.11, h * 0.12, (52, 58, 76))
    # missile streak + burst
    cv.line(x + w * 0.55, y + h * 0.10, x + w * 0.30, y + h * 0.34, (255, 214, 120), 3)
    cv.line(x + w * 0.58, y + h * 0.08, x + w * 0.33, y + h * 0.32, (255, 150, 60), 2)
    cv.disc(x + w * 0.27, y + h * 0.38, h * 0.09, (255, 170, 70))
    cv.disc(x + w * 0.27, y + h * 0.38, h * 0.05, (255, 230, 160))

def sc_orbit(cv, x, y, w, h, P):
    cv.fill_rect(x, y, w, h, (8, 12, 30))
    for i in range(26):
        cv.fill_rect(x + (i * 41) % int(w), y + (i * 23) % int(h), 2, 2, (235, 240, 255))
    cv.ellipse(x + w * 0.5, y + h * 1.25, w * 0.62, h * 0.55, (44, 100, 190))
    cv.ellipse(x + w * 0.38, y + h * 1.05, w * 0.16, h * 0.16, (70, 160, 90))
    cv.ellipse(x + w * 0.66, y + h * 1.12, w * 0.12, h * 0.12, (70, 160, 90))
    # satellite
    sx, sy = x + w * 0.44, y + h * 0.34
    cv.fill_rect(sx - w * 0.16, sy - h * 0.05, w * 0.11, h * 0.10, (40, 80, 160))
    cv.fill_rect(sx + w * 0.07, sy - h * 0.05, w * 0.11, h * 0.10, (40, 80, 160))
    cv.fill_rect(sx - w * 0.04, sy - h * 0.08, w * 0.09, h * 0.16, (210, 215, 225))
    # burst
    bx, by = x + w * 0.78, y + h * 0.26
    for a in range(8):
        ang = a * math.pi / 4
        cv.line(bx, by, bx + math.cos(ang) * w * 0.05, by + math.sin(ang) * h * 0.12, (255, 200, 80), 2)
    cv.disc(bx, by, h * 0.05, (255, 230, 150))

def sc_israel(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (170, 205, 235), (232, 242, 250))
    cv.fill_rect(x, y + h * 0.76, w, h * 0.24, (198, 178, 140))
    # dome building
    cv.fill_rect(x + w * 0.24, y + h * 0.50, w * 0.48, h * 0.26, (228, 220, 200))
    cv.ellipse(x + w * 0.48, y + h * 0.50, w * 0.16, h * 0.20, (178, 152, 92))
    cv.line(x + w * 0.48, y + h * 0.30, x + w * 0.48, y + h * 0.20, (120, 100, 60), 2)
    # clock deadline
    cx, cy = x + w * 0.85, y + h * 0.32
    cv.disc(cx, cy, h * 0.20, (250, 250, 250))
    for a in range(12):
        ang = a * math.pi / 6
        cv.fill_rect(cx + math.cos(ang) * h * 0.13 - 1, cy + math.sin(ang) * h * 0.13 - 1, 2, 2, (60, 60, 60))
    cv.line(cx, cy, cx + h * 0.02, cy - h * 0.11, (30, 30, 30), 3)
    cv.line(cx, cy, cx + h * 0.10, cy + h * 0.04, (178, 34, 34), 3)
    # mic
    cv.line(x + w * 0.14, y + h * 0.76, x + w * 0.14, y + h * 0.44, (50, 50, 50), 3)
    cv.ellipse(x + w * 0.14, y + h * 0.40, w * 0.035, h * 0.09, (50, 50, 50))

def sc_india(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (246, 196, 130), (250, 226, 180))
    cv.disc(x + w * 0.1, y + h * 0.24, h * 0.13, (255, 170, 80))
    cv.fill_rect(x, y + h * 0.78, w, h * 0.22, (214, 188, 150))
    # parliament: dome + columns
    cv.fill_rect(x + w * 0.22, y + h * 0.62, w * 0.56, h * 0.16, (236, 226, 205))
    cv.ellipse(x + w * 0.5, y + h * 0.52, w * 0.15, h * 0.17, (206, 178, 138))
    cv.fill_rect(x + w * 0.22, y + h * 0.44, w * 0.56, h * 0.05, (206, 178, 138))
    for i in range(6):
        cv.fill_rect(x + w * (0.25 + i * 0.085), y + h * 0.49, w * 0.028, h * 0.13, (236, 226, 205))
    # flag
    px = x + w * 0.86
    cv.line(px, y + h * 0.12, px, y + h * 0.6, (80, 70, 60), 2)
    cv.fill_rect(px + 1, y + h * 0.12, w * 0.10, h * 0.07, (240, 140, 40))
    cv.fill_rect(px + 1, y + h * 0.19, w * 0.10, h * 0.07, (250, 250, 250))
    cv.fill_rect(px + 1, y + h * 0.26, w * 0.10, h * 0.07, (40, 150, 60))

def sc_beirut(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (186, 196, 205), (224, 228, 230))
    for (bx, bh, bw) in [(0.02, 0.55, 0.12), (0.17, 0.42, 0.10), (0.72, 0.5, 0.12), (0.87, 0.38, 0.10)]:
        cv.fill_rect(x + w * bx, y + h * (0.7 - bh), w * bw, h * bh, (150, 148, 142))
    cv.fill_rect(x, y + h * 0.7, w, h * 0.3, (90, 90, 94))
    # smoke
    for (sx, sy, sr) in [(0.36, 0.30, 0.10), (0.44, 0.22, 0.13), (0.53, 0.28, 0.09)]:
        cv.ellipse(x + w * sx, y + h * sy, w * sr, h * sr * 0.8, (120, 120, 124))
    # blocked cars
    for (cx, col) in [(0.16, (178, 34, 34)), (0.40, (240, 200, 60)), (0.63, (60, 110, 170))]:
        bx = x + w * cx; by = y + h * 0.78
        cv.fill_rect(bx, by, w * 0.17, h * 0.10, col)
        cv.fill_rect(bx + w * 0.03, by - h * 0.07, w * 0.10, h * 0.07, col)
        cv.disc(bx + w * 0.035, by + h * 0.11, h * 0.045, (25, 25, 25))
        cv.disc(bx + w * 0.135, by + h * 0.11, h * 0.045, (25, 25, 25))
    # barrier stripes
    for i in range(6):
        cv.fill_rect(x + w * (0.05 + i * 0.15), y + h * 0.68, w * 0.07, h * 0.035, (240, 160, 30) if i % 2 == 0 else (245, 245, 245))

def sc_syria(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (172, 208, 232), (230, 242, 250))
    cv.fill_rect(x, y + h * 0.8, w, h * 0.2, (206, 182, 132))
    # dotted 1974 line
    for i in range(9):
        cv.fill_rect(x + w * (0.06 + i * 0.105), y + h * 0.66, w * 0.05, 3, (178, 34, 34))
    # two flags
    for (px, cols) in [(0.22, [(206, 17, 38), (250, 250, 250), (20, 20, 20)]), (0.72, [(30, 90, 170), (250, 250, 250), (30, 90, 170)])]:
        fx = x + w * px
        cv.line(fx, y + h * 0.14, fx, y + h * 0.8, (80, 70, 60), 3)
        for j, cc in enumerate(cols):
            cv.fill_rect(fx + 2, y + h * (0.14 + j * 0.09), w * 0.13, h * 0.085, cc)
    # olive branch arc
    for i in range(5):
        t = i / 4
        bx = x + w * (0.42 + 0.16 * t)
        by = y + h * (0.30 - 0.10 * math.sin(t * math.pi))
        cv.ellipse(bx, by, w * 0.028, h * 0.05, (50, 140, 60))

def sc_ethiopia(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (250, 220, 160), (252, 240, 205))
    cv.fill_rect(x, y + h * 0.8, w, h * 0.2, (216, 190, 140))
    # scroll document
    dx, dy = x + w * 0.30, y + h * 0.16
    cv.fill_rect(dx, dy, w * 0.40, h * 0.56, (252, 250, 244))
    cv.rect_outline(dx, dy, w * 0.40, h * 0.56, (160, 140, 100), 2)
    for i in range(4):
        cv.fill_rect(dx + w * 0.05, dy + h * (0.12 + i * 0.10), w * 0.30, 3, (150, 150, 150))
    cv.disc(dx + w * 0.32, dy + h * 0.44, h * 0.06, (178, 34, 34))
    # flag stripes left
    fx = x + w * 0.08
    cv.line(fx, y + h * 0.12, fx, y + h * 0.8, (80, 70, 60), 3)
    cv.fill_rect(fx + 2, y + h * 0.12, w * 0.14, h * 0.10, (40, 150, 60))
    cv.fill_rect(fx + 2, y + h * 0.22, w * 0.14, h * 0.10, (250, 210, 50))
    cv.fill_rect(fx + 2, y + h * 0.32, w * 0.14, h * 0.10, (206, 40, 40))
    # pen
    cv.line(x + w * 0.78, y + h * 0.66, x + w * 0.88, y + h * 0.40, (30, 60, 140), 5)
    cv.polygon([(x + w * 0.78, y + h * 0.66), (x + w * 0.755, y + h * 0.60), (x + w * 0.815, y + h * 0.615)], (240, 200, 80))

def sc_tech(cv, x, y, w, h, P):
    cv.fill_rect(x, y, w, h, (16, 24, 40))
    # server racks
    for i in range(3):
        rx = x + w * (0.06 + i * 0.17)
        cv.fill_rect(rx, y + h * 0.16, w * 0.13, h * 0.68, (34, 46, 66))
        for r in range(5):
            cv.fill_rect(rx + w * 0.015, y + h * (0.22 + r * 0.12), w * 0.10, h * 0.055, (52, 70, 96))
            cv.disc(rx + w * 0.105, y + h * (0.247 + r * 0.12), 2, (80, 230, 140) if r % 2 == 0 else (250, 190, 60))
    # shield + keyhole
    sx, sy = x + w * 0.76, y + h * 0.48
    cv.polygon([(sx - w * 0.09, sy - h * 0.26), (sx + w * 0.09, sy - h * 0.26), (sx + w * 0.09, sy + h * 0.02), (sx, sy + h * 0.30), (sx - w * 0.09, sy + h * 0.02)], (52, 130, 200))
    cv.disc(sx, sy - h * 0.06, h * 0.07, (240, 246, 255))
    cv.polygon([(sx - w * 0.018, sy), (sx + w * 0.018, sy), (sx + w * 0.03, sy + h * 0.14), (sx - w * 0.03, sy + h * 0.14)], (240, 246, 255))

def sc_trade(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (168, 206, 234), (228, 242, 250))
    cv.fill_rect(x, y + h * 0.66, w, h * 0.34, (52, 110, 170))
    for i in range(6):
        cv.line(x + w * (0.04 + i * 0.16), y + h * (0.76 + (i % 2) * 0.08), x + w * (0.12 + i * 0.16), y + h * (0.76 + (i % 2) * 0.08), (150, 200, 235), 2)
    # ship
    sx, sy = x + w * 0.34, y + h * 0.60
    cv.polygon([(sx, sy), (sx + w * 0.34, sy), (sx + w * 0.29, sy + h * 0.10), (sx + w * 0.05, sy + h * 0.10)], (40, 44, 54))
    for i, cc in enumerate([(206, 40, 40), (40, 130, 190), (240, 160, 40)]):
        cv.fill_rect(sx + w * (0.07 + i * 0.075), sy - h * 0.11, w * 0.065, h * 0.10, cc)
    # flags both ends
    for (px, cc) in [(0.08, (206, 40, 40)), (0.86, (240, 140, 40))]:
        fx = x + w * px
        cv.line(fx, y + h * 0.10, fx, y + h * 0.52, (80, 70, 60), 2)
        cv.fill_rect(fx + 1, y + h * 0.10, w * 0.09, h * 0.11, cc)
        cv.fill_rect(fx + 1, y + h * 0.21, w * 0.09, h * 0.05, (250, 250, 250))
    # arrow
    cv.line(x + w * 0.42, y + h * 0.24, x + w * 0.60, y + h * 0.24, (28, 108, 58), 4)
    cv.polygon([(x + w * 0.60, y + h * 0.17), (x + w * 0.68, y + h * 0.24), (x + w * 0.60, y + h * 0.31)], (28, 108, 58))

def sc_kenya(cv, x, y, w, h, P):
    _sky(cv, x, y, w, h, (174, 208, 234), (230, 242, 250))
    cv.fill_rect(x, y + h * 0.8, w, h * 0.2, (200, 172, 128))
    # scaffold building tilted
    bx, by = x + w * 0.16, y + h * 0.16
    bw, bh = w * 0.42, h * 0.62
    for i in range(4):
        cv.line(bx + bw * i / 3, by + (i % 2) * 3, bx + bw * i / 3 - w * 0.03, by + bh, (110, 100, 90), 3)
    for j in range(3):
        cv.line(bx, by + bh * j / 2, bx + bw, by + bh * j / 2 - h * 0.03, (110, 100, 90), 3)
    cv.fill_rect(bx, by, bw, h * 0.05, (150, 140, 128))
    # rubble
    for (rx, rs) in [(0.66, 0.10), (0.76, 0.07), (0.60, 0.06), (0.84, 0.05)]:
        cv.polygon([(x + w * rx, y + h * 0.8), (x + w * (rx + rs), y + h * 0.8), (x + w * (rx + rs * 0.5), y + h * (0.8 - rs * 0.7))], (150, 138, 120))
    # crane
    cx = x + w * 0.88
    cv.line(cx, y + h * 0.8, cx, y + h * 0.10, (230, 160, 30), 4)
    cv.line(cx, y + h * 0.10, x + w * 0.60, y + h * 0.10, (230, 160, 30), 4)
    cv.line(x + w * 0.66, y + h * 0.10, x + w * 0.66, y + h * 0.30, (90, 90, 90), 2)

SCENES = {'f1': sc_f1, 'gambia': sc_gambia, 'doha': sc_doha, 'plant': sc_plant,
          'orbit': sc_orbit, 'israel': sc_israel, 'india': sc_india, 'beirut': sc_beirut,
          'syria': sc_syria, 'ethiopia': sc_ethiopia, 'tech': sc_tech, 'trade': sc_trade,
          'kenya': sc_kenya}

# ---------------- composition ----------------

def _center(cv, font, s, cx, ybase, size, color, tracking=0):
    w = text_w(font, s, size, tracking)
    draw_text(cv, font, s, cx - w / 2, ybase, size, color, tracking)
    return w

def _chip(cv, fonts, x_right, ybase, label, color):
    sansb = fonts['sansb']
    tw = text_w(sansb, label, 9, 0.5)
    w = tw + 12
    cv.fill_rect(x_right - w, ybase - 10, w, 14, color)
    draw_text(cv, sansb, label, x_right - w + 6, ybase, 9, WHITE, 0.5)
    return w

def _card(cv, fonts, card, x, y, w, h, P, large):
    num, kicker, head, detail, why, source, chip, scene = card
    serif, sans, sansb = fonts['serif'], fonts['sans'], fonts['sansb']
    cv.fill_rect(x, y, w, h, (255, 255, 255))
    cv.rect_outline(x, y, w, h, CARDLINE, 1)
    sh = 76 if large else 56
    tmp = Canvas(w - 2, sh, (255, 255, 255))
    SCENES[scene](tmp, 0, 0, w - 2, sh, P)
    for yy in range(sh):
        src = tmp.buf[yy * (w - 2) * 3:(yy + 1) * (w - 2) * 3]
        o = ((y + 1 + yy) * cv.w + x + 1) * 3
        cv.buf[o:o + len(src)] = src
    cv.disc(x + 17, y + sh, 14 if large else 12, P['accent'])
    _center(cv, sansb, str(num), x + 17, y + sh + (5 if large else 4), 13 if large else 11, WHITE)
    kx = x + 36
    draw_text(cv, sansb, kicker, kx, y + sh + (14 if large else 9), 10.5 if large else 8.5, P['accent'], 0.8)
    hy = y + sh + (38 if large else 26)
    hl = fit_lines(serif, head, 21 if large else 15, w - 16, 2 if large else 3)
    for ln in hl:
        draw_text(cv, serif, ln, x + 8, hy, 21 if large else 15, INK)
        hy += 24 if large else 18
    dy = hy + (2 if large else 0)
    dl = fit_lines(sans, detail, 11.5 if large else 10.5, w - 16, 3 if large else 4)
    for ln in dl:
        draw_text(cv, sans, ln, x + 8, dy, 11.5 if large else 10.5, (52, 52, 52))
        dy += 14.5 if large else 13.5
    if why:
        draw_text(cv, sansb, 'WHY IT MATTERS', x + 8, dy + 2, 8.5, P['accent'], 0.8)
        wl = fit_lines(serif, why, 12, w - 16, 1)
        wy = dy + 15
        for ln in wl:
            draw_text(cv, serif, ln, x + 8, wy, 12, P['mast'])
            wy += 15
    draw_text(cv, sans, source.upper(), x + 8, y + h - 6, 8.5, GRAY, 0.5)
    _chip(cv, fonts, x + w - 7, y + h - 6, chip, GREEN if chip == 'CONFIRMED' else AMBER)

def compose(fonts, P):
    serif, sans, sansb = fonts['serif'], fonts['sans'], fonts['sansb']
    cv = Canvas(1024, 1024, P['paper'])
    # masthead
    cv.fill_rect(0, 0, 1024, 118, P['mast'])
    mt = P['mast_text']
    draw_text(cv, sansb, 'THE WORLD IN ONE DAY', 16, 24, 14, P['gold'], 2.5)
    stats = '13 STORIES · 13 COUNTRIES · 4 CONTINENTS + ORBIT'
    sw = text_w(sansb, stats, 11.5, 1.2)
    draw_text(cv, sansb, stats, 1024 - 16 - sw, 24, 11.5, mt, 1.2)
    draw_text(cv, serif, 'Sunday 6 December 2026', 14, 74, 57, mt)
    cv.fill_rect(16, 84, 992, 2, P['gold'])
    sub = "Norris takes the title by two points · Gambia counts its marbles · Four foreign ministers in Doha · A first shot fired in orbit"
    draw_text(cv, sans, sub, 16, 106, 14.5, mt)
    # numbers strip
    ny = 124
    cv.fill_rect(0, ny, 1024, 50, (255, 255, 255))
    cv.rect_outline(0, ny, 1024, 50, CARDLINE, 1)
    cv.fill_rect(0, ny, 148, 50, P['accent'])
    draw_text(cv, sansb, 'THE DAY IN', 12, ny + 20, 13, WHITE, 1.2)
    draw_text(cv, sansb, 'NUMBERS', 12, ny + 38, 13, WHITE, 1.2)
    cx = 160
    for (val, lab) in NUMBERS:
        draw_text(cv, serif, val, cx, ny + 26, 26, P['mast'])
        ll = fit_lines(sans, lab, 8.5, 128, 2)
        ly = ny + 37
        for ln in ll:
            draw_text(cv, sans, ln, cx, ly, 8.5, (70, 70, 70))
            ly += 9.5
        cx += 143
    # timeline strip
    ty = 180
    cv.fill_rect(0, ty, 1024, 62, P['mast'])
    draw_text(cv, sansb, 'THE DAY IN UTC', 16, ty + 18, 11, P['gold'], 1.5)
    cv.line(150, ty + 30, 1000, ty + 30, P['gold'], 2)
    for i, (tm, lab) in enumerate(TIMELINE):
        dx = 190 + i * 168
        cv.disc(dx, ty + 30, 5, P['gold'])
        _center(cv, sansb, tm, dx, ty + 20, 10.5, WHITE, 0.5)
        ll = fit_lines(sans, lab, 9, 150, 2)
        ly = ty + 45
        for ln in ll:
            _center(cv, sans, ln, dx, ly, 9, (225, 230, 240))
            ly += 10.5
    # gold rule between the timeline and the cards
    cv.fill_rect(0, 244, 1024, 3, P['gold'])
    # cards
    rows = [(248, CARDS[0:3], 326, True), (460, CARDS[3:8], 194, False), (672, CARDS[8:13], 194, False)]
    for (ry, group, cw, large) in rows:
        total = len(group) * cw + (len(group) - 1) * 8
        x = (1024 - total) // 2
        for card in group:
            _card(cv, fonts, card, x, ry, cw, 206, P, large)
            x += cw + 8
    # bottom: map + also
    by = 884
    cv.fill_rect(12, by, 330, 92, (255, 255, 255))
    cv.rect_outline(12, by, 330, 92, CARDLINE, 1)
    draw_text(cv, sansb, 'WHERE IT HAPPENED', 22, by + 15, 10.5, P['mast'], 1.0)
    mw, mh = 306, 66
    mx, my = 25, by + 20
    rows_l = len(LAND); cols_l = len(LAND[0])
    for r in range(rows_l):
        for c in range(cols_l):
            if LAND[r][c] == '#':
                cv.fill_rect(mx + c * mw / cols_l, my + r * mh / rows_l, mw / cols_l + 0.6, mh / rows_l + 0.6, (178, 190, 168))
    for (lon, lat, num) in PINS:
        gx = mx + (lon + 180) / 360 * mw
        gy = my + (90 - lat) / 180 * mh
        cv.disc(gx, gy, 6.5, P['accent'])
        _center(cv, sansb, str(num), gx, gy + 3, 8, WHITE)
    ax = 354
    cv.fill_rect(ax, by, 658, 92, (255, 255, 255))
    cv.rect_outline(ax, by, 658, 92, CARDLINE, 1)
    draw_text(cv, sansb, 'ALSO ON THE WIRE — EARLIER THIS WEEK', ax + 10, by + 15, 10.5, P['mast'], 1.0)
    for i, (tag, txt) in enumerate(ALSO):
        col = i % 2; rowi = i // 2
        ix = ax + 10 + col * 328
        iy = by + 34 + rowi * 20
        draw_text(cv, sansb, tag, ix, iy, 8, P['accent'], 0.5)
        tw2 = text_w(sansb, tag, 8, 0.5)
        draw_text(cv, sans, txt, ix + tw2 + 6, iy, 10, (52, 52, 52))
    # date check + legend
    dc = 'DATE CHECK — All 13 lead stories are dated Sunday 6 December 2026. Items marked THIS WEEK happened earlier and are labelled as such.'
    _center(cv, sansb, dc, 512, 998, 11, P['accent'], 0.3)
    lg = 'CHIP KEY — CONFIRMED: established by officials or several reports · REPORTED: single-source or still developing · Every card carries its source'
    _center(cv, sans, lg, 512, 1016, 9.5, GRAY)
    return cv


PALETTE = dict(mast=(18, 33, 71), mast_text=(250, 248, 240),
               gold=(216, 178, 90), accent=(178, 34, 34),
               paper=(250, 247, 238))


def load_fonts():
    return {
        'serif': Font(base64.b64decode(FONT_SERIF_B64)),
        'sans': Font(base64.b64decode(FONT_SANS_B64)),
        'sansb': Font(base64.b64decode(FONT_SANSB_B64)),
    }


def main():
    cv = compose(load_fonts(), PALETTE)
    data = cv.png()
    try:
        os.makedirs('/output', exist_ok=True)
        with open('/output/entry.png', 'wb') as fh:
            fh.write(data)
    except OSError:
        pass
    try:
        with open('entry.png', 'wb') as fh:
            fh.write(data)
    except OSError:
        pass


if __name__ == '__main__':
    main()
