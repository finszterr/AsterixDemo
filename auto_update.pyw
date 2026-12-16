"""Keep this folder in step with GitHub, for the machine the game is played on.

Every 30 seconds: git fetch; when origin/main has moved, the folder is set to it (git reset --hard,
so a rewritten history is followed too), the exe patches are applied again and the tracks are
installed again (track_selector.pyw --install). Nothing happens
while the game is running (asterixpc.exe is locked then). Untracked files (installed tracks,
logs) are left alone. What it does is written to auto_update.log.

Run it once:            pyw auto_update.pyw --once
Start it at every logon (run once in PowerShell, from this folder):
    schtasks /create /tn "AsterixDemo auto update" /sc onlogon /f /tr "pyw.exe \"$PWD\\auto_update.pyw\""
    schtasks /run /tn "AsterixDemo auto update"
Stop it at logon:       schtasks /delete /tn "AsterixDemo auto update" /f
"""
import os
import subprocess
import sys
import time

GAME = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(GAME, 'auto_update.log')
INTERVAL = 30
NO_WINDOW = 0x08000000


def log(text):
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(time.strftime('%Y-%m-%d %H:%M:%S ') + text + '\n')


def run(*cmd):
    p = subprocess.run(cmd, cwd=GAME, capture_output=True, text=True, creationflags=NO_WINDOW)
    return p.returncode, (p.stdout + p.stderr).strip()


def game_running():
    _, out = run('tasklist', '/fi', 'imagename eq asterixpc.exe', '/fo', 'csv', '/nh')
    return 'asterixpc.exe' in out.lower()


def update(patch=True):
    code, out = run('git', 'fetch', '--quiet', 'origin')
    if code:
        log('fetch failed: ' + out)
        return
    _, head = run('git', 'rev-parse', 'HEAD')
    _, remote = run('git', 'rev-parse', 'origin/main')
    if head == remote:
        return
    if game_running():
        return                                  # try again when the game is closed
    code, out = run('git', 'reset', '--hard', 'origin/main')
    if code:
        log('update failed: ' + out)
        return
    _, subject = run('git', 'log', '-1', '--format=%h %s')
    log('updated to ' + subject)
    if patch:
        code, out = run(sys.executable, os.path.join('modding', 'exe_patch.py'), 'apply',
                        'asterixpc.exe')
        log(('patched' if code == 0 else 'patch failed') + ': ' + ' | '.join(out.splitlines()))
    code, out = run(sys.executable, 'track_selector.pyw', '--install')
    log(('tracks installed' if code == 0 else 'track install failed') + ': ' + ' | '.join(out.splitlines()))


def main():
    patch = '--no-patch' not in sys.argv
    if '--once' in sys.argv:
        update(patch)
        return
    log('started')
    while True:
        try:
            update(patch)
        except Exception as e:                  # keep running: network, locked files, ...
            log(f'error: {e!r}')
        time.sleep(INTERVAL)


if __name__ == '__main__':
    main()
