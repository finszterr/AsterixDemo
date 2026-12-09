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

keyboard_schemes_for_two_players
    The game has three keyboard schemes (inpInit, 0x44d95f..0x44dad8), 14 DirectInput scan codes
    each at 0x473548 + 56*n: up, down, left, right, 4 face buttons (top, bottom, left, right),
    4 shoulder buttons (PgUp, PgDn, Home, End); entries 12/13 of scheme 0 (P = start/pause,
    Space = select) are shared by every pad. Each player picks a scheme 0..2 in CONFIGURE
    CONTROLS (config word 0x212 + 2*player). Originally all three move with the arrow keys, so two
    players cannot share a keyboard. Patched:
      scheme 0  unchanged: arrows, W/S/A/D
      scheme 1  right side: arrows,  Right Shift / Right Ctrl / Enter / slash  (was numpad 8/2/4/6)
      scheme 2  left side:  W/S/A/D, Q / E / R / F                            (was arrows, Z/X/C/V)
    Shoulder buttons stay PgUp/PgDn/Home/End in every scheme.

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


def _key(va, addr, old, new):
    """`mov dword ptr [addr], imm32` (c7 05 addr imm) with the scan code changed from old to new."""
    pre = bytes.fromhex('c705') + struct.pack('<I', addr)
    return (va, pre + struct.pack('<I', old), pre + struct.pack('<I', new))


PATCHES = {
    'two_player_without_joystick': [
        # va,       original bytes (call 0x44db70),  patched bytes (mov eax, 1)
        (0x437269, bytes.fromhex('e802690100'), bytes.fromhex('b801000000')),
        (0x439606, bytes.fromhex('e865450100'), bytes.fromhex('b801000000')),
    ],
    'keyboard_schemes_for_two_players': [
        # scheme 1 face buttons: numpad 8/2/4/6 -> Right Shift, Right Ctrl, Enter, slash
        _key(0x44da3a, 0x473590, 0x48, 0x36),
        _key(0x44da44, 0x473594, 0x50, 0x9d),
        _key(0x44da4e, 0x473598, 0x4b, 0x1c),
        _key(0x44da58, 0x47359c, 0x4d, 0x35),
        # scheme 2 directions: arrows -> W/S/A/D
        _key(0x44da78, 0x4735b8, 0xc8, 0x11),
        _key(0x44da82, 0x4735bc, 0xd0, 0x1f),
        _key(0x44da8c, 0x4735c0, 0xcb, 0x1e),
        _key(0x44da96, 0x4735c4, 0xcd, 0x20),
        # scheme 2 face buttons: Z/X/C/V -> Q/E/R/F
        _key(0x44daa0, 0x4735c8, 0x2c, 0x10),
        _key(0x44daaa, 0x4735cc, 0x2d, 0x12),
        _key(0x44dab4, 0x4735d0, 0x2e, 0x13),
        _key(0x44dabe, 0x4735d4, 0x2f, 0x21),
    ],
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
