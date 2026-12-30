"""Binary patches for asterixpc.exe.

usage:  py exe_patch.py apply  <asterixpc.exe>
        py exe_patch.py revert <asterixpc.exe>
        py exe_patch.py status <asterixpc.exe>

Every patch checks the original bytes first, so it never writes into an unknown exe.

two_player_without_joystick
    The menus compute the number of selectable players as (joystick count > 0) + 1, which hides
    TWO PLAYERS when no joystick/gamepad is connected ("TWO PLAYER MODES REQUIRE A JOYSTICK OR
    GAMEPAD"). Both places call the joystick count getter (0x44db70); the call is replaced by
    `mov eax, 1`, so two players are always selectable. The game itself still uses the real count.
    Without a joystick both players get a keyboard pad (pad device GUID zero -> type 2).

keyboard_scheme_table
    The game has three keyboard schemes (set up in inpInit, 0x44d95f..0x44dad8), 14 DirectInput
    scan codes each at 0x473548 + 56*n, in PlayStation pad order: up, down, left, right,
    triangle, cross, square, circle, R1, R2, L1, L2, start, select. Start/select are always read
    from scheme 0 (P, Space) for every pad. Each player picks a scheme 0..2 in CONFIGURE CONTROLS
    (config word 0x212 + 2*player). Originally all three move with the arrow keys, so two players
    cannot share a keyboard. The end of inpInit (0x44dade) jumps to a routine at 0x45f7a0 that
    copies SCHEMES below over the table, so every scheme has its own keys:
      0  arrows   cross K, triangle I, square L, circle O             shoulders PgUp PgDn Home End
      1  W A S D  cross E, triangle Q, square R, circle F             shoulders C V Z X
      2  numpad 8 4 2 6  cross num0, triangle num9, square num7, circle num3,
                         shoulders num+ numEnter num- num*
    Cross confirms and triangle goes back in menus (pause menu: the player who pressed P).
    Enter/Space and Esc/Backspace also confirm/go back while the game sets the menu flag.

key_labels
    Key icons show one character from keyLabel (0x44e490), which only looked up the four face
    buttons and fell back to a numpad 8/2/4/6 table, so most keys were drawn as empty icons and
    WASD directions as arrows. Patched: labels for every button of the scheme, a 256-entry
    fallback table (numpad digits) at 0x45f880, and the label drawer (0x4269a0 -> 0x45f980) uses
    the key icon for labelled directions; arrow keys and joysticks keep the arrow icons.

track_select
    Track choice in the main menu: left/right on CATAPULT CHASE (page 0, item 0; input hook at
    0x4398cd) steps through the names in data/catap.txt, the item text becomes
    "CATAPULT CHASE: <NAME>" (GetString hook at 0x43e31b), and the race's three track paths
    (data/catapu/bana.sfp, data.cp, gate.dat) are pointed at data/catapu or data/catap1..9.
    Routines and buffers live at 0x45fa00..0x45fea0. track_selector.pyw writes the folders and
    catap.txt; without catap.txt the menu is unchanged.

dual_screen
    Two displays for the 2-player race (see DS_* below). Inactive unless play_dual_screen.pyw
    enables it in the running game: then both views use the 1-player projection squeezed to half
    width and the launcher stretches the game window over both displays.

shots_through_walls
    Custom tracks only: thrown projectiles pass every wall until they stop (see SW_CODE below).

hills
    Custom tracks only: catapults, shadows, dust and scattered rocks follow the height of the
    collision floor, and catapults tilt with the slope (see _hills_patch below).

track_settings
    Custom tracks read var.asc (number of rocks, barrels, laps, friction...) from their own folder.

more_objects
    Room for 100 rocks, barrels, hay bales and thrown shots on a track instead of 50.

track_surfaces
    New ground types for custom tracks: ice, speed strips and jump ramps; oil lies on the slope.
    Needs `hills`.

track_items
    Collectable items, scatter and power shots, a flying sleigh and snowfall on the custom tracks
    whose bana.sfp has the models for them (see items_asm.py). Needs `more_objects`, `hills` and
    `track_surfaces`.

food_menu
    Christmas menu for the food feast: left/right on FOOD FEAST (main menu, item 1) switches between
    ORIGINAL and CHRISTMAS (see _food_menu_patch below and christmas_feast.py).

keep_app_volume
    At startup (and from the sound options) the game sets the volume of the mixer line "CD Audio" to
    the CD volume in ASTERIX.CFG (+0x20c), which is 0 there. Since Windows Vista that line is the
    volume of the whole program, so every start muted the game in the Windows volume mixer. The
    setter (0x44cb00) now returns at once; the CD volume slider has no effect any more, and Windows
    keeps the volume the player sets for the game.

player_catch_up
    The computer's catapults get thrust by their distance to the human player: 225, plus 1 for every
    256 units they are behind (up to 375) or minus 1 for every 256 they are ahead (down to 175); the
    player always had 220. Now a human player gets the same extra for the distance to the leading
    catapult, 220 up to 375, and never less than 220. On all tracks, for both players.

online_race
    Races for up to four people over the network, started by play_online.pyw (see net_asm.py). Every
    computer runs the same race and gets the controls of all players from the launcher; without it
    the game is unchanged.

second_keyboard_pad
    The pad reader (0x44e175) skips player 2 when its pad type equals player 1's
    (`cmp ax, [esi-0x4c]; je end`), so only one keyboard pad ever got input. The jump is NOPed,
    so both keyboard pads are read, each with its own scheme.

distinct_keyboard_schemes
    In CONFIGURE CONTROLS both players start on scheme 0 (arrows), so one arrow press changed
    both settings and they never came apart. The end of the per-player loop (0x43021c) jumps to
    a routine in the unused tail of .text (0x45f720): when both pads are keyboards and the two
    schemes are equal, the player who just changed steps once more in the same direction, and
    with no key pressed player 2 is moved on. The .text VirtualSize is raised to cover it.
"""
import hashlib
import struct
import sys

import items_code
import net_code

BASE = 0x400000          # image base; .text file offset == RVA for this exe


# scan codes per scheme: up, down, left, right, triangle, cross, square, circle,
#                        R1, R2, L1, L2, start, select
SCHEMES = [
    [0xc8, 0xd0, 0xcb, 0xcd, 0x17, 0x25, 0x26, 0x18, 0xc9, 0xd1, 0xc7, 0xcf, 0x19, 0x39],
    [0x11, 0x1f, 0x1e, 0x20, 0x10, 0x12, 0x13, 0x21, 0x2e, 0x2f, 0x2c, 0x2d, 0x19, 0x39],
    [0x48, 0x50, 0x4b, 0x4d, 0x49, 0x52, 0x47, 0x51, 0x4e, 0x9c, 0x4a, 0x37, 0x19, 0x39],
]
# earlier releases of SCHEMES, so an exe patched with them can be upgraded in place
OLD_SCHEMES = [
    [[0xc8, 0xd0, 0xcb, 0xcd, 0x36, 0x9d, 0x34, 0x35, 0xc9, 0xd1, 0xc7, 0xcf, 0x19, 0x39]]
    + SCHEMES[1:],
]
TABLE_CODE = 0x45f7a0    # copy routine; the table follows at TABLE_CODE + 0x30
KEYMAPS = 0x473548


