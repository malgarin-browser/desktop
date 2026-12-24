# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile-local library records. Only native qutebrowser managers own the data."""
from dataclasses import dataclass, field
from datetime import datetime
from ipaddress import ip_address
from itertools import islice
import re
from urllib.parse import unquote

from qutebrowser.browser import history
from qutebrowser.misc import sql
from qutebrowser.qt.core import QUrl
from qutebrowser.utils import message

from .collections import collections_for


_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded
_VISIBLE = "NOT redirect AND url NOT LIKE 'qute://%' AND url NOT LIKE 'about:blank%'"


def _display(address, title, *, site=''):
    url = QUrl(address)
    if not url.scheme():
        url = QUrl.fromUserInput(address)
    if site and (url.scheme() not in ('http', 'https') or url.host(_ENCODED).removesuffix('.') != site):
        return None
    if not url.isValid():
        return 'Invalid address', '', ''
    if url.userInfo():
        # An untitled page can have the entire original address as its title.
        title = ''
        url.setUserInfo(None)
    host = url.host() or url.fileName() or url.scheme()
    if not title or title == address:
        title = host
    elif not title.isprintable():
        title = ' '.join(title.split())
    return title, url.toString(_ENCODED), host


@dataclass(frozen=True, slots=True)
class Visit:
    address: str
    title: str
    url: str
    host: str
    time: datetime
    rowid: int

    @property
    def web_host(self):
        url = QUrl(self.address)
        return url.host() if url.scheme() in ('http', 'https') else ''


class LiteralQuery:
    """Highlight the same case-folded, literal terms used for matching."""

    def __init__(self, words):
        self.terms = tuple(dict.fromkeys(word.casefold() for word in words))
        if self.terms:
            patterns = sorted(self.terms, key=len, reverse=True)
            self.highlight = re.compile('|'.join(map(re.escape, patterns)))

    def spans(self, label):
        """Map full Unicode case-fold matches back to the original characters."""
        folded = label.casefold()
        positions = None
        for match in self.highlight.finditer(folded):
            if len(folded) == len(label):
                yield match.span()
            else:
                if positions is None:
                    positions = [i for i, c in enumerate(label) for _ in c.casefold()]
                yield positions[match.start()], positions[match.end() - 1] + 1

    @staticmethod
    def matching_address(address, terms):
        """Shorten web addresses without hiding a matched scheme or encoded path."""
        if not terms:
            return address.removeprefix('https://').removeprefix('http://')
        folded = address.casefold()
        if address.startswith(('https://', 'http://')):
            path = folded.partition('://')[2]
            if not any(term in folded and term not in path for term in terms):
                address = address.partition('://')[2]
                folded = path
        if '%' in address and any(term not in folded for term in terms):
            decoded = unquote(address)
            readable = decoded.casefold()
            if any(term not in folded and term in readable for term in terms):
                if not decoded.isprintable():
                    decoded = ''.join(c if c.isprintable() else ' ' for c in decoded)
                return decoded
        return address


def _site_host(text):
    """Keep only the same ASCII host that Qt reports for an open web page."""
    text = text.strip()
    invalid = 'Enter a host or an HTTP or HTTPS address without credentials.'
    if not text or not text.isprintable() or '\\' in text:
        raise ValueError(invalid)
    if not text.lower().startswith(('http://', 'https://')):
        if text.count(':') >= 2 and re.fullmatch(r'[0-9a-fA-F:.]+', text):
            text = f'[{text}]'  # Unbracketed IPv6, including our stored form.
        elif re.match(r'[a-zA-Z][a-zA-Z0-9+-]*:', text) and not text.lower().startswith('localhost:'):
            raise ValueError(invalid)
        text = 'https://' + text
    return _web_host(text)


