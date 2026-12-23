# SPDX-License-Identifier: GPL-3.0-or-later

"""Keyboard navigation over one window's live tabs, Spaces and command registry."""

from qutebrowser.qt import sip
from qutebrowser.qt.core import QEvent, Qt, QTimer, QUrl

from qutebrowser.commands import argparser
from qutebrowser.completion.completer import CompletionInfo
from qutebrowser.completion.models import util
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.navigationview import NavigationView, Result
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.suggestions import Suggestions
from qutebrowser.misc import objects
from qutebrowser.utils import message, urlutils
from qutebrowser.utils.usertypes import KeyMode


_SCOPES = {
    'address': ('Address', 'Search or enter an address'),
    'tabs': ('Tabs', 'Find a tab by title, address or Space'),
    'spaces': ('Spaces', 'Find a Space by name or path'),
    'commands': ('Commands', 'Find or type a command'),
}
_ACTIONS = {'address': 'Open', 'tab': 'Switch to tab', 'space': 'Show Space',
            'command': 'Run command', 'suggestion': 'Search'}


def _address(tab):
    url = tab.url()
    if url.isEmpty():
        url = tab.url(requested=True)
    return url.toDisplayString(QUrl.UrlFormattingOption.RemoveUserInfo)


def _destination_allowed(url):
    if url.userInfo():
        return False
    if url.scheme() in ('http', 'https'):
        return bool(url.host())
    if url.isLocalFile():
        return not url.host() and url.path().startswith('/')
    if url.scheme() == 'qute':
        # Internal action endpoints such as settings writes aren't browser pages.
        pages = ('start', 'history', 'bookmarks', 'settings', 'tabs', 'bindings',
                 'version', 'gpl', 'log', 'configdiff')
        return url.host() == 'help' or (url.host() in pages and url.path() in ('', '/'))
    return url.scheme() == 'about' and url.path() == 'blank'


def _commands(host, tab):
    info = CompletionInfo(config.instance, config.key_instance, host.win_id, tab)
    for name, description, keys in util.get_cmd_completions(info, include_hidden=False, include_aliases=True):
        yield Result('command', name, name, description, keys)


def _command_matches(items, query):
    query = query.removeprefix(':')
    name, space, _ = query.partition(' ')
    if space:
        # Only an explicit command name can turn the rest of the field into arguments.
        for item in items:
            if name == item.title:
                return [Result('command', query, query, item.detail)]
    words = query.casefold().split()
    if not words:
        return items
    matches = []
    for item in items:
        searchable = f'{item.title} {item.detail}'.casefold()
        if all(word in searchable for word in words):
            matches.append(item)
    prefix = '-'.join(words)
    matches.sort(key=lambda item: (item.title != prefix, not item.title.startswith(prefix),
                                   prefix not in item.title))
    return matches


def _run_command(editor, text):
    # Use the status bar's existing history, alias expansion and single got_cmd connection.
    command = objects.commands.get(text)
    if command is not None and command.pos_args:
        try:
            command.parser.parse_args([])
        except argparser.ArgumentParserError:
            editor.cmd_set_text(':' + text + ' ')
            return
    editor.cmd_set_text(':' + text)
    editor.command_accept()


