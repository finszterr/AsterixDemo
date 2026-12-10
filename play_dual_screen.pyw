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
user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
user32.GetWindowDpiAwarenessContext.argtypes = [wintypes.HWND]
user32.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.GetDpiForWindow.argtypes = [wintypes.HWND]

PROCESS_ACCESS = 0x0008 | 0x0010 | 0x0020 | 0x0400    # VM_OPERATION, VM_READ, VM_WRITE, QUERY
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010

# real pixels everywhere, also with display scaling (otherwise Windows scales our coordinates)
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))    # per monitor aware v2
except AttributeError:
    user32.SetProcessDPIAware()


class MONITORINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]


def monitors():
    """[(x, y, w, h, primary)], primary first."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def each(hmon, _hdc, _rect, _):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        user32.GetMonitorInfoW(hmon, ctypes.byref(info))
        r = info.rcMonitor
        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top, bool(info.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, each, 0)
    return sorted(found, key=lambda m: not m[4])


def union(a, b):
    left, top = min(a[0], b[0]), min(a[1], b[1])
    right, bottom = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return left, top, right - left, bottom - top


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
    if len(monitors()) < 2:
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
    mons = monitors()
    main_rect = mons[0][:4]
    both_rect = union(mons[0], mons[1])         # the main display and the first other one
    log('monitors', mons, 'main', main_rect, 'both', both_rect)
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
    shown, since = None, 0
    while game.poll() is None:
        hwnd = game_window(game.pid) or hwnd
        target = both_rect if read(proc, DS_ACTIVE, 1) == b'\x01' else main_rect
        if target != shown:
            log('race on both displays' if target == both_rect else 'main display')
            since = time.time()
        if target == both_rect and 1 < time.time() - since < 1.15:
            client = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(client))
            ctx = user32.GetWindowDpiAwarenessContext(hwnd)
            log('in race: window', rect(hwnd), 'client', (client.right, client.bottom),
                'window dpi awareness', user32.GetAwarenessFromDpiAwarenessContext(ctx),
                'dpi', user32.GetDpiForWindow(hwnd))
        if rect(hwnd) != target:                # also when something puts it back
            place(hwnd, target)
        shown = target
        time.sleep(0.1)
    log('game ended')

if __name__ == '__main__':
    main()
