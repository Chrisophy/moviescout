# -*- coding: utf-8 -*-
"""Skin-Fenster: „colordiffuse“ (weißes Bild + Farbe = Farbfläche) bei Bildern und Knöpfen, auch mit $INFO[Window.Property(…)];
Textfarben aus Fenster-Eigenschaften. Vorher war alles weiß (Hintergrund, Knöpfe) und die Schrift unlesbar.

    python tests/kodifarbe_ui_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kodixml_test import addon_xml, zipped          # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PORT = 8949
passed = failed = 0
WHITE = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
                      '0000000d49444154789c63f8ffffff7f0009fb03fd2a86e38a0000000049454e44ae426082')

MAIN = '''<?xml version="1.0" encoding="UTF-8"?>
<window>
  <defaultcontrol always="true">10</defaultcontrol>
  <controls>
    <control type="image" id="1"><left>0</left><top>0</top><width>1920</width><height>1080</height><texture colordiffuse="FF0A0A0F">white.png</texture></control>
    <control type="image" id="2"><left>100</left><top>100</top><width>400</width><height>10</height><texture colordiffuse="$INFO[Window.Property(rand)]">white.png</texture></control>
    <control type="image" id="3"><left>100</left><top>200</top><width>400</width><height>10</height><texture>white.png</texture></control>
    <control type="label" id="4"><left>100</left><top>300</top><width>600</width><height>60</height><textcolor>$INFO[Window.Property(titel)]</textcolor><label>Überschrift</label></control>
    <control type="button" id="10"><left>100</left><top>400</top><width>400</width><height>80</height><label>Eins</label>
      <texturefocus colordiffuse="FF3A7BD5">white.png</texturefocus><texturenofocus colordiffuse="FF222836">white.png</texturenofocus><ondown>11</ondown></control>
    <control type="button" id="11"><left>100</left><top>500</top><width>400</width><height>80</height><label>Zwei</label>
      <texturefocus colordiffuse="FF3A7BD5">white.png</texturefocus><texturenofocus colordiffuse="FF222836">white.png</texturenofocus><onup>10</onup></control>
  </controls>
</window>
'''

DEMO = r'''
import xbmcgui
class W(xbmcgui.WindowXML):
    def onInit(self):
        self.setProperty('rand', 'FFFFC107')
        self.setProperty('titel', 'FF66CCFF')
w = W('Main.xml', __import__('xbmcaddon').Addon().getAddonInfo('path'), 'Default', '1080i')
w.doModal()
'''


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def main():
    tmp = tempfile.mkdtemp(prefix='ms_kfarb_')
    env = dict(os.environ, MINIKODI_DATA=tmp, MOVIESCOUT_DATA=tmp)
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
        urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/api/admin/addon/install' % PORT, method='POST', headers={'Content-Type': 'application/zip'},
                                                      data=zipped('script.farbe.demo', {
                                                          'addon.xml': addon_xml('script.farbe.demo', 'Farb-Demo'), 'default.py': DEMO,
                                                          'resources/skins/Default/1080i/Main.xml': MAIN,
                                                          'resources/skins/Default/media/white.png': WHITE}))).read()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(); pg = b.new_page(viewport={'width': 1280, 'height': 720})
            errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto('http://127.0.0.1:%d/ui/?api=http://127.0.0.1:%d' % (PORT, PORT)); pg.wait_for_timeout(1500)
            pg.evaluate("openProvider(providers.find(p=>p.addon==='script.farbe.demo'))")
            pg.get_by_text('Starten: Farb-Demo').first.click()
            pg.wait_for_selector('.layer.kwin .kw-stage .kw-btn', timeout=15000); pg.wait_for_timeout(1500)
            st = pg.evaluate("""() => { const n = [...document.querySelectorAll('.kw-stage > *')];
              const cs = (x) => getComputedStyle(x);
              const imgs = n.filter((x) => x.classList.contains('kw-img'));
              const btn = (t) => n.find((x) => x.classList.contains('kw-btn') && x.textContent === t);
              const lbl = n.find((x) => x.textContent === 'Überschrift');
              return { tags: imgs.map((x) => x.tagName), bg: imgs.map((x) => cs(x).backgroundColor), mask: imgs.map((x) => cs(x).webkitMaskImage || cs(x).maskImage),
                       eins: cs(btn('Eins')).backgroundColor, zwei: cs(btn('Zwei')).backgroundColor, lbl: cs(lbl).color }; }""")
            check('Hintergrund aus weißem Bild wird dunkel (FF0A0A0F)', st['tags'][0] == 'DIV' and st['bg'][0] == 'rgb(10, 10, 15)', st)
            check('Farbe aus Fenster-Eigenschaft ($INFO) wird angewendet', st['bg'][1] == 'rgb(255, 193, 7)', st)
            check('Bild mit Maske (Form des Bildes bleibt)', 'url(' in st['mask'][0], st['mask'])
            check('Bild ohne Farbe bleibt ein normales Bild', st['tags'][2] == 'IMG', st['tags'])
            check('Knopf mit Fokus: Fokus-Farbe', st['eins'] == 'rgb(58, 123, 213)', st)
            check('Knopf ohne Fokus: eigene dunkle Farbe statt weiß', st['zwei'] == 'rgb(34, 40, 54)', st)
            check('Textfarbe aus Fenster-Eigenschaft', st['lbl'] == 'rgb(102, 204, 255)', st)
            pg.keyboard.press('ArrowDown'); pg.wait_for_timeout(800)
            st2 = pg.evaluate("""() => { const n = [...document.querySelectorAll('.kw-stage .kw-btn')];
              return n.map((x) => [x.textContent, getComputedStyle(x).backgroundColor]); }""")
            check('Fokus wandert: Farben tauschen', st2 == [['Eins', 'rgb(34, 40, 54)'], ['Zwei', 'rgb(58, 123, 213)']], st2)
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
