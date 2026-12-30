"""Network part of the online race; play_online.pyw is its window. Only the standard library is used.

Every computer runs the whole race (exe patch `online_race`, modding/net_asm.py) and needs the same
controls in the same frame. The host collects the controls, makes one frame every 30 ms and sends
it to everybody, over UDP. A frame holds direction, strength and button presses of all four cars.
Each packet repeats every frame the other side has not confirmed yet, so a lost packet costs
nothing. The host never waits for anyone: when the controls of a player are late their last ones
are used, and after TIMEOUT seconds the computer drives their car. When the host disappears, every
player finishes the race on their own computer, against computer drivers.

The room code holds a random key and the addresses of the host. Packets without the key are
ignored, so only people who were given the code can join.
"""
import base64
import collections
import ctypes
import hashlib
import json
import os
import random
import re
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

GAME = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(GAME, 'modding'))
import net_asm  # noqa: E402
import net_code  # noqa: E402

EXE = os.path.join(GAME, 'asterixpc.exe')
LOG = os.path.join(GAME, 'play_online.log')
PORT = 27816
TICK = 0.030                    # one frame of the race
TIMEOUT = 6.0                   # without a packet: connection lost
LOAD_TIMEOUT = 120              # the race starts without computers that are not ready by then
FIGURES = ('Asterix', 'Cacofonix', 'Obelix', 'Mrs Geriatrix')
MAX_PLAYERS = 4
STUN = ('stun.l.google.com', 19302)
F = net_asm.FIELD
MENU, LOADED, RACING, OVER = 1, 2, 3, 4         # PHASE in the game's memory

MAGIC = b'AXN1'
KEY_LEN = 6
T_LOBBY, T_HELLO, T_INPUT, T_FRAMES, T_BYE, T_PUNCH = range(6)
FRAME = struct.Struct('<' + 'HHBB' * 4)         # per car: direction, strength, buttons, gone
INPUT = struct.Struct('<IIHH4sbII')             # race, next frame, direction, strength, press counters,
#                                                 phase, frame and value of a check
FRAMES = struct.Struct('<III')                  # race, first frame, frames made so far
NO_TICK = 0xffffffff
MAX_FRAMES = 45                                 # in one packet (below 1200 bytes)


def log(*parts):
    try:
        with open(LOG, 'a', encoding='utf-8') as fh:
            fh.write(time.strftime('%H:%M:%S ') + ' '.join(map(str, parts)) + '\n')
    except OSError:
        pass


# ---- room code ---------------------------------------------------------------------------------

def make_code(key, addrs):
    data = key + b''.join(socket.inet_aton(ip) + struct.pack('>H', port) for ip, port in addrs)
    text = base64.b32encode(data + hashlib.sha1(data).digest()[:2]).decode().rstrip('=')
    return '-'.join(text[i:i + 5] for i in range(0, len(text), 5))


def read_code(text):
    """-> key, addresses; ValueError when mistyped."""
    text = re.sub(r'[^A-Z2-7]', '', text.upper())
    try:
        data = base64.b32decode(text + '=' * (-len(text) % 8))
    except ValueError:
        raise ValueError('This is not a room code.') from None
    body, check = data[:-2], data[-2:]
    n = len(body) - KEY_LEN
    if n < 6 or n % 6 or hashlib.sha1(body).digest()[:2] != check:
        raise ValueError('This is not a complete room code.')
    addrs = [(socket.inet_ntoa(body[i:i + 4]), struct.unpack('>H', body[i + 4:i + 6])[0])
             for i in range(KEY_LEN, len(body), 6)]
    return body[:KEY_LEN], [a for a in addrs if a[1]]


def local_ips():
    ips = []
    try:                                        # the address used for the internet
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('192.0.2.1', 9))             # sends nothing
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:                                        # and all others (VPN adapters)
        ips += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [ip for ip in dict.fromkeys(ips) if not ip.startswith(('127.', '169.254.', '0.'))][:4]


# ---- router ------------------------------------------------------------------------------------

