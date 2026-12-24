# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep the last removal undoable across Bookmarks tabs in one window."""
from qutebrowser.config import config
from qutebrowser.malgarin.closed import _UndoCard
from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.qt.core import QEvent, Qt


_DIRECT = Qt.FindChildOption.FindDirectChildrenOnly


class Removal(_UndoCard):
    def __init__(self, window, text, restore):
        if previous := self.current(window):
            previous.dismiss()
        super().__init__(window, text)
        self.setAccessibleName('Saved page removal')
        self.undo_button.setAccessibleName('Undo saved page removal')
        self._restore = restore
        self.undo_button.clicked.connect(self._undo)
        self.close_button.clicked.connect(self.dismiss)
        self.timer.timeout.connect(self.dismiss)
        window.tabbed_browser.shutting_down.connect(self.dismiss)
        config.instance.changed.connect(self._config_changed)
        window.installEventFilter(self)
        for card in window.findChildren(_UndoCard, options=_DIRECT):
            if card is not self:
                card.installEventFilter(self)
        self.show()
        self.reset_timer()

    @classmethod
    def current(cls, window):
        return next((card for card in window.findChildren(cls, options=_DIRECT) if card.isEnabled()), None)

    def _refresh_theme(self):
        super()._refresh_theme()
        self._icon = icon('bookmark-simple', self._profile.ink.accent)

    def _config_changed(self, option):
        if option == 'messages.timeout':
            self.reset_timer()

    def _reposition(self):
        super()._reposition()
        # Leave the native tab-close or Space-filing action clickable too.
        for card in self.parentWidget().findChildren(_UndoCard, options=_DIRECT):
            if card is not self and not card.isHidden():
                self.move(self.x(), self.y() + card.height() + 8)

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.ChildPolished:
            card = event.child()
            if card is not self and isinstance(card, _UndoCard):
                card.installEventFilter(self)
        if isinstance(watched, _UndoCard) and event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self._reposition()
        return super().eventFilter(watched, event)

    def dismiss(self):
        self._restore = None
        self.timer.stop()
        self.setEnabled(False)
        self.hide()
        self.deleteLater()

    def _undo(self):
        restore = self._restore
        if restore is not None:
            self.dismiss()
            restore()
