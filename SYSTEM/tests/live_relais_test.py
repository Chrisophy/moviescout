# -*- coding: utf-8 -*-
"""Live-Relais: MPEG-TS-Abgleich beim Neuverbinden (engine/live.py, TsCut).

Viele IPTV-Server schicken bei jeder neuen Verbindung zuerst die letzten Sekunden noch einmal. Ohne Abgleich springen die
Zeitstempel zurück (Ton läuft, Bild steht). Geprüft wird mit künstlichem MPEG-TS (PCR, Bildanfänge), auch mit
zerstückelten, nicht ausgerichteten Daten.

    python tests/live_relais_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine import live as L   # noqa: E402

passed = failed = 0
PPS = 1000           # Pakete je Sekunde
GOP = 500            # Bildanfang alle 0,5 s


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def pkt(n, t0=0):
    """Paket Nummer n; jedes 10. mit PCR, jedes GOP-te mit Bildanfang. Nummer steht in der Nutzlast."""
    pid = 0x100
    pcr = ((t0 * PPS + n) * 90) % L.PCR_WRAP if n % 10 == 0 else None
    rai = n % GOP == 0
    if pcr is None and not rai:
        hdr = bytes([0x47, pid >> 8, pid & 0xFF, 0x10 | (n & 15)])
        body = b''
    else:
        af = bytearray([(0x40 if rai else 0) | (0x10 if pcr is not None else 0)])
        if pcr is not None:
            af += bytes([(pcr >> 25) & 0xFF, (pcr >> 17) & 0xFF, (pcr >> 9) & 0xFF, (pcr >> 1) & 0xFF, ((pcr & 1) << 7) | 0x7E, 0])
        hdr = bytes([0x47, pid >> 8, pid & 0xFF, 0x30 | (n & 15)])
        body = bytes([len(af)]) + bytes(af)
    pay = n.to_bytes(4, 'big')
    return hdr + body + pay + bytes(188 - 4 - len(body) - 4)


def stream(a, b, t0=0):
    return b''.join(pkt(n, t0) for n in range(a, b))


def numbers(data):
    out = []
    for off in range(0, len(data) - 187, 188):
        assert data[off] == 0x47
        afc = (data[off + 3] >> 4) & 3
        p = off + 4 + (1 + data[off + 4] if afc & 2 else 0)
        out.append(int.from_bytes(data[p:p + 4], 'big'))
    return out


def feed(cut, data, rnd):
    out, i = [], 0
    while i < len(data):
        k = rnd.randint(1, 9000)
        out.append(cut.feed(data[i:i + k]))
        i += k
    return b''.join(out)


def main():
    rnd = random.Random(7)
    print('Vorpuffer: neue Verbindung beginnt 2 s zu früh')
    cut = L.TsCut()
    out = feed(cut, b'\x00\x11garbage' + stream(0, 3000), rnd)
    cut.new_source()
    out += feed(cut, stream(1000, 6000), rnd)
    ns = numbers(out)
    check('Anfang: Müll vor dem ersten Paket entfernt, ausgerichtet', ns[:3] == [0, 1, 2] and len(out) % 188 == 0, ns[:3])
    check('Kein Zurückspringen, nichts doppelt', all(b > a for a, b in zip(ns, ns[1:])), [x for x in zip(ns, ns[1:]) if x[1] <= x[0]][:3])
    check('Nahtlos: nach Paket 2999 geht es mit 3000 weiter (Bildanfang)', 3000 in ns and ns.index(3000) > 0 and ns[ns.index(3000) - 1] == 2999)
    check('Bis zum Ende weitergereicht', ns[-1] == 5999, ns[-1])

    print('Lücke: neue Verbindung beginnt später')
    cut = L.TsCut()
    out = feed(cut, stream(0, 2000), rnd)
    cut.new_source()
    out += feed(cut, stream(2730, 4000), rnd)
    ns = numbers(out)
    k = ns.index(1999)
    check('Keine Überschneidung: ab Beginn der neuen Verbindung weiter', ns[k + 1] == 2730 and all(y > x for x, y in zip(ns, ns[1:])), ns[k + 1:k + 3])

    print('Abgebrochen mitten im Paket')
    cut = L.TsCut()
    a = stream(0, 1500)
    out = feed(cut, a[:len(a) - 77], rnd)
    cut.new_source()
    out += feed(cut, stream(500, 2600), rnd)
    ns = numbers(out)
    check('Halbes Paket verworfen, danach sauber weiter', len(out) % 188 == 0 and all(b > a for a, b in zip(ns, ns[1:])) and ns[-1] == 2599, ns[-3:])

    print('Uhr des Senders neu gestellt')
    cut = L.TsCut()
    out = feed(cut, stream(0, 1000, t0=500), rnd)
    cut.new_source()
    out += feed(cut, stream(0, 1000, t0=0), rnd)
    check('Nichts übersprungen (Zeitstempel viel kleiner)', len(numbers(out)) == 2000, len(numbers(out)))

    print('Kein MPEG-TS')
    cut = L.TsCut()
    raw = bytes(range(256)) * 40
    out = b''.join(cut.feed(raw[i:i + 1000]) for i in range(0, len(raw), 1000))
    check('Unverändert durchgereicht', out == raw, len(out))

    print('Ohne Bildanfang-Markierung')
    cut = L.TsCut()
    plain = lambda a, b: b''.join(p[:5] + bytes([p[5] & ~0x40]) + p[6:] if p[3] & 0x20 else p for p in (pkt(n) for n in range(a, b)))
    out = cut.feed(plain(0, 2000))
    cut.new_source()
    out += cut.feed(plain(1000, 8000))
    ns = numbers(out)
    k = ns.index(1999)
    check('Spätestens nach 3 s trotzdem weiter', ns[k + 1] > 1999 and ns[k + 1] <= 2000 + 3 * PPS + 10 and all(b > a for a, b in zip(ns, ns[1:])), ns[k + 1])

    print('\n%d ok, %d Fehler' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
