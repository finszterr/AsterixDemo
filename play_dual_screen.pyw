"""Start the game; with two displays, show the 2-player race on both of them.

The left player is shown on the left display, the right player on the right one, each like the
1-player game. Needs the dual_screen patch (py modding/exe_patch.py apply asterixpc.exe).

With two displays the game is started in a borderless dgVoodoo window on the main display
(dgVoodoo.conf is switched to windowed while the game loads, then put back) and the patch is
enabled in the game's memory. While a 2-player race with side by side views runs, a window on
each display shows one half of the game window, stretched to the display, as a live DWM
thumbnail; these windows never take the focus, so the keyboard still goes to the game.
With one display it only starts the game. What it does is written to play_dual_screen.log.
Start it with a double click, or:  pyw play_dual_screen.pyw
"""
import ctypes
import os
import struct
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
    DPI_SET = user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)), ctypes.get_last_error()
except AttributeError:
    DPI_SET = 'old', user32.SetProcessDPIAware()


class DEVMODEW(ctypes.Structure):
    _fields_ = [('dmDeviceName', ctypes.c_wchar * 32), ('dmSpecVersion', wintypes.WORD),
                ('dmDriverVersion', wintypes.WORD), ('dmSize', wintypes.WORD),
                ('dmDriverExtra', wintypes.WORD), ('dmFields', wintypes.DWORD),
                ('dmPositionX', ctypes.c_long), ('dmPositionY', ctypes.c_long),
                ('dmDisplayOrientation', wintypes.DWORD), ('dmDisplayFixedOutput', wintypes.DWORD),
                ('dmColor', ctypes.c_short), ('dmDuplex', ctypes.c_short),
                ('dmYResolution', ctypes.c_short), ('dmTTOption', ctypes.c_short),
                ('dmCollate', ctypes.c_short), ('dmFormName', ctypes.c_wchar * 32),
                ('dmLogPixels', wintypes.WORD), ('dmBitsPerPel', wintypes.DWORD),
                ('dmPelsWidth', wintypes.DWORD), ('dmPelsHeight', wintypes.DWORD),
                ('dmDisplayFlags', wintypes.DWORD), ('dmDisplayFrequency', wintypes.DWORD),
                ('rest', ctypes.c_byte * 32)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD),
                ('szDevice', ctypes.c_wchar * 32)]


def display_modes():
    """What the display driver says: device, position and resolution in real pixels."""
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def each(hmon, _hdc, _rect, _):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        user32.GetMonitorInfoW(hmon, ctypes.byref(info))
        mode = DEVMODEW()
        mode.dmSize = ctypes.sizeof(mode)
        user32.EnumDisplaySettingsW(info.szDevice, -1, ctypes.byref(mode))
        out.append((info.szDevice, (mode.dmPositionX, mode.dmPositionY),
                    (mode.dmPelsWidth, mode.dmPelsHeight)))
        return True

    user32.EnumDisplayMonitors(None, None, each, 0)
    return out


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


class DWM_THUMBNAIL_PROPERTIES(ctypes.Structure):
    _fields_ = [('dwFlags', wintypes.DWORD), ('rcDestination', wintypes.RECT),
                ('rcSource', wintypes.RECT), ('opacity', ctypes.c_ubyte),
                ('fVisible', wintypes.BOOL), ('fSourceClientAreaOnly', wintypes.BOOL)]


dwmapi = ctypes.WinDLL('dwmapi')
dwmapi.DwmRegisterThumbnail.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.POINTER(ctypes.c_void_p)]
dwmapi.DwmUpdateThumbnailProperties.argtypes = [ctypes.c_void_p,
                                                ctypes.POINTER(DWM_THUMBNAIL_PROPERTIES)]
dwmapi.DwmUnregisterThumbnail.argtypes = [ctypes.c_void_p]
dwmapi.DwmQueryThumbnailSourceSize.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.SIZE)]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                             wintypes.LPARAM)
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                   wintypes.DWORD] + [ctypes.c_int] * 4 + [
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE),
                ('hIcon', wintypes.HICON), ('hCursor', wintypes.HANDLE),
                ('hbrBackground', wintypes.HBRUSH), ('lpszMenuName', wintypes.LPCWSTR),
                ('lpszClassName', wintypes.LPCWSTR)]


