# -*- coding: utf-8 -*-
"""Sicherung mit Kodi-Addons: Addons samt Einstellungen hinein und wieder zurück, Zwischenspeicher bleiben draußen,
zu große Addons nur mit Einstellungen, unsichere Pfade werden abgewiesen.   python tests/backup_addons_test.py"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp()
os.environ['MINIKODI_DATA'] = TMP
os.environ['MOVIESCOUT_DATA'] = TMP
sys.path.insert(0, str(ROOT))
ok = bad = 0


def check(n, c, x=''):
    global ok, bad
    if c: ok += 1; print('  ok   ', n)
    else: bad += 1; print('  FEHLER', n, x)


from kodi_runtime import paths, xbmcaddon      # noqa: E402
from engine import system as SYS, addonhost    # noqa: E402

A = addonhost.ADDONS_DIR
D = paths.DATA_DIR


def addon(aid, size=0):
    d = A / aid
    (d / 'resources' / 'lib').mkdir(parents=True, exist_ok=True)
    (d / 'addon.xml').write_text('<addon id="%s" name="T" version="1.0"/>' % aid, 'utf-8')
    (d / 'moviescout-addon.json').write_text(json.dumps({'id': aid, 'enabled': True}), 'utf-8')
    (d / 'resources' / 'lib' / 'x.py').write_text('X = 1\n', 'utf-8')
    (d / '__pycache__').mkdir(exist_ok=True)
    (d / '__pycache__' / 'x.cpython-311.pyc').write_bytes(b'\0' * 10)
    if size:
        (d / 'big.bin').write_bytes(os.urandom(size))


print('Sichern')
addon('plugin.video.test')
addon('script.module.klein')
addon('plugin.video.moviescout')                           # Kodi-Addon mit derselben Kennung wie die Engine
addon('plugin.video.riesig', size=300_000)
xbmcaddon.save_settings({'user': 'ich', 'pass': 'geheim'}, 'plugin.video.test')
(D / 'plugin.video.test' / 'cache').mkdir(parents=True, exist_ok=True)
(D / 'plugin.video.test' / 'cache' / 'seite.html').write_text('x' * 100, 'utf-8')
xbmcaddon.save_settings({'ansicht': 'liste'}, xbmcaddon.store_id('plugin.video.moviescout'))
xbmcaddon.save_settings({'engine': 'ja'})                  # Einstellungen der Engine selbst
xbmcaddon.save_settings({'farbe': 'rot'}, 'plugin.video.riesig')
SYS.ADDON_BUDGET = 200_000
info = {}
data = SYS.export_zip(ui={}, addons=True, info=info)
z = zipfile.ZipFile(io.BytesIO(data)); n = z.namelist()
check('Addon-Code dabei', 'kodi/addons/plugin.video.test/addon.xml' in n and 'kodi/addons/plugin.video.test/resources/lib/x.py' in n
      and 'kodi/addons/plugin.video.test/moviescout-addon.json' in n, [x for x in n if x.startswith('kodi/')][:20])
check('Addon-Einstellungen dabei', json.loads(z.read('kodi/addon_data/plugin.video.test/settings.json'))['pass'] == 'geheim')
check('ohne Zwischenspeicher und .pyc', not any('__pycache__' in x or x.endswith('.pyc') or '/cache/' in x for x in n))
check('Kodi-„MovieScout“: eigener Ordner, Engine-Einstellungen nicht vermischt',
      json.loads(z.read('kodi/addon_data/plugin.video.moviescout/settings.json')) == {'ansicht': 'liste'})
check('zu großes Addon: nur Einstellungen, gemeldet', 'plugin.video.riesig' in info['addons_skipped'] and not any(x.startswith('kodi/addons/plugin.video.riesig/') for x in n)
      and 'kodi/addon_data/plugin.video.riesig/settings.json' in n, info)
man = json.loads(z.read('manifest.json'))
check('Liste im Manifest', set(man['kodi_addons']) == {'plugin.video.test', 'script.module.klein', 'plugin.video.moviescout'} and man['kodi_addons_skipped'] == ['plugin.video.riesig'], man)
check('Schalter aus: keine Addons', not any(x.startswith('kodi/') for x in zipfile.ZipFile(io.BytesIO(SYS.export_zip(ui={}, addons=False))).namelist()))

print('Einspielen')
shutil.rmtree(A / 'plugin.video.test'); shutil.rmtree(D / 'plugin.video.test'); shutil.rmtree(A / 'script.module.klein')
shutil.rmtree(D / xbmcaddon.store_id('plugin.video.moviescout'))
res = SYS.import_zip(data, 'merge', apply_settings=False)
check('Addons wieder da', (A / 'plugin.video.test' / 'resources' / 'lib' / 'x.py').is_file() and (A / 'script.module.klein' / 'addon.xml').is_file())
check('erscheinen in der Addon-Liste', {m.get('id') for m in addonhost.installed()} >= {'plugin.video.test', 'script.module.klein'}, addonhost.installed())
check('Einstellungen wieder da', xbmcaddon.all_settings('plugin.video.test').get('pass') == 'geheim'
      and xbmcaddon.all_settings(xbmcaddon.store_id('plugin.video.moviescout')).get('ansicht') == 'liste')
check('Engine-Einstellungen unberührt', xbmcaddon.all_settings().get('engine') == 'ja')
check('Bericht nennt Addons und „nur Einstellungen“', any('Kodi-Addons eingespielt' in r and 'plugin.video.test' in r for r in res['report'])
      and any('Nur Einstellungen' in r and 'plugin.video.riesig' in r for r in res['report']), res['report'])

(A / 'plugin.video.test' / 'alt.py').write_text('alt', 'utf-8')
SYS.import_zip(data, 'merge', apply_settings=False)
check('Ergänzen: vorhandene Dateien bleiben', (A / 'plugin.video.test' / 'alt.py').is_file())
SYS.import_zip(data, 'replace', apply_settings=False)
check('Ersetzen: Addon-Ordner wie in der Sicherung', not (A / 'plugin.video.test' / 'alt.py').exists() and (A / 'plugin.video.test' / 'addon.xml').is_file())

print('Sicherheit')
buf = io.BytesIO()
with zipfile.ZipFile(buf, 'w') as zz:
    zz.writestr('manifest.json', json.dumps({'format': 1, 'app': 'MovieScout'}))
    zz.writestr('kodi/addons/plugin.video.boese/../../../ausbruch.txt', 'x')
    zz.writestr('kodi/addons/../ausbruch2.txt', 'x')
    zz.writestr('kodi/addon_data/plugin.video.boese/C:/x.txt', 'x')
    zz.writestr('kodi/addons/plugin.video.gut/addon.xml', '<addon id="plugin.video.gut"/>')
res = SYS.import_zip(buf.getvalue(), 'merge', apply_settings=False)
check('Ausbruch aus dem Ordner abgewiesen', not (Path(TMP).parent / 'ausbruch.txt').exists() and not (D / 'ausbruch.txt').exists()
      and not (D / 'ausbruch2.txt').exists() and any('unsicher' in r for r in res['report']), res['report'])
check('gültiger Teil trotzdem eingespielt', (A / 'plugin.video.gut' / 'addon.xml').is_file())

print('\n%d ok, %d Fehler' % (ok, bad))
sys.exit(1 if bad else 0)
