"""Build a complete new catapult race track from a centre line.

usage:
  py trackgen.py sample <out.obj>
        Writes an example CENTERLINE (a closed loop) to start from / edit in Blender.

  py trackgen.py folded <out.obj>
        Writes the centre line of a compact track: a double lane bent into a C, so the oncoming
        lane always runs next to yours (used for Brook Hollow).

  py trackgen.py serpentine <out.obj>
        Writes the centre line of four parallel lanes joined by hairpins (used for Timber Twist).

  py trackgen.py build <centerline.obj> <out_dir> [--road 3000] [--margin 700]
                       [--step 1500] [--gate-spacing 2500] [--reverse] [--keep-scenery]
                       [--pit-length 9000] [--pit-width 4200] [--pit-at 0.55] [--no-pit]
                       [--pit-exit 5500] [--exit-line 0]
                       [--terrain terrain.json]
        Writes <out_dir>/bana.sfp, gate.dat, data.cp and map.png. Copy the first three
        into data/Catapu (or put it in ../tracks/<name> and use ../track_selector.pyw) to play the track.

The CENTERLINE object (OBJ units, 1 unit = 100 game units, Y up; the same space as
sfp2obj.py's track.obj) is a closed loop drawn as connected edges. Its first vertex is
the start/finish line; the race runs towards the neighbour that comes first in the file.

What gets built (the original scenery is hidden under the ground unless --keep-scenery):
  - collision floor: road (surface 11) with a grass strip (surface 12) on both sides
  - collision walls (surface 20) at the outer edge of the grass strips
  - a pit lane (repair lane) on the outer side of the loop: a second lane behind a fence,
    with its own branch of gates like the original repair lanes, and the repair sign
  - visible road, wooden fences along the walls and a large grass field
  - gates every --gate-spacing units and the start grid at the first vertex
  - with --terrain: hills, water, standing stones, ice, speed strips, mud, jump ramps, logs instead
    of fences between lanes, more pit lanes (see class Terrain)
Hills need the `hills` patch of exe_patch.py: the unpatched game keeps the cars at y = 0. Ice, speed
strips and jumps need `track_surfaces`.
"""
import argparse
import collections
import json
import math
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sfp      # noqa: E402
import gates    # noqa: E402
import christmas    # noqa: E402

# texture choices: (page, flags, u0, u1, v0, v1), inside the regions of the material table
ROAD_TEX = (7, 0, 2, 125, 2, 125)       # GEGGAMOJJA: sand road with grass edges, repeats along v
GRASS_TEX = (4, 0, 131, 252, 131, 252)  # GROUND1: plain grass
FENCE_TEX = (8, 0, 2, 188, 130, 190)    # PALISADE2: palisade
WATER_TEX = (5, 0, 196, 253, 130, 187)  # WATER: river (half of the region, it repeats)
STONE_TEX = (3, 0, 6, 120, 14, 112)     # BERG1: rock
FOREST_TEX = (8, 0, 2, 253, 2, 125)     # KULISS1: forest backdrop
BARK_TEX = (5, 0, 2, 62, 2, 250)        # TROUBADIX: the bark of the original's logs
PLANK_TEX = (4, 0, 106, 214, 2, 125)    # BRO2: bridge planks
MUD_TEX = (6, 0, 131, 252, 131, 252)    # GEGGAPUSSAR1: grey mud
ICE_TEX = (9, 0, 2, 47, 198, 253)       # drawn by paint_textures into an empty part of the page
STRIP_TEX = (9, 0, 52, 97, 198, 253)
ROAD_Y, GRASS_Y = 0, 0                  # visible heights (+y is down); at the floor, like the
                                        # original: the oil and the shadows lie at that height
FENCE_H = 450
WALL_TOP, WALL_BOTTOM = -100, 1600      # collision walls reach below the ground; cars are tested at
                                        # y = 0, shots at their own height, so a low top lets shots
                                        # pass until they land (original tops: -70..-1579)
ENTRY_CLEAR = 1200                      # room kept beside the pit entry walls (a car's radius is 800)
FORD = 14                               # shallow water: slows the wheels like grass, splashes;
                                        # 16 (deep water) swallows shots but does not slow cars
MUD, ICE, STRIP, JUMP = 15, 17, 18, 19  # 15: original mud; the others need the patch track_surfaces
PATCHES = {'mud': (MUD, MUD_TEX), 'ice': (ICE, ICE_TEX), 'boost': (STRIP, STRIP_TEX),
           'ramp': (11, PLANK_TEX), 'jump': (JUMP, PLANK_TEX)}
LOG_R = 220                             # radius of the logs (original: 160)
CELL = 8000                             # grass: cells of CELL, split into NEAR_TILE tiles near the
NEAR_TILE, FAR_TILE = 2000, 4000        # track and FAR_TILE tiles further away (the original ground
NEAR_DIST = 12000                       # polygons are ~1700 units; big ones flicker)
GRASS_BORDER = 30000                    # grass field reaches this far beyond the track
SHADE = (120, 120, 120)
PIT_ROUTES = (186, 121)                 # route ids of the branch gates (as the original repair lanes)
RAMP = 5500                             # length of the pit lane entry / exit widening
LANE_LINE = 650                         # the computer players aim this far from the lane's middle,
                                        # towards the divider, at the first gate in the lane
DIVIDER = 600                           # thickness of the fence island between road and pit lane
                                        # (the original islands are 500-900; walls back to back let
                                        # the catapult through)


def sample(path):
    """A winding loop of about 105000 game units."""
    pts = []
    n = 72
    for k in range(n):
        t = 2 * math.pi * k / n
        r = 13000 + 3000 * math.sin(3 * t) + 1200 * math.cos(5 * t)
        pts.append((r * math.cos(t) * 1.25, r * math.sin(t)))

    # start on the straightest stretch (smallest turning over 6 points behind the start)
    def turn(i):
        tot = 0
        for k in range(i - 6, i + 1):
            a, b, c = pts[k - 1], pts[k % n], pts[(k + 1) % n]
            h1 = math.atan2(b[1] - a[1], b[0] - a[0])
            h2 = math.atan2(c[1] - b[1], c[0] - b[0])
            tot += abs((h2 - h1 + math.pi) % (2 * math.pi) - math.pi)
        return tot
    best = min(range(n), key=turn)
    pts = pts[best:] + pts[:best]
    with open(path, 'w') as f:
        f.write('o CENTERLINE\n')
        for x, z in pts:
            f.write(f'v {x/100:.2f} 0 {z/100:.2f}\n')
        f.write('l ' + ' '.join(str(i + 1) for i in range(n)) + ' 1\n')
    print(f'{n} points -> {path}')


def folded(path):
    """A double lane bent into a C. Both lanes keep `half` from the spine; round ends."""
    half, end, wide = 2600, 3900, 7000                    # end: radius of the turns at the ends
    spine = [(x, 6500.0) for x in range(-11000, 8000, 250)]
    for k in range(82):
        a = math.pi / 2 - math.pi * k / 81
        spine.append((8000 + 6500 * math.cos(a), 6500 * math.sin(a)))
    for x in range(7750, -7001, -250):                    # the lower limb swings outwards and back
        spine.append((x, -6500 - 700 * (1 - math.cos(2 * math.pi * (8000 - x) / 15000))))
    s = [0.0]
    for a, b in zip(spine, spine[1:]):
        s.append(s[-1] + math.dist(a, b))
    left, right = [], []
    for i, p in enumerate(spine):
        a, b = spine[max(0, i - 1)], spine[min(len(spine) - 1, i + 1)]
        L = math.dist(a, b)
        t = max(0.0, 1 - min(s[i], s[-1] - s[i]) / wide)
        o = half + (end - half) * t * t * (3 - 2 * t)
        nx, nz = -(b[1] - a[1]) / L * o, (b[0] - a[0]) / L * o
        left.append((p[0] + nx, p[1] + nz))
        right.append((p[0] - nx, p[1] - nz))

    def cap(a, c, out):                                   # half circle from a around c
        a0 = math.atan2(a[1] - c[1], a[0] - c[0])
        sgn = 1 if math.cos(a0 + math.pi / 2) * out[0] + math.sin(a0 + math.pi / 2) * out[1] > 0 else -1
        return [(c[0] + end * math.cos(a0 + sgn * math.pi * k / 40),
                 c[1] + end * math.sin(a0 + sgn * math.pi * k / 40)) for k in range(1, 40)]
    loop = (left + cap(left[-1], spine[-1], (-1, 0)) + right[::-1] +
            cap(right[0], spine[0], (-1, 0)))
    pts = gates.resample(loop, 500)
    for _ in range(12):                                   # even out the joints
        n = len(pts)
        pts = [tuple((pts[i-1][k] + 2 * pts[i][k] + pts[(i+1) % n][k]) / 4 for k in (0, 1)) for i in range(n)]
    # start on the inner lane of the upper limb, heading for its open end
    i0 = min(range(len(pts)), key=lambda i: math.dist(pts[i], (5000, 6500 - half)))
    pts = [pts[i0]] + (pts[i0 + 1:] + pts[:i0])[::-1]
    with open(path, 'w') as f:
        f.write('o CENTERLINE\n')
        for x, z in pts:
            f.write(f'v {x/100:.2f} 0 {z/100:.2f}\n')
        f.write('l ' + ' '.join(str(i + 1) for i in range(len(pts))) + ' 1\n')
    print(f'{len(pts)} points -> {path}')


