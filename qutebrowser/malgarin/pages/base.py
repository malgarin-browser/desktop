# SPDX-License-Identifier: GPL-3.0-or-later

"""Common shell for tab-local Malgarin surfaces."""
from copy import copy

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput import keyutils, modeman
from qutebrowser.malgarin import tabs
from qutebrowser.malgarin.cove.popup import PopupMenu
from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.search.branding import site_logo
from qutebrowser.malgarin.tabicons import site_icons
from qutebrowser.malgarin.typography import font
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, QUrl
from qutebrowser.qt.gui import QColor, QFont, QFontMetrics, QPainter, QPen
from qutebrowser.qt.widgets import QAbstractButton, QLineEdit, QWidget
from qutebrowser.utils import message, objreg, usertypes

from .addresses import BROWSER_PAGES, HOME_TITLE, HOME_URL, safe_url
from .shared.artwork import logo
from .shared.widgets import Sheet

_KEY, _MOD, _EVENT = Qt.Key, Qt.KeyboardModifier, QEvent.Type
_ALIGN = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
_WORDMARK = 'Malgarin'
_BROWSER_SHORTCUTS = ('malgarin --edit', 'open -t qute://settings/', 'open -t qute://bindings/')


def browser_shortcut(event, win_id):
    """Pass configured browser shortcuts through focused search fields, not literal text."""
    modified = event.modifiers() & (_MOD.ControlModifier | _MOD.MetaModifier)
    if not modified and event.text():
        return False
    try:
        seq = keyutils.KeySequence().append_event(event)
    except (keyutils.KeyParseError, keyutils.InvalidKeyError):
        return False
    command = config.key_instance.get_command(seq, modeman.instance(win_id).mode.name)
    return command == 'malgarin-help' or (bool(modified) and command in _BROWSER_SHORTCUTS)


