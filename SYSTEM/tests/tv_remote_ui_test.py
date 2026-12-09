# -*- coding: utf-8 -*-
"""Fernbedienung für ein anderes Gerät direkt in MovieScout (ohne Browser): Handy-MovieScout öffnet die Fernbedienung des
Fernsehers im Rahmen, koppelt per Code und steuert ihn.   python tests/tv_remote_ui_test.py"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import os, socket, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent
TV, PH = 8991, 8992
ok = bad = 0


def check(n, c, x=''):
    global ok, bad
    if c: ok += 1; print('  ok   ', n)
    else: bad += 1; print('  FEHLER', n, x)


def start(port):
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, MOVIESCOUT_DATA=tmp, MINIKODI_DATA=tmp, MINIKODI_PROVIDERS=str(ROOT / 'tests' / 'fake_providers'), NO_PROXY='*', MINIKODI_ALLOW_PRIVATE='1')
    for k in ('MINIKODI_TOKEN', 'MOVIESCOUT_TOKEN'): env.pop(k, None)
    s = subprocess.Popen([sys.executable, str(ROOT / 'main.py'), '--port', str(port)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', port), timeout=.3).close(); break
        except OSError: time.sleep(.25)
    return s


def main():
    s1, s2 = start(TV), start(PH)
    errs = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            tv = b.new_context(viewport={'width': 1280, 'height': 720}).new_page()
            tv.on('pageerror', lambda e: errs.append('TV ' + str(e)))
            tv.goto('http://127.0.0.1:%d/ui/' % TV); tv.wait_for_selector('header.top'); tv.wait_for_timeout(1000)
            tv.evaluate("openRemote()"); tv.wait_for_function("remoteCode && remoteCode.length === 6", timeout=8000)
            code = tv.evaluate("remoteCode")

            ph = b.new_context(**p.devices['Pixel 7']).new_page()
            ph.on('pageerror', lambda e: errs.append('Handy ' + str(e)))
            ph.goto('http://127.0.0.1:%d/ui/' % PH); ph.wait_for_selector('header.top'); ph.wait_for_timeout(1000)
            ph.evaluate("openRemote()"); ph.wait_for_selector('.tvremote')
            check('Fernbedienung: Knopf „Anderes Gerät fernsteuern“ (Fenster bleibt kurz)', ph.locator('.tvremote input').count() == 0)
            ph.get_by_role('button', name='🎮 Anderes Gerät fernsteuern …').click(); ph.wait_for_selector('.panel input[aria-label="Code vom Fernseher"]')
            check('eigenes Fenster mit Adresse und Code', ph.get_by_role('button', name='🎮 Fernbedienung öffnen').count() == 1)
            ph.get_by_role('button', name='🎮 Fernbedienung öffnen').click(); ph.wait_for_timeout(300)
            check('ohne Code: Hinweis statt Fehlversuch', ph.locator('iframe[data-gadget]').count() == 0)
            ph.get_by_label('Adresse des Fernsehers').fill('127.0.0.1:%d' % TV)
            ph.get_by_label('Code vom Fernseher').fill(code)
            ph.get_by_role('button', name='🎮 Fernbedienung öffnen').click()
            ph.wait_for_selector('iframe[data-gadget]', timeout=8000)
            src = ph.locator('iframe[data-gadget]').get_attribute('src') or ''
            check('öffnet die Fernbedienung des Fernsehers in MovieScout', src == 'http://127.0.0.1:%d/remote?code=%s' % (TV, code), src)
            check('eigener Rahmen-Schlüssel wird nicht an fremde Geräte geschickt', 'fk=' not in src)
            fr = None
            for _ in range(40):
                fr = next((f for f in ph.frames if '/remote' in f.url), None)
                if fr and 'verbunden' in (fr.evaluate("(document.getElementById('ipInfo')||{}).innerText||''") or '').lower(): break
                ph.wait_for_timeout(250)
            check('Rahmen verbunden', fr is not None and fr.evaluate("document.getElementById('ipInfo').innerText").startswith('✓'))
            tv.wait_for_timeout(400)
            check('Fernseher: Handy erkannt', tv.evaluate("remotePeer") is True)
            tv.evaluate("layers.length && history.back()"); tv.wait_for_timeout(300)
            fr.get_by_role('button', name='⚙️', exact=True).first.click(); tv.wait_for_timeout(900)
            check('Taste im Rahmen steuert den Fernseher', tv.evaluate("layers.length") >= 1)
            print('Handy-Knöpfe im Desktop-Stil')
            tv.evaluate("layers.length && history.back()"); tv.wait_for_timeout(300)
            tv.evaluate("""async () => { SK.active = 'look-desk-win'; skinsSave(); applySkin(activeSkin()); await renderView(); }"""); tv.wait_for_timeout(600)
            fr.get_by_role('button', name='Favoriten').first.click(); tv.wait_for_selector('.panel.shelf h2', timeout=5000)
            check('Favoriten öffnen sich als Fenster', tv.locator('.panel.shelf h2').inner_text() == 'Favoriten & Themen')
            tv.evaluate("history.back()"); tv.wait_for_timeout(300)
            fr.get_by_role('button', name='Verlauf').first.click(); tv.wait_for_selector('.panel.shelf h2', timeout=5000)
            check('Verlauf öffnet sich als Fenster', tv.locator('.panel.shelf h2').inner_text() == 'Zuletzt gesehen')
            tv.evaluate("history.back()"); tv.wait_for_timeout(300)
            fr.get_by_role('button', name='Suche').first.click(); tv.wait_for_timeout(700)
            check('Suche öffnet das Suchfeld', tv.evaluate("!!document.activeElement && document.activeElement.type === 'search' && !!document.activeElement.closest('.panel')"))
            tv.evaluate("history.back()"); tv.wait_for_timeout(300)
            tv.evaluate("""async () => { SK.active = ''; skinsSave(); applySkin(activeSkin()); await renderView(); }"""); tv.wait_for_timeout(400)
            check('Adresse gemerkt', ph.evaluate("store.get('castAddr')") == '127.0.0.1:%d' % TV)
            ph.go_back(); ph.wait_for_selector('iframe[data-gadget]', state='detached', timeout=5000)
            check('Zurück schließt die Fernbedienung', ph.locator('header.top').count() == 1)
            print('Fernbedienung am Fernseher: Text oben bleibt erreichbar')
            tv.set_viewport_size({'width': 1280, 'height': 420})
            tv.evaluate("layers.length && history.back()"); tv.wait_for_timeout(300)
            tv.evaluate("openRemote()"); tv.wait_for_timeout(600)
            host = "(() => { const p = document.querySelector('.layer:last-of-type .panel') || document.querySelector('.panel'); let n = document.activeElement; while (n && n !== document.body) { if (n.scrollHeight > n.clientHeight + 2 && ['auto','scroll'].includes(getComputedStyle(n).overflowY)) return n.scrollTop; n = n.parentElement; } return -1; })()"
            for _ in range(8): tv.keyboard.press('ArrowDown'); tv.wait_for_timeout(120)
            down = tv.evaluate(host)
            for _ in range(8): tv.keyboard.press('ArrowUp'); tv.wait_for_timeout(250)
            top = tv.evaluate(host)
            vis = tv.evaluate("(() => { const h = [...document.querySelectorAll('.panel h2')].pop(); const r = h.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; })()")
            check('nach unten gescrollt und mit Pfeil hoch wieder ganz nach oben', down > 0 and top == 0 and vis, (down, top, vis))
            ph.evaluate("openCastPair()"); ph.wait_for_selector('.panel')
            check('auch bei „Auf Fernseher abspielen“', ph.get_by_role('button', name='🎮 Fernbedienung öffnen').count() == 1)
            check('Keine Skriptfehler', not errs, errs[:3])
            b.close()
    finally:
        s1.terminate(); s2.terminate()
    print('\n%d ok, %d Fehler' % (ok, bad))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
