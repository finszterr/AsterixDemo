# Asterix Mega Madness (PC) – `.sfp` track file format

Reverse engineered from `data/Catapu/bana.sfp` (catapult race). The game is a PS1 port:
16-bit integer coordinates, BGR555 textures, Gouraud-shaded (vertex-coloured) polygons.
All values are little-endian.

The game always loads `data\catapu\bana.sfp`, `data.cp`, `gate.dat` and `var.asc`
(`data\%s\...`, where `%s` is the mini-game's folder).

## File layout

| Offset | Content |
|---|---|
| `0x00` | `u32` file size, `u32` 1, `u32`, `u32`, then a 2001 timestamp and a few unknown fields |
| `0x30` | **Texture pages**: N × 256×256 pixels, 16 bits/pixel (BGR555, `0x0000` = transparent, bit 15 = PS1 STP). Catapu: 11 pages. Every page is a chunk: `u32 size, u32 3, u32 pixel format` (4), then the pixels, which start at `0x30 + k * (0x20000 + 12)`. With another format the game skips the page and everything drawn with it is invisible (`sfp.check_pages`) |
| after the pages | a little zero padding, then the **material name table**: `u32 size`, `u32 ?`, NUL-separated names (`GROUND1`, `WATER`, `BRO2`, `STAKET2`…) |
| next | **Texture regions**, 12 bytes each: `u32 name offset, u16 page, u16 index on the page, u8 x, u8 y, u8 w, u8 h` (Catapu: 142) |
| next | **Geometry chunk** (tag 4, runs to the end of the file), containing the tagged chunks below |

Geometry chunk contents, each `u32 size (header included), u32 tag`:

| Tag | Content |
|---|---|
| 5 | static meshes, one after another. Mesh offsets in the scene nodes are relative to the start of this chunk's data (Catapu: `0x160d38`) |
| 7 | node names, NUL-separated (`GFS_*` = static track part, `GFX_*` = model/effect, `NUL_*` = attachment point, `WLD_*` = group) |
| 6 | scene nodes, 48 bytes each (Catapu: 127), see below |
| 8 | 120 × 44 bytes, refers to nodes by index (at most 119), e.g. the water animation of `GFS_WATER3–8` |
| 12, 13 | animations (`ANM_ASTERIX_BLINK`, `ANM_FLOD…`) |
| 11 | ground collision, always last (so it can be resized) |

When a chunk changes size, update the file size at offset 0 and the size of the tag 4 chunk.

## Static mesh (header `01 nn 00 08`)

```
+0x00 u8 1, u8 vertex count (truncated), u16 0x0800
+0x04 u32 nv        number of vertices
+0x08 u32 nuv       number of UV entries
+0x0C u32 oe        offset of the bounds / primitive group header
+0x10 u32 ouv       = 0x38 + nv*8
+0x14 0, 0x38 (vertex offset), 0, ouv, 0, 0xffffffff, 0, 0, 0
+0x38 vertices: nv × { i16 x, i16 y, i16 z, u8 0, u8 index & 0xff }   (+y = down)
ouv:  UV entries, 16 bytes: { u16 texture page, u16 flags, 4×(u8 u, u8 v), 4 bytes (0 or 00 00 80 00) }
oe:   u32 radius, i16 centre x, y, z, i16 0, u32 group header offset (= oe + 0x18), u32 0, 4 bytes 0
group header: { u16 group count, u16 flags, u32 offset of the group list }
group list:   8 bytes per group { u8 type, u8 subtype, u8 flags, u8 count, u32 offset }
```

Vertex and UV references are **byte offsets**: vertex index = value / 8, UV index = value / 16.

Primitive types:

| Type | Size | Layout |
|---|---|---|
| 3 – textured triangle | 24 B | `u16 flags, u16 v0, v1, v2, 3× RGB+0xff vertex colour, u16 uv, u16 0` |
| 7 – textured quad | 28 B | `u16 flags, u16 v0, v1, v2, 4× RGB+0xff vertex colour, u16 v3, u16 uv` (PS1 order: 0-1-3-2 around) |
| 5 – collision triangle | 28 B | `u8 0, u8 flags (0x14), u16 v0, v1, v2, 12 B neighbour links, u32 ?` (only in the `GFS_PHYSIC1` mesh) |

Vertex colour `0x80` = neutral (1.0) brightness.

The first byte of the header is the number of parts: `GFS_GROUND` of the food feast has 2, with one
24-byte bounds entry each at `oe`. `sfp.read_mesh` reads the first part only. Primitive type 15 (food
feast) is a quad like type 7 with a second UV entry, 32 bytes. The game draws scenes with a depth buffer.

Character models (Asterix, Obelix etc.) use a `01 nn mm 09` variant with u16 fields, bones and
normals; not decoded yet (not needed for tracks).

### Writing new meshes (verified in game)

- `sfp.encode_mesh` writes the layout above; re-encoding `GFS_START` gives the same bytes except
  for the bounding sphere and one group flag.
- `sfp.add_scene_meshes` appends meshes to tag 5, names to tag 7 and inserts the nodes **before
  `WLD_MAIN`** (the last node), so only its index changes; nothing refers to it by index.
- Faces must have the same winding as the original ground (counter-clockwise seen from above in
  x/z, quads in 0-1-3-2 order), or the game culls them.
- The engine sorts polygons by depth (PS1 ordering table style). Overlapping ground polygons
  (e.g. grass under the road) show through each other; the original ground polygons are ~1700
  units and never overlap, so new ground must not overlap either.

## Scene node (48 bytes)

```
u32 kind      7 = static track part (GFS_), 0x23/0x20023 = model (GFX_), 0x24 = NUL attachment point, 1 = group
u32 mesh      mesh offset relative to the geometry base (0xffffffff = none)
i32 x, y, z   position (same units as the vertices)
i32 rx,ry,rz  rotation (4096 = 360°?); all 0 on track parts
u32 4096      scale (1.0 in fixed point)
u32 radius    of the mesh around the node origin
u32 name      offset in the tag 7 names
u32 parent    name offset of the parent node (WLD_MAIN), 0xffffffff = none
```

The track's `GFS_*` parts: `GROUND1–7` (road and ground), `ENV1–10` (surroundings), `BRIDGE`,
`WATER3–8`, `YTERFLODFARAV*` (river), `KULLIS1–4` and `YTRE1–4` (backdrop, border), `START`,
`STOP1–2`, `PHYSIC1` (collision mesh).

## Ground collision (the last chunk, tag 11)

```
+0x00 6× u32 offset: triangles (0x30), vertices, tree nodes, lists, end, end
+0x18 6× u32 count:  triangles, vertices, nodes, 1, 0, 0
triangle, 24 B:  i16 nx, ny, nz (normalised cross product (v1-v0)x(v2-v0), 4096 = 1.0),
                 u16 v0, v1, v2, u16 surface, i16 f7, i32 x, u8 ×4 edge bytes
                 f7: always -32 on walls, varies on the ground (meaning unknown)
                 x: almost always 0
                 edge bytes: quad [q0,q1,q2,q3] = A (q1,q2,q3) + B (q3,q0,q1);
                 A: 8,12,20,0  B: 20,16,8,0  single triangle: 8,12,16,0
vertex, 12 B:    i32 x, y, z  (world coordinates, +y down)
tree node, 8 B:  i32 split, u16 left, u16 right; leaf: split = -1, left = list index
                 2D kd-tree: alternating x, z, x… by depth; left: < split, right: >= split
lists:           u16 triangle indices, terminated by 0xffff
```

Surface types: 11 = road, 12 = grass / terrain, 13 = bridge planks, 14 = green patch (grass?),
15 = mud, 16 = water, 20 = wall (vertical barrier). Added by the exe patch `track_surfaces`:
17 = ice (turning gets stronger and stronger), 18 = speed strip (2.5 s of speed potion), 19 = jump
(0.9 s in the air, ~4400 units at full speed; no collisions with rocks and barrels meanwhile).
Floor normals point up (ny < 0); wall normals point away from the road.

### Verified by in-game tests (catapult race)

- **Walls come from the wall triangles of the tag 11 chunk.** Removing them lets the catapult drive
  through the fence; adding new ones stops it. A new wall works if it is like the original ones:
  a vertical quad (with A/B edge bytes) that **reaches below the ground** (the originals run from
  y = +1559 up to -180…-1579). A wall starting at ground level (y = 0) did not stop the catapult.
- **Hills**: with the exe patch `hills` the cars, shadows, dust and scattered rocks of custom tracks
  follow the collision floor (surfaces other than 20) and the cars tilt with the slope. The main part of a
  catapult is only moved sideways (0x412757); its height was set in slides and jumps alone, so
  that call is patched too. The floor must be split like the visible road, or cars sink in on crests. Wall tests
  still use y = 0 for cars. Slopes up to ~17 % are used in `Brook Hollow`.
- **Water**: 14 (the original puddles) slows the wheels like grass and splashes: use it for fords.
  16 (the original river) swallows shots with a splash but does not slow cars: use it for ponds.
- **Visible ground at the height of the floor**: oil slicks and shadows lie at y = 0 of the floor. With
  the road drawn 15 units higher they sank into the sand. An oil slick is a flat 1200 x 1200 plate,
  so `track_surfaces` also tilts it with the slope.
- **Without the patch the game ignores height**: the catapult moves in a plane. The whole drivable surface of the
  original track is at y ≈ 0 (the bridge too); the catapult drove through raised ground.
- The `GFS_PHYSIC1` mesh (129 vertical quads, a copy of the walls offset by the node position)
  and the gates in `gate.dat` do **not** bound the track: moving/narrowing them changed nothing.
  On a new track, shots bounced off invisible walls (also above the low pit fence): most likely
  `GFS_PHYSIC1`, which still had the original track's layout. `trackgen.py` shrinks it 64 times in
  x/z and moves it into the grass outside the track.
- A rebuilt search tree with more triangles (1229) / nodes (789) loads fine.

## Related files

- `data.cp` (233 B): `u8 8`, then 8 × (i32 x, y, z): the first 4 are the start grid (where the 4
  catapults start), the role of the other 4 is unknown (y = -1600). Then 8 × 8 bytes of per-point
  flags and an 8 × 9 byte link table. The generators keep these and move all 8 points together to
  the new start gate.
- `gate.dat` (3905 B): `u8 count` (61), then count × 64-byte gates:
  ```
  0-15  zero           16 next   17 previous   18 alternative next   19 alternative previous (0xff = none)
  20-43 i32 x1, y1, z1, x2, y2, z2   the gate's two end points (y = -400)
  44-55 i16 forward x, forward z   = (-(z2-z1), x2-x1) / width * 4096
        i16 distance from the start / 16 (rounded down per segment; on the start gate: lap length / 16)
        i16 width,  i16 racing line across the gate (0 = point 1, 4096 = point 2, 2048 = middle)
        u8 route id (255 = main route), u8 route id of the alternative next gate
  56-63 flags: byte 0 = 1 on the start/finish gate; byte 2 = 1 on the first gate of a branch;
        byte 3 = 1 on one gate in the middle of a branch; byte 4 = 1 one or two gates before a
        branch (other values 2, 3, 6, 7 on other gates); byte 7 unknown
  ```
  The gates cross the road and follow the track in order (with branches). They drive lap counting,
  "WRONG WAY" and the computer players; they do not bound the track.
  **Verified in game:** with the 39 gates generated by `gates.py` (no branches) lap counting, the
  start grid and the computer players all work. A gate must not reach across onto another,
  nearby part of the road.
- `var.asc`: text rule settings (laps, damage, repair times, …), free to edit.

## Repair lane (pit lane)

- On the original track both repair signs (`GFX_SKYLT1/2`) stand at a branch of the gates
  (routes 186 and 121). Branch: the main gate's alternative next gate is the first branch gate
  (byte 18, byte 55 = route), the main gate where it rejoins has the last branch gate as its
  alternative previous gate; the branch gates carry the route in byte 54; the first branch gate has
  flag byte 2 = 1, a middle one flag byte 3 = 1 (probably the repair spot).
- **Verified in game:** a generated pit lane built this way repairs the catapult.
- No main gate may stand on the pit entry: a car heading into the pit lane that crosses it is put
  back on the main route (the original branches split right after the branch gate).
- Back-to-back walls on one line (normals both ways) did **not** stop the catapult. The original
  track separates lanes with islands 500-900 units thick whose walls face into the island;
  `trackgen.py` builds the pit divider like that (600 units).
- Walls and height, from the code (0x420fe0 moves a circle, 0x420da0 picks the wall edges): an edge
  whose end points are both below the object's own y is skipped. Cars are tested at y = 0, shots at
  their current height. A shot leaves at ~5000 units/s (plus the car's speed) forward and 1200 up,
  gravity is 4000 (0x41d360, 0x418130), so it lands after ~5000 units and is lower than 450 for
  the last part: walls ending at the fence top (-450) stopped shots fired from further away.
  `trackgen.py` ends all walls at y = -100: cars are held, flying shots pass. Shots that have
  landed roll at y = 0 and hit every wall, whatever its height, so the exe patch
  `shots_through_walls` lets thrown projectiles ignore walls until they stop (custom tracks only;
  checked by running the exe's own collision code on the track in an emulator, not in game).
- The computer players (0x41d440, 0x41d800) aim at a random point within +-512/4096 of the next
  gate's width around its racing line, steer at a limited rate and never brake for a turn; a
  damaged one takes the alternative next gate when that has flag byte 2. In the bend after the
  entry gate they slid into the outer fence. `trackgen.py` now makes the lane 4200 wide with 5500
  long ramps, and the first lane gate's racing line lies 650 towards the divider. `npc_sim.py`
  compares layouts. `entry_gate` picks the entry point with the gentlest turns that keeps ~1200
  units from the walls; the exit ramp needs no gate.
- The start/finish arch is the `GFS_START` mesh; `trackgen.py` copies it onto the new start line
  (its scene node position alone cannot rotate it) and hides the original.

## Tools

- `sfp.py` – reader/writer library
- `sfp2obj.py <bana.sfp> <folder>` – exports OBJ + MTL + texture pages (PNG) + a top-down preview.
  Importable in Blender (Y up, 1 unit = 100 game units).
- `sfp_patch.py <in.sfp> <out.sfp> [--obj edited.obj] [--move NAME DX DY DZ]` – writes back the
  vertex positions of the `GFS_*` objects (same vertex count), the `PHYSICS` object (ground
  collision, freely editable, new faces too; the face material gives the surface type) and moves
  track parts. Writing back the exported OBJ gives a byte-identical file.
- `gates.py` – gates and start grid:
  - `export <gate.dat> <out.obj>`: the main route's centre line (`CENTERLINE`) and all gates (`GATES`) as OBJ
  - `build <track.obj> <folder> [--width 4000] [--spacing 2500] [--reverse]`: `gate.dat` + `data.cp`
    from a closed `CENTERLINE` (first point = start line); the start grid comes from `data_original.cp`
  - `map <bana.sfp> <gate.dat> <data.cp> <out.png>`: top-down map with walls, gates and start grid
- `trackgen.py` – a complete new track from a centre line, with pit lane (see the top of the file):
  `sample <out.obj>`, `build <centerline.obj> <folder>`.
- `tracks/<name>/var.asc` (optional) – race settings of one track: number of rocks, barrels and hay
  bales (at most 80 together with the exe patch `more_objects`, 40 without it), laps, friction... Copy `data/Catapu/var.asc` and change the numbers.
  Oil barrels leave an oil slick, jewel barrels release money bags and speed potions. Needs the exe
  patch `track_settings`; `track_selector.pyw --install` copies the file.
- `designs/<track>/` – sources of a track (centre line, terrain). Brook Hollow is built with
  `py trackgen.py build "designs/Brook Hollow/centerline.obj" "../tracks/Brook Hollow" --terrain
  "designs/Brook Hollow/terrain.json" --pit-length 5500 --pit-at 0.6 --pit-exit 8000 --exit-line 500`
  (centre line: `py trackgen.py folded <out.obj>`). The oncoming lane lies 5200 beside yours, within
  range of a shot.
  Timber Twist: `py trackgen.py build "designs/Timber Twist/centerline.obj" "../tracks/Timber Twist"
  --terrain "designs/Timber Twist/terrain.json" --road 3200 --margin 650` (centre line: `serpentine`);
  four lanes side by side with only low logs between them, two pit lanes (routes 186 and 121), ice,
  speed strips, mud and a jump over a pool, all from the terrain file.
  Bejgli Rush: `py trackgen.py build "designs/Bejgli Rush/centerline.obj" "../tracks/Bejgli Rush"
  --terrain "designs/Bejgli Rush/terrain.json" --road 3200 --margin 650 --pit-width 3400` (centre line: `spiral`, a
  slice of bejgli: in along one arm, out between its turns, low logs between them). `"theme":
  "christmas"` repaints the textures and adds firs, snowmen, sleigh, snow and items (`christmas.py`);
  the items need the exe patch `track_items`.
  Menhir Meadows: `py trackgen.py build "designs/Menhir Meadows/centerline.obj" "../tracks/Menhir Meadows"`.
- `christmas_feast.py` – builds the Christmas menu of the food feast (`data/Eating/xmas.sfp`, `xmas.asc`)
  from the original `bana.sfp` and `var.asc`: textures, dishes, snow. Needs the exe patch `food_menu`.
- `items_asm.py` - source of that patch; running it writes `items_code.py` (needs the package
  keystone-engine; applying the patch does not).
- `npc_sim.py <track folder>` – rough simulation of the computer drivers through the pit lanes and
  around the main route.
- `../track_selector.pyw` – picks one of the `../tracks/<name>/` folders (bana.sfp, gate.dat,
  data.cp, map.png), copies it into `data/Catapu` and starts the game. New track:
  `trackgen.py build ... "../tracks/<name>"`.

## Executable patches (`exe_patch.py`)

`py exe_patch.py apply|revert|status <asterixpc.exe>`; every patch checks the original bytes first.

- **Two players without a joystick:** the menus compute the selectable player count as
  `(joystick count > 0) + 1` (0x437269, 0x439606). Patched to always allow two players. Without a
  joystick both pads are keyboard pads (pad device GUID in the config at +0x21c / +0x22c is zero).
- **Keyboard schemes:** three schemes of 14 DirectInput scan codes at 0x473548 + 56*n, in
  PlayStation pad order (up, down, left, right, triangle, cross, square, circle, R1, R2, L1, L2,
  start, select; start/select always come from scheme 0: P, Space). Each player picks a scheme
  0..2 in CONFIGURE CONTROLS (config word +0x212 + 2*player); `controlSetting1..4` in `var.asc`
  are read but never used. Originally all three moved with the arrows. The patch copies a new
  table (`SCHEMES` in `exe_patch.py`) at the end of inpInit, so every scheme has its own keys:
  0 arrows + K/I/L/O, 1 WASD + E/Q/R/F, 2 numpad 8/4/2/6 + num0/num9/num7/num3.
  Menus: cross confirms, triangle goes back; the pause menu belongs to player 1 (pad 0 is checked
  first for start). Enter/Space and Esc/Backspace also confirm/go back while `[0x4735f4]` is 1 or 2.
- **Key labels:** key icons show one character from keyLabel (0x44e490, ToAsciiEx of the scan
  code). It only looked at the face buttons and had labels for numpad 8/2/4/6 only, so other keys
  were empty and WASD showed arrows. Patched: every button is looked up, numpad keys get labels
  from a table at 0x45f880, and labelled directions are drawn as key icons (0x4269a0 -> 0x45f980).
- **Track select:** the demo's main menu (builder 0x43e2e0, page 0) lists the events; CATAPULT
  CHASE is item 0 (event 6). The race loads `data\catapu\bana.sfp`, `data.cp` and `gate.dat`
  (strings at 0x463c58, 0x463c44, 0x463d64, in writable .data). The patch reads `data\catap.txt`
  (line N = name of track N; 0 = `data\catapu`, 1..9 = `data\catapN`), lets left/right on the
  menu item pick a track, shows it in the item text and rewrites the folder character of the
  three paths. `track_selector.pyw` installs `tracks/Original` into `data/Catapu` and the other
  tracks into `data/Catap1..9`.
- **Race cameras:** the catapult race keeps the human player count at 0x480e54 (0x4815b0 = more
  than one). 0x414170(index, x0, y0, x1, y1) makes a camera for a rect in 512x256 PS units;
  2 players get the left/right halves (0x481648 != 0) or top/bottom halves. The view struct
  (camera +0x1c) holds the projection distance at +0x2c (1 player 0x1af4, 2 players 0x1770) and
  the horizontal / vertical projection scales at +0x30 / +0x32 (4.12 fixed point). Per-event
  function tables: frame 0x464c2c + 4*event (race 0x414770), exit 0x464c74 + 4*event (0x417020).
  The dual_screen patch and `play_dual_screen.pyw` use this for two displays.
- Keyboard state: DirectInput buffer at 0x472198 (previous frame 0x472298); pads at 0x472fb0,
  72 bytes each (type word: 2 = keyboard, 3 = joystick), mapped to button bits at 0x44e175.
- **Shots through walls:** the two wall tests of projectiles (0x421584, 0x4186c4 -> 0x420fe0) go
  through a check at 0x45ff00: on custom tracks a thrown projectile (thrower at +0x7c of its
  record, 0 again once it stops) hits no wall. Rocks pushed by a car still bounce.
- **Second keyboard pad:** the pad reader skipped player 2 when both pads had the same type, so
  only one keyboard pad got input; that jump (0x44e1c5) is NOPed.
- **Distinct keyboard schemes:** CONFIGURE CONTROLS (0x430080) changes each player's scheme with
  that player's own pad, but both started on scheme 0 (arrows), so they always moved together. A
  routine in the zero tail of .text (0x45f720, hooked at 0x43021c) keeps the two schemes different
  while both pads are keyboards. String IDs: 0x2800000 + group*0x400 + index in `english.lng`.
- **Items (`track_items`):** code in the zero space after .reloc (0x4a1250, section enlarged and
  made executable), called at the race reset (0x4140cd), every frame (0x414a11) and at both throws
  (0x41c9ff, 0x41ca87). It looks for scene nodes by name and does nothing for those it does not find:
  `GFX_ITEMA0..7` bejgli: for 15 s every shot sends four walnuts along (8 and 16 degrees to both sides);
  `GFX_ITEMB0..7` star: shots fly 1.75 times as fast for 15 s;
  `GFX_ITEMC0..7` surprise gift, one of: speed potion, shield, scatter shots, power shots, the
  driver's own catapult hops up high, all other catapults spin around;
  `GFX_SLEIGH` flies circles (radius 9000, 36 s) and drops a money bag or potion every 15 s;
  `GFX_SNOW0..3` / `4..7` snow around player 1 / 2 (tiles of 8192 x 8192 that repeat every 1024 in
  height). A collected item floats above the catapult, and is back in its place 6 s after its effect
  has ended. Computer players collect them too.
- **Food feast menu (`food_menu`):** left/right on FOOD FEAST (main menu, item 1) switches between
  ORIGINAL and CHRISTMAS. The code is at 0x4a1980, called from the menu text (0x43e382), the menu
  input (0x4398d3), the settings (0x40f63e) and the list of dishes (0x40d95a). For CHRISTMAS the scene
  path becomes `data\eating\xmas.sfp` (same length as `bana.sfp`), the settings come from
  `data\eating\xmas.asc`, and only the 11 dishes of `christmas_feast.MENU` are served.
- **Thrust and catch-up (`player_catch_up`):** thrust is the first word of the car's second block. The
  computer (0x41d574) gets 250 + (d - own) / 16, limited to 200..400, minus 25, where d is the race
  distance (car +0x19c, in 16 units) of the player, or the average of both players (0x47df10). The
  player's thrust is limited at 0x415646, originally to 220; the patch calls 0x4a1ba0 there, which
  makes the limit 220 + (leader's distance - own) / 16, at most 375.
- **Online race (`online_race`):** `../play_online.pyw` (window), `../net_race.py` (network) and
  `net_asm.py` (source of the patch, writes `net_code.py`). Lockstep: every computer computes the
  whole race and gets the same controls for the same frame.
  - The race uses whole numbers, one random number generator (seed at 0x46c734) and the frame time at
    0x47deb0; online that is always 3072 (30 ms). Four things depended on the computer and are cut
    off: the random numbers used by the picture, the camera (steering is sent as a direction on the
    ground), effects that were only made for objects in the picture (object +0x5a), and whether a
    sound still plays (0x41922e).
  - The code lies in the unused end of .rsrc (0x48c300), its variables in memory behind .reloc
    (0x4a2000, layout in `net_asm.py`). The launcher writes the people, figures, seed, track and then
    CMD = 1; the hooks in the title and main menu start the race. RING takes the frames, HEAD says
    how many there are; without a new frame the game only returns to its message loop.
  - People are cars 0..n-1 (0x480e54 = n, up to 4). Display and camera are made for the own car by
    moving the pointer to the first car (0x46f80c) while they run.
  - Network: UDP, port 27816. The host makes a frame every 30 ms from the last controls of everybody
    and never waits; packets repeat what was not confirmed. The room code holds a random key and the
    addresses of the host; the router is asked for the port by UPnP, the internet address comes from
    a STUN server. A person who leaves is driven by the computer (gone flag); when the host is gone,
    the others finish on their own computers.
  - The check values of the frames (HASHES) are compared by the host; a difference is shown in the
    window and written to `play_online.log`.
  - Everybody needs the same exe and track files; the room compares them before the start.
- **Program volume (`keep_app_volume`):** the CD volume (config dword +0x20c, 0..127) was set on the
  mixer line "CD Audio" (0x44cb00, at startup from 0x438db0). Windows Vista and later map that line
  to the volume of the whole program, so a saved 0 muted the game at every start. The setter does
  nothing now. The sound effect volume (config +0x208, 0..0xffff) is applied by the game itself.
- **Dishes of the food feast:** 0x4111f0 sets up 18 dishes (0x74 bytes each from 0x4819c0) with
  0x411640(number, name, models, plate, tool, 4 animations, ..., crumbs). The models are `GFX_<DISH>1`,
  `2`, `3`... until one is missing (at most 14), one per finished combination. The list of a match is
  made at 0x40d940: 30 dishes, `i % 18`, shuffled, the same for all four players. Points, sounds and
  combinations come from var.asc (`Point`, `Snd`, `Combo` + name).
- **Movable models:** scene nodes of kind 0x23 (`GFX_`) with the parent WLD_MAIN can be moved with
  0x428980 (position) and 0x428bb0 (rotation); 0x428eb0 finds a node by name. The node pool of the
  race holds 400 KB (~120 bytes a node), meshes are allocated from the heap.