def _scheme_table_patch():
    h = bytes.fromhex
    code = (h('56be') + struct.pack('<I', TABLE_CODE + 0x30)   # push esi; mov esi, table
            + h('57bf') + struct.pack('<I', KEYMAPS)           # push edi; mov edi, keymaps
            + h('51b9') + struct.pack('<I', 3 * 14)            # push ecx; mov ecx, 42
            + h('f3a5595f5e')                                  # rep movsd; pop ecx/edi/esi
            + h('b801000000')                                  # mov eax, 1 (replaced)
            + h('e9'))                                         # jmp 0x44dae3
    code += struct.pack('<i', 0x44dae3 - (TABLE_CODE + len(code) + 4))
    code = code.ljust(0x30, h('90'))
    def blob(schemes):
        return code + b''.join(struct.pack('<14I', *sch) for sch in schemes)
    return [
        # end of inpInit: mov eax, 1 -> jmp TABLE_CODE
        (0x44dade, h('b801000000'), h('e9') + struct.pack('<i', TABLE_CODE - (0x44dade + 5))),
        (TABLE_CODE, bytes(len(blob(SCHEMES))), blob(SCHEMES), [blob(o) for o in OLD_SCHEMES]),
    ]


# An earlier version edited scheme 1 and 2 in place in inpInit (va, scheme address, old, new
# scan code); apply and revert put those bytes back, the table patch replaces them.
_OLD_SCHEME_EDITS = [
    (0x44da3a, 0x473590, 0x48, 0x36), (0x44da44, 0x473594, 0x50, 0x9d),
    (0x44da4e, 0x473598, 0x4b, 0x1c), (0x44da58, 0x47359c, 0x4d, 0x35),
    (0x44da78, 0x4735b8, 0xc8, 0x11), (0x44da82, 0x4735bc, 0xd0, 0x1f),
    (0x44da8c, 0x4735c0, 0xcb, 0x1e), (0x44da96, 0x4735c4, 0xcd, 0x20),
    (0x44daa0, 0x4735c8, 0x2c, 0x10), (0x44daaa, 0x4735cc, 0x2d, 0x12),
    (0x44dab4, 0x4735d0, 0x2e, 0x13), (0x44dabe, 0x4735d4, 0x2f, 0x21),
]
RETIRED = [(va, bytes.fromhex('c705') + struct.pack('<II', a, o),
            bytes.fromhex('c705') + struct.pack('<II', a, n)) for va, a, o, n in _OLD_SCHEME_EDITS]

# Key labels (characters drawn on the keyboard key icon) for scan codes that ToAsciiEx cannot
# translate, e.g. the numpad with Num Lock off.
LABEL_TABLE = 0x45f880
LABELS = {0x47: '7', 0x48: '8', 0x49: '9', 0x4a: '-', 0x4b: '4', 0x4c: '5', 0x4d: '6',
          0x4e: '+', 0x4f: '1', 0x50: '2', 0x51: '3', 0x52: '0', 0x53: '.', 0x37: '*'}
ICON_CODE = 0x45f980


def _key_label_patch():
    h = bytes.fromhex
    table = bytearray(256)
    for sc, ch in LABELS.items():
        table[sc] = ord(ch)
    # keyLabel(pad, button), keyboard path: scan code of any button 0..11 of the pad's scheme
    # (originally only the four face buttons):  esi = keymaps[(scheme * 14 + button) * 4]
    lookup = (h('8b4c2410')                         # mov ecx, [esp+0x10]   button
              + h('8d14c500000000') + h('29c2')     # lea edx, [eax*8]; sub edx, eax  (7*scheme)
              + h('8d1451')                         # lea edx, [ecx + edx*2]  (14*scheme + button)
              + h('8b349548354700'))                # mov esi, [edx*4 + 0x473548]
    lookup += h('e9') + struct.pack('<i', 0x44e552 - (0x44e4f9 + len(lookup) + 5))
    lookup = lookup.ljust(0x44e552 - 0x44e4f9, h('90'))
    # fallback when ToAsciiEx fails: LABELS table instead of the numpad 8/2/4/6 jump table
    fallback = (h('0fb686') + struct.pack('<I', LABEL_TABLE)   # movzx eax, byte [esi+table]
                + h('84c0') + h('7502') + h('b020')           # test al,al; jnz +2; mov al,' '
                + h('5e5bc3'))                                # pop esi; pop ebx; ret
    fallback = fallback.ljust(0x44e5c7 - 0x44e5a4, h('90'))
    # icon choice in the label drawer: a direction with a label gets the key icon too (WASD,
    # numpad); unlabelled directions (arrow keys, joystick) keep their arrow icons
    icon = (h('83ff04') + h('7d07')                 # cmp edi, 4; jge kb
            + h('807c241220') + h('740a')           # cmp byte [esp+0x12], ' '; je skip
            + h('83ff07') + h('7f05'))              # kb: cmp edi, 7; jg skip
    icon += h('e9') + struct.pack('<i', 0x4269b2 - (ICON_CODE + len(icon) + 5))
    icon += h('e9') + struct.pack('<i', 0x426a46 - (ICON_CODE + len(icon) + 5))   # skip
    hook = h('e9') + struct.pack('<i', ICON_CODE - (0x4269a0 + 5)) + h('90') * 13
    return [
        (0x44e4f9, h('8b4c241083c1fc83f903774dff248d04e644008d14c5000000002bd08b34d558354700'
                     'eb348d0cc5000000002bc88b34cd5c354700eb228d14c5000000002bd08b34d560354700'
                     'eb108d0cc5000000002bc88b34cd64354700'), lookup),
        (0x44e5a4, h('8d46b883f8087752ff248514e644005eb0385bc35eb0325bc35eb0345bc35eb0365bc3'),
         fallback),
        (0x4269a0, h('83ff040f8c9d00000083ff070f8f94000000'), hook),
        (LABEL_TABLE, bytes(256), bytes(table)),
        (ICON_CODE, bytes(len(icon)), icon),
    ]

# In-game track selection for Catapult Chase (main menu, first item).
# data\catap.txt holds one track name per line: line 0 is the original track in data\catapu,
# line N (1..9) the track in data\catapN. Left/right on CATAPULT CHASE switches tracks; the item
# reads "CATAPULT CHASE: <NAME>" and the three track paths (bana.sfp, data.cp, gate.dat) are
# pointed at the chosen folder. Without catap.txt (or with one line) nothing changes.
TS_NAMES = 0x45fa00      # file contents (183 bytes + 0)
TS_PTRS = 0x45fc00       # 10 name pointers
TS_COUNT = 0x45fc28
TS_SEL = 0x45fc2c
TS_INIT = 0x45fc30
TS_READ = 0x45fc34
TS_SNAP = 0x45fc38       # button words (0x47de08, 0x47de0c) when the track last changed
TS_TEXT = 0x45fc40       # menu item text
TS_PATH = 0x45fc90       # "data\catap.txt"
TS_CODE = 0x45fca0
TRACK_PATHS = (0x463c58, 0x463c44, 0x463d64)   # data\catapu\{bana.sfp,data.cp,gate.dat}