def _web_host(text):
    """Validate an absolute HTTP(S) URL and return its ASCII host."""
    invalid = 'Enter a valid HTTP or HTTPS address without credentials.'
    if not text.lower().startswith(('https://', 'http://')) or not text.isprintable() or '\\' in text:
        raise ValueError(invalid)
    authority = re.split(r'[/#?]', text.partition('://')[2], maxsplit=1)[0]
    # Reject even empty userinfo, empty ports and scoped IP literals.
    if '@' in authority or '%' in authority or authority.endswith(':'):
        raise ValueError(invalid)
    url = QUrl(text, QUrl.ParsingMode.StrictMode)
    host = url.host(QUrl.ComponentFormattingOption.FullyEncoded).removesuffix('.')
    if not url.isValid() or not host or len(host) > 253:
        raise ValueError(invalid)
    if ':' in host or host.rsplit('.', 1)[-1].isdigit():
        try:
            ip_address(host)
        except ValueError:
            raise ValueError(invalid) from None
    elif any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in host.split('.')):
        raise ValueError(invalid)
    return host


class LibraryQuery(LiteralQuery):
    """Literal words plus one explicit web host. Never search hidden credentials."""

    def __init__(self, text):
        self.site = ''
        self.words = []
        for word in text.split():
            if not word.lower().startswith('site:'):
                self.words.append(word)
            elif self.site:
                raise ValueError('Use only one site: filter at a time.')
            else:
                try:
                    self.site = _site_host(word[5:])
                except ValueError:
                    raise ValueError('Enter a website, like site:example.com.') from None
        super().__init__(self.words)


class HistoryQuery(LibraryQuery):
    def __init__(self, text):
        super().__init__(text)
        self._variants = {}

    @staticmethod
    def _path(url):
        return url.partition('?')[0].partition('#')[0]

    def distinguish(self, minute, visit, first):
        # Only keep groups with different, already sanitized URLs. If the
        # path and port suffice, don't expose query parameters or fragments.
        key = minute, visit.host, visit.title
        paths = self._variants.get(key)
        if paths is None:
            paths = self._variants[key] = {self._path(first): first}
        path = self._path(visit.url)
        if paths.setdefault(path, visit.url) != visit.url:
            paths[path] = None

    def detail(self, visit):
        """Expand a host for a matching address or otherwise identical rows."""
        missing = ()
        if self.terms:
            visible = (visit.title + '\n' + visit.host).casefold()
            missing = [term for term in self.terms if term not in visible]
        if not missing:
            if self._variants:
                minute = int(visit.time.timestamp()) // 60
                paths = self._variants.get((minute, visit.host, visit.title))
                if paths:
                    path = self._path(visit.url)
                    url = path if paths[path] else visit.url
                    return QUrl(url).toDisplayString().removeprefix('https://')
            return visit.host
        return self.matching_address(visit.url, missing)


_BATCH = 192


def visit_pages(store, search, earliest, before):
    """Seek HistoryAtimeIndex in reverse, including ties. Never hold a read
    cursor over an event loop turn; writes can interleave between batches.
    """
    terms = search.terms
    select = 'SELECT atime, rowid, url, title FROM History WHERE ' + _VISIBLE
    bounds = {}
    if earliest is not None:
        select += ' AND atime >= :earliest'
        bounds['earliest'] = earliest
    if before is not None:
        select += ' AND atime < :before'
        bounds['before'] = before
    order = ' ORDER BY atime DESC, rowid DESC LIMIT :size'
    query = store.database.query(select + order)
    seek = None
    # Keep one minute across batches. Use elapsed time: the same local
    # clock minute can occur twice when daylight saving time ends.
    minute = None
    seen = {}
    while True:
        rows = query.run(size=_BATCH, **bounds).query
        batch = []
        count = 0
        while rows.next():
            count += 1
            stamp, seq, address, title = rows.value(0), rows.value(1), rows.value(2), rows.value(3)
            # Reject obvious misses before parsing every URL. The exact
            # host and any sanitized text still have to match below.
            if search.site and search.site not in address:
                continue
            if terms and not _matches(terms, title, address):
                continue
            display = _display(address, title, site=search.site)
            if display is None:
                continue
            if terms and (display[0] != title or display[1] != address) and not _matches(terms, display[0], display[1]):
                continue
            visit = Visit(address, *display, datetime.fromtimestamp(stamp), seq)
            if stamp // 60 != minute:
                minute = stamp // 60
                seen.clear()
            first = seen.setdefault((visit.host, visit.title), visit.url)
            if first != visit.url:
                search.distinguish(minute, visit, first)
            batch.append(visit)
        rows.finish()
        yield batch, count == _BATCH
        if count < _BATCH:
            return
        if seek is None:
            seek = store.database.query(
                f'{select} AND atime = :stamp AND rowid < :seq '
                f'UNION ALL {select} AND atime < :stamp{order}')
        query = seek
        bounds.update(stamp=stamp, seq=seq)


