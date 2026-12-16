"""Watch the main menu state of the running game (for track select debugging).

Start the game, then:  py modding\\menu_debug.py
Every change of the values below is printed and written to menu_debug.log in the game folder.
Stop with Ctrl+C.
"""
import ctypes
import os
import subprocess
import time
from ctypes import wintypes

GAME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(GAME, 'menu_debug.log')
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.ReadProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
kernel32.WriteProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID,
                                        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]

FIELDS = [                          # name, address, size
    ('page', 0x46fcb4, 1), ('item', 0x46fcb5, 1), ('built', 0x46fcb8, 1),
    ('items', 0x4799c0, 4), ('menu pad', 0x46fc5c, 4),
    ('count', 0x45fc28, 4), ('sel', 0x45fc2c, 4), ('init', 0x45fc30, 1),
    ('pad0', 0x472fb0, 16), ('pad1', 0x472ff8, 16),
    ('hook', 0x4398cd, 5),
    ('page copy', 0x46fc48, 2),     # written by the menu input function (0x4395f0) every call
    ('players', 0x479a6c, 4),       # written by it too
    ('idle', 0x46fa7c, 4), ('mouse', 0x47246c, 4),
    ('buttons', 0x47de08, 8),       # previous pad 0/1, current pad 0/1 (what the menus test)
    ('mode', None, 4),              # config +0x894
]


def pids():
    out = subprocess.run(['tasklist', '/fi', 'imagename eq asterixpc.exe', '/fo', 'csv', '/nh'],
                         capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if 'asterixpc' in line.lower()]


def pid():
    out = subprocess.run(['tasklist', '/fi', 'imagename eq asterixpc.exe', '/fo', 'csv', '/nh'],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.strip('"').split('","')
        if len(parts) > 1 and parts[0].lower() == 'asterixpc.exe':
            return int(parts[1])
    return None


def write(proc, addr, data):
    got = ctypes.c_size_t()
    return kernel32.WriteProcessMemory(proc, addr, data, len(data), ctypes.byref(got))


def read(proc, addr, size):
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t()
    if not kernel32.ReadProcessMemory(proc, addr, buf, size, ctypes.byref(got)):
        return None
    raw = buf.raw[:size]
    return int.from_bytes(raw, 'little') if size <= 4 else raw.hex(' ')


def main():
    p = pid()
    if not p:
        print('asterixpc.exe is not running')
        return
    proc = kernel32.OpenProcess(0x0008 | 0x0010 | 0x0020 | 0x0400, False, p)
    # the code in memory against asterixpc.exe on disk (.text: file offset == RVA)
    import hashlib
    exe = open(os.path.join(GAME, 'asterixpc.exe'), 'rb').read()
    mem = ctypes.create_string_buffer(0x5f000)
    got = ctypes.c_size_t()
    kernel32.ReadProcessMemory(proc, 0x401000, mem, 0x5f000, ctypes.byref(got))
    mem = mem.raw[:got.value]
    diffs, i = [], 0
    while i < len(mem):
        if mem[i] != exe[0x1000 + i]:
            j = i
            while j < len(mem) and mem[j] != exe[0x1000 + j]:
                j += 1
            diffs.append(f'{0x401000 + i:#x}: file {exe[0x1000 + i:0x1000 + j][:16].hex()} '
                         f'memory {mem[i:j][:16].hex()}')
            i = j
        i += 1
    report = [f'exe sha1 {hashlib.sha1(exe).hexdigest()}, read {got.value:#x} bytes of code, '
              f'{len(diffs)} differences'] + diffs[:40]
    print('\n'.join(report))
    # test: set the menu pad to 0 and the page copy to 0x7777; the menu input function
    # overwrites both every frame when it runs
    # init = 0: the track select input routine sets it back to 1 as soon as it runs past its
    # checks (main menu, CATAPULT CHASE selected); the item text routine only when the menu is rebuilt
    # probe: count how far the track select input routine gets, in the running game only
    # (stubs in the free tail of .text at 0x45ff00, counters at 0x45ffc0)
    import struct
    C = 0x45ffc0

    def jmp(frm, to):
        return b'\xe9' + struct.pack('<i', to - (frm + 5))
    stubs, at = [], 0x45ff00
    for counter, replaced, back in ((C, b'', 0x45fd8d),                      # entry
                                    (C + 4, bytes.fromhex('8b1d28fc4500'), 0x45fdd6),   # past checks
                                    (C + 8, bytes.fromhex('a32cfc4500'), 0x45fe2c)):    # key seen
        code = b'\xff\x05' + struct.pack('<I', counter) + replaced
        code += jmp(at + len(code), back)
        stubs.append((at, code))
        at += 32
    ok = all(write(proc, a_, c_) for a_, c_ in stubs) and write(proc, C, bytes(12))
    ok = ok and write(proc, 0x45fdd0, jmp(0x45fdd0, 0x45ff20) + b'\x90')
    ok = ok and write(proc, 0x45fe27, jmp(0x45fe27, 0x45ff40))
    ok = ok and write(proc, 0x4398ce, struct.pack('<i', 0x45ff00 - 0x4398d2))
    kernel32.FlushInstructionCache(proc, None, 0)
    print('probe installed:', bool(ok))
    FIELDS.append(('probe entry/checked/key', C, 12))
    print('marker written:', write(proc, 0x46fc5c, b'\0\0\0\0'), write(proc, 0x46fc48, b'\x77\x77'),
          write(proc, 0x45fc30, b'\0'))
    last = None
    with open(LOG, 'w', encoding='utf-8') as log:
        log.write(f'pid {p}, processes: {pids()}\n' + '\n'.join(report) + '\n')
        while True:
            state = {}
            for name, addr, size in FIELDS:
                if addr is None:
                    cfg = read(proc, 0x46fa8c, 4)
                    addr = cfg + 0x894 if cfg else 0
                state[name] = read(proc, addr, size)
            if state['page'] is None:                   # the game has closed
                break
            if state != last:
                line = time.strftime('%H:%M:%S ') + '  '.join(
                    f'{k}={v:#x}' if isinstance(v, int) else f'{k}={v}' for k, v in state.items())
                print(line)
                log.write(line + '\n')
                log.flush()
                last = state
            time.sleep(0.05)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
