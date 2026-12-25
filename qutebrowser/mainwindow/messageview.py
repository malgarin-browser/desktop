# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Route native browser messages and per-window undo actions to one overlay."""

from qutebrowser.qt.core import QTimer, pyqtSlot

from qutebrowser.config import config
from qutebrowser.malgarin.notifications.cards import MessageCard, UndoCard
from qutebrowser.malgarin.notifications.stack import ToastStack
from qutebrowser.utils import message, qtutils


class MessageView(ToastStack):

    """Newest notices first, below any active one-shot actions."""

    def __init__(self, parent, profile):
        super().__init__(parent, profile)
        self._cards = []
        self._undos = {}
        self._hovered = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.clear_messages)
        parent.tabbed_browser.shutting_down.connect(self.clear_undos)
        config.instance.changed.connect(self._config_changed)

    def _reset_message_timer(self):
        timeout = config.val.messages.timeout
        if not timeout or not self._cards or self._hovered or any(card.expanded for card in self._cards):
            self._timer.stop()
            return
        # Commands can set arbitrary durations, and a stack adds reading time.
        self._timer.start(min(qtutils.MAXVALS['int'], timeout * min(5, len(self._cards))))

    def _expanded(self):
        self.update_geometry.emit()
        self._reset_message_timer()

    def _reset_timers(self):
        self._reset_message_timer()
        for card in self._undos.values():
            card.reset_timer(self._hovered)

    def enterEvent(self, event):
        self._hovered = True
        self._reset_timers()
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hovered = False
        self._reset_timers()

    def _config_changed(self, setting):
        if setting == 'messages.timeout':
            self._reset_timers()
        elif setting.startswith(('fonts.messages.', 'colors.messages.')):
            self.refresh_theme()

    @pyqtSlot(message.MessageInfo)
    def show_message(self, info: message.MessageInfo, *, retry=None) -> None:
        first_message = len(self._undos)
        for index, card in enumerate(self._cards):
            if card.info == info or (info.replace is not None and card.info.replace == info.replace):
                card.set_info(info, self._profile.ink, retry=retry)
                if index:
                    self._cards.pop(index)
                    self._cards.insert(0, card)
                    self._layout.removeWidget(card)
                    self._layout.insertWidget(first_message, card)
                break
        else:
            card = MessageCard(self._content)
            card.resized.connect(self._expanded)
            card.set_info(info, self._profile.ink, retry=retry)
            card.dismissed.connect(self._dismiss)
            self._cards.insert(0, card)
            self._layout.insertWidget(first_message, card)
            card.show()
        self._show_stack()
        self._reset_message_timer()

    def show_undo(self, kind, text, callback) -> UndoCard:
        self.clear_undo(kind)
        card = UndoCard(kind, text, callback, self._content, self._profile.ink)
        card.reset_timer(self._hovered)
        card.dismissed.connect(self._dismiss)
        self._layout.insertWidget(len(self._undos), card)
        self._undos[kind] = card
        card.show()
        self._show_stack()
        return card

    def undo_card(self, kind) -> UndoCard | None:
        return self._undos.get(kind)

    def clear_undo(self, kind):
        card = self.undo_card(kind)
        if card is not None:
            card.dismiss()

    @pyqtSlot()
    def clear_undos(self):
        for card in tuple(self._undos.values()):
            card.dismiss()

    def _remove(self, card):
        card.dismissed.disconnect(self._dismiss)
        self._layout.removeWidget(card)
        card.hide()
        card.deleteLater()

    def _dismiss(self, card):
        if isinstance(card, UndoCard):
            del self._undos[card.kind]
        else:
            self._cards.remove(card)
            self._reset_message_timer()
        self._remove(card)
        self._after_removal()

    def _after_removal(self):
        if self._layout.count():
            self.update_geometry.emit()
        else:
            self._hovered = False
            self.hide()

    @pyqtSlot()
    def clear_messages(self):
        """Clear ordinary messages, not independent undo actions."""
        for card in self._cards:
            self._remove(card)
        self._cards.clear()
        self._timer.stop()
        self._after_removal()
