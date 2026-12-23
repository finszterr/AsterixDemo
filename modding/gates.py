"""Gates (gate.dat) and start grid (data.cp) for the catapult race.

usage:
  py gates.py map <bana.sfp> <gate.dat> <data.cp> <out.png>
        Top-down map with walls, gates, driving direction and start grid.

  py gates.py export <gate.dat> <out.obj>
        Writes the main route of an existing gate.dat as a CENTERLINE polyline
        (plus a GATES object showing every gate, for viewing only). OBJ units, Y up,
        1 unit = 100 game units - the same space as sfp2obj.py's track.obj.

  py gates.py build <centerline.obj> <out_dir> [--width 4000] [--spacing 2500]
                    [--reverse] [--template-cp data.cp]
        Generates gate.dat and data.cp from the CENTERLINE object of an OBJ file.
        CENTERLINE: a closed loop of vertices joined by edges ('l' lines) or a face.
        Its first vertex is on the start/finish line; the race runs towards the
        neighbour that comes first in the file (use --reverse for the other way).
        --width   road width in game units (gate length, edge to edge)
        --spacing distance between gates in game units (0 = one gate per vertex)
        The start grid and the other points of the template data.cp are moved
        rigidly from the template's start gate to the new start gate.

Gate record (64 bytes, file = u8 count + records):
  0-15  zero        16 next   17 prev   18 alternative next   19 alternative prev (0xff = none)
  20-43 i32 x1, y1, z1, x2, y2, z2   gate end points (+y is down; gates sit at y = -400)
  44-55 i16 forward x, forward z (4096 = 1.0, = (-(z2-z1), x2-x1) / width)
        i16 distance from the start / 16 (start gate: lap length / 16)
        i16 width, i16 racing line across the gate (0 = point 1, 4096 = point 2)
        u8 route id (255 = main route), u8 route id of the alternative next gate
  56-63 flags: byte 0 = 1 on the start/finish gate; the others are not understood
        (bytes 2/3 mark branch gates, bytes 4 and 7 vary) and are written as 0.
"""
import argparse
import math
import os
import struct

GATE_Y = -400


# ---------------------------------------------------------------- reading
def read_gates(path):
    g = open(path, 'rb').read()
    gates = []
    for k in range(g[0]):
        r = g[1 + 64*k:65 + 64*k]
        gates.append(dict(next=r[16], prev=r[17], alt_next=r[18], alt_prev=r[19],
                          p=struct.unpack_from('<6i', r, 20), s=struct.unpack_from('<6h', r, 44),
                          flags=r[56:64]))
    return gates


def main_route(gates):
    route = [0]
    while gates[route[-1]]['next'] != 0 and len(route) <= len(gates):
        route.append(gates[route[-1]]['next'])
    return route


def gate_frame(gate):
    """(centre x, centre z, forward x, forward z) of a gate."""
    x1, _, z1, x2, _, z2 = gate['p']
    w = math.hypot(x2 - x1, z2 - z1)
    return (x1 + x2) / 2, (z1 + z2) / 2, -(z2 - z1) / w, (x2 - x1) / w


# ---------------------------------------------------------------- writing
def _gate(c, f, width, gate_y=GATE_Y):
    """Gate record dict at centre c with forward direction f (unnormalised)."""
    L = math.hypot(*f)
    fx, fz = f[0] / L, f[1] / L
    hx, hz = fz * width / 2, -fx * width / 2           # P2 - P1 = (fz, -fx) * width
    p1 = (round(c[0] - hx), gate_y, round(c[1] - hz))
    p2 = (round(c[0] + hx), gate_y, round(c[1] + hz))
    dx, dz = p2[0] - p1[0], p2[2] - p1[2]
    w = math.hypot(dx, dz)
    return dict(p=p1 + p2, fwd=(round(-dz / w * 4096), round(dx / w * 4096)), width=round(w),
                alt_next=0xff, alt_prev=0xff, route=0xff, alt_route=0, flags=bytearray(8))


