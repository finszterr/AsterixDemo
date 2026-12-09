"""Export the static track geometry (GFS_* nodes) of a .sfp file to OBJ + textures + a top-down preview.

usage: py sfp2obj.py <bana.sfp> <output folder>
"""
import os
import sys
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sfp

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
d = open(src, 'rb').read()
npages, regions, G = sfp.material_table(d)
pages = sfp.texture_pages(d, npages)
for i, p in enumerate(pages):
    Image.fromarray(p).save(f'{out}/page{i}.png')
with open(f'{out}/track.mtl', 'w') as m:
    for i in range(npages):
        m.write(f'newmtl page{i}\nmap_Kd page{i}.png\nmap_d page{i}.png\n\n')
    # ground-collision surface types (PHYSICS object); the colours are only for viewing
    for code, rgb in ((11, '0.6 0.5 0.2'), (12, '0.8 0.6 0.3'), (13, '0.2 0.4 0.9'), (14, '0.3 0.7 0.3'),
                      (15, '0.5 0.3 0.1'), (16, '0.1 0.6 0.6'), (20, '0.9 0.1 0.1')):
        m.write(f'newmtl {sfp.SURFACE_NAMES[code]}\nKd {rgb}\nd 0.5\n\n')

nodes, _ = sfp.scene_nodes(d, G)
obj = open(f'{out}/track.obj', 'w')
obj.write('mtllib track.mtl\n')
vb = tb = 1
polys = []
for n in nodes:
    if not n['name'].startswith('GFS_') or n['name'] == 'GFS_PHYSIC1':
        continue
    V, UV, P = sfp.read_mesh(d, G + n['mesh'])
    px, py, pz = n['pos']
    obj.write(f"o {n['name']}\n")
    for x, y, z, _, _ in V:
        obj.write(f'v {(x+px)/100:.3f} {-(y+py)/100:.3f} {(z+pz)/100:.3f}\n')
    for _, _, uvs in UV:
        for u, v in uvs:
            obj.write(f'vt {u/256:.5f} {1-v/256:.5f}\n')
    cur = None
    for kind, idx, cols, uvi, _ in P:
        if kind == 'coll':
            continue
        order = [0, 1, 3, 2] if kind == 'quad' else [0, 1, 2]
        tp, _, uvs = UV[uvi]
        if tp != cur:
            obj.write(f'usemtl page{tp}\n')
            cur = tp
        obj.write('f ' + ' '.join(f'{vb+idx[j]}/{tb+uvi*4+j}' for j in order) + '\n')
        # flat colour for the preview: average texel of the face's texture region * vertex shade
        us = [uvs[j][0] for j in range(len(idx))]
        vs = [uvs[j][1] for j in range(len(idx))]
        reg = pages[tp][min(vs):max(vs)+1, min(us):max(us)+1]
        texels = reg[reg[..., 3] > 0][:, :3]
        col = texels.mean(0) if len(texels) else np.array([128, 128, 128])
        shade = np.mean([[c[0], c[1], c[2]] for c in cols], 0) / 128
        pts = [V[idx[j]] for j in order]
        polys.append((min(p[1] + py for p in pts), [(p[0]+px, p[2]+pz) for p in pts],
                      tuple(int(min(255, c)) for c in col * shade)))
    vb += len(V)
    tb += len(UV) * 4

# ground collision mesh, world coordinates
_, scene_end = sfp.scene_nodes(d, G)
ph = sfp.read_physics(d, sfp.find_physics(d, scene_end))
obj.write('o PHYSICS\n')
for x, y, z in ph['verts']:
    obj.write(f'v {x/100:.3f} {-y/100:.3f} {z/100:.3f}\n')
cur = None
for kind, idx, surf in sfp.physics_faces(ph['tris']):
    mat = sfp.SURFACE_NAMES.get(surf, f'surf{surf}')
    if mat != cur:
        obj.write(f'usemtl {mat}\n')
        cur = mat
    obj.write('f ' + ' '.join(str(vb + i) for i in idx) + '\n')
obj.close()

xs = [p[0] for t in polys for p in t[1]]
zs = [p[1] for t in polys for p in t[1]]
W = 1400
sc = W / (max(xs) - min(xs))
H = int((max(zs) - min(zs)) * sc) + 1
img = Image.new('RGB', (W, H), (15, 15, 25))
dr = ImageDraw.Draw(img)
for _, ps, col in sorted(polys, key=lambda t: -t[0]):     # +y is down: draw the lowest faces first
    dr.polygon([((x - min(xs)) * sc, H - (z - min(zs)) * sc) for x, z in ps], fill=col)
img.save(f'{out}/topdown.png')
print(f'{npages} texture pages, {len(regions)} regions, {len(nodes)} nodes, {len(polys)} polygons -> {out}')
