# -*- coding: utf-8 -*-
"""Neue APK erkennen (ohne sie herunterzuladen).

Die APK liegt dauerhaft unter einer festen Adresse (Dropbox) und wird dort gegen neuere Fassungen getauscht.
Die App prüft ab und zu, ob dort eine neuere APK liegt, und meldet es. So läuft die Prüfung:

  * Eine APK ist ein ZIP. Statt die ganze Datei zu laden (viele MB), liest die Engine per Bereichsabfrage (HTTP Range)
    nur das Ende der Datei (Inhaltsverzeichnis) und daraus die kleinen Dateien assets/msapp/VERSION und
    assets/msapp/BUILD_ID. Zusammen sind das einige hundert KB.
  * Verglichen wird mit dem Stand, den die installierte App mitbringt (VERSION und BUILD_ID im mitgelieferten Code).
    Ist die APK dort neuer, gibt es die Meldung. Ein späteres System-Update (ZIP) ändert den mitgelieferten Stand nicht,
    die Meldung bleibt also, bis die APK wirklich ausgetauscht ist.
  * Liefert der Server keine Bereichsabfragen oder fehlen die Dateien in der APK (ältere APK), bleibt es still.

Nur in der Android-App aktiv (dort gibt es MOVIESCOUT_BASE); sonst meldet die Prüfung „nicht zutreffend“.
"""
import json
import logging
import os
import re
import struct
import time
import zlib
from pathlib import Path

from . import updater as UP

log = logging.getLogger('apkcheck')

DEFAULT_URL = ('https://www.dropbox.com/scl/fi/flqxx37n848j51yonooso/MovieScout.apk'
               '?rlkey=0zcjslenfmhzvr7oq4imdkqaq&st=3a8qrcfp&dl=1')
CHECK_EVERY = 6 * 3600                 # nicht öfter prüfen
REMIND_AFTER = 24 * 3600               # „Später“ gilt einen Tag
TAIL = 96 * 1024
MAX_CD = 6 * 1024 * 1024
NAMES = ('assets/msapp/VERSION', 'assets/msapp/BUILD_ID')
STATE = UP.UPD / 'apk.json'
_UA = 'Mozilla/5.0 (Linux; Android 12) MovieScout'


def _load():
    try:
        d = json.loads(STATE.read_text('utf-8'))
        return d if isinstance(d, dict) else {}
    except Exception:                                   # noqa: BLE001
        return {}


def _save(d):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), 'utf-8')
    os.replace(tmp, STATE)


def enabled():
    """Nur in der Android-App (dort liegt der mitgelieferte Stand getrennt vom laufenden)."""
    return bool(os.environ.get('MOVIESCOUT_BASE')) or os.environ.get('MOVIESCOUT_APKCHECK') == '1'


def url():
    u = str(_load().get('url') or '').strip()
    return u if u.startswith(('http://', 'https://')) else DEFAULT_URL


def set_url(value):
    d = _load()
    v = str(value or '').strip()
    if v and not v.startswith(('http://', 'https://')):
        raise ValueError('Das ist keine Internetadresse.')
    d['url'] = v
    d.pop('remote', None)
    d['checked'] = 0
    _save(d)
    return url()


# ----------------------------------------------------------------------------- Bereichsabfragen
def _get(u, start=None, end=None, suffix=None, timeout=20):
    """-> (status, bytes, gesamtgröße oder None). status 206 = Bereich geliefert, 200 = Server ignoriert Range (nichts gelesen)."""
    from . import proxy as P                            # derselbe Netzweg wie überall in der Engine (Zertifikate, Weiterleitungen)
    up = P.fetch('GET', u, {'User-Agent': _UA}, range_header=('bytes=-%d' % suffix) if suffix else ('bytes=%d-%d' % (start, end)), timeout=timeout)
    try:
        if up.status != 206:
            return up.status, b'', None
        m = re.search(r'/(\d+)\s*$', up.headers.get('content-range', ''))
        return up.status, up.read(MAX_CD + 1024), (int(m.group(1)) if m else None)
    finally:
        up.close()


