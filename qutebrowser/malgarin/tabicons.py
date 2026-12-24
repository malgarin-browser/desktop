# SPDX-License-Identifier: GPL-3.0-or-later

"""Track WebEngine favicons and hydrate parked tabs and search rows offline."""

from collections import OrderedDict
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sqlite3

from qutebrowser.config import config
from qutebrowser.qt.core import QBuffer, QIODevice, QObject, QSize, QTimer, QUrl, pyqtSignal
from qutebrowser.qt.gui import QIcon, QImageReader, QPixmap


_SIZE = QSize(64, 64)  # Keep a 2x pin even when saving on a 1x screen.
_MAX_PNG = 512 * 1024
_MAX_EDGE = 256
_MAX_URL = 64 * 1024
_DOCUMENT = QUrl.UrlFormattingOption.RemoveFragment
_REMOVE = QUrl.UrlFormattingOption


def _page(url):
    page = url.adjusted(_REMOVE.RemoveUserInfo | _REMOVE.RemoveFragment)
    if page.port() == (443 if page.scheme() == 'https' else 80):
        page.setPort(-1)
    if not page.path():
        page.setPath('/')
    return page


def _origin(page):
    # An empty path distinguishes an origin lookup from the actual '/' page.
    return page.adjusted(_REMOVE.RemovePath | _REMOVE.RemoveQuery)


class SiteIcons(QObject):

    """One normal WebEngine profile per browser process; never bind a private one."""

    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.profile = None
        self._icons = OrderedDict()
        self._pending = set()

    def bind(self, profile):
        if self.profile is not None or profile.isOffTheRecord():
            return
        self.profile = profile
        config.instance.changed.connect(self._providers)
        self._providers('url.searchengines')

    def _providers(self, key):
        # Provider buttons take a snapshot of their icon. Warm their origins
        # once after startup/config changes, not on the first keystroke.
        if key == 'url.searchengines':
            for template in config.val.url.searchengines.values():
                url = QUrl(template)
                if url.scheme() in ('http', 'https') and url.host():
                    self._lookup(_origin(_page(url)))

    def _store(self, key, icon):
        self._icons[key] = icon
        self._icons.move_to_end(key)
        if len(self._icons) > 512:
            self._icons.popitem(last=False)

    def remember(self, url, icon, *, live):
        page = _page(url)
        refresh = False
        for key in (page, _origin(page)):
            # Session restore and transfers must not replace newer artwork.
            if live or not self._icons.get(key):
                refresh |= key in self._icons or key in self._pending
                self._store(key, icon)
        if refresh:
            self.changed.emit()

    def _lookup(self, key):
        if key in self._icons:
            self._icons.move_to_end(key)
            return self._icons[key]
        if not self._pending:
            QTimer.singleShot(0, self._load)
        self._pending.add(key)
        return None

    def lookup(self, url):
        if self.profile is None or not url.host():
            return None
        page = _page(url)
        return self._lookup(page) or self._lookup(_origin(page))

    def _load(self):
        # Batch visible misses after paint; live document updates always win.
        self._pending.difference_update(self._icons)
        changed = False
        with batch() as databases:
            for key in self._pending:
                image = _decode(_cached_png(self.profile, key, databases, origin=not key.path()))
                icon = QIcon(QPixmap.fromImage(image)) if image is not None else None
                self._store(key, icon)
                changed |= icon is not None
        self._pending.clear()
        if changed:
            self.changed.emit()


site_icons = SiteIcons()


class DocumentIcon(QObject):

    """Never call WebEngine's icon(): the favicon driver may already be gone."""

    def __init__(self, tab, view):
        super().__init__(tab)
        self._tab = tab
        self.page = view.page()
        self.private = tab.is_private or self.page.profile().isOffTheRecord()
        if not self.private:
            site_icons.bind(self.page.profile())
        self.icon = QIcon()
        self.url = QUrl()
        self._png = None
        view.iconChanged.connect(self._changed)
        tab.before_load_started.connect(self._clear)
        tab.load_started.connect(self._clear)
        tab.url_changed.connect(self._clear)

    def _parked(self):
        data = self._tab.data
        return data.sleeping and data.pending_session is not None

    def _changed(self, icon):
        if self._parked():
            return
        url = self.page.url()
        # A previous document's last signal can arrive with a provisional URL.
        if (not icon.isNull() and url.scheme() in ('http', 'https') and self.page.isLoading() and
                not self.page.history().currentItem().url().matches(url, _DOCUMENT)):
            return
        self.set(icon, url, live=True)

    def _clear(self, url=None):
        # WebEngine need not send a null icon for an iconless destination.
        if self.icon.isNull() or self._parked():
            return
        if url is None:
            if self._tab.data.keep_icon:
                return
        elif self.url.matches(url, _DOCUMENT):
            return
        self.set(QIcon(), QUrl())

    def set(self, icon, url, *, notify=True, live=False):
        # Detach from the signal argument before synchronous tab.icon() reads.
        self.icon = QIcon(icon)
        self.url = url
        self._png = None
        if not self.private and not self.icon.isNull() and url.scheme() in ('http', 'https'):
            site_icons.remember(url, self.icon, live=live)
        if notify:
            self._tab.icon_changed.emit(self.icon)

    def png(self):
        if self._png is None:
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not self.icon.pixmap(_SIZE, 1.).save(buffer, 'PNG'):
                return None
            self._png = bytes(buffer.data())
        return self._png


