# Minimaler Ersatz für script.module.kodi-six (nur Python 3): reicht die Shims durch.
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs  # noqa: F401
from . import utils  # noqa: F401
