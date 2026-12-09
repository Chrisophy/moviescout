# -*- coding: utf-8 -*-
"""Stalker-Wiedergabe wie bei einer MAG-Box: Einmal-Links, eine Verbindung je Zugang, Neuverbinden bei Live-TV.

Das nachgebaute Portal verhält sich wie viele echte: jeder Link aus create_link gilt nur für einen Abruf, je Zugang
ist nur eine Verbindung gleichzeitig erlaubt (sonst HTTP 462), und Sender 2 kommt - wie bei manchen Servern - in Stücken
fester Länge (der Player zeigte dann eine Laufzeit und hörte auf). Das Live-Relais macht daraus einen durchgehenden Strom.

    python tests/stalker_wiedergabe_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import live_relais_test as LT

ROOT = Path(__file__).resolve().parent.parent
PORT, FAKE = 8975, 8976
API = 'http://127.0.0.1:%d' % PORT
UP = 'http://127.0.0.1:%d' % FAKE
passed = failed = 0
S = {'links': 0, 'gets': 0, 'open': 0, 'used': set(), 'ua': [], 'lock': threading.Lock()}
T0 = time.time()


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


class Portal(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def log_message(self, *a): pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == '/play/live.php':
            tok = q.get('play_token', '')
            with S['lock']:
                S['gets'] += 1; S['ua'].append(self.headers.get('User-Agent', ''))
                bad = tok in S['used'] or S['open'] >= 1
                S['used'].add(tok)
                if not bad:
                    S['open'] += 1
            if bad:
                self.send_response(462); self.end_headers(); return
            try:
                pkt = bytes([0x47]) + bytes(187)
                if q.get('stream') == '2':                          # Vorpuffer: erst 2 s Vergangenes, dann 1,5 s live, dann Ende
                    self.send_response(200); self.send_header('Content-Type', 'video/mp2t'); self.end_headers()
                    n = int((time.time() - T0) * LT.PPS)
                    self.wfile.write(LT.stream(max(0, n - 2 * LT.PPS), n)); self.wfile.flush()
                    t_end = time.time() + 1.5
                    while time.time() < t_end:
                        time.sleep(0.05)
                        m = int((time.time() - T0) * LT.PPS)
                        self.wfile.write(LT.stream(n, m)); self.wfile.flush()
                        n = m
                    return
                if q.get('stream') == '1':                          # Stück fester Länge, dann Ende
                    body = pkt * 1100
                    self.send_response(200); self.send_header('Content-Type', 'video/mp2t'); self.send_header('Content-Length', str(len(body))); self.end_headers()
                    self.wfile.write(body); self.wfile.flush()
                    return
                self.send_response(200); self.send_header('Content-Type', 'video/mp2t'); self.end_headers()
                while True:
                    self.wfile.write(pkt * 300); self.wfile.flush(); time.sleep(0.02)
            except Exception:
                pass
            finally:
                with S['lock']:
                    S['open'] -= 1
            return
        if u.path != '/portal.php':
            return self._send({})
        a, t = q.get('action'), q.get('type')
        if a == 'handshake':
            return self._send({'js': {'token': 'TOK'}})
        if a == 'get_profile':
            return self._send({'js': {'id': 1}})
        if t == 'itv' and a == 'get_genres':
            return self._send({'js': [{'id': '1', 'title': 'Deutschland'}]})
        if t == 'itv' and a == 'get_all_channels':
            return self._send({'js': {'data': [{'id': 'c%d' % k, 'name': 'Sender %d' % (k + 1), 'number': str(k + 1), 'cmd': 'ffrt http://localhost/ch/%d' % k,
                                                'logo': '', 'tv_genre_id': '1'} for k in range(3)]}})
        if t == 'itv' and a == 'create_link':
            with S['lock']:
                S['links'] += 1; n = S['links']
            ch = q.get('cmd', '').rsplit('/', 1)[-1]
            return self._send({'js': {'cmd': 'ffmpeg %s/play/live.php?mac=00:1A:79:00:00:01&stream=%s&extension=ts&play_token=T%d' % (UP, ch, n)}})
        if t == 'itv' and a in ('get_epg_info', 'get_short_epg'):
            return self._send({'js': {'data': {}} if a == 'get_epg_info' else []})
        return self._send({'js': None})


def call(path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(API + path, data=body, headers={'Content-Type': 'application/json'} if body else {})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        r = e
    b = r.read()
    try:
        return r.status, json.loads(b)
    except Exception:
        return r.status, b


def items(item):
    s, d = call('/api/open', {'provider_id': 'stalker_pro', 'item': item})
    return d.get('items') or [] if isinstance(d, dict) else []


def stream(path, nbytes=150000):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=15)
    c.request('GET', path)
    r = c.getresponse()
    got = r.read(nbytes) if r.status == 200 else b''
    c.sock.close(); c.close()
    return r.status, len(got)


def wait_closed(sec=3.0):
    t = time.time()
    while time.time() - t < sec:
        if S['open'] == 0:
            return True
        time.sleep(0.1)
    return False


APP = ("window.__calls=[];window.MovieScoutApp={nativeAvailable:()=>true,nativeWidevineLevel:()=>'L1',keepScreenOn:()=>true,"
       "playNative:(j)=>{window.__calls.push(JSON.parse(j));return true;}};")


def main():
    srv = ThreadingHTTPServer(('127.0.0.1', FAKE), Portal)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix='ms_stw_')
    env = dict(os.environ, MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp, MINIKODI_ALLOW_PRIVATE='1', MOVIESCOUT_FREE='0')
    for k in ('MINIKODI_TOKEN', 'MOVIESCOUT_TOKEN', 'MOVIESCOUT_LAN_GATE', 'MOVIESCOUT_LAUNCHER', 'MINIKODI_PROVIDERS'):
        env.pop(k, None)
    p = subprocess.Popen([sys.executable, 'main.py', '--local', '--port', str(PORT)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', PORT), timeout=.3).close(); break
            except OSError:
                time.sleep(.25)
        time.sleep(1)
        call('/api/settings', {'settings': {'stalker_portals': json.dumps([{'name': 'Testportal', 'url': UP, 'mac': '00:1A:79:00:00:01'}])}})
        root = items({})
        chl = items(items(items(root[0])[0])[1])
        ch = [x for x in chl if x.get('kind') == 'play']
        check('Senderliste', len(ch) == 3, [x['title'] for x in chl])

        print('Link holen')
        s1, r1 = call('/api/resolve', {'provider_id': 'stalker_pro', 'item': ch[0]})
        s2, r2 = call('/api/resolve', {'provider_id': 'stalker_pro', 'item': ch[0]})
        h1, h2 = (r1.get('hosters') or [{}])[0], (r2.get('hosters') or [{}])[0]
        check('Jedes Öffnen holt einen frischen Link (nichts zwischengespeichert)', h1.get('url') != h2.get('url') and S['links'] == 2, (h1.get('url'), h2.get('url')))
        check('Link: Einmal-Link, Live, Format ts', h1.get('once') and h1.get('live') and h1.get('format') == 'ts', h1)
        check('Link: Kopfzeilen wie eine MAG-Box', 'MAG200' in (h1.get('headers') or {}).get('User-Agent', ''), h1.get('headers'))

        print('Abspielen vorbereiten')
        g0 = S['gets']
        s, plan = call('/api/play', {'hoster': h1})
        check('Kein Vorab-Abruf des Links (sonst ist er verbraucht)', S['gets'] == g0, S['gets'] - g0)
        check('Plan: Live, ts, über den Proxy', plan.get('live') and plan.get('format') == 'ts' and plan.get('needs_proxy'), plan)

        print('Proxy: eine Verbindung, sauber geschlossen')
        st, n = stream(plan['proxy_path'])
        check('Sender 1 läuft', st == 200 and n > 100000, (st, n))
        check('Strom-Anfrage mit MAG-Kennung', 'MAG200' in (S['ua'][-1] if S['ua'] else ''), S['ua'][-1:])
        check('Player weg: Verbindung zum Portal sofort zu', wait_closed(), S['open'])
        s, r3 = call('/api/resolve', {'provider_id': 'stalker_pro', 'item': ch[1]})
        s, plan2 = call('/api/play', {'hoster': r3['hosters'][0]})
        st, n = stream(plan2['proxy_path'])
        check('Umschalten: Sender 2 startet (keine liegengebliebene Verbindung)', st == 200 and n > 100000, (st, n))
        check('… und wird wieder geschlossen', wait_closed(), S['open'])
        st, n = stream(plan2['proxy_path'])
        check('Verbrauchter Link wird vom Portal abgelehnt (wie echte Portale)', st == 462, st)

        print('Live-Relais: durchgehend trotz Stücken fester Länge')
        s, r4 = call('/api/resolve', {'provider_id': 'stalker_pro', 'item': ch[1]})
        s, plan3 = call('/api/play', {'hoster': r4['hosters'][0], 'item': ch[1], 'provider_id': 'stalker_pro'})
        check('Plan enthält das Live-Relais', str(plan3.get('live_path', '')).startswith('/api/live/'), plan3.get('live_path'))
        links = S['links']
        c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
        c.request('GET', plan3['live_path'])
        r = c.getresponse()
        got, t0 = 0, time.time()
        while got < 1600000 and time.time() - t0 < 20:
            b = r.read(65536)
            if not b:
                break
            got += len(b)
        check('Relais: ohne Länge (Player zeigt keine Laufzeit)', r.status == 200 and r.getheader('Content-Length') is None, (r.status, r.getheader('Content-Length')))
        check('Relais: läuft über viele Stücke hinweg weiter', got >= 1600000, got)
        check('Relais: jedes neue Stück mit frischem Link', S['links'] - links >= 6, S['links'] - links)
        c.sock.close(); c.close()
        check('Relais: Player weg, Verbindung zum Portal zu', wait_closed(), S['open'])

        print('Live-Relais: Server schickt bei jeder Verbindung die letzten Sekunden noch einmal')
        k2 = {'kind': 'play', 'title': 'Sender V', 'provider_id': 'stalker_pro', 'next_func': 'get_hosters', 'url': 'v2', 'is_playable': True,
              'params': dict(ch[0]['params'], cmd='ffrt http://localhost/ch/2')}
        s, r5 = call('/api/resolve', {'provider_id': 'stalker_pro', 'item': k2})
        s, plan5 = call('/api/play', {'hoster': r5['hosters'][0], 'item': k2, 'provider_id': 'stalker_pro'})
        links = S['links']
        c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
        c.request('GET', plan5['live_path'])
        r = c.getresponse()
        buf, t0 = b'', time.time()
        while time.time() - t0 < 7:
            b = r.read(188 * 100)
            if not b:
                break
            buf += b
        c.sock.close(); c.close()
        ns = LT.numbers(buf[:len(buf) // 188 * 188])
        back = [(a, b) for a, b in zip(ns, ns[1:]) if b <= a]
        check('Neu verbunden (mehrere Verbindungen)', S['links'] - links >= 3, S['links'] - links)
        check('Kein Zurückspringen, nichts doppelt (Bild bleibt nicht stehen)', ns and not back, back[:3])
        check('Läuft bis fast zur Gegenwart', ns and ns[-1] > int((time.time() - T0) * LT.PPS) - 3 * LT.PPS, (ns[-1] if ns else None))
        check('… und die Verbindung ist zu', wait_closed(), S['open'])
        s, b = call('/api/live/gibtsnicht')
        check('Relais: unbekannter Sender sauber abgelehnt', s == 502, s)

        print('Oberfläche: Neuverbinden mit frischem Link')
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={'width': 1280, 'height': 720}, user_agent='Mozilla/5.0 (Linux; Android 12) MovieScoutApp/2')
            ctx.add_init_script(APP)
            pg = ctx.new_page()
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(API + '/ui/?api=' + API); pg.wait_for_timeout(500)
            pg.wait_for_function('typeof providers !== "undefined" && providers.length', timeout=20000)
            pg.evaluate("cfg.autoplay = true")
            pg.evaluate("(e) => activate(e)", ch[2])
            pg.wait_for_function("window.__calls.length >= 1", timeout=20000)
            calls = lambda: pg.evaluate("window.__calls.map((c) => c.url)")
            c1 = calls()
            check('Sender startet im App-Player über das Live-Relais', len(c1) == 1 and '/api/live/' in c1[0] and pg.evaluate("window.__calls[0].live") is True, c1)
            links = S['links']
            pg.evaluate("window.msNativeDone({ ok: false, error: 'ERROR_CODE_IO_BAD_HTTP_STATUS – HTTP 462 – Source error' })")
            pg.wait_for_function("window.__calls.length >= 2", timeout=20000)
            c2 = calls()
            check('Abbruch im Live-TV: neu verbunden, mit frischem Link', c2[1] != c2[0] and S['links'] == links + 1, (c2, S['links'] - links))
            pg.evaluate("window.msNativeDone({ ok: true, ended: true })")
            pg.wait_for_function("window.__calls.length >= 3", timeout=20000)
            check('Strom vom Server beendet: ebenfalls neu verbunden', len(calls()) == 3 and not pg.evaluate("!document.querySelector('#player')"))
            pg.evaluate("window.msNativeDone({ ok: false, error: 'ERROR_CODE_DECODER_INIT_FAILED – MediaCodecVideoRenderer error, format=Format(1/256, null, null, video/hevc, hvc1.1.2.L120.90), format_supported=NO_EXCEEDS_CAPABILITIES' })")
            pg.wait_for_timeout(800)
            txt = pg.evaluate("document.querySelector('#player') ? document.querySelector('#player').innerText : ''")
            check('Bildformat zu groß: kein Neuverbinden, verständlicher Hinweis', len(calls()) == 3 and 'H.265/HEVC' in txt, (len(calls()), txt[:200]))
            pg.locator('#player button', has_text='Erneut').click()
            pg.wait_for_function("window.__calls.length >= 4", timeout=20000)
            check('„Erneut“: wieder mit frischem Link', calls()[3] not in calls()[:3])
            for k in range(4):
                n0 = len(calls())
                pg.evaluate("window.msNativeDone({ ok: false, error: 'ERROR_CODE_IO_BAD_HTTP_STATUS – HTTP 502 – Source error' })")
                try:
                    pg.wait_for_function("window.__calls.length > %d" % n0, timeout=4000)
                except Exception:
                    break
            pg.wait_for_timeout(1200)
            txt = pg.evaluate("document.querySelector('#player').innerText")
            check('Nach mehreren Abbrüchen: Meldung statt Endlosschleife', 'antwortet gerade nicht' in txt, txt[:200])

            print('Umschalten im App-Player')
            pg.evaluate("history.back()"); pg.wait_for_timeout(800)
            pg.evaluate("window.__calls = []; nav[nav.length - 1].items = window.__chl;", )
            pg.evaluate("(l) => { window.__chl = l; nav[nav.length - 1].items = l; }", ch)
            pg.evaluate("(e) => activate(e)", ch[0])
            pg.wait_for_function("window.__calls.length >= 1", timeout=20000)
            j = pg.evaluate("window.__calls[0]")
            chs = json.loads(j.get('channels') or '[]')
            check('Senderliste für den Player: 3 Sender, Platz 0', len(chs) == 3 and j.get('index') == 0 and [c['t'] for c in chs] == ['Sender 1', 'Sender 2', 'Sender 3'], (j.get('index'), chs))
            check('Jeder Sender mit eigener Live-Adresse', all('/api/live/' in c['u'] for c in chs) and len(set(c['u'] for c in chs)) == 3)
            from urllib.parse import urlparse as _u
            st, n = stream(_u(chs[1]['u']).path + '?' + _u(chs[1]['u']).query)
            check('Umgeschalteter Sender läuft (frischer Link über das Relais)', st == 200 and n > 100000, (st, n))
            check('… Verbindung danach zu', wait_closed(), S['open'])
            pg.evaluate("window.msNativeDone({ ok: true, ended: false, index: 2 })"); pg.wait_for_timeout(800)
            check('Zurück nach Umschalten: Player zu, „Zuletzt gesehen“ zeigt den letzten Sender',
                  not pg.evaluate("!!document.querySelector('#player')") and pg.evaluate("store.get('hist', [])[0].item.title") == 'Sender 3',
                  pg.evaluate("store.get('hist', []).map((x) => x.item.title)"))
            check('Keine Skriptfehler', not errs, errs)
            b.close()
    finally:
        p.terminate()
        try:
            p.wait(10)
        except Exception:                                  # noqa: BLE001
            p.kill()
        srv.shutdown()
    print('\n%d ok, %d Fehler' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
