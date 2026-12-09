resolveurl/  ResolveURL von Gujal00 (GPL-2.0) - Hoster-Auflösung
kodi_six/    Minimal-Ersatz für script.module.kodi-six (nur Python 3)
pyaes/       pyaes von Richard Moore (MIT) - reines Python, für Addons mit script.module.pyaes (xStream)
_fallback/   Reserve, nur am ENDE von sys.path: urllib3 (MIT). Greift, wenn das Gerät kein urllib3 hat (Addons wie DMAX bringen ein eigenes requests mit).
             (zusätzlich certifi, idna – MPL-2.0 bzw. BSD-3; für Addons mit eigenem requests-Paket)