_wndproc = WNDPROC(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
DWM_TNP_RECTDESTINATION, DWM_TNP_RECTSOURCE, DWM_TNP_OPACITY = 0x1, 0x2, 0x4
DWM_TNP_VISIBLE, DWM_TNP_SOURCECLIENTAREAONLY = 0x8, 0x10


class HalfView:
    """A borderless, never focused, topmost window on one display showing one half of the
    source window's client area as a DWM thumbnail."""
    registered = False

    def __init__(self, monitor, half):
        if not HalfView.registered:
            wc = WNDCLASSW(lpfnWndProc=_wndproc, lpszClassName='AsterixHalfView',
                           hbrBackground=ctypes.windll.gdi32.GetStockObject(4))     # black
            user32.RegisterClassW(ctypes.byref(wc))
            HalfView.registered = True
        self.monitor, self.half, self.thumb, self.source = monitor, half, None, None
        x, y, w, h = monitor[:4]
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                           'AsterixHalfView', 'Asterix', WS_POPUP,
                                           x, y, w, h, None, None, None, None)

    def move(self, monitor):
        """Follow the display: the game changes the display mode, which moves the displays."""
        if monitor[:4] != self.monitor[:4]:
            log('display moved: half', self.half, 'now on', monitor[:4])
            self.monitor = monitor
            user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), *monitor[:4], 0x10)

    def show(self, source):
        if self.source != source:
            self.hide()
            thumb = ctypes.c_void_p()
            hr = dwmapi.DwmRegisterThumbnail(self.hwnd, source, ctypes.byref(thumb))
            if hr:
                log('DwmRegisterThumbnail failed', hex(hr & 0xffffffff))
                return
            self.thumb, self.source = thumb, source
        client = wintypes.RECT()
        user32.GetClientRect(source, ctypes.byref(client))
        mid = client.right // 2
        props = DWM_THUMBNAIL_PROPERTIES()
        props.dwFlags = (DWM_TNP_RECTDESTINATION | DWM_TNP_RECTSOURCE | DWM_TNP_OPACITY |
                         DWM_TNP_VISIBLE | DWM_TNP_SOURCECLIENTAREAONLY)
        props.rcDestination = wintypes.RECT(0, 0, self.monitor[2], self.monitor[3])
        props.rcSource = (wintypes.RECT(0, 0, mid, client.bottom) if self.half == 0 else
                          wintypes.RECT(mid, 0, client.right, client.bottom))
        props.opacity, props.fVisible, props.fSourceClientAreaOnly = 255, True, True
        dwmapi.DwmUpdateThumbnailProperties(self.thumb, ctypes.byref(props))
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        # the game may make itself topmost: stay above it
        user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)

    def describe(self):
        size = wintypes.SIZE()
        hr = dwmapi.DwmQueryThumbnailSourceSize(self.thumb, ctypes.byref(size)) if self.thumb else -1
        return (f'half {self.half} on {self.monitor[:4]}: visible {bool(user32.IsWindowVisible(self.hwnd))}'
                f' window {rect(self.hwnd)} thumbnail {bool(self.thumb)} source size '
                f'{(size.cx, size.cy) if hr == 0 else hex(hr & 0xffffffff)}')

    def hide(self):
        user32.ShowWindow(self.hwnd, SW_HIDE)
        if self.thumb:
            dwmapi.DwmUnregisterThumbnail(self.thumb)
        self.thumb = self.source = None


def pump():
    msg = wintypes.MSG()
    while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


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
            line = 'WindowedAttributes                   = borderless, fullscreensize'
        lines.append(line)
    with open(CONF, 'w', encoding='ascii', newline='\r\n') as fh:
        fh.write('\n'.join(lines) + '\n')


def screenshot(monitor, path):
    """Save what one display shows as a 24-bit BMP (for the log)."""
    x, y, w, h = monitor[:4]
    gdi32 = ctypes.windll.gdi32
    gdi32.CreateCompatibleDC.restype = gdi32.CreateCompatibleBitmap.restype = wintypes.HANDLE
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HANDLE]
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    gdi32.BitBlt.argtypes = [wintypes.HANDLE] + [ctypes.c_int] * 4 + [wintypes.HANDLE] + \
        [ctypes.c_int] * 2 + [wintypes.DWORD]
    gdi32.GetDIBits.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.DeleteObject.argtypes = gdi32.DeleteDC.argtypes = [wintypes.HANDLE]
    user32.GetDC.restype = wintypes.HANDLE
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HANDLE]
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    gdi32.SelectObject(mem, bmp)
    gdi32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020 | 0x40000000)  # SRCCOPY|CAPTUREBLT
    stride = (w * 3 + 3) & ~3
    header = struct.pack('<IiiHHIIiiII', 40, w, h, 1, 24, 0, stride * h, 0, 0, 0, 0)
    info = ctypes.create_string_buffer(header, 40 + 16)
    bits = ctypes.create_string_buffer(stride * h)
    gdi32.GetDIBits(mem, bmp, 0, h, bits, info, 0)
    with open(path, 'wb') as fh:
        fh.write(b'BM' + struct.pack('<IHHI', 14 + 40 + stride * h, 0, 0, 54) + header + bits.raw)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, screen)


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
    left, right = sorted(mons[:2])              # the main display and the first other one
    log('monitors', mons)
    log('display modes', display_modes(), 'dpi awareness set', DPI_SET, 'system dpi',
        user32.GetDpiForSystem())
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
    views = [HalfView(left, 0), HalfView(right, 1)]
    active, since, logged_race, last_state = False, 0, False, 0
    while game.poll() is None:
        pump()
        hwnd = game_window(game.pid) or hwnd
        now = read(proc, DS_ACTIVE, 1) == b'\x01'
        if now != active:
            log('race on both displays' if now else 'main display')
            active, since, logged_race = now, time.time(), False
        if active and time.time() - last_state > 2:
            last_state = time.time()
            log('game window', rect(hwnd), 'minimized', bool(user32.IsIconic(hwnd)),
                'foreground', user32.GetForegroundWindow() == hwnd)
        mons = monitors()
        if len(mons) >= 2:
            for v, mon in zip(views, sorted(mons[:2])):
                v.move(mon)
        for v in views:
            if active and not user32.IsIconic(hwnd):
                v.show(hwnd)
            elif v.thumb:
                v.hide()
        if active and not logged_race and time.time() - since > 1:
            logged_race = True
            client = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(client))
            log('game window', rect(hwnd), 'client', (client.right, client.bottom), 'style',
                hex(user32.GetWindowLongW(hwnd, -16) & 0xffffffff), 'exstyle',
                hex(user32.GetWindowLongW(hwnd, -20) & 0xffffffff), 'foreground',
                user32.GetForegroundWindow() == hwnd)
            for v in views:
                log(v.describe())
            for i, mon in enumerate(mons[:2]):
                screenshot(mon, os.path.join(GAME, f'play_dual_screen_{i}.bmp'))
            log('screenshots saved: play_dual_screen_0.bmp (main), play_dual_screen_1.bmp')
        time.sleep(0.05)
    for v in views:
        v.hide()
    log('game ended')

if __name__ == '__main__':
    main()
