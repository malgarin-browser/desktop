# SPDX-License-Identifier: GPL-3.0-or-later

"""Live, local sources for Malgarin. No second history store or WebEngine requests."""

from collections import namedtuple
from functools import partial
from itertools import chain, islice, zip_longest
import re
import time
from urllib.parse import parse_qsl, urlsplit
from typing import NamedTuple

from qutebrowser.qt.core import QUrl

from qutebrowser.browser import history as webhistory
from qutebrowser.config import config, configfiles
from qutebrowser.malgarin import icons
from qutebrowser.malgarin.sidebar import labels, space_appearance
from qutebrowser.malgarin.spaces import Space
from qutebrowser.misc import sql
from qutebrowser.utils import objreg, urlutils

from .index import Query
from .sources import tab_sources


_Page = namedtuple('Page', 'kind title url detail icon tab win_id mark_key path', defaults=(None,) * 5)
_ROOT = re.compile(r'^(https?://[^/?#]+)(?=[?#]|$)')
_HISTORY_ROWS = 256
_SOURCE_BONUS = {'tab': 4, 'bookmark': 2, 'quickmark': 2}
_CLEARED = 'malgarin-recent-searches-cleared'


def _target(url):
    # Most URLs already have a path. Only build a replacement for a bare origin.
    root = _ROOT.match(url)
    return root[1] + '/' + url[root.end():] if root else url


def _score(rank, kind, doc, store):
    bonus = _SOURCE_BONUS[kind]
    if store is not None:
        key = QUrl(doc.url).toString()
        if entry := store.pages.entries.get(key):
            weight, recent, _, _ = entry
            return rank, weight - bonus, recent
    return rank, -bonus, 0


class _Space(NamedTuple):
    title: str
    detail: str
    icon: object
    win_id: int
    path: str
    heading: Space
    kind = 'space'
    url = ''


def _folders(peer, source, query, prefix, ink):
    for rank, doc in source.folder_matches(query):
        space = doc.key
        count = source.spaces.summary(space).count
        depth = space.depth
        kind = 'Folder' if depth else 'Space'
        detail = f'{prefix}{kind} · {count} tab{"" if count == 1 else "s"}'
        glyph = space.icon or space_appearance.default_icon(space, depth)
        icon = icons.glyph(glyph, space_appearance.accent(space, ink).name())
        yield (rank, -5, 0), _Space(doc.breadcrumb, detail, icon, peer.win_id, doc.url, space)


def _workspace(window, query, store, scope, ink):
    for source in tab_sources(window):
        peer = source.window
        source.sync_folders()
        prefix = '' if peer is window else f'Window {peer.win_id} · '
        if scope == 'spaces' or scope == 'all' and query.text:
            yield from _folders(peer, source, query, prefix, ink)
        for _, rank, doc in source.matches(query):
            pinned = doc.key.data.pinned
            if scope == 'spaces' and not pinned:
                continue
            icon = labels.tab_logo(doc.key, ink)
            path = None
            detail = 'Switch to tab'
            if pinned:
                path = doc.folder.url if doc.folder else ''
                detail = prefix + (doc.folder.breadcrumb if doc.folder else 'Loose pins')
            page = _Page('tab', doc.title, doc.url, detail, icon, doc.key, peer.win_id, path=path)
            yield _score(rank, 'tab', doc, store), page


def _marks(matches, store):
    for kind, rank, doc in matches:
        page = _Page(kind, doc.title, doc.url, kind.title(), mark_key=doc.key)
        yield _score(rank, kind, doc, store), page


def _limit(setting, maximum):
    return maximum if setting < 0 else min(setting, maximum)


def _age(seconds):
    for unit, name in ((86400, 'day'), (3600, 'hour'), (60, 'min')):
        if seconds >= unit:
            count = seconds // unit
            return f'{count} {name}{"s" if count != 1 else ""} ago'
    return 'Just now'


def _newest(store):
    for stamp, _, url in islice(store.pages.order, _HISTORY_ROWS):
        doc = store.pages.entries[url][3]
        yield (0, 0, stamp), _Page('history', doc.title, doc.url, _age(store.now + stamp))


def _history(query, index, now):
    # Rank first, then truncate. Native rowid breaks ties within one second.
    for rank, (bonus, stamp, _, doc) in index.ranked(query, _HISTORY_ROWS):
        yield (rank, bonus, stamp), _Page('history', doc.title, doc.url, _age(now + stamp))


def _saved(query, index, order):
    return sorted(index.matches(query), key=lambda pair: order[pair[1].key], reverse=True)


def _lookup(text, marks, index, now, previous, cancel):
    # Only indexes owned by the worker can cross the thread boundary.
    query = Query(text, cancel, previous)
    saved = {kind: _saved(query, source, order) for kind, source, order in marks}
    visits = list(_history(query, index, now)) if index is not None else None
    return query, saved, visits


_OPEN = re.compile(r'^:open\s+(?:(?:--(?:related|bg|tab|window|secure)|-[rbtws]+)\s+)*')


