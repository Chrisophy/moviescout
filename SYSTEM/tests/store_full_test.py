# -*- coding: utf-8 -*-
"""Favoriten gehen nicht verloren: Speicher der Oberfläche voll, geleert oder zweites Gerät an derselben Engine.
Zweitablage in der Engine (/api/uistate), Aufräumen von Ersetzbarem, deutliche Meldung.   python tests/store_full_test.py"""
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
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
API = 8994
BASE = 'http://127.0.0.1:%d/ui/' % API
ok = bad = 0


def check(n, c, x=''):
    global ok, bad
    if c: ok += 1; print('  ok   ', n)
    else: bad += 1; print('  FEHLER', n, x)


def engine_state():
    with urllib.request.urlopen('http://127.0.0.1:%d/api/uistate' % API, timeout=5) as r:
        return json.loads(r.read())


def titles_in_engine():
    st = engine_state()
    return sorted(i['title'] for t in (st.get('ui') or {}).get('topics') or [] for i in t.get('items') or [])


ADD = "(t) => { const tp = topicsGet().find(x => x.name === 'Test') || topicCreate('Test'); favAdd(tp.id, {provider_id: 'fake', url: 'x://' + t, title: t}); }"
FAVS = "() => topicsGet().flatMap(t => t.items.map(i => i.title)).sort()"


def boot(pg):
    pg.goto(BASE); pg.wait_for_selector('header.top'); pg.wait_for_function("typeof uiSynced !== 'undefined' && uiSynced", timeout=10000)
    pg.wait_for_timeout(300)


def main():
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, MOVIESCOUT_DATA=tmp, MINIKODI_DATA=tmp, MINIKODI_PROVIDERS=str(ROOT / 'tests' / 'fake_providers'), MINIKODI_ALLOW_PRIVATE='1')
    for k in ('MINIKODI_TOKEN', 'MOVIESCOUT_TOKEN'): env.pop(k, None)
    srv = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--port', str(API)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', API), timeout=.3).close(); break
        except OSError: time.sleep(.25)
    errs = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            a = b.new_context(); pg = a.new_page(); pg.on('pageerror', lambda e: errs.append(str(e)))
            print('Zweitablage in der Engine')
            boot(pg)
            pg.evaluate(ADD, 'Film A'); pg.wait_for_timeout(3500)
            check('neuer Favorit liegt kurz danach auch in der Engine', titles_in_engine() == ['Film A'], titles_in_engine())
            check('Zwischenstand nicht doppelt geschickt', pg.evaluate("uiMirrorLast.length > 0"))

            print('Speicher der Oberfläche geleert')
            pg.evaluate("localStorage.clear()"); boot(pg)
            check('Favoriten aus der Engine zurückgeholt', pg.evaluate(FAVS) == ['Film A'], pg.evaluate(FAVS))

            print('Speicher voll: erst Ersetzbares räumen')
            pg.evaluate("""() => { localStorage.setItem('mk.provcache', 'x'.repeat(1500000));
                let n = 0; for (const sz of [200000, 20000, 2000, 200, 20, 1]) { try { for (;;) { localStorage.setItem('junk' + n, 'y'.repeat(sz)); n++; } } catch {} } return n; }""")
            pg.evaluate(ADD, 'Film B'); pg.wait_for_timeout(300)
            check('Platz geschaffen, Favorit normal gespeichert', JSON_ok(pg, 'Film B') and pg.evaluate("localStorage.getItem('mk.provcache')") is None
                  and pg.evaluate("storeMem.size") == 0, pg.evaluate("[storeMem.size, (localStorage.getItem('mk.provcache')||'').length, (localStorage.getItem('mk.topics')||'').slice(0,200)]"))
            check('keine Warnung nötig', pg.locator('.toast', has_text='Speicher der Oberfläche ist voll').count() == 0)

            print('Speicher voll: nichts mehr frei')
            pg.evaluate("""() => { let n = 0; for (const sz of [200000, 20000, 2000, 200, 20, 1]) { try { for (;;) { localStorage.setItem('junkb' + n, 'y'.repeat(sz)); n++; } } catch {} } return n; }""")
            pg.evaluate(ADD, 'Film C'); pg.wait_for_timeout(300)
            check('Favorit trotzdem sichtbar (Arbeitsspeicher)', 'Film C' in pg.evaluate(FAVS))
            check('deutliche Meldung statt stillem Verlust', pg.locator('text=Speicher der Oberfläche ist voll').count() >= 1, pg.evaluate("[storeMem.size, storeFullAt, document.body.innerText.slice(-300)]"))
            pg.wait_for_timeout(3500)
            check('Favorit in der Engine gesichert', titles_in_engine() == ['Film A', 'Film B', 'Film C'], titles_in_engine())
            boot(pg)
            check('nach Neustart wieder da (aus der Engine)', pg.evaluate(FAVS) == ['Film A', 'Film B', 'Film C'], pg.evaluate(FAVS))
            pg.evaluate("Object.keys(localStorage).filter(k => k.startsWith('junk')).forEach(k => localStorage.removeItem(k))")

            print('Zweites Gerät an derselben Engine')
            c2 = b.new_context(); pg2 = c2.new_page(); pg2.on('pageerror', lambda e: errs.append(str(e)))
            pg2.add_init_script("""if (!sessionStorage.getItem('done')) { sessionStorage.setItem('done', '1');
                localStorage.setItem('mk.topics', JSON.stringify([{id: 'eigen', name: 'Eigene', items: [{provider_id: 'fake', url: 'x://D', title: 'Film D'}]}])); }""")
            boot(pg2)
            check('eigene Favoriten bleiben, Engine-Favoriten kommen dazu', pg2.evaluate(FAVS) == ['Film A', 'Film B', 'Film C', 'Film D'], pg2.evaluate(FAVS))
            pg2.wait_for_timeout(3500)
            check('zusammengeführter Stand in der Engine', titles_in_engine() == ['Film A', 'Film B', 'Film C', 'Film D'], titles_in_engine())
            boot(pg)
            check('erstes Gerät bekommt Film D dazu, verliert nichts', pg.evaluate(FAVS) == ['Film A', 'Film B', 'Film C', 'Film D'], pg.evaluate(FAVS))

            print('Geteiltes fremdes Gerät')
            before = engine_state()['ts']
            pg.evaluate("store.set('share_remote', {name: 'Nachbar', base: 'http://127.0.0.1:%d'})" % API)
            pg.evaluate(ADD, 'Film E'); pg.wait_for_timeout(3500)
            check('nichts an fremde Engine geschickt', engine_state()['ts'] == before)
            pg.evaluate("store.set('share_remote', null)")
            check('Keine Skriptfehler', not errs, errs[:3])
            b.close()
    finally:
        srv.terminate()
    st = Path(tmp) / 'user' / 'uistate.json'
    check('sicher geschrieben (vorheriger Stand bleibt als Reserve)', st.is_file() and st.with_suffix('.prev.json').is_file())
    print('\n%d ok, %d Fehler' % (ok, bad))
    sys.exit(1 if bad else 0)


def JSON_ok(pg, title):
    try:
        return any(i['title'] == title for t in json.loads(pg.evaluate("localStorage.getItem('mk.topics')")) for i in t['items'])
    except Exception:
        return False


if __name__ == '__main__':
    main()