def _matches(terms, title, address, alias=''):
    text = '\n'.join((title, address, alias)).casefold()
    if '%' in address:
        text += '\n' + unquote(address).casefold()
    return all(term in text for term in terms)


def history_targets(store, visit, *, site=False):
    """Count all dates, not just the visits loaded into the current view."""
    query = ('SELECT url, count(*) AS records, sum(NOT redirect) AS visits, max(rowid) AS newest '
             'FROM History WHERE ')
    if site:
        # Narrow candidates in SQLite. Only a parsed, exact web host is a
        # match, never a subdomain, user name, path or query containing it.
        host = visit.web_host
        if not host:
            return []
        query += "instr(url, :host) AND (url GLOB 'https://*' OR url GLOB 'http://*')"
        params = {'host': QUrl(visit.address).host(_ENCODED)}
    else:
        query += 'url = :address'
        params = {'address': visit.address}
    rows = store.database.query(query + ' GROUP BY url').run(**params)
    return [row for row in rows if not site or QUrl(row.url).host() == host]


def _remove_visits(db, visits):
    # Multiple visits to the same URL can share a second. Match the actual
    # row and guard against SQLite reusing its id after another removal.
    remove = db.query('DELETE FROM History WHERE rowid = :seq AND url = :address '
                      'AND atime = :stamp AND NOT redirect RETURNING title')
    for visit in visits:
        row = remove.run(seq=visit.rowid, address=visit.address, stamp=int(visit.time.timestamp())).query
        matches = row.next() and _display(visit.address, row.value(0))[0] == visit.title
        row.finish()
        if not matches:
            raise ValueError('History changed. Cancel and review the visits again.')


class HistoryRemoval:
    """Count the whole interval, not just loaded rows or the current search."""

    _where = ' WHERE atime >= :start AND atime < :end'

    def __init__(self, store, bounds):
        self.bounds = bounds
        self.params = {} if bounds is None else {'start': bounds[0], 'end': bounds[1]}
        query = f'SELECT count(*), count(*) FILTER (WHERE {_VISIBLE}) FROM History'
        if bounds is not None:
            query += self._where
        row = store.database.query(query).run(**self.params).query
        row.next()
        self.records, self.visits = row.value(0), row.value(1)
        row.finish()

    def delete_interval(self, db):
        # Include redirects and internal entries without materializing every visit.
        rows = db.query('SELECT DISTINCT url FROM History' + self._where).run(**self.params)
        addresses = {row.url for row in rows}
        deleted = db.query('DELETE FROM History' + self._where).run(**self.params)
        if deleted.rows_affected() != self.records:
            raise ValueError('History changed. Cancel and review the time range again.')
        return addresses


def forget(store, index, *, visits=(), targets=(), period=None):
    """Remove reviewed history and repair address suggestions atomically."""
    db = store.database
    cleared = []
    try:
        with db.transaction():
            if period is not None:
                addresses = period.delete_interval(db)
            elif visits:
                _remove_visits(db, visits)
                addresses = {v.address for v in visits}
            else:
                addresses = {t.url for t in targets}
                remove = db.query('DELETE FROM History WHERE url = :address AND rowid <= :newest')
                for target in targets:
                    deleted = remove.run(address=target.url, newest=target.newest)
                    if deleted.rows_affected() != target.records or target.url in store:
                        raise ValueError('History changed. Cancel and review the visits again.')
            # Repair once per address, after all selected visits are gone.
            # Never insert a completion that did not previously exist.
            if not targets:
                latest = db.query('SELECT title, atime FROM History WHERE url = :address AND NOT redirect '
                                  'ORDER BY atime DESC, rowid DESC LIMIT 1')
                update = db.query('UPDATE CompletionHistory SET title = :title, last_atime = :stamp WHERE url = :key')
            clear = db.query('DELETE FROM CompletionHistory WHERE url = :key')
            for address in addresses:
                url = QUrl(address)
                key = store._format_completion_url(url)
                if not targets:
                    row = latest.run(address=address).query
                    if row.next():
                        if store._is_excluded_from_completion(url):
                            clear.run(key=key)
                        else:
                            update.run(title=row.value(0), stamp=row.value(1), key=key)
                        row.finish()
                        continue
                    row.finish()
                clear.run(key=key)
                cleared.append(url)
    except sql.KnownError as error:
        raise ValueError(error.text()) from error

    if store._last_url is not None and store._format_url(store._last_url) in addresses:
        store._last_url = None
    store.changed.emit()
    store.completion.changed.emit()
    # An in-place completion update is invisible to the incremental rowid
    # reader. A batch needs just one index refresh, not one per URL.
    if len(addresses) > 1 or not cleared:
        index.reload()
    for url in cleared:
        store.url_cleared.emit(url)


