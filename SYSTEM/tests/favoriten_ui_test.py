# -*- coding: utf-8 -*-
"""Favoriten & Themen mit der Fernbedienung: OK zeigt die Filminfos (Abspielen, Entfernen, Themen) statt sofort zu starten,
Entfernen markiert den Nachbarn, OK halten → „Abspielen“ startet wirklich; gilt auf der Startseite, im Fenster und beim Thema. Startet der Film aus den Filminfos im Fenster, liegt das Fenster nicht über dem Film.

    python tests/favoriten_ui_test.py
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

ROOT = Path(__file__).resolve().parent.parent
PORT = 8938
API = 'http://127.0.0.1:%d' % PORT
passed = failed = 0


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def main():
    tmp = tempfile.mkdtemp(prefix='ms_fav_')
    env = dict(os.environ, MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp, MINIKODI_ALLOW_PRIVATE='1', MOVIESCOUT_FREE='0',
               MINIKODI_PROVIDERS=str(ROOT / 'tests' / 'fake_providers'))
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
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={'width': 1280, 'height': 720}, user_agent='Mozilla/5.0 (Linux; Android 12) MovieScoutApp/2')
            film = lambda i: {'title': 'Film %d' % i, 'kind': 'play', 'provider_id': 'fake', 'provider': 'Fake', 'url': 'm%d' % i, 'year': '200%d' % i}
            topics = [{'id': 't1', 'name': 'Gemerkt', 'items': [film(i) for i in range(4)]}]
            ctx.add_init_script("if (!localStorage.getItem('mk.f0')) { localStorage.setItem('mk.f0', '1'); localStorage.setItem('mk.topics', %r); }" % json.dumps(topics))
            pg = ctx.new_page()
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(API + '/ui/?api=' + API); pg.wait_for_timeout(500)
            pg.wait_for_function('typeof providers !== "undefined" && providers.length', timeout=20000)
            pg.evaluate("goHome()"); pg.wait_for_selector('main [data-sec=favs] .card', timeout=10000); pg.wait_for_timeout(400)
            pg.evaluate("() => { lastPtr = 'mouse'; window._akt = []; window.activate = (it) => window._akt.push(it.title); }")
            karten = lambda sel='main [data-sec=favs] .card': pg.evaluate("[...document.querySelectorAll(%r)].map((c) => c._fav && c._fav.title)" % sel)
            check('Startseite: 4 Favoriten', karten() == ['Film 0', 'Film 1', 'Film 2', 'Film 3'], karten())

            pg.evaluate("document.querySelectorAll('main [data-sec=favs] .card')[1].focus()")
            pg.keyboard.press('Enter'); pg.wait_for_timeout(500)
            check('OK auf Favorit: Filminfos statt Start', pg.evaluate("!!document.querySelector('.infopanel')") and pg.evaluate("window._akt.length") == 0, pg.evaluate("window._akt"))
            knoepfe = pg.evaluate("[...document.querySelectorAll('.infopanel .actions button')].map((x) => x.textContent)")
            check('Infos bieten Abspielen, Entfernen und Themen', 'Abspielen' in knoepfe and '✕ Aus Favoriten entfernen' in knoepfe and '★ Themen ändern' in knoepfe, knoepfe)
            check('Eigene Bewertung und Notiz sind im Fenster', pg.evaluate("document.querySelector('.infopanel').innerText.includes('Meine Bewertung')"), pg.evaluate("document.querySelector('.infopanel').innerText.slice(0, 300)"))
            pg.get_by_role('button', name='✕ Aus Favoriten entfernen').click(); pg.wait_for_timeout(1500)
            check('Entfernt: 3 Favoriten', karten() == ['Film 0', 'Film 2', 'Film 3'], karten())
            check('Fenster zu, Nachbar „Film 2“ markiert', not pg.evaluate("!!document.querySelector('.infopanel')") and pg.evaluate("document.activeElement._fav && document.activeElement._fav.title") == 'Film 2',
                  pg.evaluate("document.activeElement && (document.activeElement._fav || {}).title"))

            pg.keyboard.down('Enter'); pg.wait_for_timeout(800); pg.keyboard.up('Enter'); pg.wait_for_timeout(900)
            check('OK halten: kurzes Menü', pg.evaluate("!!document.querySelector('.cardmenu')"))
            pg.get_by_role('button', name='Abspielen', exact=True).click(); pg.wait_for_timeout(500)
            check('„Abspielen“ im Menü startet den Film wirklich', pg.evaluate("window._akt") == ['Film 2'], pg.evaluate("window._akt"))

            print('Fenster „Favoriten & Themen“')
            pg.evaluate("deskShelf('favs')"); pg.wait_for_selector('.shelf .card', timeout=5000); pg.wait_for_timeout(300)
            check('Fenster zeigt 3 Titel und den Hinweis', len(karten('.shelf .card')) == 3 and 'Filminfos' in pg.evaluate("document.querySelector('.shelf').innerText"))
            pg.evaluate("document.querySelectorAll('.shelf .card')[0].focus()")
            pg.keyboard.press('Enter'); pg.wait_for_timeout(500)
            check('OK im Fenster: Filminfos', pg.evaluate("!!document.querySelector('.infopanel')") and pg.evaluate("window._akt") == ['Film 2'])
            pg.get_by_role('button', name='✕ Aus Favoriten entfernen').click(); pg.wait_for_timeout(1500)
            check('Im Fenster entfernt und neu gezeichnet', karten('.shelf .card') == ['Film 2', 'Film 3'], karten('.shelf .card'))
            check('Nachbar im Fenster markiert', pg.evaluate("document.activeElement._fav && document.activeElement._fav.title") == 'Film 2',
                  pg.evaluate("document.activeElement && (document.activeElement._fav || {}).title"))
            pg.keyboard.press('Escape'); pg.wait_for_timeout(400)

            print('Thema bearbeiten')
            pg.evaluate("openTopicEditor('t1')"); pg.wait_for_timeout(400)
            n_info = pg.evaluate("[...document.querySelectorAll('.panel button')].filter((x) => x.textContent === 'Info').length")
            check('Jeder Titel hat „Info“', n_info == 2, n_info)
            pg.evaluate("[...document.querySelectorAll('.panel button')].find((x) => x.textContent === 'Info').click()"); pg.wait_for_timeout(500)
            check('„Info“ öffnet die Filminfos', pg.evaluate("!!document.querySelector('.infopanel')"))
            pg.evaluate("deskClosePanels()"); pg.wait_for_timeout(1000)

            print('Abspielen aus den Filminfos im Fenster')
            pg.evaluate("cfg.autoplay = true")
            pg.evaluate("deskShelf('favs')"); pg.wait_for_selector('.shelf .card', timeout=5000); pg.wait_for_timeout(300)
            pg.evaluate("document.querySelectorAll('.shelf .card')[0].focus()")
            pg.keyboard.press('Enter'); pg.wait_for_selector('.infopanel', timeout=5000); pg.wait_for_timeout(300)
            pg.locator('.infopanel button', has_text='Abspielen').first.click()
            pg.wait_for_selector('#player', timeout=15000); pg.wait_for_timeout(500)
            sicht = lambda: pg.evaluate("(() => { const s = document.querySelector('.shelf'); return s ? getComputedStyle(s).visibility : 'weg'; })()")
            check('Film läuft: Favoriten-Fenster ist nicht mehr zu sehen', sicht() == 'hidden', sicht())
            check('Fenster bleibt erhalten (Zurück führt dorthin)', pg.evaluate("!!document.querySelector('.shelf')"))
            pg.evaluate("history.back()"); pg.wait_for_timeout(800)
            check('Film zu: Favoriten-Fenster wieder sichtbar', not pg.evaluate("!!document.querySelector('#player')") and sicht() == 'visible', sicht())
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
