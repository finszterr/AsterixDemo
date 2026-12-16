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

FIELDS = [                          # name, address, size
    ('page', 0x46fcb4, 1), ('item', 0x46fcb5, 1), ('built', 0x46fcb8, 1),
    ('items', 0x4799c0, 4), ('menu pad', 0x46fc5c, 4),
    ('count', 0x45fc28, 4), ('sel', 0x45fc2c, 4), ('init', 0x45fc30, 1),
    ('pad0', 0x472fb0, 16), ('pad1', 0x472ff8, 16),
    ('hook', 0x4398cd, 5),
]


def pid():
    out = subprocess.run(['tasklist', '/fi', 'imagename eq asterixpc.exe', '/fo', 'csv', '/nh'],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.strip('"').split('","')
        if len(parts) > 1 and parts[0].lower() == 'asterixpc.exe':
            return int(parts[1])
    return None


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
    proc = kernel32.OpenProcess(0x0010 | 0x0400, False, p)
    last = None
    with open(LOG, 'w', encoding='utf-8') as log:
        while True:
            state = {name: read(proc, addr, size) for name, addr, size in FIELDS}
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
