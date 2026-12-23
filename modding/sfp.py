"""Reader for Asterix Mega Madness (PC) .sfp scene files.

Reverse engineered from data/Catapu/bana.sfp. See FORMAT.md for the layout.
"""
import struct
import numpy as np

PAGE_SIZE = 256 * 256 * 2          # one 256x256 16-bit texture page
TEX_OFFSET = 0x30
PIXEL_OFFSET = 0x30                    # pixels of page 0; every page is a chunk with 12 bytes before
                                       # its pixels: u32 size, u32 3, u32 pixel format
PAGE_FORMAT = 4                        # 16-bit colour


def _names_header_at(d, o):
    """True if a <u32 size><u32 n> header followed by NUL-separated ASCII names starts at o."""
    size, _ = struct.unpack_from('<II', d, o)
    if not (8 <= size < 0x10000) or o + 8 + size > len(d):
        return False
    blob = d[o+8:o+8+size]
    return blob[:4].isalnum() and blob.count(0) >= 4 and all(32 <= c < 127 or c == 0 for c in blob[:64])


def material_table(d):
    """Find the texture pages, the material names and the texture-region table.

    Returns (page_count, regions, geometry_base); each region is (name, page, x, y, w, h).
    The geometry chunk (<u32 size-to-eof><u32 4><u32 ?><u32 5>) follows the regions,
    and its first mesh starts 16 bytes into it; mesh offsets in the scene table are
    relative to that first mesh.
    """
    for k in range(1, 64):
        base = TEX_OFFSET + k * PAGE_SIZE
        for o in range(base, min(base + 0x400, len(d) - 8), 4):
            if _names_header_at(d, o):
                size = struct.unpack_from('<I', d, o)[0]
                names = d[o+8:o+8+size]
                regions = []
                r = o + 8 + size
                while True:
                    no, pg, _, x, y, w, h = struct.unpack_from('<IHHBBBB', d, r)
                    if no >= size or pg >= k:
                        break
                    regions.append((names[no:names.index(b'\0', no)].decode('latin1'), pg, x, y, w, h))
                    r += 12
                return k, regions, r + 16
    raise ValueError('material table not found')


def texture_pages(d, count):
    """Texture pages as RGBA arrays (PS1-style BGR555, value 0 = transparent)."""
    out = []
    for i in range(count):
        a = np.frombuffer(d, '<u2', 256 * 256, PIXEL_OFFSET + i * (PAGE_SIZE + 12)).reshape(256, 256)
        r = (a & 31) << 3
        g = ((a >> 5) & 31) << 3
        b = ((a >> 10) & 31) << 3
        alpha = np.where(a == 0, 0, 255)
        out.append(np.dstack([r, g, b, alpha]).astype('uint8'))
    return out


def check_pages(d):
    """Raise if a texture page has another format than the original: the game would not load it, and
    everything drawn with that page would be invisible."""
    for i in range(material_table(d)[0]):
        f = struct.unpack_from('<I', d, PIXEL_OFFSET - 4 + i * (PAGE_SIZE + 12))[0]
        if f != PAGE_FORMAT:
            raise ValueError(f'texture page {i} is damaged: format {f:#x}')