def read_apk_files(u):
    """{Name: Bytes} der Dateien in NAMES aus der entfernten APK, ohne sie ganz zu laden. Wirft RuntimeError mit verständlichem Text."""
    st, tail, total = _get(u, suffix=TAIL)
    if st != 206 or not total:
        raise RuntimeError('Der Server liefert keine Teilabfragen (Range).')
    base = total - len(tail)
    i = tail.rfind(b'PK\x05\x06')
    if i < 0:
        raise RuntimeError('Das ist keine APK (ZIP-Ende fehlt).')
    _n, _d, _e, entries, cd_size, cd_off = struct.unpack('<HHHHII', tail[i + 4:i + 20])
    if cd_off == 0xFFFFFFFF or cd_size > MAX_CD:
        raise RuntimeError('ZIP-Verzeichnis zu groß oder ZIP64.')
    if cd_off >= base:
        cd = tail[cd_off - base:cd_off - base + cd_size]
    else:
        st, cd, _t = _get(u, cd_off, cd_off + cd_size - 1)
        if st != 206:
            raise RuntimeError('Der Server liefert keine Teilabfragen (Range).')
    found, p = {}, 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b'PK\x01\x02':
        meth, = struct.unpack('<H', cd[p + 10:p + 12])
        csize, usize = struct.unpack('<II', cd[p + 20:p + 28])
        nl, el, cl = struct.unpack('<HHH', cd[p + 28:p + 34])
        lho, = struct.unpack('<I', cd[p + 42:p + 46])
        name = cd[p + 46:p + 46 + nl].decode('utf-8', 'replace')
        if name in NAMES and usize <= 4096:
            found[name] = (meth, csize, lho)
        p += 46 + nl + el + cl
    out = {}
    for name, (meth, csize, lho) in found.items():
        st, blob, _t = _get(u, lho, lho + 30 + 1024 + csize)
        if st != 206 or blob[:4] != b'PK\x03\x04':
            continue
        nl, el = struct.unpack('<HH', blob[26:30])
        data = blob[30 + nl + el:30 + nl + el + csize]
        try:
            out[name] = data if meth == 0 else zlib.decompress(data, -15)
        except Exception:                               # noqa: BLE001
            continue
    return out


# ----------------------------------------------------------------------------- Vergleich
def _vkey(v):
    return tuple(int(x) for x in re.findall(r'\d+', str(v or ''))[:4])


def _clean(b):
    for line in (b or b'').decode('utf-8', 'replace').splitlines():
        if line.strip():
            return line.strip()[:40]
    return ''


def local_stamp():
    return {'version': UP.base_version(), 'build': _clean((UP.BASE / 'BUILD_ID').read_bytes() if (UP.BASE / 'BUILD_ID').is_file() else b'')}


def newer(remote, local):
    """Ist die entfernte APK neuer als die installierte? Erst nach VERSION, bei gleicher VERSION nach BUILD_ID (Zeitstempel)."""
    rv, lv = _vkey(remote.get('version')), _vkey(local.get('version'))
    if rv != lv:
        return rv > lv
    return bool(remote.get('build')) and remote['build'] > (local.get('build') or '')


def check(force=False, now=None):
    """Ergebnis fürs Frontend: {enabled, available, remind, url, local, remote, checked, error}."""
    now = now or time.time()
    d = _load()
    out = {'enabled': enabled(), 'available': False, 'remind': False, 'url': url(), 'local': local_stamp(), 'remote': d.get('remote'),
           'checked': d.get('checked', 0), 'error': d.get('error', '')}
    if not out['enabled']:
        return out
    if force or now - float(d.get('checked') or 0) >= CHECK_EVERY:
        try:
            files = read_apk_files(out['url'])
            ver = _clean(files.get('assets/msapp/VERSION'))
            if not ver:
                raise RuntimeError('In der APK fehlt die Versionsangabe (zu alte APK-Fassung?).')
            d['remote'] = {'version': ver, 'build': _clean(files.get('assets/msapp/BUILD_ID'))}
            d['error'] = ''
        except Exception as e:                          # noqa: BLE001
            d['error'] = str(e)[:200]
            log.info('APK-Prüfung: %s', d['error'])
        d['checked'] = now
        _save(d)
        out.update(remote=d.get('remote'), checked=d['checked'], error=d.get('error', ''))
    r = out['remote']
    out['available'] = bool(r and not out['error'] and newer(r, out['local']))
    key = '%s|%s' % ((r or {}).get('version', ''), (r or {}).get('build', ''))
    out['remind'] = bool(out['available'] and (d.get('dismissed_key') != key or now - float(d.get('dismissed_at') or 0) >= REMIND_AFTER))
    return out


def dismiss(now=None):
    d = _load()
    r = d.get('remote') or {}
    d['dismissed_key'] = '%s|%s' % (r.get('version', ''), r.get('build', ''))
    d['dismissed_at'] = now or time.time()
    _save(d)
    return True