class _Asm:
    """Tiny assembler: raw bytes, labels, short/near jumps and calls to absolute addresses."""

    def __init__(self, org):
        self.org, self.items = org, []

    def __call__(self, hexstr, *dwords):
        self.items.append(bytes.fromhex(hexstr) + b''.join(struct.pack('<I', d) for d in dwords))

    def label(self, name):
        self.items.append(('L', name))

    def j(self, op, name):          # short conditional/unconditional jump (op byte)
        self.items.append(('j', op, name))

    def jn(self, op, name):         # near conditional jump: 0f op rel32 (op 0x80..0x8f)
        self.items.append(('J', op, name))

    def jabs(self, op, target):     # e8 call / e9 jmp to an absolute address
        self.items.append(('a', op, target))

    def call_label(self, name):
        self.items.append(('c', name))

    def assemble(self):
        size = {'L': 0, 'j': 2, 'J': 6, 'a': 5, 'c': 5}
        pos, labels = 0, {}
        for it in self.items:
            if isinstance(it, bytes):
                pos += len(it)
            else:
                if it[0] == 'L':
                    labels[it[1]] = pos
                pos += size[it[0]]
        out = b''
        for it in self.items:
            if isinstance(it, bytes):
                out += it
            elif it[0] == 'j':
                rel = labels[it[2]] - (len(out) + 2)
                assert -128 <= rel < 128, it
                out += bytes([it[1], rel & 0xff])
            elif it[0] == 'J':
                out += bytes([0x0f, it[1]]) + struct.pack('<i', labels[it[2]] - (len(out) + 6))
            elif it[0] == 'a':
                out += bytes([it[1]]) + struct.pack('<i', it[2] - (self.org + len(out) + 5))
            elif it[0] == 'c':
                out += b'\xe8' + struct.pack('<i', labels[it[1]] - (len(out) + 5))
        return out, {k: self.org + v for k, v in labels.items()}


def _track_select_code(guard=True, fixed=True, join=True, once=True, room=0xb7):
    a = _Asm(TS_CODE)
    # --- load_names: read data\catap.txt into TS_NAMES, split lines into TS_PTRS / TS_COUNT
    a.label('load')
    a('c605', TS_INIT); a('01')                       # mov byte [init], 1
    a('6a00'); a('6880000000'); a('6a03'); a('6a00'); a('6a01')
    a('68', 0x80000000); a('68', TS_PATH)
    a('ff15', 0x4600bc)                                 # call CreateFileA
    a('83f8ff'); a.j(0x74, 'load_ret')                  # cmp eax,-1; je
    a('89c6')                                           # mov esi, eax
    a('6a00'); a('68', TS_READ); a('68', room); a('68', TS_NAMES); a('56')
    a('ff15', 0x460070)                                 # call ReadFile
    a('56'); a('ff15', 0x46006c)                        # push esi; call CloseHandle
    a('a1', TS_READ)                                    # mov eax, [read]
    a('c680', TS_NAMES); a('00')                        # mov byte [eax+names], 0
    a('31c9'); a('bf', TS_NAMES)                        # xor ecx,ecx; mov edi, names
    a.label('line')
    a('803f00'); a.j(0x74, 'parsed')                    # cmp byte [edi],0; je
    a('83f90a'); a.j(0x7d, 'parsed')                    # cmp ecx,10; jge
    a('893c8d', TS_PTRS); a('41')                       # mov [ecx*4+ptrs], edi; inc ecx
    a.label('scan')
    a('8a07'); a('84c0'); a.j(0x74, 'parsed')           # mov al,[edi]; test al,al; je
    a('3c0d'); a.j(0x74, 'eol'); a('3c0a'); a.j(0x74, 'eol')
    a('47'); a.j(0xeb, 'scan')
    a.label('eol')
    a('c60700'); a('47')                                # mov byte [edi],0; inc edi
    a('8a07'); a('3c0a'); a.j(0x74, 'eol'); a('3c0d'); a.j(0x74, 'eol')
    a.j(0xeb, 'line')
    a.label('parsed')
    a('890d', TS_COUNT)                                 # mov [count], ecx
    a.label('load_ret')
    a('c3')
    # --- item_text: replaces GetString(0x2802406) for the CATAPULT CHASE menu item
    a.label('text')
    a('ff742404'); a.jabs(0xe8, 0x41efa0); a('83c404')  # eax = GetString(id)
    a('60')                                             # pushad
    a('803d', TS_INIT); a('00'); a.j(0x75, 't_loaded'); a.call_label('load')
    a.label('t_loaded')
    a('833d', TS_COUNT); a('01'); a.j(0x7e, 't_keep')   # cmp dword [count],1; jle
    if fixed:   # load clobbers eax: take GetString's result from the pushad frame
        a('8b74241c'); a('bf', TS_TEXT)                 # mov esi,[esp+0x1c]; mov edi,text
    else:
        a('89c6'); a('bf', TS_TEXT)                     # mov esi,eax (bug); mov edi,text
    a.label('t_c1')
    a('ac'); a('84c0'); a.j(0x74, 't_c1e'); a('aa'); a.j(0xeb, 't_c1')
    a.label('t_c1e')
    a('b03a'); a('aa'); a('b020'); a('aa')              # ": "
    a('a1', TS_SEL); a('8b3485', TS_PTRS)               # mov esi, [sel*4+ptrs]
    a.label('t_c2')
    a('ac'); a('aa'); a('84c0'); a.j(0x75, 't_c2')
    a('61'); a('b8', TS_TEXT); a('c3')                  # popad; mov eax, text; ret
    a.label('t_keep')
    a('61'); a('c3')
    # --- input: left/right on main menu (page 0), item 0 (CATAPULT CHASE)
    a.label('input')
    a('60')
    a('803d', 0x46fcb4); a('00'); a.jn(0x85, 'i_out')   # page 0?
    a('803d', 0x46fcb5); a('00'); a.jn(0x85, 'i_out')   # item 0?
    if guard:   # the language page is page 0 / item 0 too, before the main menu exists
        a('803d', 0x46fcb8); a('01'); a.jn(0x85, 'i_out')   # main menu built?
        a('833d', 0x4799c0); a('00'); a.jn(0x84, 'i_out')   # menu item objects exist?
    a('803d', TS_INIT); a('00'); a.j(0x75, 'i_loaded'); a.call_label('load')
    a.label('i_loaded')
    a('8b1d', TS_COUNT); a('83fb02'); a.jn(0x8c, 'i_out')    # ebx = count; < 2 -> out
    a('6880000000'); a('ff35', 0x46fc5c); a.jabs(0xe8, 0x41fd70); a('83c408')
    a('84c0'); a.j(0x74, 'i_noleft')
    a('a1', TS_SEL); a('48'); a.j(0x79, 'i_set'); a('8d43ff'); a.j(0xeb, 'i_set')
    a.label('i_noleft')
    a('6a20'); a('ff35', 0x46fc5c); a.jabs(0xe8, 0x41fd70); a('83c408')
    a('84c0'); a.jn(0x84, 'i_none' if once else 'i_out')
    a('a1', TS_SEL); a('40'); a('39d8'); a.j(0x7c, 'i_set'); a('31c0')
    a.label('i_set')
    if once:    # the menu input runs twice a frame in 2-player mode: one step per key press
        a('8b15', 0x47de08); a('3b15', TS_SNAP); a.j(0x75, 'i_new')
        a('8b0d', 0x47de0c); a('3b0d', TS_SNAP + 4); a.jn(0x84, 'i_out')
        a.label('i_new')
        a('8b15', 0x47de08); a('8915', TS_SNAP)
        a('8b15', 0x47de0c); a('8915', TS_SNAP + 4)
    a('a3', TS_SEL)
    a('8d4830'); a('85c0'); a.j(0x75, 'i_digit'); a('b175')  # cl = '0'+sel, or 'u' for 0
    a.label('i_digit')
    for p in TRACK_PATHS:
        a('880d', p + 10)                               # data\catap?\...
    a.jabs(0xe8, 0x43e2e0)                              # rebuild main menu texts
    if once:
        a.j(0xeb, 'i_out')
        a.label('i_none')                               # no new press: forget the last one
        a('31c0'); a('a3', TS_SNAP); a('a3', TS_SNAP + 4)
    a.label('i_out')
    a('61')
    if join:    # hook at the join every menu frame passes (0x4398c7 only ran with up held)
        a('68', 0x1000)                                 # replaced: push 0x1000
        a.jabs(0xe9, 0x4398d2)
    else:
        a('8b0d', 0x46fc5c)                             # replaced: mov ecx, [0x46fc5c]
        a.jabs(0xe9, 0x4398cd)
    return a.assemble()


