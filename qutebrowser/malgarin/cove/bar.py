# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove: a content-sized horizontal view of the native tab model."""
from functools import partial

from qutebrowser.api import cmdutils
from qutebrowser.browser import browsertab
from qutebrowser.misc import objects
from qutebrowser.config import config as runtime
from qutebrowser.qt.gui import QFontMetrics, QIcon, QPixmap
from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, QTimer
from qutebrowser.qt.widgets import QToolTip, QWidget
from qutebrowser.utils import log, message, resources, usertypes

from qutebrowser.malgarin import icons, links, splitcommands, typography
from qutebrowser.malgarin.orbit.launcher import terminal_command
from qutebrowser.malgarin.pages.addresses import HOME_TITLE, HOME_URL, native_kind
from qutebrowser.malgarin.sidebar.labels import tab_logo
from qutebrowser.malgarin.tabs import tab_title, tab_url
from .addresses import TabAddresses
from .buttons import HTTP_NOTE, MUTED, PLAYING, Speaker, TabButton
from .controls import CloseButton, Control, MorePins, Overview
from .inset import PageInset
from .model import breadcrumb, is_sleeping, live
from .popup import PopupMenu
from .motion import StripMotion
from .overflow import Overflow
from .strip import Strip
from .tray import TopTray


_PAGES = {
    'start': (HOME_TITLE, 'house'),
    'tabs': ('Open tabs', 'browsers'),
    'history': ('History', 'clock-counter-clockwise'),
    'bookmarks': ('Bookmarks', 'bookmark-simple'),
    'settings': ('Settings', 'gear-six'),
    'bindings': ('Keyboard shortcuts', 'keyboard'),
    'help': ('Malgarin Help', 'book-open'),
    'version': ('About Malgarin', 'info'),
}


