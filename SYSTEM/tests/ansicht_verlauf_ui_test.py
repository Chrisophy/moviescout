# -*- coding: utf-8 -*-
"""Ansicht „Auto“ (Ordner als Liste, Filme/Serien als Poster), Umschalter Auto → Poster → Liste, und „Zuletzt gesehen“ mit der
Fernbedienung: OK halten öffnet das Titel-Menü (auch im Fenster), Entfernen markiert den Nachbarn, OK-Wiederholung löst nicht mehrfach aus.

    python tests/ansicht_verlauf_ui_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8936
API = 'http://127.0.0.1:%d' % PORT
passed = failed = 0

SCRAPER = '''SITE_ID = 'ansicht'
SITE_NAME = 'Ansicht Test'


def load(url='', params=None):
    if url == 'filme':
        return [{'title': 'Film %d' % i, 'url': 'm%d' % i, 'year': '2001', 'mediatype': 'movie', 'poster': 'https://x/p%d.jpg' % i,
                 'is_playable': True, 'next_func': 'get_hosters'} for i in range(8)]
    return [{'title': t, 'url': 'filme', 'is_playable': False, 'next_func': 'load', 'poster': 'https://x/logo.png'} for t in
            ('Alle Filme', 'Neu', 'Genres', 'Jahre', 'Suche nach', 'TV-Filme: NEIN')]


def get_hosters(url='', **kw):
    return []
'''


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def call(path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json'} if body is not None else {})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, json.loads(r.read())


def main():
    tmp = tempfile.mkdtemp(prefix='ms_ans_')
    env = dict(os.environ, MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp, MINIKODI_ALLOW_PRIVATE='1', MOVIESCOUT_FREE='0')
    for k in ('MINIKODI_TOKEN', 'MOVIESCOUT_TOKEN', 'MOVIESCOUT_LAN_GATE', 'MOVIESCOUT_LAUNCHER'):
        env.pop(k, None)
    p = subprocess.Popen([sys.executable, 'main.py', '--local', '--port', str(PORT)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                socket.create_connection(('127.0.0.1', PORT), timeout=.3).close(); break
            except OSError:
                time.sleep(.25)
        time.sleep(1)
        check('Test-Scraper gespeichert', call('/api/admin/save', {'kind': 'provider', 'file': 'ansicht.py', 'code': SCRAPER})[0] == 200)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={'width': 1280, 'height': 720}, user_agent='Mozilla/5.0 (Linux; Android 12) MovieScoutApp/2')
            hist = [{'item': {'title': 'Film %d' % i, 'kind': 'play', 'provider_id': 'ansicht', 'provider': 'Ansicht Test', 'url': 'm%d' % i}, 'ts': 1000 - i} for i in range(4)]
            ctx.add_init_script("if (!localStorage.getItem('mk.t0')) { localStorage.setItem('mk.t0', '1'); localStorage.setItem('mk.vmode', '\"grid\"'); localStorage.setItem('mk.hist', %r); }" % json.dumps(hist))
            pg = ctx.new_page()
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(API + '/ui/?api=' + API); pg.wait_for_timeout(1800)
            check('Alte feste Poster-Ansicht wird einmalig auf „Auto“ gestellt', pg.evaluate("viewOverride()") == 'auto', pg.evaluate("viewOverride()"))

            lay = pg.evaluate("""() => {
              const P = (n, extra) => Array.from({ length: n }, (_, i) => Object.assign({ title: 'T' + i, kind: 'play', mediatype: 'movie', poster: 'https://x/' + i + '.jpg' }, extra || {}));
              const F = (n, extra) => Array.from({ length: n }, (_, i) => Object.assign({ title: 'Ordner ' + i, kind: 'folder' }, extra || {}));
              return {
                filme: autoLayout(P(6)),
                ordner: autoLayout(F(6)),
                logos: autoLayout(F(6, { poster: 'https://x/logo.png' })),
                serien: autoLayout(F(6).map((x, i) => Object.assign(x, { mediatype: 'tvshow', poster: 'https://x/s' + i + '.jpg' }))),
                ordnerBilder: autoLayout(F(6).map((x, i) => Object.assign(x, { poster: 'https://x/o' + i + '.jpg' }))),
                staffeln: autoLayout(F(5, { mediatype: 'season' })),
                live: autoLayout(P(4, { live: true })),
                mitSuche: autoLayout([{ title: 'Suche', kind: 'search' }, ...F(3), { title: 'Weiter »', kind: 'folder' }]),
              };
            }""")
            check('Auto: Filme mit Bildern als Poster', lay['filme'] == 'grid', lay)
            check('Auto: Ordner/Genres als Liste', lay['ordner'] == 'rows', lay)
            check('Auto: Menü mit Senderlogo als Liste (kleines Bild)', lay['logos'] == 'thumbs', lay)
            check('Auto: Serien mit Bildern als Poster', lay['serien'] == 'grid', lay)
            check('Auto: Ordner mit lauter verschiedenen Bildern als Poster', lay['ordnerBilder'] == 'grid', lay)
            check('Auto: Staffeln ohne Bild als Liste', lay['staffeln'] == 'rows', lay)
            check('Auto: Live-Sender als Liste', lay['live'] == 'live', lay)
            check('Auto: Suche/Weiter zählen nicht mit', lay['mitSuche'] == 'rows', lay)

            pg.evaluate("openProvider({ id: 'ansicht', name: 'Ansicht Test' })")
            pg.wait_for_selector('main .vmsw', timeout=10000); pg.wait_for_timeout(500)
            st = lambda: pg.evaluate("({ grid: document.querySelectorAll('main .grid .card').length, rows: document.querySelectorAll('main .rows .row').length, label: document.querySelector('main .vmsw .sl').textContent })")
            check('Menü der Quelle: Liste, Knopf zeigt „Auto“', st()['rows'] == 6 and st()['grid'] == 0 and st()['label'] == 'Auto', st())
            pg.evaluate("document.querySelector('main .vmsw').click()"); pg.wait_for_timeout(700)
            check('Tippen: Poster', st()['grid'] == 6 and st()['label'] == 'Poster', st())
            check('Fokus bleibt auf dem Ansicht-Knopf', pg.evaluate("document.activeElement.classList.contains('vmsw')"))
            pg.evaluate("document.querySelector('main .vmsw').click()"); pg.wait_for_timeout(700)
            check('Nochmal: Liste', st()['rows'] == 6 and st()['label'] == 'Liste', st())
            pg.evaluate("document.querySelector('main .vmsw').click()"); pg.wait_for_timeout(700)
            check('Nochmal: wieder Auto', st()['label'] == 'Auto' and pg.evaluate("viewOverride()") == 'auto', st())
            pg.evaluate("[...document.querySelectorAll('main .rows .row')][0].click()"); pg.wait_for_timeout(1200)
            check('Unterordner mit Filmen: Poster', st()['grid'] == 8, st())

            print('Zuletzt gesehen (Fernbedienung)')
            pg.evaluate("() => { lastPtr = 'mouse'; }")
            pg.evaluate("deskShelf('hist')"); pg.wait_for_selector('.shelf .card', timeout=5000); pg.wait_for_timeout(300)
            check('Fenster zeigt 4 Titel', pg.evaluate("document.querySelectorAll('.shelf .card').length") == 4)
            pg.evaluate("document.querySelectorAll('.shelf .card')[1].focus()")
            clicks = pg.evaluate("() => { window._klick = 0; document.querySelectorAll('.shelf .card').forEach((c) => c.addEventListener('click', () => window._klick++, true)); return 0; }")
            pg.keyboard.down('Enter'); pg.wait_for_timeout(250)
            for _ in range(5):
                pg.evaluate("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 13, repeat: true, bubbles: true, cancelable: true }))")
                pg.wait_for_timeout(80)
            pg.wait_for_timeout(500)
            pg.keyboard.up('Enter'); pg.wait_for_timeout(300)
            check('OK halten im Fenster: Titel-Menü statt Film', pg.evaluate("!!document.querySelector('.cardmenu')") and pg.evaluate("window._klick") == 0, pg.evaluate("window._klick"))
            btn = pg.get_by_role('button', name='Aus dem Verlauf entfernen')
            check('Menü bietet „Aus dem Verlauf entfernen“', btn.count() == 1)
            btn.click(); pg.wait_for_timeout(700)
            check('Eintrag entfernt', pg.evaluate("store.get('hist', []).length") == 3 and pg.evaluate("document.querySelectorAll('.shelf .card').length") == 3)
            check('Danach ist der Nachbar markiert (nicht ganz oben, nicht nichts)', pg.evaluate("[...document.querySelectorAll('.shelf .card')].indexOf(document.activeElement)") == 1,
                  pg.evaluate("document.activeElement && document.activeElement.className"))
            pg.evaluate("document.querySelectorAll('.shelf .card')[0].focus()")
            pg.keyboard.press('ArrowLeft'); pg.wait_for_timeout(200)
            check('Links am Rand: bleibt auf dem Titel', pg.evaluate("[...document.querySelectorAll('.shelf .card')].indexOf(document.activeElement)") == 0)
            pg.keyboard.press('Escape'); pg.wait_for_timeout(400)

            pg.evaluate("goHome()"); pg.wait_for_timeout(1500)
            n0 = pg.evaluate("document.querySelectorAll('main [data-sec=hist] .card').length")
            if n0 >= 2:
                pg.evaluate("() => { const c = document.querySelectorAll('main [data-sec=hist] .card')[1]; c.focus(); openCardMenu(c._fav, c); }")
                pg.wait_for_selector('.cardmenu', timeout=5000)
                pg.get_by_role('button', name='Aus dem Verlauf entfernen').click(); pg.wait_for_timeout(1200)
                idx = pg.evaluate("[...document.querySelectorAll('main [data-sec=hist] .card')].indexOf(document.activeElement)")
                check('Startseite: nach dem Entfernen ist der Nachbar markiert', idx == 1 and pg.evaluate("document.querySelectorAll('main [data-sec=hist] .card').length") == n0 - 1, (idx, n0))
            else:
                check('Startseite zeigt „Zuletzt gesehen“', False, n0)
            print('OK-Wiederholung')
            pg.evaluate("""() => { window._n = 0; const b = document.createElement('button'); b.id = 'tb'; b.setAttribute('data-f', ''); b.textContent = 'T';
              b.onclick = () => window._n++; document.body.append(b); b.focus(); }""")
            pg.keyboard.press('Enter'); pg.wait_for_timeout(100)
            gesperrt = [pg.evaluate("!document.getElementById('tb').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 13, repeat: true, bubbles: true, cancelable: true }))") for _ in range(3)]
            check('Erster Druck löst aus', pg.evaluate("window._n") == 1, pg.evaluate("window._n"))
            check('Wiederholungen beim Halten werden abgefangen', gesperrt == [True, True, True], gesperrt)
            frei = pg.evaluate("!document.getElementById('tb').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 13, repeat: false, bubbles: true, cancelable: true }))")
            check('Normaler Druck bleibt unberührt', frei is False, frei)
            check('Keine Skriptfehler', not errs, errs)
            b.close()
    finally:
        p.terminate()
        try:
            p.wait(10)
        except Exception:                                  # noqa: BLE001
            p.kill()
    print('\n%d ok, %d Fehler' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
