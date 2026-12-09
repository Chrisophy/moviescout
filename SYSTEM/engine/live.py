# -*- coding: utf-8 -*-
"""Live-Relais für Live-TV (MPEG-TS), wie es eine MAG-Box oder ein IPTV-Player macht.

Der Player bekommt je Sender eine feste Adresse (/api/live/<id>). Das Relais holt den Strom bei der Quelle und reicht
ihn ohne Länge weiter. Viele IPTV-Server liefern Live-TV in Stücken (30-60 s mit fester Länge) oder trennen zwischendurch.
Dann verbindet das Relais sofort neu - bei Einmal-Links (Stalker-Portale) mit einem frischen Link vom Scraper - und der
Player sieht einen durchgehenden Strom: keine Laufzeit-Anzeige, kein Ende, kein Neustart.

Viele Server schicken bei jeder neuen Verbindung zuerst die letzten Sekunden noch einmal (Vorpuffer). Würde das Relais
das einfach anhängen, sprängen die Zeitstempel zurück: Der Ton läuft weiter, das Bild bleibt stehen. Deshalb gleicht das
Relais die MPEG-TS-Zeitstempel (PCR) ab, überspringt das schon Gesendete und setzt am nächsten Bildanfang (Keyframe) an.

Schließt der Player (Senderwechsel, Zurück), wird auch die Verbindung zur Quelle sofort geschlossen.
"""
import logging
import secrets
import socket
import threading
import time

from . import proxy as P

log = logging.getLogger('engine.live')

_REG = {}                 # id -> {'pid', 'item', 'name', 'hoster' (erster, noch unbenutzter Link), 't'}
_LOCK = threading.Lock()
_MAX = 1500                # Kennungen (Senderlisten zum Umschalten im Player eingeschlossen)
_TTL = 24 * 3600
CHUNK = 65536
TS = 188
PCR_WRAP = 1 << 33                # PCR-Basis: 33 Bit bei 90 kHz
PCR_HZ = 90000
KEY_WAIT = 3 * PCR_HZ             # nach dem Abgleich so lange auf einen Bildanfang warten, dann trotzdem weiter
RESET_GAP = 120 * PCR_HZ          # so weit zurück = Sender hat die Uhr neu gestellt -> nicht überspringen
SKIP_MAX = 96 * 1024 * 1024       # Sicherung: höchstens so viel überspringen
READ_TIMEOUT = 15         # so lange ohne Daten -> neu verbinden
GIVE_UP = 45              # so lange ohne funktionierende Verbindung -> aufgeben (Player meldet dann den Fehler)


def register(pid, item, hoster=None):
    """Sender anmelden; liefert die feste Kennung für /api/live/<id>."""
    lid = secrets.token_urlsafe(9)
    now = time.time()
    with _LOCK:
        for k in [k for k, v in _REG.items() if now - v['t'] > _TTL]:
            _REG.pop(k, None)
        while len(_REG) >= _MAX:
            _REG.pop(min(_REG, key=lambda k: _REG[k]['t']), None)
        _REG[lid] = {'pid': pid, 'item': dict(item or {}), 'name': (hoster or {}).get('name') or '',
                     'hoster': dict(hoster) if hoster else None, 't': now}
    return lid


def _take(lid):
    with _LOCK:
        e = _REG.get(lid)
        if not e:
            return None, None
        e['t'] = time.time()
        first, e['hoster'] = e.get('hoster'), None          # erster Link nur einmal (danach immer frisch)
        return dict(e), first


def _sync_at(buf, start=0):
    """Erste Stelle, an der drei TS-Pakete hintereinander beginnen (-1 = keine)."""
    i = buf.find(b'\x47', start)
    while 0 <= i and i + 2 * TS < len(buf):
        if buf[i + TS] == 0x47 and buf[i + 2 * TS] == 0x47:
            return i
        i = buf.find(b'\x47', i + 1)
    return -1


def _pcr_at(pk, off):
    """PCR des Pakets ab off oder None."""
    if pk[off + 3] & 0x20 and pk[off + 4] >= 7 and pk[off + 5] & 0x10:
        return (pk[off + 6] << 25) | (pk[off + 7] << 17) | (pk[off + 8] << 9) | (pk[off + 9] << 1) | (pk[off + 10] >> 7)
    return None


def _pid(pk, off):
    return ((pk[off + 1] & 0x1F) << 8) | pk[off + 2]


