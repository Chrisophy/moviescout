# -*- coding: utf-8 -*-
"""Oberflächen-Test (Playwright): Zurück-Taste in Gadgets (ms-back-ready / ms-back / ms-back-ack / ms-close).

    python tests/gadget_back_ui_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
UP, API = 8865, 8866
BASE = 'http://127.0.0.1:%d/ui/' % API
passed = failed = 0

PAGE = {
    'plain': '<html><body>ohne Meldung</body></html>',
    'menu': """<html><body><script>window.n=0;window.msBack=function(){window.n++;return window.n<2};
(function(){var s=function(t){parent.postMessage({type:t},'*')};addEventListener('message',function(e){var d=e.data;if(d&&d.type==='ms-back'){s('ms-back-ack');var r=window.msBack();if(!r)s('ms-close')}});s('ms-back-ready')})();</script></body></html>""",
    'stumm': '<html><body><script>parent.postMessage({type:"ms-back-ready"},"*")</script></body></html>',
}


def check(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def wait_port(port, tries=100):
    for _ in range(tries):
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.3).close(); return True
        except OSError:
            time.sleep(0.25)
    return False


def run(pg):
    def serve(html):
        return lambda route, request: route.fulfill(status=200, content_type='text/html', body=html)
    for k, html in PAGE.items():
        pg.route('**/fake-%s.html*' % k, serve(html))
    pg.goto(BASE); pg.wait_for_selector('.tile'); pg.wait_for_timeout(300)

    def open_g(k):
        pg.evaluate("k => openGadget('Test', '%sfake-' + k + '.html')" % BASE, k)
        pg.wait_for_selector('iframe[data-gadget]', timeout=5000); pg.wait_for_timeout(400)

    def gone(t=1500):
        try:
            pg.wait_for_selector('iframe[data-gadget]', state='detached', timeout=t); return True
        except Exception:
            return False

    def frame():
        return [f for f in pg.frames if 'fake-' in f.url][0]

    print('Gadget ohne Meldung: Zurück schließt wie bisher')
    open_g('plain'); pg.evaluate("history.back()")
    check('Zurück schließt das Gadget', gone())

    print('Gadget mit Zurück-Behandlung')
    open_g('menu')
    check('Rahmen hat sich gemeldet', pg.evaluate("layers[layers.length-1].handlesBack === true"))
    pg.evaluate("history.back()"); pg.wait_for_timeout(500)
    check('Erstes Zurück: Gadget bleibt offen', pg.locator('iframe[data-gadget]').count() == 1)
    check('Spiel hat Zurück bekommen (1x)', frame().evaluate("window.n") == 1)
    check('Verlaufsschritt wurde neu angelegt (Layer noch da)', pg.evaluate("layers.length") == 1)
    pg.evaluate("history.back()")
    check('Zweites Zurück (Spiel meldet „nicht behandelt“): Gadget schließt', gone())
    check('Danach keine Ebene mehr offen', pg.evaluate("layers.length") == 0)

    print('Gadget meldet sich, antwortet aber nicht')
    open_g('stumm'); pg.evaluate("history.back()")
    check('Ohne Antwort schließt Zurück nach spätestens 0,5 s', gone(2500))

    print('Schließen-Knopf')
    open_g('menu')
    pg.evaluate("closeTopLayer()")
    check('Schließen-Knopf schließt sofort, auch wenn das Spiel Zurück behandelt', gone())


def main():
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, MINIKODI_ALLOW_PRIVATE='1', MINIKODI_PROVIDERS=str(ROOT / 'tests' / 'fake_providers'),
               MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp, FAKE_UP='http://127.0.0.1:%d' % UP, PYTHONUNBUFFERED='1')
    env.pop('MINIKODI_TOKEN', None); env.pop('MOVIESCOUT_TOKEN', None)
    up = subprocess.Popen([sys.executable, str(ROOT / 'tests' / 'fake_upstream.py'), str(UP)])
    srv = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--port', str(API)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    global failed
    try:
        assert wait_port(UP) and wait_port(API), 'Server startet nicht'
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_context(viewport={'width': 1280, 'height': 900}).new_page()
            errs = []
            pg.on('pageerror', lambda e: errs.append(str(e)))
            try:
                run(pg)
                check('Keine Skriptfehler', not errs, errs[:2])
            except Exception:      # noqa: BLE001
                import traceback
                traceback.print_exc(); failed += 1
            b.close()
    finally:
        srv.terminate(); up.terminate()
    print('\n%d bestanden, %d fehlgeschlagen' % (passed, failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
