# SPDX-License-Identifier: GPL-3.0-or-later

"""Safe display and search projection of the in-memory browser log."""
from dataclasses import dataclass
from datetime import datetime
import logging
import re

from qutebrowser.misc import objects
from qutebrowser.utils import log


LEVELS = {logging.CRITICAL: 'Critical', logging.ERROR: 'Error', logging.WARNING: 'Warning',
           logging.INFO: 'Info', logging.DEBUG: 'Debug', log.VDEBUG_LEVEL: 'Verbose'}
_SOURCES = {
    'message': 'Messages', 'commands': 'Commands', 'shlexer': 'Commands',
    'keyboard': 'Keyboard', 'modes': 'Keyboard', 'hints': 'Keyboard',
    'webview': 'Tabs', 'webelem': 'Web pages', 'js': 'Web pages', 'url': 'Navigation',
    'network': 'Network', 'downloads': 'Downloads', 'sessions': 'Sessions',
    'config': 'Settings', 'save': 'Saved data', 'sql': 'Saved data',
    'greasemonkey': 'Extensions', 'extensions': 'Extensions', 'init': 'Startup',
    'completion': 'Suggestions', 'qt': 'Interface', 'statusbar': 'Interface',
    'mouse': 'Interface', 'prompt': 'Interface', 'procs': 'External apps',
}

# A log message can contain *anything*, including a private tab title, a pasted
# password or a site's console output. Recognize browser messages, never try to
# scrub arbitrary text with a URL regex. Even plain text uses this projection.
_PUBLIC = {
    'Quickmarks reloaded.', 'Bookmarks reloaded.', 'Quickmarks cleared.', 'Bookmarks cleared.',
    'Tab is pinned!', 'Tab is pinned! Opening in new tab.', 'System information copied',
    'Address copied', 'Command copied', 'Error code copied', 'Option name copied',
    'Malgarin version copied', 'Entry copied', 'No command given', 'No element focused!',
    'Restart qutebrowser to apply this change.', 'Current URL is invalid!',
}
_SUMMARIES = (
    ('Saved session ', 'Session saved.'), ('Saving session ', 'Saving a session.'),
    ('Loading session ', 'Restoring a session.'), ('Deleted session ', 'Session deleted.'),
    ('Failed to load session ', 'Could not restore the session.'),
    ('Could not get layouts for tab', 'Could not determine the tab layout.'),
    ('Invalid quickmark ', 'A quickmark is invalid.'), ('Removed bookmark ', 'Bookmark removed.'),
    ('Yanked ', 'Copied to the clipboard.'), ('Nothing to yank', 'Nothing to copy.'),
    ('Failed to auto-save ', 'Automatic saving failed.'), ('Could not save ', 'Could not save changes.'),
    ('Download error:', 'Download failed.'), ('Failed to create download', 'Could not start the download.'),
    ('Load error:', 'A page failed to load.'), ('Invalid URL:', 'Invalid page address.'),
    ('Non-overridable certificate error:', 'A security certificate was rejected.'),
    ('Error in startup argument ', 'A startup option was not recognized.'),
    ('Failed to load icon', 'Could not load the browser icon.'),
    ('Going to start loading:', 'Loading a page.'), ('Loading ', 'Loading a page.'),
    ('Creating new tab ', 'Opening a new tab.'), ('load status for ', 'Page loading status changed.'),
    ('Entering mode ', 'Entering a keyboard mode.'), ('Leaving mode ', 'Leaving a keyboard mode.'),
    ('Initializing ', 'Starting the browser.'), ('Init finished ', 'Browser startup completed.'),
    ('Stack for ', 'Additional context for a browser notice.'),
)
_UNKNOWN = re.compile(r'[^\s:]{1,80}: no such command(?: \(did you mean :([a-z][a-z0-9-]{0,63})\?\))?', re.I)


@dataclass(frozen=True, slots=True)
class _Event:
    time: str
    level: int
    origin: str
    title: str
    suggestion: str = ''

    @property
    def source(self):
        return _SOURCES.get(self.origin, 'Browser')

    @property
    def detail(self):
        return f'{self.title} Did you mean :{self.suggestion}?' if self.suggestion else self.title

    def line(self, plain=False):
        if plain:
            return f'{self.time} {logging.getLevelName(self.level)} {self.origin}: {self.detail}'
        return f'{self.time}  {LEVELS[self.level]} · {self.source}  {self.detail}'


def _event(record):
    # Never format arbitrary objects, exception data, or substitutions. Only
    # the logger's registered, top-level name can enter the view model.
    name = record.name.partition('.')[0]
    origin = name if name in log.LOGGER_NAMES else 'browser'
    stamp = datetime.fromtimestamp(record.created).strftime('%H:%M:%S.%f')[:-3]
    level = record.levelno
    body = record.msg if isinstance(record.msg, str) else ''
    if origin in ('message', 'commands') and (match := _UNKNOWN.fullmatch(body)):
        cmd = match[1] if match[1] in objects.commands else ''
        return _Event(stamp, level, origin, 'Command not recognized.', cmd)
    if origin == 'message' and body in _PUBLIC:
        return _Event(stamp, level, origin, body)
    if origin not in ('js', 'qt'):
        for prefix, title in _SUMMARIES:
            if body.startswith(prefix):
                return _Event(stamp, level, origin, title)
    source = _SOURCES.get(origin, 'Browser')
    if level >= logging.ERROR:
        title = f'{source} reported an error.'
    elif level == logging.WARNING:
        title = f'{source} reported a warning.'
    else:
        title = f'{source} activity.'
    return _Event(stamp, level, origin, title)


def snapshot(handler, minimum, logfilter):
    # RAMHandler's only public reader renders the complete raw log. Take
    # references under its own lock, then do projection outside the lock.
    handler.acquire()
    try:
        records = [r for r in handler._data if r.levelno >= minimum and r.levelno in LEVELS
                   and logfilter.filter(r)]
    finally:
        handler.release()
    return [_event(r) for r in records]


def matching(entries, words, level, source, reverse):
    items = []
    entries = reversed(entries) if reverse else entries
    for item in entries:
        if level and level != item.level or source and source != item.source:
            continue
        if words:
            haystack = (item.line() + ' ' + item.origin).casefold()
            if not all(word in haystack for word in words):
                continue
        items.append(item)
    return items


def description(count, total, verbose):
    if count == total:
        summary = '1 event' if count == 1 else f'{count} events'
    else:
        summary = f'{count} of {total} events'
    if verbose:
        summary += ' · Debug included'
    return f'{summary} · Current session · Redacted'
