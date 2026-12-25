# SPDX-License-Identifier: GPL-3.0-or-later

"""Offer the downloaded PDF or reveal the viewer's own setup instructions."""
from functools import partial

from qutebrowser.malgarin.downloads import pdf
from qutebrowser.qt.gui import QColor, QPainter

from .base import Page
from .shared.recovery import RecoveryView


class PDFRecoveryPage(Page):
    kind = 'pdf'

    def __init__(self, tab, window, filename, detach):
        super().__init__(tab, window)
        self.bookmarks_button.hide()
        self.history_button.hide()
        self.detach = detach
        self.view = RecoveryView(self, 'pdf', 'PDF viewer unavailable', (
            ('Malgarin couldn’t find PDF.js to display ', filename, '.'),
            'Download the file to open it in another app.',
        ), [('Download PDF', 'download-simple', '', partial(pdf.download, self)),
            ('Set up viewer', 'book-open', '', self.show_original)])
        self.setAccessibleName(self.view.title)

    def show_original(self):
        # no_pdfjs.html already contains the correct profile path and warnings.
        self.detach()
        self.tab.setFocus()

    def handle_key(self, event):
        # Let the browser keep its reload, address edit and history bindings.
        return False

    def retheme(self):
        super().retheme()
        self.view.retheme()

    def _layout_header(self):
        height = 56 if self.width() < 690 or self.height() < 530 else 78
        w, y = self.width(), height // 2 - 19
        pad = 30 if height == 78 else 8
        self._place_home(pad, y, w - 2 * pad - (66 if w >= 540 else 55))
        self.options.setGeometry(w - pad - 32, y, 38, 38)
        self.view.setGeometry(0, height, w, max(1, self.height() - height))

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.fillRect(event.rect(), QColor(self.ink.bg))