class Navigation(NavigationView):

    """Keep command execution separate from untrusted addresses and result labels."""

    def __init__(self, window, scope, *, edit, tab):
        super().__init__(window, *_SCOPES[scope])
        self.host = window
        self._scope = scope
        self._browser = window.tabbed_browser
        self._tabs = self._browser.widget
        self._source = self._tabs.currentWidget()
        self._spaces = window.findChild(Spaces)
        self._modes = modeman.instance(window.win_id)
        self._new_tab = tab
        self._online = None
        self._suggestions = []
        if scope == 'address':
            if edit and self._source is not None:
                self.field.setText(_address(self._source))
                self.field.home(True)
            if not window.is_private:
                self._online = Suggestions(window, self)
                self._online.ready.connect(self._suggested)
        self._updates = QTimer(self)
        self._updates.setSingleShot(True)
        self._updates.timeout.connect(self._rebuild)
        if scope != 'commands':
            self._spaces.changed.connect(self._schedule)
            self._tabs.tab_removed.connect(self._schedule)
            self._tabs.tabBar().tabMoved.connect(self._schedule)
            if scope != 'spaces':
                self._tabs.tab_updated.connect(self._schedule)
        self.field.textEdited.connect(self._edited)
        self.results.clicked.connect(self._clicked)
        self.results.selectionModel().currentChanged.connect(self._hint)
        self.close_button.clicked.connect(self.dismiss)
        self._browser.shutting_down.connect(self.dismiss)
        self._browser.current_tab_changed.connect(self._switched)
        self._modes.entered.connect(self._entered)
        config.instance.changed.connect(self._config_changed)
        self.host.installEventFilter(self)
        self.field.installEventFilter(self)
        self._modes.overlay_handler = self._forward
        self._rebuild()
        self.show()
        self.raise_()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _opens_tab(self):
        return self._new_tab or self._source is None or self._source.navigation_blocked()

    def _schedule(self):
        # Pinning and moving tabs can update every index in a single event turn.
        if not self.isHidden() and not self._updates.isActive():
            self._updates.start(0)

    def _rebuild(self):
        if self._scope == 'commands':
            self._items = list(_commands(self.host, self._source))
        elif self._scope == 'spaces':
            self._items = []
            for space in self._spaces.walk():
                count = self._spaces.summary(space).count
                note = '1 tab' if count == 1 else f'{count} tabs'
                self._items.append(Result('space', space, space.path, note=note))
        else:
            self._items = []
            for index in range(self._tabs.count()):
                tab = self._tabs.widget(index)
                if tab.pending_removal:
                    continue
                group = self._spaces.group(tab)
                path = group.path if group else 'Pinned' if tab.data.pinned else ''
                title = self._tabs.page_title(index)
                url = _address(tab)
                self._items.append(Result('tab', tab, title or url or 'Untitled', url if title else '', path))
        self._filter(keep=True)

    def _edited(self, text):
        self._suggestions = []
        self._filter(keep=False)
        if self._online is not None:
            self._online.request(text)

    def _suggested(self, phrases):
        self._suggestions = [Result('suggestion', text, text, note='Suggestion') for text in phrases]
        self._filter(keep=True)

    def _filter(self, *, keep):
        query = self.field.text().strip()
        if self._scope == 'commands':
            rows = _command_matches(self._items, query)
        else:
            words = query.casefold().split()
            rows = []
            if self._scope == 'address' and query:
                destination = 'New tab' if self._opens_tab() else 'Current tab'
                rows.append(Result('address', query, query, note=destination))
            if words:
                for item in self._items:
                    haystack = f'{item.title} {item.detail} {item.note}'.casefold()
                    if all(word in haystack for word in words):
                        rows.append(item)
            else:
                rows.extend(self._items)
            rows.extend(self._suggestions)
        if keep and rows and rows == self.model.rows:
            return
        current = self.selected() if keep else None
        self.model.replace(rows)
        self.results.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        if not rows:
            self.empty.setText('Create a Space with :space-create Work' if not self._items
                               and self._scope == 'spaces' else 'No matches in this window')
        self.fit()
        if current is not None:
            for index, item in enumerate(rows):
                if item.kind == current.kind and item.target == current.target:
                    self.select(index)
                    return
        if self._scope != 'commands' or query:
            self.select(0)
        self._hint()

    def _hint(self):
        item = self.selected()
        self.footer.setText(f'↑ ↓   Select       Enter   {_ACTIONS[item.kind]}' if item else '↑ ↓   Choose a command')

    def _config_changed(self, option):
        if self._online is not None and option in ('malgarin.online_suggestions', 'url.searchengines', 'url.auto_search'):
            self._online.cancel()
            self._suggested([])
        if self._scope == 'commands' and option in ('bindings.commands', 'aliases'):
            self._schedule()
        if option.startswith('fonts.'):
            self.fit()

    def _activate_space(self, space):
        if space not in self._spaces.walk():
            return
        for node in space.ancestors():
            if node.folded:
                self._spaces.toggle(node)
        for index in range(self._tabs.count()):
            tab = self._tabs.widget(index)
            group = self._spaces.group(tab)
            if not tab.pending_removal and group and space in group.ancestors():
                self._tabs.setCurrentWidget(tab)
                return
        message.info('No tabs in this Space. Use :space-add to file a tab.')

    def _open(self, item, new_tab):
        # Neither pasted data nor server replies pass through the command parser.
        try:
            if item.kind == 'suggestion':
                url = urlutils.fuzzy_url('DEFAULT ' + item.title, force_search=True)
            else:
                url = urlutils.fuzzy_url(item.title)
        except urlutils.InvalidUrlError as exc:
            message.error(str(exc))
            return
        if not _destination_allowed(url):
            message.error('Enter a web address without credentials, a local file or a browser page.')
            return
        if new_tab or self._opens_tab():
            self._browser.tabopen(url, background=False, related=False)
        else:
            self._source.load_url(url)

    def _clicked(self, index):
        self._accept(self.model.rows[index.row()])

    def _accept(self, item, *, new_tab=False):
        if item is None or self.isHidden():
            return
        self.dismiss()
        if item.kind == 'tab':
            # An index may have moved or been recycled since the last paint.
            tab = item.target
            if not sip.isdeleted(tab) and not tab.pending_removal and self._tabs.indexOf(tab) >= 0:
                self._tabs.setCurrentWidget(tab)
        elif item.kind == 'space':
            self._activate_space(item.target)
        elif item.kind == 'command':
            _run_command(self.host.status.cmd, item.target)
        else:
            self._open(item, new_tab)

    def _forward(self, event):
        # ModeManager sees QWindow keys before Qt dispatches to child widgets.
        # Keep editing local even if a background tab update moved focus.
        objects.qapp.sendEvent(self.field, event)
        return True

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.host:
            if kind == QEvent.Type.Resize:
                self.setGeometry(self.host.rect())
                self.fit()
            elif kind == QEvent.Type.Hide:
                self.dismiss()
        elif watched is self.field and kind == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.dismiss()
            elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    self._accept(self.selected(), new_tab=bool(event.modifiers() & Qt.KeyboardModifier.AltModifier))
            elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                backwards = key in (Qt.Key.Key_Up, Qt.Key.Key_Backtab) or (
                    key == Qt.Key.Key_Tab and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                row = self.results.currentIndex().row()
                self.select(max(row, 0) - 1 if backwards else row + 1)
            else:
                return False
            return True
        return False

    def _switched(self, tab):
        if tab is not self._source:
            self.dismiss()
        elif not self.isHidden():
            self.field.setFocus()

    def _entered(self, mode, win_id):
        if mode not in (KeyMode.normal, KeyMode.insert):
            self.dismiss()

    def mousePressEvent(self, event):
        self.dismiss()

    def dismiss(self):
        if self.isHidden():
            return
        self._updates.stop()
        if self._online is not None:
            self._online.cancel()
        self._modes.overlay_handler = None
        self.host.removeEventFilter(self)
        if self.field.hasFocus() and not self._browser.is_shutting_down:
            self._browser.on_release_focus()
        self.hide()
        self.deleteLater()