TS_PATH_BYTES = b'data\\catap.txt\x00'


def _track_select_patch():
    h = bytes.fromhex
    code, labels = _track_select_code()
    # earlier releases: crashed with catap.txt (load clobbered eax), then hooked 0x4398c7, which
    # only runs while up is held, then stepped twice per press in 2-player mode; apply upgrades
    # them (RETIRED puts 0x4398c7 back)
    olds = [_track_select_code(guard=g, fixed=f, join=False, room=0x1ff)
            for g, f in ((False, False), (True, False), (True, True))]
    olds.append(_track_select_code(once=False, room=0x1ff))
    olds += [_track_select_code(room=0xff), _track_select_code(room=0x1ff)]
    assert olds[-1][1]['input'] == labels['input']
    return [
        (0x43e31b, h('e8800cfeff'), b'\xe8' + struct.pack('<i', labels['text'] - (0x43e31b + 5)),
         [b'\xe8' + struct.pack('<i', lb['text'] - (0x43e31b + 5)) for _, lb in olds]),
        (0x4398cd, h('6800100000'), b'\xe9' + struct.pack('<i', labels['input'] - (0x4398cd + 5))),
        (TS_PATH, bytes(len(TS_PATH_BYTES)), TS_PATH_BYTES),
        (TS_CODE, bytes(0x200), code.ljust(0x200, b'\x00'),
         [c.ljust(0x200, b'\x00') for c, _ in olds]),
    ]


def _retired_track_hooks():
    olds = [_track_select_code(guard=g, fixed=f, join=False)[1]['input']
            for g, f in ((False, False), (True, False), (True, True))]
    return [(0x4398c7, bytes.fromhex('8b0d5cfc4600'),
             b'\xe9' + struct.pack('<i', t - (0x4398c7 + 5)) + b'\x90') for t in sorted(set(olds))]


RETIRED += _retired_track_hooks()


# Dual screen: the 2-player race splits the 640x480 frame into a left and a right 320x480 view
# (camera rects set up at 0x413e9c, cameras made by 0x414170). When play_dual_screen.pyw has set
# DS_ENABLE, both cameras get the 1-player projection distance and half the horizontal projection
# scale, so each half is the 1-player picture squeezed to half width; the launcher stretches the
# game window over two displays, which undoes the squeeze. DS_ACTIVE tells the launcher that such
# a race is running (set when the cameras are made, cleared by the race exit function 0x417020).
DS_ACTIVE = 0x45fea0
DS_ENABLE = 0x45fea1
DS_CODE = 0x45feb0


def _dual_screen_patch():
    a = _Asm(DS_CODE)
    a.label('camera')                                   # from 0x4142cc: 2-player camera
    a('8b8e', 0x481620)                                 # replaced: mov ecx,[esi+camera]
    a('8b511c')                                         # replaced: mov edx,[ecx+0x1c]
    a('c7422c', 0x1770)                                 # replaced: 2-player distance
    a('833d', 0x481648); a('00'); a.j(0x74, 'c_out')    # side by side split?
    a('803d', DS_ENABLE); a('00'); a.j(0x74, 'c_out')   # launcher wants two displays?
    a('c7422c', 0x1af4)                                 # 1-player distance
    a('66d17a30')                                       # sar word [edx+0x30],1: half x scale
    a('c605', DS_ACTIVE); a('01')
    a.label('c_out')
    a.jabs(0xe9, 0x4142ee)
    a.label('exit')                                     # from 0x417020: race exit
    a('c605', DS_ACTIVE); a('00')
    a('8a0d', 0x480e54)                                 # replaced: mov cl,[players]
    a.jabs(0xe9, 0x417026)
    code, labels = a.assemble()
    h = bytes.fromhex
    return [
        (0x4142cc, h('8b8e20164800'),
         b'\xe9' + struct.pack('<i', labels['camera'] - (0x4142cc + 5)) + h('90')),
        (0x417020, h('8a0d540e4800'),
         b'\xe9' + struct.pack('<i', labels['exit'] - (0x417020 + 5)) + h('90')),
        (DS_CODE, bytes(len(code)), code),
    ]


# Thrown rocks, wheels, barrels and hay fly and roll through every wall of the custom tracks until
# they stop. All wall tests of projectiles go through two calls of 0x420fe0(body, wanted position)
# (0x421584 is shared with other loose objects, 0x4186c4 is for wheels only); with "no wall hit"
# returned right away, the caller uses the wanted position as it is. A projectile is an entry of
# the OBJECTS x 0x80 byte array at [0x46f7f8], its body is at +8, its thrower at +0x7c (0 again once it
# has stopped), so rocks that are only pushed by a car still bounce off the walls.
SW_CODE = 0x45ff00
OBJECTS = 100              # places in the array; 50 in the original game, see _more_objects_patch


def _shots_through_walls_code(objects=OBJECTS):
    a = _Asm(SW_CODE)
    a('833d', TS_SEL); a('00'); a.j(0x74, 'wall')     # cmp dword [sel], 0: the original track
    a('8b442404')                                     # mov eax, [esp+4]   (body)
    a('89c1'); a('2b0d', 0x46f7f8)                    # ecx = body - projectiles
    a('81f9', objects * 0x80); a.j(0x73, 'wall')           # not a projectile (unsigned)
    a('83787400'); a.j(0x74, 'wall')                  # cmp dword [body+0x74], 0: not thrown
    a('31c0c3')                                       # return 0: no wall hit
    a.label('wall')
    a.jabs(0xe9, 0x420fe0)
    return a.assemble()[0]


def _shots_through_walls_patch():
    code = _shots_through_walls_code()
    call = lambda va, target: b'\xe8' + struct.pack('<i', target - (va + 5))
    return [(va, call(va, 0x420fe0), call(va, SW_CODE)) for va in (0x421584, 0x4186c4)] + [
        (SW_CODE, bytes(len(code)), code, [_shots_through_walls_code(50)])]


# Hills. The game keeps the catapults, shadows, wheel dust and the scattered rocks at y = 0. On the
# custom tracks these places now use the height of the collision floor under them:
#   - calls of setPosition(node, x, y, z, mode) with y = 0 (and spawnEffect(type, x, y, z, n), which
#     has the same argument layout) go through `set`, which adds the floor height to y
#   - the two parts of a catapult (its front and its cart) also get the pitch and
#     roll of the slope
#   - spawnProjectile(type, position, n) in the scatter routine starts above the floor
# Object fields: position +0x10/14/18, forward vector x/z +0x34/+0x40, right vector +0x30/+0x3c,
# pitch +0x42, roll +0x58 (65536 = 360 degrees), +3 bit 1 = rotation changed.
GH_CODE = 0x45f9a0          # floor height routine (free up to TS_NAMES)
HF_CODE = 0x45ff2b
HF_END = 0x45ffea
SET_POSITION, SPAWN_EFFECT, SPAWN_PROJECTILE = 0x428980, 0x4198e0, 0x417bd0
HF_MOVE = 0x412757         # the main part is moved sideways only; its height was set in slides and jumps
HF_CARS = (0x4127c4, 0x4128f1, 0x412bb3)
HF_SET = (0x414ad6, 0x414b5a,                               # catapult shadows
          0x41863a, 0x418b64, 0x418dfb, 0x419098, 0x41b75b, # shadows of projectiles / loose objects
          0x4199a5)                                         # oil on the ground
