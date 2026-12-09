# -*- coding: utf-8 -*-
"""Liste bleibt stehen: nach Info/Favoriten/Titel-Menü und nach dem Zurück aus einem Ordner bleibt der Titel markiert und die
Seite an derselben Stelle. Außerdem: „Jetzt laden“ zeigt erst die Auswahl der Scraper/Gadgets.

    python tests/liste_fokus_ui_test.py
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
PORT = 8934
API = 'http://127.0.0.1:%d' % PORT
passed = failed = 0

SCRAPER = '''SITE_ID = 'viele'
SITE_NAME = 'Viele Titel'


def load(url='', params=None):
    if url.startswith('ordner'):
        return [{'title': 'Folge %d' % i, 'url': 'f%d' % i, 'is_playable': True, 'next_func': 'get_hosters'} for i in range(12)]
    out = [{'title': 'Film %02d' % i, 'url': 'm%d' % i, 'year': '2001', 'mediatype': 'movie', 'is_playable': True, 'next_func': 'get_hosters'} for i in range(60)]
    out[45] = {'title': 'Ordner 45', 'url': 'ordner45', 'is_playable': False, 'next_func': 'load'}
    return out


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
    tmp = tempfile.mkdtemp(prefix='ms_fok_')
    env = dict(os.environ, MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp, MINIKODI_ALLOW_PRIVATE='1')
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
        s, d = call('/api/admin/save', {'kind': 'provider', 'file': 'viele.py', 'code': SCRAPER})
        check('Test-Scraper gespeichert', s == 200, d)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(); pg = b.new_page(viewport={'width': 1280, 'height': 720})
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(API + '/ui/?api=' + API); pg.wait_for_timeout(1800)
            pg.evaluate("openProvider({ id: 'viele', name: 'Viele Titel' })")
            pg.wait_for_selector('main .row', timeout=10000); pg.wait_for_timeout(600)
            for _ in range(6):
                pg.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)'); pg.wait_for_timeout(250)
            pg.evaluate('window.scrollTo(0, 0)'); pg.wait_for_timeout(200)
            n = pg.evaluate("document.querySelectorAll('main .row').length")
            check('Liste mit vielen Titeln', n >= 50, n)

            def fokus():
                return pg.evaluate("() => { const a = document.activeElement; const c = [...document.querySelectorAll('main .row')]; return c.indexOf(a); }")

            pg.evaluate("() => { const c = document.querySelectorAll('main .row')[40]; c.focus(); c.scrollIntoView({ block: 'center' }); }")
            pg.wait_for_timeout(300)
            y0 = pg.evaluate('scrollY')
            check('Unten in der Liste', y0 > 500 and fokus() == 40, (y0, fokus()))
            pg.keyboard.press('i'); pg.wait_for_selector('.infopanel', timeout=5000); pg.wait_for_timeout(400)
            pg.keyboard.press('Escape'); pg.wait_for_timeout(500)
            check('Nach Info: derselbe Titel markiert', fokus() == 40, fokus())
            check('Nach Info: Seite an derselben Stelle', abs(pg.evaluate('scrollY') - y0) < 30, (pg.evaluate('scrollY'), y0))
            pg.keyboard.press('f'); pg.wait_for_selector('.favpick', timeout=5000); pg.wait_for_timeout(300)
            pg.evaluate("[...document.querySelectorAll('.favpick .chip')].find((x) => x.textContent.startsWith('+')).click()"); pg.wait_for_timeout(300)
            pg.keyboard.press('Escape'); pg.wait_for_timeout(500)
            check('Nach Favoriten: derselbe Titel markiert', fokus() == 40, fokus())
            check('Nach Favoriten: Seite an derselben Stelle', abs(pg.evaluate('scrollY') - y0) < 30, (pg.evaluate('scrollY'), y0))
            check('Stern ist gesetzt', pg.evaluate("!!document.querySelectorAll('main .row')[40].querySelector('.star.on') || isFav(document.querySelectorAll('main .row')[40]._fav)"))
            pg.evaluate("openCardMenu(document.querySelectorAll('main .row')[40]._fav, document.querySelectorAll('main .row')[40])")
            pg.wait_for_selector('.cardmenu', timeout=5000); pg.wait_for_timeout(200)
            pg.get_by_role('button', name='Info', exact=True).click(); pg.wait_for_selector('.infopanel', timeout=5000); pg.wait_for_timeout(300)
            pg.keyboard.press('Escape'); pg.wait_for_timeout(500)
            check('Titel-Menü → Info → zurück: derselbe Titel', fokus() == 40 and pg.evaluate('document.querySelectorAll(".layer").length') == 0, fokus())
            pg.keyboard.press('ArrowDown'); pg.wait_for_timeout(300)
            f = fokus()
            check('Danach Pfeil runter: geht von dort weiter, nicht nach oben', f > 40, f)

            pg.evaluate("() => { document.activeElement.blur(); }")
            y1 = pg.evaluate('scrollY')
            pg.keyboard.press('ArrowDown'); pg.wait_for_timeout(300)
            f = fokus()
            check('Ohne Markierung: Pfeil nimmt einen sichtbaren Titel statt den ersten', f > 20 and pg.evaluate('scrollY') > y1 - 200, (f, pg.evaluate('scrollY'), y1))

            pg.evaluate("() => { const c = document.querySelectorAll('main .row')[45]; c.focus(); c.scrollIntoView({ block: 'center' }); }")
            pg.wait_for_timeout(200)
            y2 = pg.evaluate('scrollY')
            pg.keyboard.press('Enter'); pg.wait_for_timeout(1200)
            check('Ordner geöffnet', 'Folge 0' in pg.evaluate("document.querySelector('main').innerText"))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(1200)
            check('Zurück aus dem Ordner: Ordner-Titel markiert', fokus() == 45, fokus())
            check('Zurück aus dem Ordner: Seite an derselben Stelle', abs(pg.evaluate('scrollY') - y2) < 30, (pg.evaluate('scrollY'), y2))

            print('Auswahl beim Laden')
            sent = {}
            files = [{'name': 'alpha.py', 'label': 'Alpha TV', 'size': 1, 'installiert': True, 'an': True, 'neu': False},
                     {'name': 'beta.py', 'label': 'Beta Kino', 'size': 1, 'installiert': False, 'an': True, 'neu': False},
                     {'name': 'gamma.py', 'label': 'Gamma', 'size': 1, 'installiert': False, 'an': False, 'neu': True}]
            pg.route('**/api/admin/github_list', lambda r: r.fulfill(status=200, content_type='application/json',
                     body=json.dumps({'single': False, 'url': 'x', 'kind': json.loads(r.request.post_data or '{}').get('kind'), 'files': files, 'auto': False, 'gespeichert': True})))

            def sel(r):
                sent.update(json.loads(r.request.post_data))
                r.fulfill(status=200, content_type='application/json', body=json.dumps({'state': 'done', 'kind': 'provider', 'changed': 1, 'unchanged': 1, 'failed': 0, 'entfernt': ['beta.py'], 'neu': []}))
            pg.route('**/api/admin/github_select', sel)
            pg.evaluate("openSettings()"); pg.wait_for_selector('.panel h2', timeout=8000); pg.wait_for_timeout(500)
            pg.evaluate("""() => { const t = [...document.querySelectorAll('.panel button')].find((x) => x.textContent.includes('Quellen & Listen')); if (t) t.click(); }""")
            pg.wait_for_timeout(400)
            pg.evaluate("""() => { const i = [...document.querySelectorAll('.panel input')].find((x) => x.placeholder.includes('Chrisophy/scraper'));
              [...i.closest('.field').querySelectorAll('button')].find((x) => x.textContent === 'Jetzt laden').click(); }""")
            pg.wait_for_selector('.ghpick', timeout=8000); pg.wait_for_timeout(300)
            rows = pg.evaluate("[...document.querySelectorAll('.ghpick .favrow')].map((b) => [b.querySelector('.t').textContent, b.getAttribute('aria-checked'), b.querySelector('.m').textContent])")
            check('Auswahl zeigt alle Dateien mit Zustand', rows == [['Alpha TV', 'true', 'installiert'], ['Beta Kino', 'true', ''], ['Gamma', 'false', 'neu']], rows)
            check('Erstes Bedienelement ist „Übernehmen“', pg.evaluate("document.activeElement.textContent") == 'Übernehmen', pg.evaluate("document.activeElement.textContent"))
            check('Zähler', pg.evaluate("document.querySelector('.ghpick .hint').textContent") == '2 von 3 ausgewählt')
            pg.evaluate("[...document.querySelectorAll('.ghpick .favrow')][1].click()")
            pg.evaluate("[...document.querySelectorAll('.ghpick .favrow')][2].click()")
            check('Zähler nach Umschalten', pg.evaluate("document.querySelector('.ghpick .hint').textContent") == '2 von 3 ausgewählt')
            pg.evaluate("[...document.querySelectorAll('.ghpick button')].find((x) => x.textContent === 'Übernehmen').click()")
            pg.wait_for_timeout(1200)
            check('Übernommen: Abgewähltes und alle bekannten Dateien gesendet', sent.get('aus') == ['beta.py'] and sent.get('bekannt') == ['alpha.py', 'beta.py', 'gamma.py'] and sent.get('auto') is False and sent.get('kind') == 'provider', sent)
            check('Auswahl geschlossen, Einstellungen noch offen', pg.evaluate("!document.querySelector('.ghpick') && !!document.querySelector('.panel')"))
            pg.evaluate("""() => { const i = [...document.querySelectorAll('.panel input')].find((x) => x.placeholder.includes('Chrisophy/gadgets'));
              [...i.closest('.field').querySelectorAll('button')].find((x) => x.textContent === 'Jetzt laden').click(); }""")
            pg.wait_for_selector('.ghpick', timeout=8000)
            check('Gadgets: eigene Überschrift', 'Gadgets' in pg.evaluate("document.querySelector('.ghpick h2').textContent"))
            pg.evaluate("[...document.querySelectorAll('.ghpick button')].find((x) => x.textContent === 'Keine').click()")
            check('„Keine“ hakt alles ab', pg.evaluate("document.querySelector('.ghpick .hint').textContent") == '0 von 3 ausgewählt')
            pg.keyboard.press('Escape'); pg.wait_for_timeout(400)
            check('Abbrechen schließt nur die Auswahl', pg.evaluate("!document.querySelector('.ghpick') && !!document.querySelector('.panel')"))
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