def _search_command(line, engines, quickmarks, settings, prefix=''):
    """Recognize only public search commands, without expanding or running them."""
    if ';;' in line or '{' in line or '}' in line:
        return None
    match = _OPEN.match(line)
    if not match:
        if line.startswith(':'):
            name, _, term = line[1:].partition(' ')
            if term and name in engines and settings.aliases and settings.aliases.get(name) == 'open ' + name:
                return name, term
        return None
    text = line[match.end():].strip()
    if text.startswith('-- '):
        text = text[3:].lstrip()
    elif text.startswith('-'):  # Unknown or private destination.
        return None
    if not text or text in quickmarks or text in engines:
        return None
    parts = text.split(maxsplit=1)
    if parts[0] in engines:
        return parts[0], parts[1]
    if prefix is None or text.startswith(('@', '/', '~/', './', '../')) or not text.casefold().startswith(prefix):
        return None
    # Never invoke qute's optional DNS URL classification here.
    address = QUrl.fromUserInput(text).isValid() if settings.url.auto_search == 'dns' else urlutils.is_url(text)
    if not address:
        return 'DEFAULT', text
    return None


def _commands(window, engine, prefix, engines):
    history = window.status.cmd.history.history
    if not history:
        return
    if engine != 'DEFAULT':
        prefix = None
    settings = config.val
    quickmarks = objreg.get('quickmark-manager').marks
    count = _limit(settings.completion.cmd_history_max_items, 500)
    for line in islice(reversed(history), count):
        search = _search_command(line, engines, quickmarks, settings, prefix)
        if search and search[0] == engine:
            yield search[1]


def _search_urls(template, history, drain):
    # Only infer terms from a field explicitly designated by the configured
    # engine, never an arbitrary site with a parameter named 'q'.
    target = urlsplit(template)
    fields = parse_qsl(target.query)
    key = next((k for k, v in fields
                if v in ('{}', '{0}', '{quoted}', '{semiquoted}', '{unquoted}')), None)
    if not key or not target.netloc:
        return
    # Google web and image results use the same path and search parameter.
    google = target.hostname == 'www.google.com' and target.path == '/search'
    images = google and ('udm', '2') in fields
    store = history.ready(drain=drain)
    # Keep visited pages intact. The rowid distinguishes new searches made
    # during the very same second as Clear recent searches.
    cutoff = configfiles.state.get('general', _CLEARED, raw=True, fallback='')
    if cutoff:
        try:
            seconds, high = map(int, cutoff.split(':'))
        except ValueError:
            return
    for stamp, seq, raw in islice(store.pages.order, _HISTORY_ROWS):
        if cutoff and (-stamp < seconds or -stamp == seconds and -seq <= high):
            break
        if target.netloc not in raw:
            continue
        url = urlsplit(raw)
        if (url.scheme == target.scheme and url.netloc == target.netloc
                and (url.path or '/') == (target.path or '/')):
            params = parse_qsl(url.query)
            if google and images != (('udm', '2') in params or ('tbm', 'isch') in params):
                continue
            for name, term in params:
                if name == key:
                    yield term


