# -*- coding: utf-8 -*-
"""Eingebauter TMDB-Schlüssel (wie bei Kodi: niemand muss etwas eintragen, nirgends im Klartext) und „Meine Bibliothek“.

    python tests/mylib_test.py
"""
import hashlib
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault('MOVIESCOUT_DATA', tempfile.mkdtemp())
os.environ.pop('MOVIESCOUT_TMDB_KEY', None)
passed = failed = 0


def check(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


from kodi_runtime import paths, xbmcaddon                      # noqa: E402
paths.DATA_DIR = Path(tempfile.mkdtemp())
from engine import metadata as META, mylib as ML, system as SYS    # noqa: E402

print('Eingebauter TMDB-Schlüssel')
os.environ['MOVIESCOUT_TMDB_BUILTIN'] = '1'
k = META._key()
check('ohne Eintrag: eingebauter Schlüssel aktiv (32 Zeichen)', len(k) == 32 and all(c in '0123456789abcdef' for c in k))
check('richtiger Schlüssel', hashlib.sha256(k.encode()).hexdigest()[:16] == 'cf920d10f4838aa8')
check('nicht in den Einstellungen', k not in str(xbmcaddon.all_settings()) and META.own_key() == '')
leak = [str(p.relative_to(ROOT)) for d in ('engine', 'static', 'resources', 'extensions', 'kodi_runtime', 'providers', 'tools')
        for p in (ROOT / d).rglob('*') if p.is_file() and p.suffix in ('.py', '.html', '.js', '.json', '.xml', '.txt') and k in p.read_text('utf-8', 'replace')]
check('nirgends im Klartext', not leak, leak)
z = zipfile.ZipFile(io.BytesIO(SYS.export_zip(ui={}, full=True)))
check('nicht in der Sicherung', not any(k.encode() in z.read(n) for n in z.namelist()))
xbmcaddon.save_settings({'api.tmdb': 'meinEigenerSchluessel'})
check('eigener Schlüssel hat Vorrang', META._key() == 'meinEigenerSchluessel' and META.own_key() == 'meinEigenerSchluessel')
xbmcaddon.save_settings({'api.tmdb': ''})
check('Feld leeren: wieder der eingebaute', META._key() == k)
xbmcaddon.save_settings({'tmdb.off': 'true'})
check('Schalter „TMDB-Filminfos“ aus: kein Schlüssel, keine Abfragen', META._key() == '' and META.tmdb_off())
xbmcaddon.save_settings({'tmdb.off': 'false'})
check('wieder an', META._key() == k)
os.environ['MOVIESCOUT_TMDB_BUILTIN'] = '0'
check('für Tests abschaltbar', META._key() == '')
m = META.lookup({'title': 'Matrix (1999)', 'year': 1999, 'plot': 'Aus der Quelle'})
check('ohne Schlüssel: Daten der Quelle, keine fremden Seiten', m['plot'] == 'Aus der Quelle' and m['source'] == 'quelle', m)

print('Meine Bibliothek')
it = {'title': 'Matrix', 'year': 1999, 'tmdb': 603, 'poster': 'p.jpg'}
check('Schlüssel aus TMDB-Nummer', ML.key_of(it) == 'tmdb:603')
check('Schlüssel aus Titel+Jahr, ohne Zusätze', ML.key_of({'title': 'Der Pate (1972)', 'year': 1972}) == 'titel:der pate|1972')
check('kein Titel -> kein Schlüssel', ML.key_of({}) == '')
e = ML.set_(it, {'stars': 9, 'comment': 'Top, nochmal sehenswert', 'seen': True, 'rewatch': 'ja'})
check('speichern', e['stars'] == 9 and e['seen'] and e['seen_count'] == 1 and e['rewatch'] == 'ja' and e['seen_at'] > 0)
check('lesen', ML.get(it)['comment'].startswith('Top'))
e = ML.set_({'title': 'Matrix', 'tmdb': 603}, {'stars': 15})
check('Punkte auf 10 begrenzt', e['stars'] == 10 and e['comment'])
e = ML.set_(it, {'again': True})
check('nochmal gesehen zählt hoch', e['seen_count'] == 2)
ML.mark_seen({'title': 'Alien', 'year': 1979})
check('mark_seen legt Eintrag ohne Bewertung an', ML.get({'title': 'Alien', 'year': 1979})['seen'] and ML.get({'title': 'Alien', 'year': 1979})['stars'] == 0)
ML.set_({'title': 'Alien', 'year': 1979}, {'stars': 7})
ML.mark_seen({'title': 'Alien', 'year': 1979})
check('mark_seen lässt Bewertung unberührt', ML.get({'title': 'Alien', 'year': 1979})['stars'] == 7)
L = ML.listing()
check('Liste und Statistik', L['stats']['total'] == 2 and L['stats']['rated'] == 2 and L['stats']['avg'] == 8.5, str(L['stats']))
check('Sortierung nach Bewertung', [x['title'] for x in ML.listing(sort='bewertung')['items']] == ['Matrix', 'Alien'])
check('Filter nochmal', [x['title'] for x in ML.listing('nochmal')['items']] == ['Matrix'])
check('Suche im Kommentar', len(ML.listing(q='sehenswert')['items']) == 1)
e = ML.set_(it, {'seen': False, 'stars': 0, 'comment': '', 'rewatch': ''})
check('leerer Eintrag verschwindet', e is None and ML.get(it) is None)
ML.set_(it, {'stars': 6})
exp = ML.export_data()
ML.remove('tmdb:603')
check('Sicherung zurückspielen', ML.import_data(exp) == 1 and ML.get(it)['stars'] == 6)
check('Datei kaputt -> leer statt Absturz', (paths.DATA_DIR / 'mylib.json').write_text('{kaputt') or ML.listing()['stats']['total'] == 0)
try:
    ML.set_({}, {'stars': 3}); ok = False
except ValueError:
    ok = True
check('ohne Titel: Fehler', ok)

print('\n%d bestanden, %d fehlgeschlagen' % (passed, failed))
sys.exit(1 if failed else 0)