class Upnp:
    """Asks the router to pass a UDP port on to this computer."""

    def __init__(self):
        self.url = self.service = None

    @staticmethod
    def _open(req):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=4) as r:
            return r.read(200000).decode('utf-8', 'replace')

    def find(self):
        found = []
        for ip in local_ips():
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.bind((ip, 0))
                s.settimeout(0.5)
                for st in ('urn:schemas-upnp-org:device:InternetGatewayDevice:1',
                           'urn:schemas-upnp-org:service:WANIPConnection:1'):
                    s.sendto(('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n'
                              f'MAN: "ssdp:discover"\r\nMX: 2\r\nST: {st}\r\n\r\n').encode(),
                             ('239.255.255.250', 1900))
                end = time.time() + 2.5
                while time.time() < end:
                    try:
                        data, addr = s.recvfrom(4096)
                    except socket.timeout:
                        continue
                    m = re.search(rb'(?im)^location:\s*(\S+)', data)
                    if m:
                        url = m[1].decode('ascii', 'replace')
                        # only the device that answered, and only plain http
                        if urllib.parse.urlsplit(url).hostname == addr[0] and url.startswith('http://'):
                            found.append((ip, url))
            except OSError:
                pass
            finally:
                s.close()
        for ip, url in dict.fromkeys(found):
            try:
                xml = self._open(url)
            except (OSError, ValueError):
                continue
            for block in re.findall(r'(?s)<service>.*?</service>', xml):
                kind = re.search(r'<serviceType>\s*(\S*:WAN(?:IP|PPP)Connection:\d)\s*<', block)
                control = re.search(r'<controlURL>\s*(\S+?)\s*<', block)
                if kind and control:
                    target = urllib.parse.urljoin(url, control[1])
                    if urllib.parse.urlsplit(target).hostname == urllib.parse.urlsplit(url).hostname:
                        self.ip, self.url, self.service = ip, target, kind[1]
                        return True
        return False

    def call(self, action, **args):
        body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                f'<u:{action} xmlns:u="{self.service}">'
                + ''.join(f'<{k}>{v}</{k}>' for k, v in args.items())
                + f'</u:{action}></s:Body></s:Envelope>')
        return self._open(urllib.request.Request(self.url, body.encode(), {
            'Content-Type': 'text/xml; charset="utf-8"', 'SOAPAction': f'"{self.service}#{action}"'}))

    def add(self, port):
        """-> the router's internet address."""
        args = dict(NewRemoteHost='', NewExternalPort=port, NewProtocol='UDP', NewInternalPort=port,
                    NewInternalClient=self.ip, NewEnabled=1, NewPortMappingDescription='Game')
        try:
            self.call('AddPortMapping', **args, NewLeaseDuration=14400)
        except OSError:                         # some routers only take permanent ones
            self.call('AddPortMapping', **args, NewLeaseDuration=0)
        m = re.search(r'<NewExternalIPAddress>\s*([\d.]+)', self.call('GetExternalIPAddress'))
        return m[1] if m else None

    def remove(self, port):
        self.call('DeletePortMapping', NewRemoteHost='', NewExternalPort=port, NewProtocol='UDP')


def stun_request():
    return struct.pack('>HHI', 1, 0, 0x2112a442) + os.urandom(12)


def stun_answer(data, request):
    """-> (address, port) of this socket as the internet sees it, or None."""
    if len(data) < 20 or data[:2] != b'\x01\x01' or data[4:20] != request[4:20]:
        return None
    i = 20
    while i + 4 <= len(data):
        kind, n = struct.unpack_from('>HH', data, i)
        v = data[i + 4:i + 4 + n]
        if kind in (1, 0x20) and len(v) >= 8 and v[1] == 1:
            port, ip = struct.unpack('>HI', v[2:8])
            if kind == 0x20:
                port, ip = port ^ 0x2112, ip ^ 0x2112a442
            return socket.inet_ntoa(struct.pack('>I', ip)), port
        i += 4 + (n + 3 & ~3)
    return None