HF_EFFECT = (0x413080, 0x4131a1)                            # wheel dust and splashes


def _hills_code():
    """(height code, its labels, main code, its labels)"""
    g = _Asm(GH_CODE)                                 # height(x, z) -> eax, 0 without a floor
    g('ff742408'); g('ff742408')                      # push z; push x
    g.jabs(0xe8, 0x4206e0)                            # find the collision cell -> 0x47d8c0
    g('58'); g('5a')                                  # pop eax (x); pop edx (z)
    g('50'); g('89e1')                                # room for the surface byte; ecx = its address
    g('c1e004'); g('c1e204')                          # shl eax, 4; shl edx, 4
    g('51'); g('6a14'); g('6a00'); g('52'); g('50')   # &surface, skip walls (20), y = 0, z, x
    g('68', 0x47d8c0)
    g.jabs(0xe8, 0x41de10)
    g('83c41c')                                       # add esp, 0x1c
    g('3dffffff7f'); g.j(0x75, 'floor')               # cmp eax, 0x7fffffff
    g('31c0')
    g.label('floor')
    g('c1f804c3')                                     # sar eax, 4; ret
    g.label('rock')                                   # spawnProjectile(type, &position, n)
    g('833d', TS_SEL); g('00'); g.j(0x74, 'spawn')
    g('8b442408'); g('ff7008'); g('ff30')             # eax = position; push z; push x
    g.jabs(0xe8, GH_CODE)
    g('5a'); g('5a')
    g('8b542408'); g('014204')                        # position.y += height (gates are at -400)
    g.label('spawn')
    g.jabs(0xe9, SPAWN_PROJECTILE)
    height, glabels = g.assemble()
    assert GH_CODE + len(height) <= TS_NAMES

    a = _Asm(HF_CODE)
    a.label('move')                                   # (node, dx, 0, dz, 1) for the main part, from
    a('833d', TS_SEL); a('00'); a.j(0x74, 'car')      # 0x412757: edi = its object, esi = car data
    a('8b4710'); a('01442408')                        # x += position x
    a('8b4718'); a('01442410')                        # z += position z
    a('c644241402')                                   # mode 2: absolute
    a.label('car')                                    # setPosition for a part of a catapult
    a('833d', TS_SEL); a('00'); a.j(0x74, 'set')      # the original track: nothing to do
    a('8b86d8000000'); a('8944240c')                  # y = height of a jump (0 or negative)
    a.label('tilt')                                   # (also for oil, see _track_surfaces_patch)
    a('56'); a('8b742408')                            # push esi; esi = node
    a('f60680'); a.j(0x75, 'obj')                     # its object
    a('8b7614')
    a.label('obj')
    a('57'); a('53'); a('6afc'); a('5b')              # push edi; push ebx; ebx = -4: right vector
    a.label('axis')
    a('31ff'); a('6a01')                              # edi = 0; sign: first +, then -
    a.label('side')
    #   stack: sign, ebx, edi, esi, ret, node, x, y, z
    a('0fbf441e40'); a('c1f803'); a('0faf0424')       # eax = +-vector z / 8 (512 units)
    a('03442420'); a('50')                            # + z
    a('0fbf441e34'); a('c1f803'); a('0faf442404')     # eax = +-vector x / 8
    a('0344241c'); a('50')                            # + x
    a.jabs(0xe8, GH_CODE)
    a('5a'); a('5a')
    a('f7df'); a('01c7')                              # edi = eax - edi
    a('f71c24'); a.j(0x78, 'side')                    # neg sign; js: once more with -
    a('58')
    #   edi = height behind - height ahead, over 1024 units; angle = edi * 65536 / (2 pi * 1024)
    a('6bff0a')                                       # imul edi, edi, 10
    a('85db'); a.j(0x79, 'pitch')                     # test ebx, ebx; jns
    a('f7df'); a('66897e58')                      # roll
    a('31db'); a.j(0xeb, 'axis')                      # ebx = 0: forward vector
    a.label('pitch')
    a('66897e42'); a('804e0302')                      # pitch, rotation changed
    a('5b'); a('5f'); a('5e')
    a.label('set')
    a('b8', SET_POSITION); a.j(0xeb, 'add')
    a.label('effect')
    a('b8', SPAWN_EFFECT)
    a.label('add')                                    # y += height(x, z), go on at eax
    a('50')
    a('833d', TS_SEL); a('00'); a.j(0x74, 'go')
    a('ff742414'); a('ff742410')                      # push z; push x
    a.jabs(0xe8, GH_CODE)
    a('5a'); a('5a')
    a('01442410')                                     # add [y], eax
    a.label('go')
    a('c3')                                           # jump to the pushed address
    code, labels = a.assemble()
    assert HF_CODE + len(code) <= HF_END
    return height, glabels, code, labels


def _hills_patch():
    height, glabels, code, labels = _hills_code()

    def call(va, target):
        return b'\xe8' + struct.pack('<i', target - (va + 5))
    return ([(HF_MOVE, call(HF_MOVE, SET_POSITION), call(HF_MOVE, labels['move']))] +
            [(va, call(va, SET_POSITION), call(va, labels['car'])) for va in HF_CARS] +
            [(va, call(va, SET_POSITION), call(va, labels['set'])) for va in HF_SET] +
            [(va, call(va, SPAWN_EFFECT), call(va, labels['effect'])) for va in HF_EFFECT] +
            [(0x417b9d, call(0x417b9d, SPAWN_PROJECTILE), call(0x417b9d, glabels['rock'])),
             (GH_CODE, bytes(len(height)), height), (HF_CODE, bytes(len(code)), code)])


# Rocks, barrels, hay bales and thrown shots share one array of 50 places; when it is full, a new
# shot takes the place of an object that lies still. The array gets OBJECTS places, and the lists
# and the memory pool of the renderer (0x426ab0) twice their size, because they are not checked.
def _more_objects_patch():
    n = OBJECTS
    assert n < 0x7f        # the comparisons have signed 8 bit operands
    byte = lambda va, old, new: (va, bytes([old]), bytes([new]))
    dword = lambda va, old, new: (va, struct.pack('<I', old), struct.pack('<I', new))
    return [
        dword(0x417691, 50 * 0x80, n * 0x80),         # allocate the array
        dword(0x4177ba, 50 * 0x80, n * 0x80),         # clear it
        byte(0x417be8, 50, n), byte(0x417bf7, 50, n), # full: look for a place to reuse...
        byte(0x417c1c, 50, n), byte(0x417c24, 51, n + 1),
        byte(0x418044, 50, n),                        # one more object, unless it is full
        dword(0x413903, 200, 400),                    # KB for the nodes of the scene
        dword(0x426bed, 400 * 0x20, 800 * 0x20),      # visible models
        dword(0x426c2d, 400 * 4, 800 * 4), dword(0x426c43, 400 * 4, 800 * 4),
    ]


# Settings per track: the race reads data\\%s\\var.asc (0x4216b0, called at 0x414426). On a custom
# track that call gets the var.asc of its own folder; track_selector.pyw puts one into each.
VA_CODE = 0x45fb00
VA_PATH = 0x45fb30
VA_PATH_BYTES = b'data\\catap1\\var.asc\0'
VA_FORMAT = 0x4216d4        # operand of push "data\\%s\\var.asc"


