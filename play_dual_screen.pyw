"""Start the game; with two displays, show the 2-player race on both of them.

The left player is shown on the left display, the right player on the right one, each like the
1-player game. Needs the dual_screen patch (py modding/exe_patch.py apply asterixpc.exe).

With two displays the game is started in a borderless dgVoodoo window (dgVoodoo.conf is switched
to windowed while the game loads, then put back), which this script keeps on the main display
and stretches over the whole desktop (both displays) while a 2-player race with side by side
views runs. It also enables the patch in the game's memory. With one display it only starts the
game. What it does is written to play_dual_screen.log.
Start it with a double click, or:  pyw play_dual_screen.pyw
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

GAME = os.path.dirname(os.path.abspath(__file__))
EXE = os.path.join(GAME, 'asterixpc.exe')
CONF = os.path.join(GAME, 'dgVoodoo.conf')
CONF_BACKUP = CONF + '.fullscreen'
LOG = os.path.join(GAME, 'play_dual_screen.log')

DS_ACTIVE = 0x45fea0        # set by the game while a dual screen race runs
DS_ENABLE = 0x45fea1        # set by this script
CAMERA_HOOK = 0x4142cc      # first byte 0xe9 when the dual_screen patch is applied

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.ReadProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
kernel32.WriteProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID,
                                        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

PROCESS_ACCESS = 0x0008 | 0x0010 | 0x0020 | 0x0400    # VM_OPERATION, VM_READ, VM_WRITE, QUERY
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SM_CXSCREEN, SM_CYSCREEN, SM_CMONITORS = 0, 1, 80
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010


def read(proc, addr, size):
    buf, got = ctypes.create_string_buffer(size), ctypes.c_size_t()
    if not kernel32.ReadProcessMemory(proc, addr, buf, size, ctypes.byref(got)):
        return None
    return buf.raw


def write(proc, addr, data):
    got = ctypes.c_size_t()
    return kernel32.WriteProcessMemory(proc, addr, data, len(data), ctypes.byref(got))


def game_window(pid):
    """The largest visible top-level window of the game process."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            found.append(((r.right - r.left) * (r.bottom - r.top), hwnd))
        return True

    user32.EnumWindows(each, 0)
    return max(found)[1] if found else None


def rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def log(*parts):
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(time.strftime('%H:%M:%S ') + ' '.join(str(p) for p in parts) + '\n')


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def restore_conf():
    if os.path.exists(CONF_BACKUP):
        os.replace(CONF_BACKUP, CONF)


def windowed_conf():
    """dgVoodoo reads its config when the game starts: switch it to a borderless window."""
    restore_conf()                              # left over from a crash
    text = open(CONF, encoding='ascii').read()
    os.replace(CONF, CONF_BACKUP)
    lines = []
    for line in text.splitlines():
        key = line.split('=')[0].strip()
        if key == 'FullScreenMode':
            line = 'FullScreenMode                       = false'
        elif key == 'WindowedAttributes':
            line = 'WindowedAttributes                   = borderless'
        lines.append(line)
    with open(CONF, 'w', encoding='ascii', newline='\r\n') as fh:
        fh.write('\n'.join(lines) + '\n')


moves = 0


def place(hwnd, target):
    global moves
    ok = user32.SetWindowPos(hwnd, None, *target, SWP_NOZORDER | SWP_NOACTIVATE)
    moves += 1
    if moves <= 30:                             # keep the log short if something fights back
        log('move', hwnd, class_name(hwnd), 'to', target, 'ok' if ok else
            f'failed ({ctypes.get_last_error()})', '->', rect(hwnd))


def message(text):
    user32.MessageBoxW(None, text, 'Asterix dual screen', 0x30)


def main():
    if user32.GetSystemMetrics(SM_CMONITORS) < 2:
        subprocess.Popen([EXE], cwd=GAME)       # one display: nothing to do
        return
    open(LOG, 'w').close()
    windowed_conf()
    try:
        game = subprocess.Popen([EXE], cwd=GAME)
        proc = kernel32.OpenProcess(PROCESS_ACCESS, False, game.pid)
        hwnd = None
        for _ in range(300):                    # wait for the game window (dgVoodoo is loaded)
            hwnd = game_window(game.pid)
            if hwnd or game.poll() is not None:
                break
            time.sleep(0.1)
    finally:
        restore_conf()
    main_rect = (0, 0, user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN))
    both_rect = tuple(user32.GetSystemMetrics(i) for i in (SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
                                                          SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN))
    log('monitors', user32.GetSystemMetrics(SM_CMONITORS), 'main', main_rect, 'all', both_rect)
    log('window', hwnd, hwnd and class_name(hwnd), hwnd and rect(hwnd))
    if not proc or not hwnd:
        log('no process or window')
        return
    hook = read(proc, CAMERA_HOOK, 1)
    if hook != b'\xe9':
        log('no dual_screen patch', hook)
        message('asterixpc.exe has no dual_screen patch:\n'
                'py modding\\exe_patch.py apply asterixpc.exe')
    else:
        write(proc, DS_ENABLE, b'\x01')
    shown = None
    while game.poll() is None:
        hwnd = game_window(game.pid) or hwnd
        target = both_rect if read(proc, DS_ACTIVE, 1) == b'\x01' else main_rect
        if target != shown:
            log('race on both displays' if target == both_rect else 'main display')
        if rect(hwnd) != target:                # also when something puts it back
            place(hwnd, target)
        shown = target
        time.sleep(0.1)
    log('game ended')

if __name__ == '__main__':
    main()