# ---- the game ----------------------------------------------------------------------------------

def patched():
    """Has asterixpc.exe the current online_race patch?"""
    try:
        with open(EXE, 'rb') as fh:
            data = fh.read()
    except OSError:
        return False
    o = net_code.ORG - 0x48b000 + 0x70000
    return data[o:o + len(net_code.CODE)] == net_code.CODE


def game_tracks():
    """Names of the installed tracks; the position is the track number."""
    try:
        with open(os.path.join(GAME, 'data', 'catap.txt'), encoding='ascii', errors='replace') as fh:
            names = [ln.strip() for ln in fh if ln.strip()][:10]
    except OSError:
        names = []
    return names or ['ORIGINAL']


def fingerprint(track):
    """Check value of everything that decides how a race runs; None without that track."""
    names = game_tracks()
    if track not in names:
        return None
    n = names.index(track)
    h = hashlib.sha1()
    folder = os.path.join(GAME, 'data', f'Catap{n}' if n else 'Catapu')
    files = [os.path.join(folder, f) for f in ('bana.sfp', 'gate.dat', 'data.cp', 'var.asc')]
    files.append(os.path.join(GAME, 'data', 'Catapu', 'catapult.aix'))
    for path in [EXE] + files:
        try:
            with open(path, 'rb') as fh:
                data = fh.read()
        except OSError:
            data = b'-'
        if path.endswith('.asc'):
            data = data.replace(b'\r\n', b'\n')
        h.update(struct.pack('<I', len(data)) + data)
    return h.hexdigest()[:16]


class GameLink:
    """Reads and writes the block at net_asm.NET in the running game."""

    def __init__(self):
        self.proc = self.handle = None
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        for f in (k.ReadProcessMemory, k.WriteProcessMemory):
            f.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                          ctypes.POINTER(ctypes.c_size_t)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        self.k = k

    def start(self):
        if self.alive():
            return
        self.close()
        self.proc = subprocess.Popen([EXE], cwd=GAME)
        self.handle = self.k.OpenProcess(0x0438, False, self.proc.pid)   # memory access, query

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle)
        self.handle = None

    def read(self, addr, size):
        buf, n = ctypes.create_string_buffer(size), ctypes.c_size_t()
        if not self.handle or not self.k.ReadProcessMemory(self.handle, addr, buf, size, ctypes.byref(n)):
            return None
        return buf.raw

    def write(self, addr, data):
        n = ctypes.c_size_t()
        return bool(self.handle and self.k.WriteProcessMemory(self.handle, addr, data, len(data),
                                                              ctypes.byref(n)))