def _track_settings_patch():
    a = _Asm(VA_CODE)
    a('a1', TS_SEL); a('85c0'); a.j(0x74, 'plain')    # the original track
    a('0430'); a('a2', VA_PATH + 10)                  # digit of the folder
    a('c705', VA_FORMAT, VA_PATH)
    a.jabs(0xe8, 0x4216b0)
    a('c705', VA_FORMAT, 0x4621a0)
    a('c3')
    a.label('plain')
    a.jabs(0xe9, 0x4216b0)
    code, _ = a.assemble()
    assert len(code) <= VA_PATH - VA_CODE

    def call(target):
        return b'\xe8' + struct.pack('<i', target - (0x414426 + 5))
    return [(0x414426, call(0x4216b0), call(VA_CODE)), (VA_CODE, bytes(len(code)), code),
            (VA_PATH, bytes(len(VA_PATH_BYTES)), VA_PATH_BYTES)]


# Ground types for custom tracks (see trackgen.py): 17 = ice, 18 = speed strip, 19 = jump. The wheel
# update (0x412bc0(wheel, car), twice per car and frame) stores the type - 7 at wheel +0x44 (0xff on
# the road); `surface` runs it, acts on the new types and turns them into road, so the friction
# table (4 bytes per type at 0x481680) and the sounds never see them.
#   ice:   the turning speed (car data +0xc4) grows by 4 times itself per second, like a weak oil slick
#   strip: starts the timer of the speed potion (+0x78 of the car's second block)
#   jump:  upward speed (+0xf6) and height (+0xd8, negative = up), as when a car is hit; `air` then
#          moves the car, whose wheels neither touch the ground nor hit objects (`hit`)
# Oil slicks are flat 1200 x 1200 plates: `oil` tilts them with the slope and lifts them a little.
SURF_CODE = 0x45fb44        # up to TS_PTRS; TS_NAMES once reached this far
SURF_OIL = 0x45fab8         # behind TS_NAMES
SURF_HIT = 0x45faea
BOOST_TIME = 256000         # 1/102400 s
JUMP_SPEED = 3600           # units / s; gravity is 8000


def _track_surfaces_patch():
    a = _Asm(SURF_CODE)
    a.label('surface')
    a('8b542408'); a('8b12')                          # edx = car data
    a('8b4c2404')                                     # ecx = wheel
    a('83bad800000000'); a.j(0x7c, 'off')             # cmp [edx+0xd8], 0; jl: in the air
    a('ff742408'); a('ff742408')
    a.jabs(0xe8, 0x412bc0)
    a('83c408')                                       # (it reuses its arguments as variables, so
    a('8b4c2404'); a('8b542408')                      # take them again) ecx = wheel, edx = car
    a('8a4144'); a('2c0a'); a('3c02'); a.j(0x77, 'end')
    a('ff7204'); a('8b12')                            # push second block; edx = car data
    a('83ea80')                                       # edx += 0x80 (short offsets)
    a('3c01')
    a('58')                                           # eax = second block (flags stay)
    a.j(0x72, 'ice'); a.j(0x74, 'strip')
    a('66c74276' + struct.pack('<h', -JUMP_SPEED).hex())
    a('ff4a58')                                       # height = -1
    a.j(0xeb, 'off')
    a.label('strip')
    a('c74078', BOOST_TIME)
    a.j(0xeb, 'off')
    a.label('ice')
    a('8b4244'); a('0faf05', 0x481660)                # turning speed * dt (65536 = 1 s)
    a('c1f80f')                                       # 2 per second and wheel pair
    a('014244')
    a.label('off')
    a('c64144ff')
    a.label('end')
    a('c3')
    a.label('air')                                    # (car), instead of the oil test 0x412a50
    a('8b542404'); a('8b0a')
    a('83e980')
    a('83795800'); a.j(0x75, 'fly')
    a.jabs(0xe9, 0x412a50)
    a.label('fly')
    a('8a41ac'); a('0a82b0010000'); a.j(0x75, 'end')  # hit cars are moved by 0x412ae0
    a('6905', 0x481660, 8000); a('c1f810')
    a('66014176')
    a('0fbf4176'); a('0faf05', 0x481660); a('c1f810')
    a('014158'); a.j(0x7c, 'end')
    a('83615800')                                     # landed
    a('c3')
    code, labels = a.assemble()
    assert SURF_CODE + len(code) <= 0x45fc00, len(code)

    b = _Asm(SURF_HIT)                                # (car): collisions with rocks, barrels...
    b('8b442404'); b('8b00')
    b('83b8d800000000'); b.j(0x7c, 'end')
    b.jabs(0xe9, 0x413220)
    b.label('end')
    b('c3')
    hit, _ = b.assemble()
    assert SURF_HIT + len(hit) <= VA_CODE

    c = _Asm(SURF_OIL)                                # setPosition of a new effect, ebx = type
    c('83fb0a'); c.j(0x75, 'other')
    c('836c240c1e')                                   # y -= 30
    c('8b442404')                                     # eax = the object of the node
    c('f60080'); c.j(0x75, 'obj')
    c('8b4014')
    c.label('obj')                                    # new objects have no vectors yet: right = x,
    c('66c740300010'); c('66c740400010')              # forward = z
    c.jabs(0xe9, _hills_code()[3]['tilt'])
    c.label('other')
    c.jabs(0xe9, SET_POSITION)
    oil, _ = c.assemble()
    assert SURF_OIL + len(oil) <= SURF_HIT

    call = lambda va, target: b'\xe8' + struct.pack('<i', target - (va + 5))
    return [(va, call(va, old), call(va, new)) for va, old, new in (
        (0x4124c5, 0x412bc0, labels['surface']), (0x4124d2, 0x412bc0, labels['surface']),
        (0x4124ae, 0x412a50, labels['air']), (0x412497, 0x413220, SURF_HIT),
        (0x41993c, SET_POSITION, SURF_OIL))] + [
        (SURF_CODE, bytes(len(code)), code), (SURF_HIT, bytes(len(hit)), hit), (SURF_OIL, bytes(len(oil)), oil)]


# The items (items_asm.py) live behind the relocations: .reloc ends with 3.5 KB of zeros. The game is
# always loaded at its own address, so that section is free to become ordinary memory.
def _track_items_patch():
    call = lambda va, target: b'\xe8' + struct.pack('<i', target - (va + 5))
    c = items_code
    return RELOC_SECTION + [
        (c.ORG, bytes(len(c.CODE)), c.CODE),
        (0x4140cd, call(0x4140cd, 0x417800), call(0x4140cd, c.RESET)),
        (0x414a11, call(0x414a11, 0x41b590), call(0x414a11, c.UPDATE)),
        (0x41c9ff, call(0x41c9ff, 0x419400), call(0x41c9ff, c.THROW)),
        (0x41ca87, call(0x41ca87, 0x419400), call(0x41ca87, c.THROW)),
    ]


# Food feast: left/right on item 1 of the main menu switches between the original dishes and the
# Christmas menu. The switch turns the path data\\eating\\bana.sfp into xmas.sfp; the settings come from
# xmas.asc instead of var.asc, and the list of dishes (0x40d940: 30 entries, entry i = dish i % 18,
# shuffled afterwards) gets only the dishes of christmas_feast.MENU. The code lies behind the items, in
# the section that _track_items_patch enlarges (the same two sites are repeated here).
FM_CODE = 0x4a1980          # up to items_asm.DATA (0x4a1c00)
FM_DISHES = (0, 12, 13, 7, 6, 11, 5, 14, 9, 17, 16)     # keys of christmas_feast.MENU
FM_SCENE = 0x4633b0         # "bana" in the path of the scene
FM_XOR = int.from_bytes(b'bana', 'little') ^ int.from_bytes(b'xmas', 'little')
FM_ASC = b'data\\eating\\xmas.asc\0'
FM_NAMES = (b': ORIGINAL\0', b': CHRISTMAS\0')
RELOC_SECTION = [
    # .reloc: size in memory; the 12 KB behind the file's part (0x4a2000) are the block of net_asm.py
    (0x4002b0, struct.pack('<I', 0x14246), struct.pack('<I', 0x18000), [struct.pack('<I', 0x15000)]),
    (0x400160, struct.pack('<I', 0xa2000), struct.pack('<I', 0xa5000)),        # size of the image
    (0x4002cc, struct.pack('<I', 0x42000040), struct.pack('<I', 0xe0000040)),  # and access
]