def serpentine(path):
    """Four parallel lanes joined by hairpins; a wide bend leads from the last one to the first."""
    gap, end, bend = 5600, 3100, 5000                     # lane distance, hairpin radius, its run-in
    x0, x1, bow = -11000, 8000, 900

    def lane(k, x):
        z = (k - 1.5) * gap + bow * (1 - math.cos(2 * math.pi * (x - x0) / (x1 - x0))) / 2
        for near, pairs in ((x - x0, ((0, 1), (2, 3))), (x1 - x, ((1, 2),))):
            for a, b in pairs:                            # the lanes of a hairpin open up towards it
                if k in (a, b):
                    t = max(0.0, 1 - near / bend)
                    z += (-1 if k == a else 1) * (end - gap / 2) * t * t * (3 - 2 * t)
        return z

    def arc(cx, cz, r, a0, a1):
        return [(cx + r * math.cos(a0 + (a1 - a0) * k / 40), cz + r * math.sin(a0 + (a1 - a0) * k / 40))
                for k in range(1, 40)]
    east, west = range(x0, x1 + 1, 250), range(x1, x0 - 1, -250)
    q = math.pi / 2
    loop = ([(x, lane(1, x)) for x in east] + arc(x1, 0, end, -q, q) +
            [(x, lane(2, x)) for x in west] + arc(x0, gap, end, 3 * q, q)[::1] +
            [(x, lane(3, x)) for x in east] + arc(x1, 0, 1.5 * gap, q, -q) +
            [(x, lane(0, x)) for x in west] + arc(x0, -gap, end, 3 * q, q))
    pts = gates.resample(loop, 500)
    for _ in range(12):
        n = len(pts)
        pts = [tuple((pts[i-1][k] + 2 * pts[i][k] + pts[(i+1) % n][k]) / 4 for k in (0, 1)) for i in range(n)]
    i0 = min(range(len(pts)), key=lambda i: math.dist(pts[i], (0, lane(1, 0))))
    pts = pts[i0:] + pts[:i0]
    with open(path, 'w') as f:
        f.write('o CENTERLINE\n')
        for x, z in pts:
            f.write(f'v {x/100:.2f} 0 {z/100:.2f}\n')
        f.write('l ' + ' '.join(str(i + 1) for i in range(len(pts))) + ' 1\n')
    print(f'{len(pts)} points -> {path}')


def spiral(path):
    """A slice of bejgli: one lane winds inwards, turns around in the middle and winds outwards
    between its own turns; a hairpin outside joins the two. Neighbours drive in opposite directions."""
    gap, pi = 5600, math.pi
    pts = []
    for k in range(400, -1, -1):                          # inwards
        a = pi + 2 * pi * k / 400
        t = max(0.0, (a / pi - 2.6) / 0.4)
        r = gap * a / pi + 600 * t * t * (3 - 2 * t)
        pts.append((r * math.cos(a), r * math.sin(a)))
    pts += [(-gap / 2 + gap / 2 * math.cos(pi - pi * k / 40), gap / 2 * math.sin(pi - pi * k / 40)) for k in range(1, 40)]
    pts += [(gap / 2 + gap / 2 * math.cos(pi + pi * k / 40), gap / 2 * math.sin(pi + pi * k / 40)) for k in range(41)]
    for k in range(1, 201):                               # outwards
        a = pi + pi * k / 200
        pts.append((gap * a / pi * math.cos(a + pi), gap * a / pi * math.sin(a + pi)))
    end = (gap + 600) / 2
    pts += [(-2 * gap - end + end * math.cos(-pi * k / 40), end * math.sin(-pi * k / 40)) for k in range(1, 40)]
    pts = gates.resample(pts, 500)
    for _ in range(12):
        n = len(pts)
        pts = [tuple((pts[i-1][k] + 2 * pts[i][k] + pts[(i+1) % n][k]) / 4 for k in (0, 1)) for i in range(n)]
    # start on the way out, above the middle
    i0 = min(range(len(pts)), key=lambda i: math.dist(pts[i], (0, 1.5 * gap)))
    pts = pts[i0:] + pts[:i0]
    with open(path, 'w') as f:
        f.write('o CENTERLINE\n')
        for x, z in pts:
            f.write(f'v {x/100:.2f} 0 {z/100:.2f}\n')
        f.write('l ' + ' '.join(str(i + 1) for i in range(len(pts))) + ' 1\n')
    print(f'{len(pts)} points -> {path}')


class Terrain:
    """Ground height and water from a JSON file (game units, +y is down, all parts optional):

    {"hills":  [[x, z, radius, height], ...]      round hills (height > 0 = up)
     "water":  [[[x, z], ...], ...]               convex outlines of ponds and streams; where one
                                                  crosses the track the road becomes a ford
     "water_level": 250, "shore": 4000            depth below y = 0, width of the slope around it
     "stones": [[x, z, height], ...],             standing stones (menhirs), only for looks
     "forest": 9000                               trees all around, this far from the track
     "logs": true                                 low logs instead of fences between lanes
     "patches": [[type, x, z, rows, s0, s1], ...] mud, ice or boost on the road from the point nearest
                                                  to x, z: `rows` road segments long, strips s0..s1-1
                                                  of 4 across (0 = side away from the pit lanes)
     "ramps": [[x, z, height], ...]               plank ramp across the road with a jump at its top
     "pits": [{"at": [x, z], "length": 5000, "exit": 5500, "entry_line": 0, "exit_line": 0}, ...]
                                                  pit lanes by the start of their entry ramp (one or
                                                  two, instead of the --pit options)
     "theme": "christmas"                         snow everywhere, see christmas.py; with it:
     "items": [[kind, x, z, across], ...]         bejgli, star or gift to collect on the road at the
                                                  point nearest to x, z; across: -1..1 (at most 8 of
                                                  a kind; need the exe patch track_items)
     "firs": 40, "big_tree": [x, z, height]       fir trees around the track, a decorated one
     "snowmen": [[x, z, height], ...]             they look at the nearest piece of road
     "sleigh": [x, z, height], "snowfall": true   flies around this point; falling snow}"""

    def __init__(self, path=None):
        t = json.load(open(path)) if path else {}
        self.hills = t.get('hills', [])
        self.level, self.shore = t.get('water_level', 250), t.get('shore', 4000)
        self.stones, self.forest = t.get('stones', []), t.get('forest')
        self.logs, self.pits = t.get('logs', False), t.get('pits', [])
        self.patches, self.ramps = t.get('patches', []), t.get('ramps', [])
        self.theme, self.extras = t.get('theme'), t
        self.surfaces, self.crests = {}, []               # filled by place()
        self.water = []
        for w in t.get('water', []):
            w = [tuple(p) for p in w]
            if area2(w) < 0:
                w = w[::-1]
            if not is_convex(w):
                raise ValueError('water outlines must be convex')
            self.water.append(w)

    def __bool__(self):
        return bool(self.hills or self.water or self.patches or self.ramps)

    def place(self, rows, half):
        """Fit the patches and ramps to the road's segments."""
        n = len(rows)

        def row(x, z):
            return min(range(n), key=lambda i: math.dist(mid(rows[i]), (x, z)))
        for kind, x, z, count, s0, s1 in self.patches:
            i = row(x, z)
            for r in range(count):
                for s in range(s0, s1):
                    self.surfaces[(i + r) % n, s] = (kind, (s - s0) / (s1 - s0), (s - s0 + 1) / (s1 - s0))
        for x, z, height in self.ramps:
            i = row(x, z)
            for r, kind in ((i - 1, 'ramp'), (i, 'jump')):
                for s in range(4):
                    self.surfaces[r % n, s] = (kind, s / 4, (s + 1) / 4)
            p, (dx, dz) = mid(rows[i]), centre_dir(rows, i)
            L = math.hypot(dx, dz)
            self.crests.append((p, (dx / L, dz / L), math.dist(p, mid(rows[i - 1])),
                                math.dist(p, mid(rows[(i + 1) % n])), half, height))

    def y(self, x, z):
        h = 0.0
        for (cx, cz), (fx, fz), back, ahead, half, height in self.crests:
            u, v = (x - cx) * fx + (z - cz) * fz, abs((x - cx) * fz - (z - cz) * fx)
            k = 1 - (-u / back if u < 0 else u / ahead)
            if k > 0 and v < half + 500:
                h -= height * k * min(1.0, (half + 500 - v) / 500)
        for hx, hz, r, up in self.hills:
            d = math.hypot(x - hx, z - hz)
            if d < r:
                h -= up * (0.5 + 0.5 * math.cos(math.pi * d / r))
        if self.water:
            d = min(distance(w, (x, z)) for w in self.water)
            if d < self.shore:
                k = d / self.shore
                h = self.level + (h - self.level) * k * k * (3 - 2 * k)
        return h

    def wet(self, x, z):
        return any(distance(w, (x, z)) == 0 for w in self.water)


