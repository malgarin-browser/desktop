# SPDX-License-Identifier: GPL-3.0-or-later

"""Temporary branch scope and the full rail's bookmark, local to one window."""

from weakref import ref

from qutebrowser.qt import sip
from qutebrowser.qt.core import QEvent, QObject, Qt
from qutebrowser.qt.widgets import QApplication

from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.spaces import Space
from qutebrowser.utils import objreg, usertypes


class RailBookmark:

    """Remember one painted row and its distance from the fixed title."""

    def __init__(self, strip):
        self.page = strip.page
        self.offset = strip.rail.offset
        self.tab = self.folder = None
        self.gap = 0
        if not self.offset or not strip.bands:
            return
        seam = strip.body_rect().top() + self.offset
        for item, row in strip.bands.visible(strip.body_rect().translated(0, self.offset)):
            self.gap = row.top() - seam
            if isinstance(item, Space):
                self.folder = item
            else:
                tab = strip.browser.widget.widget(item)
                self.tab = ref(tab)
                self.folder = strip.spaces.group(tab)
            break

    def restore(self, strip):
        if not strip.bands:
            return
        if self.page != strip.page:
            strip.turn_page(min(self.page, strip.pages - 1) - strip.page)
        seam = strip.body_rect().top()
        tab = self.tab() if self.tab else None
        if tab is not None and not sip.isdeleted(tab):
            index = strip.browser.widget.indexOf(tab)
            if index in strip._cells and index not in strip.bands.tiles:
                strip.rail.spring.jump(strip._cells[index].top() - seam - self.gap)
                return
        if self.folder is not None:
            for node in self.folder.ancestors():
                if node in strip._headers:
                    gap = self.gap if self.tab is None and node is self.folder else max(0, self.gap)
                    strip.rail.spring.jump(strip._headers[node].top() - seam - gap)
                    return
        strip.rail.spring.jump(self.offset)


class FolderFocus(QObject):

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self._bookmark = None
        self._manager = modeman.instance(strip.window().win_id)
        strip.spaces.focus_changed.connect(self._change)

    def _change(self):
        strip = self.strip
        strip.reset_gesture()
        strip.follow_current = False
        if strip.spaces.focus_root is not None:
            if self._bookmark is None:
                self._bookmark = RailBookmark(strip)
                QApplication.instance().installEventFilter(self)
            strip.area._edge.switched()
            strip.reflow()
            strip.rail.spring.jump(0)
        else:
            QApplication.instance().removeEventFilter(self)
            bookmark, self._bookmark = self._bookmark, None
            strip.reflow()
            bookmark.restore(strip)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        window = self.strip.window()
        if (watched is not window.windowHandle() or self._manager.mode != usertypes.KeyMode.normal
                or event.key() != Qt.Key.Key_Escape or event.modifiers() != Qt.KeyboardModifier.NoModifier
                or QApplication.activePopupWidget() is not None or self.strip.spaces.marked
                or objreg.get('malgarin-glance', scope='window', window=window.win_id).preview is not None):
            return False
        event.accept()
        if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
            self._manager.clear_keychain()
            self.strip.spaces.leave_focus()
        return True
