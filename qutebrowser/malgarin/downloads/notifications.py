# SPDX-License-Identifier: GPL-3.0-or-later

"""Report completed saves only in the originating browser window."""
from qutebrowser.qt.core import QObject, pyqtSlot
from qutebrowser.utils import message, usertypes


class DownloadToasts(QObject):
    """Managers are shared across windows. Notify only the one that started the save."""

    def __init__(self, window):
        super().__init__(window)
        window._download_model.rowsInserted.connect(self._watch)

    def _watch(self, _parent, first, last):
        model = self.parent()._download_model
        for index in range(first, last + 1):
            item = model[index]
            if item.win_id == self.parent().win_id:
                item.finished.connect(self._finished)

    @pyqtSlot()
    def _finished(self):
        item = self.sender()
        if item.successful and item.is_file_save:
            self.parent()._messageview.show_message(message.MessageInfo(
                usertypes.MessageLevel.info, f'Download complete · {item.basename}'))