class Race:
    """One race on this computer: hands the frames to the game and takes the controls from it."""

    def __init__(self, link, rid, n, slot, figures, seed, track):
        self.link, self.id, self.n, self.slot = link, rid, n, slot
        self.start_block = struct.pack('<II4sII', n, slot, bytes(figures), seed, track)
        self.frames = []                        # all frames, FRAME packed
        self.given = 0                          # handed to the game
        self.phase = 0                          # 0 before the start, -1 when the game is gone
        self.launched = self.started = self.told = False
        self.tick, self.controls, self.hashes = 0, (0, 0, bytes(4)), {}
        self.arrival = collections.deque(maxlen=200)     # lateness of the last frames
        self.play = 0                           # frames up to here may be shown now
        self.buffer = 0.0

    def poll(self):
        """Called about every millisecond."""
        if self.phase == -1 or not self.launched:
            return
        # CMD N LOCAL CHARS SEED TRACK ON HEAD TICK PHASE OUT_HEADING OUT_MAG OUT_COUNT
        raw = self.link.read(net_asm.NET, 52)
        if raw is None:
            if not self.link.alive():
                self.phase = -1
            return
        v = struct.unpack('<12I4s', raw)
        cmd, on, tick, phase = v[0], v[6], v[8], v[9]
        if not self.told:
            if on or phase > MENU:
                return                          # still in the results of the last race
            self.link.write(F['HEAD'], struct.pack('<II', 0, 0))
            self.link.write(F['N'], self.start_block)
            self.link.write(F['CMD'], struct.pack('<I', 1))
            self.told = True
            return
        if cmd == 1:
            return                              # the main menu has not been reached yet
        if not self.started:
            if on:
                self.started = True
            return
        if not on:
            self.phase = -1                     # left the race
            return
        if phase in (LOADED, RACING, OVER):
            self.phase = phase
        if tick > self.tick:
            first = max(self.tick, tick - 200)
            raw = self.link.read(net_asm.HASHES, 1024)
            if raw:
                h = struct.unpack('<256I', raw)
                if self.link.read(F['TICK'], 4) == struct.pack('<I', tick):      # none is half made
                    for k in range(first, tick - 1):
                        self.hashes[k] = h[k & 255]
                    self.tick = tick - 1
                    for k in [k for k in self.hashes if k < tick - 600]:
                        del self.hashes[k]
        self.controls = (v[10] & 0xffff, min(v[11], 0xffff), v[12])
        self._give(tick)

    def _give(self, tick):
        end = min(len(self.frames), self.play, tick + 200)
        while self.given < end:
            k = self.given & 255
            n = min(end - self.given, 256 - k)
            data = b''.join(struct.pack('<HHBBHHHBBHHHBBHHHBBH', *sum(
                (f[4 * i:4 * i + 4] + (0,) for i in range(4)), ()))
                for f in map(FRAME.unpack, self.frames[self.given:self.given + n]))
            self.link.write(net_asm.RING + 32 * k, data)
            self.given += n
            self.link.write(F['HEAD'], struct.pack('<I', self.given))

    def release(self, now):
        """The network delivers unevenly: show frame k at a steady time, a little after the average
        frame comes in, so the race does not stutter. The delay follows the connection."""
        n = len(self.frames)
        if not self.arrival:
            return
        base = min(self.arrival)
        late = sorted(a - base for a in self.arrival)[int(len(self.arrival) * 0.97) - 1]
        want = min(max(late, 0.0), 0.15)
        self.buffer += (want - self.buffer) * (0.02 if want > self.buffer else 0.0005)
        due = int((now - base - self.buffer) / TICK) + 1
        self.play = max(self.play, min(n, due), n - 12)

    def add(self, first, frames, now):
        """Frames from the host, as they come."""
        for k, f in enumerate(frames, first):
            if k == len(self.frames):
                self.frames.append(f)
                self.arrival.append(now - k * TICK)


# ---- the room ----------------------------------------------------------------------------------

class Player:
    def __init__(self, nick, addr=None):
        self.nick, self.addr = nick, addr
        self.figure, self.ready = 0, ''         # ready: '' or what is wrong
        self.last = time.monotonic()
        self.ping = 0.0
        self.reset()

    def reset(self):
        self.heading = self.mag = 0
        self.counts = self.used = bytes(4)
        self.phase, self.ack, self.gone, self.seen = 0, 0, False, 0.0


def clean(text, n=16):
    return re.sub(r'[^\w .\-!?]', '', str(text))[:n].strip() or 'Player'