class _TabMenu(PopupMenu):
    """Keep the target recognizable even when its strip label is just an icon."""
    def __init__(self, bar, tab):
        url = tab_url(tab)
        site = bar._address_label(tab, url)
        title = ' '.join(bar.tab_title(tab).split())
        if title.startswith(url.scheme() + ':'):
            title = site if url.scheme() != 'qute' else 'Browser page'
        logo = bar.tab_icon(tab)
        super().__init__(bar, ('globe-simple' if logo.isNull() else logo, title), wide=True, compact=True)
        self.setContentsMargins(0, 19, 0, 9)
        details = []
        if url.scheme() in ('http', 'https') and site != title:
            details.append(site)
        if is_sleeping(tab):
            details.append('Sleeping')
        if tab.data.pinned:
            details.append(breadcrumb(bar.spaces.group(tab)) or 'Pinned')
        self.detail = ' · '.join(details) or ('Current tab' if tab is bar.active else 'Background tab')
        self.setAccessibleName(f'Tab actions: {title}. {self.detail}')

    def _paint_row(self, p, ink, action, rect):
        if action is not self.header:
            return super()._paint_row(p, ink, action, rect)
        logo, title = self.heading
        y = rect.center().y() - 3
        self._icon(p, logo, y, ink.accent, rect.left())
        p.setFont(self.bold)
        self._text(p, title, y - self.key_height // 2, rect.left(), rect.right() - 9, ink.text)
        p.setFont(self.mono)
        self._text(p, self.detail, y + self.key_height // 2, rect.left(), rect.right() - 9, ink.quiet)


class TopBar(Strip):
    drag = None
    reveal_progress = 1.0

    def __init__(self, rail, sidebar):
        super().__init__(rail)
        self.setAccessibleName('Tab bar')
        self.area = sidebar.area
        self.host = sidebar.window()
        self.profile = sidebar.profile
        self.browser = sidebar.browser
        self.tabs = self.browser.widget
        self.rail = self.tabs.tab_bar()
        self.spaces = sidebar.spaces
        self.searching = False
        self.splits = self.spaces.splits
        self.run = self.area.command.emit
        self.peek = sidebar.hover.preview
        self.addresses = TabAddresses(self)
        self.show_addresses = False
        self.pin_keys = {}
        self._pins = []
        self.pin_start = self.pin_slots = 0
        self._pin_index = None
        self._strip = []
        self.count = 0
        self._sync = QTimer(self)
        self._sync.setSingleShot(True)
        self._sync.timeout.connect(self._flush)
        self._membership_dirty = True
        self._refresh_all = False
        self._changes = set()
        self.transition = StripMotion(self)
        self.overflow = Overflow(self)
        self.home = Control(self, HOME_TITLE, objects.qapp.windowIcon(), self._home)
        self.back = Control(self, 'Back', 'arrow-left', partial(self.run, 'back'))
        self.forward = Control(self, 'Forward', 'arrow-right', partial(self.run, 'forward'))
        self.reload = Control(self, 'Reload', 'arrow-clockwise', self._reload)
        self.new = Control(self, 'New tab', 'plus', partial(self.run, 'malgarin-new-tab'))
        self.close_button = CloseButton(self)
        self.bookmarks = Control(self, 'Bookmarks', 'bookmark-simple', partial(self.run, 'open -t qute://bookmarks/'))
        self.orbit = Control(self, 'Orbit profiles', 'planet', partial(self.run, 'orbit'))
        self._profile_icon()
        self.profile.orbit_identity_changed.connect(self._profile_icon)
        self.more = Control(self, 'Malgarin menu', 'dots-three', lambda: self.show_menu(self.more))
        self.overview = Overview(self, 'Search open tabs', 'browsers', lambda: self.tray.toggle())
        self.more_pins = MorePins(self)
        self.shield = sidebar.veto
        self.shield.setParent(self)
        self.shield.installEventFilter(self)
        self.shield.pressed.connect(self._dismiss_tray)
        self.tray = TopTray(self)
        self.inset = PageInset(self)
        self.browser.new_tab.connect(self._watch)
        self.browser.current_tab_changed.connect(self._selected)
        self.rail.tabMoved.connect(self._layout_changed)
        self.tabs.tab_removed.connect(self._layout_changed)
        self.spaces.changed.connect(self._layout_changed)
        self.spaces.focus_changed.connect(self._layout_changed)
        self.splits.changed.connect(self._layout_changed)
        runtime.instance.changed.connect(self._preference)
        for tab in self.browser.widgets():
            self._watch(tab)
        self.retheme()

    @property
    def active(self):
        return self.tabs.currentWidget()

    @property
    def shield_available(self):
        return bool(self.shield.state) and not self.area.address_open

    @property
    def icons_only(self):
        return runtime.val.malgarin.tab_layout == 'icon' and runtime.cache['tabs.favicons.show'] == 'always'

    def address_label(self, index):
        return self.pin_keys.get(index, f'#{index + 1}')

    def retheme(self):
        self.url_font = typography.font(12)
        self.url_height = (QFontMetrics(self.url_font, self).height() + 2
                           if runtime.val.malgarin.tab_layout == 'url' else 0)
        super().retheme()

    def _profile_icon(self):
        try:
            profile = self.profile.orbit.load().current(objects.args.basedir)
        except (OSError, ValueError) as exc:
            log.init.warning(f'Could not read Orbit profile: {exc}')
            profile = None
        planet = profile.planet if profile else 'neptune'
        pixmap = QPixmap()
        pixmap.loadFromData(resources.read_file_binary(f'malgarin/orbit/assets/planets/{planet}.png'))
        self.orbit.glyph = QIcon(pixmap)
        label = 'Orbit profiles'
        if profile:
            label += f' · {profile.name} · {terminal_command(profile.shortcut)}'
        if self.host.is_private:
            label += ' · Private window'
        self.orbit.setToolTip(label)
        self.orbit.setAccessibleName(label)
        self.orbit.update()

    def _watch(self, tab, _index=None):
        tab._widget.page().scrollPositionChanged.connect(self.inset.scrolled)
        # Shutdown precedes removeTab and deleteLater. Waiting for the
        # deferred Space layout can leave an already-deleted tab in a frame.
        tab.shutting_down.connect(self._layout_changed)
        tab.pinned_changed.connect(self._layout_changed)
        tab.icon_changed.connect(self._icons_changed)
        for signal in (tab.title_changed, tab.url_changed, tab.load_status_changed):
            signal.connect(self._tab_changed)
        for signal in (tab.audio.recently_audible_changed, tab.audio.muted_changed,
                       tab._widget.page().lifecycleStateChanged):
            signal.connect(self.schedule)
        self._layout_changed()

    def _layout_changed(self, *_):
        self._membership_dirty = True
        self.schedule()

    def _icons_changed(self):
        # Only preferences and pinning change the icon slot. New artwork
        # doesn't invalidate measured widths or the switcher's search index.
        source = self.sender()
        if not self.live(source):
            return
        for (tab, _), button in self._buttons.items():
            if tab is source:
                button.update()
        if self.tray.isVisible():
            self.tray.cards.viewport().update()
        elif self.peek.isVisible():
            self.peek.refresh_content(self.tabs.indexOf(source))

    def _tab_changed(self):
        if self._refresh_all:
            return
        tab = self.sender()
        # A hidden tab may be in the previous scroll window. Remeasure on
        # return, but don't queue a layout when nothing onscreen can change.
        self.overflow._windows.clear()
        if (not self.overflow.tight and not self.tray.isVisible()
                and (tab, False) not in self._buttons and (tab, True) not in self._buttons):
            return
        self._changes.add(tab)
        self._queue()

    def _flush(self):
        if self._refresh_all:
            self.refresh()
            return
        if self.browser.is_shutting_down:
            return
        changed, self._changes = self._changes, set()
        if self.overflow.tight or any(tab in changed for tab, _ in self._buttons):
            if self.active in changed:
                self._navigation(self.active)
            self._fit_strip()
            for (tab, _), button in self._buttons.items():
                if tab in changed:
                    button.describe()
            if self.peek.isVisible():
                self.peek.refresh_content()
        if self.tray.isVisible():
            self.tray.content_changed()

    def _selected(self, tab):
        self.inset.reset()
        self.schedule()

    def showEvent(self, event):
        super().showEvent(event)
        self.inset.reset()

    def _preference(self, key):
        if key in ('tabs.favicons.show', 'tabs.favicons.scale', 'tabs.indicator.width',
                   'malgarin.sleep_indicator'):
            self.schedule()
        elif key == 'malgarin.background':
            self.inset.update()
        elif self.show_addresses and key in ('bindings.commands', 'bindings.default'):
            self.addresses.refresh()

    def schedule(self, *_):
        self._refresh_all = True
        self._queue()

    def _queue(self):
        if not self._sync.isActive() and self.area.cove is self:
            self._sync.start(0)

    def live(self, tab):
        return live(tab, self.tabs)

    def tab_title(self, tab):
        title = self.tabs.page_title(self.tabs.indexOf(tab))
        url = tab_url(tab)
        return 'New tab' if not title and url.isEmpty() else tab_title(title, url)

    def _address_label(self, tab, url):
        if url.scheme() in ('http', 'https'):
            return url.host() + (f':{url.port()}' if url.port() >= 0 else '')
        if url.isLocalFile():
            return url.fileName() or 'Local file'
        if url.scheme() not in ('', 'qute', 'about'):
            return url.scheme() + ':'
        return self.tab_title(tab)

    def tab_icon(self, tab):
        url = tab_url(tab)
        if url.scheme() == 'qute' and url.host() in _PAGES:
            return icons.glyph(_PAGES[url.host()][1], self.ink.accent)
        return tab_logo(tab, self.ink)

    @staticmethod
    def audio_state(tab):
        if is_sleeping(tab):
            return None
        if tab.audio.is_muted():
            return MUTED
        return PLAYING if tab.audio.is_recently_audible() else None

    def toggle_audio(self, tab, state):
        if self.live(tab) and not self.drag and self.audio_state(tab) is state:
            tab.audio.set_muted(state is PLAYING, override=True)

    def scope_title(self):
        root = self.spaces.focus_root
        return root.label if root else 'All tabs'

    def tray_tabs(self, *, pins=False):
        if pins:
            end = self.pin_start + self.pin_slots
            return [tab for i, tab in enumerate(self._pins) if not self.pin_start <= i < end]
        return [tab for tab in self.browser.widgets() if self.spaces.eligible(tab)]

    def refresh(self, *, animate=True, landed=None):
        self._sync.stop()
        self._refresh_all = False
        self._changes.clear()
        if self.browser.is_shutting_down:
            return
        if self.drag and not self.drag.valid():
            self.drag.finish()
            return
        current = self.active
        if self.show_addresses:
            self.addresses.refresh()
        if self.inset.floating and not self.inset._website(current):
            self.inset.reveal()
        changed = self._membership_dirty or current is not self.overflow.current or landed is not None
        before = self.transition.capture() if animate and changed else None
        self._project(current)
        self._navigation(current)
        self._arrange()
        for button in self._buttons.values():
            button.describe()
        if before:
            self.transition.play(before, landed)
        if self.tray.isVisible():
            self.tray.refresh()
        elif self.peek.isVisible():
            self.peek.refresh_content()

    def _project(self, current):
        # Only pins can enter/leave the strip on selection alone. Native moves,
        # opens, removals and Space edits invalidate the projection separately.
        if not self._membership_dirty and self._strip and current and not current.pending_removal:
            previous = self._strip[self._index]
            if current is previous:
                return
            if not previous.data.pinned and not current.data.pinned:
                self._index = self._strip.index(current)
                return
        self._membership_dirty = False
        self._pins.clear()
        self._pin_index = None
        self._strip.clear()
        self.count = 0
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if tab.pending_removal:
                continue
            group = self.spaces.group(tab)
            inside = self.spaces.focus_root is None or self.spaces.eligible(tab)
            if inside:
                self.count += 1
            if tab.data.pinned and group is None:
                if tab is current:
                    self._pin_index = len(self._pins)
                self._pins.append(tab)
                if tab is not current:
                    continue
            if tab is current or not tab.data.pinned or inside:
                self._strip.append(tab)
        self._index = self._strip.index(current) if current and not current.pending_removal else 0
        self.overview.setText(str(self.count) if self.count < 1000 else '999+')
        self.overview.setToolTip(f'{self.scope_title()} · {self.count} · Search open tabs')
        self.overview.setAccessibleName(self.overview.toolTip())

    def _navigation(self, current):
        self.http_warning = None
        if self._strip:
            tab = self._strip[self._index]
            url = tab_url(tab)
            self.address = self._address_label(tab, url)
            if url.scheme() == 'http':
                self.http_warning = QRect(0, 0, 24, 24)
        else:
            self.address = ''
        self.back.setEnabled(current is not None and current.history.can_go_back())
        self.forward.setEnabled(current is not None and current.history.can_go_forward())
        loading = current and current.load_status() == usertypes.LoadStatus.loading
        glyph = 'x' if loading else 'arrow-clockwise'
        if self.reload.glyph != glyph:
            self.reload.glyph = glyph
            self.reload.setAccessibleName('Stop loading' if loading else 'Reload')
            self.reload.setToolTip(self.reload.accessibleName())
            self.reload.update()

    def _reload(self):
        if self.active:
            self.run('stop' if self.active.load_status() == usertypes.LoadStatus.loading else 'reload')

    def _dismiss_tray(self):
        self.tray.dismiss()

    def activate(self, tab):
        if self.live(tab):
            self.tabs.setCurrentWidget(tab)

    def close_tab(self, tab):
        if self.live(tab):
            self.rail.tabCloseRequested.emit(self.tabs.indexOf(tab))

    def hideEvent(self, event):
        self.transition.cancel()
        self.overflow.stop()
        self.addresses.release()
        for popup in self.findChildren(PopupMenu):
            popup.close()
        self.tray.dismiss()
        self.inset.reset()
        self.peek.dismiss()
        if self.drag:
            self.drag.finish()
        super().hideEvent(event)

    def _home(self):
        if self.active is not None and native_kind(tab_url(self.active)) == 'start':
            self.run('malgarin')
        else:
            self.run(f'open -t {HOME_URL}')

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.Leave, QEvent.Type.Hide):
            if watched is self.peek.top_button:
                self.peek.dismiss()
        elif kind == QEvent.Type.Enter and isinstance(watched, (CloseButton, Speaker)):
            self.peek.dismiss()
        elif (kind == QEvent.Type.ToolTip and isinstance(watched, TabButton) and not self.drag
              and watched.warning and watched.warning.contains(event.pos())):
            QToolTip.showText(event.globalPos(), HTTP_NOTE, watched, watched.warning)
            return True
        # Qt can deliver a wheel gesture only to the child under the pointer.
        if kind == QEvent.Type.Wheel:
            self.wheelEvent(event)
            return event.isAccepted()
        return False

    def wheelEvent(self, event):
        if self.drag:
            event.accept()
            return
        angle = event.angleDelta()
        if (runtime.val.tabs.mousewheel_switching and event.pixelDelta().isNull()
                and abs(angle.y()) > abs(angle.x())):
            self.tray.dismiss()
            self.run('tab-prev' if angle.y() > 0 else 'tab-next')
        elif (not self.searching and self.overflow.limit and
              self._pods[-1].contains(self.mapFromGlobal(event.globalPosition().toPoint()))):
            self.tray.dismiss()
            self.overflow.wheel(event)
            event.accept()
        else:
            event.ignore()

    def _menu(self, anchor, title, glyph, rows, *, target=None):
        menu = PopupMenu(self, (glyph, title), compact=True)
        self._open_menu(menu, anchor, rows, target)

    def _open_menu(self, menu, anchor, rows, target=None):
        def invoke(action):
            if target is not None and not self.live(target):
                return
            try:
                if isinstance(action, str):
                    self.run(action)
                else:
                    action()
            except cmdutils.CommandError as exc:
                message.error(str(exc))

        if target is not None:
            # Popups can outlive the virtual strip button, but never its page.
            target.shutting_down.connect(menu.close)
            target.url_changed.connect(menu.close)
            target.pinned_changed.connect(menu.close)
            target._widget.page().lifecycleStateChanged.connect(menu.close)
            target.audio.muted_changed.connect(menu.close)
        menu.add_rows(rows, dispatch=invoke)
        if isinstance(anchor, QWidget):
            anchor = QPoint(anchor.mapTo(self.host, QPoint()).x(), self.mapTo(self.host, QPoint(0, self.height())).y())
        size = menu.sizeHint()
        x = max(6, min(anchor.x(), self.host.width() - size.width() - 6))
        y = max(6, min(anchor.y(), self.host.height() - size.height() - 6))
        menu.open_at(self.host.mapToGlobal(QPoint(x, y)))

    def tab_menu(self, tab, point):
        if not self.live(tab) or self.drag:
            return
        self.peek.dismiss()
        rows = []
        if tab is not self.active:
            switch = self.tray.select_card if self.tray.isVisible() else self.activate
            rows.append(('Switch to tab', 'arrow-elbow-down-left', partial(switch, tab)))
        url = tab_url(tab)
        awake = not is_sleeping(tab)
        if awake:
            rows.append(('Reload tab', 'arrow-clockwise', tab.reload, 'r'))
            if len(tab.history) and not runtime.val.tabs.tabs_are_windows:
                rows.append(('Duplicate tab', 'browsers', partial(self._duplicate, tab)))
        if url.isValid() and url.scheme() in ('http', 'https', 'file', 'qute', 'about'):
            rows.append(('Copy address', 'copy', partial(links.copy, url), 'Ctrl+C'))
            if links.has_original(url):
                rows.append(('Copy original link', 'link-simple', partial(links.copy, url, original=True)))
        rows.append(None)
        pinned = tab.data.pinned
        split = self.splits.group_partner(tab) is not None
        label = ('Unpin ' if pinned else 'Pin ') + ('split' if split else 'tab')
        rows.append((label, 'push-pin', partial(self.spaces.set_pinned, tab, not pinned)))
        move = ('Move ' if pinned else 'Pin ') + ('split ' if split else '') + 'to Space'
        rows.append((move + '…', 'folder-simple', partial(self._space_menu, tab, point, move)))
        if awake and (url.scheme() in ('http', 'https', 'file') or self.audio_state(tab)):
            muted = tab.audio.is_muted()
            rows.append(('Unmute tab' if muted else 'Mute tab', 'speaker-high' if muted else 'speaker-slash',
                         partial(tab.audio.set_muted, not muted, override=True)))
        rows.extend((None, ('Close tab', 'x', partial(self.close_tab, tab), 'Ctrl+W')))
        self._open_menu(_TabMenu(self, tab), point, rows, tab)

    def _duplicate(self, tab):
        # Like :tab-clone, serialize history before opening an empty native tab.
        # Keep the copy unpinned and never switch to the source, even briefly.
        try:
            history = tab.history.private_api.serialize()
        except browsertab.WebTabError as exc:
            raise cmdutils.CommandError(str(exc)) from exc
        after = self.splits.pair(tab).right if self.splits.group_partner(tab) is not None else tab
        copy = self.browser.tabopen(background=True, idx=self.tabs.indexOf(after) + 1)
        try:
            copy.history.private_api.deserialize(history)
        except OSError as exc:
            self.browser.close_tab(copy, add_undo=False)
            raise cmdutils.CommandError('Could not duplicate this tab’s history.') from exc
        copy.zoom.set_factor(tab.zoom.factor())

    def _space_menu(self, tab, point, title):
        current = self.spaces.group(tab)
        items = []
        for space in self.spaces.walk():
            if space is not current:
                items.append((breadcrumb(space), 'folder-simple', partial(self.spaces.file, (tab,), space)))
        if current:
            items.append(('Remove from Space', 'folder-open', partial(self.spaces.file, (tab,), None)))
        if items:
            items.append(None)
        items.append(('New Space…', 'plus', partial(self._new_space, tab)))
        self._menu(point, title, 'folder-simple', items, target=tab)

    def _new_space(self, tab):
        def create(name):
            if not self.live(tab):
                return
            try:
                self.spaces.create(name)
                self.spaces.file((tab,), self.spaces.find(name))
            except cmdutils.CommandError as exc:
                message.error(str(exc))

        self.tray.dismiss()
        message.ask_async('New Space', usertypes.PromptMode.text, create, text='Space name',
                          abort_on=(tab.shutting_down, self.destroyed))

    def _focus(self, space):
        if space is None:
            self.spaces.leave_focus()
        elif space in self.spaces.walk():
            self.spaces.focus_folder(space)
        self.refresh()
        if self.tray.isVisible() and self.tray.search.text():
            self.tray.search.setFocus(Qt.FocusReason.PopupFocusReason)
        if not self.tray.isVisible():
            self.tray.toggle()

    def show_spaces(self, anchor):
        rows = [('All tabs', 'browsers', partial(self._focus, None))]
        for space in self.spaces.walk():
            glyph = 'check-circle' if space is self.spaces.focus_root else 'folder-simple'
            rows.append((breadcrumb(space), glyph, partial(self._focus, space)))
        rows.extend([None, ('Create Space…', 'plus', 'cmd-set-text -s :space-create'),
                     ('Add current tab…', 'arrow-square-out', 'cmd-set-text -s :space-add')])
        self._menu(anchor.mapTo(self.host, QPoint(0, anchor.height() + 4)), 'Spaces', 'folder-open', rows)

    def show_menu(self, anchor):
        def destination(kind, command=None):
            return (*_PAGES[kind], command or f'open -t qute://{kind}/')

        def split():
            self.tray.dismiss()
            splitcommands.show_menu(self.host, anchor.mapToGlobal(anchor.rect().bottomLeft()))

        rows = [destination('tabs'),
                ('Spaces', 'folder-simple', partial(self.show_spaces, self.overview)),
                ('Split view', 'columns', split),
                destination('history'),
                ('Downloads', 'download-simple', 'download-toggle')]
        if self._pins and self.more_pins.isHidden() and not self.pin_slots:
            rows.insert(0, ('Pinned tabs', 'push-pin', lambda: self.tray.toggle(pins=True)))
        if self.inset.floating:
            rows.insert(0, ('Show page header', 'arrow-up', self.inset.reveal))
        for button in (self.back, self.forward, self.reload, self.new, self.home, self.bookmarks, self.orbit):
            if button.isHidden() and button.isEnabled():
                glyph = 'house' if button is self.home else 'planet' if button is self.orbit else button.glyph
                rows.append((button.accessibleName(), glyph, button.click))
        rows.extend([None, ('Switch to Sidebar', 'sidebar-simple', 'malgarin-layout sidebar'),
                     destination('settings'), destination('bindings'), destination('help', 'malgarin-help'),
                     destination('version')])
        self._menu(anchor, 'Malgarin', 'squares-four-fill', rows)

    def set_searching(self, on):
        if on == self.searching or self.browser.is_shutting_down:
            return
        self.searching = on
        if on:
            self.addresses.release()
            self.peek.dismiss()
            if self.drag:
                self.drag.finish()
            self.tray.dismiss()

    def dispose(self):
        if self.drag:
            self.drag.finish(refresh=False)
        self.addresses.dispose()
        self.shield.removeEventFilter(self)
        self.shield.pressed.disconnect(self._dismiss_tray)
        self._sync.stop()
        self.transition.cancel()
        self.overflow.stop()
        self.tray.dispose()
        self.hide()
        self.inset.dispose()
        self.deleteLater()
