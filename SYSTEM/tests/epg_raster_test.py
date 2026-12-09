# -*- coding: utf-8 -*-
"""TV-Programm (EPG-Zeitleiste) für Stalker Pro und M3U/IPTV, mit Fernbedienung.

Ein nachgebautes Stalker-Portal liefert im Gesamtprogramm (get_epg_info) - wie viele echte Portale - nur Sendungen, die
nach dem Aufruf beginnen; die laufende Sendung kommt aus dem Kurzprogramm (get_short_epg) bzw. aus cur_playing.

    python tests/epg_raster_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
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

ROOT = Path(__file__).resolve().parent.parent
PORT, FAKE = 8963, 8964
API = 'http://127.0.0.1:%d' % PORT
UP = 'http://127.0.0.1:%d' % FAKE
passed = failed = 0
T0 = int(time.time())
DUR = [30, 45, 60, 90, 25]
SEEN = {'short': 0, 'epg_info': 0}


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def progs(k):
    t = (T0 // 3600) * 3600 - 3 * 3600 + (k % 6) * 300
    out, n = [], 0
    while t < T0 + 31 * 3600:
        d = DUR[(k + n) % len(DUR)] * 60
        out.append({'id': '%d-%d' % (k, n), 'name': 'Sendung %d.%d' % (k, n), 'descr': 'Beschreibung zu Sendung %d.%d' % (k, n),
                    'start_timestamp': t, 'stop_timestamp': t + d})
        t += d; n += 1
    return out


CHANS = [{'id': 'c%d' % k, 'name': 'Sender %d' % (k + 1), 'number': str(k + 1), 'cmd': 'ffrt http://localhost/ch/%d' % k,
          'logo': '', 'tv_genre_id': '1' if k < 45 else '2', 'xmltv_id': ''} for k in range(48)]
CHANS[6]['cur_playing'] = 'Nachrichten live'


class Portal(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, obj, ctype='application/json'):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(200); self.send_header('Content-Type', ctype); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == '/list.m3u':
            body = '#EXTM3U\n' + ''.join('#EXTINF:-1 tvg-id="k%d" group-title="Test",Kanal %d\nhttp://127.0.0.1:%d/live/m%d.m3u8\n' % (k, k, FAKE, k) for k in range(3))
            return self._send(body.encode(), 'audio/x-mpegurl')
        if u.path == '/guide.xml':
            def ts(t):
                return time.strftime('%Y%m%d%H%M%S +0000', time.gmtime(t))
            x = ['<?xml version="1.0" encoding="UTF-8"?><tv>']
            for k in range(3):
                x.append('<channel id="k%d"><display-name>Kanal %d</display-name></channel>' % (k, k))
                for p in progs(k):
                    x.append('<programme start="%s" stop="%s" channel="k%d"><title>%s</title><desc>%s</desc></programme>'
                             % (ts(p['start_timestamp']), ts(p['stop_timestamp']), k, p['name'], p['descr']))
            x.append('</tv>')
            return self._send(''.join(x).encode(), 'application/xml')
        p2 = u.path == '/p2/portal.php'
        if u.path != '/portal.php' and not p2:
            return self._send({})
        a, t = q.get('action'), q.get('type')
        if p2 and t == 'itv' and a == 'get_all_channels':
            return self._send({'js': {'data': [{'id': 'x%d' % k, 'name': 'Kanal %d' % k, 'number': str(k + 1), 'cmd': 'ffrt x', 'logo': '',
                                                'tv_genre_id': '1', 'xmltv_id': 'k%d' % k} for k in range(3)]}})
        if p2 and t == 'itv' and a in ('get_epg_info', 'get_short_epg'):
            return self._send({'js': {'data': {}} if a == 'get_epg_info' else []})
        now = time.time()
        if a == 'handshake':
            return self._send({'js': {'token': 'TOK'}})
        if a == 'get_profile':
            return self._send({'js': {'id': 1}})
        if t == 'itv' and a == 'get_genres':
            return self._send({'js': [{'id': '1', 'title': 'Deutschland'}, {'id': '2', 'title': 'Sport'}]})
        if t == 'itv' and a == 'get_all_channels':
            return self._send({'js': {'data': CHANS}})
        if t == 'itv' and a == 'get_epg_info':
            SEEN['epg_info'] += 1
            data = {}
            for k, c in enumerate(CHANS):
                data[c['id']] = [p for p in progs(k) if p['start_timestamp'] >= now and p['start_timestamp'] < now + 30 * 3600]
            return self._send({'js': {'data': data}})
        if t == 'itv' and a == 'get_short_epg':
            SEEN['short'] += 1
            k = int(q.get('ch_id', 'c0')[1:])
            if k == 6:
                return self._send({'js': []})
            return self._send({'js': [p for p in progs(k) if p['stop_timestamp'] > now][:10]})
        if t == 'itv' and a == 'create_link':
            return self._send({'js': {'cmd': 'ffmpeg %s/live/x.m3u8' % UP}})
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


def items(pid, item):
    s, d = call('/api/open', {'provider_id': pid, 'item': item})
    return d.get('items') or [] if isinstance(d, dict) else []


def grid(pid, entry, off=0, n=30, tag=''):
    it = dict(entry, url=entry['url'] + '#off=%d%s' % (off, tag), params=dict(entry['params'], off=off, n=n))
    return items(pid, it)


def runs(p, now):
    return p[0] <= now < p[1]


def main():
    srv = ThreadingHTTPServer(('127.0.0.1', FAKE), Portal)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix='ms_epg_')
    env = dict(os.environ, MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp, MINIKODI_ALLOW_PRIVATE='1', MOVIESCOUT_ALLOW_PRIVATE='1', MOVIESCOUT_FREE='0', PYTHONUNBUFFERED='1')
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
        portals = [{'name': 'Testportal', 'url': UP, 'mac': '00:1A:79:00:00:01'}, {'name': 'Ohne Programm', 'url': UP + '/p2', 'mac': '00:1A:79:00:00:02'}]
        call('/api/settings', {'settings': {'stalker_portals': json.dumps(portals), 'm3u_urls': 'Test = %s/list.m3u' % UP, 'epg_url': UP + '/guide.xml'}})

        print('Stalker Pro: Menüs')
        root = items('stalker_pro', {})
        check('Portale stehen im Startmenü', [x['title'] for x in root] == ['Testportal', 'Ohne Programm'], [x['title'] for x in root])
        home = items('stalker_pro', root[0])
        genres = items('stalker_pro', home[0])
        check('Gruppen: oben „TV-Programm – alle Sender“', genres and genres[0].get('epg_grid') and 'TV-Programm' in genres[0]['title'], [x['title'] for x in genres][:3])
        chl = items('stalker_pro', genres[1])
        check('Senderliste: oben „TV-Programm dieser Gruppe“', chl and chl[0].get('epg_grid') and chl[0].get('epg_name') == 'Deutschland', chl[:1])
        jetzt = [x for x in chl[1:] if str(x.get('plot', '')).startswith('Jetzt: ')]
        check('Senderliste: „Jetzt“ ist da, obwohl das Portal nur Kommendes liefert', len(jetzt) == 45, (len(jetzt), chl[1].get('plot')))
        check('Sender 7: Jetzt aus cur_playing', 'Jetzt: Nachrichten live' in (chl[7].get('plot') or ''), chl[7].get('plot'))

        print('Stalker Pro: TV-Programm (Daten)')
        g = grid('stalker_pro', chl[0])
        meta, chs = g[0], g[1:]
        now = time.time()
        check('Paket 1: Angaben + 30 Sender', meta.get('epg_meta') and meta.get('total') == 45 and len(chs) == 30, (meta, len(chs)))
        check('Jeder Sender hat die laufende Sendung', all(any(runs(r, now) for r in c.get('epg') or []) for c in chs),
              [c['title'] for c in chs if not any(runs(r, now) for r in c.get('epg') or [])])
        c0 = chs[0]
        cur0 = next(r for r in c0['epg'] if runs(r, now))
        check('Laufende Sendung mit Titel, Zeiten und Beschreibung', cur0[2].startswith('Sendung 0.') and cur0[3].startswith('Beschreibung'), cur0)
        c6 = next(r for r in chs[6]['epg'] if runs(r, now))
        check('Ohne Kurzprogramm: Titel aus cur_playing, Beginn unbekannt', c6[2] == 'Nachrichten live' and len(c6) == 5 and c6[4] == 1, c6)
        check('Sender abspielbar (Live)', c0.get('kind') == 'play' and c0.get('live') and c0['params'].get('cmd'), c0)
        g2 = grid('stalker_pro', chl[0], off=30)
        check('Paket 2: die restlichen 15 Sender', len(g2) == 16 and g2[1]['title'] == 'Sender 31', (len(g2), g2[1:2]))

        print('M3U / IPTV: TV-Programm (Daten)')
        m_root = items('m3u_iptv', {})
        check('M3U: oben „TV-Programm – alle Sender“', m_root and m_root[0].get('epg_grid'), [x['title'] for x in m_root][:3])
        mg = []
        for k in range(20):
            mg = grid('m3u_iptv', m_root[0], tag='&t=%d' % k)
            if mg and not mg[0].get('wait'):
                break
            time.sleep(1)
        now = time.time()
        check('M3U: 3 Sender mit Programm aus dem Guide', len(mg) == 4 and all(c.get('epg') for c in mg[1:]), mg[:2])
        mcur = next((r for r in mg[1]['epg'] if runs(r, now)), None) if len(mg) > 1 else None
        check('M3U: laufende Sendung mit Beschreibung', bool(mcur) and mcur[3].startswith('Beschreibung'), mcur)

        print('Stalker Pro: Portal ohne Programm, Guide (XMLTV) als Ersatz')
        g3 = items('stalker_pro', items('stalker_pro', root[1])[0])
        xg = []
        for k in range(20):
            xg = grid('stalker_pro', g3[0], tag='&t=%d' % k)
            if xg and not xg[0].get('wait'):
                break
            time.sleep(1)
        now = time.time()
        check('Ersatz: Programm aus dem Guide, mit laufender Sendung', len(xg) == 4 and all(any(runs(r, now) for r in c.get('epg') or []) for c in xg[1:]), xg[:2])

        print('Oberfläche: TV-Programm mit der Fernbedienung')
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={'width': 1280, 'height': 720}, user_agent='Mozilla/5.0 (Linux; Android 12) MovieScoutApp/2')
            pg = ctx.new_page()
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(API + '/ui/?api=' + API); pg.wait_for_timeout(500)
            pg.wait_for_function('typeof providers !== "undefined" && providers.length', timeout=20000)
            pg.evaluate("(e) => { window._eg = e; activate(e); }", chl[0])
            pg.wait_for_selector('.epgl .eg-row', timeout=20000); pg.wait_for_timeout(500)
            n_rows = pg.evaluate("document.querySelectorAll('.epgl .eg-row').length")
            check('Nur sichtbare Zeilen gezeichnet', 5 <= n_rows < 30, n_rows)
            check('Kopf: Sender-Zahl', '45 Sender' in pg.evaluate("document.querySelector('.eg-sub').textContent"))
            lab = pg.evaluate("[...document.querySelectorAll('.eg-ruler span')].map((x) => x.textContent)")
            check('Zeitleiste in halben Stunden (3 Stunden)', len(lab) == 6 and all(len(x) >= 5 for x in lab), lab)
            check('Rote Linie „jetzt“ sichtbar', pg.evaluate("!document.querySelector('.eg-now').hidden"))
            on = lambda: pg.evaluate("(() => { const c = document.querySelector('.eg-p.on'); const r = c && c.closest('.eg-row'); return c ? { t: c.querySelector('b').textContent, cur: c.classList.contains('cur'), row: r._k } : null; })()")
            inf = lambda: pg.evaluate("document.querySelector('.eg-info').innerText")
            f = on()
            check('Start: laufende Sendung des ersten Senders markiert', f and f['row'] == 0 and f['cur'], f)
            check('Infozeile: „Läuft gerade“ + Beschreibung', 'Läuft gerade' in inf() and 'Beschreibung zu' in inf(), inf())
            check('Fokus liegt im Raster', pg.evaluate("document.activeElement.classList.contains('eg-body')"))
            pg.keyboard.press('ArrowRight'); pg.wait_for_timeout(150)
            f2 = on()
            check('▶: nächste Sendung', f2 and f2['row'] == 0 and not f2['cur'] and f2['t'] != f['t'], f2)
            check('Infozeile: „Beginnt in“', 'Beginnt in' in inf(), inf())
            pg.keyboard.press('Enter'); pg.wait_for_timeout(500)
            check('OK auf spätere Sendung: Infos mit „Sender ansehen“', pg.evaluate("[...document.querySelectorAll('.panel button')].some((x) => x.textContent === '▶ Sender ansehen')"))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(400)
            check('Zurück: wieder im Raster', pg.evaluate("document.activeElement.classList.contains('eg-body')") and on() == f2, on())
            pg.keyboard.press('ArrowLeft'); pg.wait_for_timeout(150)
            pg.keyboard.press('ArrowDown'); pg.keyboard.press('ArrowDown'); pg.wait_for_timeout(200)
            f3 = on()
            check('▼▼: dritter Sender, laufende Sendung', f3 and f3['row'] == 2 and f3['cur'], f3)
            pg.keyboard.down('Enter'); pg.wait_for_timeout(800); pg.keyboard.up('Enter'); pg.wait_for_timeout(500)
            check('OK halten: Infos statt Abspielen', pg.evaluate("!!document.querySelector('.panel .eg-pd')") and not pg.evaluate("!!document.querySelector('#player')"))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(400)
            pg.keyboard.press('Enter'); pg.wait_for_selector('#player', timeout=15000); pg.wait_for_timeout(500)
            check('OK auf laufende Sendung: Sender startet, Raster verschwindet dahinter', pg.evaluate("getComputedStyle(document.querySelector('.epgl')).visibility") == 'hidden')
            pg.evaluate("history.back()"); pg.wait_for_timeout(900)
            check('Film zu: zurück im Raster, gleiche Stelle', not pg.evaluate("!!document.querySelector('#player')") and on() and on()['row'] == 2, on())
            pg.keyboard.press('PageDown'); pg.wait_for_timeout(200)
            f4 = on()
            check('Seite runter: mehrere Sender weiter', f4 and f4['row'] > 6, f4)
            for _ in range(40):
                pg.keyboard.press('ArrowDown')
            pg.wait_for_timeout(2500)
            f5 = on()
            check('Ende der Liste: Sender 45, zweites Paket geladen', f5 and f5['row'] == 44, f5)
            check('Name aus Paket 2 sichtbar', 'Sender 45' in pg.evaluate("[...document.querySelectorAll('.eg-cn')].map((x) => x.textContent).join(',')"))
            pg.evaluate("document.querySelector('.eg-body').scrollTop = 0"); pg.wait_for_timeout(300)
            for _ in range(50):
                pg.keyboard.press('ArrowUp')
            pg.wait_for_timeout(300)
            pg.keyboard.press('ArrowUp'); pg.wait_for_timeout(200)
            check('▲ in der ersten Zeile: Knopf „Jetzt“', pg.evaluate("document.activeElement.textContent") == 'Jetzt')
            pg.keyboard.press('ArrowRight'); pg.wait_for_timeout(150)
            check('Knopf „20:15“ erreichbar', pg.evaluate("document.activeElement.textContent") == '20:15')
            pg.keyboard.press('Enter'); pg.wait_for_timeout(400)
            lab2 = pg.evaluate("[...document.querySelectorAll('.eg-ruler span')].map((x) => x.textContent)")
            check('20:15: Zeitleiste beginnt um 20:00', lab2[:1] == ['20:00'], lab2)
            f6 = pg.evaluate("(() => { const c = document.querySelector('.eg-p.on'); return c ? c.querySelector('small') && c.querySelector('small').textContent : null; })()")
            check('… und eine Sendung um 20:15 ist markiert', bool(f6), f6)
            check('Fokus wieder im Raster', pg.evaluate("document.activeElement.classList.contains('eg-body')"))
            pg.keyboard.press('ArrowUp'); pg.keyboard.press('ArrowUp'); pg.wait_for_timeout(100)
            pg.evaluate("document.activeElement.blur()")
            pg.evaluate("[...document.querySelectorAll('.eg-top button')].find((x) => x.textContent === 'Jetzt').click()"); pg.wait_for_timeout(300)
            check('Jetzt: rote Linie wieder sichtbar', pg.evaluate("!document.querySelector('.eg-now').hidden"))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(500)
            check('Zurück schließt das TV-Programm', not pg.evaluate("!!document.querySelector('.epgl')"))

            print('Handy: Antippen')
            ph = b.new_context(viewport={'width': 400, 'height': 800}, is_mobile=True, has_touch=True)
            pp = ph.new_page()
            pp.goto(API + '/ui/?api=' + API); pp.wait_for_timeout(500)
            pp.wait_for_function('typeof providers !== "undefined" && providers.length', timeout=20000)
            pp.evaluate("(e) => activate(e)", chl[0])
            pp.wait_for_selector('.epgl .eg-row', timeout=20000); pp.wait_for_timeout(400)
            lab3 = pp.evaluate("[...document.querySelectorAll('.eg-ruler span')].map((x) => x.textContent)")
            check('Schmal: 1,5 Stunden sichtbar', len(lab3) == 3, lab3)
            pp.locator('.eg-row').nth(1).locator('.eg-p').last.click(); pp.wait_for_timeout(200)
            sel = pp.evaluate("(() => { const c = document.querySelector('.eg-p.on'); return c && c.closest('.eg-row')._k; })()")
            check('Antippen markiert die Sendung', sel == 1, sel)
            check('Keine Skriptfehler', not errs, errs)
            b.close()
        check('Portal: Kurzprogramm nur für Sender ohne „Jetzt“ abgefragt', SEEN['short'] <= 48 + 2, SEEN)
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
