# -*- coding: utf-8 -*-
"""Eigene Sammlungen mit der Fernbedienung bearbeiten und löschen: OK halten auf der Kachel (Startseite und Fenster
„Favoriten & Themen“), Knöpfe in der geöffneten Sammlung, leere Sammlung öffnet die Bearbeitung, Desktop-Symbol-Menü, Startmenü-Eintrag „Sammlungen verwalten“ und Einstellungen.

    python tests/sammlungen_ui_test.py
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
PORT = 8951
API = 'http://127.0.0.1:%d' % PORT
passed = failed = 0


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def main():
    tmp = tempfile.mkdtemp(prefix='ms_bund_')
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
            ordner = {'kind': 'provider', 'item': {'title': 'Serien', 'url': 'cat:serien', 'next_func': 'get_seasons', 'is_playable': False, 'provider_id': 'fake', 'provider': 'Fake'}}
            bundles = [{'id': 'bk', 'name': 'Krimi', 'folders': [ordner]}, {'id': 'bl', 'name': 'Leer', 'folders': []}]
            ctx.add_init_script("if (!localStorage.getItem('mk.b0')) { localStorage.setItem('mk.b0', '1'); localStorage.setItem('mk.bundles', %r); }" % json.dumps(bundles))
            pg = ctx.new_page()
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(API + '/ui/?api=' + API); pg.wait_for_timeout(500)
            pg.wait_for_function('typeof providers !== "undefined" && providers.length', timeout=20000)
            pg.evaluate("goHome()"); pg.wait_for_selector('main .btile', timeout=10000); pg.wait_for_timeout(400)
            namen = lambda: pg.evaluate("bundlesGet().map((x) => x.name)")
            kacheln = lambda sel='main .btile': pg.evaluate("[...document.querySelectorAll(%r)].map((c) => c.querySelector('.n').textContent)" % sel)
            fokus = lambda: pg.evaluate("(() => { const a = document.activeElement; return a ? (a.dataset.bid || a.dataset.keep || a.textContent.trim().slice(0, 40)) : ''; })()")
            check('Startseite: 2 Sammlungs-Kacheln', kacheln() == ['📚 Krimi', '📚 Leer'], kacheln())

            print('OK halten auf der Kachel')
            pg.evaluate("document.querySelector('main .btile[data-bid=bk]').focus()")
            pg.keyboard.down('Enter'); pg.wait_for_timeout(800); pg.keyboard.up('Enter'); pg.wait_for_timeout(700)
            menu = pg.evaluate("[...document.querySelectorAll('.cardmenu button')].map((x) => x.textContent)")
            check('Kurzes Menü: Öffnen, Bearbeiten, Umbenennen, Löschen', menu[:4] == ['Öffnen', '✎ Ordner bearbeiten', 'Umbenennen', 'Löschen'], menu)
            pg.get_by_role('button', name='Umbenennen', exact=True).click(); pg.wait_for_timeout(500)
            check('Umbenennen: alter Name steht schon im Feld', pg.evaluate("document.activeElement.value") == 'Krimi', pg.evaluate("document.activeElement.value"))
            pg.keyboard.press('Control+A'); pg.keyboard.type('Thriller'); pg.keyboard.press('Enter'); pg.wait_for_timeout(700)
            check('Umbenannt', namen() == ['Thriller', 'Leer'] and kacheln() == ['📚 Thriller', '📚 Leer'], (namen(), kacheln()))
            check('Markierung bleibt auf der Kachel', fokus() == 'bk', fokus())

            print('Geöffnete Sammlung')
            pg.keyboard.press('Enter'); pg.wait_for_function("nav[nav.length - 1].bundle === 'bk' && document.querySelector('main .chip')", timeout=15000); pg.wait_for_timeout(600)
            chips = pg.evaluate("[...document.querySelectorAll('main .chip')].map((x) => x.textContent)")
            check('Knöpfe Bearbeiten/Umbenennen/Löschen in der Sammlung', all(x in chips for x in ('✎ Sammlung bearbeiten', 'Umbenennen', 'Löschen')), chips)
            pg.get_by_role('button', name='✎ Sammlung bearbeiten').click(); pg.wait_for_timeout(600)
            check('Bearbeitung öffnet bei dieser Sammlung', pg.evaluate("!!document.querySelector('.panel [data-keep=ebk]')") and fokus() == 'ebk', fokus())
            pg.get_by_role('button', name='Fertig').click(); pg.wait_for_timeout(500)
            pg.locator('main .chip', has_text='Löschen').click(); pg.wait_for_timeout(500)
            check('Löschen fragt nach (Nein vorgewählt)', pg.evaluate("document.activeElement.textContent") == 'Nein')
            pg.locator('.panel .actions button', has_text='Löschen').click(); pg.wait_for_timeout(1200)
            check('Gelöscht, zurück auf der Startseite', namen() == ['Leer'] and kacheln() == ['📚 Leer'], (namen(), kacheln()))

            print('Leere Sammlung')
            pg.evaluate("document.querySelector('main .btile[data-bid=bl]').focus()")
            pg.keyboard.press('Enter'); pg.wait_for_timeout(700)
            check('Leere Sammlung öffnet gleich die Bearbeitung', pg.evaluate("!!document.querySelector('.panel [data-keep=ebl]')") and fokus() == 'ebl', fokus())
            pg.get_by_role('button', name='Fertig').click(); pg.wait_for_timeout(500)

            print('Fenster „Favoriten & Themen“')
            pg.evaluate("bundleCreate('Doku')"); pg.wait_for_timeout(200)
            pg.evaluate("deskShelf('favs')"); pg.wait_for_selector('.shelf .btile', timeout=5000); pg.wait_for_timeout(300)
            check('Fenster zeigt die Sammlungen', kacheln('.shelf .btile') == ['📚 Leer', '📚 Doku'], kacheln('.shelf .btile'))
            check('Fenster hat „Themen verwalten“ und „Sammlungen verwalten“', pg.evaluate("['Themen verwalten', 'Sammlungen verwalten'].every((t) => [...document.querySelectorAll('.shelf .chip')].some((c) => c.textContent === t))"))
            pg.evaluate("document.querySelectorAll('.shelf .btile')[0].focus()")
            pg.keyboard.down('Enter'); pg.wait_for_timeout(800); pg.keyboard.up('Enter'); pg.wait_for_timeout(700)
            check('OK halten im Fenster: Menü', pg.evaluate("!!document.querySelector('.cardmenu')"))
            pg.locator('.cardmenu button', has_text='Löschen').click(); pg.wait_for_timeout(500)
            pg.locator('.panel .actions button', has_text='Löschen').click(); pg.wait_for_timeout(900)
            check('Im Fenster gelöscht', kacheln('.shelf .btile') == ['📚 Doku'] and namen() == ['Doku'], (kacheln('.shelf .btile'), namen()))
            check('Markierung bleibt im Fenster', pg.evaluate("!!document.activeElement && !!document.activeElement.closest('.shelf')"), fokus())
            pg.keyboard.press('Escape'); pg.wait_for_timeout(400)
            if pg.evaluate("!!document.querySelector('.shelf')"):
                pg.evaluate("history.back()"); pg.wait_for_timeout(400)

            print('Desktop-Symbol / Startmenü')
            did = pg.evaluate("bundlesGet()[0].id")
            pg.evaluate("deskItemMenu({ id: 'd1', k: 'bundle', ref: %r, label: 'Doku', c: 0, r: 0, p: 0 })" % did); pg.wait_for_timeout(500)
            rows = pg.evaluate("[...layers[layers.length - 1].el.querySelectorAll('.panel button')].map((x) => x.textContent)")
            check('Desktop-Symbol hat „Sammlung bearbeiten“', '✎ Sammlung bearbeiten' in rows, rows)
            pg.locator('#layers .panel button', has_text='✎ Sammlung bearbeiten').click(); pg.wait_for_timeout(700)
            check('… und öffnet die Bearbeitung', pg.evaluate("!!document.querySelector('.panel [data-keep=e%s]')" % did))
            pg.evaluate("deskClosePanels()"); pg.wait_for_timeout(900)
            check('Startmenü bietet „Sammlungen verwalten“', pg.evaluate("deskCatalog().some((x) => x.k === 'act' && x.ref === 'bundles' && x.label === 'Sammlungen verwalten')"))
            pg.evaluate("deskOpen({ k: 'act', ref: 'bundles', label: 'Sammlungen verwalten' })"); pg.wait_for_timeout(600)
            check('… öffnet die Verwaltung', pg.evaluate("!!document.querySelector('.panel [data-keep=e%s]')" % did))
            pg.evaluate("deskClosePanels()"); pg.wait_for_timeout(900)
            pg.evaluate("openSettings()"); pg.wait_for_selector('.panel button:has-text(\"📚 Sammlungen\")', timeout=10000)
            pg.locator('.panel button', has_text='📚 Sammlungen').first.click(); pg.wait_for_timeout(700)
            check('Einstellungen → „📚 Sammlungen“ öffnet die Verwaltung', pg.evaluate("!!document.querySelector('.panel [data-keep=e%s]')" % did))
            check('Keine Skriptfehler', not errs, errs)
            b.close()
    finally:
        p.terminate()
    print('\n%d ok, %d Fehler' % (passed, failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
