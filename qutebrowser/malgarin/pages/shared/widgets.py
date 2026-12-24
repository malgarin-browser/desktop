# SPDX-License-Identifier: GPL-3.0-or-later

"""Native action buttons and non-blocking sheets for themed Malgarin surfaces."""
from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QFontMetrics, QPainter
from qutebrowser.qt.widgets import (
    QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .drawing import box, glyph, text
from qutebrowser.malgarin.typography import font


class Button(QAbstractButton):
    def __init__(self, page, label, icon, callback, *, dropdown=False, accent=False, flat=False):
        super().__init__(page)
        self.page, self.symbol = page, icon
        self.dropdown, self.accent, self.flat = dropdown, accent, flat
        self.setText(label)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(callback)

    def setText(self, label):
        super().setText(label)
        self.setAccessibleName(label)
        self.setToolTip(label)

    def paintEvent(self, event):
        ink = self.page.ink
        w, h = self.width(), self.height()
        active = self.hasFocus() or self.underMouse() or self.isDown()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.52)
            if active or not self.flat:
                fill = ink.selected if self.accent else ink.hover if active else ink.panel
                edge = ink.accent if self.hasFocus() else ink.selectededge if self.accent else ink.edge
                box(p, self.rect(), fill, edge, 13 if h >= 50 else 10)
            if self.isDown():
                p.translate(0, 1)
            tone = ink.accent if self.accent or active else ink.text
            if self.symbol and w < 76:
                glyph(p, self.symbol, tone, w // 2, h // 2, 21)
                return
            leading = 29 if self.symbol else 0
            trailing = 25 if self.dropdown else 0
            # Allow for fractional glyph advances before Qt elides the last word.
            span = min(QFontMetrics(font(16, 550)).horizontalAdvance(self.text()) + 2, w - leading - trailing - 16)
            x = (w - span - leading - trailing) // 2
            if self.symbol:
                glyph(p, self.symbol, tone if self.accent or active else ink.label, x + 10, h // 2, 20)
            text(p, x + leading, h // 2, span, self.text(), tone, 16, 550)
            if self.dropdown:
                glyph(p, 'caret-down', tone, w - x - 8, h // 2, 15)


class Sheet(QScrollArea):
    def __init__(self, page, title, action, accept, *, danger=False):
        super().__init__(page)
        self.page = page
        self.accept = accept
        self.danger = danger
        self.setAccessibleName(title)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setGeometry(page.rect())
        # Center the form when there's room; let short splits scroll to the buttons.
        backdrop = QWidget()
        backdrop.setObjectName('backdrop')
        outer = QVBoxLayout(backdrop)
        self.card = QFrame(backdrop)
        self.card.setObjectName('card')
        self.card.setMaximumWidth(438)
        self.card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        outer.addWidget(self.card, alignment=Qt.AlignmentFlag.AlignCenter)
        self.setWidget(backdrop)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(22, 20, 22, 21)
        layout.setSpacing(14)
        self.heading = self.label(title, 'heading')
        layout.addWidget(self.heading)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        layout.addLayout(self.body)
        self.error = self.label('', 'error')
        self.error.hide()
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel = self.button(buttons, 'Cancel' if action else 'Done', self.dismiss)
        self.submit = self.button(buttons, action, self.save) if action else None
        if self.submit:
            self.submit.setObjectName('submit')
        layout.addLayout(buttons)

    def label(self, text, name=''):
        label = QLabel(self.card)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setObjectName(name)
        label.setText(text)
        return label

    def button(self, row, text, callback):
        button = QPushButton(text, self.card)
        button.setFixedHeight(38)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        row.addWidget(button)
        return button

    def field(self, title, text, *, layout=None):
        if layout is None:
            layout = self.body
        label = self.label(title)
        layout.addWidget(label)
        field = QLineEdit(text, self.card)
        field.setAccessibleName(title)
        field.setFixedHeight(42)
        field.setClearButtonEnabled(True)
        field.returnPressed.connect(self.save)
        label.setBuddy(field)
        layout.addWidget(field)
        return field

    def keys(self, rows):
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        for row, (keys, meaning) in enumerate(rows):
            grid.addWidget(self.label(keys, 'keys'), row, 0)
            grid.addWidget(self.label(meaning), row, 1)
        self.body.addLayout(grid)
        self.present(self.cancel)

    def present(self, focus):
        if self.page.dialog:
            self.page.dialog.dismiss()
        self.page.dialog = self
        self.retheme()
        self.show()
        self.raise_()
        focus.setFocus()

    def retheme(self):
        c = self.page.ink
        family = font(15).family()
        accent = c.danger if self.danger else c.accent
        self.setStyleSheet(f'''
            QScrollArea, QWidget#backdrop {{ background: rgba(6,13,24,120); border: none; }}
            QFrame#card {{ background: {c.panel}; border: 1px solid {c.edge}; border-radius: 18px; }}
            QLabel {{ background: transparent; font: {font(15).pixelSize()}px "{family}"; color: {c.label}; }}
            QLabel#heading {{ color: {c.strong}; font-size: {font(21).pixelSize()}px; font-weight: 600; }}
            QLabel#keys {{ color: {c.accent}; font: 14px "Adwaita Mono"; }}
            QLabel#error {{ color: {c.danger}; }}
            QLineEdit {{ font: {font(16).pixelSize()}px "{family}"; color: {c.text}; background: {c.field};
                         border: 1px solid {c.rim}; border-radius: 10px; padding: 0 10px;
                         selection-background-color: {c.selected}; selection-color: {c.accent}; }}
            QPushButton {{ font: 500 {font(15).pixelSize()}px "{family}"; color: {c.label}; background: {c.key};
                           padding: 0 14px; border-radius: 10px; border: 1px solid transparent; }}
            QPushButton#submit {{ background: {accent}; color: {c.bg}; }}
            QLineEdit:focus, QPushButton:focus, QPushButton:hover {{ border-color: {c.accent}; }}
            QPushButton#submit:hover, QPushButton#submit:focus {{ border-color: {c.strong}; }}
        ''')

    def save(self):
        try:
            self.accept()
        except (ValueError, OSError) as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)
        else:
            self.dismiss()

    def dismiss(self):
        self.page.dialog = None
        self.hide()
        self.deleteLater()
        self.page.setFocus()
