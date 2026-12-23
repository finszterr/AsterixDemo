"""Track installer for the catapult race.

Every subfolder of the tracks folder is a track (bana.sfp, gate.dat, data.cp and, if present,
a map.png preview and var.asc race settings). Install copies them where the patched game finds them:

    tracks/Original   -> data/Catapu       (track 0)
    other tracks      -> data/Catap1 .. data/Catap9, names in data/catap.txt

In the game's main menu, left/right on CATAPULT CHASE then picks the track (needs the
track_select patch: py modding/exe_patch.py apply asterixpc.exe).
Start it with a double click on this file, or:  pyw track_selector.pyw
Without a window:  py track_selector.pyw --install
"""
import os
import re
import shutil
import sys

GAME = os.path.dirname(os.path.abspath(__file__))
TRACKS = os.path.join(GAME, 'tracks')
DATA = os.path.join(GAME, 'data')
FILES = ('bana.sfp', 'gate.dat', 'data.cp')
SETTINGS = 'var.asc'       # optional in a track folder: number of rocks and barrels, laps...
ORIGINAL = 'Original'
MAX_TRACKS = 10            # data/Catapu + Catap1..Catap9


def tracks():
    """Track folder names, Original first."""
    if not os.path.isdir(TRACKS):
        return []
    names = sorted(n for n in os.listdir(TRACKS)
                   if all(os.path.isfile(os.path.join(TRACKS, n, f)) for f in FILES))
    if ORIGINAL in names:
        names.remove(ORIGINAL)
        names.insert(0, ORIGINAL)
    return names


def menu_name(name):
    """The game font has upper case letters, digits and a little punctuation."""
    return re.sub(r'[^A-Z0-9 .\-!]', '', name.upper()).strip()[:16] or 'TRACK'   # 10 names fit the patch's 183 bytes


def install_all():
    """Copy every track into its data folder and write data/catap.txt. Returns the names."""
    names = tracks()
    if not names or names[0] != ORIGINAL:
        raise OSError(f'{TRACKS}\\{ORIGINAL} is missing: it is restored into data\\Catapu')
    names = names[:MAX_TRACKS]
    for i, name in enumerate(names):
        target = os.path.join(DATA, 'Catapu' if i == 0 else f'Catap{i}')
        os.makedirs(target, exist_ok=True)
        for f in FILES:
            shutil.copyfile(os.path.join(TRACKS, name, f), os.path.join(target, f))
        if i:      # race settings: the track's own var.asc or the original one
            own = os.path.join(TRACKS, name, SETTINGS)
            shutil.copyfile(own if os.path.isfile(own) else os.path.join(DATA, 'Catapu', SETTINGS),
                            os.path.join(target, SETTINGS))
    with open(os.path.join(DATA, 'catap.txt'), 'w', encoding='ascii', newline='\r\n') as fh:
        fh.write('\n'.join(menu_name(n) for n in names) + '\n')
    return names


def gui():
    import tkinter as tk
    from tkinter import messagebox

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title('Asterix Catapult Chase - tracks')
            self.names = tracks()
            left = tk.Frame(self)
            left.pack(side='left', fill='y', padx=10, pady=10)
            tk.Label(left, text='Tracks', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
            self.lb = tk.Listbox(left, height=16, width=28, font=('Segoe UI', 11),
                                 exportselection=False)
            self.lb.pack(fill='y', expand=True)
            for n in self.names:
                self.lb.insert('end', n)
            self.lb.bind('<<ListboxSelect>>', lambda e: self.preview())
            tk.Button(left, text='Install and play', font=('Segoe UI', 11, 'bold'),
                      command=self.play).pack(fill='x', pady=(8, 2))
            tk.Button(left, text='Install only', command=self.install).pack(fill='x')
            tk.Label(left, text='In the game: left/right on CATAPULT CHASE in the main menu '
                                'picks the track.', fg='gray30', wraplength=220,
                     justify='left').pack(anchor='w', pady=(8, 0))
            self.status = tk.Label(left, text='', fg='gray30', wraplength=220, justify='left')
            self.status.pack(anchor='w', pady=(4, 0))
            self.img_label = tk.Label(self, bg='black', width=500, height=420)
            self.img_label.pack(side='right', padx=10, pady=10)
            self.img = None
            if not self.names:
                self.status.config(text=f'No tracks found in {TRACKS}')
                return
            self.lb.selection_set(0)
            self.preview()

        def preview(self):
            sel = self.lb.curselection()
            path = os.path.join(TRACKS, self.names[sel[0]], 'map.png') if sel else ''
            if os.path.isfile(path):
                img = tk.PhotoImage(file=path)
                f = max(1, -(-max(img.width(), img.height()) // 500))
                self.img = img.subsample(f, f)
                self.img_label.config(image=self.img, width=self.img.width(),
                                      height=self.img.height())
            else:
                self.img = None
                self.img_label.config(image='', text='no preview', fg='white')

        def install(self):
            try:
                names = install_all()
            except OSError as e:
                messagebox.showerror('Error', str(e))
                return False
            self.status.config(text=f'Installed {len(names)} tracks.')
            return True

        def play(self):
            if self.install():
                self.launch = True
                self.destroy()

    app = App()
    app.launch = False
    app.mainloop()
    if app.launch:      # starts the game; with two displays it also runs the dual screen helper
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'play_dual_screen', os.path.join(GAME, 'play_dual_screen.pyw'))
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        launcher.main()


if __name__ == '__main__':
    if '--install' in sys.argv:
        for i, n in enumerate(install_all()):
            print(i, n, '->', 'data/Catapu' if i == 0 else f'data/Catap{i}')
    else:
        gui()