class Room:
    """Runs in its own thread; the window reads the public fields and calls the methods."""

    def __init__(self, nick, link, bind='', port=PORT):
        self.nick, self.link = clean(nick), link
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind((bind, port))
        except OSError:
            self.sock.bind((bind, 0))
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.lock = threading.RLock()
        self.running, self.race, self.info = True, None, ''
        self.key, self.players, self.track, self.desync = b'', [], game_tracks()[0], None
        self.public, self.stun_sent = None, None
        self.checked = 0                        # frames compared with other computers
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.running = False
        if self.thread.is_alive():
            self.thread.join(2)
        self.sock.close()

    def send(self, kind, data, addr):
        try:
            self.sock.sendto(MAGIC + self.key + bytes([kind]) + data, addr)
        except OSError:
            pass

    def ask_stun(self):
        try:
            self.stun_sent = stun_request()
            self.sock.sendto(self.stun_sent, (socket.gethostbyname(STUN[0]), STUN[1]))
        except OSError:
            pass

    def _run(self):
        if sys.platform == 'win32':
            ctypes.WinDLL('winmm').timeBeginPeriod(1)
        head = MAGIC + self.key
        while self.running:
            now = time.monotonic()
            for _ in range(200):
                try:
                    data, addr = self.sock.recvfrom(2048)
                except ConnectionResetError:    # Windows: an address did not take a packet
                    continue
                except OSError:
                    break
                if data[:len(head)] == head and len(data) > len(head):
                    try:
                        with self.lock:
                            self.packet(data[len(head)], data[len(head) + 1:], addr, now)
                    except (ValueError, KeyError, TypeError, IndexError, struct.error) as e:
                        log('bad packet', repr(e))
                elif self.stun_sent:
                    self.public = stun_answer(data, self.stun_sent) or self.public
            try:
                with self.lock:
                    self.step(now)
            except Exception as e:              # keep the others racing; the reason goes to the log
                log('error', repr(e))
                self.info = f'Error: {e!r}'
                time.sleep(0.05)
            time.sleep(0.001)
        with self.lock:
            self.bye()

    def begin(self, start, slot):
        """start: the 'race' part of a lobby packet."""
        n, figures = int(start['n']), [int(f) for f in start['figures']]
        names = game_tracks()
        if not (1 <= n <= 4 and 0 <= slot < n and sorted(figures) == [0, 1, 2, 3]
                and start['track'] in names):
            raise ValueError('bad start')
        self.desync = None
        self.race = Race(self.link, int(start['id']), n, slot, figures, int(start['seed']) & 0x7fffffff,
                         names.index(start['track']))
        log('race', start, 'slot', slot)
        threading.Thread(target=self._launch, args=(self.race,), daemon=True).start()

    def _launch(self, race):
        try:
            self.link.start()
            race.launched = True
        except OSError as e:
            race.phase = -1
            self.info = f'The game did not start: {e}'
            log(self.info)


