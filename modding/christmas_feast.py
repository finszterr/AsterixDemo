"""Christmas menu for the food feast (the eating contest).

usage:  py christmas_feast.py          (in the modding folder)

Reads data/Eating/bana.sfp and var.asc, writes data/Eating/xmas.sfp and xmas.asc. The exe patch
`food_menu` loads those two when FOOD FEAST: CHRISTMAS is picked in the main menu, and serves only the
dishes in MENU.

Every dish is a row of models, GFX_<DISH>1 (untouched) to GFX_<DISH>n (what is left at the end); the
game shows the next one after each button combination. A new dish takes the place of an original one
with the same number of models, so its eating animation fits:

  place         stages  in the hand      Christmas dish
  WildBoar      11      the dish         big roast turkey (original model)
  CabbageSoup   6       spoon            soup (original model)
  Pudding       7       spoon            stuffed cabbage
  LargeBread    7       GFX_TOOL_BREAD   bejgli (walnut roll)
  SliceOfBread  3       the dish         linzer biscuit
  Fish          3       the dish         fried fish (original model, breaded)
  PieceOfCheese 6       GFX_TOOL_CHEESE  zserbo slices
  Apples        5       the dish         szaloncukor (Christmas fondant candy)
  ChickenLeg    5       the dish         gingerbread man
  Pie           7       GFX_TOOL_PIE     apple pie
  Cake          7       GFX_TOOL_CAKE    kuglof (bundt cake)

Model coordinates: x to the right, +y down, the players sit at +z and the camera looks from -z.
"""
import math
import os
import re
import struct

import numpy as np

import sfp
from trackgen import MeshBuilder

HERE = os.path.dirname(os.path.abspath(__file__))
EATING = os.path.join(HERE, '..', 'data', 'Eating')

# points and combination of every dish on the menu, by its number in the game's dish table (0x4111f0);
# exe_patch.py reads the numbers
MENU = {
    0: ('WildBoar', 400, 'XOX#', 'big roast turkey'),
    12: ('CabbageSoup', 200, 'AO#', 'soup'),
    13: ('Pudding', 200, 'O#A', 'stuffed cabbage'),
    7: ('LargeBread', 200, 'XOX', 'bejgli'),
    6: ('SliceOfBread', 75, 'A#', 'linzer biscuit'),
    11: ('Fish', 100, '#O', 'fried fish'),
    5: ('PieceOfCheese', 150, 'AX#', 'zserbo'),
    14: ('Apples', 50, 'AX', 'szaloncukor'),
    9: ('ChickenLeg', 100, 'XA', 'gingerbread man'),
    17: ('Pie', 150, 'OA', 'apple pie'),
    16: ('Cake', 150, 'AOA', 'kuglof'),
}

# models that lose the tint of their vertex colours
WHITE_LIGHT = ('GFS_GROUND', *(f'GFS_FOODPILE{k}' for k in range(1, 8)), 'GFX_FISH1', 'GFX_FISH2', 'GFX_FISH3')

# ---- textures: 15 tiles of 48 x 48 pixels in the unused part of page 6
T = 48
TILES = ('plate', 'linzer', 'man', 'dough', 'kuglof', 'marble', 'lattice', 'apple', 'layers', 'chocolate',
         'crust', 'spiral', 'leaf', 'sauce', 'foil')


