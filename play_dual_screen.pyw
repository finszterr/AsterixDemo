"""Start the game; with two displays, show the 2-player race on both of them.

The left player is shown on the left display, the right player on the right one, each like the
1-player game. Needs the dual_screen patch (py modding/exe_patch.py apply asterixpc.exe) and
dgVoodoo's fake fullscreen (FullscreenAttributes = fake in dgVoodoo.conf).

While the game runs this script enables the patch in the game's memory, and when a 2-player
race with side by side views starts it stretches the game window over the whole desktop (both
displays); after the race the window goes back. With one display it only starts the game.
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
SM_CMONITORS = 80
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


def message(text):
    user32.MessageBoxW(None, text, 'Asterix dual screen', 0x30)


def main():
    game = subprocess.Popen([EXE], cwd=GAME)
    if user32.GetSystemMetrics(SM_CMONITORS) < 2:
        return                                  # one display: nothing to do
    proc = kernel32.OpenProcess(PROCESS_ACCESS, False, game.pid)
    if not proc:
        message('Cannot open the game process; the race stays on one display.')
        return
    # wait until the exe is mapped, check the patch, then enable it
    for _ in range(100):
        hook = read(proc, CAMERA_HOOK, 1)
        if hook or game.poll() is not None:
            break
        time.sleep(0.1)
    if hook != b'\xe9':
        message('asterixpc.exe has no dual_screen patch:\n'
                'py modding\\exe_patch.py apply asterixpc.exe')
        return
    write(proc, DS_ENABLE, b'\x01')

    spanned = None          # (hwnd, original rect) while the window covers both displays
    while game.poll() is None:
        active = read(proc, DS_ACTIVE, 1) == b'\x01'
        if active:
            hwnd = spanned[0] if spanned else game_window(game.pid)
            if hwnd:
                target = (user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
                          user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
                          user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
                          user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
                if not spanned:
                    spanned = (hwnd, rect(hwnd))
                if rect(hwnd) != target:        # also when something puts it back
                    user32.SetWindowPos(hwnd, None, *target, SWP_NOZORDER | SWP_NOACTIVATE)
        elif spanned:
            hwnd, original = spanned
            user32.SetWindowPos(hwnd, None, *original, SWP_NOZORDER | SWP_NOACTIVATE)
            spanned = None
        time.sleep(0.1)


if __name__ == '__main__':
    main()