class Host(Room):
    def __init__(self, nick, link, key=None, **kw):
        super().__init__(nick, link, **kw)
        self.key = key or secrets.token_bytes(KEY_LEN)
        self.players = [Player(self.nick)]
        self.start_info = None
        self.next_lobby = 0
        self.punch = {}                         # addresses from reply codes -> until when
        self.upnp, self.code, self.net_state = None, '', 'Asking the router...'
        self.t0 = None

    def open_network(self):
        """Finds out how this computer can be reached; takes a few seconds."""
        addrs = []
        for _ in range(3):
            if not self.public:
                self.ask_stun()
                time.sleep(0.7)
        try:
            upnp = Upnp()
            ip = upnp.find() and upnp.add(self.port)
            if ip:
                self.upnp = upnp
        except (OSError, ValueError, AttributeError) as e:
            log('upnp', repr(e))
            ip = None
        public = self.public
        shared = bool(ip and public and ip != public[0])         # another router of the provider
        if ip and not shared:
            addrs.append((ip, self.port))
            self.net_state = 'Your router lets friends in from the internet.'
        elif public:
            self.net_state = ('Your router did not open the port. If a friend gets no answer, ask for '
                              f'their reply code, or forward UDP port {self.port} to this computer.')
        else:
            self.net_state = 'No internet connection found: only the local network or a VPN will work.'
        if public and public not in addrs:
            addrs.append(public)
        if public and public[1] != self.port and not ip:
            addrs.append((public[0], self.port))                 # port forwarded by hand
        addrs += [(i, self.port) for i in local_ips()]
        self.code = make_code(self.key, list(dict.fromkeys(addrs))[:6])
        log('host', self.port, 'router', bool(self.upnp), 'shared address', shared)

    def reply_code(self, text):
        key, addrs = read_code(text)
        if key != self.key:
            raise ValueError('This reply code belongs to another room.')
        with self.lock:
            for a in addrs:
                self.punch[a] = time.monotonic() + 60

    def set_figure(self, figure):
        with self.lock:
            self.players[0].figure = figure

    def set_track(self, track):
        with self.lock:
            self.track = track

    def _figures(self):
        """Everybody's wish, first come first served; computers get the rest."""
        out = []
        for p in self.players:
            free = [f for f in range(4) if f not in out]
            out.append(p.figure if p.figure in free else free[0])
        return out + [f for f in range(4) if f not in out]

    def can_start(self):
        """-> '' or the reason why not."""
        if self.race:
            return 'A race is running.'
        for p in self.players:
            if p.ready:
                return f'{p.nick}: {p.ready}'
        return ''

    def start_race(self):
        with self.lock:
            if self.can_start():
                return
            for p in self.players:
                p.reset()
                p.last = time.monotonic()
            self.start_info = dict(id=random.randrange(1, 1 << 31), n=len(self.players),
                                   figures=self._figures(), seed=secrets.randbelow(1 << 31),
                                   track=self.track)
            self.racers = list(self.players)
            self.t0, self.created = None, time.monotonic()
            self.begin(self.start_info, 0)
            self.next_lobby = 0

    def packet(self, kind, data, addr, now):
        player = next((p for p in self.players if p.addr == addr), None)
        if kind == T_HELLO:
            m = json.loads(data)
            if player is None:
                if self.race or len(self.players) >= MAX_PLAYERS:
                    why = 'A race is running, please wait.' if self.race else 'The room is full.'
                    self.send(T_LOBBY, json.dumps(dict(refused=why)).encode(), addr)
                    return
                player = Player(clean(m['nick']), addr)
                player.figure = next((f for f in range(4) if f not in {p.figure for p in self.players}), 0)
                self.players.append(player)
                self.next_lobby = 0
                log('joined', player.nick)
            if 'figure' in m:
                player.figure = max(0, min(3, int(m['figure'])))
            mine = fingerprint_cached(self.track)
            if m.get('track') != self.track:
                player.ready = 'checking the files'
            else:
                player.ready = '' if m.get('files') == mine else 'other game files (update both computers)'
            if 'echo' in m:
                player.ping = max(0.0, min(9.0, now - float(m['echo'])))
            player.last = now
            if self.race and m.get('done') == self.race.id and player.phase not in (-1, OVER):
                player.phase = OVER if m.get('how') == OVER else -1
        elif player is None:
            return
        elif kind == T_INPUT:
            race, ack, heading, mag, counts, phase, tick, value = INPUT.unpack(data)
            player.last = now
            if not self.race or race != self.race.id or ack > len(self.race.frames):
                return
            if phase and player.phase in (0, LOADED) or phase == -1 or phase > player.phase:
                player.phase = phase
            if ack < player.ack:                # older packet
                return
            player.ack, player.heading, player.mag, player.counts = ack, heading, min(mag, 400), counts
            player.seen = now
            own = self.race.hashes.get(tick)
            self.checked += own is not None
            if own is not None and own != value and not self.desync:
                self.desync = f'{player.nick} from frame {tick}'
                log('DIFFERENT RACE:', self.desync, hex(own), hex(value))
        elif kind == T_BYE:
            self._lost(player, 'left')

    def _lost(self, player, why):
        log(player.nick, why)
        self.info = f'{player.nick} {why}.'
        player.gone = True
        if player in self.players:
            self.players.remove(player)

    def step(self, now):
        for p in self.players[1:]:
            if now - p.last > TIMEOUT:
                self._lost(p, 'lost the connection')
        self.punch = {a: t for a, t in self.punch.items() if t > now}
        if now >= self.next_lobby:
            self.next_lobby = now + (0.25 if self.start_info or self.punch else 0.5)
            fig = self._figures()
            base = dict(players=[dict(nick=p.nick, figure=f, ready=p.ready, ping=round(p.ping * 1000))
                                 for p, f in zip(self.players, fig)], track=self.track, time=now)
            for i, p in enumerate(self.players[1:], 1):
                m = dict(base, you=i)
                if self.start_info and p in self.racers:
                    m['race'], m['slot'] = self.start_info, self.racers.index(p)
                self.send(T_LOBBY, json.dumps(m).encode(), p.addr)
            for a in self.punch:
                self.send(T_PUNCH, b'', a)
        if self.race:
            self._race(now)

    def _race(self, now):
        r = self.race
        r.poll()
        me = self.players[0]
        me.phase, (me.heading, me.mag, me.counts), me.seen = r.phase, r.controls, now
        for p in self.racers:
            if p.phase == -1:
                p.gone = True
        if self.t0 is None:                     # loading
            here = [p for p in self.racers if not p.gone]
            waiting = [p for p in here if p.phase < LOADED]
            self.info = 'Loading: waiting for ' + ', '.join(p.nick for p in waiting) if waiting else ''
            if waiting and now - self.created > LOAD_TIMEOUT:
                for p in waiting:
                    p.gone = True
                waiting = []
            if waiting:
                return
            if not any(not p.gone for p in self.racers):
                return self._finish()
            for p in self.racers:
                p.used = p.counts
            self.t0 = now
            log('all ready')
        racing = [p for p in self.racers if not p.gone and p.phase in (LOADED, RACING)]
        if not racing:
            return self._finish()
        made = 0
        while now >= self.t0 + len(r.frames) * TICK:
            r.frames.append(self._frame(now))
            made += 1
            if made > 40:                       # this computer was asleep
                self.t0 = now - len(r.frames) * TICK
        r.play = len(r.frames)
        if made:
            for p in self.racers[1:]:
                if not p.gone:
                    k = p.ack
                    out = r.frames[k:k + MAX_FRAMES]
                    self.send(T_FRAMES, FRAMES.pack(r.id, k, len(r.frames)) + b''.join(out), p.addr)

    def _frame(self, now):
        cars = []
        for p in self.racers:
            pressed = 0
            for i in range(4):
                if p.counts[i] != p.used[i]:
                    pressed |= 1 << i
            # one press a frame: the counters are caught up step by step, at most three behind
            p.used = bytes((c - min(3, (c - u & 255) - 1)) & 255 if c != u else c
                           for c, u in zip(p.counts, p.used))
            idle = now - p.seen > 1.0           # window not in front, connection gone
            cars += [p.heading, 0 if idle else p.mag, 0 if idle or p.gone else pressed, int(p.gone)]
        cars += [0] * (16 - len(cars))
        return FRAME.pack(*cars)

    def _finish(self):
        log('race finished,', len(self.race.frames), 'frames', 'desync' if self.desync else 'all equal')
        self.info = 'The race is over.'
        self.race = self.start_info = None
        self.next_lobby = 0

    def bye(self):
        for p in self.players[1:] * 3:
            self.send(T_BYE, b'', p.addr)
        if self.upnp:
            try:
                self.upnp.remove(self.port)
            except (OSError, ValueError):
                pass