def tile(name):
    """(page, flags, u0, u1, v0, v1)"""
    k = TILES.index(name)
    x, y = 2 + 50 * (k % 5), 102 + 50 * (k // 5)
    return 6, 0, x, x + T - 1, y, y + T - 1


def half(name, right):
    p, f, u0, u1, v0, v1 = tile(name)
    return (p, f, u0 + T // 2 + 1, u1, v0, v1) if right else (p, f, u0, u0 + T // 2 - 2, v0, v1)


def paint(d):
    d = bytearray(d)
    regions = {n: (p, x, y, w, h) for n, p, x, y, w, h in sfp.material_table(bytes(d))[1]}
    rng = np.random.default_rng(24)

    def get(name):
        p, x, y, w, h = regions[name]
        a = np.frombuffer(bytes(d), '<u2', 65536, sfp.PIXEL_OFFSET + p * (sfp.PAGE_SIZE + 12)).reshape(256, 256)
        a = a[y:y+h, x:x+w]
        return np.dstack([(a >> s & 31) * 8.0 for s in (0, 5, 10)]), a != 0

    def put_at(p, x, y, rgb, solid=None):
        h, w = rgb.shape[:2]
        c = np.clip(np.round(rgb / 8), 0, 31).astype('u2')
        v = 0x8000 | c[..., 0] | c[..., 1] << 5 | c[..., 2] << 10
        if solid is not None:
            v = np.where(solid, v, 0)
        for j in range(h):
            o = sfp.PIXEL_OFFSET + p * (sfp.PAGE_SIZE + 12) + 512 * (y + j) + 2 * x
            d[o:o + 2 * w] = v[j].astype('<u2').tobytes()

    def put(name, rgb, solid=None):
        put_at(*regions[name][:3], rgb, solid)

    def noise(h, w, scale):                               # smooth, -0.5 to 0.5
        n = max(2, round(h / scale)) + 1, max(2, round(w / scale)) + 1
        g = rng.random(n)
        yy, xx = np.linspace(0, n[0] - 1.001, h), np.linspace(0, n[1] - 1.001, w)
        y0, x0 = yy.astype(int), xx.astype(int)
        fy, fx = ((3 - 2 * f) * f * f for f in (yy - y0, xx - x0))
        a = lambda i, j: g[np.ix_(y0 + i, x0 + j)]
        fy = fy[:, None]
        return (a(0, 0) * (1 - fx) + a(0, 1) * fx) * (1 - fy) + (a(1, 0) * (1 - fx) + a(1, 1) * fx) * fy - 0.5

    # ---- food tiles, painted 4 times as large and scaled down
    S = 4 * T
    yy, xx = (np.mgrid[0:S, 0:S] + 0.5) / S               # 0..1
    cx, cy = 2 * xx - 1, 2 * yy - 1
    r, ang = np.hypot(cx, cy), np.arctan2(cy, cx)
    grain = lambda k=8.0: rng.normal(0, k, (S, S, 1))
    n1, n2, n3 = (noise(S, S, s) for s in (60, 24, 9))
    col = lambda c, m=0.0: np.array(c, float) + np.asarray(m)[..., None] * np.array([1.0, 0.8, 0.55])
    pick = lambda mask, a, b: np.where(mask[..., None], a, b)
    tiles = {}

    dough = col((214, 150, 78), 50 * n1 + 40 * n3) + grain()
    tiles['dough'] = dough
    # plate: white glaze, red rim with a gold line
    p = col((236, 232, 222), 14 * n1)
    p = pick(r > 0.72, col((186, 24, 32), 20 * n1), p)
    p = pick((r > 0.70) & (r < 0.755) | (r > 0.93), col((226, 178, 66)), p)
    for k in range(12):                                   # stars on the rim
        a = 2 * math.pi * k / 12
        p = pick(np.hypot(cx - 0.84 * math.cos(a), cy - 0.84 * math.sin(a)) < 0.035, col((250, 240, 200)), p)
    tiles['plate'] = p
    # linzer: sugared biscuit with a window of jam
    p = col((226, 172, 104), 30 * n1) + grain(6)
    sugar = np.clip(0.75 + 1.5 * n2 + 0.8 * n3, 0, 1)[..., None]
    p = p * (1 - 0.8 * sugar) + 0.8 * sugar * np.array([252, 246, 236])
    star = r < 0.40 + 0.10 * np.cos(5 * (ang + math.pi / 2))
    p = pick(r < 0.46 + 0.10 * np.cos(5 * (ang + math.pi / 2)), col((176, 112, 56)), p)
    p = pick(star, col((176, 10, 26), 60 * n2), p)
    p = pick(star & (np.hypot(cx + 0.13, cy + 0.16) < 0.09), col((255, 170, 170)), p)
    tiles['linzer'] = p
    # gingerbread man: u across, v from the top of the head to the feet
    p = col((164, 92, 40), 44 * n1 + 30 * n3) + grain(6)
    dot = lambda x, y, s: np.hypot(cx - x, (yy - y) * 2.6) < s
    icing = np.zeros((S, S), bool)
    for y0, x0, x1 in ((0.47, 0.60, 0.92), (0.91, 0.12, 0.72)):          # zigzags on arms and legs
        wave = y0 + 0.020 * np.sign(np.sin(xx * 75)) * 1.0
        icing |= (np.abs(yy - wave) < 0.014) & (np.abs(cx) > x0) & (np.abs(cx) < x1)
    smile = (np.abs(np.hypot(cx, (yy - 0.17) * 2.6) - 0.24) < 0.035) & (yy > 0.215)
    p = pick(icing | smile, col((250, 246, 240)), p)
    for x, y in ((-0.17, 0.15), (0.17, 0.15)):
        p = pick(dot(x, y, 0.085), col((252, 250, 246)), p)
        p = pick(dot(x, y, 0.045), col((30, 18, 14)), p)
    for y, c in ((0.42, (206, 20, 30)), (0.53, (30, 140, 50)), (0.64, (206, 20, 30))):
        p = pick(dot(0, y, 0.085), col(c), p)
    tiles['man'] = p
    # kuglof: outside, u = one flute, v = from the hole down to the rim; icing sugar on top
    p = col((168, 96, 38), 40 * n1 + 40 * n3 + 26 * np.cos(cx * math.pi)) + grain()
    sugar = np.clip((0.52 - yy) * 5 + 2.4 * n2 + 1.5 * n3, 0, 1)[..., None]
    tiles['kuglof'] = p * (1 - sugar) + sugar * np.array([250, 246, 240])
    # and its inside: yellow with a cocoa swirl
    p = col((240, 204, 116), 24 * n3) + grain(10)
    p = pick(np.sin(9 * yy + 5 * cx + 16 * n1) > 0.35, col((104, 58, 28), 30 * n3), p)
    tiles['marble'] = pick((xx > 0.94) | (xx < 0.05) | (yy < 0.05), col((160, 92, 38)), p)
    # apple pie: lattice over the filling, crust around it
    p = col((226, 158, 48), 90 * n2 + 40 * n3) + grain()
    a, b = (cx + cy) * 2.6, (cx - cy) * 2.6
    for t, o in ((a, b), (b, a)):
        band = np.abs(t - np.round(t)) < 0.27
        edge = np.abs(t - np.round(t)) > 0.21
        p = pick(band, col((226, 168, 92), 40 * n1 + 26 * n3 - 46 * edge), p)
    tiles['lattice'] = pick(r > 0.88, col((204, 138, 66), 50 * n2), p)
    # its side: crust, pieces of apple, crust
    p = col((236, 190, 84), 110 * n3 + 50 * n2) + grain()
    p = pick(np.abs(n2) < 0.045, col((170, 96, 34)), p)
    tiles['apple'] = pick((yy < 0.17) | (yy > 0.85) | (xx > 0.93), col((204, 142, 74), 40 * n2), p)
    # zserbo: chocolate, then dough, walnut, dough, apricot jam...
    k = (yy + 0.02 * n1 - 0.14) / 0.86 * 7
    p = pick(k.astype(int) % 2 == 0, col((226, 178, 108), 40 * n3), col((126, 72, 34), 90 * n3))
    p = pick((k - np.floor(k) < 0.28) & (k.astype(int) % 2 == 0), col((236, 130, 24)), p)
    tiles['layers'] = pick(yy < 0.14 + 0.05 * n2, col((58, 28, 16)), p)
    # left: chocolate icing with a gloss; right: bitten szaloncukor (chocolate around jelly)
    p = col((74, 36, 20), 36 * n1) + grain(3)
    p = p + 70 * np.exp(-((yy - 0.3 - 0.1 * n1) / 0.05) ** 2)[..., None]
    q = np.hypot((xx - 0.76) / 0.24, cy)
    p = pick(xx > 0.5, col((64, 30, 18)), p)
    p = pick((xx > 0.5) & (q < 0.74), col((206, 40, 70), 70 * n2 + 50 * n3), p)
    tiles['chocolate'] = p
    # bejgli: shiny, cracked egg glaze
    p = col((158, 82, 26), 70 * n1 + 40 * n3) + grain(5)
    p = pick(np.abs(n2 + 0.4 * n3) < 0.022, col((234, 184, 108)), p)
    tiles['crust'] = p + 40 * np.exp(-((yy - 0.35) / 0.08) ** 2)[..., None]
    p = pick((r * 2.6 - ang / (2 * math.pi)) % 1 < 0.62, col((86, 46, 22), 70 * n3), col((240, 208, 140)))
    p = pick(r > 0.92, col((160, 88, 32)), p)
    tiles['spiral'] = p + grain(6)
    # stuffed cabbage: a cooked leaf with veins, red with paprika
    p = np.array([150, 172, 70]) + np.dstack([60 * n1, 40 * n1, 20 * n1]) + 26 * n3[..., None]
    vein = np.abs(((xx * 5 + np.abs(cy) * 1.6) % 1) - 0.5) < 0.05
    p = pick(vein | (np.abs(cy) < 0.05), np.array([214, 222, 150.0]), p)
    red = np.clip(2.6 * n2 - 0.25, 0, 0.7)[..., None]
    tiles['leaf'] = p * (1 - red) + red * np.array([204, 84, 30])
    # sauerkraut in paprika sauce with sour cream
    p = np.array([206, 92, 30]) + np.dstack([50 * n2, 60 * n2, 20 * n2])
    p = pick(np.abs(np.sin(22 * (xx + 0.5 * n1) + 14 * yy + 30 * n2)) < 0.22, np.array([232, 186, 96.0]), p)
    tiles['sauce'] = pick(np.hypot(cx - 0.15, cy + 0.2) < 0.36 + 0.5 * n2, np.array([250, 246, 236.0]), p) + grain(5)
    # foil: red with gold stripes and creases
    p = np.array([200, 18, 34]) + np.dstack([120 * n3, 60 * n3, 60 * n3])
    p = pick(np.abs((xx * 4) % 1 - 0.5) < 0.12, np.array([240, 196, 80]) + 120 * n3[..., None], p)
    tiles['foil'] = p + 90 * np.exp(-((yy - 0.32) / 0.07) ** 2)[..., None]
    for name in TILES:
        a = np.clip(tiles[name], 0, 255).reshape(T, 4, T, 4, 3).mean((1, 3))
        a = np.pad(a, ((1, 1), (1, 1), (0, 0)), 'edge')   # a border for the texture filter
        _, _, u0, _, v0, _ = tile(name)
        put_at(6, u0 - 1, v0 - 1, np.maximum(a, 8))

    # ---- fried fish: breadcrumbs instead of scales, lemon-yellow fins
    c, a = get('FISHEN')
    lum = c.mean(2)
    h, w = lum.shape
    crumbs = rng.normal(0, 16, (h, w)) + 30 * noise(h, w, 5)
    t = np.clip(lum * 0.28 + 150 + crumbs, 0, 255)
    fried = np.dstack([t * 1.18, t * 0.80, t * 0.34])
    put('FISHEN', np.where((lum < 40)[..., None], c, fried), a)     # the eye stays

    c, a = get('FISHBONE')
    put('FISHBONE', (c.mean(2, keepdims=True) * 0.5 + 100) * np.array([1.0, 0.94, 0.8]), a)

    # ---- crumbs that fly around
    def tint(name, dark, bright):
        c, a = get(name)
        l = (c.max(2) / 255)[..., None]
        put(name, np.array(dark, float) * (1 - l) + np.array(bright, float) * l, a)
    for k in '123':
        tint('SLABB_CAKE' + k, (110, 60, 26), (250, 226, 160))       # kuglof
        tint('SLABB_PIE' + k, (150, 84, 30), (246, 204, 110))        # apple pie
        tint('SLABB_CHEESE' + k, (60, 30, 16), (220, 150, 80))       # zserbo
    tint('SLABB_APPLE1', (60, 30, 16), (214, 60, 84))                # szaloncukor
    tint('SLABB_BREAD1', (84, 46, 22), (236, 200, 132))              # bejgli, linzer
    tint('SLABB_FISH1', (150, 90, 30), (250, 214, 130))

    # ---- the village in winter
    def snow(h, w):
        s = 24 * noise(h, w, 30) + 12 * noise(h, w, 9) + rng.normal(0, 3, (h, w))
        return np.dstack([218 + s, 229 + s, 244 + s * 0.5])
    for name in ('GROUND1', 'GROUND3', 'GROUND10', 'GROUND12', 'GROUND13', 'GROUND14', 'BERG1', 'BERG2GROUND', 'STONE1'):
        c, a = get(name)
        h, w = a.shape
        lum = c.mean(2, keepdims=True)
        grass = np.clip((c[..., 1] - c[..., 0] + 12) / 14, 0, 1) * np.clip((c[..., 1] - c[..., 2] - 24) / 20, 0, 1)
        path = np.clip((c[..., 0] - c[..., 2] - 40) / 30, 0, 1)[..., None]
        trodden = lum * 0.55 + np.array([98, 108, 124.0])
        c = c * (1 - path) + trodden * path
        grass = grass[..., None]
        put(name, snow(h, w) * grass + c * (1 - grass), a)
    for name in ('FOODPILE', 'FOODPILENER', 'FOODPILE_SMALL'):        # the grass around the leftovers
        c, a = get(name)
        grass = (np.clip((c[..., 1] - c[..., 0] + 4) / 12, 0, 1) * (c[..., 1] > c[..., 2] + 20))[..., None]
        put(name, snow(*a.shape) * 0.92 * grass + c * (1 - grass), a)
    for name in ('BUSHES', 'KULISS2'):
        c, a = get(name)
        lum = c.mean(2, keepdims=True)
        k = np.clip((lum - 78) / 50, 0, 1)
        put(name, lum * np.array([0.4, 0.62, 0.5]) * (1 - k) + np.array([208, 222, 240.0]) * k, a)
    c, a = get('PALISADE')
    h, w = a.shape
    cap = 7 + 5 * noise(h, w, 12)[0]
    lights = ((255, 50, 40), (255, 215, 60), (70, 220, 90), (80, 150, 255))
    sag = lambda i: 26 + round(7 * math.sin(i * math.pi / 31.5) ** 2)
    for i in range(w):
        t = int(np.argmax(a[:, i]))
        c[t:t + int(cap[i]), i] = (232, 240, 252)
        c[sag(i), i] = (30, 60, 30)
    for n, i in enumerate(range(4, w - 4, 9)):
        c[sag(i):sag(i) + 4, i - 1:i + 2] = lights[n % 4]
        c[sag(i) + 1, i] = 255
    c[h - 8:h] = (225, 234, 248)
    put('PALISADE', c, a)
    return bytes(d)


def grey(d, nodes):
    """Keep only the brightness of the vertex colours: the ground is tinted green and brown, the fish blue."""
    d = bytearray(d)
    G = sfp.material_table(bytes(d))[2]
    names, table = _names_and_nodes(d, G)
    for node in nodes:
        _grey_mesh(d, G + struct.unpack_from('<I', d, table + 48 * names[node] + 4)[0])
    return bytes(d)


def _grey_mesh(d, h):
    oe = struct.unpack_from('<I', d, h + 12)[0]
    for part in range(d[h]):                              # the ground has two parts with common vertices
        a = struct.unpack_from('<I', d, h + oe + 24 * part + 12)[0]
        count, _, groups = struct.unpack_from('<HHI', d, h + a)
        for g in range(count):
            kind, _, _, n, o = struct.unpack_from('<BBBBI', d, h + groups + 8 * g)
            size, corner = {3: (24, 3), 7: (28, 4), 15: (32, 4)}[kind]
            for i in range(n):
                for j in range(corner):
                    q = h + o + i * size + 8 + 4 * j
                    d[q:q + 3] = bytes((max(d[q:q + 3]),)) * 3


def _names_and_nodes(d, G):
    """({node name: index}, offset of the first node)"""
    o7 = G - 8 + struct.unpack_from('<I', d, G - 8)[0]
    o6 = o7 + struct.unpack_from('<I', d, o7)[0]
    blob = bytes(d[o7 + 8:o6])
    out = {}
    for i in range((struct.unpack_from('<I', d, o6)[0] - 8) // 48):
        n = struct.unpack_from('<I', d, o6 + 8 + 48 * i + 40)[0]
        out[blob[n:blob.index(b'\0', n)].decode('latin1')] = i
    return out, o6 + 8


# ---- models. Points are (x, height, z) here, height counts upwards from the table.
def face(mb, pts, uv, tex, inside):
    """A triangle or quad, visible from the side that is not `inside`; lit from above and from the camera."""
    pts = [(x, -h, z) for x, h, z in pts]
    inside = (inside[0], -inside[1], inside[2])
    a, b, c = pts[0], pts[1], pts[2]
    u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
    n = [u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0]]
    size = math.sqrt(sum(k * k for k in n))
    if size < 1e-6:
        return
    m = [sum(p[k] for p in pts) / len(pts) - inside[k] for k in range(3)]
    if sum(n[k] * m[k] for k in range(3)) < 0:
        pts, uv, n = pts[::-1], uv[::-1], [-k for k in n]
    shade = round(104 + (-20 * n[1] - 14 * n[2] - 8 * n[0]) / size)     # 0x80 = as painted
    ids = [mb.vid(p) for p in pts]
    order = [0, 1, 3, 2] if len(pts) == 4 else [0, 1, 2]
    uv = [(max(0, min(255, round(s))), max(0, min(255, round(t)))) for s, t in uv]
    mb.uvs.append((tex[0], tex[1], [uv[j] for j in (order + [order[-1]])[:4]]))
    mb.prims.append(('quad' if len(pts) == 4 else 'tri', [ids[j] for j in order], [(shade,) * 3] * len(pts),
                     len(mb.uvs) - 1))


def polygon(mb, pts, uv, tex, inside):
    """Convex polygon as quads and triangles."""
    k = 1
    while k + 1 < len(pts):
        sel = [0, k, k + 1, k + 2] if k + 2 < len(pts) else [0, k, k + 1]
        face(mb, [pts[j] for j in sel], [uv[j] for j in sel], tex, inside)
        k += len(sel) - 2


def corners(tex):
    _, _, u0, u1, v0, v1 = tex
    return [(u0, v1), (u1, v1), (u1, v0), (u0, v0)]


def at(tex, s, t):
    """Texture coordinates of a point of the tile, s and t from 0 to 1."""
    _, _, u0, u1, v0, v1 = tex
    return u0 + s * (u1 - u0), v0 + t * (v1 - v0)


def plate(mb, rx=80, rz=88, rim=1.2, height=16, x=2, z=1):
    """Six sides like the original plates, whose polygons sort correctly under the food."""
    tex = tile('plate')
    ring = [(math.sin(math.pi * k / 3), math.cos(math.pi * k / 3)) for k in range(6)]
    p = lambda k, r, h: (x + ring[k % 6][0] * rx * r * 1.13, h, z + ring[k % 6][1] * rz * r)
    uv = lambda k, r: at(tex, 0.5 + ring[k % 6][0] * 0.5 * r, 0.5 - ring[k % 6][1] * 0.5 * r)
    polygon(mb, [p(k, 1, 0) for k in range(6)], [uv(k, 0.8) for k in range(6)], tex, (x, -50, z))
    for k in range(6):
        face(mb, [p(k, 1, 0), p(k + 1, 1, 0), p(k + 1, rim, height), p(k, rim, height)],
             [uv(k, 0.8), uv(k + 1, 0.8), uv(k + 1, 1), uv(k, 1)], tex, (x, -400, z))


def tray(mb):
    tex = tile('plate')
    a = [(-84, 0, -38), (85, 0, -38), (85, 0, 38), (-84, 0, 38)]
    b = [(-100, 15, -54), (101, 15, -54), (101, 15, 54), (-100, 15, 54)]
    inner = [at(tex, s, t) for s, t in ((0.3, 0.7), (0.7, 0.7), (0.7, 0.3), (0.3, 0.3))]
    outer = [at(tex, s, t) for s, t in ((0.14, 0.86), (0.86, 0.86), (0.86, 0.14), (0.14, 0.14))]
    face(mb, a, inner, tex, (0, -50, 0))
    for k in range(4):
        j = (k + 1) % 4
        face(mb, [a[k], a[j], b[j], b[k]], [inner[k], inner[j], outer[j], outer[k]], tex, (0, -400, 0))


def box(mb, x0, x1, h0, h1, z0, z1, side, top):
    c = ((x0 + x1) / 2, (h0 + h1) / 2, (z0 + z1) / 2)
    ring = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
    for (xa, za), (xb, zb) in zip(ring, ring[1:] + ring[:1]):
        face(mb, [(xa, h0, za), (xb, h0, zb), (xb, h1, zb), (xa, h1, za)], corners(side), side, c)
    face(mb, [(x, h1, z) for x, z in ring], corners(top), top, c)


def roll(mb, p, q, rings, ry, rw, side, caps=(None, None), n=8, below=True):
    """Lying roll from p to q; rings: [(place 0..1, radius factor)], ry/rw: half height and width."""
    dx, dz = q[0] - p[0], q[2] - p[2]
    size = math.hypot(dx, dz)
    ox, oz = -dz / size, dx / size                        # to the side
    mid = tuple((a + b) / 2 for a, b in zip(p, q))
    circle = [(math.sin(2 * math.pi * (k + 0.5) / n), math.cos(2 * math.pi * (k + 0.5) / n)) for k in range(n)]

    def pt(k, t, r):
        s, c = circle[k % n]
        return p[0] + dx * t + ox * s * rw * r, p[1] + (q[1] - p[1]) * t + c * ry * r, p[2] + dz * t + oz * s * rw * r
    for (t0, r0), (t1, r1) in zip(rings, rings[1:]):
        for k in range(n):
            if not below and circle[k][1] + circle[(k + 1) % n][1] < -0.9:
                continue                                  # nobody sees the underside
            v = [abs(((k + e) / n * 2 + 1) % 2 - 1) for e in (0, 1)]    # the picture runs down both sides
            face(mb, [pt(k, t0, r0), pt(k, t1, r1), pt(k + 1, t1, r1), pt(k + 1, t0, r0)],
                 [at(side, t0, v[0]), at(side, t1, v[0]), at(side, t1, v[1]), at(side, t0, v[1])], side, mid)
    for (t, r), cap in zip((rings[0], rings[-1]), caps):
        if cap:
            polygon(mb, [pt(k, t, r) for k in range(n)],
                    [at(cap, 0.5 + 0.5 * s, 0.5 - 0.5 * c) for s, c in circle], cap, mid)


def clip(poly, limit):
    """Part of a polygon [(a, b)] with a <= limit."""
    out = []
    for (a0, b0), (a1, b1) in zip(poly, poly[1:] + poly[:1]):
        if a0 <= limit:
            out.append((a0, b0))
        if (a0 <= limit) != (a1 <= limit):
            out.append((limit, b0 + (b1 - b0) * (limit - a0) / (a1 - a0)))
    return out


def contains(poly, a, b):
    s = [(a1 - a0) * (b - b0) - (b1 - b0) * (a - a0) for (a0, b0), (a1, b1) in zip(poly, poly[1:] + poly[:1])]
    return all(k > 0 for k in s) or all(k < 0 for k in s)


def biscuit(mb, pieces, limit, place, picture, top, side, h0, h1):
    """Flat biscuit of convex pieces [(a, b)...] with a picture on top, bitten off at a = limit.
    place(a, b) -> x, z;  picture(a, b) -> s, t on the tile."""
    pieces = [c for c in (clip(p, limit) for p in pieces) if len(c) > 2]
    for poly in pieces:
        ca, cb = (sum(p[k] for p in poly) / len(poly) for k in (0, 1))
        x, z = place(ca, cb)
        c = (x, (h0 + h1) / 2, z)
        for (a0, b0), (a1, b1) in zip(poly, poly[1:] + poly[:1]):
            ma, mb_ = (a0 + a1) / 2, (b0 + b1) / 2
            size = math.hypot(ma - ca, mb_ - cb) or 1
            out = ma + (ma - ca) / size, mb_ + (mb_ - cb) / size
            if any(contains(q, *out) for q in pieces if q is not poly):
                continue                                  # an edge inside the biscuit
            (xa, za), (xb, zb) = place(a0, b0), place(a1, b1)
            face(mb, [(xa, h0, za), (xb, h0, zb), (xb, h1, zb), (xa, h1, za)], corners(side), side, c)
        polygon(mb, [(lambda x, z: (x, h1, z))(*place(a, b)) for a, b in poly],
                [at(top, *picture(a, b)) for a, b in poly], top, c)


def cake(mb, profile, first, last, skin, cut, closed, cx=0.0, steps=2, scale=1.0, flute=0.0, centre=(50, 40),
         picture=None):
    """Wedges `first` to `last` (60 degrees each) of a round cake. profile: [(radius, height)] of its
    outline; picture: texture of the last ring, seen from above; cut: texture of the cut faces."""
    n = 6 * steps
    k0, k1 = first * steps, last * steps
    at_ = lambda k, r, h: (cx + math.cos(ang(k)) * r * scale, h, math.sin(ang(k)) * r * scale)
    ang = lambda k: 2 * math.pi * k / n + (0 if cx == 0 else -math.pi / 6)
    fl = lambda k, r: r * (1 - flute * (k % 2)) if r > centre[0] * 0.8 else r
    rmax, hmax = max(r for r, _ in profile), max(h for _, h in profile)
    rings = len(profile) - 1
    for k in range(k0, k1):
        c = at_(k + 0.5, *centre)
        for i, ((r0, h0), (r1, h1)) in enumerate(zip(profile, profile[1:])):
            p = [at_(k, fl(k, r0), h0), at_(k + 1, fl(k + 1, r0), h0), at_(k + 1, fl(k + 1, r1), h1), at_(k, fl(k, r1), h1)]
            if picture and i == rings - 1:
                uv = [at(picture, 0.5 + 0.5 * r / r0 * math.cos(ang(j)), 0.5 - 0.5 * r / r0 * math.sin(ang(j)))
                      for j, r in ((k, r0), (k + 1, r0), (k + 1, r1), (k, r1))]
                tex = picture
            else:
                v0, v1 = 1 - i / rings, 1 - (i + 1) / rings
                uv, tex = [at(skin, 0, v0), at(skin, 1, v0), at(skin, 1, v1), at(skin, 0, v1)], skin
            if r1 == 0:
                p, uv = p[:3], uv[:3]
            face(mb, p, uv, tex, c)
    if not closed or last - first < 6:
        for k, inner in ((k0, k0 + 0.5), (k1, k1 - 0.5)):
            q = [(fl(k, r), h) for r, h in profile]
            if profile[-1][0] == 0:
                q.append((0, profile[0][1]))
            polygon(mb, [at_(k, r, h) for r, h in q], [at(cut, r / rmax, 1 - h / hmax) for r, h in q], cut,
                    at_(inner, *centre))


KUGLOF = [(78, 2), (90, 26), (74, 66), (46, 84), (24, 74), (16, 2)]
PIE = [(74, 1), (92, 34), (84, 42), (0, 40)]


def kuglof(stage):
    mb = MeshBuilder()
    plate(mb)
    if stage < 7:                                         # the slices go one by one, from the front right
        cake(mb, KUGLOF, stage - 2, 5, tile('kuglof'), tile('marble'), True, flute=0.10)
    return mb


def pie(stage):
    mb = MeshBuilder()
    plate(mb)
    if stage < 7:
        cake(mb, PIE, stage - 2, 5, tile('dough'), tile('apple'), True, centre=(45, 20), picture=tile('lattice'))
    return mb


def zserbo(stage):
    mb = MeshBuilder()
    plate(mb, z=-6)
    bars = [(-60, -4, 2, 34), (4, 60, 2, 34), (-60, -4, -46, -14), (4, 60, -46, -14)][:6 - stage]
    for x0, x1, z0, z1 in bars:
        box(mb, x0, x1, 1, 33, z0, z1, tile('layers'), half('chocolate', False))
    if stage == 1:
        box(mb, -29, 29, 34, 66, -26, 8, tile('layers'), half('chocolate', False))
    return mb


def bejgli(stage):
    mb = MeshBuilder()
    tray(mb)
    size = (112, 112, 112, 82, 54, 26, 0)[stage - 1]
    c, s = math.cos(math.radians(24)), math.sin(math.radians(24))
    if size:
        p = (-80, 26, 24)
        roll(mb, p, (p[0] + size * c, 26, p[2] - size * s), [(0, 0.72), (0.1, 1), (1, 1)] if size > 30 else [(0, 0.72), (1, 1)],
             25, 31, tile('crust'), (tile('crust'), tile('spiral')), below=False)
    for k in range(3 - stage):                            # two slices lie beside it
        x, z, h = 62 + 12 * k, 14 - 34 * k, 4 + 5 * k
        ring = [(math.cos(2 * math.pi * (j + 0.5) / 8), math.sin(2 * math.pi * (j + 0.5) / 8)) for j in range(8)]
        poly = [(x + 28 * a, z + 22 * b) for a, b in ring]
        biscuit(mb, [poly], 1e6, lambda a, b: (a, b), lambda a, b: (0.5 + (a - x) / 60, 0.5 - (b - z) / 48),
                tile('spiral'), tile('crust'), h, h + 11)
    return mb


def linzer(stage):
    mb = MeshBuilder()
    limit = (99, 24, -13)[stage - 1]
    ring = [((52 if j % 2 else 46) * math.cos(math.pi * j / 8), (45 if j % 2 else 40) * math.sin(math.pi * j / 8))
            for j in range(16)]
    pieces = [[(0, 0), ring[j], ring[j + 1], ring[(j + 2) % 16]] for j in range(0, 16, 2)]
    biscuit(mb, pieces, limit, lambda a, b: (a, b), lambda a, b: (0.5 + a / 108, 0.5 - b / 94),
            tile('linzer'), tile('dough'), 1, 15)
    return mb


def gingerbread(stage):
    """Held by the head, eaten from the feet; a = distance from the top of the head."""
    mb = MeshBuilder()
    limit = (999, 96, 74, 58, 44)[stage - 1]
    head = [(24 - 24 * math.cos(math.pi * (j + 0.5) / 4), 24 * math.sin(math.pi * (j + 0.5) / 4)) for j in range(8)]
    pieces = [head, [(42, -17), (42, 17), (88, 21), (88, -21)]]
    for s in (-1, 1):
        pieces.append([(45, s * 14), (44, s * 40), (51, s * 49), (62, s * 46), (66, s * 14)])
        pieces.append([(82, s * 1), (82, s * 21), (118, s * 36), (128, s * 26), (126, s * 9)])
    c, s = 0.68, -0.733                                   # from the back left to the front right
    biscuit(mb, pieces, limit, lambda a, b: (-54 + a * c + b * s * -1, 50 + a * s + b * c),
            lambda a, b: (0.5 + b / 102, a / 130), tile('man'), tile('dough'), 3, 15)
    return mb


def twist(mb, x, z, h, d):
    """End of a candy wrapper: a fan of foil, visible from both sides."""
    tex = tile('foil')
    ring = [(math.sin(math.pi * k / 3), math.cos(math.pi * k / 3)) for k in range(6)]
    for k in range(6):
        (s0, c0), (s1, c1) = ring[k], ring[(k + 1) % 6]
        big = 21 if k % 2 else 15
        p = [(x, h + c0 * 6, z + s0 * 6), (x, h + c1 * 6, z + s1 * 6),
             (x + d * 22, h + c1 * (36 - big), z + s1 * (36 - big)), (x + d * 22, h + c0 * big, z + s0 * big)]
        for inside in ((x + d * 11, h, z), (x + d * 11, h + 99 * (c0 + c1), z + 99 * (s0 + s1))):
            face(mb, p, corners(tex), tex, inside)


def candy(stage):
    """Szaloncukor in shiny paper, lying along x."""
    mb = MeshBuilder()
    foil, choc, bitten = tile('foil'), half('chocolate', False), half('chocolate', True)
    z, h = 28, 21
    end = {1: 46, 2: 46, 3: 28, 4: 10}.get(stage)
    twist(mb, -26, z, h, -1)
    if stage == 1:
        roll(mb, (-26, h, z), (46, h, z), [(0, 0.35), (0.14, 1), (0.86, 1), (1, 0.35)], 21, 24, foil, n=6)
        twist(mb, 46, z, h, 1)
    elif stage < 5:                                       # unwrapped on the right
        roll(mb, (-26, h, z), (4, h, z), [(0, 0.35), (0.33, 1.08), (1, 1.12)], 21, 24, foil, n=6)
        if end > 40:
            roll(mb, (4, h, z), (end, h, z), [(0, 0.98), (0.8, 0.98), (1, 0.7)], 20, 23, choc, (None, choc), n=6)
        else:
            roll(mb, (4, h, z), (end, h, z), [(0, 0.98), (1, 0.96)], 20, 23, choc, (None, bitten), n=6)
    else:                                                 # only the paper is left
        for lift in (-999, 999):
            for s in (-1, 1):
                face(mb, [(-26, h, z), (4, 6, z), (22, 12, z + s * 26), (-8, 24, z + s * 22)], corners(foil), foil,
                     (0, lift, z))
    c, s = math.cos(math.radians(32)), math.sin(math.radians(32))       # turn the bite to the camera
    mb.verts = [tuple(round(k) for k in (10 + (x - 10) * c + (w - z) * s, y, z - (x - 10) * s + (w - z) * c))
                for x, y, w in mb.verts]
    return mb


def stuffed_cabbage(stage):
    mb = MeshBuilder()
    plate(mb, rx=76, rz=80, x=0, z=0)
    if stage == 7:
        return mb
    sauce = tile('sauce')
    size = 1 if stage < 6 else 0.6
    ring = [(math.sin(math.pi * k / 3) * 1.13 * size, math.cos(math.pi * k / 3) * size) for k in range(6)]
    polygon(mb, [(a * 72, 6, b * 76) for a, b in ring], [at(sauce, 0.5 + a * 0.43, 0.5 - b * 0.48) for a, b in ring],
            sauce, (0, -99, 0))
    rolls = [(-34, 28, 24), (32, 28, 30), (-34, 28, -22), (32, 28, -20), (0, 57, 2)]
    for x, h, z in rolls[:6 - stage]:
        t = 0.35 if x < 0 else -0.3
        d = (37 * math.cos(t), 37 * math.sin(t))
        roll(mb, (x - d[0], h - 5, z - d[1]), (x + d[0], h - 5, z + d[1]), [(0, 0.62), (0.14, 1), (0.86, 1), (1, 0.62)],
             17, 18, tile('leaf'), (tile('leaf'), tile('leaf')), n=6, below=False)
    return mb


def tools():
    """What the players hold in their hands: a slice of the dish, in the frame of the original slices."""
    out = {}
    out['GFX_TOOL_CAKE'] = mb = MeshBuilder()
    cake(mb, KUGLOF, 0, 1, tile('kuglof'), tile('marble'), False, cx=-6, scale=0.85, flute=0.10)
    out['GFX_TOOL_PIE'] = mb = MeshBuilder()
    cake(mb, PIE, 0, 1, tile('dough'), tile('apple'), False, cx=-3, scale=0.8, centre=(45, 20), picture=tile('lattice'))
    out['GFX_TOOL_CHEESE'] = mb = MeshBuilder()
    box(mb, 2, 64, 4, 38, -18, 16, tile('layers'), half('chocolate', False))
    out['GFX_TOOL_BREAD'] = mb = MeshBuilder()
    roll(mb, (-11, 24, 0), (11, 24, 0), [(0, 1), (1, 1)], 24, 30, tile('crust'), (tile('spiral'), tile('spiral')))
    return out


def models():
    out = tools()
    for name, count, make in (('CAKE', 7, kuglof), ('PIE', 7, pie), ('CHEESE', 6, zserbo), ('BREAD', 7, bejgli),
                              ('BREADSLICE', 3, linzer), ('CHLEG', 5, gingerbread), ('APPLE', 5, candy),
                              ('PUDDING', 7, stuffed_cabbage)):
        for stage in range(1, count + 1):
            out[f'GFX_{name}{stage}'] = make(stage)
    for name, args in (('HAM', {}), ('APPLE', dict(rx=62, rz=70, height=12, x=1)),
                       ('BOAR', dict(rx=160, rz=117, x=-8, z=-3))):
        out[f'GFX_PLATE_{name}'] = mb = MeshBuilder()
        plate(mb, **args)
    return {n: sfp.encode_mesh(m.verts, m.uvs, m.prims) for n, m in out.items()}


def settings(text):
    """var.asc with the points and combinations of MENU."""
    for name, points, combo, what in MENU.values():
        for key, value in (('Point', points), ('Combo', combo)):
            text, n = re.subn(rf'(?m)^({key}{name}[ \t]+)\S+', lambda m: f'{m[1]}{value}', text)
            if n != 1:
                raise ValueError(f'{key}{name} not found once in var.asc')
    lines = ''.join(f'#   {n:14} {w}\r\n' for n, _, _, w in MENU.values())
    return ('# Christmas menu, made by modding/christmas_feast.py. The dishes keep their original names:\r\n'
            + lines + '\r\n' + text)


def main():
    with open(os.path.join(EATING, 'bana.sfp'), 'rb') as f:
        d = f.read()
    d = sfp.add_scene_meshes(grey(paint(d), WHITE_LIGHT), [], replace=models())
    sfp.check_pages(d)
    with open(os.path.join(EATING, 'xmas.sfp'), 'wb') as f:
        f.write(d)
    with open(os.path.join(EATING, 'var.asc'), encoding='latin1', newline='') as f:
        text = settings(f.read())
    if len(text) >= 0x1ffe:
        raise ValueError('xmas.asc is too long for the game')
    with open(os.path.join(EATING, 'xmas.asc'), 'w', encoding='latin1', newline='') as f:
        f.write(text)
    print(f'xmas.sfp: {len(d)} bytes, xmas.asc: {len(text)} bytes')


if __name__ == '__main__':
    main()
