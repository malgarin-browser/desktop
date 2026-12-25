# SPDX-License-Identifier: GPL-3.0-or-later

"""Floating chrome for a detached WebEngine tab, outside the page stack's layout."""

from qutebrowser.qt.core import QEvent, Qt, QUrl, pyqtSignal
from qutebrowser.qt.gui import QColor, QFont
from qutebrowser.qt.widgets import (
    QBoxLayout, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy,
    QVBoxLayout,
)

from qutebrowser.malgarin import palette
from qutebrowser.utils import objreg


_DEFAULT_PORTS = {'http': 80, 'https': 443, 'ws': 80, 'wss': 443, 'ftp': 21}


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
    if port != -1 and port != _DEFAULT_PORTS.get(scheme):
        host = f'{host}:{port}'
    return host if scheme in ('http', 'https') else f'{scheme}://{host}'


class _Origin(QLabel):

    """Keep the domain suffix and port visible rather than a plausible prefix."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_location(self, url: QUrl) -> None:
        origin = _destination(url)
        if origin == self.toolTip():
            return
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

    def __init__(self, parent, key, caption, key_font, signal):
        super().__init__(parent)
        self.setObjectName('malgarin-glance-action')
        self.setAccessibleName(f'{key} {caption}')
        self.setToolTip(f'{caption} ({key})')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        keycap = QLabel(key, self)
        keycap.setFont(key_font)
        keycap.setObjectName('malgarin-glance-keycap')
        label = QLabel(caption, self)
        label.setObjectName('malgarin-glance-caption')
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(6)
        for part in (keycap, label):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(part)
        self.clicked.connect(signal)

    def sizeHint(self):
        return self.layout().sizeHint()


class GlancePanel(QFrame):

    dismissed = pyqtSignal()
    kept = pyqtSignal()
    split_requested = pyqtSignal()

    def __init__(self, parent, *, from_search=False):
        # A floating child of the page stack, not one of its pages. Follow rail
        # and statusbar moves without resizing or covering the whole source.
        super().__init__(parent)
        window = parent.window()
        self._profile = objreg.get('malgarin-window', scope='window', window=window.win_id).profile
        self.setObjectName('malgarin-glance-panel')
        self.setAccessibleName('Link Glance')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        header = QFrame(self)
        header.setObjectName('malgarin-glance-header')
        header.setAccessibleName('Link Glance destination')
        title_row = QHBoxLayout(header)
        title_row.setContentsMargins(16, 10, 14, 10)
        title_row.setSpacing(12)
        key_font = QFont(window.status.cmd.font())
        key_font.setPixelSize(11)
        tag_font = QFont(key_font)
        tag_font.setWeight(QFont.Weight.DemiBold)
        tag_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        tag = QLabel('GLANCE', header)
        tag.setObjectName('malgarin-glance-tag')
        tag.setFont(tag_font)
        divider = QFrame(header)
        divider.setObjectName('malgarin-glance-divider')
        divider.setFixedSize(1, 16)
        self._origin = _Origin(header)
        self._origin.setObjectName('malgarin-glance-origin')
        title_row.addWidget(tag)
        title_row.addWidget(divider)
        title_row.addWidget(self._origin, 1)
        layout.addWidget(header)

        self._body = QVBoxLayout()
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(0)
        layout.addLayout(self._body, 1)

        footer = QFrame(self)
        footer.setObjectName('malgarin-glance-footer')
        footer.setAccessibleName('Link Glance actions')
        self._actions = QHBoxLayout(footer)
        self._actions.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._actions.setContentsMargins(8, 4, 8, 4)
        self._actions.setSpacing(6)
        self._dismiss = _Action(footer, 'Esc', 'Back to search' if from_search else 'Dismiss',
                                key_font, self.dismissed)
        self._keep = _Action(footer, 'Ctrl+Enter', 'Keep as tab', key_font, self.kept)
        self._split = _Action(footer, 'Alt+Enter', 'Split right', key_font, self.split_requested)
        self._actions.addWidget(self._dismiss)
        self._actions.addWidget(self._keep)
        self._actions.addWidget(self._split)
        layout.addWidget(footer)
        self._profile.interface_changed.connect(self.refresh_theme)
        self.refresh_theme()
        self.set_location(QUrl())
        parent.installEventFilter(self)

    def mount(self, tab):
        self._body.addWidget(tab)
        tab.show()

    def unmount(self, tab):
        """Leave the live tab with its native owner for promotion or disposal."""
        self._body.removeWidget(tab)
        tab.hide()
        tab.setParent(self.parentWidget())

    def set_location(self, url: QUrl) -> None:
        self._origin.set_location(url)

    def refresh_theme(self):
        ink = self._profile.ink
        colors = ink.native
        surface, base = colors['lighter_background'], colors['background']
        fg, muted, selection = colors['foreground'], colors['muted'], colors['selection']
        accent = ink.accent if ink.custom else colors['accent']
        dark, light = sorted(palette._luminance(QColor(c)) for c in (surface, accent))
        tag = accent if (light + .05) / (dark + .05) >= 4.5 else fg
        # Scope every selector to our chrome, never the mounted tab.
        qss = f'''
            QFrame#malgarin-glance-panel {{ background: {surface}; border: 1px solid {muted};
                                           border-radius: 8px; }}
            QFrame#malgarin-glance-header {{ border: 0; border-bottom: 1px solid {muted}; }}
            QFrame#malgarin-glance-footer {{ border: 0; border-top: 1px solid {muted}; }}
            QFrame#malgarin-glance-divider {{ background: {muted}; border: 0; }}
            QLabel#malgarin-glance-tag {{ color: {tag}; background: transparent; }}
            QLabel#malgarin-glance-origin {{ color: {fg}; background: transparent; font-weight: 600; }}
            QPushButton#malgarin-glance-action {{ background: transparent; border: 0; border-radius: 4px; }}
            QPushButton#malgarin-glance-action:hover {{ background: {selection}; }}
            QPushButton#malgarin-glance-action:pressed {{ background: {muted}; }}
            QLabel#malgarin-glance-keycap {{ color: {fg}; background: {base}; border: 1px solid {muted};
                                            border-radius: 4px; padding: 1px 5px; }}
            QLabel#malgarin-glance-caption {{ color: {fg}; background: transparent; border: 0; }}
        '''
        if qss != self.styleSheet():
            self.setStyleSheet(qss)
        self._place()

    def _place(self):
        area = self.parentWidget().contentsRect()
        w, h = area.width(), area.height()
        gap = min(16, w // 36, h // 28)
        # Leave a sliver of source in narrow windows and cap the reading
        # surface on ultrawides. At ordinary sizes use the original 68%.
        width = min(1040, w - max(2 * gap, w // 12), max(420, round(w * .68)))
        height = min(960, h - 2 * gap)
        inline = sum(b.sizeHint().width() for b in (self._dismiss, self._keep, self._split)) + 28
        self._actions.setDirection(QBoxLayout.Direction.LeftToRight if width >= inline
                                   else QBoxLayout.Direction.TopToBottom)
        self.setGeometry(area.right() + 1 - gap - width, area.y() + (h - height) // 2,
                         width, height)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and watched is self.parentWidget():
            self._place()
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        self._place()
        super().showEvent(event)
        self.raise_()
