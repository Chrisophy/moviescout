# -*- coding: utf-8 -*-
"""GitHub-Ordner: erst auswählen, dann nur das Gewählte laden; Abgewähltes kommt weg, neue Dateien je nach Schalter.

    python tests/sync_auswahl_test.py
"""
import os as _os; _os.environ.setdefault('MOVIESCOUT_TMDB_BUILTIN', '0')        # ohne Netz testen: eingebauten TMDB-Schlüssel aus
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
tmp = tempfile.mkdtemp(prefix='ms_ausw_')
os.environ['MOVIESCOUT_DATA'] = os.environ['MINIKODI_DATA'] = tmp
passed = failed = 0


def check(name, ok, extra=''):
    global passed, failed
    if ok:
        passed += 1; print('  ok   ', name)
    else:
        failed += 1; print('  FEHLER', name, extra)


def scraper(sid, name):
    return "SITE_ID = '%s'\nSITE_NAME = '%s'\n\n\ndef load(url='', params=None):\n    return []\n\n\ndef get_hosters(**kw):\n    return []\n" % (sid, name)


FILES = {'alpha.py': scraper('alpha', 'Alpha TV'), 'beta.py': scraper('beta', 'Beta Kino'), 'gamma_kino.py': scraper('gamma', 'Gamma')}
GELADEN = []
REPO = 'https://github.com/x/scraper'


class R:
    def __init__(self, text, code=200):
        self.text, self.status_code = text, code


def main():
    import kodi_runtime  # noqa: F401
    from engine import app
    from engine import system as SYS
    from resources.lib import multiquest

    def fake_get(url, **kw):
        if 'api.github.com' in url:
            return R(json.dumps([{'type': 'file', 'name': n, 'size': len(c), 'download_url': 'http://raw/' + n} for n, c in FILES.items()]))
        n = url.rsplit('/', 1)[1]
        GELADEN.append(n)
        return R(FILES[n])
    multiquest.get = fake_get
    app.R.reload_all = lambda *a, **k: None
    pdir = SYS.kind_dir('provider')

    li = app.github_liste(REPO, 'provider')
    check('Liste ohne gespeicherte Auswahl: alles angehakt', [f['an'] for f in li['files']] == [True, True, True] and not li['gespeichert'], li)
    check('Liste lädt keine Dateien herunter', not GELADEN, GELADEN)
    check('Noch nicht installiert: Name aus dem Dateinamen', [f['label'] for f in li['files']] == ['Alpha', 'Beta', 'Gamma Kino'], li)

    r = app.github_auswahl_setzen(REPO, 'provider', ['beta.py'], list(FILES), True)
    check('Nur Gewähltes geladen', sorted(GELADEN) == ['alpha.py', 'gamma_kino.py'] and r['changed'] == 2 and r['abgewaehlt'] == 1, (GELADEN, r))
    check('Abgewähltes liegt nicht im Ordner', not (pdir / 'beta.py').exists())
    li = app.github_liste(REPO, 'provider')
    check('Liste zeigt gespeicherte Auswahl und echte Namen', {f['name']: (f['an'], f['installiert'], f['label']) for f in li['files']} ==
          {'alpha.py': (True, True, 'Alpha TV'), 'beta.py': (False, False, 'Beta'), 'gamma_kino.py': (True, True, 'Gamma')}, li)

    del GELADEN[:]
    r = app.sync_github_providers(REPO, 'provider')
    check('Start-Abgleich hält sich an die Auswahl', 'beta.py' not in GELADEN and r['abgewaehlt'] == 1 and r['unchanged'] == 2, (GELADEN, r))

    (pdir / 'gamma_kino.py').write_text(FILES['gamma_kino.py'] + '\n# lokal geändert\n', 'utf-8')
    r = app.github_auswahl_setzen(REPO, 'provider', ['alpha.py', 'gamma_kino.py'], list(FILES), True)
    check('Abgewählt + unverändert: in den Papierkorb', not (pdir / 'alpha.py').exists() and 'alpha.py' in r['entfernt'], r)
    check('Abgewählt, aber lokal geändert: bleibt', (pdir / 'gamma_kino.py').exists() and r['behalten'] == ['gamma_kino.py'], r)
    check('Papierkorb enthält alpha.py', any(t['file'] == 'alpha.py' for t in SYS.list_trash()))
    (pdir / 'gamma_kino.py').unlink()

    r = app.github_auswahl_setzen(REPO, 'provider', [], list(FILES), False)
    check('Wieder alles angehakt: alles da', all((pdir / n).exists() for n in FILES), r)
    FILES['delta.py'] = scraper('delta', 'Delta')
    del GELADEN[:]
    r = app.sync_github_providers(REPO, 'provider')
    check('Automatisch aus: neue Datei wird nicht geladen, aber gemeldet', 'delta.py' not in GELADEN and r['neu'] == ['delta.py'] and not (pdir / 'delta.py').exists(), (GELADEN, r))
    li = app.github_liste(REPO, 'provider')
    d = [f for f in li['files'] if f['name'] == 'delta.py'][0]
    check('In der Liste: neu und nicht angehakt', d['neu'] and not d['an'] and li['auto'] is False, d)

    app.github_auswahl_setzen(REPO, 'provider', [], list(FILES), True)
    FILES['epsilon.py'] = scraper('epsilon', 'Epsilon')
    r = app.sync_github_providers(REPO, 'provider')
    check('Automatisch an: neue Datei kommt direkt', (pdir / 'epsilon.py').exists() and not r['neu'], r)

    li = app.github_liste('https://github.com/x/anderes', 'provider')
    check('Andere Adresse: Auswahl gilt nicht, alles angehakt', all(f['an'] for f in li['files']) and not li['gespeichert'], li)
    li = app.github_liste('https://example.org/einzeln.py', 'provider')
    check('Einzelne Datei: keine Auswahl nötig', li['single'] is True, li)
    print('\n%d ok, %d Fehler' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
