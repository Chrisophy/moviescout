# -*- coding: utf-8 -*-
"""Scraper-Baukasten aus dem Menü: öffnet in MovieScout (kein Browser), Datei speichern und fertigen Scraper übernehmen
über den Rahmen. Sicherung & Papierkorb liegen unter System & Update.   python tests/baukasten_ui_test.py"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import os, socket, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent
API = 8976
ok = fail = 0


def check(n, c, x=''):
    global ok, fail
    if c: ok += 1; print('  ok   ', n)
    else: fail += 1; print('  FEHLER', n, x)


def main():
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, MOVIESCOUT_DATA=tmp, MINIKODI_DATA=tmp, MINIKODI_PROVIDERS=str(ROOT / 'tests' / 'fake_providers'), MINIKODI_ALLOW_PRIVATE='1', MOVIESCOUT_FREE='0')
    for k in ('MINIKODI_TOKEN', 'MOVIESCOUT_TOKEN'): env.pop(k, None)
    srv = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--port', str(API)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', API), timeout=.3).close(); break
        except OSError: time.sleep(.25)
    errs, popups = [], []
    code = (ROOT / 'tests' / 'fake_providers' / 'fake.py').read_text(encoding='utf-8').replace("SITE_ID = 'fake'", "SITE_ID = 'testbau'")
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(); ctx = b.new_context(viewport={'width': 1920, 'height': 1080}, accept_downloads=True); pg = ctx.new_page()
            pg.on('pageerror', lambda e: errs.append(str(e)))
            ctx.on('page', lambda np: popups.append(np.url))
            pg.goto('http://127.0.0.1:%d/ui/' % API); pg.wait_for_selector('header.top'); pg.wait_for_timeout(900)

            print('Menü')
            pg.click('#btnSettings'); pg.get_by_role('tab', name='System & Update', exact=True).click()
            check('System & Update: Knöpfe Sicherung und Papierkorb', pg.get_by_role('button', name='💾 Sicherung').count() == 1 and pg.get_by_role('button', name='🗑 Papierkorb').count() == 1)
            pg.get_by_role('tab', name='Quellen & Listen', exact=True).click()
            check('Quellen & Listen: Knopf heißt Quellen & Gadgets', pg.get_by_role('button', name='Quellen & Gadgets').count() == 1)
            pg.get_by_role('button', name='Quellen & Gadgets').click(); pg.wait_for_selector('[role=tab]')
            tabs = pg.locator('[role=tab]').all_inner_texts()
            check('Quellen & Gadgets ohne Sicherung/Papierkorb', 'Sicherung' not in tabs and 'Papierkorb' not in tabs and 'Quellen' in tabs, tabs)

            print('Sicherung: Kodi-Addons')
            pg.goto('http://127.0.0.1:%d/ui/' % API); pg.wait_for_selector('header.top'); pg.wait_for_timeout(600)
            pg.click('#btnSettings'); pg.get_by_role('tab', name='System & Update', exact=True).click(); pg.get_by_role('button', name='💾 Sicherung').click()
            pg.wait_for_selector('text=Kodi-Addons samt ihren Einstellungen beilegen')
            sw = pg.get_by_role('switch', name='Kodi-Addons samt ihren Einstellungen beilegen')
            check('Schalter direkt unter „mitgelieferte Scraper“, standardmäßig an', sw.count() == 1 and sw.get_attribute('aria-checked') == 'true'
                  and pg.evaluate("(() => { const s = [...document.querySelectorAll('[role=switch]')].map(x => x.getAttribute('aria-label') || x.innerText); return s.findIndex(t => /Kodi-Addons/.test(t)) === s.findIndex(t => /mitgelieferten Scraper-Dateien/.test(t)) + 1; })()"))
            sent = []
            pg.on('request', lambda r: sent.append(r.post_data) if r.url.endswith('/api/admin/export') else None)
            with pg.expect_download(timeout=15000):
                pg.get_by_role('button', name='Sicherung speichern').click()
            check('Sicherung fragt die Addons mit an', sent and '"addons":true' in sent[-1], sent[-1:] )

            print('Baukasten aus dem Menü')
            pg.goto('http://127.0.0.1:%d/ui/' % API); pg.wait_for_selector('header.top'); pg.wait_for_timeout(600)
            pg.click('#btnSettings'); pg.get_by_role('tab', name='System & Update', exact=True).click()
            pg.get_by_role('button', name='Scraper-Baukasten öffnen').click()
            pg.wait_for_selector('iframe[data-gadget]', timeout=8000)
            src = pg.locator('iframe[data-gadget]').get_attribute('src') or ''
            check('öffnet im Rahmen von MovieScout', '/api/x/baukasten' in src, src)
            pg.wait_for_timeout(1200)
            check('kein Browserfenster', not popups, popups)
            fr = next((f for f in pg.frames if '/api/x/baukasten' in f.url), None)
            check('Baukasten erkennt den Rahmen', fr is not None and fr.evaluate("typeof IN_MS !== 'undefined' && IN_MS"))

            print('Datei speichern')
            with pg.expect_download(timeout=5000) as dl:
                fr.evaluate("saveText('meinscraper.py', 'print(1)', 'text/x-python')")
            d = dl.value
            check('Download mit Dateiname', d.suggested_filename == 'meinscraper.py', d.suggested_filename)
            check('Inhalt stimmt', Path(d.path()).read_text() == 'print(1)')

            print('Scraper übernehmen')
            fr.evaluate("(c) => parent.postMessage({type: 'ms-install-scraper', file: '../boese.py', code: c}, '*')", code)
            pg.wait_for_timeout(400)
            check('ungültiger Dateiname: keine Rückfrage', pg.get_by_role('button', name='Übernehmen').count() == 0)
            pg.evaluate("(c) => window.postMessage({type: 'ms-install-scraper', file: 'fremd.py', code: c}, '*')", code)
            pg.wait_for_timeout(400)
            check('Nachricht nicht vom Rahmen: ignoriert', pg.get_by_role('button', name='Übernehmen').count() == 0)
            fr.evaluate("(c) => parent.postMessage({type: 'ms-install-scraper', file: 'testbau.py', code: c}, '*')", code)
            pg.get_by_role('button', name='Übernehmen').click()
            pg.wait_for_selector('text=Übernommen: testbau.py', timeout=8000)
            check('gespeichert als Quelle', any(Path(tmp).rglob('testbau.py')), [str(x) for x in Path(tmp).rglob('*.py')][:10])
            got = fr.evaluate("new Promise((r) => { window.addEventListener('message', (e) => { if (e.data && e.data.type === 'ms-install-done') r(e.data.file); }); setTimeout(() => r(''), 1500); })")
            check('Baukasten bekommt Rückmeldung (oder hat sie schon)', got in ('testbau.py', ''), got)
            check('Keine Skriptfehler', not errs, errs[:3])
            b.close()
    finally:
        srv.terminate()
    print('\n%d ok, %d Fehler' % (ok, fail))
    sys.exit(1 if fail else 0)


if __name__ == '__main__':
    main()
