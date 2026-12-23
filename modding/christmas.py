"""Christmas look for trackgen.py ("theme": "christmas" in the terrain file): snow, firs, snowmen, a
sleigh and the items of the exe patch track_items. paint() draws over texture regions that only the
hidden scenery of the original track uses."""
import math
import random

import numpy as np

import sfp

# cells of the atlas on page 6, 32 x 32 pixels each
CELLS = ('crust', 'spiral', 'gift', 'gold', 'snow', 'orange', 'black', 'red', 'santa', 'fur', 'wood', 'antler',
         'gift2', 'snowman', 'bauble', 'white')
FIR, FIR_LIT = (6, 0, 131, 190, 3, 125), (6, 0, 195, 252, 3, 125)


def cell(name):
    k = CELLS.index(name)
    return (6, 0, 2 + 32 * (k % 4), 29 + 32 * (k % 4), 2 + 32 * (k // 4), 29 + 32 * (k // 4))


def paint(d):
    from PIL import Image, ImageDraw, ImageFont
    d = bytearray(d)
    count, regions, _ = sfp.material_table(bytes(d))
    reg = {n: (p, x, y, w, h) for n, p, x, y, w, h in regions}
    rng = np.random.default_rng(12)

    def get(p, x, y, w, h):
        a = np.frombuffer(d, '<u2', 65536, sfp.PIXEL_OFFSET + p * (sfp.PAGE_SIZE + 12)).reshape(256, 256)[y:y+h, x:x+w]
        return np.dstack([(a >> s & 31) * 8.0 for s in (0, 5, 10)]), a != 0

    def put(p, x, y, rgb, solid=None):
        h, w = rgb.shape[:2]
        c = np.clip(np.round(rgb / 8), 0, 31).astype('u2')
        v = 0x8000 | c[..., 0] | c[..., 1] << 5 | c[..., 2] << 10
        if solid is not None:
            v = np.where(solid, v, 0)
        for j in range(h):
            o = sfp.PIXEL_OFFSET + p * (sfp.PAGE_SIZE + 12) + 512 * (y + j) + 2 * x
            d[o:o + 2 * w] = v[j].astype('<u2').tobytes()

    def noise(h, w, scale):                               # smooth, repeats at the edges
        n = max(2, round(w / scale)), max(2, round(h / scale))
        g = rng.random((n[1], n[0]))
        yy, xx = np.arange(h) * n[1] / h, np.arange(w) * n[0] / w
        y0, x0 = yy.astype(int), xx.astype(int)
        fy, fx = ((3 - 2 * f) * f * f for f in (yy - y0, xx - x0))
        a = lambda i, j: g[np.ix_((y0 + i) % n[1], (x0 + j) % n[0])]
        fy = fy[:, None]
        return (a(0, 0) * (1 - fx) + a(0, 1) * fx) * (1 - fy) + (a(1, 0) * (1 - fx) + a(1, 1) * fx) * fy - 0.5

    def snow(h, w, k=1.0):
        s = 26 * noise(h, w, 30) + 14 * noise(h, w, 9) + rng.normal(0, 3, (h, w))
        glint = rng.random((h, w)) > 0.995
        return np.dstack([218 + s * k, 230 + s * k, 246 + s * k * 0.5]) + glint[..., None] * 40

    p, x, y, w, h = reg['GROUND1']
    put(p, x, y, snow(h, w))
    p, x, y, w, h = reg['BERG1']
    put(p, x, y, snow(h, w, 1.6))
    # road: trodden snow; the green edge becomes fresh snow
    p, x, y, w, h = reg['GEGGAMOJJA']
    c, _ = get(p, x, y, w, h)
    green = np.clip((c[..., 1] - c[..., 0] + 6) / 14, 0, 1)[..., None]
    lum = c.mean(2, keepdims=True)
    road = np.dstack([(lum * 0.9 + 48), (lum * 0.9 + 64), (lum * 0.8 + 92)])
    put(p, x, y, snow(h, w) * green + road * (1 - green))
    # forest: dark firs full of snow
    p, x, y, w, h = reg['KULISS1']
    c, a = get(p, x, y, w, h)
    lum = c.mean(2, keepdims=True)
    k = np.clip((lum - 78) / 50, 0, 1)
    dark = np.dstack([lum[..., 0] * 0.35, lum[..., 0] * 0.62 + 8, lum[..., 0] * 0.5 + 14])
    put(p, x, y, dark * (1 - k) + np.dstack([205 + 0 * lum[..., 0], 220 + 0 * lum[..., 0], 238 + 0 * lum[..., 0]]) * k, a)
    # palisade: a cap of snow and a string of lights
    p, x, y, w, h = reg['PALISADE2']
    c, a = get(p, x, y, w, h)
    cap = 9 + 5 * noise(h, w, 12)[0]
    for i in range(w):
        t = int(np.argmax(a[:, i]))
        c[t:t + int(cap[i]), i] = (232, 240, 252)
        b = 30 + round(5 * math.sin(i * math.pi / 15.5) ** 2)
        c[b, i] = (30, 60, 30)
    for n, i in enumerate(range(5, w - 4, 10)):
        b = 32 + round(5 * math.sin(i * math.pi / 15.5) ** 2)
        c[b:b + 4, i - 1:i + 2] = ((255, 50, 40), (255, 215, 60), (70, 220, 90), (80, 150, 255))[n % 4]
        c[b + 1, i] = 255
    c[h - 8:h] = (225, 234, 248)
    put(p, x, y, c, a)
    # logs: snow on top (the texture goes once around the visible half)
    p, x, y, w, h = reg['TROUBADIX']
    c, _ = get(p, x, y, w, h)
    edge = noise(h, h, 14)
    for j in range(h):
        i0, i1 = int(w * (0.27 + 0.16 * edge[j, 10])), int(w * (0.73 + 0.16 * edge[j, 90]))
        c[j, i0:i1] = (232, 240, 252)
    put(p, x, y, c * 0.95)
    p, x, y, w, h = reg['WATER']
    c, _ = get(p, x, y, w, h)
    put(p, x, y, c * 0.55 + np.array([90, 110, 122]))
    p, x, y, w, h = reg['GEGGAPUSSAR1']                   # hot chocolate instead of mud
    s = noise(h, w, 26) + 0.6 * noise(h, w, 11)
    foam = (np.sin(s * 16) > 0.86)[..., None]
    choc = np.dstack([96 + 40 * s, 54 + 26 * s, 28 + 16 * s])
    put(p, x, y, np.where(foam, np.array([225, 196, 160]), choc))
    p, x, y, w, h = reg['DUST']                           # the wheels throw up snow
    c, a = get(p, x, y, w, h)
    lum = c.max(2, keepdims=True)
    put(p, x, y, np.dstack([lum * 0.95, lum, lum * 1.05]) * 1.15, a)
    # speed strips: candy canes
    yy, xx = np.mgrid[0:60, 0:50]
    v = ((yy / 59 - 0.45 * (1 - np.abs(2 * xx / 49 - 1))) * 3) % 1 < 0.5
    put(9, 50, 196, np.where(v[..., None], np.array([225, 30, 40]), np.array([250, 250, 250])))
    # banner of the start arch
    p, x, y, w, h = reg['START']
    im = Image.new('RGB', (w * 4, h * 4), (190, 20, 30))
    g = ImageDraw.Draw(im)
    for i in range(0, w * 4, 40):
        g.ellipse([i + 6, 4, i + 22, 20], fill=(250, 225, 120))
        g.ellipse([i + 26, h * 4 - 20, i + 42, h * 4 - 4], fill=(250, 225, 120))
    try:
        font = ImageFont.truetype('arialbd.ttf', 84)
    except OSError:
        font = ImageFont.load_default(84)
    g.text((w * 2, h * 2), 'MERRY CHRISTMAS', font=font, anchor='mm', fill=(255, 255, 255))
    banner = np.asarray(im.resize((w, h), Image.LANCZOS)).astype(float)
    put(p, x, y, banner)

    # ---- atlas on page 6 and the fir textures beside it
    yy, xx = np.mgrid[0:32, 0:32]
    r, ang = np.hypot(yy - 15.5, xx - 15.5), np.arctan2(yy - 15.5, xx - 15.5)
    flat = lambda c, n=6: np.array(c, float) + rng.normal(0, n, (32, 32, 1))
    tiles, solid = {}, {}
    crust = noise(32, 32, 8)
    tiles['crust'] = np.dstack([176 + 70 * crust, 104 + 60 * crust, 38 + 34 * crust]) + rng.normal(0, 5, (32, 32, 1))
    swirl = (r / 6.2 - ang / (2 * math.pi)) % 1 < 0.52                      # walnut filling, rolled up
    tiles['spiral'] = np.where(swirl[..., None], flat((92, 52, 26), 14), flat((238, 205, 140)))
    tiles['spiral'][r > 13.8] = (170, 98, 36)
    band = lambda c, rib: np.where(((abs(xx - 15.5) < 3.6) | (abs(yy - 15.5) < 3.6))[..., None], flat(rib, 8), flat(c))
    tiles['gift'], tiles['gift2'] = band((205, 25, 35), (250, 210, 70)), band((25, 130, 60), (245, 245, 245))
    tiles['gold'] = np.dstack([246 + 0 * r, 205 - 2.2 * r, 60 - r]) + rng.normal(0, 7, (32, 32, 1))
    tiles['snow'], tiles['white'] = snow(32, 32), flat((250, 252, 255), 2)
    tiles['orange'], tiles['black'], tiles['red'] = flat((245, 125, 25)), flat((38, 34, 40)), flat((205, 22, 32))
    tiles['fur'], tiles['wood'] = flat((140, 92, 52), 10), flat((150, 40, 30))
    tiles['wood'][(yy < 4) | (yy > 27)] = (245, 205, 80)
    face = flat((238, 185, 150), 3)                                         # Santa: beard, eyes, nose
    face[(yy > 17) & (r < 40)] = (248, 248, 250)
    for ex in (10, 21):
        face[np.hypot(yy - 11, xx - ex) < 2.2] = (30, 30, 40)
    face[np.hypot(yy - 16, xx - 15.5) < 2.8] = (225, 90, 80)
    face[yy < 4] = (250, 250, 250)
    tiles['santa'] = face
    man = snow(32, 32)                                                      # snowman: coal eyes and a grin
    for ey, ex in [(10, 10), (10, 21)] + [(20 + round(4 * math.sin(math.pi * t / 5)), 8 + 3 * t) for t in range(6)]:
        man[np.hypot(yy - ey, xx - ex) < (2.6 if ey == 10 else 1.5)] = (30, 28, 34)
    tiles['snowman'] = man
    horn = np.zeros((32, 32), bool)
    im = Image.new('L', (32, 32))
    g = ImageDraw.Draw(im)
    for s in (-1, 1):
        for line in ((0, 31, 9, 16), (9, 16, 13, 2), (6, 21, 14, 17), (10, 12, 4, 4)):
            g.line([16 + s * line[0], line[1], 16 + s * line[2], line[3]], fill=255, width=2)
    horn |= np.asarray(im) > 0
    tiles['antler'], solid['antler'] = flat((120, 84, 50)), horn
    tiles['bauble'] = np.array([[(225, 40, 50), (250, 205, 60)], [(60, 120, 235), (190, 70, 200)]],
                               float)[(yy // 16), (xx // 16)]
    for k, name in enumerate(CELLS):
        put(6, 32 * (k % 4), 32 * (k // 4), tiles[name], solid.get(name))
    for x0, w, lit in ((128, 64, False), (192, 64, True)):
        n = noise(128, w, 7) + 0.7 * noise(128, w, 4)
        yy, xx = np.mgrid[0:128, 0:w]
        rows = (yy % 26) / 26                                               # layers of branches
        g = np.dstack([22 + 26 * n + 22 * rows, 74 + 60 * n + 44 * rows, 40 + 30 * n + 18 * rows])
        s = (n + 0.9 * (1 - rows) > 0.62)[..., None]
        g = np.where(s, np.array([228, 238, 250]) + 30 * n[..., None], g)
        if lit:
            colours = ((255, 60, 50), (255, 220, 80), (90, 170, 255), (255, 120, 230))
            for k in range(34):
                cy, cx = 4 + k * 3.6, 4 + (k * 23.7) % (w - 8)
                q = np.hypot(yy - cy, xx - cx)
                g[q < 3.4] = colours[k % 4]
                g[q < 1.3] = 255
        put(6, x0, 0, g)
    return bytes(d)


# ---- models: `mb` is trackgen's MeshBuilder; faces are drawn from outside only
def face(mb, pts, uv, tex, shade, centre):
    a, b, c = pts[:3]
    u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
    n = (u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0])
    m = [sum(p[k] for p in pts) / len(pts) - centre[k] for k in range(3)]
    if sum(n[k] * m[k] for k in range(3)) < 0:
        pts, uv = pts[::-1], uv[::-1]
    ids = [mb.vid(p) for p in pts]
    shade = (shade,) * 3 if isinstance(shade, (int, float)) else shade
    shade = tuple(max(0, min(255, round(s))) for s in shade)
    order = [0, 1, 3, 2] if len(pts) == 4 else [0, 1, 2]
    mb.uvs.append((tex[0], tex[1], [uv[j] for j in (order + [order[-1]])[:4]]))
    mb.prims.append(('quad' if len(pts) == 4 else 'tri', [ids[j] for j in order], [shade] * len(pts), len(mb.uvs) - 1))


def light(a):
    return 112 + 26 * math.cos(a - 0.8)


def lathe(mb, x, y, z, rings, m, tex, turn=0.0, front=None, wrap=False):
    """Rings [(height, radius)] from below to above around a vertical axis; front: texture of one side."""
    for k in range(m):
        a, b = (2 * math.pi * (k + e) / m + turn for e in (0, 1))
        for i, ((h0, r0), (h1, r1)) in enumerate(zip(rings, rings[1:])):
            p = [(x + math.sin(t) * r, y - h, z + math.cos(t) * r) for t, r, h in
                 ((a, r0, h0), (b, r0, h0), (b, r1, h1), (a, r1, h1))]
            _, _, u0, u1, v0, v1 = t = front if front and k == 0 and i in (1, 2) else tex
            if t is front:                                # the picture covers rings 1 and 2
                v0, v1 = (v0 + v1) // 2 if i == 1 else v0, v1 if i == 1 else (v0 + v1) // 2
            elif wrap:
                n = len(rings) - 1
                v0, v1 = round(v1 - (v1 - v0) * (i + 1) / n), round(v1 - (v1 - v0) * i / n)
            uv = [(u0, v1), (u1, v1), (u1, v0), (u0, v0)]
            keep = [j for j in range(4) if not (r0 < 1 and j == 1 or r1 < 1 and j == 2)]
            face(mb, [p[j] for j in keep], [uv[j] for j in keep], t, light((a + b) / 2) + 8 * (r1 < r0),
                 (x, y - (h0 + h1) / 2, z))


def ball(mb, x, y, z, r, tex, m=6, turn=0.0, front=None):
    lathe(mb, x, y, z, [(r * math.sin(t), r * math.cos(t) if abs(t) < 1.5 else 0)
                        for t in (-math.pi / 2, -0.75, 0, 0.75, math.pi / 2)], m, tex, turn, front)


def box(mb, x0, x1, y0, y1, z0, z1, tex, sides=None):
    c = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
    _, _, u0, u1, v0, v1 = tex
    uv = [(u0, v1), (u1, v1), (u1, v0), (u0, v0)]
    for pts, s in (([(x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0)], 100),
                   ([(x0, y1, z1), (x1, y1, z1), (x1, y0, z1), (x0, y0, z1)], 124),
                   ([(x0, y1, z0), (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)], 92),
                   ([(x1, y1, z0), (x1, y1, z1), (x1, y0, z1), (x1, y0, z0)], 116),
                   ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], 134),
                   ([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], 80)):
        face(mb, pts, uv, tex, s, c)


def fir(mb, x, y, z, h, turn=0.0, lit=False, tiers=3, m=5):
    tex = FIR_LIT if lit else FIR
    for k in range(tiers):                                # cones, each one inside the one below
        lo, hi = h * (0.08 + 0.80 * k / tiers), h * min(1, 0.08 + 0.80 * k / tiers + 1.35 / (tiers + 0.35))
        lathe(mb, x, y, z, [(lo, h * 0.30 * (1 - 0.72 * k / tiers)), (hi, 0)], m, tex, turn + k)


def star(mb, x, y, z, r, turn=0.0):
    """Five points, thick in the middle; faces +z when turn = 0."""
    c, s = math.cos(turn), math.sin(turn)
    at = lambda a, rr, t: (x + math.sin(a) * rr * c + t * s, y - math.cos(a) * rr, z - math.sin(a) * rr * s + t * c)
    _, _, u0, u1, v0, v1 = tex = cell('gold')
    for side in (1, -1):
        for k in range(10):
            a, b = (math.pi * (k + e) / 5 for e in (0, 1))
            ra, rb = (r, r * 0.42) if k % 2 == 0 else (r * 0.42, r)
            face(mb, [(at(0, 0, side * r * 0.28)), at(a, ra, 0), at(b, rb, 0)], [((u0+u1)//2, v0), (u0, v1), (u1, v1)],
                 tex, 138 if k % 2 else 104, (x, y, z))


def bejgli(mb, r=230, half=430):
    """A roll across the road with its filling at the ends."""
    n = 8
    _, _, u0, u1, v0, v1 = tex = cell('crust')
    ring = [(math.sin(2*math.pi*k/n), math.cos(2*math.pi*k/n)) for k in range(n)]
    for k in range(n):
        (y0, z0), (y1, z1) = ring[k], ring[(k + 1) % n]
        face(mb, [(-half, y0*r, z0*r), (half, y0*r, z0*r), (half, y1*r, z1*r), (-half, y1*r, z1*r)],
             [(u0, v0), (u1, v0), (u1, v1), (u0, v1)], tex, 116 - 22 * (y0 + y1) / 2, (0, 0, 0))
    _, _, u0, u1, v0, v1 = tex = cell('spiral')
    uv = [(round((u0+u1)/2 + zz*(u1-u0)/2), round((v0+v1)/2 + yy*(v1-v0)/2)) for yy, zz in ring]
    for x in (-half, half):
        p = [(x, yy*r, zz*r) for yy, zz in ring]
        for q in ((0, 1, 2, 3), (0, 3, 4, 7), (4, 5, 6, 7)):
            face(mb, [p[j] for j in q], [uv[j] for j in q], tex, 128, (0, 0, 0))


def gift(mb, s=260, kind='gift', up=0):
    box(mb, -s, s, -s - up, s - up, -s, s, cell(kind))
    _, _, u0, u1, v0, v1 = tex = cell('gold')
    for sx in (-1, 1):                                    # bow
        p = [(0, -s - up, 0), (sx*s*0.75, -s*1.55 - up, s*0.25), (sx*s*0.75, -s*1.3 - up, -s*0.25)]
        for q in (p, p[::-1]):
            face(mb, q, [(u0, v1), (u0, v0), (u1, v0)], tex, 130, (q[0][0] - (q is p), 0, 0) if False else
                 (0, -s*3 if q is p else s, 0))


def snowman(mb, x, y, z, h, turn):
    """Looks towards the direction `turn` (0 = +z)."""
    t0 = turn - math.pi / 6                               # the first of 6 sides looks forward
    snow_, k = cell('snow'), h / 100
    ball(mb, x, y - 20*k, z, 25*k, snow_, turn=t0)
    ball(mb, x, y - 54*k, z, 18*k, snow_, turn=t0)
    ball(mb, x, y - 80*k, z, 13*k, snow_, turn=t0, front=cell('snowman'))
    dx, dz = math.sin(turn), math.cos(turn)
    _, _, u0, u1, v0, v1 = tex = cell('orange')           # carrot
    base = [(x + dx*11*k + ox*dz*3*k, y - (80 + oy*3)*k, z + dz*11*k - ox*dx*3*k) for ox, oy in ((-1, -1), (1, -1), (0, 1.4))]
    tip = (x + dx*28*k, y - 79*k, z + dz*28*k)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        face(mb, [base[a], base[b], tip], [(u0, v0), (u1, v0), (u0, v1)], tex, 120, (x + dx*12*k, y - 80*k, z + dz*12*k))
    lathe(mb, x, y, z, [(90*k, 14*k), (91.5*k, 14*k), (91.6*k, 9*k), (106*k, 9*k), (106.1*k, 0)], 6, cell('black'), t0)
    for sx in (-1, 1):                                    # arms: twigs
        p, q = (x + sx*dz*16*k, y - 58*k, z - sx*dx*16*k), (x + sx*dz*36*k, y - 74*k, z - sx*dx*36*k)
        for lift in (-9e5, 9e5):
            face(mb, [p, (p[0], p[1] - 3*k, p[2]), (q[0], q[1] - 2*k, q[2]), q], [(u0, v0)] * 4, cell('fur'), 60,
                 (x + dx*lift, y, z + dz*lift))


def big_tree(mb, x, y, z, h):
    lathe(mb, x, y, z, [(-100, h*0.04), (h*0.12, h*0.04)], 5, cell('fur'))
    fir(mb, x, y, z, h * 0.95, lit=True, tiers=5, m=8)
    star(mb, x, y - h * 0.99, z, h * 0.07)
    for k in range(22):                                   # glass balls on the branch tips
        t = (k * 0.61803) % 1
        f = 0.12 + 0.72 * (k / 22)
        tier = int(f * 5 / 0.8 - 0.5)
        lo = 0.95 * h * (0.08 + 0.80 * max(0, tier) / 5)
        r = 0.95 * h * 0.30 * (1 - 0.72 * max(0, tier) / 5)
        _, _, u0, u1, v0, v1 = cell('bauble')
        q = k % 4
        tex = (6, 0, u0 + 1 + 16*(q % 2), u0 + 11 + 16*(q % 2), v0 + 1 + 16*(q // 2), v0 + 11 + 16*(q // 2))
        s = h * 0.018
        c = (x + math.sin(2*math.pi*t) * r, y - lo + s, z + math.cos(2*math.pi*t) * r)
        lathe(mb, *c, [(-s, 0), (0, s), (s, 0)], 4, tex)


def heap(mb, x, y, z, rnd):
    """Presents under the big tree."""
    for k in range(7):
        a, s = k * 0.9, rnd.uniform(170, 330)
        bx, bz = x + math.sin(a) * 1500, z + math.cos(a) * 1500
        box(mb, bx - s, bx + s, y - 2*s, y + 60, bz - s, bz + s, cell('gift' if k % 2 else 'gift2'))


def sleigh(mb):
    """Santa behind two reindeer, flying towards +z; the origin is the sleigh."""
    wood, fur = cell('wood'), cell('fur')
    box(mb, -330, 330, -120, 160, -620, 420, wood)
    box(mb, -330, 330, -520, -120, -620, -480, wood)
    for s in (-1, 1):
        box(mb, s*300 - 30, s*300 + 30, 230, 280, -760, 700, cell('gold'))
        box(mb, s*300 - 20, s*300 + 20, 150, 235, -300, -240, cell('gold'))
        box(mb, s*300 - 20, s*300 + 20, 150, 235, 200, 260, cell('gold'))
    lathe(mb, 0, -120, -120, [(-40, 250), (150, 270), (430, 130)], 6, cell('red'), -math.pi / 6)
    ball(mb, 0, -650, -110, 150, cell('santa'), turn=-math.pi / 6)
    lathe(mb, 0, -720, -120, [(0, 170), (60, 165), (330, 0)], 6, cell('red'))
    ball(mb, 0, -1060, -120, 55, cell('white'), m=4)
    ball(mb, -40, -330, -420, 260, cell('fur'), m=5)      # the sack
    for z0 in (1250, 2350):
        lathe(mb, 0, -140 + 0, z0, [(-190, 120), (-60, 190), (120, 190), (210, 100)], 6, fur)
        box(mb, -130, 130, -330, 20, z0 - 420, z0 + 300, fur)
        box(mb, -75, 75, -640, -250, z0 + 230, z0 + 390, fur)
        box(mb, -95, 95, -780, -580, z0 + 220, z0 + 600, fur)
        for lx in (-100, 100):
            for lz, k in ((z0 - 370, -140), (z0 + 230, 160)):
                box(mb, lx - 32, lx + 32, 10, 330, min(lz, lz + k * .4), max(lz, lz + k * .4) + 40, fur)
        _, _, u0, u1, v0, v1 = tex = cell('antler')
        p = [(-330, -770, z0 + 300), (330, -770, z0 + 300), (330, -1330, z0 + 220), (-330, -1330, z0 + 220)]
        for out in (-1e5, 1e5):
            face(mb, p, [(u0, v1), (u1, v1), (u1, v0), (u0, v0)], tex, 128, (0, 0, out))
        if z0 > 2000:
            ball(mb, 0, -690, z0 + 630, 70, cell('red'), m=4)
    _, _, u0, u1, v0, v1 = tex = cell('black')            # reins
    for s in (-1, 1):
        for a, b in (((s*200, -330, 100), (s*140, -250, 1500)), ((s*140, -250, 1500), (s*110, -600, 2700))):
            for out in (-1e5, 1e5):
                face(mb, [a, (a[0], a[1] + 28, a[2]), (b[0], b[1] + 28, b[2]), b], [(u0, v0)] * 4, tex, 128, (out, 0, 0))


def snow_tile(mb, rnd, columns=34, size=8192, period=1024, layers=3):
    """Flakes that look the same after falling `period` units."""
    _, _, u0, u1, v0, v1 = tex = cell('white')
    for _ in range(columns):
        x, z, y, a, s = rnd.uniform(0, size), rnd.uniform(0, size), rnd.uniform(-period - 60, -period), rnd.uniform(0, 7), rnd.uniform(16, 27)
        y -= rnd.uniform(0, period)
        c, d = math.cos(a) * s, math.sin(a) * s
        for k in range(layers):
            yy = y - k * period
            face(mb, [(x - c, yy, z - d), (x, yy + s, z), (x + c, yy, z + d), (x, yy - s, z)],
                 [(u0, v0), (u1, v0), (u1, v1), (u0, v1)], tex, 136, (x - d * 9, yy, z + c * 9))
