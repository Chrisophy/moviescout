# -*- coding: utf-8 -*-
"""Sicherheit und Dauerbetrieb: Adressen und Texte aus Quellen/Feeds/Dateinamen laufen nie als Code; Fenster melden ihre
Hintergrund-Aufgaben beim Schließen ab (kein Ansammeln bei tagelangem Betrieb).   python tests/safety_ui_test.py"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent
API = 8995
ok = bad = 0

COUNT = """(() => {
  window.__ls = {};
  for (const T of [window, document]) {
    const add = T.addEventListener.bind(T), rem = T.removeEventListener.bind(T), tag = T === window ? 'w:' : 'd:';
    T.addEventListener = (t, f, o) => { const k = tag + t; window.__ls[k] = (window.__ls[k] || 0) + 1; return add(t, f, o); };
    T.removeEventListener = (t, f, o) => { const k = tag + t; window.__ls[k] = (window.__ls[k] || 0) - 1; return rem(t, f, o); };
  }
  window.MovieScoutApp = { permRequest: () => true, permState: () => '{}' };
})();"""


def check(n, c, x=''):
    global ok, bad
    if c: ok += 1; print('  ok   ', n)
    else: bad += 1; print('  FEHLER', n, x)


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
            pg = b.new_context(viewport={'width': 1280, 'height': 720}).new_page()
            pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.on('dialog', lambda d: (errs.append('Dialog: ' + d.message), d.dismiss()))
            pg.goto('http://127.0.0.1:%d/ui/' % API); pg.wait_for_selector('header.top'); pg.wait_for_timeout(800)

            print('Adressen aus Quellen und Feeds')
            r = pg.evaluate("['javascript:alert(1)', ' JavaScript:alert(1)', 'data:text/html,<b>x</b>', 'https://a.de/x', '//b.de/y', 'http://c.de'].map(webUrl)")
            check('javascript:/data: werden nie geöffnet, Webadressen schon', r == ['', '', '', 'https://a.de/x', 'https://b.de/y', 'http://c.de'], r)
            check('Bild-Adressen können nicht aus CSS ausbrechen', pg.evaluate("cssUrl('x\") ; background:red; (\"')").count('"') == 2)
            check('Kodi-Text: HTML wird angezeigt, nicht ausgeführt', pg.evaluate("kodiHtml('<img src=x onerror=alert(1)>[B]fett[/B]')") == '&lt;img src=x onerror=alert(1)&gt;<b>fett</b>')
            check('Kodi-Farbe: nur echte Farben', 'expression' not in pg.evaluate("kodiHtml('[COLOR red;background:url(javascript:x)]a[/COLOR]')"))

            print('Handy-Seite: Dateinamen')
            ph = b.new_context(viewport={'width': 400, 'height': 800}).new_page()
            ph.on('pageerror', lambda e: errs.append('remote ' + str(e)))
            mode = {'ok': False}
            ph.on('dialog', lambda d: d.accept() if mode['ok'] else (errs.append('Dialog: ' + d.message), d.dismiss()))
            bad_name = "<img src=x onerror=\"window.__xss=1\">'); window.__xss=2; ('.mp4"
            ph.route('**/list_uploads', lambda r: r.fulfill(status=200, content_type='application/json', body=json.dumps([{'name': bad_name}])))
            ph.goto('http://127.0.0.1:%d/remote' % API); ph.wait_for_timeout(600)
            ph.evaluate("loadUploadsList()"); ph.wait_for_timeout(500)
            check('Dateiname als Text, kein Code', ph.evaluate("window.__xss") is None and bad_name in ph.locator('#uploadsList').inner_text(), ph.locator('#uploadsList').inner_html()[:300])
            sent = []
            ph.route('**/delete_upload*', lambda r: (sent.append(r.request.url), r.fulfill(status=200, body='{}')))
            mode['ok'] = True
            ph.locator('#uploadsList [data-act=del]').dispatch_event('click'); ph.wait_for_timeout(400)
            check('Knöpfe nutzen den echten Dateinamen', sent and 'window.__xss' in __import__('urllib.parse').parse.unquote(sent[-1]), sent)

            print('Dauerbetrieb: Hintergrund-Aufgaben')
            ctx = b.new_context(viewport={'width': 1280, 'height': 720}, user_agent='Mozilla/5.0 (Linux; Android 12) MovieScoutApp/1')
            ctx.add_init_script(COUNT)
            ap = ctx.new_page()
            ap.on('pageerror', lambda e: errs.append('app ' + str(e)))
            ap.goto('http://127.0.0.1:%d/ui/' % API); ap.wait_for_selector('header.top'); ap.wait_for_timeout(1200)
            base = ap.evaluate("({...window.__ls})")
            for _ in range(5):
                ap.evaluate("openLauncherSetup()"); ap.wait_for_selector('.panel.setup'); ap.wait_for_timeout(150)
                ap.evaluate("history.back()"); ap.wait_for_timeout(250)
            after = ap.evaluate("({...window.__ls})")
            check('Einrichtung fünfmal geöffnet: keine übrig gebliebenen Lauscher', after.get('w:focus', 0) == base.get('w:focus', 0)
                  and after.get('d:visibilitychange', 0) == base.get('d:visibilitychange', 0), (base, after))
            check('Keine Skriptfehler', not errs, errs[:3])
            b.close()
    finally:
        srv.terminate()
    print('\n%d ok, %d Fehler' % (ok, bad))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
