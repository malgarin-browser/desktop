# SPDX-License-Identifier: GPL-3.0-or-later

"""Mount qutebrowser's one command line and completion tree in the shared palette."""

from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import typography
from qutebrowser.malgarin.search.surface import Palette
from qutebrowser.malgarin.tabicons import site_icons
from qutebrowser.qt.core import QEvent, QTimer, Qt
from qutebrowser.qt.widgets import QLabel
from qutebrowser.utils import objreg

from .badge import EngineBadge, set_ghost
from .completions import command_widths
from .delegate import CompletionDelegate
from .lens import FindLens
from .routing import SHORT_CHIPS, preview_route, provider_for, search_icon


class CommandPalette(Palette):
    """One window-owned surface for native command completion and Find."""

    def __init__(self, window):
        super().__init__(window)
        self.ghost = None
        self.hide()
        self.scope = 'commands'
        self.field = cmd = window.status.cmd
        self.results = view = window._completion
        self._route = ('', '')
        self._route_text = ''
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.fit)
        cmd.panel = view.panel = self
        cmd.setObjectName('navigation-input')
        cmd.setParent(self.surface)
        cmd.setStyleSheet('')
        cmd.setFrame(False)
        cmd.show()
        view.setParent(self.surface)
        view.setAccessibleName('Command completions')
        view.header().setMinimumSectionSize(0)
        view.setAlternatingRowColors(False)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setMouseTracking(True)
        view.setCursor(Qt.CursorShape.PointingHandCursor)
        view.setVerticalScrollMode(view.ScrollMode.ScrollPerPixel)
        view.hide()
        old_delegate = view.itemDelegate()
        view._delegate = CompletionDelegate(view)
        view.setItemDelegate(view._delegate)
        old_delegate.deleteLater()
        view.doubleClicked.connect(view.accept_click)
        self._completer = view.completer
        # A queued alias refresh needs the current tab, which no longer exists
        # once the browser starts tearing down its window registry.
        window.tabbed_browser.shutting_down.connect(self._completer._timer.stop)

        self._engine = QLabel(self.surface)
        self._engine.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._engine_icon = QLabel(self._engine)
        self._engine_icon.setGeometry(8, 7, 18, 18)
        self._engine_icon.hide()
        self._provider = None
        self._destination = QLabel(self.surface)
        for label in (self._engine, self._destination):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.hide()
        self._prompt = QLabel('Type a command', cmd)
        self._prompt.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._prompt.hide()
        self.ink = self.profile.ink
        cmd.badge = EngineBadge(cmd, self)
        self.lens = FindLens(self)
        self.retheme()
        cmd.show_cmd.connect(self._show_command)
        cmd.hide_cmd.connect(self._hide_command)
        cmd.textChanged.connect(self._update_route)
        view.update_geometry.connect(self.schedule)
        view.installEventFilter(self)
        cmd.installEventFilter(self)
        window.installEventFilter(self)
        window.tabbed_browser.current_tab_changed.connect(self._tab_changed)
        config.instance.changed.connect(self._config_changed)
        if not window.is_private:
            site_icons.changed.connect(self._icons_changed)
        self.profile.interface_changed.connect(self.retheme)

    def retheme(self):
        super().retheme()
        ink = self.ink
        chip_font = typography.font(14)
        for label in (self._engine, self._destination, self.lens):
            label.setFont(chip_font)
        self.lens.retheme(ink)
        self._prompt.setFont(typography.font(18))
        self.field.badge.refresh_theme(ink)
        self.results.viewport().setAutoFillBackground(False)
        self.surface.setStyleSheet(f'''
            QWidget#malgarin-surface > QLabel {{ color: {ink.text}; background: {ink.key};
                border: 1px solid {ink.rule}; border-radius: 8px; padding: 0 10px; }}
        ''')
        self._prompt.setStyleSheet(f'color: {ink.quiet}; background: transparent;')
        if self.results.model() is not None:
            self.results.doItemsLayout()
        if not self.isHidden():
            self.fit()
            if self.ghost:
                set_ghost(self.results, self.ghost)

    def _result_height(self, room):
        return 0 if self.results.isHidden() else min(room, self.results.sizeHint().height())

    def _trailing(self):
        if self.scope == 'find':
            return self.lens.sync(self.width())
        return self._route

    def _place_controls(self, w, small):
        start = 48 if small else 58
        end = w - (12 if small else 22)
        if self.scope == 'find':
            self._engine.hide()
            self._destination.hide()
            if not self.lens.isHidden():
                width = self.lens.sizeHint().width()
                end -= width
                self.lens.setGeometry(end, self.cy - 16, width, 32)
            return start, end
        self.lens.hide()
        for label, text in ((self._destination, self._route[1]), (self._engine, self._route[0])):
            short = SHORT_CHIPS.get(text, text) if small else text
            label.setText(label.fontMetrics().elidedText(short, Qt.TextElideMode.ElideRight, min(140, w // 4)))
            width = label.sizeHint().width()
            visible = bool(text) and end - width > (180 if small else 300)
            label.setVisible(visible)
            if visible:
                end -= width
                label.setGeometry(end, self.cy - 16, width, 32)
                end -= 6
        return start, end

    def fit(self):
        super().fit()
        left = self.field.fontMetrics().horizontalAdvance(':') + 10
        self._prompt.setGeometry(left, 0, max(0, self.field.width() - left), self.field.height())

    def _icons_changed(self):
        if self.isHidden():
            return
        self.results.viewport().update()
        if self._provider:
            self._show_provider_icon()
            badge = self.field.badge
            badge._layout_key = None
            badge.position_badge()

    def _show_provider_icon(self):
        icon = search_icon(self._provider, private=self.host.is_private)
        self._engine_icon.setPixmap(icon.pixmap(18, 18))

    def _config_changed(self, setting):
        if setting in ('aliases', 'url.searchengines', 'malgarin.search_engines', 'malgarin.site_search'):
            self.field.badge.sync()
            # Native completion caches by text *before* the current token.
            # Invalidate only command/URL matches, not unrelated live pickers.
            completer = self._completer
            before = completer._last_before_cursor
            if before is not None and (not before or before[0] == 'open'):
                completer._last_before_cursor = None
                if not self.isHidden() and self.results._active and not self.host.tabbed_browser.is_shutting_down:
                    completer._timer.start(0)
        elif setting not in ('url.auto_search', 'url.open_base_url', 'tabs.pinned.frozen'):
            return
        self._update_route()

    def _tab_changed(self):
        # Find belongs to the page we left. Don't leave a stale preview or
        # command mode intercepting keys after its tab has closed.
        if self.scope == 'find' and not self.isHidden():
            self.dismiss()
        else:
            self._update_route()

    def _update_route(self, *_args):
        self._route_text = self.field.text()
        self._prompt.setVisible(self._route_text == ':')
        self.scope = 'find' if self.field.prefix() in ('/', '?') else 'commands'
        self.field.setAccessibleName('Find on page' if self.scope == 'find' else 'Run a command')
        key, destination = preview_route(self._route_text, self.host.tabbed_browser.widget.currentWidget())
        provider = provider_for(key) if key else None
        if provider != self._provider:
            self._provider = provider
            self._engine.setIndent(22 if provider else 0)
            self._engine_icon.setVisible(provider is not None)
            if provider:
                self._show_provider_icon()
        name = provider.name if provider else ''
        self._route = name, destination
        self._engine.setAccessibleName(self._route[0])
        self._destination.setAccessibleName(self._route[1])
        self.schedule()

    def _filter(self, scope):
        if scope != 'commands':
            controller = objreg.get('malgarin-window', scope='window', window=self.host.win_id)
            controller.navigate(scope)

    def _show_command(self):
        set_ghost(self.results)
        # Native completion blocks textChanged, then emits show_cmd.
        if self._route_text != self.field.text():
            self._update_route()
            self.field.badge.sync()
        self.fit()
        self.show()
        self.raise_()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.schedule()

    def _hide_command(self):
        if self.isHidden():
            return
        set_ghost(self.results)
        self._completer._last_before_cursor = None
        self._timer.stop()
        self.hide()
        self._layout_key = None

    def dismiss(self):
        modeman.instance(self.host.win_id).mode_leave()

    def schedule(self, *_args):
        if not self.isHidden() and not self._timer.isActive():
            self._timer.start(0)

    def eventFilter(self, watched, event):
        if watched is self.field and event.type() == QEvent.Type.KeyPress:
            if self.scope == 'find':
                mods = event.modifiers()
                if event.key() == Qt.Key.Key_F3 and mods in (Qt.KeyboardModifier.NoModifier,
                                                            Qt.KeyboardModifier.ShiftModifier):
                    self.lens.navigate(mods == Qt.KeyboardModifier.ShiftModifier)
                    return True
                return False
            return not self.isHidden() and self.scope_key(event)
        if watched is self.field and event.type() == QEvent.Type.InputMethod:
            self._prompt.setVisible(self.field.text() == ':' and not event.preeditString())
        if watched is self.host and event.type() == QEvent.Type.Resize:
            self.schedule()
        elif watched is self.results and event.type() == QEvent.Type.Resize and self.results.show_commands:
            self.results.model().column_widths = command_widths(self.results.width())
        elif watched is self.results and event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self.schedule()
        return False

    def mouseReleaseEvent(self, event):
        if not self.surface.geometry().contains(event.position().toPoint()):
            self.dismiss()
