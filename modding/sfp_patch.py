"""Write changes back into a .sfp track file.

usage:
  py sfp_patch.py <in.sfp> <out.sfp> [--obj edited.obj] [--move NAME DX DY DZ]...

  --obj   reads an OBJ exported by sfp2obj.py (or re-exported from Blender with the
          same object names):
            GFS_* objects  visible track pieces. Only vertex positions are written back,
                           so the vertex count must stay the same.
            PHYSICS        ground collision mesh (world coordinates). Vertices may be
                           moved freely. Faces may also be added or deleted; the
                           material of a face sets its surface type (surf11..surf16, wall).
  --move  shifts a whole scene node (e.g. GFS_BRIDGE) by DX DY DZ game units after
          the OBJ is applied. It does not move the collision mesh.

Game units: 100 = 1 OBJ unit; +Y in the OBJ / in Blender is up (the game uses +y down).
"""
import argparse
import collections
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sfp

INT16 = (-32768, 32767)
MAT_TO_SURFACE = {v: k for k, v in sfp.SURFACE_NAMES.items()}


def read_obj(path):
    """{object name: {'v': [(x, y, z)], 'f': [(mat, [local indices])]}} from an OBJ file."""
    objs, cur, mat, nverts, base = {}, None, None, 0, 0
    for line in open(path, encoding='latin1'):
        if line.startswith('o '):
            name = re.sub(r'(\.\d{3}|_Mesh)$', '', line[2:].strip())    # Blender suffixes
            cur = objs.setdefault(name, {'v': [], 'f': [], 'base': nverts})
        elif line.startswith('v ') and cur is not None:
            cur['v'].append(tuple(map(float, line.split()[1:4])))
            nverts += 1
        elif line.startswith('usemtl '):
            mat = line.split()[1]
        elif line.startswith('f ') and cur is not None:
            idx = []
            for tok in line.split()[1:]:
                i = int(tok.split('/')[0])
                idx.append((i - 1 if i > 0 else nverts + i) - cur['base'])
            cur['f'].append((mat, idx))
    return objs


def to_i16(v, what):
    r = int(round(v))
    if not INT16[0] <= r <= INT16[1]:
        raise ValueError(f'{what}: {r} does not fit in 16 bits (vertices must stay within +-327 OBJ units of the node origin)')
    return r


def patch_visual(d, G, by_name, objs):
    changed = 0
    for name, o in objs.items():
        n = by_name.get(name)
        if not n or not name.startswith('GFS_') or name == 'GFS_PHYSIC1':
            continue
        h = G + n['mesh']
        nv = struct.unpack_from('<I', d, h + 4)[0]
        if nv != len(o['v']):
            print(f'skipped {name}: vertex count changed ({nv} -> {len(o["v"])})')
            continue
        px, py, pz = n['pos']
        for i, (x, y, z) in enumerate(o['v']):
            new = (to_i16(x*100 - px, name), to_i16(-y*100 - py, name), to_i16(z*100 - pz, name))
            if struct.unpack_from('<hhh', d, h + 0x38 + 8*i) != new:
                changed += 1
            struct.pack_into('<hhh', d, h + 0x38 + 8*i, *new)
    print(f'visual: {changed} vertices changed')


def patch_physics(d, chunk, o):
    ph = sfp.read_physics(bytes(d), chunk)
    old_v, old_t = ph['verts'], ph['tris']
    new_v = [[int(round(x*100)), int(round(-y*100)), int(round(z*100))] for x, y, z in o['v']]
    tris_in = []                                         # (material, indices, edge bytes)
    for mat, idx in o['f']:
        for tri, edges in sfp.physics_triangles(idx):
            tris_in.append((mat, tri, edges))

    same_topology = (len(new_v) == len(old_v) and len(tris_in) == len(old_t) and
                     all(t[3:6] == idx for t, (_, idx, _) in zip(old_t, tris_in)))
    if same_topology:
        moved = {i for i, (a, b) in enumerate(zip(old_v, new_v)) if a != b}
        dirty = {i for i, t in enumerate(old_t) if moved & set(t[3:6])}
        xz_changed = any(old_v[i][0] != new_v[i][0] or old_v[i][2] != new_v[i][2] for i in moved)
        for t, (mat, _, _) in zip(old_t, tris_in):
            t[6] = MAT_TO_SURFACE.get(mat, t[6])
        ph['verts'] = new_v
        print(f'physics: {len(moved)} vertices moved, {len(dirty)} triangles updated, '
              f'search tree {"rebuilt" if xz_changed else "kept"}')
        return sfp.write_physics(ph, rebuild_tree=xz_changed, dirty=dirty)

    # new topology: per-surface default for the field whose meaning is still unknown (f7);
    # the i32 field is 0 on almost every original triangle
    by_surf = collections.defaultdict(collections.Counter)
    for t in old_t:
        by_surf[t[6]][t[7]] += 1
    f7_default = {surf: c.most_common(1)[0][0] for surf, c in by_surf.items()}
    tris = []
    for mat, idx, edges in tris_in:
        surf = MAT_TO_SURFACE.get(mat, 12)
        tris.append([0, 0, 0, *idx, surf, f7_default.get(surf, f7_default[12]), 0, *edges])
    ph['verts'], ph['tris'] = new_v, tris
    print(f'physics: new mesh with {len(new_v)} vertices, {len(tris)} triangles, search tree rebuilt')
    return sfp.write_physics(ph, rebuild_tree=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--move', nargs=4, action='append', default=[], metavar=('NAME', 'DX', 'DY', 'DZ'))
    ap.add_argument('--obj')
    args = ap.parse_args()

    d = bytearray(open(args.src, 'rb').read())
    _, _, G = sfp.material_table(bytes(d))
    nodes, scene_end = sfp.scene_nodes(bytes(d), G)
    by_name = {n['name']: n for n in nodes}

    # OBJ first: its coordinates are relative to the node positions it was exported with
    if args.obj:
        objs = read_obj(args.obj)
        patch_visual(d, G, by_name, objs)
        if 'PHYSICS' in objs:
            chunk = sfp.find_physics(bytes(d), scene_end)
            old_size = struct.unpack_from('<I', d, chunk)[0]
            if chunk + old_size != len(d):
                raise ValueError('physics chunk is not the last chunk; cannot resize')
            d = d[:chunk] + patch_physics(d, chunk, objs['PHYSICS'])
            struct.pack_into('<I', d, 0, len(d))                   # file size
            struct.pack_into('<I', d, G - 16, len(d) - (G - 16))   # geometry chunk: size to end of file

    for name, dx, dy, dz in args.move:
        n = by_name[name]
        x, y, z = n['pos']
        new = (x + int(dx), y - int(dy), z + int(dz))     # game +y is down
        struct.pack_into('<iii', d, n['offset'] + 8, *new)
        n['pos'] = new
        print(f'moved {name}: {(x, y, z)} -> {new}')

    open(args.dst, 'wb').write(d)
    print('written', args.dst)


if __name__ == '__main__':
    main()
