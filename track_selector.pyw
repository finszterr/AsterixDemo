"""Track selector for the catapult race.

Every subfolder of the tracks folder is a track (bana.sfp, gate.dat, data.cp and, if present,
a map.png preview). The selected track's files are copied into data/Catapu, then the game starts.
Start it with a double click on this file, or:  pyw track_selector.pyw
"""
import os
import shutil
import subprocess
import tkinter as tk
from tkinter import messagebox

GAME = os.path.dirname(os.path.abspath(__file__))
TRACKS = os.path.join(GAME, 'tracks')
TARGET = os.path.join(GAME, 'data', 'Catapu')
FILES = ('bana.sfp', 'gate.dat', 'data.cp')
EXE = os.path.join(GAME, 'asterixpc.exe')
CURRENT = os.path.join(TRACKS, 'current.txt')


def tracks():
    if not os.path.isdir(TRACKS):
        return []
    return sorted(n for n in os.listdir(TRACKS)
                  if all(os.path.isfile(os.path.join(TRACKS, n, f)) for f in FILES))


def install(name):
    for f in FILES:
        shutil.copyfile(os.path.join(TRACKS, name, f), os.path.join(TARGET, f))
    with open(CURRENT, 'w', encoding='utf-8') as fh:
        fh.write(name)


def current():
    try:
        return open(CURRENT, encoding='utf-8').read().strip()
    except OSError:
        return None


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Asterix Catapult Chase - track selector')
        self.names = tracks()
        left = tk.Frame(self)
        left.pack(side='left', fill='y', padx=10, pady=10)
        tk.Label(left, text='Tracks', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.lb = tk.Listbox(left, height=16, width=28, font=('Segoe UI', 11), exportselection=False)
        self.lb.pack(fill='y', expand=True)
        for n in self.names:
            self.lb.insert('end', n)
        self.lb.bind('<<ListboxSelect>>', lambda e: self.preview())
        self.lb.bind('<Double-Button-1>', lambda e: self.play())
        tk.Button(left, text='Play', font=('Segoe UI', 11, 'bold'), command=self.play).pack(fill='x', pady=(8, 2))
        tk.Button(left, text='Install only', command=self.set_only).pack(fill='x')
        self.status = tk.Label(left, text='', fg='gray30', wraplength=220, justify='left')
        self.status.pack(anchor='w', pady=(8, 0))
        self.img_label = tk.Label(self, bg='black', width=500, height=420)
        self.img_label.pack(side='right', padx=10, pady=10)
        self.img = None
        if not self.names:
            self.status.config(text=f'No tracks found in {TRACKS}')
            return
        cur = current()
        i = self.names.index(cur) if cur in self.names else 0
        self.lb.selection_set(i)
        self.lb.see(i)
        self.preview()
        self.status.config(text=f'Installed track: {cur or "unknown"}')

    def selected(self):
        sel = self.lb.curselection()
        return self.names[sel[0]] if sel else None

    def preview(self):
        name = self.selected()
        path = os.path.join(TRACKS, name, 'map.png') if name else ''
        if os.path.isfile(path):
            img = tk.PhotoImage(file=path)
            f = max(1, -(-max(img.width(), img.height()) // 500))
            self.img = img.subsample(f, f)
            self.img_label.config(image=self.img, width=self.img.width(), height=self.img.height())
        else:
            self.img = None
            self.img_label.config(image='', text='no preview', fg='white')

    def set_only(self):
        name = self.selected()
        if name:
            try:
                install(name)
            except OSError as e:
                messagebox.showerror('Error', str(e))
                return
            self.status.config(text=f'Installed track: {name}')
            return name

    def play(self):
        if self.set_only():
            subprocess.Popen([EXE], cwd=GAME)
            self.destroy()


if __name__ == '__main__':
    App().mainloop()
