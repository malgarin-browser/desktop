# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared palette geometry, scope selector, theme and keyboard switching."""
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.sidebar.section_widgets import _SpaceMenu
from qutebrowser.qt.core import QPoint, QRect, Qt
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QStyle, QToolButton, QWidget
from qutebrowser.malgarin.drawing import ALIGN_LEFT
from qutebrowser.utils import objreg

from .drawing import glyph, palette_plate
from .providers import SCOPES


MAX_RESULTS = 320
_SEARCH_SCOPES = tuple(scope for scope, _, _ in SCOPES if scope != 'commands')


class Selector(QToolButton):
    """Show only the active source and any explicit search overrides."""
    def paintEvent(self, event):
        ink = self.panel.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() // 2
        scope = self is self.panel.scope_button and self.panel.scope in ('all', 'commands')
        default = self is self.panel.engine_button and self.panel.engine == 'DEFAULT'
        destination = self is self.panel.destination_button and self.panel.scope == 'quickmarks'
        if self.underMouse() or not (scope or default or destination):
            p.setBrush(QColor(ink.hover if self.underMouse() else ink.key))
            p.setPen(Qt.PenStyle.NoPen if scope or default or destination else QColor(ink.rule))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 9, 9)
        if default:
            glyph(p, 'magnifying-glass', ink.quiet, self.width() // 2, cy, 25)
        elif destination:
            compact = self.width() < 60
            self.icon().paint(p, QRect(8, cy - 9, 18, 18))
            if not compact:
                p.setPen(QColor(ink.quiet))
                p.drawText(self.rect().adjusted(33, 0, -8, 0), ALIGN_LEFT, self.text())
        else:
            compact = self.width() < 60
            if compact or not scope:
                self.icon().paint(p, QRect(6 if compact else 9, cy - 10, 20, 20))
            if not compact:
                p.setPen(QColor(ink.quiet if scope else ink.text))
                box = self.rect().adjusted(9 if scope else 36, 0, -25, 0)
                p.drawText(box, ALIGN_LEFT, self.fontMetrics().elidedText(
                    self.text(), Qt.TextElideMode.ElideRight, box.width()))
            glyph(p, 'caret-down', ink.quiet, self.width() - 12, cy, 14)
        p.end()


class Palette(QWidget):
    """Search owns a list; commands host the native editor and tree."""

    destination_button = None
    engine_button = None
    on_home = False

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName('malgarin-navigation')
        self.host = window
        self.profile = objreg.get('malgarin-window', scope='window', window=window.win_id).profile
        self.quick = None
        self.search_scopes = _SEARCH_SCOPES
        self.surface = QWidget(self)
        self.surface.setObjectName('malgarin-surface')
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self._init_scope()

    def _init_scope(self):
        self.menu = None
        self.scope_button = self._button('Filter results', 'Ctrl+1…7', Selector)
        self.scope_button.clicked.connect(self._choose_scope)

    def _choose_scope(self):
        choices = ((scope, label, icons.glyph(icon, self.ink.text))
                   for scope, label, icon in SCOPES)
        self._menu(self.scope_button, choices, self.scope, self._filter)

    def _style_menu(self):
        ink = self.ink
        self.menu.setFont(typography.font(15))
        self.menu.setStyleSheet(f'''
            QMenu {{ background: {ink.top}; color: {ink.text}; border: 1px solid {ink.rim}; padding: 5px; }}
            QMenu::item {{ padding: {7 + typography.spacing() // 2}px 22px; border-radius: 5px; }}
            QMenu::item:selected {{ background: {ink.selected}; color: {ink.accent}; }}
        ''')

    def _menu(self, button, options, active, apply):
        menu = self.menu = _SpaceMenu(self.host)
        menu.setAccessibleName(button.accessibleName())
        self._style_menu()
        for key, label, icon in options:
            action = menu.addAction(label.replace('&', '&&'))
            if icon is not None:
                action.setIcon(icon)
            action.setData(key)
            action.setCheckable(True)
            action.setChecked(key == active)
        if button is self.scope_button and self.destination_button is not None and self.scope != 'profiles':
            menu.addSeparator()
            menu.addAction('Open in…').triggered.connect(self._choose_destination)
        menu.triggered.connect(lambda a: apply(a.data()) if a.data() is not None else None)
        menu.aboutToHide.connect(self._hide_menu)
        if button.isHidden():
            button = self.scope_button
        left = 0 if button is self.engine_button else button.width() - menu.sizeHint().width()
        menu.popup(button.mapToGlobal(QPoint(left, button.height() + 5)))
        menu.setActiveAction(next(a for a in menu.actions() if a.data() == active))

    def _hide_menu(self):
        self.menu = None
        self.field.setFocus(Qt.FocusReason.PopupFocusReason)

    def _button(self, label, shortcut, kind=QToolButton):
        button = kind(self.surface)
        button.panel = self
        button.setAccessibleName(label)
        button.setToolTip(f'{label} ({shortcut})')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def retheme(self):
        self._layout_key = None
        self.setFont(typography.font(15))
        self.scope_button.setFont(typography.font(16, 500))
        self.scope_button.update()
        ink = self.ink = self.profile.ink
        if self.menu is not None:
            self._style_menu()
            self.menu.resize(self.menu.sizeHint())
        placeholder = f'placeholder-text-color: {ink.quiet};' if self.on_home else ''
        self.setStyleSheet(f'''
            QLineEdit, QToolButton, QListView, QTreeView {{ background: transparent; border: none;
                padding: 0px; color: {ink.text}; }}
            QLineEdit {{ selection-background-color: {ink.edge}; selection-color: {ink.text}; {placeholder} }}
            QToolButton#home-escape {{ border: 1px solid {ink.rule}; background: {ink.key}; }}
            QToolButton#home-escape:hover {{ border-color: {ink.accent}; color: {ink.accent}; }}
            QTreeView {{ outline: 0; }}
            QToolButton {{ color: {ink.quiet}; border-radius: 7px; }}
            QToolButton:hover {{ background: {ink.hover}; }}
            QScrollBar:vertical {{ width: 5px; background: transparent; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        ''')
        self.results.itemDelegate().retheme()
        self.results.viewport().update()
        self.update()

    def highlight(self, p, rect, state):
        selected = state & QStyle.StateFlag.State_Selected
        if selected or state & QStyle.StateFlag.State_MouseOver:
            p.setPen(QColor(self.ink.edge) if selected else Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.ink.selected if selected else self.ink.hover))
            p.drawRoundedRect(rect, 11, 11)
        return selected

    def scope_key(self, event):
        if event.modifiers() != Qt.KeyboardModifier.ControlModifier:
            return False
        index = event.key() - Qt.Key.Key_1
        if not 0 <= index < len(SCOPES):
            return False
        self._filter(SCOPES[index][0])
        return True

    def _scope_label(self):
        _, label, icon = next(s for s in SCOPES if s[0] == self.scope)
        self.scope_button.setText(label)
        self.scope_button.setAccessibleDescription(label)
        self.scope_button.setIcon(icons.glyph(icon, self.ink.quiet))
        return label

    def fit(self):
        self.setGeometry(self.host.rect())
        search = self.destination_button is not None
        w = min(860 if search else 760, max(1, self.width() - 24))
        small = w < 540
        find = self.scope == 'find'
        self.cy = (30 if small else 35) + typography.spacing() // 2
        self.head = self.cy * 2
        # Unlike search, the command field stays put as its tree changes height.
        top = 12 if search else max(6, (self.height() - 414) // 2 - 9)
        room = max(1, min(MAX_RESULTS, self.height() - self.head - top - 30))
        height = 0 if find else self._result_height(room)
        # Most edits change only the rows. Leave the editor and controls alone
        # so they keep their caret, horizontal offset and focus while typing.
        layout_key = (self.scope, self.size(), self._trailing(), self.quick is not None, height)
        previous = self._layout_key
        if layout_key == previous:
            return
        self._layout_key = layout_key
        old = self.surface.geometry()
        h = self.head + (height + 22 if height else 0)
        if search:
            top = max(0, (self.height() - h) // 2)
            if self.on_home:
                # Lift the launch field; ease back toward center as results fill the window.
                top -= min(self.height() // 12, top // 3)
        self.surface.setGeometry((self.width() - w) // 2, top, w, h)
        self.results.setGeometry(10, self.head + 11, max(1, w - 20), height)
        if previous is None and self.results.currentIndex().isValid():
            self.results.scrollTo(self.results.currentIndex())
        if search:
            self.place_actions()
        if previous and (previous[0] == 'find') != find:
            self.update()  # The dimming layer changes across the whole window.
        else:
            self.update(old.united(self.surface.geometry()).adjusted(-28, -21, 28, 35))
        if previous and previous[:-1] == layout_key[:-1]:
            return
        self.scope_button.setVisible(not find and not self.quick)
        end = w
        if self.on_home:
            self.escape_button.setVisible(not small and self.scope == 'all' and not height and not self.quick)
            if not self.escape_button.isHidden():
                width = max(40, self.escape_button.fontMetrics().horizontalAdvance('Esc') + 12)
                self.escape_button.setGeometry(w - width - 20, self.cy - 14, width, 28)
                end -= width + 14
        if self.quick:
            self.back_button.setGeometry(10, 0, w - 20, self.head)
            return
        if not find:
            label = self._scope_label()
            button = self.scope_button
            padding = 40 if self.scope in ('all', 'commands') else 66
            width = (44 if small and self.scope != 'all' else
                     max(60, button.fontMetrics().horizontalAdvance(label) + padding))
            end -= width + (8 if small else 16)
            button.setGeometry(end, self.cy - 17, width, 34)
        start, end = self._place_controls(end, small)
        self.field.setGeometry(start, self.cy - 22, max(1, end - start - 8), 44)
        self.field.setFont(typography.font(19 if small else 24, 500))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.scope != 'find':
            p.fillRect(event.rect(), QColor(3, 9, 20, 32 if self.on_home else 94))
        rect = self.surface.geometry()
        dirty = event.region()
        if not dirty.intersects(rect.adjusted(-28, -21, 28, 35)):
            p.end()
            return
        p.translate(rect.topLeft())
        ink = self.ink
        w, h = rect.width(), rect.height()
        image, clip = palette_plate(w, h, ink, self.devicePixelRatioF(), soft=self.on_home)
        p.drawPixmap(-28, -21, image)
        if dirty.intersects(QRect(rect.left(), rect.top(), w, self.head + 2)):
            p.setClipPath(clip)
            if self.results.height():
                p.setPen(QColor(ink.rule))
                p.drawLine(0, self.head, w, self.head)
            if self.scope in ('commands', 'find'):
                glyph(p, 'terminal-window' if self.scope == 'commands' else 'magnifying-glass',
                      ink.accent, 27 if w < 540 else 33, self.cy, 25)
        if not rect.adjusted(2, 22, -2, -22).contains(event.rect()):
            p.setClipping(False)
            p.setPen(QColor(ink.rim))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(clip)
        p.end()