def _food_menu_patch():
    sel = FM_CODE                                     # variables and data first, then the code
    snap = FM_CODE + 4                                # button words when the menu last changed
    dishes = FM_CODE + 12
    asc = dishes + len(FM_DISHES)
    original = asc + len(FM_ASC)
    christmas = original + len(FM_NAMES[0])
    text = christmas + len(FM_NAMES[1])               # 48 bytes: "FOOD FEAST: CHRISTMAS"
    data = bytes(12) + bytes(FM_DISHES) + FM_ASC + FM_NAMES[0] + FM_NAMES[1] + bytes(48)
    a = _Asm(FM_CODE + len(data))
    a.label('text')                                   # GetString of the menu item
    a('ff742404'); a.jabs(0xe8, 0x41efa0); a('59')    # eax = GetString(id); pop ecx
    a('5657'); a('89c6'); a('bf', text)               # push esi, edi; esi = string; edi = text
    a('b918000000')                                   # at most 24 characters
    a.label('t_copy')
    a('ac'); a('84c0'); a.j(0x74, 't_name')
    a('aa'); a('49'); a.j(0x75, 't_copy')             # stosb; dec ecx; jnz
    a.label('t_name')
    a('be', original)
    a('833d', sel); a('00'); a.j(0x74, 't_add')
    a('be', christmas)
    a.label('t_add')
    a('ac'); a('aa'); a('84c0'); a.j(0x75, 't_add')
    a('5f5e'); a('b8', text); a('c3')

    a.label('input')                                  # wasPressed(pad, 0x1000), once per menu frame
    a('60')
    a('803d', 0x46fcb4); a('00'); a.jn(0x85, 'i_out')     # page 0?
    a('803d', 0x46fcb5); a('01'); a.jn(0x85, 'i_out')     # item 1?
    a('803d', 0x46fcb8); a('01'); a.jn(0x85, 'i_out')     # main menu built?
    a('833d', 0x4799c0); a('00'); a.jn(0x84, 'i_out')     # menu item objects exist?
    for button in (0x80, 0x20):                       # left, right
        a('68', button); a('ff35', 0x46fc5c); a.jabs(0xe8, 0x41fd70); a('83c408')
        a('84c0'); a.j(0x75, 'i_press')
    a('31c0'); a('a3', snap); a('a3', snap + 4)       # no new press: forget the last one
    a.j(0xeb, 'i_out')
    a.label('i_press')                                # the input runs twice a frame with 2 players
    a('a1', 0x47de08); a('8b15', 0x47de0c)
    a('3b05', snap); a.j(0x75, 'i_new')
    a('3b15', snap + 4); a.j(0x74, 'i_out')
    a.label('i_new')
    a('a3', snap); a('8915', snap + 4)
    a('8335', sel); a('01')                           # xor dword [sel], 1
    a('8135', FM_SCENE, FM_XOR)                       # bana <-> xmas
    a.jabs(0xe8, 0x43e2e0)                            # rebuild main menu texts
    a.label('i_out')
    a('61'); a.jabs(0xe9, 0x41fd70)

    a.label('settings')                               # read var.asc or xmas.asc
    a('833d', sel); a('00'); a.j(0x74, 's_plain')
    a('c705', VA_FORMAT, asc)
    a.jabs(0xe8, 0x4216b0)
    a('c705', VA_FORMAT, 0x4621a0)
    a('c3')
    a.label('s_plain')
    a.jabs(0xe9, 0x4216b0)

    a.label('dish')                                   # eax = esi = place in the list -> dish number
    a('833d', sel); a('00'); a.j(0x74, 'd_out')
    a('99'); a('b9', len(FM_DISHES)); a('f7f9')       # cdq; idiv ecx
    a('0fb682', dishes)                               # movzx eax, byte [edx+dishes]
    a.label('d_out')
    a('b912000000'); a('c3')                          # replaced: mov ecx, 18
    code, labels = a.assemble()
    blob = data + code
    assert items_code.ORG + len(items_code.CODE) <= FM_CODE and FM_CODE + len(blob) <= 0x4a1c00

    call = lambda va, target: b'\xe8' + struct.pack('<i', target - (va + 5))
    return RELOC_SECTION + [
        (FM_CODE, bytes(len(blob)), blob),
        (0x43e382, call(0x43e382, 0x41efa0), call(0x43e382, labels['text'])),
        (0x4398d3, call(0x4398d3, 0x41fd70), call(0x4398d3, labels['input'])),
        (0x40f63e, call(0x40f63e, 0x4216b0), call(0x40f63e, labels['settings'])),
        (0x40d95a, bytes.fromhex('b912000000'), call(0x40d95a, labels['dish'])),
    ]


# The player's thrust is limited to 220 at 0x415646 (mov ebx, 220; esi = offset of the car, eax, ecx,
# edx and edi are free there). The race distance (car + 0x19c, in 16 units) also gives the places.
CU_CODE = 0x4a1be0 - 64     # behind the food menu, up to items_asm.DATA (0x4a1c00)


def _player_catch_up_patch():
    a = _Asm(CU_CODE)
    a('a1', 0x46f80c)                                 # eax = first car
    a('8b8c06', 0x19c)                                # ecx = own distance
    a('89ca'); a('6a04'); a('5b')                     # edx = largest distance; ebx = 4 cars
    a.label('car')
    a('3b90', 0x19c); a.j(0x7d, 'next')
    a('8b90', 0x19c)
    a.label('next')
    a('05', 0x1f8); a('4b'); a.j(0x75, 'car')
    a('29ca'); a('c1fa04')                            # (leader - own) / 16, as for the computer
    a('8d9a', 220)                                    # lea ebx, [edx+220]
    a('81fb', 375); a.j(0x7e, 'end')
    a('bb', 375)
    a.label('end')
    a('c3')
    code, _ = a.assemble()
    food = _food_menu_patch()[len(RELOC_SECTION)]
    assert food[0] + len(food[2]) <= CU_CODE and CU_CODE + len(code) <= 0x4a1c00
    return RELOC_SECTION + [
        (CU_CODE, bytes(len(code)), code),
        (0x415646, bytes.fromhex('bbdc000000'), b'\xe8' + struct.pack('<i', CU_CODE - 0x41564b)),
    ]