def read_mesh(d, h):
    """Read a static mesh at absolute offset h. Returns (verts, uv_entries, prims).

    verts: (x, y, z, pad, idx) int16 coordinates, PS1 convention (+y is down)
    uv_entries: (texture_page, flags, [(u, v) x4])
    prims: (kind, vertex_indices, vertex_colours, uv_entry_index, flags)
    """
    nv, nuv, oe, ouv = struct.unpack_from('<IIII', d, h + 4)
    verts = [struct.unpack_from('<hhhBB', d, h + 0x38 + 8*i) for i in range(nv)]
    uvs = []
    for i in range(nuv):
        tp, fl, *c = struct.unpack_from('<HHBBBBBBBB', d, h + ouv + 16*i)
        uvs.append((tp, fl, [(c[0], c[1]), (c[2], c[3]), (c[4], c[5]), (c[6], c[7])]))
    a = struct.unpack_from('<I', d, h + oe + 12)[0]
    ngroups, _, glist = struct.unpack_from('<HHI', d, h + a)
    prims = []
    for g in range(ngroups):
        t, _, _, cnt, p = struct.unpack_from('<BBBBI', d, h + glist + 8*g)
        q = h + p
        for _ in range(cnt):
            if t == 3:      # textured gouraud triangle, 24 bytes
                f, a0, a1, a2 = struct.unpack_from('<HHHH', d, q)
                cols = [d[q+8+4*j:q+11+4*j] for j in range(3)]
                uv = struct.unpack_from('<H', d, q + 20)[0]
                prims.append(('tri', [a0//8, a1//8, a2//8], cols, uv//16, f))
                q += 24
            elif t == 7:    # textured gouraud quad, 28 bytes (PS1 vertex order: 0,1,3,2 around)
                f, a0, a1, a2 = struct.unpack_from('<HHHH', d, q)
                cols = [d[q+8+4*j:q+11+4*j] for j in range(4)]
                a3, uv = struct.unpack_from('<HH', d, q + 24)
                prims.append(('quad', [a0//8, a1//8, a2//8, a3//8], cols, uv//16, f))
                q += 28
            elif t == 5:    # collision triangle, 28 bytes (+12 bytes of neighbour links)
                _, f, a0, a1, a2 = struct.unpack_from('<BBHHH', d, q)
                prims.append(('coll', [a0//8, a1//8, a2//8], None, None, f))
                q += 28
            else:
                raise ValueError('unknown primitive type %d at 0x%x' % (t, q))
    return verts, uvs, prims


def scene_nodes(d, geo_base):
    """Scene node table: placement of every mesh. Returns (nodes, end_offset)."""
    o = d.find(b'GFS_PHYSIC1', geo_base) - 8
    size = struct.unpack_from('<I', d, o)[0]
    names = d[o+8:o+8+size]
    t = o + 8 + size
    nodes = []
    while True:
        r = struct.unpack_from('<IIiiiiiiIIII', d, t)
        if r[8] != 4096 or r[10] >= size:
            break
        nodes.append(dict(kind=r[0], mesh=r[1], pos=r[2:5], rot=r[5:8], a=r[9], b=r[11], offset=t,
                          name=names[r[10]:names.index(b'\0', r[10])].decode('latin1')))
        t += 48
    return nodes, t


# ---------------------------------------------------------------------------
# Ground collision ("physics") chunk: the last chunk of the file, tag 11.
# ---------------------------------------------------------------------------
TRI_FMT = '<hhhHHHHhiBBBB'      # normal xyz (4096 = 1.0), v0 v1 v2, surface, f7, x, e0 e1 e2 e3
SURFACE_NAMES = {11: 'surf11', 12: 'surf12', 13: 'surf13', 14: 'surf14', 15: 'surf15', 16: 'surf16', 20: 'wall'}


def find_physics(d, scene_end):
    """Walk the tagged chunks after the scene node table; return the offset of the tag-11 chunk."""
    o = scene_end
    while o + 8 <= len(d):
        size, tag = struct.unpack_from('<II', d, o)
        if tag == 11:
            return o
        if size == 0:
            break
        o += size
    raise ValueError('physics chunk not found')


def read_physics(d, chunk):
    C = chunk + 8
    offs = struct.unpack_from('<6I', d, C)
    counts = struct.unpack_from('<6I', d, C + 24)
    nt, nv, nn = counts[:3]
    verts = [list(struct.unpack_from('<iii', d, C + offs[1] + 12*i)) for i in range(nv)]
    tris = [list(struct.unpack_from(TRI_FMT, d, C + offs[0] + 24*i)) for i in range(nt)]
    nodes = [struct.unpack_from('<iHH', d, C + offs[2] + 8*i) for i in range(nn)]
    lists = d[C + offs[3]:C + offs[4]]
    return dict(verts=verts, tris=tris, nodes=nodes, lists=lists, offs=offs, counts=counts,
                tail=d[C + offs[4]:chunk + struct.unpack_from('<I', d, chunk)[0]])


def tri_normal(verts, t):
    import math
    a, b, c = (verts[t[3]], verts[t[4]], verts[t[5]])
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    n = [u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0]]
    L = math.sqrt(sum(x*x for x in n)) or 1.0
    return [int(round(x / L * 4096)) for x in n]


def build_kdtree(verts, tris, leaf_size=16, max_depth=10):
    """2D kd-tree over x/z, alternating x, z, x... Left child: < split, right: >= split.
    Node: (split, a, b); leaf: (-1, list_index, 0). Lists: u16 triangle indices ended by 0xffff."""
    nodes, lists = [], []
    ext = []
    for t in tris:
        xs = [verts[t[3+k]][0] for k in range(3)]
        zs = [verts[t[3+k]][2] for k in range(3)]
        ext.append(((min(xs), max(xs)), None, (min(zs), max(zs))))

    def leaf(ids):
        nodes.append((-1, len(lists), 0))
        lists.extend(ids)
        lists.append(0xffff)

    def build(ids, depth):
        ax = 0 if depth % 2 == 0 else 2
        if len(ids) <= leaf_size or depth >= max_depth:
            return leaf(ids)
        cents = sorted((ext[i][ax][0] + ext[i][ax][1]) // 2 for i in ids)
        split = cents[len(cents) // 2]
        if split == -1:
            split = 0
        left = [i for i in ids if ext[i][ax][0] < split]
        right = [i for i in ids if ext[i][ax][1] >= split]
        if len(left) == len(ids) and len(right) == len(ids):
            return leaf(ids)
        me = len(nodes)
        nodes.append(None)
        a = len(nodes); build(left, depth + 1)
        b = len(nodes); build(right, depth + 1)
        nodes[me] = (split, a, b)

    build(list(range(len(tris))), 0)
    if max(lists, default=0) > 0xffff or len(lists) > 0xffff:
        raise ValueError('too many triangles for 16-bit lists')
    return nodes, lists


def write_physics(ph, rebuild_tree, dirty=None):
    """Serialise a physics dict (as from read_physics) into a complete tag-11 chunk.
    Normals are recomputed for the triangle indices in `dirty` (all triangles if None)."""
    verts, tris = ph['verts'], ph['tris']
    for i, t in enumerate(tris):
        if dirty is None or i in dirty:
            t[0:3] = tri_normal(verts, t)
    if rebuild_tree:
        nodes, lists = build_kdtree(verts, tris)
        lists_b = struct.pack(f'<{len(lists)}H', *lists)
        if len(lists_b) % 4:
            lists_b += b'\xff\xff'
    else:
        nodes, lists_b = ph['nodes'], ph['lists']
    body = b''.join(struct.pack(TRI_FMT, *t) for t in tris)
    o_tri = 0x30
    o_v = o_tri + len(body)
    vb = b''.join(struct.pack('<iii', *v) for v in verts)
    o_n = o_v + len(vb)
    nb = b''.join(struct.pack('<iHH', *n) for n in nodes)
    o_l = o_n + len(nb)
    o_e = o_l + len(lists_b)
    counts = (len(tris), len(verts), len(nodes)) + tuple(ph['counts'][3:])
    head = struct.pack('<6I', o_tri, o_v, o_n, o_l, o_e, o_e) + struct.pack('<6I', *counts)
    payload = head + body + vb + nb + lists_b + ph['tail']
    return struct.pack('<II', 8 + len(payload), 11) + payload


# A physics quad [q0, q1, q2, q3] is stored as two triangles:
#   A = (q1, q2, q3) with edge bytes (8, 12, 20)   B = (q3, q0, q1) with edge bytes (20, 16, 8)
# A lone triangle has edge bytes (8, 12, 16).
QUAD_A, QUAD_B, LONE_TRI = (8, 12, 20, 0), (20, 16, 8, 0), (8, 12, 16, 0)


def physics_faces(tris):
    """Group physics triangles back into quads where possible: yields (kind, indices, surface)."""
    i = 0
    while i < len(tris):
        a = tris[i]
        b = tris[i + 1] if i + 1 < len(tris) else None
        if (b and tuple(a[9:13]) == QUAD_A and tuple(b[9:13]) == QUAD_B and b[6] == a[6]
                and b[3] == a[5] and b[5] == a[3]):
            yield 'quad', [b[4], a[3], a[4], a[5]], a[6]
            i += 2
        else:
            yield 'tri', a[3:6], a[6]
            i += 1


def physics_triangles(face):
    """Inverse of physics_faces for one OBJ face: list of (indices, edge bytes)."""
    if len(face) == 4:
        q0, q1, q2, q3 = face
        return [([q1, q2, q3], QUAD_A), ([q3, q0, q1], QUAD_B)]
    return [([face[0], face[k], face[k+1]], LONE_TRI) for k in range(1, len(face) - 1)]


# ---------------------------------------------------------------------------
# Writing new static meshes and scene nodes.
# Geometry chunk (tag 4, runs to end of file) = tag 5 meshes, tag 7 node names,
# tag 6 nodes (48 bytes each), tag 8, 12, 13, 11.
# ---------------------------------------------------------------------------
def encode_mesh(verts, uvs, prims):
    """Static mesh bytes.

    verts: [(x, y, z)] int16 local coordinates (+y down)
    uvs:   [(page, flags, [(u, v) x4])]
    prims: [('quad', [i0, i1, i2, i3], [(r, g, b) x4], uv_index)]  PS1 order: 0,1,3,2 around
           [('tri',  [i0, i1, i2],     [(r, g, b) x3], uv_index)]
    """
    nv, nuv = len(verts), len(uvs)
    if nv > 4095:
        raise ValueError('too many vertices in one mesh')
    ouv = 0x38 + 8 * nv
    oe = ouv + 16 * nuv
    a = oe + 0x18
    groups = []                                   # (type, [prims]) runs of at most 255
    for p in prims:
        t = 7 if p[0] == 'quad' else 3
        if not groups or groups[-1][0] != t or len(groups[-1][1]) == 255:
            groups.append((t, []))
        groups[-1][1].append(p)
    gl = a + 8
    out = bytearray(struct.pack('<BBH13I', 1, nv & 0xff, 0x0800, nv, nuv, oe, ouv, 0, 0x38, 0, ouv,
                                0, 0xffffffff, 0, 0, 0))
    for k, (x, y, z) in enumerate(verts):
        out += struct.pack('<hhhBB', x, y, z, 0, k & 0xff)
    for page, flags, c in uvs:
        out += struct.pack('<HH8B', page, flags, *[v for uv in c for v in uv]) + bytes(4)
    mn = [min(v[k] for v in verts) for k in range(3)]
    mx = [max(v[k] for v in verts) for k in range(3)]
    ctr = [(lo + hi) // 2 for lo, hi in zip(mn, mx)]
    r = max(int(sum((v[k] - ctr[k]) ** 2 for k in range(3)) ** 0.5) + 1 for v in verts)
    out += struct.pack('<IhhhhII', r, *ctr, 0, a, 0) + bytes(4)
    out += struct.pack('<HHI', len(groups), 0, gl)
    p = gl + 8 * len(groups)
    for t, ps in groups:
        out += struct.pack('<BBBBI', t, 0, 0, len(ps), p)
        p += len(ps) * (28 if t == 7 else 24)
    for t, ps in groups:
        for kind, idx, cols, uvi in ps:
            cb = b''.join(bytes(c[:3]) + b'\xff' for c in cols)
            if t == 7:
                out += struct.pack('<4H', 0, idx[0]*8, idx[1]*8, idx[2]*8) + cb + struct.pack('<HH', idx[3]*8, uvi*16)
            else:
                out += struct.pack('<4H', 0, idx[0]*8, idx[1]*8, idx[2]*8) + cb + struct.pack('<HH', uvi*16, 0)
    assert len(out) == p
    return bytes(out)


def _chunk(d, o):
    return struct.unpack_from('<II', d, o)


def add_scene_meshes(d, items, parent='WLD_MAIN', replace=None):
    """Append static meshes as new scene nodes. items: [(name, (x, y, z), mesh_bytes)].

    Names starting with GFX_ become models, which the game can move. replace: {name: mesh_bytes}
    gives existing models a new mesh.

    Nodes are inserted before the last node (WLD_MAIN); only its index changes.
    Faces must be counter-clockwise seen from above in x/z (quads in 0,1,3,2 order),
    like the original ground meshes, or they are culled.
    Returns the new file bytes.
    """
    _, _, G = material_table(d)
    c4 = G - 16
    assert _chunk(d, c4)[1] == 4 and _chunk(d, G - 8)[1] == 5
    c5 = G - 8
    c7 = c5 + _chunk(d, c5)[0]
    c6 = c7 + _chunk(d, c7)[0]
    assert _chunk(d, c7)[1] == 7 and _chunk(d, c6)[1] == 6
    rest = c6 + _chunk(d, c6)[0]
    names = bytearray(d[c7 + 8:c6])
    nodes = bytearray(d[c6 + 8:rest])
    meshes = bytearray(d[c5 + 8:c7])
    pname = names.index(parent.encode() + b'\0')
    new_nodes = []
    for name, mb in (replace or {}).items():
        noff = (b'\0' + names).index(b'\0' + name.encode() + b'\0')
        hits = [o for o in range(0, len(nodes), 48) if struct.unpack_from('<I', nodes, o + 40)[0] == noff]
        if not hits:
            raise ValueError(f'no node {name}')
        for o in hits:
            struct.pack_into('<I', nodes, o + 4, len(meshes))
            nv = struct.unpack_from('<I', mb, 4)[0]
            struct.pack_into('<I', nodes, o + 36, max(int(sum(c * c for c in struct.unpack_from(
                '<hhh', mb, 0x38 + 8*k)) ** 0.5) + 1 for k in range(nv)))
        meshes += mb
    for name, pos, mb in items:
        if (b'\0' + name.encode() + b'\0') in b'\0' + names:
            raise ValueError(f'node name {name} already exists')
        moff = len(meshes)
        meshes += mb
        noff = len(names)
        names += name.encode() + b'\0'
        nv = struct.unpack_from('<I', mb, 4)[0]
        rad = max(int((x*x + y*y + z*z) ** 0.5) + 1
                  for x, y, z in (struct.unpack_from('<hhh', mb, 0x38 + 8*k) for k in range(nv)))
        kind = 0x23 if name.startswith('GFX_') else 7
        new_nodes.append(struct.pack('<IIiiiiiiIIII', kind, moff, *pos, 0, 0, 0, 4096, rad, noff, pname))
    # new nodes go just before the last node (WLD_MAIN closes the world list);
    # chunk 8 refers to nodes by index, but only to nodes before it
    nodes = nodes[:-48] + b''.join(new_nodes) + nodes[-48:]
    while len(names) % 4:
        names += b'\0'
    geo = (struct.pack('<II', len(meshes) + 8, 5) + meshes +
           struct.pack('<II', len(names) + 8, 7) + names +
           struct.pack('<II', len(nodes) + 8, 6) + nodes + d[rest:])
    out = bytearray(d[:c4]) + struct.pack('<II', len(geo) + 8, 4) + geo
    struct.pack_into('<I', out, 0, len(out))
    return bytes(out)