def make_gates(centre, width, pit=None):
    """centre: closed loop of (x, z) game units, centre[0] = start/finish line.

    pit (optional, or a list of them): a branch route like the original repair lanes:
      dict(points=[(x, z[, width[, racing line 0..4096]]), ...] along the branch, width=...,
           after=index of the main gate
           where it branches off, rejoin=index of the main gate where it joins again,
           route=186, repair=index into points of the repair gate)
    The branch gates get route id `route`; the branch-off gate points to the first one as
    its alternative next gate, the rejoin gate to the last one as its alternative previous.
    Flags as in the original: byte 2 = 1 on the first branch gate, byte 3 = 1 on the repair gate.
    """
    n = len(centre)
    pits = pit if isinstance(pit, list) else [pit] if pit else []
    m = sum(len(p['points']) for p in pits)
    if n < 3 or n + m > 255:
        raise ValueError(f'need 3..255 gates, got {n + m}')
    recs, dist = [], 0
    seglen = [math.dist(centre[i], centre[(i + 1) % n]) for i in range(n)]
    for i, c in enumerate(centre):
        prv, nxt = centre[i - 1], centre[(i + 1) % n]
        r = _gate(c, (nxt[0] - prv[0], nxt[1] - prv[1]), width)
        if i > 0:
            dist += int(seglen[i - 1]) // 16
        r.update(next=(i + 1) % n, prev=(i - 1) % n, dist=dist)
        recs.append(r)
    recs[0]['dist'] = dist + int(seglen[-1]) // 16          # start gate holds the lap length
    recs[0]['flags'][0] = 1
    if recs[0]['dist'] > 32767:
        raise ValueError('track too long: lap length / 16 must fit in 16 bits (max ~524000 game units)')
    first = n
    for pit in pits:
        m = len(pit['points'])
        pts, A, B = pit['points'], pit['after'], pit['rejoin']
        route = pit.get('route', 186)
        widths = [c[2] if len(c) > 2 else pit['width'] for c in pts]
        lines = [c[3] if len(c) > 3 else 2048 for c in pts]
        pts = [tuple(c[:2]) for c in pts]
        chain = [centre[A]] + pts + [centre[B]]
        d = recs[A]['dist']
        for k, c in enumerate(pts):
            prv, nxt = chain[k], chain[k + 2]
            r = _gate(c, (nxt[0] - prv[0], nxt[1] - prv[1]), widths[k])
            d += int(math.dist(chain[k], c)) // 16
            r.update(next=first + k + 1 if k + 1 < m else B, prev=first + k - 1 if k else A, dist=d, route=route,
                     line=round(lines[k]))
            recs.append(r)
        recs[first]['flags'][2] = 1
        recs[first + pit.get('repair', m // 2)]['flags'][3] = 1
        recs[A]['alt_next'], recs[A]['alt_route'] = first, route
        recs[(A - 1) % n]['flags'][4] = 1          # as in the original: 1 on the gate before the branch
        recs[B]['alt_prev'] = first + m - 1
        first += m
    out = bytearray([len(recs)])
    for r in recs:
        rec = bytearray(64)
        rec[16], rec[17], rec[18], rec[19] = r['next'], r['prev'], r['alt_next'], r['alt_prev']
        struct.pack_into('<6i', rec, 20, *r['p'])
        struct.pack_into('<hhhhh', rec, 44, *r['fwd'], r['dist'], r['width'], r.get('line', 2048))
        rec[54], rec[55] = r['route'], r['alt_route']
        rec[56:64] = r['flags']
        out += rec
    return bytes(out)


def move_start_grid(cp, old_frame, new_frame):
    """Move the points of a data.cp rigidly from one start gate frame to another."""
    ocx, ocz, ofx, ofz = old_frame
    ncx, ncz, nfx, nfz = new_frame
    d = bytearray(cp)
    for i in range(d[0]):
        x, y, z = struct.unpack_from('<3i', d, 1 + 12*i)
        # local coordinates: along = forward, across = right-hand side (fz, -fx)
        rx, rz = x - ocx, z - ocz
        along = rx*ofx + rz*ofz
        across = rx*ofz - rz*ofx
        nx = ncx + along*nfx + across*nfz
        nz = ncz + along*nfz - across*nfx
        struct.pack_into('<3i', d, 1 + 12*i, round(nx), y, round(nz))
    return bytes(d)


# ---------------------------------------------------------------- OBJ helpers
def read_centerline(path, name='CENTERLINE'):
    verts, edges, cur, base, total = [], [], None, 0, 0
    for line in open(path, encoding='latin1'):
        tok = line.split()
        if not tok:
            continue
        if tok[0] == 'o':
            cur = ' '.join(tok[1:]).split('.')[0].replace('_Mesh', '')
            base = total
        elif tok[0] == 'v':
            total += 1
            if cur == name:
                verts.append((float(tok[1]) * 100, float(tok[3]) * 100))   # OBJ x, z -> game x, z
        elif tok[0] in ('l', 'f') and cur == name:
            idx = [int(t.split('/')[0]) for t in tok[1:]]
            idx = [(i - 1 if i > 0 else total + i) - base for i in idx]
            loop = idx + [idx[0]] if tok[0] == 'f' else idx
            edges += list(zip(loop, loop[1:]))
    if not verts:
        raise ValueError(f'no {name} object in {path}')
    if not edges:
        return verts                                   # plain vertex order
    nb = {i: [] for i in range(len(verts))}
    for a, b in edges:
        nb[a].append(b)
        nb[b].append(a)
    bad = [i for i, v in nb.items() if len(v) != 2]
    if bad:
        raise ValueError(f'{name} must be one closed loop; vertices {bad[:5]} have {[len(nb[i]) for i in bad[:5]]} edges')
    order, prev = [0], None
    first_edge = next(b if a == 0 else a for a, b in edges if 0 in (a, b))
    nxt = first_edge
    while nxt != 0:
        order.append(nxt)
        a, b = nb[nxt]
        prev, nxt = nxt, (b if a == order[-2] else a)
    if len(order) != len(verts):
        raise ValueError(f'{name} is not a single loop')
    return [verts[i] for i in order]


def resample(loop, spacing):
    """Points every `spacing` units along a closed loop, starting at loop[0]."""
    if spacing <= 0:
        return list(loop)
    pts = loop + [loop[0]]
    total = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    n = max(3, round(total / spacing))
    step = total / n
    out, seg, t0 = [], 0, 0.0
    for k in range(n):
        target = k * step
        while t0 + math.dist(pts[seg], pts[seg + 1]) < target:
            t0 += math.dist(pts[seg], pts[seg + 1])
            seg += 1
        a, b = pts[seg], pts[seg + 1]
        L = math.dist(a, b)
        t = (target - t0) / L if L else 0
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def export_obj(gates, path):
    route = main_route(gates)
    with open(path, 'w') as f:
        f.write('o CENTERLINE\n')
        for k in route:
            cx, cz, _, _ = gate_frame(gates[k])
            f.write(f'v {cx/100:.3f} {-GATE_Y/100:.3f} {cz/100:.3f}\n')
        f.write('l ' + ' '.join(str(i + 1) for i in range(len(route))) + ' 1\n')
        f.write('o GATES\n')
        base = len(route)
        for i, g in enumerate(gates):
            x1, y1, z1, x2, y2, z2 = g['p']
            f.write(f'v {x1/100:.3f} {-y1/100:.3f} {z1/100:.3f}\nv {x2/100:.3f} {-y2/100:.3f} {z2/100:.3f}\n')
            f.write(f'l {base + 2*i + 1} {base + 2*i + 2}\n')
    print(f'{len(route)} main-route gates of {len(gates)} -> {path}')


def draw_map(sfp_path, gate_path, cp_path, out_png, width=1000):
    """Top-down map: collision surfaces, walls (red), gates (yellow, start = green),
    driving direction (white), start grid (cyan) and the other data.cp points (magenta)."""
    import sys
    from PIL import Image, ImageDraw
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sfp
    d = open(sfp_path, 'rb').read()
    _, _, G = sfp.material_table(d)
    _, scene_end = sfp.scene_nodes(d, G)
    ph = sfp.read_physics(d, sfp.find_physics(d, scene_end))
    V = ph['verts']
    gates = read_gates(gate_path)
    cp = open(cp_path, 'rb').read()
    xs = [p[0] for g in gates for p in (g['p'][:3], g['p'][3:])]
    zs = [p[2] for g in gates for p in (g['p'][:3], g['p'][3:])]
    m = 4000
    X0, X1, Z0, Z1 = min(xs) - m, max(xs) + m, min(zs) - m, max(zs) + m
    sc = width / (X1 - X0)
    H = int((Z1 - Z0) * sc)
    P = lambda x, z: ((x - X0) * sc, H - (z - Z0) * sc)
    im = Image.new('RGB', (width, H), (25, 25, 25))
    dr = ImageDraw.Draw(im)
    col = {11: (120, 100, 50), 12: (55, 60, 35), 13: (60, 90, 190), 14: (50, 110, 50), 15: (100, 70, 30), 16: (30, 120, 130),
           17: (190, 225, 240), 18: (240, 140, 30), 19: (170, 120, 200)}
    for t in ph['tris']:
        if t[6] != 20:
            dr.polygon([P(V[i][0], V[i][2]) for i in t[3:6]], fill=col.get(t[6], (90, 90, 90)))
    for t in ph['tris']:
        if t[6] == 20:
            dr.line([P(V[i][0], V[i][2]) for i in t[3:6]], fill=(200, 50, 50), width=2)
    for i, g in enumerate(gates):
        p = g['p']
        dr.line([P(p[0], p[2]), P(p[3], p[5])], fill=(0, 255, 0) if i == 0 else (255, 220, 0), width=3 if i == 0 else 2)
        cx, cz, fx, fz = gate_frame(g)
        if i % 3 == 0:
            a, b = P(cx, cz), P(cx + fx*900, cz + fz*900)
            dr.line([a, b], fill=(255, 255, 255), width=3)
            dr.ellipse((b[0]-4, b[1]-4, b[0]+4, b[1]+4), fill=(255, 255, 255))
    for i in range(cp[0]):
        x, _, z = struct.unpack_from('<3i', cp, 1 + 12*i)
        q = P(x, z)
        dr.ellipse((q[0]-5, q[1]-5, q[0]+5, q[1]+5), fill=(0, 255, 255) if i < 4 else (255, 0, 255))
    im.save(out_png)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    mp = sub.add_parser('map')
    mp.add_argument('sfp')
    mp.add_argument('gate_dat')
    mp.add_argument('data_cp')
    mp.add_argument('out_png')
    e = sub.add_parser('export')
    e.add_argument('gate_dat')
    e.add_argument('out_obj')
    b = sub.add_parser('build')
    b.add_argument('obj')
    b.add_argument('out_dir')
    b.add_argument('--width', type=float, default=4000)
    b.add_argument('--spacing', type=float, default=2500)
    b.add_argument('--reverse', action='store_true')
    here = os.path.dirname(os.path.abspath(__file__))
    b.add_argument('--template-cp', default=os.path.join(here, 'data_original.cp'))
    b.add_argument('--template-gates', default=os.path.join(here, 'gate_original.dat'))
    a = ap.parse_args()

    if a.cmd == 'map':
        draw_map(a.sfp, a.gate_dat, a.data_cp, a.out_png)
        return
    if a.cmd == 'export':
        export_obj(read_gates(a.gate_dat), a.out_obj)
        return

    loop = read_centerline(a.obj)
    if a.reverse:
        loop = [loop[0]] + loop[:0:-1]
    centre = resample(loop, a.spacing)
    gate_bytes = make_gates(centre, a.width)
    os.makedirs(a.out_dir, exist_ok=True)
    open(os.path.join(a.out_dir, 'gate.dat'), 'wb').write(gate_bytes)
    old = gate_frame(read_gates(a.template_gates)[0])
    new = gate_frame(read_gates(os.path.join(a.out_dir, 'gate.dat'))[0])
    cp = move_start_grid(open(a.template_cp, 'rb').read(), old, new)
    open(os.path.join(a.out_dir, 'data.cp'), 'wb').write(cp)
    lap = struct.unpack_from('<h', gate_bytes, 1 + 48)[0] * 16
    print(f'{len(centre)} gates, lap {lap} game units, width {a.width:.0f} -> {a.out_dir}')


if __name__ == '__main__':
    main()
