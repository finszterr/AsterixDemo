"""Online catapult race for up to four people, each on their own computer.

Start it with a double click, or:  pyw play_online.pyw
One player hosts and sends the room code to the others (chat, mail); they paste it and join. The
host picks the track and starts; the game opens by itself and goes straight to the race. Free
places are driven by the computer. Everybody needs the same version of this folder.
How it works: net_race.py and modding/net_asm.py.
"""
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import net_race as nr

SETTINGS = os.path.join(nr.GAME, 'play_online.json')
NO_WINDOW = 0x08000000
BG, CARD, INK, DIM, ACCENT = '#f4efe3', '#fffdf7', '#2e2a22', '#7a7263', '#b3421f'


def prepare():
    """Patches the exe and installs the tracks when needed -> '' or what went wrong."""
    def run(*cmd):
        p = subprocess.run([sys.executable.replace('pythonw', 'python'), *cmd], cwd=nr.GAME,
                           capture_output=True, text=True, creationflags=NO_WINDOW)
        nr.log(*cmd, p.returncode, p.stdout[-300:], p.stderr[-300:])
        return p.returncode == 0
    if not nr.patched():
        ok = run(os.path.join('modding', 'exe_patch.py'), 'apply', 'asterixpc.exe')
        if not ok or not nr.patched():
            return ('asterixpc.exe could not be prepared. Close the game and try again; '
                    'details are in play_online.log.')
    if len(nr.game_tracks()) < 2 and not run('track_selector.pyw', '--install'):
        return 'The tracks could not be installed; details are in play_online.log.'
    return ''


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Asterix Catapult Chase - online')
        self.configure(bg=BG, padx=18, pady=16)
        self.resizable(False, False)
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', background=BG, foreground=INK, font=('Segoe UI', 10))
        style.configure('TButton', padding=6)
        style.configure('Go.TButton', background=ACCENT, foreground='white', font=('Segoe UI', 11, 'bold'))
        style.map('Go.TButton', background=[('disabled', '#cfc6b4'), ('active', '#c9552f')])
        self.room, self.link, self.page = None, nr.GameLink(), None
        self.asked_stun = False
        try:
            with open(SETTINGS, encoding='utf-8') as fh:
                self.settings = json.load(fh)
        except (OSError, ValueError):
            self.settings = {}
        self.protocol('WM_DELETE_WINDOW', self.quit_app)
        self.start_page()
        self.after(100, self.refresh)

    def new_page(self):
        if self.page:
            self.page.destroy()
        self.page = tk.Frame(self, bg=BG)
        self.page.pack(fill='both')
        return self.page

    def label(self, parent, text='', size=10, bold=False, color=INK, **kw):
        w = tk.Label(parent, text=text, bg=parent['bg'], fg=color, justify='left', anchor='w',
                     font=('Segoe UI', size, 'bold' if bold else 'normal'), wraplength=kw.pop('wrap', 470))
        return w

    # ---- first page
    def start_page(self, message=''):
        p = self.new_page()
        self.label(p, 'Online catapult race', 17, True).pack(anchor='w')
        self.label(p, 'Up to four people; the computer drives the free catapults.',
                   color=DIM).pack(anchor='w', pady=(0, 12))
        row = tk.Frame(p, bg=BG)
        row.pack(fill='x', pady=(0, 12))
        self.label(row, 'Your name').pack(side='left')
        self.nick = tk.StringVar(value=self.settings.get('nick', 'Player'))
        ttk.Entry(row, textvariable=self.nick, width=20).pack(side='left', padx=10)
        box = tk.Frame(p, bg=CARD, padx=14, pady=12)
        box.pack(fill='x', pady=(0, 10))
        self.label(box, 'Host a race', 12, True).pack(anchor='w')
        self.label(box, 'You get a room code to send to your friends.', color=DIM).pack(anchor='w', pady=(0, 6))
        self.host_button = ttk.Button(box, text='Open a room', style='Go.TButton', command=self.host)
        self.host_button.pack(anchor='w')
        box = tk.Frame(p, bg=CARD, padx=14, pady=12)
        box.pack(fill='x')
        self.label(box, 'Join a friend', 12, True).pack(anchor='w')
        self.label(box, 'Paste the room code you were sent.', color=DIM).pack(anchor='w', pady=(0, 6))
        self.code = tk.StringVar()
        e = ttk.Entry(box, textvariable=self.code, width=62)
        e.pack(fill='x', pady=(0, 8))
        e.bind('<Return>', lambda _: self.join())
        self.join_button = ttk.Button(box, text='Join', style='Go.TButton', command=self.join)
        self.join_button.pack(anchor='w')
        self.status = self.label(p, message, color=ACCENT)
        self.status.pack(anchor='w', pady=(10, 0))

    def enter(self, make):
        """Prepares the game in the background, then opens the room."""
        self.settings['nick'] = self.nick.get()
        try:
            with open(SETTINGS, 'w', encoding='utf-8') as fh:
                json.dump(self.settings, fh)
        except OSError:
            pass
        self.host_button.config(state='disabled')
        self.join_button.config(state='disabled')
        self.status.config(text='Preparing the game...')
        result = []
        threading.Thread(target=lambda: result.append(prepare()), daemon=True).start()

        def wait():
            if not result:
                self.after(100, wait)
            elif result[0]:
                self.start_page(result[0])
            else:
                try:
                    self.room = make()
                except (OSError, ValueError) as e:
                    self.start_page(str(e))
                    return
                self.room.start()
                self.room_page()
        wait()

    def host(self):
        def make():
            room = nr.Host(self.nick.get(), self.link)
            threading.Thread(target=room.open_network, daemon=True).start()
            return room
        self.enter(make)

    def join(self):
        code = self.code.get()
        try:
            nr.read_code(code)
        except ValueError as e:
            self.status.config(text=str(e))
            return
        self.asked_stun = False
        self.enter(lambda: nr.Guest(self.nick.get(), self.link, code, port=0))

    # ---- the room
    def room_page(self):
        p = self.new_page()
        host = self.is_host = isinstance(self.room, nr.Host)
        self.label(p, 'Your room' if host else 'Room', 17, True).pack(anchor='w', pady=(0, 6))
        if host:
            box = tk.Frame(p, bg=CARD, padx=14, pady=10)
            box.pack(fill='x', pady=(0, 10))
            self.label(box, 'Room code', 10, True).pack(anchor='w')
            row = tk.Frame(box, bg=CARD)
            row.pack(fill='x', pady=4)
            self.code_text = tk.StringVar(value='being made...')
            ttk.Entry(row, textvariable=self.code_text, width=54, state='readonly').pack(side='left')
            self.copy_button = ttk.Button(row, text='Copy', width=8, state='disabled',
                                          command=lambda: self.copy(self.room.code))
            self.copy_button.pack(side='left', padx=(8, 0))
            self.net_label = self.label(box, '', color=DIM)
            self.net_label.pack(anchor='w')
        box = tk.Frame(p, bg=CARD, padx=14, pady=10)
        box.pack(fill='x', pady=(0, 10))
        self.rows = []
        for _ in range(4):
            row = tk.Frame(box, bg=CARD)
            row.pack(fill='x', pady=2)
            name, fig, note = (self.label(row, size=11), self.label(row, color=DIM), self.label(row, color=DIM))
            name.config(width=17)
            fig.config(width=14)
            name.pack(side='left')
            fig.pack(side='left')
            note.pack(side='left')
            self.rows.append((name, fig, note))
        row = tk.Frame(p, bg=BG)
        row.pack(fill='x', pady=(0, 10))
        self.label(row, 'Your figure').pack(side='left')
        self.figure = ttk.Combobox(row, values=nr.FIGURES, state='readonly', width=14)
        self.figure.pack(side='left', padx=(8, 18))
        self.figure.bind('<<ComboboxSelected>>', lambda _: self.room.set_figure(self.figure.current()))
        self.label(row, 'Track').pack(side='left')
        if host:
            self.figure.current(0)
            names = nr.game_tracks()
            self.track = ttk.Combobox(row, values=names, state='readonly', width=18)
            self.track.current(0)
            self.track.pack(side='left', padx=8)
            self.track.bind('<<ComboboxSelected>>', lambda _: self.room.set_track(self.track.get()))
        else:
            self.track = self.label(row, '', bold=True)
            self.track.pack(side='left', padx=8)
        row = tk.Frame(p, bg=BG)
        row.pack(fill='x')
        if host:
            self.go = ttk.Button(row, text='Start the race', style='Go.TButton',
                                 command=lambda: self.room.start_race())
            self.go.pack(side='left')
        ttk.Button(row, text='Leave the room', command=self.leave).pack(side='right')
        self.status = self.label(p, '', color=ACCENT)
        self.status.pack(anchor='w', pady=(8, 0))
        self.reply_box = tk.Frame(p, bg=CARD, padx=14, pady=10)
        self.reply_text = tk.StringVar()
        if host:
            self.label(self.reply_box, 'A friend gets no answer? Paste their reply code here.',
                       color=DIM).pack(anchor='w')
        else:
            self.label(self.reply_box, 'No answer yet. Send this reply code to the host, who pastes it into '
                                       'their window. Keep this window open.').pack(anchor='w')
        row = tk.Frame(self.reply_box, bg=CARD)
        row.pack(fill='x', pady=(4, 0))
        ttk.Entry(row, textvariable=self.reply_text, width=54,
                  state='normal' if host else 'readonly').pack(side='left')
        ttk.Button(row, text='Connect' if host else 'Copy', width=8,
                   command=self.use_reply if host else lambda: self.copy(self.reply_text.get())
                   ).pack(side='left', padx=(8, 0))
        self.label(p, 'In the race: hold Esc for two seconds to leave it; the computer then drives on. '
                      'There is no pause.', 9, color=DIM).pack(anchor='w', side='bottom', pady=(10, 0))
        if host:
            self.reply_box.pack(fill='x', pady=(10, 0))

    def copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def use_reply(self):
        try:
            self.room.reply_code(self.reply_text.get())
            self.reply_text.set('')
            self.room.info = 'Calling your friend...'
        except ValueError as e:
            messagebox.showwarning('Reply code', str(e), parent=self)

    def refresh(self):
        try:
            if self.room:
                self.show(self.room)
        finally:
            self.after(150, self.refresh)

    def show(self, room):
        host = self.is_host
        if not host and room.refused:
            why = room.refused
            self.leave()
            self.start_page(why)
            return
        with room.lock:
            if host:
                figures = room._figures()
                people = [dict(nick=p.nick, figure=f, ready=p.ready, ping=p.ping * 1000)
                          for p, f in zip(room.players, figures)]
                me, stop = 0, room.can_start()
            else:
                people, me = list(room.players), getattr(room, 'you', -1)
            info, race, desync = room.info, room.race, room.desync
        used = [p['figure'] for p in people]
        rest = [f for f in range(4) if f not in used]
        for i, (name, fig, note) in enumerate(self.rows):
            if i < len(people):
                p = people[i]
                extra = p['ready'] or ('host' if i == 0 else f"{p['ping']:.0f} ms")
                name.config(text=p['nick'] + (' (you)' if i == me else ''), fg=INK)
                fig.config(text=nr.FIGURES[p['figure']])
                note.config(text=extra, fg=ACCENT if p['ready'] else DIM)
            else:
                known = host or room.host
                name.config(text='Computer' if known else '', fg=DIM)
                fig.config(text=nr.FIGURES[rest[i - len(people)]] if known else '')
                note.config(text='')
        if race and race.frames:
            info = 'The race is on.'
        if race and race.launched and not race.started and race.told:
            info = 'The game is opening. Go on to the main menu if it stops at a screen before it.'
        elif race and race.launched and not race.told:
            info = 'Waiting for the game: close its results screen.'
        if desync:
            info = f'The computers no longer show the same race ({desync}). Please keep play_online.log.'
        if host:
            if room.code and self.code_text.get() != room.code:
                self.code_text.set(room.code)
                self.copy_button.config(state='normal')
            self.net_label.config(text=room.net_state)
            self.go.config(state='disabled' if stop else 'normal')
            if stop and not race:
                info = stop
        else:
            self.track.config(text=room.track if room.host else '')
            if 0 <= me < len(people) and self.figure.current() < 0:
                self.figure.current(people[me]['figure'])
            if not room.host and time.monotonic() - room.created > 6:
                if not self.asked_stun:
                    self.asked_stun = True
                    threading.Thread(target=room.ask_stun, daemon=True).start()
                elif time.monotonic() - room.created > 8:
                    code = room.reply()
                    if self.reply_text.get() != code:
                        self.reply_text.set(code)
                    self.reply_box.pack(fill='x', pady=(10, 0))
            elif room.host and self.reply_box.winfo_ismapped():
                self.reply_box.pack_forget()
        self.status.config(text=info)

    def leave(self, ask=True):
        room = self.room
        if room and room.race and ask and not messagebox.askyesno(
                'Leave', 'A race is running. Leave the room anyway?', parent=self):
            return False
        self.room = None
        if room:
            threading.Thread(target=room.close).start()      # tells the others and the router
        self.start_page()
        return True

    def quit_app(self):
        if self.leave():
            self.destroy()


if __name__ == '__main__':
    try:
        import ctypes
        ctypes.WinDLL('user32').SetProcessDPIAware()
    except (OSError, AttributeError):
        pass
    App().mainloop()
