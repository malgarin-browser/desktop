# SPDX-License-Identifier: GPL-3.0-or-later

"""Own the active search, its asynchronous results and the originating tab."""

from qutebrowser.qt.core import QEvent, QTime, QTimer, QUrl, Qt, pyqtSignal

from qutebrowser.api import cmdutils
from qutebrowser.browser import urlmarks
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import tabs
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.orbit.listing import ProfileList
from qutebrowser.malgarin.pages.addresses import native_kind
from qutebrowser.malgarin.pages.router import home_page
from qutebrowser.malgarin.search import actions, answers
from qutebrowser.malgarin.search.catalog import Catalog
from qutebrowser.malgarin.search.keyboard import handle_key
from qutebrowser.malgarin.search.routing import DESTINATIONS, DESTINATION_FLAGS, is_address
from qutebrowser.malgarin.search.selectors import prefixes, take_prefix
from qutebrowser.malgarin.search.view import SearchView
from qutebrowser.malgarin.suggestions import Suggestions
from qutebrowser.malgarin.tabicons import site_icons
from qutebrowser.malgarin.veto.shield import Shield
from qutebrowser.misc import objects
from qutebrowser.utils import objreg, urlutils, usertypes


_HISTORY_FLAGS = {name: f'-{flag} ' for name, flag in DESTINATION_FLAGS.items() if name != 'private'}
_HISTORY_FLAGS['here'] = ''
_EDIT = object()


