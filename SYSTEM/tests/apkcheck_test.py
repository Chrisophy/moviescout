# -*- coding: utf-8 -*-
"""Test der APK-Erkennung (engine/apkcheck.py) mit einem Test-Server, der eine große APK nachbildet:

    python tests/apkcheck_test.py

Prüft: Versionsangabe wird per Bereichsabfrage gelesen (ohne die ganze Datei zu laden), Weiterleitung, Vergleich der Versionen,
Server ohne Range, APK ohne Versionsangabe, Erinnerung („Später“ gilt einen Tag), Meldung in der Oberfläche (Browser).
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import io
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = tempfile.mkdtemp(prefix='ms_apk_')
os.environ['MOVIESCOUT_DATA'] = os.environ['MINIKODI_DATA'] = DATA
os.environ['MINIKODI_ALLOW_PRIVATE'] = '1'
os.environ['MOVIESCOUT_APKCHECK'] = '1'
for k in ('MOVIESCOUT_TOKEN', 'MINIKODI_TOKEN'):
    os.environ.pop(k, None)

from engine import apkcheck as AC, updater as UP   # noqa: E402

passed = failed = 0


def check(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1
        print('  ok   ', name)
    else:
        failed += 1
        print('  FEHLER', name, extra)


def make_apk(version='2.50.0', build='20261201120000', with_version=True, filler=2500):
    b = io.BytesIO()
    rnd = random.Random(7)
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('AndroidManifest.xml', b'\x03\x00binary')
        if with_version:
            z.writestr(zipfile.ZipInfo('assets/msapp/VERSION'), version + '\n', zipfile.ZIP_DEFLATED)
            if build:
                z.writestr(zipfile.ZipInfo('assets/msapp/BUILD_ID'), build + '\n', zipfile.ZIP_STORED)
        for i in range(filler):                                    # viele Dateien: großes Inhaltsverzeichnis, große Datei
            z.writestr(zipfile.ZipInfo('assets/msapp/static/f%05d.bin' % i), bytes(rnd.getrandbits(8) for _ in range(6000)), zipfile.ZIP_STORED)
    return b.getvalue()


SERVED = {'bytes': 0, 'requests': 0}
APKS = {'/apk': make_apk()}


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def log_message(self, *a):
        pass

    def do_GET(self):
        SERVED['requests'] += 1
        path = self.path.split('?')[0]
        if path == '/redir':
            self.send_response(302); self.send_header('Location', '/apk?dl=1'); self.end_headers(); return
        body = APKS.get(path if path != '/norange' else '/apk')
        if body is None:
            self.send_response(404); self.end_headers(); return
        rng = self.headers.get('Range', '')
        m = re.match(r'bytes=(\d*)-(\d*)$', rng)
        if m and path != '/norange':
            a, e = m.groups()
            if a == '':
                start, end = max(0, len(body) - int(e)), len(body) - 1
            else:
                start, end = int(a), min(int(e or len(body) - 1), len(body) - 1)
            part = body[start:end + 1]
            self.send_response(206)
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, len(body)))
            self.send_header('Content-Length', str(len(part)))
            self.end_headers(); self.wfile.write(part); SERVED['bytes'] += len(part)
        else:
            self.send_response(200); self.send_header('Content-Length', '16'); self.end_headers()
            self.wfile.write(b'x' * 16)                             # der Test-Server „liefert“ ohne Range nur ein Stück; reicht, um es zu erkennen


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


port = free_port()
srv = ThreadingHTTPServer(('127.0.0.1', port), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = 'http://127.0.0.1:%d' % port

print('Versionsangabe aus der APK lesen')
size = len(APKS['/apk'])
files = AC.read_apk_files(base + '/apk')
check('VERSION (gepackt) und BUILD_ID (ungepackt) gelesen', files.get('assets/msapp/VERSION', b'').strip() == b'2.50.0' and files.get('assets/msapp/BUILD_ID', b'').strip() == b'20261201120000', files)
check('Nur ein kleiner Teil der Datei geladen (%d von %d KB)' % (SERVED['bytes'] // 1024, size // 1024), SERVED['bytes'] < size * 0.1, SERVED['bytes'])
check('Mit Weiterleitung (wie Dropbox)', AC.read_apk_files(base + '/redir').get('assets/msapp/VERSION', b'').strip() == b'2.50.0')
try:
    AC.read_apk_files(base + '/norange')
    check('Server ohne Teilabfragen: verständlicher Fehler', False)
except RuntimeError as e:
    check('Server ohne Teilabfragen: verständlicher Fehler', 'Range' in str(e), e)

print('Vergleich')
L = {'version': '2.43.4', 'build': ''}
check('Höhere Version ist neuer', AC.newer({'version': '2.44.0', 'build': ''}, L))
check('Gleiche Version ist nicht neuer', not AC.newer({'version': '2.43.4', 'build': ''}, L))
check('Niedrigere Version ist nicht neuer', not AC.newer({'version': '2.42.9', 'build': ''}, L))
check('2.43.10 ist neuer als 2.43.9 (Zahlen, nicht Text)', AC.newer({'version': '2.43.10', 'build': ''}, {'version': '2.43.9', 'build': ''}))
check('Gleiche Version, spätere BUILD_ID ist neuer', AC.newer({'version': '2.43.4', 'build': '20261201'}, {'version': '2.43.4', 'build': '20261101'}))
check('Gleiche Version, gleiche BUILD_ID ist nicht neuer', not AC.newer({'version': '2.43.4', 'build': '20261101'}, {'version': '2.43.4', 'build': '20261101'}))
check('Gleiche Version, frühere BUILD_ID ist nicht neuer', not AC.newer({'version': '2.43.4', 'build': '20261001'}, {'version': '2.43.4', 'build': '20261101'}))

print('Prüfung und Erinnerung')
fake_base = Path(tempfile.mkdtemp(prefix='ms_base_'))
(fake_base / 'VERSION').write_text('2.43.4\n', 'utf-8')
UP.BASE = fake_base
AC.set_url(base + '/apk')
t0 = 1_800_000_000.0
r = AC.check(force=True, now=t0)
check('Neuere APK erkannt (2.50.0 gegen 2.43.4)', r['available'] and r['remote']['version'] == '2.50.0' and r['local']['version'] == '2.43.4', r)
check('Meldung wird angezeigt', r['remind'])
n_req = SERVED['requests']
r2 = AC.check(now=t0 + 60)
check('Innerhalb von 6 Stunden keine neue Abfrage', SERVED['requests'] == n_req and r2['available'], (n_req, SERVED['requests']))
AC.dismiss(now=t0 + 100)
check('„Später“: keine Meldung mehr', not AC.check(now=t0 + 200)['remind'])
check('Nach einem Tag wieder eine Meldung', AC.check(now=t0 + 100 + 24 * 3600 + 5)['remind'])
APKS['/apk'] = make_apk(version='2.51.0', build='20261205000000', filler=50)
AC.dismiss(now=t0 + 200)
r3 = AC.check(force=True, now=t0 + 300)
check('Noch neuere APK: Meldung kommt trotz „Später“ wieder', r3['remind'] and r3['remote']['version'] == '2.51.0', r3)
(fake_base / 'VERSION').write_text('2.51.0\n', 'utf-8')
(fake_base / 'BUILD_ID').write_text('20261205000000\n', 'utf-8')
r4 = AC.check(force=True, now=t0 + 400)
check('Installierte App gleich neu: keine Meldung', not r4['available'] and not r4['remind'], r4)
APKS['/apk'] = make_apk(with_version=False, filler=50)
r5 = AC.check(force=True, now=t0 + 500)
check('APK ohne Versionsangabe: keine Meldung, Hinweis im Fehlerfeld', not r5['available'] and 'Version' in r5['error'], r5)
AC.set_url(base + '/norange')
r6 = AC.check(force=True, now=t0 + 600)
check('Server ohne Range: keine Meldung, kein Absturz', not r6['available'] and r6['error'], r6)
AC.set_url(base + '/gibtsnicht')
r7 = AC.check(force=True, now=t0 + 700)
check('Adresse nicht gefunden: keine Meldung, kein Absturz', not r7['available'] and r7['error'], r7)
try:
    AC.set_url('ftp://x')
    check('Ungültige Adresse wird abgelehnt', False)
except ValueError:
    check('Ungültige Adresse wird abgelehnt', True)
check('Leere Adresse = Standardadresse (Dropbox)', AC.set_url('') == AC.DEFAULT_URL)
del os.environ['MOVIESCOUT_APKCHECK']
check('Außerhalb der Android-App: nicht zutreffend', not AC.check(force=True)['enabled'])
os.environ['MOVIESCOUT_APKCHECK'] = '1'

print('Meldung in der Oberfläche')
try:
    from playwright.sync_api import sync_playwright
except Exception:                                                  # noqa: BLE001
    sync_playwright = None
if sync_playwright:
    APKS['/apk'] = make_apk(version='2.60.0', build='20261210000000', filler=50)
    eport = free_port()
    d2 = tempfile.mkdtemp(prefix='ms_apk_e_')
    env = dict(os.environ, MOVIESCOUT_DATA=d2, MINIKODI_DATA=d2, MOVIESCOUT_BASE=str(ROOT))
    p = subprocess.Popen([sys.executable, 'main.py', '--local', '--port', str(eport)], env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                socket.create_connection(('127.0.0.1', eport), timeout=.3).close(); break
            except OSError:
                time.sleep(.5)
        time.sleep(1)
        import json
        import urllib.request
        def post(path, obj):
            rq = urllib.request.Request('http://127.0.0.1:%d%s' % (eport, path), json.dumps(obj).encode(), {'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(rq, timeout=20).read())
        check('Adresse über die Verwaltung setzbar', post('/api/admin/apk/url', {'url': base + '/apk'})['url'] == base + '/apk')
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={'width': 1200, 'height': 540}, user_agent='Mozilla/5.0 (Linux; Android 12) MovieScoutApp/1')
            ctx.add_init_script("window.__opened = []; window.MovieScoutApp = { openExternal: (u) => { window.__opened.push(u); return true; } };")
            pg = ctx.new_page(); errs = []
            pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto('http://127.0.0.1:%d/ui/?api=http://127.0.0.1:%d' % (eport, eport))
            pg.wait_for_function("() => typeof apkCheck === 'function'")
            pg.evaluate("() => { apkCheck(false) }")
            pg.wait_for_selector('text=Neue MovieScout-APK verfügbar', timeout=20000)
            txt = pg.inner_text('.panel')
            check('Meldung nennt die neue Version', '2.60.0' in txt and 'aktualisieren' in txt, txt)
            pg.locator('.panel button', has_text='Herunterladen').click()
            pg.wait_for_timeout(300)
            check('„Herunterladen“ öffnet die APK-Adresse', pg.evaluate("() => __opened") == [base + '/apk'], pg.evaluate("() => __opened"))
            pg.evaluate("() => { apkCheck(false) }"); pg.wait_for_timeout(1200)
            pg.evaluate("() => { apkCheck(false) }"); pg.wait_for_selector('text=Neue MovieScout-APK verfügbar', timeout=20000)
            pg.locator('.panel button', has_text='Nein').click(); pg.wait_for_timeout(400)
            pg.evaluate("() => { apkCheck(false) }"); pg.wait_for_timeout(1500)
            check('Nach „Später“ kommt die Meldung nicht gleich wieder', pg.locator('text=Neue MovieScout-APK verfügbar').count() == 0)
            pg.evaluate("() => { apkCheck(true) }")
            pg.wait_for_selector('text=Neue MovieScout-APK verfügbar', timeout=20000)
            check('„Auf neue APK prüfen“ zeigt die Meldung auch nach „Später“', True)
            check('Keine Skriptfehler', not errs, errs)
            b.close()
    finally:
        p.terminate()
else:
    print('  (Playwright fehlt - Oberfläche übersprungen)')

srv.shutdown()
print('\n%d bestanden, %d fehlgeschlagen' % (passed, failed))
sys.exit(1 if failed else 0)