@contextmanager
def batch():
    """Only hold Chromium's databases for a synchronous batch of icon reads."""
    databases = {}
    try:
        yield databases
    finally:
        for connection in databases.values():
            if connection is not None:
                connection.close()


def _cached_png(profile, url, databases, *, origin=False):
    storage = profile.persistentStoragePath()
    if not storage or url.scheme() not in ('https', 'http') or not url.host():
        return None
    encoded = url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
    try:
        if storage not in databases:
            db = Path(storage) / 'Favicons'
            databases[storage] = None
            if db.is_file():
                databases[storage] = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=0)
        connection = databases[storage]
        if connection is None:
            return None
        if origin:
            # The slash includes the port but excludes siblings such as
            # example.org.evil and example.org:8080. Prefer '/' to deeper paths.
            where = 'm.page_url >= ? AND m.page_url < ?'
            params = (encoded + '/', encoded + '0')
        else:
            where = 'm.page_url = ?'
            params = (encoded,)
        row = connection.execute(
            'SELECT b.image_data FROM icon_mapping m JOIN favicon_bitmaps b USING (icon_id) '
            f'WHERE {where} AND b.width BETWEEN 1 AND ? AND b.height BETWEEN 1 AND ? '
            'AND length(b.image_data) BETWEEN 1 AND ? '
            'ORDER BY m.page_url, b.width >= ? DESC, abs(b.width - ?) LIMIT 1',
            (*params, _MAX_EDGE, _MAX_EDGE, _MAX_PNG, _SIZE.width(), _SIZE.width())).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        # This optional, Chromium-owned cache can be locked or use another schema.
        return None


def _decode(png):
    if not isinstance(png, bytes) or not 0 < len(png) <= _MAX_PNG:
        return None
    buffer = QBuffer()
    buffer.setData(png)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, b'png')
    reader.setAutoDetectImageFormat(False)
    size = reader.size()
    if size.isEmpty() or max(size.width(), size.height()) > _MAX_EDGE:
        return None
    image = reader.read()
    return None if image.isNull() else image


def import_saved(source, target):
    """Only carry bounded, document-matched pixels across the profile boundary."""
    address = source.get('malgarin-tab-url')
    if not isinstance(address, str) or len(address) > _MAX_URL:
        return
    current = next(item['url'] for item in target['history'] if item.get('active'))
    if QUrl(address) != QUrl(current):
        return
    image = _decode(source.get('malgarin-tab-png'))
    if image is not None:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(buffer, 'PNG'):
            target['malgarin-tab-url'] = current
            target['malgarin-tab-png'] = bytes(buffer.data())


def restore(tab, record, icons=None, *, notify=True):
    """Accept saved artwork for this entry only, never an origin fallback."""
    state = getattr(tab, 'site_icon', None)
    if state is None or state.private or not state.icon.isNull() or not tab.data.should_show_icon():
        return
    url = tab.data.pending_session.url
    source = record.get('malgarin-tab-url')
    image = None
    if isinstance(source, str) and len(source) <= _MAX_URL and QUrl(source) == url:
        image = _decode(record.get('malgarin-tab-png'))
    if image is None and tab.data.sleeping:
        with (batch() if icons is None else nullcontext(icons)) as databases:
            image = _decode(_cached_png(state.page.profile(), _page(url), databases))
    if image is not None:
        state.set(QIcon(QPixmap.fromImage(image)), url, notify=notify)


def apply(tab, icon, url=None):
    """Carry an in-memory icon with a same-profile tab transfer or undo."""
    state = getattr(tab, 'site_icon', None)
    if state is None or icon.isNull():
        return
    pending = tab.data.pending_session
    if pending is not None:
        if url is not None and not pending.url.matches(url, _DOCUMENT):
            return
        url = pending.url
    state.set(icon, tab.url() if url is None else url)


def save(tab, data):
    """Snapshot only known artwork. Autosaves must not start lookups."""
    state = getattr(tab, 'site_icon', None)
    if state is None or state.private or state.icon.isNull() or not tab.data.should_show_icon():
        return
    history = data['history']
    entry = next((item for item in history if item.get('active')), history[-1])
    source = entry['url']
    if len(source) > _MAX_URL or not state.url.matches(QUrl(source), _DOCUMENT):
        return
    if png := state.png():
        data['malgarin-tab-png'] = png
        data['malgarin-tab-url'] = source