@dataclass(frozen=True, slots=True)
class Mark:
    kind: str
    key: str
    value: str
    # Selection follows the stored kind, key and value. A quickmark's display
    # title can change independently when the user revisits the page.
    title: str = field(compare=False)
    url: str = field(compare=False)
    host: str = field(compare=False)

    @property
    def alias(self):
        return self.key if self.kind == 'quickmark' else ''

    @property
    def label(self):
        return f'Quickmark, alias: {self.alias}' if self.kind == 'quickmark' else 'Bookmark'

    @property
    def address(self):
        return self.value if self.kind == 'quickmark' else self.key

    @property
    def web_host(self):
        if not self.url.startswith(('https://', 'http://')):
            return ''
        host = self.host if self.host.isascii() else QUrl(self.url).host(_ENCODED)
        return host.removesuffix('.')

    def matches(self, query):
        if query.site and self.web_host != query.site:
            return False
        return not query.terms or _matches(query.terms, self.title, self.url, self.alias)

    def check(self, manager):
        if manager.marks.get(self.key) != self.value:
            raise ValueError(f'This {self.kind} changed while the dialog was open. Please reopen it.')


def saved_pages(bookmarks, quickmarks, private):
    for address, title in bookmarks.items():
        yield Mark('bookmark', address, title, *_display(address, title))
    # Quickmarks store just an alias. Prefer the user's own bookmark title,
    # then the latest known title. Private windows never consult history.
    source = iter(quickmarks.items())
    use_history = not private
    while batch := list(islice(source, _BATCH)):
        titles, keys = {}, {}
        if use_history:
            keys = {addr: QUrl(addr).toString() for _, addr in batch if not bookmarks.get(addr)}
        if keys:
            params = {f'u{i}': url for i, url in enumerate(keys.values())}
            placeholders = ','.join(':' + name for name in params)
            try:
                statement = f'SELECT url, title FROM CompletionHistory WHERE url IN ({placeholders})'
                rows = history.web_history.database.query(statement).run(**params).query
                while rows.next():
                    titles[rows.value(0)] = rows.value(1)
                rows.finish()
            except sql.KnownError as error:
                message.error('Could not read page titles: ' + error.text())
                use_history = False
        for alias, address in batch:
            title = bookmarks.get(address) or titles.get(keys.get(address))
            yield Mark('quickmark', alias, address, *_display(address, title))


def save_mark(library, kind, original, name, url, *, folder=None):
    collections = collections_for(library)
    manager = collections.managers[kind]
    address = url.toString(_ENCODED)
    key, value = (name, address) if kind == 'quickmark' else (address, name)
    if original is not None:
        original.check(manager)
    if key in manager.marks and (original is None or key != original.key):
        if kind == 'quickmark':
            raise ValueError('That alias is already in use. Choose a different alias.')
        raise ValueError('That address is already bookmarked.')
    collections.track_save(kind, original, key, folder)
    if original is None:
        if kind == 'quickmark':
            manager.quickmark_add(address, name)
        else:
            manager.add(url, name)
    else:
        # The managers have no edit primitive. Publish one coherent change to
        # their save manager, the command palette and any other open windows.
        manager.marks[key] = value
        if key != original.key:
            del manager.marks[original.key]
        manager.changed.emit()
    return key
