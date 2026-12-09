# -*- coding: utf-8 -*-
"""Test der Erweiterung „Filmwahl“ (Glücksrad + Stimmung) mit echter Engine und Browser.

    python tests/filmwahl_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
PORT = 8897
passed = failed = 0

TG = '''# -*- coding: utf-8 -*-
SITE_ID = 'tg'
SITE_NAME = 'Genre Test'
SITE_DOMAIN = 'tg.test'


def _plays(prefix, n=4):
    return [{'title': '%s %d' % (prefix, i), 'url': 'u-%s-%d' % (prefix.lower(), i), 'next_func': 'get_hosters', 'is_playable': True, 'year': 2000 + i}
            for i in range(1, n + 1)]


def load(url='', params=None):
    if not url:
        return [
            {'title': 'Genres', 'url': 'box', 'next_func': 'load', 'is_playable': False},
            {'title': 'Action', 'url': 'cat:action', 'next_func': 'load', 'is_playable': False},
            {'title': 'Serien', 'url': 'cat:serien', 'next_func': 'load', 'is_playable': False},
            {'title': 'Seite 2', 'url': 'p2', 'next_func': 'load', 'is_playable': False},
        ]
    if url == 'box':
        return [{'title': t, 'url': 'cat:' + t.lower(), 'next_func': 'load', 'is_playable': False}
                for t in ('Krimi', 'Komödie', 'Horror', 'Liebesfilm', 'Drama', 'Serien Drama')]
    if url.startswith('cat:'):
        return _plays(url[4:].capitalize())
    return []


def search(query='', params=None):
    if query.lower() == 'fantasy':
        return _plays('Fantasy')
    return []


def get_hosters(title='', year='', season=0, episode=0, imdb='', tmdb='', url='', params=None):
    return []
'''


def check(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1
        print('  ok   ', name)
    else:
        failed += 1
        print('  FEHLER', name, extra)


def http(path, body=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = Request('http://127.0.0.1:%d%s' % (PORT, path), data=data, method=method or ('POST' if data is not None else 'GET'),
                  headers={'Content-Type': 'application/json'} if data is not None else {})
    try:
        with urlopen(req, timeout=60) as r:
            txt, code = r.read(), r.status
    except HTTPError as e:
        txt, code = e.read(), e.code
    try:
        return code, json.loads(txt)
    except Exception:                                      # noqa: BLE001
        return code, txt.decode('utf-8', 'replace')


def wait(cond, secs=6):
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:                                  # noqa: BLE001
            pass
        time.sleep(0.15)
    return False


def setv(**values):
    code, _ = http('/api/admin/ext/settings', {'ext': 'filmwahl', 'values': values})
    http('/api/cache/clear', {})
    return code


def treffer(modus, wert):
    return http('/api/x/filmwahl/treffer?modus=%s&wert=%s' % (modus, quote(wert)))


def main():
    tmp = Path(tempfile.mkdtemp(prefix='ms_fw_'))
    provs = tmp / 'providers'
    provs.mkdir()
    (provs / 'tg.py').write_text(TG, 'utf-8')
    (provs / 'tg2.py').write_text(TG.replace("'tg'", "'tg2'").replace('Genre Test', 'Zweitquelle').replace('tg.test', 'tg2.test').replace('u-%s-%d', 'v-%s-%d'), 'utf-8')
    env = dict(os.environ, MINIKODI_PROVIDERS=str(provs), MINIKODI_DATA=str(tmp / 'd'), MOVIESCOUT_DATA=str(tmp / 'd'), PYTHONUNBUFFERED='1')
    for k in ('MINIKODI_TOKEN', 'MOVIESCOUT_TOKEN', 'MOVIESCOUT_LAN_GATE', 'MOVIESCOUT_LAUNCHER'):
        env.pop(k, None)
    p = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--local', '--port', str(PORT)], env=env, cwd=str(ROOT),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert wait(lambda: socket.create_connection(('127.0.0.1', PORT), timeout=0.3).close() or True, 30), 'Engine startet nicht'
        time.sleep(1)
        code, js = http('/api/admin/examples/install', {'id': 'filmwahl'})
        check('Beispiel „filmwahl“ lässt sich installieren', code == 200 and js.get('ok'), (code, js))
        ui = http('/api/ext/ui')[1]
        menus = {m['id']: m for m in ui['menus'] if m['ext'] == 'filmwahl'}
        check('Zwei Kacheln: Glücksrad und Stimmung', set(menus) == {'rad', 'stimmung'}, ui['menus'])
        check('Kachel für den Streifen oben', any(w['ext'] == 'filmwahl' for w in ui['widgets']), ui['widgets'])

        code, d = http('/api/x/filmwahl/daten')
        check('Daten: 12 Genres und 10 Stimmungen', code == 200 and len(d['genres']) == 12 and len(d['moods']) == 10, d)
        names = [m['name'] for m in d['moods']]
        check('Stimmungen enthalten Traurig, Trennung und Spaß', all(x in names for x in ('Traurig', 'Trennung', 'Spaß')), names)

        print('Glücksrad (Titel)')
        code, r = treffer('rad', 'Krimi')
        t = [x['title'] for x in r.get('titel', [])]
        check('Krimi: Titel aus dem Ordner „Genres → Krimi“', code == 200 and t and all(x.startswith('Krimi') for x in t), (code, r))
        check('Quelle und Jahr werden mitgeliefert', all(x['quelle'] and x['year'] for x in r['titel']), r)
        qs = set()
        for _ in range(4):
            qs |= {x['quelle'] for x in treffer('rad', 'Krimi')[1]['titel']}
        check('Titel kommen aus mehreren Quellen (nicht nur aus einer)', qs == {'Genre Test', 'Zweitquelle'}, qs)
        check('Jeder Titel bringt seinen Eintrag zum Öffnen mit', all(x['item'].get('kind') == 'play' and x['item'].get('provider_id') for x in r['titel']), r['titel'][:1])
        code, r = treffer('rad', 'Action')
        check('Action: Ordner direkt auf der obersten Ebene', code == 200 and r['titel'] and all(x['title'].startswith('Action') for x in r['titel']), (code, r))
        code, r = treffer('rad', 'Komödie')
        check('Komödie: Umlaut-Muster findet den Ordner', code == 200 and r['titel'] and all(x['title'].startswith('Kom') for x in r['titel']), (code, r))
        check('Unbekanntes Genre wird abgelehnt', treffer('rad', 'Quatsch')[0] == 400)
        setv(genres='Fantasy, Action, Krimi')
        code, r = treffer('rad', 'Fantasy')
        check('Genre ohne Ordner: Suche der Quelle als Ersatz', code == 200 and r['titel'] and all(x['title'].startswith('Fantasy') for x in r['titel']), (code, r))
        setv(genres='A, B')
        check('Weniger als 3 Genres: Standardliste', len(http('/api/x/filmwahl/daten')[1]['genres']) == 12)
        setv(genres='', anzahl=2)
        code, r = treffer('rad', 'Krimi')
        check('Anzahl-Einstellung begrenzt die Titel', code == 200 and len(r['titel']) == 2, r)
        setv(anzahl=8)

        print('Stimmung')
        code, r = treffer('stimmung', 'trennung')
        t = [x['title'] for x in r.get('titel', [])]
        check('Trennung: Titel aus Liebesfilm, Drama und Komödie gemischt', code == 200 and len(t) >= 6 and {x.split()[0] for x in t} >= {'Liebesfilm', 'Drama'}, (code, t))
        check('Serien-Ordner („Serien Drama“) werden übersprungen', not any('Serien' in x for x in t), t)
        check('Antwort nennt Name, Symbol und passende Genres', r['label'] == 'Trennung' and r['emoji'] == '💔' and 'Liebesfilm' in r['genres'], r)
        check('Unbekannte Stimmung wird abgelehnt', treffer('stimmung', 'quatsch')[0] == 400)
        check('Unbekannter Modus wird abgelehnt', treffer('x', 'y')[0] == 400)

        print('Kacheln')
        code, r = http('/api/ext/items?kind=menus&ext=filmwahl&id=stimmung')
        its = r.get('items', []) if code == 200 else []
        check('Kachel „Stimmung“ zeigt Titel zur zuletzt gewählten Stimmung (abspielbar)', its and all(i['kind'] == 'play' for i in its), (code, r))
        code, r = http('/api/ext/items?kind=menus&ext=filmwahl&id=rad')
        its = r.get('items', []) if code == 200 else []
        check('Kachel „Glücksrad“ zeigt Titel zum zuletzt gedrehten Genre', its and all(i['title'].startswith('Krimi') for i in its), (code, r))
        sub = [w for w in http('/api/ext/ui')[1]['widgets'] if w['ext'] == 'filmwahl']
        check('Streifen-Kachel nennt die letzte Wahl', sub != [], sub)
        setv(quellen='gibtesnicht')
        code, r = http('/api/ext/items?kind=menus&ext=filmwahl&id=rad')
        check('Keine passende Quelle: verständliche Meldung', code == 400 and 'nichts gefunden' in json.dumps(r, ensure_ascii=False), (code, r))
        setv(quellen='')

        print('Seiten im Browser')
        from playwright.sync_api import sync_playwright
        base = 'http://127.0.0.1:%d/api/x/filmwahl/' % PORT
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page(viewport={'width': 1280, 'height': 720})
            errs = []
            pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(base + 'rad')
            pg.wait_for_function("() => window.FW && FW.state().mode === 'rad' && !document.querySelector('#wheel').hidden", timeout=15000)
            check('Rad: Zeichenfläche sichtbar, Knopf „Drehen“', 'Drehen' in pg.inner_text('#go'))
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(300)
            check('Rad: OK startet die Drehung (Rad dreht, nicht gleich fertig)', pg.evaluate("() => FW.state().busy"))
            pg.wait_for_function("() => FW.state().shown", timeout=20000)
            head = pg.inner_text('#res h2')
            g = pg.evaluate("() => FW.state().last.label")
            check('Rad: Ergebnis zeigt das Genre', head.endswith(g) and g in http('/api/x/filmwahl/daten')[1]['genres'], (head, g))
            check('Rad: Das Ergebnis ist das Genre unter dem Zeiger', pg.evaluate("() => FW.state().pointer") == g, (pg.evaluate("() => FW.state().pointer"), g))
            check('Rad: Alles passt auf einen Bildschirm (ohne Scrollen)', pg.evaluate("() => { const r = [...document.querySelectorAll('#L, #R, #wheel, #go, #res li:last-child')].filter(e => e.offsetParent).map(e => e.getBoundingClientRect()); return r.every(b => b.top >= -1 && b.bottom <= innerHeight + 1 && b.right <= innerWidth + 1) && document.documentElement.scrollHeight <= innerHeight + 1 }"))
            for _ in range(10):                      # ein Genre ohne Treffer im Testprovider? Dann nochmal drehen
                if pg.locator('#res li').count() >= 2:
                    break
                pg.keyboard.press('Enter')
                pg.wait_for_function("() => !FW.state().busy && FW.state().shown", timeout=20000)
            g = pg.evaluate("() => FW.state().last.label")
            for vw, vh in ((1200, 540), (960, 540), (1920, 1080), (390, 780)):
                pg.set_viewport_size({'width': vw, 'height': vh}); pg.wait_for_timeout(150)
                check('Rad: passt bei %dx%d auf einen Bildschirm' % (vw, vh), pg.evaluate("() => { const r = [...document.querySelectorAll('#L, #R, #wheel, #go, #res li:last-child')].filter(e => e.offsetParent).map(e => e.getBoundingClientRect()); return r.every(b => b.top >= -1 && b.bottom <= innerHeight + 1 && b.right <= innerWidth + 1) && document.documentElement.scrollHeight <= innerHeight + 1 }"))
            pg.set_viewport_size({'width': 1280, 'height': 720})
            pg.evaluate("() => { window.__o = []; window.activate = (i) => window.__o.push(i.title) }")
            pg.keyboard.press('ArrowRight'); pg.keyboard.press('ArrowDown')
            check('Rad: Pfeile wählen einen Titel (Fokus in der Liste)', pg.evaluate("() => FW.state().ri") == 1)
            pg.keyboard.press('Enter')
            check('Rad: OK auf einem Titel öffnet ihn in der App', pg.evaluate("() => __o.length") == 1 and g in pg.evaluate("() => __o[0]"), pg.evaluate("() => __o"))
            pg.locator('#res li').first.click()
            check('Rad: Antippen eines Titels öffnet ihn', pg.evaluate("() => __o.length") == 2)
            pg.keyboard.press('ArrowLeft')
            check('Rad: Pfeil links springt zurück zum Knopf', pg.evaluate("() => FW.state().ri") == -1)
            check('Rad: Kein Hinweistext „Zum Abspielen“ mehr, Knopf „Nochmal drehen“', 'Zum Abspielen' not in pg.inner_text('#res') and 'Nochmal' in pg.inner_text('#go'))
            seen, same = set(), True
            for _ in range(8):
                pg.keyboard.press('Enter')
                pg.wait_for_function("() => !FW.state().busy && FW.state().shown", timeout=20000)
                seen.add(pg.evaluate("() => FW.state().last.label"))
                same = same and pg.evaluate("() => FW.state().pointer === FW.state().last.label")
            check('Rad: mehrere Drehungen liefern wechselnde Genres', len(seen) >= 2, seen)
            check('Rad: bei allen Drehungen stimmen Zeiger und Ergebnis überein', same)

            pg.goto(base + 'stimmung')
            pg.wait_for_function("() => window.FW && document.querySelectorAll('#moods button').length === 10", timeout=15000)
            check('Stimmung: zehn Knöpfe, einer ist markiert', pg.locator('#moods button.f').count() == 1)
            s0 = pg.evaluate("() => FW.state().sel")
            pg.keyboard.press('ArrowRight')
            check('Stimmung: Pfeil rechts wandert weiter', pg.evaluate("() => FW.state().sel") == s0 + 1)
            pg.keyboard.press('ArrowDown')
            check('Stimmung: Pfeil runter springt eine Zeile', pg.evaluate("() => FW.state().sel") > s0 + 1)
            pg.locator('#moods button', has_text='Spaß').click()
            pg.wait_for_function("() => FW.state().shown", timeout=20000)
            check('Stimmung: Ergebnis „Spaß“ mit Titeln', 'Spaß' in pg.inner_text('#res h2') and pg.locator('#res li').count() >= 1)
            check('Stimmung: Ergebnis passt auf einen Bildschirm', pg.evaluate("() => { const r = [...document.querySelectorAll('#L, #R, #wheel, #go, #res li:last-child')].filter(e => e.offsetParent).map(e => e.getBoundingClientRect()); return r.every(b => b.top >= -1 && b.bottom <= innerHeight + 1 && b.right <= innerWidth + 1) && document.documentElement.scrollHeight <= innerHeight + 1 }"))
            check('Stimmung: Auswahl ist ausgeblendet, Knopf „Andere Stimmung“', pg.locator('#moods').is_hidden() and 'Andere' in pg.inner_text('#go'))
            pg.keyboard.press('Enter')
            pg.wait_for_function("() => !FW.state().shown", timeout=5000)
            check('Stimmung: OK führt zurück zur Auswahl', pg.locator('#moods').is_visible() and pg.locator('#res li').count() == 0)
            check('Keine Skriptfehler', not errs, errs)
            print('Seite in der App (Nachrichtenweg)')
            ap = b.new_page(viewport={'width': 1200, 'height': 540})
            ap.goto('http://127.0.0.1:%d/' % PORT)
            ap.wait_for_function("() => typeof openGadget === 'function'")
            ap.wait_for_timeout(800)
            ap.evaluate("() => { window.__a = []; window.activate = (i) => window.__a.push(i.title) }")
            ap.evaluate("() => openGadget('Filmwahl', withToken(cfg.api + '/api/x/filmwahl/rad'))")
            ap.wait_for_function("() => document.querySelector('iframe[data-gadget]')")
            ap.wait_for_timeout(1200)
            ifr = [f for f in ap.frames if f != ap.main_frame][0]
            ifr.evaluate("() => parent.postMessage({type: 'ms-activate', item: {kind: 'play', provider_id: 'tg', title: 'Eins'}}, '*')")
            ap.wait_for_timeout(200)
            check('App: Nachricht vom Gadget öffnet einen Titel', ap.evaluate("() => __a") == ['Eins'], ap.evaluate("() => __a"))
            ifr.evaluate("() => parent.postMessage({type: 'ms-activate', item: {kind: 'folder', provider_id: 'tg', title: 'Zwei'}}, '*')")
            ifr.evaluate("() => parent.postMessage({type: 'ms-activate', item: {kind: 'play', title: 'Drei'}}, '*')")
            ifr.evaluate("() => parent.postMessage({type: 'ms-activate', item: {kind: 'play', provider_id: 'tg', local: true, title: 'Vier'}}, '*')")
            ap.evaluate("() => window.postMessage({type: 'ms-activate', item: {kind: 'play', provider_id: 'tg', title: 'Fremd'}}, '*')")
            ap.wait_for_timeout(300)
            check('App: Ordner, fehlende Quelle, lokale Einträge und fremde Absender werden ignoriert', ap.evaluate("() => __a") == ['Eins'], ap.evaluate("() => __a"))
            disp = lambda: ap.evaluate("() => getComputedStyle(document.querySelector('.layer.gadget')).display")
            check('App: Seite ist sichtbar, solange nichts abgespielt wird', disp() != 'none')
            ap.evaluate("() => document.body.classList.add('playing')")
            check('App: Beim Abspielen liegt die Seite nicht über dem Video', disp() == 'none')
            ap.evaluate("() => document.body.classList.remove('playing')")
            check('App: Nach dem Abspielen ist die Seite wieder da', disp() != 'none')
            ap.close()
            b.close()
    finally:
        p.terminate()
    print('\n%d bestanden, %d fehlgeschlagen' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
