"""Reader for Asterix Mega Madness (PC) .sfp scene files.

Reverse engineered from data/Catapu/bana.sfp. See FORMAT.md for the layout.
"""
import struct
import numpy as np

PAGE_SIZE = 256 * 256 * 2          # one 256x256 16-bit texture page
TEX_OFFSET = 0x30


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
        a = np.frombuffer(d[TEX_OFFSET + i*PAGE_SIZE:TEX_OFFSET + (i+1)*PAGE_SIZE], dtype='<u2').reshape(256, 256)
        r = (a & 31) << 3
        g = ((a >> 5) & 31) << 3
        b = ((a >> 10) & 31) << 3
        alpha = np.where(a == 0, 0, 255)
        out.append(np.dstack([r, g, b, alpha]).astype('uint8'))
    return out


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