# Online race (net_asm.py): the code lies in the unused end of .rsrc, which becomes executable, its
# variables behind .reloc. Function tables and calls are pointed at it.
def _online_race_patch():
    e = net_code.ENTRY
    call = lambda va, target, op=b'\xe8': op + struct.pack('<i', target - (va + 5))
    ptr = lambda va: struct.pack('<I', va)
    calls = [
        (0x42c236, 0x41f750, 'pace'), (0x4153ad, 0x41fce0, 'begin'), (0x4154c4, 0x420120, 'pad'),
        (0x415d50, 0x41d400, 'pace_ai'), (0x41922e, 0x4402e0, 'hit'), (0x414838, 0x433de0, 'go'),
        (0x414c47, 0x42c290, 'pause'), (0x414947, 0x417120, 'results'), (0x414bd1, 0x4150e0, 'cam'),
        (0x414942, 0x414d80, 'cam_end'), (0x414c28, 0x416580, 'hud'), (0x414c0a, 0x4258a0, 'local')]
    return RELOC_SECTION + [
        (0x4002a4, struct.pack('<I', 0x40000040), struct.pack('<I', 0xe0000040)),     # .rsrc: access
        (net_code.ORG, bytes(len(net_code.CODE)), net_code.CODE),
        (0x464be4 + 4 * 6, ptr(0x413860), ptr(e['init'])),        # race: set-up, frame, end
        (0x464c2c + 4 * 6, ptr(0x414770), ptr(e['frame'])),
        (0x464c74 + 4 * 6, ptr(0x417020), ptr(e['leave'])),
        (0x464464, ptr(0x4374a0), ptr(e['menu'])),                # frame of the main menu
        (0x4644c4, ptr(0x4355e0), ptr(e['title'])),               # and of the title screen
        (0x4154e9, bytes.fromhex('660fb64c065c'), call(0x4154e9, e['steer'], b'\xe9') + b'\x90'),
        (0x41662c, call(0x41662c, 0x416ee0, b'\xe9'), call(0x41662c, e['icons'], b'\xe9')),
        (0x4157c9, bytes.fromhex('8a0d540e4800'), call(0x4157c9, e['rumble']) + b'\x90'),
        (0x42974d, bytes.fromhex('a054d34700'), call(0x42974d, e['vis'])),
        (0x41629d, bytes.fromhex('a0540e4800'), call(0x41629d, e['near'], b'\xe9')),
        (0x4162d0, bytes.fromhex('8b9220164800'), call(0x4162d0, e['near_cam']) + b'\x90'),
        (0x416419, bytes.fromhex('a0540e4800'), call(0x416419, e['near_one'])),
        (0x4164e5, bytes.fromhex('8a0d540e4800'), call(0x4164e5, e['rumble']) + b'\x90'),
    ] + [(va, call(va, old), call(va, e[new])) for va, old, new in calls]


PATCHES = {
    'two_player_without_joystick': [
        # va,       original bytes (call 0x44db70),  patched bytes (mov eax, 1)
        (0x437269, bytes.fromhex('e802690100'), bytes.fromhex('b801000000')),
        (0x439606, bytes.fromhex('e865450100'), bytes.fromhex('b801000000')),
    ],
    'keyboard_scheme_table': _scheme_table_patch(),
    'key_labels': _key_label_patch(),
    'track_select': _track_select_patch(),
    'second_keyboard_pad': [
        # je 0x44e45e (skip pad if same type as previous pad) -> 6 x nop
        (0x44e1c5, bytes.fromhex('0f8493020000'), bytes.fromhex('909090909090')),
    ],
    'dual_screen': _dual_screen_patch(),
    'shots_through_walls': _shots_through_walls_patch(),
    'hills': _hills_patch(),
    'track_settings': _track_settings_patch(),
    'more_objects': _more_objects_patch(),
    'track_surfaces': _track_surfaces_patch(),
    'track_items': _track_items_patch(),
    'food_menu': _food_menu_patch(),
    'player_catch_up': _player_catch_up_patch(),
    'online_race': _online_race_patch(),
    'keep_app_volume': [
        # CD volume setter: fild [esp+4]; push ecx; mov ecx, ... -> mov eax, 1; ret
        (0x44cb00, bytes.fromhex('db44240451b9'), bytes.fromhex('b801000000c3')),
    ],
    'distinct_keyboard_schemes': [
        # .text VirtualSize 0x5e718 -> 0x5f000 (the routine lives in the section's zero tail)
        (0x400210, bytes.fromhex('18e70500'), bytes.fromhex('00f00500')),
        # loop end: inc edi; add esi,2; add ebp,0x48 -> jmp 0x45f720; nop; nop
        (0x43021c, bytes.fromhex('4783c60283c548'), bytes.fromhex('e9fff402009090')),
        # with 2 players on the screen, both pads keyboards and equal schemes: step again
        # (P2 bumped when idle),
        # then the replaced instructions and jmp 0x430223
        (0x45f720, bytes(127), bytes.fromhex(
            '66837c2430027c6b83ff0177666bc7486683b8b02f470002755989fa83f2016bd2486683bab02f4700027547'
            '8b0d8cfa4600668b043189fa83f201668b9451120200006639d0752b0fbe543c1685d2750a83ff01751dba01'
            '0000006601d06683f8027e0231c06685c07d0466b80200668904314783c60283c548e9840afdff'),
         # earlier version also ran in 1-player mode, so player 1 could not pick
         # the idle player 2's scheme
         [bytes.fromhex('83ff0177666bc7486683b8b02f470002755989fa83f2016bd2486683bab02f47000275478b0d8cfa4600668b043189fa83f201668b9451120200006639d0752b0fbe543c1685d2750a83ff01751dba010000006601d06683f8027e0231c06685c07d0466b80200668904314783c60283c548e98c0afdff') + bytes(8)]),
    ],
}


def offset(va):
    """File offset: the same as the address, except for .rsrc and .reloc."""
    if va < 0x48b000:
        return va - BASE
    return va - 0x48b000 + 0x70000 if va < 0x48d000 else va - 0x48d000 + 0x72000


def state(data, va, orig, new, older=()):
    """older: bytes written by earlier versions of this patch; apply upgrades them."""
    cur = bytes(data[offset(va):offset(va) + len(orig)])
    if cur == orig:
        return 'original'
    if cur == new:
        return 'patched'
    return 'outdated' if cur in older else 'unknown'


# SHA-256 of the exe without patches, and bytes that only earlier versions of the patches changed.
ORIGINAL_SHA = 'ba6af21c787c2341dfb37346df7895a303e8a1ecd60c4e21cf2077c1d1c8c659'
LEFTOVERS = [(0x418d18, bytes.fromhex('c40b00')), (0x45fbf8, bytes(7))]


def unpatched(data):
    """The original exe, made from one patched by any earlier version; None when the result is not it."""
    clean = bytearray(data)
    sites = [s for patch in PATCHES.values() for s in patch] + RETIRED + LEFTOVERS
    for va, orig, *_ in sites:
        clean[offset(va):offset(va) + len(orig)] = orig
    return clean if hashlib.sha256(clean).hexdigest() == ORIGINAL_SHA else None


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ('apply', 'revert', 'status'):
        sys.exit(__doc__)
    cmd, path = sys.argv[1], sys.argv[2]
    data = bytearray(open(path, 'rb').read())
    if cmd != 'status':
        data = unpatched(data) or data
        for va, orig, new in RETIRED:
            if state(data, va, orig, new) == 'patched':
                data[va - BASE:va - BASE + len(orig)] = orig
    for name, sites in PATCHES.items():
        states = {state(data, *s) for s in sites}
        if 'unknown' in states:
            sys.exit(f'{name}: unexpected bytes - not the known asterixpc.exe, nothing written; '
                     'put the original back with: git checkout -- asterixpc.exe')
        if cmd == 'status':
            print(f'{name}: {"/".join(sorted(states))}')
            continue
        for va, orig, new, *_ in sites:
            data[offset(va):offset(va) + len(orig)] = new if cmd == 'apply' else orig
        print(f'{name}: {"applied" if cmd == "apply" else "reverted"}')
    if cmd != 'status':
        open(path, 'wb').write(data)


if __name__ == '__main__':
    main()