class Navigation(SearchView):

    """One window's editor; results supply literal data, never command strings."""

    _edited = pyqtSignal()

    def __init__(self, window, scope, *, edit, tab, home=False):
        current = window.tabbed_browser.widget.currentWidget()
        page = home_page(current) if current is not None else None
        # Ctrl+T can open the editor before WebEngine has even published its
        # requested URL. Ctrl+L can arrive between that and the native mount.
        self.on_home = home or page is not None
        url = None
        if current is not None and not self.on_home:
            url = current.url()
            if url.isEmpty():
                url = current.url(requested=True)
            self.on_home = native_kind(url) == 'start'
        topbar = window._tab_area.cove
        self.topbar = topbar if scope == 'all' and topbar and (self.on_home or topbar.isVisible()) else None
        super().__init__(window)
        self.active = True
        self._modes = modeman.instance(window.win_id)
        self.browser = window.tabbed_browser
        self._source_tab = current
        self.frozen = current is None or current.navigation_blocked()
        self._follow_destination = not tab
        self.destination = self._default_destination() if self._follow_destination else 'tab'
        self._show_engine('DEFAULT')
        self.scope = scope
        self._previewing = self._dirty = False
        self._fill = False
        library = self.profile.library
        self.catalog = Catalog(window, library)
        self._profiles = None
        self._worker = library.worker
        self._pending = None
        self._clock = None
        self._slow = QTimer(self)
        self._slow.setSingleShot(True)
        self._slow.timeout.connect(self._populate)
        if not self.browser.is_private:
            site_icons.changed.connect(self._engine_icon)
            library.history.invalidated.connect(self._history_changed)
        for marks in library.marks:
            marks.manager.changed.connect(self._marks_changed)
        self._warming = None
        self.online = Suggestions(self, private=window.is_private, preferences=self.profile.preferences)
        self.online.ready.connect(self._suggested)
        self._input_privacy()
        self.engine_button.clicked.connect(self._choose_engine)
        self.destination_button.clicked.connect(self._choose_destination)
        self.actions_button.clicked.connect(lambda: self._request('menu'))
        self.back_button.clicked.connect(self._back)
        self.results.clicked.connect(self._click)
        if edit and url is not None and not self.on_home:
            display = (url.scheme() + ':…' if url.scheme() in ('data', 'javascript')
                       else url.toDisplayString(QUrl.UrlFormattingOption.RemoveUserInfo))
            self.field.setText(display)
            # Select back to the start so a narrow field shows the origin, not a query or path.
            self.field.home(True)
            if scope == 'all' and url.scheme() in ('http', 'https') and url == current.url():
                self.shield_button = Shield(window, self.surface, self.profile, panel=self)
                self.shield_button.visibility_changed.connect(self.fit)
        self._edited.connect(self._flush_edit, Qt.ConnectionType.QueuedConnection)
        self.field.textEdited.connect(self.refresh)
        self.browser.current_tab_changed.connect(self._tab_changed)
        self.browser.shutting_down.connect(self.dismiss)
        self._modes.entered.connect(self._entered)
        config.instance.changed.connect(self._config_changed)
        self.profile.interface_changed.connect(self._retheme)
        if self.topbar:
            self.topbar.set_searching(True)
        self.refresh()
        if page is not None:
            page.set_searching(True)
        self.show()
        self.raise_()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.host.installEventFilter(self)
        self.field.installEventFilter(self)
        self.results.viewport().installEventFilter(self)
        self._modes.overlay_handler = self._forward

    def showEvent(self, event):
        super().showEvent(event)
        if self.shield_button is not None:
            self.host._tab_area.set_address_open(True)

    def hideEvent(self, event):
        if self.shield_button is not None:
            self.host._tab_area.set_address_open(False)
        super().hideEvent(event)

    def mount_home(self, page):
        """Join the existing editor to its newly mounted (or reloaded) Home."""
        if not self.active or self._source_tab is not page.tab:
            return False
        page.set_searching(True)
        if not self.on_home:
            self._enable_home()
            self.retheme()
            if self.scope == 'all' and not self.field.text().strip():
                self.refresh(clear=True)
        self.fit()
        if not (self.menu or self.quick or self._previewing):
            self.field.setFocus(Qt.FocusReason.OtherFocusReason)
        return True

    def _browser_shortcut(self, event):
        key, mods = event.key(), event.modifiers()
        if not mods:
            return self.on_home and key == Qt.Key.Key_F1
        if self.on_home and mods & Qt.KeyboardModifier.ControlModifier and key in (
                Qt.Key.Key_T, Qt.Key.Key_W, Qt.Key.Key_Tab, Qt.Key.Key_Backtab,
                Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            return True
        if key == Qt.Key.Key_L and mods == Qt.KeyboardModifier.ControlModifier:
            return False  # Select the current text, don't recreate the editor.
        # Settings and Keyboard shortcuts also work while editing a web address.
        if not self.on_home and not mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            return False
        from qutebrowser.malgarin.pages.base import browser_shortcut
        return browser_shortcut(event, self.host.win_id)

    def _forward(self, event):
        # The window's ModeManager sees keys before child widgets.
        if event.type() == QEvent.Type.KeyPress and self._browser_shortcut(event):
            # Release our handler before dispatching through the active keymap.
            self.dismiss()
            return self._modes.handle_event(event)
        objects.qapp.sendEvent(self.field, event)
        return True

    def _input_privacy(self):
        hint = Qt.InputMethodHint
        self.field.setInputMethodHints(hint.ImhSensitiveData | hint.ImhNoPredictiveText
                                       if self._private else hint.ImhNone)

    def _retheme(self):
        if self.active:
            self.retheme()
            self._show_engine(self.engine)
            self.fit()

    def _entered(self, mode, _win_id):
        if mode not in (usertypes.KeyMode.normal, usertypes.KeyMode.insert):
            self.dismiss()

    def _config_changed(self, name):
        if not self.active:
            return
        if name == 'malgarin.tab_bar' and self.topbar is not self.host._tab_area.cove:
            self.topbar = self.host._tab_area.cove if self.on_home and self.scope == 'all' else None
            if self.topbar and not self._previewing:
                self.topbar.set_searching(True)
            self._pressed_header = None
            self.unsetCursor()
        if name == 'malgarin.search_destination':
            if not self._follow_destination:
                return
            self.destination = self._default_destination()
        elif name in ('url.searchengines', 'malgarin.search_engines', 'malgarin.site_search', 'aliases'):
            if self.menu:
                self.menu.close()
            self._show_engine(self.engine if self.engine in config.val.url.searchengines else 'DEFAULT')
        elif not (name.startswith(('malgarin.suggest_', 'malgarin.suggestion_')) or name in (
                'malgarin.online_suggestions', 'malgarin.result_priority', 'malgarin.local_result_limit',
                'url.auto_search', 'url.open_base_url')):
            return
        # Reclassify, but never submit text that was already in the field.
        self.refresh(clear=True)

    def _tab_changed(self, tab):
        # Native index changes (pin, move, close a neighbor) also refocus
        # the web view. Only a different page should end the search.
        if tab is not self._source_tab:
            self.dismiss()
        elif self.active and not (self.menu or self.quick or self._previewing):
            self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def dismiss(self, *_):
        if not self.active:
            return
        self.active = False
        self._cancel()
        if self._modes.overlay_handler == self._forward:
            self._modes.overlay_handler = None
        self.host.removeEventFilter(self)
        self.field.removeEventFilter(self)
        self.results.viewport().removeEventFilter(self)
        if self.menu is not None:
            self.menu.close()
        self.online.cancel()
        if self.topbar and not self._previewing:
            self.topbar.set_searching(False)
            self.topbar.area._edge.release_top()
        if self.on_home and (page := home_page(self._source_tab)) is not None:
            page.set_searching(False)
        restore = self.field.hasFocus() or self.back_button.hasFocus()
        self.hide()
        if restore and not self.browser.is_shutting_down:
            self.browser.on_release_focus()
        self.deleteLater()

    def _run_action(self, name):
        quick = self.quick
        self._back()
        if self.selected() is quick.target:
            actions.perform(self, quick.target, name)

    def _set_engine(self, key):
        self._show_engine(key)
        self.scope = 'all'
        self.refresh(clear=True)

    def _default_destination(self):
        target = config.val.malgarin.search_destination
        return 'tab' if self.frozen and target == 'here' else target

    def _choose_destination(self):
        options = ((key, name, None) for key, name in DESTINATIONS.items()
                   if not (self.frozen and key == 'here') and not (self.browser.is_private and key == 'window'))
        self._menu(self.destination_button, options, self.destination, self._set_destination)

    def _set_destination(self, key):
        self._follow_destination = False
        self.destination = key
        self._input_privacy()
        self._engine_icon()
        self.refresh(clear=True)

    def _filter(self, scope):
        if scope == 'commands':
            # Only explicit user input may cross into command mode. Never
            # promote a pasted query or suggestion into executable text.
            self.dismiss()
            self.host.status.cmd.cmd_set_text(':')
            return
        self.scope = scope
        self.refresh(clear=True)

    def _loaded(self):
        self._warming = None
        # A late startup index must not move an active selection or click.
        if (self.active and self.destination != 'private'
                and not (self.menu or self.quick or self._previewing)
                and not objects.qapp.mouseButtons() and not self.results.verticalScrollBar().value()
                and (self.selected() is None or self.scope == 'all' and self.results.currentIndex().row() == 0)):
            self.refresh()

    def _history_changed(self):
        if (self.active and self.destination != 'private'
                and self.catalog.uses_history(self.scope)):
            self.refresh(clear=True)

    def _marks_changed(self):
        if self.active and self.scope in ('all', 'bookmarks', 'quickmarks'):
            self.refresh(clear=True)

    def _cancel(self):
        if self._pending is not None:
            self._slow.stop()
            if self._pending is not _EDIT:
                self._worker.cancel(self._pending)
            self._pending = None

    def refresh(self, edit=None, *, clear=False):
        if self._previewing:
            self._dirty = True
            return
        # A bookmark/history change during Glance can rerank rows, even on a
        # worker. Restore the destination on final publication, not its index.
        self._resume = (self.selected(), self.results.verticalScrollBar().value()) if self._dirty else None
        self._dirty = False
        if self.quick:
            self._back()
        if edit is not None:
            # Consume exact selectors before coalescing edits. A paste and a
            # burst of keystrokes must both leave only the query in the field.
            if self.scope == 'all' and self.engine == 'DEFAULT' and ' ' in edit:
                token, sep, rest = edit.lstrip().partition(' ')
                if sep and take_prefix(self, token, rest):
                    clear = True
            if self._pending is _EDIT and not clear:
                return
        self._cancel()
        self._moves = 0
        self._intent = None
        self._terms = ()
        if self._clock is not None:
            self._clock.stop()
        self.online.cancel()
        if self._profiles is not None and self.scope != 'profiles':
            self._profiles.deleteLater()
            self._profiles = None
        if edit is not None and not clear and self.catalog.large(self.scope, self.destination != 'private'):
            # One wakeup per burst, before Qt's repaint. Cancel stale work
            # immediately, but classify and submit just the final field text.
            self._pending = _EDIT
            self._edited.emit()
            return
        self._search(edited=edit is not None, clear=clear)

    def _flush_edit(self):
        if self._pending is _EDIT:
            self._pending = None
            self._search(edited=True, clear=False)

    def _tick(self):
        # Only an open clock row needs a wakeup. Repaint without reranking,
        # changing selection or resubmitting the user's search.
        if self._clock is None:
            self._clock = QTimer(self)
            self._clock.setSingleShot(True)
            self._clock.setTimerType(Qt.TimerType.PreciseTimer)
            self._clock.timeout.connect(self._tick)
        else:
            self.results.viewport().update()
            self.back_button.update()
        self._clock.start(60000 - QTime.currentTime().msecsSinceStartOfDay() % 60000)

    def _search(self, *, edited, clear):
        self.query = self.field.text().strip()
        self._update_prompt()
        self.actions = []
        self.pages = []
        self._include_recent = False
        if self.scope == 'all' and not self.query and self.engine != 'DEFAULT':
            # An empty provider is not a request for Malgarin Home. Tab and
            # Space select it without navigating, even when Enter opens it.
            if config.val.url.open_base_url:
                self.actions.append(actions.Action('open', f'Open {self._engine_name} home page', 'Open ', self.engine))
                self._populate()
            else:
                self.model.replace([])
                self.fit()
            return
        if self.on_home and self.scope == 'all' and not self.query:
            # No duplicate Home action, exposed history or index warmup on launch.
            self.model.replace([])
            self.fit()
            return
        if self.scope == 'profiles':
            if self._profiles is None:
                try:
                    self._profiles = ProfileList(self, self.profile.orbit)
                except (OSError, ValueError) as error:
                    self.actions.append(actions.Action('empty', str(error)))
                else:
                    self._profiles.changed.connect(self._profile_status)
            if self._profiles is not None:
                self.actions = self._profiles.results(self.query)
            self._populate()
            return
        if self.scope == 'all' and self.engine == 'DEFAULT':
            address = self.query.lower()
            if address == 'about:profiles':
                self.actions.append(actions.Action('orbit', 'Open Orbit profiles', 'Open '))
            elif address == 'about:preference':
                self.actions.append(actions.Action('open', 'Open Appearance settings', 'Open ',
                                                   url='qute://settings/#appearance'))
            if self.actions:
                self._populate()
                return
        if (self.scope == 'all' and self.engine == 'DEFAULT' and self.query.startswith('@')
                and ' ' not in self.field.text().lstrip()):
            self.actions.extend(prefixes(self, self.query))
            if self.actions:
                # Give exact custom keys priority over longer built-ins.
                for i, item in enumerate(self.actions):
                    if item.title == self.query:
                        if i:
                            self.actions.insert(0, self.actions.pop(i))
                        break
                self._populate()
                return
        private = self._private
        history_ready = not private and self.catalog.uses_history(self.scope)
        if history_ready:
            store = self.profile.library.history
            history_ready = store.prepare()
            if not history_ready and self._warming is not store:
                # Never drain a startup scan from a keystroke. Keep the web
                # action, live tabs and saved pages available in the meantime.
                self._warming = store
                store.loaded.connect(self._loaded, Qt.ConnectionType.SingleShotConnection)
        if self.scope == 'all':
            if not self.query:
                label = 'Open home page' if self.destination == 'here' else 'Open ' + self.destination_button.text().lower()
                self.actions.append(actions.Action('open', label))
            elif self.engine == 'DEFAULT' and is_address(self.query):
                self.actions.append(actions.Action('open', 'Open ' + self.query, 'Open '))
            else:
                answer = answers.resolve(self.query) if self.engine == 'DEFAULT' else None
                if answer:
                    self.actions.append(answer)
                    if answer.zone:
                        self._tick()
                prefix = f'Search {self._engine_name} for '
                self.actions.append(actions.Action('search', f'{prefix}“{self.query}”', prefix))
                if not private:
                    self._include_recent = config.val.malgarin.suggest_recent
                    if edited and not answer and not self.query.lower().startswith((':', 'about:')):
                        self.online.request(self.query, self.engine)
        self._pending = self.catalog.pages(self.query, self.scope, use_history=history_ready, receive=self._publish)
        if self._pending is not None:
            if clear or not self.isVisible():
                # Scope, privacy and history changes must clear old rows now.
                self._populate()
            else:
                # Dispatch immediately, but don't collapse and expand the list
                # twice for work that completes within a single display frame.
                self._slow.start(16)

    def _profile_status(self):
        # A process starting or stopping must not move the selected row.
        if self._profiles is not None and self.actions:
            self.actions = self._profiles.results(self.query)
            self.model.replace(self.actions)

    def _publish(self, pages):
        self._pending = None
        self._slow.stop()
        if self.scope == 'quickmarks' and self.query in objreg.get('quickmark-manager').marks:
            # Case-sensitive aliases and URLs can tie in the folded index.
            for row, item in enumerate(pages):
                if item.mark_key == self.query:
                    if row:
                        pages.insert(0, pages.pop(row))
                    break
        self.pages = pages
        if self._include_recent:
            # Command history is Qt-owned. Don't scan it for superseded edits.
            recent = self.catalog.recent(self.query, self.engine, drain=False)
            limit = config.val.malgarin.local_result_limit
            if limit and recent:
                recent = recent[:limit]
                del pages[limit - len(recent):]
            for term in recent:
                self.actions.append(self._term('recent', term))
        self._populate(self._terms)
        if self._resume is not None:
            target, scroll = self._resume
            self._resume = None
            for row, item in enumerate(self.model.items):
                if self._same_target(item, target):
                    self.select(row)
                    self.results.verticalScrollBar().setValue(scroll)
                    self.results.scrollTo(self.results.currentIndex())
                    break
        for _ in range(abs(self._moves)):
            self._move(1 if self._moves > 0 else -1)
        if self._intent:
            intent, self._intent = self._intent, None
            actions.perform(self, self.selected(), intent)

    def _term(self, kind, text):
        prefix = text[:len(self.query)] if text.casefold().startswith(self.query.casefold()) else ''
        return actions.Action(kind, text, prefix)

    def _suggested(self, terms):
        if self.scope == 'profiles':
            return
        if self._pending is not None:
            if not self._moves and not self._intent:
                self._terms = terms
            return
        # Never retarget a pending click or move the result under the user's finger.
        if not self.active or self.quick or self._previewing or (terms and (
                self.results.currentIndex().row() != 0 or objects.qapp.mouseButtons()
                or self.results.verticalScrollBar().value())):
            return
        self._populate(terms)

    def _populate(self, terms=()):
        rows = self.actions.copy()
        if terms:
            seen = {self.query.casefold(), *(a.title.casefold() for a in self.actions)}
            for term in terms:
                if term.casefold() not in seen:
                    seen.add(term.casefold())
                    rows.append(self._term('suggestion', term))
        rows.extend(self.pages)
        if not rows:
            empty = 'No matches' if self.query else 'Nothing here yet'
            if self._pending is not None:
                empty = 'Searching…'
            if self.scope == 'history' and (self.browser.is_private or self.destination == 'private'):
                empty = 'History is unavailable in private windows'
            elif self.scope == 'spaces' and not self.query:
                empty = 'No Spaces or pinned tabs yet'
            elif self.scope == 'quickmarks' and not self.query:
                empty = 'Press m on a page to save a quickmark'
            rows.append(actions.Action('empty', empty))
        self.model.replace(rows)
        self.fit()
        if self.results.verticalScrollBar().value():
            self.results.scrollToTop()
        if rows[0].kind != 'empty' and self.results.currentIndex().row() != 0:
            self.select(0)
        else:
            self.place_actions()

    def _move(self, delta):
        items = self.model.items
        index = self.results.currentIndex().row()
        if index < 0:
            return
        index = (index + delta) % len(items)
        self.select(index)

    def _click(self, index):
        if self._pending is not None:
            return
        if self.quick:
            self._run_action(self.quick.names[index.row()])
            return
        item = self.model.items[index.row()]
        if item.kind in ('recent', 'suggestion') and self._fill:
            self.field.setText(item.title)
            self.refresh()
            return
        actions.perform(self, item, 'accept')

    def _request(self, name):
        self._flush_edit()
        if self._pending is None:
            actions.perform(self, self.selected(), name)
        elif name not in ('close', 'toggle_pin'):
            # Never queue a mutation for a not-yet-visible tab. Resolve other
            # shortcuts after any pending moves, just like an ordinary Enter.
            if not self._moves and self.actions and name != 'menu':
                actions.perform(self, self.actions[0], name)
            else:
                self._intent = name

    def _search_term(self, item):
        if item.kind in ('search', 'answer'):
            return self.query
        if item.kind in ('suggestion', 'recent'):
            return item.title
        return None

    def _resolve(self, item):
        if (term := self._search_term(item)) is not None:
            # A completion is a literal search, even if it looks like a URL,
            # command separator, variable, quickmark or another engine token.
            return urlutils.fuzzy_url(f'{self.engine} {term}', force_search=True)
        if item.kind == 'open':
            if item.url:
                return QUrl(item.url)
            if item.home:
                # Resolve the configured engine key, not its display alias.
                return urlutils.fuzzy_url(item.home, force_search=True)
            if not self.query:
                return config.val.url.default_page
            marks = objreg.get('quickmark-manager')
            if self.query in marks.marks:
                try:
                    return marks.get(self.query)
                except urlmarks.Error as exc:
                    raise cmdutils.CommandError(str(exc)) from exc
            return urlutils.fuzzy_url(self.query)
        return QUrl(item.url)

    def _target_url(self, item):
        url = self._resolve(item)
        if not tabs.destination_allowed(url):
            raise cmdutils.CommandError('Enter a web address without credentials, a local file or a browser page.')
        return url

    @staticmethod
    def _same_target(item, target):
        if item.kind != target.kind:
            return False
        if item.kind in ('tab', 'bookmark', 'quickmark', 'history'):
            return item.url == target.url and item.tab is target.tab and item.mark_key == target.mark_key
        return item == target

    def _preview(self, item):
        target = self._target_url(item)
        glance = self.host.findChild(Glance)
        # Validate and acquire the preview before hiding a usable search. A
        # failed launch or an older preview's cancellation is not a return.
        glance.open(self._source_tab, target, from_search=True)
        self._previewing = True
        self.online.cancel()
        self.hide()
        if self.topbar:
            self.topbar.set_searching(False)
        glance.finished.connect(self._preview_finished, Qt.ConnectionType.SingleShotConnection)

    def _preview_finished(self, dismissed):
        if not self.active:
            return
        if not dismissed or self.browser.is_shutting_down:
            self.dismiss()
            return
        self._previewing = False
        if self.topbar:
            self.topbar.set_searching(True)
        if self._dirty:
            self.refresh(clear=True)
        self.fit()
        self.show()
        self.raise_()
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)
        self._modes.overlay_handler = self._forward

    def _accept(self, item, *, destination):
        target = self._target_url(item)
        if (term := self._search_term(item)) is not None:
            if (not self.browser.is_private and destination != 'private' and
                    not term.startswith('-') and not any(s in term for s in (';;', '{', '}', '\n', '\r'))):
                selector = '' if self.engine == 'DEFAULT' else self.engine + ' '
                self.host.status.cmd.history.append(f':open {_HISTORY_FLAGS[destination]}{selector}{term}')
        self.dismiss()
        flags = {} if destination == 'here' else {destination: True}
        self.host._command_dispatcher.openurl(target, **flags)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.host:
            if kind == QEvent.Type.Resize:
                self.fit()
            elif kind == QEvent.Type.WindowActivate and self._profiles is not None:
                self._profiles.refresh()
            # Closing a Qt popup can deactivate its parent briefly, even after
            # aboutToHide. Only a real hide ends this window's editing session.
            elif kind == QEvent.Type.Hide:
                self.dismiss()
        elif kind == QEvent.Type.Resize and watched is self.results.viewport():
            self.place_actions()
        elif kind == QEvent.Type.MouseButtonPress and watched is self.results.viewport():
            if self._pending is not None:
                return True
            self._fill = event.position().x() >= watched.width() - 48
        elif kind == QEvent.Type.KeyPress and watched is self.field:
            return handle_key(self, event)
        return False