class _HeaderButton(QAbstractButton):
    def __init__(self, page, text, glyph, destination=None):
        super().__init__(page)
        self.page, self.glyph, self.destination = page, glyph, destination
        self.setAccessibleName(text)
        self.setToolTip(text)
        self.setText(text)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.activate)

    @classmethod
    def link(cls, page, kind):
        destination = BROWSER_PAGES[kind]
        return cls(page, destination.title, destination.glyph, kind)

    def activate(self):
        if self.destination == self.page.kind == 'start':
            self.page.navigation_menu()
        elif self.destination is not None:
            if self.destination != self.page.kind:
                self.page.navigate(f'qute://{self.destination}/')
        elif self.page.kind == 'start':
            self.page.customize(self)
        else:
            self.page.appearance()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.page.ink
        active = self.destination == self.page.kind and self.destination != 'start'
        if active or self.underMouse() or self.hasFocus():
            p.setPen(QPen(QColor(ink.accent)) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink.selected if active else ink.hover))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 11, 11)
        mid = self.height() // 2
        if self.destination == 'start':
            logo().paint(p, QRect(8, mid - 16, 31, 31))
            if self.width() > 65:
                p.setPen(QColor(ink.strong))
                p.drawText(self.rect().adjusted(47, 0, 0, 0), _ALIGN, _WORDMARK)
            if self.page.kind == 'start':
                icon('caret-down', ink.label).paint(p, QRect(self.width() - 23, mid - 7, 14, 14))
        else:
            tone = ink.accent if active else ink.text if self.page.kind == 'start' else ink.label
            size = 20 if self.destination else 22
            x = 23 if self.width() > 46 else self.width() // 2
            icon(self.glyph, tone).paint(p, QRect(x - size // 2, mid - size // 2, size, size))
            if self.width() > 46:
                p.setFont(font(15, 600 if active else 500))
                p.setPen(QColor(tone))
                p.drawText(self.rect().adjusted(x + 17, 0, 0, 0), _ALIGN, self.text())
        p.end()


def page_ink(profile):
    c = copy(profile.ink)
    light = c.light
    c.bg, c.panel = ('#f7f9fc', '#ffffff') if light else ('#101620', '#1b222d')
    c.label, c.muted = ('#40536a', '#566980') if light else ('#bbc7d7', '#99a9bf')
    c.strong, c.rule = ('#101b2b', '#dfe6ee') if light else ('#f9fbfe', '#283341')
    if not c.custom:
        c.selected, c.selectededge = ('#dbf3ef', '#b6ded8') if light else ('#1b353b', '#2b5054')
    else:
        c.selectededge = c.edge
    c.key, c.edge = ('#e9eff6', '#cfd9e4') if light else ('#26303e', '#384353')
    return c


class Page(QWidget):
    def __init__(self, tab, window):
        super().__init__(tab)
        self.tab, self.host = tab, window
        self.dialog = None
        self.controller = objreg.get('malgarin-window', scope='window', window=window.win_id)
        self.profile = self.controller.profile
        if not window.is_private:
            site_icons.changed.connect(self.icons_changed)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setObjectName('malgarin-' + self.kind)
        self._palette()
        title = 'Malgarin menu' if self.kind == 'start' else HOME_TITLE
        self.home = _HeaderButton(self, title, None, 'start')
        self.history_button = _HeaderButton.link(self, 'history')
        self.bookmarks_button = _HeaderButton.link(self, 'bookmarks')
        if self.kind == 'start':
            self.options = _HeaderButton(self, f'Customize {HOME_TITLE}', 'sliders-horizontal')
        else:
            self.options = _HeaderButton(self, 'Malgarin appearance', 'circle-half')

    def _palette(self):
        self.ink = page_ink(self.profile)
        self.light = self.ink.light

    def retheme(self):
        self._palette()
        if self.dialog:
            self.dialog.retheme()
        self.update()

    @property
    def header_height(self):
        return 56 if self.width() < 690 or self.height() < 530 else 78

    def resizeEvent(self, event):
        self._layout_header()
        if self.dialog:
            self.dialog.setGeometry(self.rect())

    def _place_home(self, x, y, available):
        face = font(21, 600)
        face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -.65)
        self.home.setFont(face)
        caret = 18 if self.kind == 'start' else 0
        full = 47 + self.home.fontMetrics().horizontalAdvance(_WORDMARK) + 12 + caret
        self.home.setGeometry(x, y, full if available >= full else 47 + caret, 38)

    def _layout_header(self):
        w, y = self.width(), self.header_height // 2 - 19
        pad = 30 if self.header_height == 78 else 8
        wide = w >= 540
        right = w - pad - (66 if wide else 55)
        for button, width in ((self.bookmarks_button, 136), (self.history_button, 107)):
            if button.isHidden():
                continue
            width = width if wide else 40
            right -= width
            button.setGeometry(right, y, width, 38)
            right -= 8 if wide else 2
        self._place_home(pad, y, right - pad)
        self.options.setGeometry(w - pad - 32, y, 38, 38)

    def favicon(self, url):
        if isinstance(url, str):
            url = QUrl(url)
        return site_logo(url, private=self.host.is_private)

    def icons_changed(self):
        self.update()

    def _back(self):
        if self.tab.history.can_go_back():
            self.tab.history.back()
        else:
            self.navigate(HOME_URL)

    def navigate(self, value, *, new=False, background=False):
        try:
            url = safe_url(value)
        except ValueError as error:
            message.error(str(error))
            return
        if (self.kind in ('start', 'bookmarks') and not (new or background)
                and tabs.activate_saved_url(self.tab, url)):
            return
        if new or background or self.tab.navigation_blocked():
            self.host.tabbed_browser.tabopen(url, background=background)
        else:
            self.tab.load_url(url)

    def menu(self, anchor, title, glyph, items, *, wide=False):
        menu = PopupMenu(self, (glyph, title), wide=wide)
        menu.add_rows(items)
        if wide:
            # Native sizing doesn't include Malgarin's icon column or bold hover text.
            metrics = QFontMetrics(menu.bold)
            width = max(metrics.horizontalAdvance(text) for text, _, _ in menu.legends.values())
            menu.setMinimumWidth(max(menu.minimumWidth(), width + 68))
        if isinstance(anchor, QWidget):
            right = anchor.mapTo(self, QPoint()).x() > self.width() // 2
            x = min(anchor.width() - menu.sizeHint().width(), 0) if right else 0
            anchor = anchor.mapToGlobal(QPoint(x, anchor.height() + 6))
        menu.open_at(anchor)
        return menu

    def appearance(self):
        CommandRunner(self.host.win_id).run_safely('malgarin-theme')

    def edit_link(self, kind, name, url, on_save, *, adding=False):
        def save():
            text = sheet.name.text().strip()
            if not text or len(text.splitlines()) != 1 or '\0' in text:
                field = sheet.name.accessibleName().lower()
                raise ValueError(f'Enter a single-line {field}.')
            if kind == 'quickmark' and text.startswith('#'):
                raise ValueError('An alias cannot start with #.')
            on_save(text, safe_url(sheet.address.text()))
        title = ('Add ' if adding or not url else 'Edit ') + kind
        sheet = Sheet(self, title, 'Save', save)
        if kind == 'quickmark':
            hint = 'In Malgarin search, type @bookmarks followed by the alias to find this page.'
            sheet.body.addWidget(sheet.label(hint))
            sheet.name = sheet.field('Alias', name)
            sheet.name.setPlaceholderText('e.g. gh for GitHub')
            sheet.name.setAccessibleDescription(hint)
        else:
            sheet.name = sheet.field('Title' if kind == 'bookmark' else 'Name', name)
        sheet.address = sheet.field('Address', url)
        sheet.address.setPlaceholderText('https://')
        sheet.present(sheet.name)
        sheet.name.selectAll()

    def confirm(self, title, detail, on_yes, *, action='Remove'):
        sheet = Sheet(self, title, action, on_yes, danger=True)
        sheet.body.addWidget(sheet.label(detail))
        sheet.present(sheet.cancel)

    def shortcuts(self, rows):
        Sheet(self, 'Keyboard shortcuts', None, None).keys(rows)

    def showEvent(self, event):
        self.setGeometry(self.tab.rect())
        objects.qapp.installEventFilter(self)

    def hideEvent(self, event):
        objects.qapp.removeEventFilter(self)

    def _advance(self, forward, focus):
        area = self.dialog or self
        item = focus
        while True:
            item = item.nextInFocusChain() if forward else item.previousInFocusChain()
            if item is focus:
                return
            if (area.isAncestorOf(item) and item.isVisible() and item.isEnabled() and
                    item.focusPolicy() & Qt.FocusPolicy.TabFocus):
                item.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
                # Our focus chain bypasses QScrollArea.focusNextPrevChild.
                if self.dialog:
                    self.dialog.ensureWidgetVisible(item)
                return

    def _key(self, event, focus):
        key = event.key()
        mods = event.modifiers() & ~_MOD.KeypadModifier
        if key in (_KEY.Key_Tab, _KEY.Key_Backtab) and not mods & ~_MOD.ShiftModifier:
            self._advance(key == _KEY.Key_Tab and not mods, focus)
        elif not mods and key in (_KEY.Key_Return, _KEY.Key_Enter, _KEY.Key_Space) and isinstance(focus, QAbstractButton):
            if not event.isAutoRepeat():
                focus.click()
        elif self.dialog:
            if key == _KEY.Key_Escape:
                self.dialog.dismiss()
            else:
                return False
        elif self.handle_key(event):
            return True
        elif key == _KEY.Key_Escape and focus is not self:
            self.setFocus()
        else:
            return False
        return True

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.tab and kind == _EVENT.Resize:
            self.setGeometry(self.tab.rect())
        if kind not in (_EVENT.ShortcutOverride, _EVENT.KeyPress, _EVENT.KeyRelease):
            return False
        # qute sees QWindow events before widgets. Only take the active pane's
        # editor input and page shortcuts; native normal-mode bindings still work.
        if (watched is not self.host.windowHandle() or objects.qapp.activePopupWidget() or
                self.host.tabbed_browser.widget.currentWidget() is not self.tab or
                modeman.instance(self.host.win_id).mode != usertypes.KeyMode.normal or
                modeman.instance(self.host.win_id).overlay_handler is not None):
            return False
        focus = objects.qapp.focusWidget()
        if focus is None or not (self.dialog or self).isAncestorOf(focus):
            focus = self.dialog.cancel if self.dialog else self
        if kind == _EVENT.KeyPress and self._key(event, focus):
            return True
        if self.dialog or isinstance(focus, QLineEdit):
            # Resolve browser page shortcuts through the active keymap.
            # Modal editors still own their keys, including shortcut recording.
            if not self.dialog and browser_shortcut(event, self.host.win_id):
                return False
            if not self.dialog and event.modifiers() & _MOD.ControlModifier and event.key() in (
                    _KEY.Key_T, _KEY.Key_W, _KEY.Key_Tab, _KEY.Key_Backtab, _KEY.Key_PageUp, _KEY.Key_PageDown):
                return False
            objects.qapp.sendEvent(focus, event)
            return True
        return False
