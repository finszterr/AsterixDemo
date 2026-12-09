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
import struct
import sys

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

PATCHES = {
    'two_player_without_joystick': [
        # va,       original bytes (call 0x44db70),  patched bytes (mov eax, 1)
        (0x437269, bytes.fromhex('e802690100'), bytes.fromhex('b801000000')),
        (0x439606, bytes.fromhex('e865450100'), bytes.fromhex('b801000000')),
    ],
    'keyboard_scheme_table': _scheme_table_patch(),
    'key_labels': _key_label_patch(),
    'second_keyboard_pad': [
        # je 0x44e45e (skip pad if same type as previous pad) -> 6 x nop
        (0x44e1c5, bytes.fromhex('0f8493020000'), bytes.fromhex('909090909090')),
    ],
    'distinct_keyboard_schemes': [
        # .text VirtualSize 0x5e718 -> 0x5f000 (the routine lives in the section's zero tail)
        (0x400210, bytes.fromhex('18e70500'), bytes.fromhex('00f00500')),
        # loop end: inc edi; add esi,2; add ebp,0x48 -> jmp 0x45f720; nop; nop
        (0x43021c, bytes.fromhex('4783c60283c548'), bytes.fromhex('e9fff402009090')),
        # if both pads are keyboards and schemes are equal: step again (P2 bumped when idle),
        # then the replaced instructions and jmp 0x430223
        (0x45f720, bytes(119), bytes.fromhex(
            '83ff0177666bc7486683b8b02f470002755989fa83f2016bd2486683bab02f47000275478b0d8cfa4600668b043189fa83f201668b9451120200006639d0752b0fbe543c1685d2750a83ff01751dba010000006601d06683f8027e0231c06685c07d0466b80200668904314783c60283c548e98c0afdff')),
    ],
}


def state(data, va, orig, new, older=()):
    """older: bytes written by earlier versions of this patch; apply upgrades them."""
    cur = bytes(data[va - BASE:va - BASE + len(orig)])
    if cur == orig:
        return 'original'
    if cur == new:
        return 'patched'
    return 'outdated' if cur in older else 'unknown'


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ('apply', 'revert', 'status'):
        sys.exit(__doc__)
    cmd, path = sys.argv[1], sys.argv[2]
    data = bytearray(open(path, 'rb').read())
    if cmd != 'status':
        for va, orig, new in RETIRED:
            if state(data, va, orig, new) == 'patched':
                data[va - BASE:va - BASE + len(orig)] = orig
    for name, sites in PATCHES.items():
        states = {state(data, *s) for s in sites}
        if 'unknown' in states:
            sys.exit(f'{name}: unexpected bytes - not the known asterixpc.exe, nothing written')
        if cmd == 'status':
            print(f'{name}: {"/".join(sorted(states))}')
            continue
        for va, orig, new, *_ in sites:
            data[va - BASE:va - BASE + len(orig)] = new if cmd == 'apply' else orig
        print(f'{name}: {"applied" if cmd == "apply" else "reverted"}')
    if cmd != 'status':
        open(path, 'wb').write(data)


if __name__ == '__main__':
    main()