def distance(poly, p):
    """Distance from a point to a convex counter-clockwise polygon (0 inside)."""
    best, inside = math.inf, True
    for a, b in zip(poly, poly[1:] + poly[:1]):
        dx, dz = b[0] - a[0], b[1] - a[1]
        if dx * (p[1] - a[1]) - dz * (p[0] - a[0]) < 0:
            inside = False
        u = max(0.0, min(1.0, ((p[0]-a[0])*dx + (p[1]-a[1])*dz) / (dx*dx + dz*dz)))
        best = min(best, math.hypot(p[0] - a[0] - u*dx, p[1] - a[1] - u*dz))
    return 0.0 if inside else best


def arc_lengths(pts):
    s, out = 0.0, []
    for i in range(len(pts)):
        out.append(s)
        s += math.dist(pts[i], pts[(i + 1) % len(pts)])
    return out, s


def signed_area(pts):
    return sum(pts[i][0]*pts[(i+1) % len(pts)][1] - pts[(i+1) % len(pts)][0]*pts[i][1]
               for i in range(len(pts))) / 2


def pick_pit(centre, length, at):
    """Start arc length of the straightest window of `length`, preferring fraction `at` of the lap."""
    s, total = arc_lengths(centre)
    n = len(centre)

    def heading(i):
        a, b = centre[i % n], centre[(i + 1) % n]
        return math.atan2(b[1] - a[1], b[0] - a[0])

    best = None
    for i in range(n):
        if not (min(0.2, at) * total < s[i] < 0.85 * total - length):
            continue
        tot, k = 0, i
        while k < i + n and s[k % n] + (total if k >= n else 0) < s[i] + length:
            d = heading(k + 1) - heading(k)
            tot += abs((d + math.pi) % (2 * math.pi) - math.pi)
            k += 1
        cost = tot + 0.3 * abs(s[i] / total - at)
        if best is None or cost < best[0]:
            best = (cost, s[i])
    return best[1] if best else at * total


def sections(centre, half_road, half_all, pit=None):
    """Cross sections. Per centre point a row of 5 x/z points:
    [wall, road edge, road edge, divider, outer wall]; columns 3/4 are on the pit side and
    coincide where there is no pit lane. Returns (rows, pit lane width per row, folds)."""
    n = len(centre)
    s, total = arc_lengths(centre)
    rows, extra, folds = [], [], 0
    pits = pit or []
    side = pits[0]['side'] if pits else 1
    for i in range(n):
        p, a, b = centre[i], centre[i - 1], centre[(i + 1) % n]
        d1 = (p[0] - a[0], p[1] - a[1])
        d2 = (b[0] - p[0], b[1] - p[1])
        l1, l2 = math.hypot(*d1), math.hypot(*d2)
        t = (d1[0]/l1 + d2[0]/l2, d1[1]/l1 + d2[1]/l2)
        lt = math.hypot(*t)
        t = (t[0]/lt, t[1]/lt)
        nrm = (-t[1] * side, t[0] * side)                 # towards the pit side
        miter = 1 / max(0.5, abs(nrm[0]*-d2[1] + nrm[1]*d2[0]) / l2)
        e = 0.0
        for pit in pits:
            u = (s[i] - pit['s0']) % total
            L = RAMP + pit['length'] + pit['exit']
            if u < L:
                e = max(e, pit['width'] * min(1.0, u / RAMP, (L - u) / pit['exit']))
        extra.append(e)
        rows.append([(p[0] + nrm[0]*o*miter, p[1] + nrm[1]*o*miter)
                     for o in (-half_all, -half_road, half_road, half_all, half_all + e)])
    for i in range(n):                                    # an edge running backwards = folded curve
        c = (centre[(i + 1) % n][0] - centre[i][0], centre[(i + 1) % n][1] - centre[i][1])
        for k in (0, 4):
            e = (rows[(i + 1) % n][k][0] - rows[i][k][0], rows[(i + 1) % n][k][1] - rows[i][k][1])
            if e[0]*c[0] + e[1]*c[1] <= 0:
                folds += 1
    return rows, extra, folds


def area_xz(pts):
    return sum(pts[i][0]*pts[(i+1) % len(pts)][2] - pts[(i+1) % len(pts)][0]*pts[i][2] for i in range(len(pts)))


# ---- 2D convex polygon clipping (x, z tuples) -------------------------------------------
def area2(p):
    return sum(p[i][0]*p[(i+1) % len(p)][1] - p[(i+1) % len(p)][0]*p[i][1] for i in range(len(p))) / 2


def is_convex(p):
    sgn = 0
    for i in range(len(p)):
        a, b, c = p[i], p[(i+1) % len(p)], p[(i+2) % len(p)]
        cr = (b[0]-a[0])*(c[1]-b[1]) - (b[1]-a[1])*(c[0]-b[0])
        if abs(cr) > 1e-6:
            if sgn and (cr > 0) != (sgn > 0):
                return False
            sgn = cr
    return True


def split(poly, a, b):
    """Split a convex polygon by the line a->b: (left part, right part)."""
    def side(p):
        return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])
    left, right = [], []
    for i in range(len(poly)):
        p, q = poly[i], poly[(i+1) % len(poly)]
        sp, sq = side(p), side(q)
        if sp >= 0:
            left.append(p)
        if sp <= 0:
            right.append(p)
        if (sp > 0 and sq < 0) or (sp < 0 and sq > 0):
            t = sp / (sp - sq)
            x = (p[0] + (q[0]-p[0])*t, p[1] + (q[1]-p[1])*t)
            left.append(x)
            right.append(x)
    return left, right


def subtract(subject, clip):
    """Convex subject minus convex clip (counter-clockwise) -> list of convex pieces."""
    pieces, inside = [], subject
    for i in range(len(clip)):
        left, right = split(inside, clip[i], clip[(i+1) % len(clip)])
        if len(right) >= 3 and abs(area2(right)) > 100:
            pieces.append(right)
        inside = left
        if len(inside) < 3 or abs(area2(inside)) < 1:
            return pieces
    return pieces


def intersect(subject, clip):
    """Common part of two convex polygons (clip counter-clockwise), or None."""
    for i in range(len(clip)):
        subject, _ = split(subject, clip[i], clip[(i+1) % len(clip)])
        if len(subject) < 3 or abs(area2(subject)) < 100:
            return None
    return subject


def strips(terrain):
    """Number of strips the road is split into, across."""
    return 4 if terrain else 2


def across(p, q, m):
    """m + 1 points from p to q."""
    return [(p[0] + (q[0] - p[0]) * k / m, p[1] + (q[1] - p[1]) * k / m) for k in range(m + 1)]


def fords(rows, terrain):
    """For each row segment: does it lie in water?"""
    n = len(rows)
    out = []
    for i in range(n):
        a, b = rows[i], rows[(i + 1) % n]
        out.append(terrain.wet((a[1][0] + a[2][0] + b[1][0] + b[2][0]) / 4,
                               (a[1][1] + a[2][1] + b[1][1] + b[2][1]) / 4))
    return out


