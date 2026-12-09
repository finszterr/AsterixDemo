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
      0  arrows   cross RCtrl, triangle RShift, square . , circle -   shoulders PgUp PgDn Home End
      1  W A S D  cross E, triangle Q, square R, circle F             shoulders C V Z X
      2  numpad 8 4 2 6  cross num0, triangle num9, square num7, circle num3,
                         shoulders num+ numEnter num- num*
    Cross confirms and triangle goes back in menus (pause menu: the player who pressed P).
    Enter/Space and Esc/Backspace also confirm/go back while the game sets the menu flag.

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
    [0xc8, 0xd0, 0xcb, 0xcd, 0x36, 0x9d, 0x34, 0x35, 0xc9, 0xd1, 0xc7, 0xcf, 0x19, 0x39],
    [0x11, 0x1f, 0x1e, 0x20, 0x10, 0x12, 0x13, 0x21, 0x2e, 0x2f, 0x2c, 0x2d, 0x19, 0x39],
    [0x48, 0x50, 0x4b, 0x4d, 0x49, 0x52, 0x47, 0x51, 0x4e, 0x9c, 0x4a, 0x37, 0x19, 0x39],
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
    blob = code + b''.join(struct.pack('<14I', *sch) for sch in SCHEMES)
    return [
        # end of inpInit: mov eax, 1 -> jmp TABLE_CODE
        (0x44dade, h('b801000000'), h('e9') + struct.pack('<i', TABLE_CODE - (0x44dade + 5))),
        (TABLE_CODE, bytes(len(blob)), blob),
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

PATCHES = {
    'two_player_without_joystick': [
        # va,       original bytes (call 0x44db70),  patched bytes (mov eax, 1)
        (0x437269, bytes.fromhex('e802690100'), bytes.fromhex('b801000000')),
        (0x439606, bytes.fromhex('e865450100'), bytes.fromhex('b801000000')),
    ],
    'keyboard_scheme_table': _scheme_table_patch(),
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


def state(data, va, orig, new):
    cur = bytes(data[va - BASE:va - BASE + len(orig)])
    return 'original' if cur == orig else 'patched' if cur == new else 'unknown'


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
        for va, orig, new in sites:
            data[va - BASE:va - BASE + len(orig)] = new if cmd == 'apply' else orig
        print(f'{name}: {"applied" if cmd == "apply" else "reverted"}')
    if cmd != 'status':
        open(path, 'wb').write(data)


if __name__ == '__main__':
    main()
