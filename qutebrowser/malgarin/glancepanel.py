# SPDX-License-Identifier: GPL-3.0-or-later

"""Floating chrome for a detached WebEngine tab, outside the page stack's layout."""

from qutebrowser.qt.core import QEvent, Qt, QUrl, pyqtSignal
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import (
    QBoxLayout, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from qutebrowser.config import stylesheet


def _destination(url: QUrl) -> str:
    # Never present page text, credentials or a path as the site's identity.
    scheme = url.scheme()
    host = url.host(QUrl.ComponentFormattingOption.FullyEncoded)
    if scheme == 'file' and host in ('', 'localhost'):
        return 'Local file'
    if not host:
        return f'{scheme}:' if scheme else 'No destination'
    if ':' in host:
        host = f'[{host}]'
    port = url.port()
    return f'{scheme}://{host}' + (f':{port}' if port != -1 else '')


class _Origin(QLabel):

    """Keep the domain suffix and port visible rather than a plausible prefix."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_location(self, url: QUrl) -> None:
        origin = _destination(url)
        self.setToolTip(origin)
        self.setAccessibleName(f'Destination: {origin}')
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(
            self.toolTip(), Qt.TextElideMode.ElideLeft, self.contentsRect().width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._elide()


class _Action(QPushButton):

    """The caption and keycap share a single hit target, not keyboard focus."""

    def __init__(self, parent, caption, key, signal):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(caption)
        self.setToolTip(f'{caption} ({key})')
        row = QHBoxLayout(self)
        row.setContentsMargins(7, 4, 7, 4)
        row.setSpacing(6)
        keycap = QLabel(key, self)
        keycap.setObjectName('glanceKey')
        for label in (QLabel(caption, self), keycap):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(label)
        self.clicked.connect(signal)

    def sizeHint(self):
        return self.layout().sizeHint()


class GlancePanel(QWidget):

    dismissed = pyqtSignal()
    kept = pyqtSignal()
    split_requested = pyqtSignal()

    # Register only on the header. Never restyle the live page or its children.
    STYLESHEET = '''
        #glanceHeader {
            background: {{ conf.colors.prompts.bg }};
            border: {{ conf.colors.prompts.border }};
            border-top-left-radius: 8px;
            border-top-right-radius: 8px;
        }
        QLabel {
            font: {{ conf.fonts.prompts }};
            color: {{ conf.colors.prompts.fg }};
            background: transparent;
            border: none;
        }
        #glanceTag { color: {{ conf.colors.prompts.selected.fg }}; font-weight: bold; }
        QPushButton { background: transparent; border: none; border-radius: 6px; }
        QPushButton:hover, #glanceKeep { background: {{ conf.colors.prompts.selected.bg }}; }
        QPushButton:pressed, #glanceKeep:hover { border: {{ conf.colors.prompts.border }}; }
        #glanceKey {
            color: {{ qcolor_to_qsscolor(conf.colors.tabs.odd.fg) }};
            background: {{ conf.colors.tabs.bar.bg }};
            border: {{ conf.colors.prompts.border }};
            border-radius: 4px;
            padding: 1px 4px;
        }
    '''

    def __init__(self, parent, *, from_search=False):
        super().__init__(parent)
        self.setAccessibleName('Glance')
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self._layout = QVBoxLayout(self)
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._layout.setSpacing(0)
        self._header = QFrame(self)
        self._header.setObjectName('glanceHeader')
        self._header.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._layout.addWidget(self._header)
        self._row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._header)
        self._row.setContentsMargins(12, 7, 8, 7)
        self._row.setSpacing(8)
        identity = QHBoxLayout()
        identity.setSpacing(12)
        self._tag = QLabel('Glance', self._header)
        self._tag.setObjectName('glanceTag')
        self._origin = _Origin(self._header)
        identity.addWidget(self._tag)
        identity.addWidget(self._origin, 1)
        self._row.addLayout(identity, 1)
        self._actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._actions.setSpacing(4)
        keep = _Action(self._header, 'Keep', 'Ctrl+Enter', self.kept)
        keep.setObjectName('glanceKeep')
        self._actions.addWidget(keep)
        self._actions.addWidget(_Action(self._header, 'Split', 'Alt+Enter', self.split_requested))
        dismiss = 'Back to search' if from_search else 'Dismiss'
        self._actions.addWidget(_Action(self._header, dismiss, 'Esc', self.dismissed))
        self._row.addLayout(self._actions)
        stylesheet.set_register(self._header, self.STYLESHEET)
        self._header.installEventFilter(self)
        parent.installEventFilter(self)
        self._place()

    def mount(self, tab):
        self._layout.addWidget(tab, 1)
        tab.show()

    def unmount(self, tab):
        self._layout.removeWidget(tab)

    def set_location(self, url: QUrl) -> None:
        self._origin.set_location(url)

    def _place(self):
        area = self.parentWidget().rect()
        self.setGeometry(area)
        w, h = area.width(), area.height()
        # Preserve reading width in small windows and cap it on ultrawides.
        x = max(w // 32, min(w // 9, (w - 760) // 2), (w - 1100) // 2)
        y = max(h // 20, (h - 960) // 2)
        self._layout.setContentsMargins(x, y, x, y)

    def _reflow(self):
        margins = self._row.contentsMargins()
        width = self._header.contentsRect().width() - margins.left() - margins.right()
        actions = sum(self._actions.itemAt(i).sizeHint().width()
                      for i in range(self._actions.count())) + 2 * self._actions.spacing()
        identity = self._tag.sizeHint().width() + self._origin.fontMetrics().horizontalAdvance(
            '  https://example.org')
        horizontal, vertical = QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.TopToBottom
        self._row.setDirection(horizontal if width >= actions + identity else vertical)
        self._actions.setDirection(horizontal if width >= actions else vertical)

    def eventFilter(self, watched, event):
        if watched is self._header:
            if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
                self._reflow()
        elif event.type() == QEvent.Type.Resize:
            self._place()
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(8, 13, 22, 135))

    def mousePressEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton and
                not self._layout.contentsRect().contains(event.position().toPoint())):
            self.dismissed.emit()