class Guest(Room):
    def __init__(self, nick, link, code, **kw):
        super().__init__(nick, link, **kw)
        self.key, self.addrs = read_code(code)
        self.host, self.refused, self.lost = None, '', False
        self.figure, self.next_hello, self.echo, self.last = None, 0, None, 0.0
        self.created = time.monotonic()
        self.done, self.how = 0, 0              # last race that ended here: id, phase
        self.info = 'Calling the host...'

    def reply(self):
        """Code for the host when nothing gets through; needs ask_stun()."""
        addrs = ([self.public] if self.public else []) + [(ip, self.port) for ip in local_ips()]
        return make_code(self.key, addrs[:4]) if addrs else ''

    def set_figure(self, figure):
        with self.lock:
            self.figure, self.next_hello = figure, 0

    def packet(self, kind, data, addr, now):
        if self.host is None and kind == T_LOBBY:
            m = json.loads(data)
            if 'refused' in m:
                self.refused = clean(m['refused'], 80)
                return
            self.host, self.info = addr, ''
            log('connected')
        if kind == T_PUNCH and self.host is None and addr not in self.addrs and len(self.addrs) < 12:
            self.addrs.append(addr)             # the host as our router sees it
        if addr != self.host:
            return
        self.last = now
        if kind == T_LOBBY:
            m = json.loads(data)
            if 'players' not in m:
                return
            self.players = [dict(nick=clean(p['nick']), figure=int(p['figure']) & 3,
                                 ready=clean(p['ready'], 60) if p['ready'] else '', ping=int(p['ping']))
                            for p in m['players'][:4]]
            self.you, self.track, self.echo = int(m['you']), str(m['track'])[:40], float(m['time'])
            start = m.get('race')
            if start and start['id'] != self.done and (not self.race or self.race.id != start['id']):
                self.lost = False
                self.begin(start, int(m['slot']))
        elif kind == T_FRAMES:
            rid, first, _total = FRAMES.unpack_from(data)
            r, body = self.race, data[FRAMES.size:]
            if r and rid == r.id and not self.lost and first <= len(r.frames) and len(body) % FRAME.size == 0:
                r.add(first, [body[i:i + FRAME.size] for i in range(0, len(body), FRAME.size)], now)
        elif kind == T_BYE:
            self.last = now - 2 * TIMEOUT

    def step(self, now):
        if now >= self.next_hello and (self.host or now - self.created < 600):
            self.next_hello = now + 0.5
            m = dict(nick=self.nick, track=self.track, files=fingerprint_cached(self.track),
                     done=self.done, how=self.how)
            if self.echo is not None:
                m['echo'] = self.echo
            if self.figure is not None:
                m['figure'] = self.figure
            for a in [self.host] if self.host else self.addrs:
                self.send(T_HELLO, json.dumps(m).encode(), a)
        if self.host and now - self.last > TIMEOUT and not self.lost:
            log('host lost')
            self.lost = True
            self.players = []
            self.t0 = now - (len(self.race.frames) if self.race else 0) * TICK
            self.used = self.race.controls[2] if self.race else bytes(4)
            self.info = 'The host is gone.'
        r = self.race
        if not r:
            if self.lost:
                self.host, self.addrs = None, [self.host] + self.addrs[:5]   # back to calling
                self.lost, self.created, self.echo = False, now, None
            return
        r.poll()
        if self.lost:
            if r.phase in (LOADED, RACING):
                self._alone(now)
        else:
            self.info = 'Loading...' if not r.frames else ''
            r.release(now)
            if now >= getattr(self, 'next_input', 0):
                self.next_input = now + 0.015
                tick = max(r.hashes, default=NO_TICK)
                self.send(T_INPUT, INPUT.pack(r.id, len(r.frames), *r.controls, r.phase, tick,
                                              r.hashes.get(tick, 0)), self.host)
        if r.phase in (-1, OVER):               # HELLO tells the host how it ended
            self.done, self.how, self.race = r.id, r.phase, None
            self.info = 'The race is over.' if r.phase == OVER else 'You left the race.'
            self.next_hello = 0

    def _alone(self, now):
        """The host is gone: go on against the computer."""
        r = self.race
        while now >= self.t0 + len(r.frames) * TICK and len(r.frames) - r.given < 20:
            h, mag, counts = r.controls
            pressed = sum(1 << i for i in range(4) if counts[i] != self.used[i])
            self.used = counts
            cars = []
            for i in range(4):
                cars += [h, mag, pressed, 0] if i == r.slot else [0, 0, 0, int(i < r.n)]
            r.frames.append(FRAME.pack(*cars))
        r.play = len(r.frames)

    def bye(self):
        if self.host:
            for _ in range(3):
                self.send(T_BYE, b'', self.host)


_prints = {}


def fingerprint_cached(track):
    """The files are read again when the exe or the track list has changed."""
    try:
        stamp = (os.path.getmtime(EXE), os.path.getmtime(os.path.join(GAME, 'data', 'catap.txt')))
    except OSError:
        stamp = 0
    if _prints.get(track, (None,))[0] != stamp:
        _prints[track] = stamp, fingerprint(track)
    return _prints[track][1]