class TsCut:
    """Reicht MPEG-TS paketweise weiter und schneidet nach einem Neuverbinden das schon Gesendete heraus."""

    def __init__(self):
        self.rest = b''
        self.ts = None                    # None = noch unklar, False = kein TS (unverändert durchreichen)
        self.pcr_pid = None
        self.last = None                  # letzter gesendeter PCR
        self.skip = False
        self.key_by = None                # nach Abgleich: bis zu diesem PCR auf einen Bildanfang warten
        self.skipped = 0
        self.old = False                  # nach Neuverbinden schon Gesendetes gesehen (Überschneidung)

    def new_source(self):
        self.rest = b''
        if self.ts:
            self.ts = None
        if self.last is not None:
            self.skip, self.key_by, self.skipped, self.old = True, None, 0, False

    def _newer(self, c, ref):
        d = (c - ref) % PCR_WRAP
        return 0 < d < PCR_WRAP // 2

    def _track(self, pk):
        n = len(pk) // TS
        for k in range(n - 1, -1, -1):
            off = k * TS
            c = _pcr_at(pk, off)
            if c is not None and (self.pcr_pid is None or _pid(pk, off) == self.pcr_pid):
                self.pcr_pid = _pid(pk, off)
                self.last = c
                return

    def _cut(self, pk):
        """Überspringt bis hinter den letzten gesendeten PCR und dort bis zum nächsten Bildanfang. Rest ab dort."""
        for off in range(0, len(pk) - TS + 1, TS):
            c = _pcr_at(pk, off)
            if c is not None and self.pcr_pid is not None and _pid(pk, off) != self.pcr_pid:
                c = None
            if self.key_by is None:
                if c is None:
                    continue
                if self._newer(c, self.last):
                    if not self.old:                        # keine Überschneidung (Lücke): ab Beginn der neuen Verbindung
                        self.skip = False
                        return pk if self.skipped == 0 else pk[off:]
                    self.key_by = (c + KEY_WAIT) % PCR_WRAP
                elif (self.last - c) % PCR_WRAP > RESET_GAP:
                    self.skip = False                       # Uhr neu gestellt: nichts überspringen
                    return pk[off:]
                else:
                    self.old = True
                    continue
            rai = pk[off + 3] & 0x20 and pk[off + 4] > 0 and pk[off + 5] & 0x40
            if rai or (c is not None and self._newer(c, self.key_by)):
                self.skip = False
                return pk[off:]
        self.skipped += len(pk)
        if self.skipped > SKIP_MAX:
            self.skip = False
        return b''

    def feed(self, data):
        if self.ts is False:
            return data
        buf = self.rest + data if self.rest else data
        if self.ts is None:
            i = _sync_at(buf)
            if i < 0:
                if len(buf) > 8 * TS:
                    self.ts, self.rest = False, b''
                    return buf
                self.rest = buf
                return b''
            self.ts, buf = True, buf[i:]
        elif buf and buf[0] != 0x47:
            i = _sync_at(buf)
            if i < 0:
                self.rest = buf[-3 * TS:]
                return b''
            buf = buf[i:]
        n = len(buf) // TS * TS
        pk, self.rest = buf[:n], buf[n:]
        if self.skip and pk:
            pk = self._cut(pk)
        if pk:
            self._track(pk)
        return pk


class Relay:
    def __init__(self, entry, first=None):
        self.pid, self.item, self.name = entry['pid'], entry['item'], entry.get('name') or ''
        self.first = first
        self.cur = None
        self.up = None
        self.done = False
        self.reconnects = 0
        self.since = time.time()                            # Beginn der aktuellen Verbindung
        self.cut = TsCut()
        self._stop = threading.Event()

    def _fresh(self):
        from . import registry as R
        res = R.resolve_item(self.pid, self.item, None, True)
        hs = [h for h in (res.get('hosters') or []) if h.get('direct') and h.get('url')]
        if not hs:
            raise RuntimeError('Die Quelle liefert gerade keine Adresse für diesen Sender')
        for h in hs:
            if self.name and h.get('name') == self.name:
                return h
        return hs[0]

    def _connect(self, h):
        up = P.fetch('GET', h['url'], h.get('headers') or {}, timeout=READ_TIMEOUT)
        if up.status >= 400:
            up.close()
            raise RuntimeError('HTTP %s' % up.status)
        if 'mpegurl' in (up.headers.get('content-type') or '').lower():
            up.close()
            raise RuntimeError('Der Sender liefert HLS statt eines Live-Stroms')
        return up

    def open(self):
        """Erste Verbindung (Fehler gehen als Antwort an den Player)."""
        h = self.first or self._fresh()
        self.first = None
        try:
            self.up = self._connect(h)
        except RuntimeError:
            if not h.get('once'):
                raise
            h = self._fresh()                               # Einmal-Link schon verbraucht: frischen holen
            self.up = self._connect(h)
        self.cur = h

    def _drop(self):
        up, self.up = self.up, None
        if up is not None:
            _shutdown(up)

    def _reconnect(self):
        if time.time() - self.since < 2:
            self._stop.wait(1.0)                            # Quelle trennt sofort wieder: nicht im Kreis drehen
        t0, n = time.time(), 0
        while not self.done and time.time() - t0 < GIVE_UP:
            n += 1
            try:
                h = self.cur if (n == 1 and self.cur and not self.cur.get('once')) else self._fresh()
                up = self._connect(h)
                if self.done:
                    _shutdown(up)
                    return False
                self.up, self.cur, self.since = up, h, time.time()
                self.cut.new_source()
                self.reconnects += 1
                log.info('Live-Relais: neu verbunden (%d. Mal)', self.reconnects)
                return True
            except Exception as e:
                log.info('Live-Relais: Neuverbinden fehlgeschlagen (%s)', e)
                self._stop.wait(min(4.0, 0.5 * n))
        return False

    def __iter__(self):
        return self

    def __next__(self):
        while not self.done:
            data = b''
            up = self.up
            if up is not None:
                try:
                    data = up.resp.read(CHUNK)
                except Exception:
                    data = b''
            if data:
                out = self.cut.feed(data)
                if out:
                    return out
                continue
            self._drop()
            if self.done or not self._reconnect():
                break
        self.abort()
        raise StopIteration

    def abort(self):
        self.done = True
        self._stop.set()
        self._drop()

    close = abort


def _shutdown(up):
    try:
        sock = getattr(getattr(getattr(up.resp, 'fp', None), 'raw', None), '_sock', None)
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    except Exception:
        pass
    up.close()


def open_relay(lid):
    """Relais für eine Kennung öffnen. Liefert (Relay, None) oder (None, Fehlertext)."""
    entry, first = _take(lid)
    if not entry:
        return None, 'Sender unbekannt (MovieScout wurde neu gestartet) - bitte neu öffnen'
    r = Relay(entry, first)
    try:
        r.open()
    except Exception as e:
        r.abort()
        return None, str(e)
    return r, None