def corridor_polys(rows):
    """The area between the outer walls, as convex counter-clockwise polygons."""
    out = []
    n = len(rows)
    for i in range(n):
        a, b = rows[i], rows[(i + 1) % n]
        q = [a[0], a[4], b[4], b[0]]
        parts = [q] if is_convex(q) else [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
        for p in parts:
            if area2(p) < 0:
                p = p[::-1]
            if abs(area2(p)) > 1:
                out.append(p)
    return out


class MeshBuilder:
    """Collects quads in world coordinates; emits sfp meshes relative to a node position."""

    def __init__(self):
        self.verts, self.uvs, self.prims, self.index = [], [], [], {}

    def vid(self, q):
        key = tuple(int(round(c)) for c in q)
        if key not in self.index:
            self.index[key] = len(self.verts)
            self.verts.append(key)
        return self.index[key]

    def quad(self, pts, uv, tex, cull=True, shade=SHADE):
        """pts/uv: 4 corners in order around. cull=True: face up (ground); False: both sides."""
        page, fl = tex[0], tex[1]
        variants = [(pts, uv)]
        if cull:
            if area_xz(pts) < 0:
                variants = [(pts[::-1], uv[::-1])]
        else:
            variants.append((pts[::-1], uv[::-1]))
        for p, u in variants:
            ids = [self.vid(q) for q in p]
            order = [0, 1, 3, 2]                          # PS1 quad order
            self.uvs.append((page, fl, [u[j] for j in order]))
            self.prims.append(('quad', [ids[j] for j in order], [shade] * 4, len(self.uvs) - 1))

    def poly(self, pts, uv, tex):
        """Convex polygon facing up (x, y, z points), as quads/triangles."""
        if area_xz(pts) < 0:
            pts, uv = pts[::-1], uv[::-1]
        ids = [self.vid(q) for q in pts]
        k = 1
        while k + 1 < len(pts):
            if k + 2 < len(pts):                          # quad (0, k, k+1, k+2)
                sel = [0, k, k + 1, k + 2]
                order = [0, 1, 3, 2]
                self.uvs.append((tex[0], tex[1], [uv[sel[j]] for j in order]))
                self.prims.append(('quad', [ids[sel[j]] for j in order], [SHADE] * 4, len(self.uvs) - 1))
                k += 2
            else:
                sel = [0, k, k + 1]
                self.uvs.append((tex[0], tex[1], [uv[s] for s in sel] + [uv[sel[-1]]]))
                self.prims.append(('tri', [ids[s] for s in sel], [SHADE] * 3, len(self.uvs) - 1))
                k += 1

    def encode(self):
        xs = [v[0] for v in self.verts]
        zs = [v[2] for v in self.verts]
        pos = ((min(xs) + max(xs)) // 2, 0, (min(zs) + max(zs)) // 2)
        local = [(x - pos[0], y - pos[1], z - pos[2]) for x, y, z in self.verts]
        if any(abs(c) > 32000 for v in local for c in v):
            raise ValueError('mesh too large for 16-bit coordinates')
        return pos, sfp.encode_mesh(local, self.uvs, self.prims)


def build_visual(rows, extra, pit_full, terrain):
    """Returns (meshes, field): field = the ground outside the walls near the track,
    [(convex x/z polygon, is water)]."""
    meshes, field = [], []
    H = terrain.y
    ford = fords(rows, terrain)
    sink = 80 if terrain else 0                           # fences reach into uneven ground
    n = len(rows)
    chunk = 20
    _, _, u0, u1, v0, v1 = ROAD_TEX
    um, vm = (u0 + u1) // 2, (v0 + v1) // 2
    _, _, fu0, fu1, fv0, fv1 = FENCE_TEX
    _, _, gu0, gu1, gv0, gv1 = GRASS_TEX

    def ground(mb, p, uv, tex, wet):
        if wet:
            _, _, a0, a1, b0, b1 = tex = WATER_TEX
            uv = [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]
        mb.quad([(x, ROAD_Y + H(x, z), z) for x, z in p], uv, tex)

    def road(mb, a, b, k0, k1, va, vb, ua, ub, wet):
        ground(mb, [a[k0], a[k1], b[k1], b[k0]], [(ua, va), (ub, va), (ub, vb), (ua, vb)], ROAD_TEX, wet)

    def fence(mb, a, b, k):
        fence_pts(mb, a[k], b[k])

    def fence_pts(mb, p, q):
        yp, yq = GRASS_Y + H(*p), GRASS_Y + H(*q)
        mb.quad([(p[0], yp + sink, p[1]), (q[0], yq + sink, q[1]),
                 (q[0], yq - FENCE_H, q[1]), (p[0], yp - FENCE_H, p[1])],
                [(fu0, fv1), (fu1, fv1), (fu1, fv0), (fu0, fv0)], FENCE_TEX, cull=False)

    ends = {k for run in divider_runs(pit_full) for k in run}
    logs, unfenced = log_places(rows, extra) if terrain.logs else ([], set())

    for c0 in range(0, n, chunk):
        mb = MeshBuilder()
        for i in range(c0, min(c0 + chunk, n)):
            j = (i + 1) % n
            a, b = rows[i], rows[j]
            va, vb = (v0, vm) if i % 2 == 0 else (vm, v1)
            # main road in strips (keeps the polygons small; the floor uses the same on hills)
            m = strips(terrain)
            pa, pb = across(a[1], a[2], m), across(b[1], b[2], m)
            us = [round(u0 + (u1 - u0) * k / m) if m > 2 else (u0, um, u1)[k] for k in range(m + 1)]
            for k in range(m):
                if (i, k) in terrain.surfaces and not ford[i]:
                    kind, w0, w1 = terrain.surfaces[i, k]
                    tex = PATCHES[kind][1]
                    _, _, a0, a1, b0, b1 = tex
                    w0, w1 = round(a0 + (a1 - a0) * w0), round(a0 + (a1 - a0) * w1)
                    ground(mb, [pa[k], pa[k+1], pb[k+1], pb[k]], [(w0, b0), (w1, b0), (w1, b1), (w0, b1)], tex, False)
                    continue
                road(mb, pa, pb, k, k + 1, va, vb, us[k], us[k + 1], ford[i])
            # grass strips between the road and the walls (the grass field leaves the corridor out)
            for k in (0, 2):
                ground(mb, [a[k], a[k+1], b[k+1], b[k]],
                       [(gu0, gv0), (gu0 + 30, gv0), (gu0 + 30, gv1), (gu0, gv1)], GRASS_TEX, ford[i])
            if extra[i] > 0 or extra[j] > 0:                # pit lane
                m = strips(terrain) if terrain else 1
                pa, pb = across(a[3], a[4], m), across(b[3], b[4], m)
                for k in range(m):
                    road(mb, pa, pb, k, k + 1, va, vb, round(u0 + (u1 - u0) * k / m),
                         round(u0 + (u1 - u0) * (k + 1) / m), ford[i])
            for k in (0, 4):
                if (i, k) not in unfenced:
                    fence(mb, a, b, k)
            if pit_full[i] and pit_full[j]:              # the divider island: a fence on each face
                (ra, pa), (rb, pb) = divider_sides(a), divider_sides(b)
                fence_pts(mb, ra, rb)
                fence_pts(mb, pa, pb)
            if i in ends:                                 # island ends
                fence_pts(mb, *divider_sides(rows[i]))
        meshes.append(mb)
    # grass field: CELL cells, finer tiles near the track
    pts = [q for r in rows for q in (r[0], r[4])]
    xs, zs = [q[0] for q in pts], [q[1] for q in pts]
    x0 = math.floor((min(xs) - GRASS_BORDER) / CELL) * CELL
    z0 = math.floor((min(zs) - GRASS_BORDER) / CELL) * CELL
    nx = math.ceil((max(xs) + GRASS_BORDER - x0) / CELL)
    nz = math.ceil((max(zs) + GRASS_BORDER - z0) / CELL)
    samples = [r[2] for r in rows]
    _, _, gu0, gu1, gv0, gv1 = GRASS_TEX
    # corridor polygons by CELL, so that each tile is only clipped against nearby ones
    clips = collections.defaultdict(list)
    for poly in corridor_polys(rows):
        px, pz = [q[0] for q in poly], [q[1] for q in poly]
        for ix in range(math.floor((min(px) - x0) / CELL), math.floor((max(px) - x0) / CELL) + 1):
            for iz in range(math.floor((min(pz) - z0) / CELL), math.floor((max(pz) - z0) / CELL) + 1):
                clips[(ix, iz)].append(poly)

    def overlaps(a, b):
        return not (max(p[0] for p in a) <= min(p[0] for p in b) or max(p[0] for p in b) <= min(p[0] for p in a) or
                    max(p[1] for p in a) <= min(p[1] for p in b) or max(p[1] for p in b) <= min(p[1] for p in a))

    block = 2
    for bx in range(0, nx, block):
        for bz in range(0, nz, block):
            mb = MeshBuilder()
            for ix in range(bx, min(bx + block, nx)):
                for iz in range(bz, min(bz + block, nz)):
                    cx, cz = x0 + ix*CELL, z0 + iz*CELL
                    near = min(math.dist((cx + CELL/2, cz + CELL/2), q) for q in samples) < NEAR_DIST + CELL * 0.71
                    t = NEAR_TILE if near else FAR_TILE
                    for x in range(cx, cx + CELL, t):
                        for z in range(cz, cz + CELL, t):
                            pieces = [[(x, z), (x + t, z), (x + t, z + t), (x, z + t)]]
                            for clip in clips.get((ix, iz), []):
                                if overlaps(pieces[0] if len(pieces) == 1 else [p for pc in pieces for p in pc], clip):
                                    pieces = [r for pc in pieces for r in subtract(pc, clip)]
                                if not pieces:
                                    break
                            parts = [(pc, False) for pc in pieces]
                            for w in terrain.water:
                                if overlaps([(x, z), (x + t, z + t)], w):
                                    parts += [(q, True) for q in (intersect(pc, w) for pc, wet in parts if not wet) if q]
                                    parts = [p for p in parts if p[1]] + [
                                        (q, False) for pc, wet in parts if not wet for q in subtract(pc, w)]
                            if near:
                                field += parts
                            for pc, wet in parts:
                                tex = WATER_TEX if wet else GRASS_TEX
                                _, _, a0, a1, b0, b1 = tex
                                uv = [(round(a0 + (px - x) / t * (a1 - a0)), round(b0 + (pz - z) / t * (b1 - b0)))
                                      for px, pz in pc]
                                mb.poly([(px, GRASS_Y + H(px, pz), pz) for px, pz in pc], uv, tex)
            meshes.append(mb)
    for c0 in range(0, len(logs), 30):
        mb = MeshBuilder()
        for p, q in logs[c0:c0 + 30]:
            log(mb, p, q, H)
        meshes.append(mb)
    if terrain.stones:
        mb = MeshBuilder()
        for k, (x, z, h) in enumerate(terrain.stones):
            standing_stone(mb, x, H(x, z), z, h, k)
        meshes.append(mb)
    if terrain.forest:
        meshes += forest(rows, terrain)
    return meshes, field


def log_places(rows, extra):
    """Where another lane runs close behind a wall, logs separate the two instead of fences:
    ([(end, end) of each log], {(row, column) of the wall segments without a fence})."""
    n = len(rows)
    pts = [(i, k, rows[i][k]) for i in range(n) for k in (0, 4)]
    near = {}
    for i, k, p in pts:
        d, q, j = min((math.dist(p, q), q, j) for j, _, q in pts if min((i - j) % n, (j - i) % n) > 5)
        if d < 3000:
            near[i, k] = (d, q, j)
    unfenced = {(i, k) for i, k in near if ((i + 1) % n, k) in near and
                extra[i] == 0 == extra[(i + 1) % n]} | {
               (i, 0) for i, k in near if k == 0 and ((i + 1) % n, 0) in near}
    spots = []
    for i, k in sorted(unfenced, key=lambda t: (t[1], t[0])):
        line = []
        for j in (i, (i + 1) % n):
            p, (d, q, _) = rows[j][k], near[j, k]
            if d < 1500:                                  # a narrow island: one log for both sides
                line.append(((p[0] + q[0]) / 2, (p[1] + q[1]) / 2))
            else:                                         # behind the wall
                c = rows[j][1 if k == 0 else 2]
                L = math.dist(p, c)
                line.append(tuple(p[m] + (p[m] - c[m]) / L * (LOG_R + 30) for m in (0, 1)))
        a, b = line
        c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if any(math.dist(c, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)) < 700 for p, q in spots):
            continue
        cut = min(0.3, 110 / math.dist(a, b))
        spots.append(tuple((p[0] + (q[0] - p[0]) * cut, p[1] + (q[1] - p[1]) * cut) for p, q in ((a, b), (b, a))))
    return spots, unfenced


def log(mb, p, q, H):
    """A log lying on the ground from p to q, half an octagon like the original ones."""
    L = math.dist(p, q)
    nx, nz = -(q[1] - p[1]) / L * LOG_R, (q[0] - p[0]) / L * LOG_R
    prof = [(1, -0.2), (1, 0.15), (0.7, 0.72), (0, 1), (-0.7, 0.72), (-1, 0.15), (-1, -0.2)]
    ring = [[(e[0] + nx * a, H(*e) - LOG_R * h, e[1] + nz * a) for a, h in prof] for e in (p, q)]
    _, _, u0, u1, v0, v1 = BARK_TEX
    for k, shade in enumerate(((60, 52, 44), (84, 76, 58), (118, 108, 80), (118, 108, 80), (84, 76, 58), (60, 52, 44))):
        ua, ub = u0 + (u1 - u0) * k // 6, u0 + (u1 - u0) * (k + 1) // 6
        mb.quad([ring[0][k], ring[1][k], ring[1][k + 1], ring[0][k + 1]],
                [(ua, v0), (ua, v1), (ub, v1), (ub, v0)], BARK_TEX, cull=False, shade=shade)
    for r in ring:                                        # sawn ends
        for a, b, c, d in ((0, 1, 5, 6), (1, 2, 4, 5)):
            mb.quad([r[a], r[b], r[c], r[d]], [(u0, v0), (u0, v0 + 12), (u1, v0 + 12), (u1, v0)],
                    BARK_TEX, cull=False, shade=(150, 135, 100))
        mb.quad([r[2], r[3], r[3], r[4]], [(u0, v0), (u0, v0 + 12), (u1, v0 + 12), (u1, v0)],
                BARK_TEX, cull=False, shade=(150, 135, 100))


def paint_textures(d):
    """Draw the ice and the speed strip (arrows) into an empty part of texture page 9."""
    d = bytearray(d)
    rnd = random.Random(5)

    def put(tex, colour):
        page, _, u0, u1, v0, v1 = tex
        base = sfp.PIXEL_OFFSET + page * (sfp.PAGE_SIZE + 12)
        for y in range(v0 - 2, v1 + 3):
            for x in range(u0 - 2, u1 + 3):
                o = base + 512 * y + 2 * x
                if struct.unpack_from('<H', d, o)[0]:
                    raise ValueError('this part of the texture page is in use')
                fx, fy = min(1, max(0, (x - u0) / (u1 - u0))), min(1, max(0, (y - v0) / (v1 - v0)))
                r, g, b = (max(1, min(31, round(c / 8))) for c in colour(fx, fy))
                struct.pack_into('<H', d, o, 0x8000 | r | g << 5 | b << 10)

    cracks = []
    for _ in range(9):
        x, y, a = rnd.random(), rnd.random(), rnd.uniform(0, math.pi)
        for _ in range(12):
            cracks.append((x, y))
            a += rnd.uniform(-0.5, 0.5)
            x, y = x + 0.03 * math.cos(a), y + 0.03 * math.sin(a)

    def ice(x, y):
        k = 14 * math.sin(9 * x + 5 * math.sin(6 * y)) + rnd.uniform(-7, 7)
        if min(math.hypot(x - a, y - b) for a, b in cracks) < 0.018:
            k += 45
        return 165 + k, 205 + k, 232 + k / 2

    def strip(x, y):
        k = rnd.uniform(-10, 10)
        if ((y - 0.45 * (1 - abs(2 * x - 1))) * 3) % 1 < 0.5:
            return 235 + k, 120 + k, 25 + k               # arrow, its tip points to larger v = forward
        return 245 + k, 215 + k, 90 + k
    put(ICE_TEX, ice)
    put(STRIP_TEX, strip)
    return bytes(d)


def forest(rows, terrain, n=40, height=3000):
    """A ring of forest pictures around the track."""
    pts = [q for r in rows for q in (r[0], r[4])]
    cx, cz = ((min(p[k] for p in pts) + max(p[k] for p in pts)) / 2 for k in (0, 1))
    ring = []
    for k in range(n):
        a = 2 * math.pi * k / n
        c, s = math.cos(a), math.sin(a)
        ring.append((c, s, max((x - cx) * c + (z - cz) * s for x, z in pts) + terrain.forest))
    ring = [(cx + c * d, cz + s * d) for c, s, d in ring]
    _, _, u0, u1, v0, v1 = FOREST_TEX
    out = []
    for k0 in range(0, n, 5):
        mb = MeshBuilder()
        for k in range(k0, min(k0 + 5, n)):
            p, q = ring[k], ring[(k + 1) % n]
            yp, yq = terrain.y(*p) + 100, terrain.y(*q) + 100
            mb.quad([(p[0], yp, p[1]), (q[0], yq, q[1]), (q[0], yq - height, q[1]), (p[0], yp - height, p[1])],
                    [(u0, v1), (u1, v1), (u1, v0), (u0, v0)], FOREST_TEX, cull=False)
        out.append(mb)
    return out


def decorate(rows, terrain):
    """Models of the Christmas theme: ([(name, position, mesh)], {existing model: new mesh})."""
    H, t, rnd = terrain.y, terrain.extras, random.Random(24)
    out = []

    def model(draw, *a, **k):
        mb = MeshBuilder()
        draw(mb, *a, **k)
        return sfp.encode_mesh(mb.verts, mb.uvs, mb.prims)
    kinds = {'bejgli': ('A', model(christmas.bejgli)), 'star': ('B', model(christmas.star, 0, 0, 0, 380)),
             'gift': ('C', model(christmas.gift))}
    count = collections.Counter()
    for kind, x, z, side in t.get('items', []):
        r = min(rows, key=lambda r: math.dist(mid(r), (x, z)))
        k = 0.5 + side / 2
        p = [r[1][m] + (r[2][m] - r[1][m]) * k for m in (0, 1)]
        letter, mesh = kinds[kind]
        if count[letter] == 8:
            raise ValueError('at most 8 items of a kind')
        out.append((f'GFX_ITEM{letter}{count[letter]}', (round(p[0]), round(H(*p)) - 480, round(p[1])), mesh))
        count[letter] += 1
    if t.get('sleigh'):
        x, z, h = t['sleigh']
        out.append(('GFX_SLEIGH', (x, -h, z), model(christmas.sleigh)))
    if t.get('snowfall'):
        tiles = [model(christmas.snow_tile, rnd) for _ in range(4)]
        for k in range(8):                                # out of sight until the race puts them in place
            out.append((f'GFX_SNOW{k}', (0, 90000, 0), tiles[k % 4]))
    walls = [q for r in rows for q in (r[0], r[4], mid(r))]
    clear = lambda p: min(math.dist(p, q) for q in walls)
    places = [tuple(m[:2]) for m in t.get('snowmen', [])] + ([tuple(t['big_tree'][:2])] if t.get('big_tree') else [])
    mb = MeshBuilder()
    for x, z, h in t.get('snowmen', []):
        q = min((mid(r) for r in rows), key=lambda q: math.dist(q, (x, z)))
        christmas.snowman(mb, x, H(x, z), z, h, math.atan2(q[0] - x, q[1] - z))
    builders = [mb]
    if t.get('big_tree'):
        x, z, h = t['big_tree']
        mb = MeshBuilder()
        christmas.big_tree(mb, x, H(x, z), z, h)
        christmas.heap(mb, x, H(x, z), z, rnd)
        builders.append(mb)
    xs, zs = [q[0] for q in walls], [q[1] for q in walls]
    trees = []
    while len(trees) < t.get('firs', 0):
        p = (rnd.uniform(min(xs) - 7000, max(xs) + 7000), rnd.uniform(min(zs) - 7000, max(zs) + 7000))
        if 1300 < clear(p) < 6500 and all(math.dist(p, q) > 1500 for q in trees) and \
                all(math.dist(p, q) > 2600 for q in places):
            trees.append(p)
    trees.sort(key=lambda p: math.atan2(p[1] - sum(zs) / len(zs), p[0] - sum(xs) / len(xs)))
    for k in range(0, len(trees), 6):
        mb = MeshBuilder()
        for i, (x, z) in enumerate(trees[k:k + 6]):
            christmas.fir(mb, x, H(x, z) + 60, z, rnd.uniform(1700, 3100), rnd.uniform(0, 6), lit=(k + i) % 4 == 0)
        builders.append(mb)
    out += [(f'GFS_NEWXMAS{k}',) + mb.encode() for k, mb in enumerate(builders) if mb.prims]

    def snowball(mb, r):                                  # bluish, to stand out from the snowy ground
        christmas.ball(mb, 0, 0, 0, r, christmas.cell('snow'))
        mb.prims = [(kind, ids, [tuple(round(c * k) for c, k in zip(s, (0.55, 0.78, 1.0))) for s in shades], uv)
                    for kind, ids, shades, uv in mb.prims]
    return out, {'GFX_ROCK': model(snowball, 165),
                 'GFX_ROCKBIG': model(snowball, 260),
                 'GFX_HEYBALLS': model(christmas.gift, 165, 'gift2')}


def standing_stone(mb, x, y, z, h, turn):
    """A menhir: seven sides, widest at a third of its height, ending in a blunt tip."""
    _, _, u0, u1, v0, v1 = STONE_TEX
    rings = [(-0.05, 0.20), (0.35, 0.25), (0.75, 0.16), (1.0, 0.04)]      # (height, radius) / h
    m = 7
    for (y0, r0), (y1, r1) in zip(rings, rings[1:]):
        for k in range(m):
            a, b = (2 * math.pi * (k + d) / m + turn for d in (0, 1))
            p = [(x + math.cos(t) * r * h, y - f * h, z + math.sin(t) * r * h)
                 for t, r, f in ((a, r0, y0), (b, r0, y0), (b, r1, y1), (a, r1, y1))]
            va, vb = (round(v1 - max(0, f) * (v1 - v0)) for f in (y0, y1))
            ua, ub = (u0, u1) if k % 2 else (u1, u0)
            shade = round(118 + 30 * math.cos((a + b) / 2 - 0.8))
            mb.quad(p, [(ua, va), (ub, va), (ub, vb), (ua, vb)], STONE_TEX, cull=False, shade=(shade,) * 3)


def divider_runs(pit_full):
    """(first row, last row) of each stretch where the divider stands."""
    n = len(pit_full)
    on = [pit_full[i] and pit_full[(i + 1) % n] for i in range(n)]
    runs = []
    for i in range(n):
        if on[i] and not on[i - 1]:
            j = i
            while on[j % n] and j < i + n:
                j += 1
            runs.append((i, j % n))
    return runs


def mid(r):
    """The middle of the road in a cross section row."""
    return ((r[1][0] + r[2][0]) / 2, (r[1][1] + r[2][1]) / 2)


def centre_dir(rows, i):
    """Driving direction at row i."""
    n = len(rows)
    a, b = rows[i - 1], rows[(i + 1) % n]
    return ((b[1][0] + b[2][0] - a[1][0] - a[2][0]) / 2, (b[1][1] + b[2][1] - a[1][1] - a[2][1]) / 2)


def divider_sides(r):
    """The divider's two faces in a cross section row: (road side, pit side) x/z points."""
    a, b = r[3], r[4]
    o = (b[0] - a[0], b[1] - a[1]) if b != a else (a[0] - r[2][0], a[1] - r[2][1])
    lo = math.hypot(*o)
    h = DIVIDER / 2
    return ((a[0] - o[0]/lo*h, a[1] - o[1]/lo*h), (a[0] + o[0]/lo*h, a[1] + o[1]/lo*h))


def entry_gate(rows, extra, pit_full, before, start, lane, after):
    """The first pit gate (x, z, width): the point on the entry ramp that gives the computer
    players the gentlest way from the main gate `start` to the first gate in the lane that
    keeps clear of the outer wall and of the divider's end."""
    n = len(rows)
    walls = [(rows[i][4], rows[(i + 1) % n][4]) for i in range(n)]
    for i in range(n):
        if pit_full[i] and pit_full[(i + 1) % n]:
            walls += list(zip(divider_sides(rows[i]), divider_sides(rows[(i + 1) % n])))
    for run in divider_runs(pit_full):
        walls += [divider_sides(rows[k]) for k in run]

    def gap(p):
        best = math.inf
        for a, b in walls:
            dx, dz = b[0] - a[0], b[1] - a[1]
            u = max(0, min(1, ((p[0]-a[0])*dx + (p[1]-a[1])*dz) / (dx*dx + dz*dz)))
            best = min(best, math.dist(p, (a[0] + u*dx, a[1] + u*dz)))
        return best

    def clearance(p, q):
        return min(gap((p[0] + (q[0]-p[0])*u/20, p[1] + (q[1]-p[1])*u/20)) for u in range(21))

    def turn(p, q, r):
        a = math.atan2(r[1]-q[1], r[0]-q[0]) - math.atan2(q[1]-p[1], q[0]-p[0])
        return abs((math.degrees(a) + 180) % 360 - 180)

    length = math.dist(start, lane)
    ux, uz = (lane[0] - start[0]) / length, (lane[1] - start[1]) / length
    best = None
    for i in range(4, 17):
        for o in range(-2000, 2001, 100):
            p = (start[0] + ux*length*i/20 - uz*o, start[1] + uz*length*i/20 + ux*o)
            c = min(clearance(start, p), clearance(p, lane))
            t = max(turn(before, start, p), turn(start, p, lane), turn(p, lane, after))
            score = t + max(0, ENTRY_CLEAR - c) / 10
            if best is None or score < best[0]:
                best = (score, p, c, t)
    _, p, c, t = best
    print(f'pit entry: sharpest turn {t:.0f} degrees, {c:.0f} units clear of the walls')
    return (*p, max(800, 2 * gap(p) - 200))


def build_physics(d, rows, extra, pit_full, terrain, field):
    H = terrain.y
    ford = fords(rows, terrain)
    _, _, G = sfp.material_table(d)
    _, scene_end = sfp.scene_nodes(d, G)
    chunk = sfp.find_physics(d, scene_end)
    ph = sfp.read_physics(d, chunk)
    f7 = collections.defaultdict(collections.Counter)
    for t in ph['tris']:
        f7[t[6]][t[7]] += 1
    f7 = {s: c.most_common(1)[0][0] for s, c in f7.items()}

    verts, tris, index = [], [], {}

    def vid(x, y, z):
        key = (int(round(x)), int(round(y)), int(round(z)))
        if key not in index:
            index[key] = len(verts)
            verts.append(list(key))
        return index[key]

    def face(pts, surf, want):
        """want: 'up' for floors, or an outward x/z vector for walls."""
        idx = []
        for q in pts:
            v = vid(*q)
            if v not in idx:
                idx.append(v)
        if len(idx) < 3:
            return
        for flip in (False, True):
            ids = idx[::-1] if flip else idx
            new = [[0, 0, 0, *tri, surf, f7.get(surf, f7[12]), 0, *edges]
                   for tri, edges in sfp.physics_triangles(ids)]
            nx, ny, nz = sfp.tri_normal(verts, new[0])
            ok = ny < 0 if want == 'up' else nx*want[0] + nz*want[1] > 0
            if ok:
                tris.extend(new)
                return
        raise ValueError('degenerate face')

    def wall(a, b, k, out):
        seg(a[k], b[k], out)

    def seg(p, q, out):
        """Vertical wall p-q; out = the side the normal points to (away from the road)."""
        # cars are tested at y = 0 on hills too, so the top is never below WALL_TOP
        tp, tq = (min(WALL_TOP, WALL_TOP + H(*e)) for e in (p, q))
        face([(p[0], WALL_BOTTOM, p[1]), (q[0], WALL_BOTTOM, q[1]),
              (q[0], tq, q[1]), (p[0], tp, p[1])], 20, out)

    n = len(rows)
    for i in range(n):
        j = (i + 1) % n
        a, b = rows[i], rows[j]
        for k, surf in ((0, 12), (1, 11), (2, 12), (3, 11)):
            if k == 3 and extra[i] == 0 and extra[j] == 0:
                continue
            m = strips(terrain) if terrain and surf == 11 else 1
            pa, pb = across(a[k], a[k+1], m), across(b[k], b[k+1], m)
            for c in range(m):
                own = PATCHES[terrain.surfaces[i, c][0]][0] if k == 1 and (i, c) in terrain.surfaces else surf
                face([(x, H(x, z), z) for x, z in (pa[c], pa[c+1], pb[c+1], pb[c])], FORD if ford[i] else own, 'up')
        out0 = (a[0][0] - a[1][0], a[0][1] - a[1][1])
        out4 = (a[3][0] - a[2][0], a[3][1] - a[2][1])
        wall(a, b, 0, out0)
        wall(a, b, 4, out4)
        if pit_full[i] and pit_full[j]:                  # divider island between road and pit lane
            (ra, pa), (rb, pb) = divider_sides(a), divider_sides(b)
            seg(ra, rb, out4)               # normals point into the island
            seg(pa, pb, (-out4[0], -out4[1]))
    for i0, i1 in divider_runs(pit_full):                # island ends
        for k, sgn in ((i0, 1), (i1, -1)):
            r, c = rows[k], centre_dir(rows, k)
            rs, ps = divider_sides(r)
            seg(rs, ps, (c[0]*sgn, c[1]*sgn))
    if terrain:                                          # ground for shots beside the track
        for pc, wet in field:
            for k in range(1, len(pc) - 1):
                tri = [pc[0], pc[k], pc[k + 1]]
                if abs(area2(tri)) > 2000:
                    face([(x, H(x, z), z) for x, z in tri], 16 if wet else 12, 'up')
    ph['verts'], ph['tris'] = verts, tris
    new_chunk = sfp.write_physics(ph, rebuild_tree=True)
    old_size = struct.unpack_from('<I', d, chunk)[0]
    if chunk + old_size != len(d):
        raise ValueError('physics chunk is not the last chunk')
    out = bytearray(d[:chunk] + new_chunk)
    struct.pack_into('<I', out, 0, len(out))
    struct.pack_into('<I', out, G - 16, len(out) - (G - 16))
    print(f'physics: {len(verts)} vertices, {len(tris)} triangles')
    return bytes(out)


def start_gate_mesh(d, frame, half_all, text=False):
    """The original start/finish arch (GFS_START), moved onto the new start line.

    Its legs stand outside the fence; the banner in the middle keeps its size."""
    _, _, G = sfp.material_table(d)
    nodes, _ = sfp.scene_nodes(d, G)
    node = next(n for n in nodes if n['name'] == 'GFS_START')
    verts, uvs, prims = sfp.read_mesh(d, G + node['mesh'])
    ocx, ocz, ofx, ofz = gates.gate_frame(gates.read_gates(os.path.join(HERE, 'gate_original.dat'))[0])
    ncx, ncz, nfx, nfz = frame
    local = []
    for x, y, z, _, _ in verts:
        rx, rz = x + node['pos'][0] - ocx, z + node['pos'][2] - ocz
        local.append((rx*ofx + rz*ofz, rx*ofz - rz*ofx, y + node['pos'][1]))
    foot = min(abs(c) for _, c, y in local if y > 0)          # inner edge of the legs on the ground
    shift = max(0.0, foot - (half_all + 250))
    mb = MeshBuilder()
    world = []
    for along, across, y in local:
        if abs(across) > 2000:                                # legs and the banner ends
            across -= math.copysign(shift, across)
        world.append((ncx + along*nfx + across*nfz, y, ncz + along*nfz - across*nfx))
    mb.verts = [tuple(round(c) for c in v) for v in world]
    mb.uvs = uvs
    mb.prims = [(k, idx, [tuple(c) for c in cols], uv) for k, idx, cols, uv, _ in prims]
    if text:                                              # writing on the banner: readable for arriving cars
        page, x, y, w, h = next(r[1:] for r in sfp.material_table(d)[1] if r[0] == 'START')
        mb.uvs = list(uvs)
        for k, (kind, idx, cols, uv) in enumerate(mb.prims):
            pg, fl, c = uvs[uv]
            a, b, e = (mb.verts[i] for i in idx[:3])
            u, v = [b[i] - a[i] for i in range(3)], [e[i] - a[i] for i in range(3)]
            n = (u[1]*v[2] - u[2]*v[1], u[0]*v[1] - u[1]*v[0])
            if pg == page and all(y <= q[1] <= y + h for q in c[:3]) and n[0]*nfx + n[1]*nfz < 0:
                mb.uvs.append((pg, fl, [(min(255, max(0, 2*x + w - 1 - q[0])), q[1]) for q in c]))
                mb.prims[k] = (kind, idx, cols, len(mb.uvs) - 1)
    return mb.encode()


def place_nodes(d, hide=True, signs=(), H=None):
    """Hide the original scenery under the ground; put the repair signs at `signs` [(x, z)] (up to 2)."""
    signs = dict(zip(('GFX_SKYLT1', 'GFX_SKYLT2'), signs))
    d = bytearray(d)
    _, _, G = sfp.material_table(bytes(d))
    nodes, _ = sfp.scene_nodes(bytes(d), G)
    hidden = 0
    for n in nodes:
        x, y, z = n['pos']
        if hide and n['kind'] == 7 and n['name'].startswith('GFS_') and n['name'] != 'GFS_PHYSIC1':
            struct.pack_into('<iii', d, n['offset'] + 8, x, y + 100000, z)
            hidden += 1
        elif n['name'] in signs:
            sx, sz = signs[n['name']]
            struct.pack_into('<iii', d, n['offset'] + 8, round(sx), y + round(H(sx, sz)), round(sz))
        elif n['name'] in ('GFX_SKYLT1', 'GFX_SKYLT2') and hide:
            struct.pack_into('<iii', d, n['offset'] + 8, x, y + 100000, z)
    if hidden:
        print(f'{hidden} original scenery nodes moved under the ground')
    return bytes(d)


def shrink_physic1(d, rows):
    """Move the original track's GFS_PHYSIC1 walls out of the way.

    They are a copy of the original walls that the game keeps for shots (and maybe the computer
    players), so on a new track they are invisible walls in random places. The quads are shrunk
    64 times in x/z (they stay vertical, with their normals) and put in the grass outside the track."""
    d = bytearray(d)
    _, _, G = sfp.material_table(bytes(d))
    nodes, _ = sfp.scene_nodes(bytes(d), G)
    n = next(n for n in nodes if n['name'] == 'GFS_PHYSIC1')
    h = G + n['mesh']
    nv = struct.unpack_from('<I', d, h + 4)[0]
    for i in range(nv):
        x, y, z = struct.unpack_from('<hhh', d, h + 0x38 + 8 * i)
        struct.pack_into('<hhh', d, h + 0x38 + 8 * i, round(x / 64), y, round(z / 64))
    xs = [p[0] for r in rows for p in (r[0], r[4])]
    zs = [p[1] for r in rows for p in (r[0], r[4])]
    struct.pack_into('<ii', d, n['offset'] + 8, round(max(xs) + GRASS_BORDER / 2), n['pos'][1])
    struct.pack_into('<i', d, n['offset'] + 16, round((min(zs) + max(zs)) / 2))
    return bytes(d)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('sample')
    s.add_argument('out_obj')
    sub.add_parser('folded').add_argument('out_obj')
    sub.add_parser('serpentine').add_argument('out_obj')
    sub.add_parser('spiral').add_argument('out_obj')
    b = sub.add_parser('build')
    b.add_argument('obj')
    b.add_argument('out_dir')
    b.add_argument('--road', type=float, default=3000, help='road width')
    b.add_argument('--margin', type=float, default=700, help='grass strip between road and wall')
    b.add_argument('--step', type=float, default=1500, help='length of one road segment')
    b.add_argument('--gate-spacing', type=float, default=2500)
    b.add_argument('--reverse', action='store_true')
    b.add_argument('--keep-scenery', action='store_true')
    b.add_argument('--no-pit', action='store_true')
    b.add_argument('--pit-length', type=float, default=9000, help='length of the separated pit lane')
    b.add_argument('--pit-width', type=float, default=4200)
    b.add_argument('--pit-exit', type=float, default=RAMP, help='length of the exit widening')
    b.add_argument('--exit-line', type=float, default=0,
                   help='computer players aim this far towards the divider at the last gate in the lane')
    b.add_argument('--pit-at', type=float, default=0.55, help='preferred place, fraction of the lap')
    b.add_argument('--terrain', help='JSON file with hills, water and stones')
    b.add_argument('--template', default=os.path.join(HERE, 'bana_original.sfp'))
    a = ap.parse_args()
    if a.cmd == 'sample':
        sample(a.out_obj)
        return
    if a.cmd == 'folded':
        folded(a.out_obj)
        return

    if a.cmd in ('serpentine', 'spiral'):
        (serpentine if a.cmd == 'serpentine' else spiral)(a.out_obj)
        return

    terrain = Terrain(a.terrain)

    loop = gates.read_centerline(a.obj)
    if a.reverse:
        loop = [loop[0]] + loop[:0:-1]
    centre = gates.resample(loop, a.step)
    half_road, half_all = a.road / 2, a.road / 2 + a.margin
    s_arc, total = arc_lengths(centre)

    # outer side of the loop: right of the driving direction when the loop turns left
    side = -1 if signed_area(centre) > 0 else 1
    if terrain.pits:
        pits = [dict(side=side, width=a.pit_width, length=p['length'], exit=p.get('exit', RAMP),
                     exit_line=p.get('exit_line', 0), entry_line=p.get('entry_line', 0),
                     s0=s_arc[min(range(len(centre)), key=lambda i: math.dist(centre[i], p['at']))])
                for p in terrain.pits]
    elif not a.no_pit:
        pits = [dict(side=side, width=a.pit_width, length=a.pit_length, exit=a.pit_exit, exit_line=a.exit_line,
                     s0=pick_pit(centre, a.pit_length + RAMP + a.pit_exit, a.pit_at))]
    else:
        pits = []
    if len(pits) > len(PIT_ROUTES):
        raise ValueError(f'at most {len(PIT_ROUTES)} pit lanes')
    rows, extra, folds = sections(centre, half_road, half_all, pits)
    if folds:
        print(f'WARNING: {folds} wall edges fold back - a curve is too tight for the track width; '
              f'widen the curve, narrow --road/--margin or move the pit lane (--pit-at)')
    pit_full = [bool(pits) and e >= a.pit_width - 1 for e in extra]
    terrain.place(rows, half_road)

    signs = []
    for pit in pits:
        i0 = min(range(len(centre)), key=lambda i: abs(s_arc[i] - pit['s0'])) - 1
        r0 = rows[i0]
        o = (r0[3][0] - r0[2][0], r0[3][1] - r0[2][1])
        lo = math.hypot(*o)
        signs.append((r0[4][0] + o[0] / lo * 900, r0[4][1] + o[1] / lo * 900))

    os.makedirs(a.out_dir, exist_ok=True)
    gcentre = gates.resample(loop, a.gate_spacing)
    g_arc, _ = arc_lengths(gcentre)
    # no main gate on a pit entry: a car heading into the pit lane would cross it and
    # be put back on the main route (the original branches split right after the branch gate)
    gcentre = [c for c, sg in zip(gcentre, g_arc)
               if not any(p['s0'] < sg < p['s0'] + RAMP + a.gate_spacing / 2 for p in pits)]
    g_arc, _ = arc_lengths(gcentre)
    pit_gates = []
    for pit, route in zip(pits, PIT_ROUTES):
        end = pit['s0'] + RAMP + pit['length'] + pit['exit']
        full = [i for i, f in enumerate(pit_full) if f and pit['s0'] < s_arc[i] < end]
        step_n = max(1, round(a.gate_spacing / (total / len(centre))))
        idx = full[step_n // 2::step_n] or full[len(full) // 2:len(full) // 2 + 1]
        lane = pit['width'] - DIVIDER / 2                  # free width beside the divider island
        pts = []
        for i in idx:
            q, w = divider_sides(rows[i])[1], rows[i][4]
            pts.append(((q[0] + w[0]) / 2, (q[1] + w[1]) / 2, lane - 200))
        pts[0] += (2048 + pit['side'] * LANE_LINE / pts[0][2] * 4096,)
        A = max((k for k, sg in enumerate(g_arc) if sg <= pit['s0']), default=0)
        B = min((k for k, sg in enumerate(g_arc) if sg >= end), default=0)
        if pit['exit_line']:
            pts[-1] = pts[-1][:3] + (2048 + pit['side'] * pit['exit_line'] / pts[-1][2] * 4096,)
        after = pts[1] if len(pts) > 1 else gcentre[B]
        pts.insert(0, entry_gate(rows, extra, pit_full, gcentre[A - 1], gcentre[A], pts[0][:2], after[:2]))
        if pit.get('entry_line'):
            pts[0] = pts[0][:3] + (2048 + pit['side'] * pit['entry_line'] / pts[0][2] * 4096,)
        pit_gates.append(dict(points=pts, width=a.pit_width - 200, after=A, rejoin=B,
                              route=route, repair=len(pts) // 2))
        print('pit gate widths:', [round(p[2]) for p in pts])
        print(f'pit lane: {pit["length"]:.0f} units at {pit["s0"]/total:.0%} of the lap, '
              f'{len(pts)} gates, branches off after gate {A}, rejoins at gate {B}')
    gb = gates.make_gates(gcentre, 2 * half_all - 200, pit_gates)
    open(os.path.join(a.out_dir, 'gate.dat'), 'wb').write(gb)
    d = open(a.template, 'rb').read()
    if terrain.patches:
        d = paint_textures(d)
    if terrain.theme:
        d = christmas.paint(d)
    d = place_nodes(d, hide=not a.keep_scenery, signs=signs, H=terrain.y)
    d = shrink_physic1(d, rows)
    meshes, field = build_visual(rows, extra, pit_full, terrain)
    d = build_physics(d, rows, extra, pit_full, terrain, field)
    items = [(f'GFS_NEW{k}',) + mb.encode() for k, mb in enumerate(meshes)]
    start = gates.gate_frame(gates.read_gates(os.path.join(a.out_dir, 'gate.dat'))[0])
    arch, mesh = start_gate_mesh(open(a.template, 'rb').read(), start, half_all, bool(terrain.theme))
    items.append(('GFS_NEWSTART', (arch[0], arch[1] + round(terrain.y(*start[:2])), arch[2]), mesh))
    replace = None
    if terrain.theme:
        more, replace = decorate(rows, terrain)
        items += more
    d = sfp.add_scene_meshes(d, items, replace=replace)
    sfp.check_pages(d)
    print(f'{len(items)} new visible meshes, {sum(len(m.prims) for m in meshes)} polygons')

    open(os.path.join(a.out_dir, 'bana.sfp'), 'wb').write(d)

    old = gates.gate_frame(gates.read_gates(os.path.join(HERE, 'gate_original.dat'))[0])
    new = gates.gate_frame(gates.read_gates(os.path.join(a.out_dir, 'gate.dat'))[0])
    cp = gates.move_start_grid(open(os.path.join(HERE, 'data_original.cp'), 'rb').read(), old, new)
    open(os.path.join(a.out_dir, 'data.cp'), 'wb').write(cp)
    gates.draw_map(os.path.join(a.out_dir, 'bana.sfp'), os.path.join(a.out_dir, 'gate.dat'),
                   os.path.join(a.out_dir, 'data.cp'), os.path.join(a.out_dir, 'map.png'))
    lap = struct.unpack_from('<h', gb, 1 + 48)[0] * 16
    print(f'{len(gcentre)} main gates, lap {lap} -> {a.out_dir}')


if __name__ == '__main__':
    main()