class Catalog:
    def __init__(self, window, library):
        self.library = library
        self.window = window
        self._refinement = None

    @staticmethod
    def clear_recent():
        # Every non-private command editor holds the same list. Preserve its
        # identity and leave unrelated commands, quickmarks and URLs untouched.
        history = objreg.get('command-history')
        settings = config.val
        engines = settings.url.searchengines
        quickmarks = objreg.get('quickmark-manager').marks
        kept = [line for line in history.data if not _search_command(line, engines, quickmarks, settings)]
        # The last regular window may have closed before exit cleanup runs.
        db = webhistory.web_history.database
        try:
            high = db.query('SELECT COALESCE(max(rowid), 0) FROM CompletionHistory').run().value()
        except sql.KnownError as error:
            raise ValueError(error.text()) from error
        if len(kept) != len(history.data):
            original = history.data
            history.data = kept
            try:
                history.save()
            finally:
                history.data = original
            original[:] = kept
            for window in objreg.window_registry.values():
                if not window.is_private:
                    window.status.cmd.history.stop()
            history.changed.emit()
        configfiles.state['general'][_CLEARED] = f'{int(time.time())}:{high}'
        objreg.get('save-manager').save('state-config', force=True)

    @staticmethod
    def uses_history(scope):
        return scope == 'history' or (scope in ('all', 'tabs', 'bookmarks') and
                                      config.val.malgarin.suggest_history)

    def _sources(self, scope):
        marks = self.library.marks
        if scope == 'quickmarks':
            return (next(source for source in marks if source.kind == 'quickmark'),)
        if scope == 'all':
            settings = config.val.malgarin
            return tuple(m for m in marks if (settings.suggest_bookmarks if m.kind == 'bookmark'
                                              else settings.suggest_quickmarks))
        return marks if scope == 'bookmarks' else ()

    def large(self, scope, use_history):
        if use_history and not self.window.is_private and scope in ('all', 'history') and self.uses_history(scope):
            if self.library.history.pages.index.background:
                return True
        return any(m.index.background for m in self._sources(scope))

    def pages(self, query, scope, *, use_history=True, receive=None):
        library = self.library
        store = None
        if use_history and not self.window.is_private and self.uses_history(scope):
            store = library.history.ready(drain=receive is None)
        marks = self._sources(scope)
        for source in marks:
            source.sync()
        history = store if scope in ('history', 'all') else None
        text = query.strip()
        if history is None or not text:
            self._refinement = None
        if not text:
            # The overview uses native ordering, never the worker's postings.
            saved = ((m.kind, 0, m.docs[key]) for m in marks for key in reversed(m.order) if key in m.docs)
            pages = self._combine(scope, store, Query(''), saved, _newest(history) if history else ())
        else:
            sources = [m for m in marks if m.docs]
            worker = library.worker
            remote = [(m.kind, m.index, m.order) for m in sources if worker.background(m.index)]
            index = history.pages.index if history else None

            def complete(result):
                query, found, visits = result
                # Resolve small sources on Qt only for the winning edit. Keep
                # native bookmark/quickmark precedence regardless of ownership.
                saved = []
                for m in sources:
                    rows = found.get(m.kind)
                    if rows is None:
                        rows = _saved(query, m.index, m.order)
                    saved.extend((m.kind, rank, doc) for rank, doc in rows)
                if visits is None and index is not None:
                    visits = _history(query, index, history.now)
                pages = self._combine(scope, store, query, saved, visits or ())
                self._refinement = query.refinement
                return pages

            ranked = index if index is not None and worker.background(index) else None
            if remote or ranked is not None:
                lookup = partial(_lookup, text, remote, ranked, history.now if history else 0, self._refinement)

                def inexpensive():
                    return not remote and ranked.inexpensive(text, _HISTORY_ROWS)

                if receive is not None:
                    return worker.search(lookup, lambda result: receive(complete(result)), inexpensive)
                return complete(worker.search(lookup, None, inexpensive))
            pages = complete((Query(text, previous=self._refinement), {}, None))
        if receive is None:
            return pages
        receive(pages)
        return None

    def _combine(self, scope, store, query, saved, visits):
        if scope == 'history':
            return [page for _, page in visits]
        activity = store if query.text else None
        priority = 'relevance'
        limit = None
        if scope == 'all':
            priority = config.val.malgarin.result_priority
            limit = config.val.malgarin.local_result_limit or None
        sources = []
        if scope in ('tabs', 'spaces') or (scope == 'all' and config.val.malgarin.suggest_tabs):
            sources.append(_workspace(self.window, query, activity, scope, self.library.profile.ink))
        if scope in ('bookmarks', 'quickmarks', 'all'):
            sources.append(_marks(saved, activity))
        if scope == 'all' and store is not None:
            sources.append(visits)

        if query.text:
            ranked, targets = [], {}
            for score, page in chain.from_iterable(sources):
                if scope == 'all' and page.url:
                    # Keep the live tab action, but let an exact bookmark or
                    # history alias improve the same destination's placement.
                    key = _target(page.url)
                    if key in targets:
                        index = targets[key]
                        old, action = ranked[index]
                        if score[0] < old[0]:
                            ranked[index] = ((score[0], *old[1:]), action)
                        continue
                    targets[key] = len(ranked)
                ranked.append((score, page))
            # Promote a source only after deduplication: a bookmarked open tab
            # must still switch to the live tab, never open a second copy.
            if priority == 'relevance':
                ranked.sort(key=lambda item: item[0])
            else:
                ranked.sort(key=lambda item: (item[1].kind != priority, item[0]))
            return [page for _, page in islice(ranked, limit)]

        # With no query, preserve the native order within each source.
        groups, seen = [], set()
        for source in sources:
            group = []
            for _, page in source:
                if scope == 'all' and page.url:
                    key = _target(page.url)
                    if key in seen:
                        continue
                    seen.add(key)
                group.append(page)
            if scope != 'all':
                return group
            groups.append(group)
        # Resolve collisions by source priority *before* interleaving, so an
        # open tab wins even if the bookmark would otherwise appear first.
        pages = (page for row in zip_longest(*groups) for page in row if page is not None)
        if priority != 'relevance':
            pages = sorted(pages, key=lambda page: page.kind != priority)
        return list(islice(pages, limit))

    def recent(self, query, engine, *, drain=True):
        if self.window.is_private or not config.val.malgarin.suggest_recent:
            return []
        engines = config.val.url.searchengines
        if engine not in engines:
            return []
        prefix = query.strip().casefold()
        result, seen = [], {prefix}
        visits = _search_urls(engines[engine], self.library.history, drain) if self.uses_history('all') else ()
        for term in chain(_commands(self.window, engine, prefix, engines), visits):
            term = term.strip()
            folded = term.casefold()
            if (not folded.startswith(prefix) or folded in seen or not term.isprintable()
                    or ';;' in term or '{' in term or '}' in term):
                continue
            seen.add(folded)
            result.append(term)
            if len(result) == 2:
                break
        return result
