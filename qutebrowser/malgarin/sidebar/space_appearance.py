# SPDX-License-Identifier: GPL-3.0-or-later

"""Space cover defaults and the icon and color picker that overrides them."""

from functools import lru_cache
from zlib import crc32

from qutebrowser.qt.core import QEvent, QRectF, QSize, Qt
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QGridLayout, QLabel, QToolButton, QWidget, QWidgetAction

from qutebrowser.malgarin import icons, typography
from .section_widgets import _SpaceMenu


# Save names, not RGB values: a folder should work in both theme modes.
INKS = {
    'rose': ('#ffa8bc', '#a13455'),
    'coral': ('#ffab91', '#a34427'),
    'amber': ('#ffd091', '#86500c'),
    'fern': ('#a7db89', '#3f712c'),
    'mint': ('#77e0c3', '#006d5a'),
    'violet': ('#c6acff', '#7140a7'),
    'blue': ('#96bfff', '#265ba4'),
    'sky': ('#93ccff', '#216792'),
    'cyan': ('#97dce8', '#166676'),
    'slate': ('#b7c4de', '#475777'),
}
_COVERS = {
    'development': ('code', 'blue'),
    'design': ('pen-nib', 'violet'),
    'reading list': ('books', 'amber'),
    'music': ('headphones', 'mint'),
    'work': ('briefcase', 'sky'),
    'research': ('planet', 'cyan'),
    'personal': ('star', 'rose'),
    'archive': ('archive', 'slate'),
}
_ALIASES = {'dev': 'development', 'code': 'development', 'reading': 'reading list',
            'books': 'reading list', 'audio': 'music'}
ICONS = ('folder-simple', 'folder-simple-fill', *(icon for icon, _ in _COVERS.values()))
_DEFAULTS = tuple(color for _, color in _COVERS.values())


@lru_cache(maxsize=128)
def _cover(root):
    key = root.casefold()
    entry = _COVERS.get(_ALIASES.get(key, key))
    if entry:
        return entry
    # Python's string hash changes between runs. A saved Space should not.
    return 'folder-simple', _DEFAULTS[crc32(key.encode()) % len(_DEFAULTS)]


def root(space):
    while space.parent is not None:
        space = space.parent
    return space


def _default_color(space):
    cover = root(space)
    if cover is not space and cover.color:
        return cover.color
    return _cover(cover.label)[1]


def accent(space, ink):
    return QColor(INKS[space.color or _default_color(space)][ink.light])


def default_icon(space, depth):
    return 'folder-simple-fill' if depth else _cover(root(space).label)[0]


def relative_depth(space, focus):
    return space.depth - focus.depth if focus is not None else space.depth


class _Swatch(QToolButton):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(QRectF(self.rect()).center(), 8., 8.)
        p.end()


class _Picker(QWidget):
    """Stage both choices in one popup. Escape or a click away discards the draft."""

    def __init__(self, strip, space, menu):
        super().__init__()
        self.strip, self.space, self.menu = strip, space, menu
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        theme = strip.profile.ink
        menu.setStyleSheet(f'''
            QMenu {{ background: {theme.top}; border: 1px solid {theme.rim}; }}
            QLabel, QToolButton {{ background: transparent; color: {theme.text}; }}
            QToolButton {{ border: 1px solid transparent; border-radius: 5px; }}
            QToolButton:hover, QToolButton:focus {{ background: {theme.selected}; border-color: {theme.rim}; }}
            QToolButton:checked, QToolButton#apply {{ border-color: {theme.accent}; }}
            QToolButton:focus {{ border-color: {theme.text}; }}
        ''')
        grid = QGridLayout(self)
        grid.setContentsMargins(10, 8, 10, 10)
        grid.setSpacing(4)
        self.preview = QLabel(self)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(self.preview, 0, 0)
        title = QLabel(self)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setFont(typography.font(13, 600))
        title.setText(title.fontMetrics().elidedText(space.label, Qt.TextElideMode.ElideRight, 138))
        title.setFixedHeight(28)
        grid.addWidget(title, 0, 1, 1, 4)

        self.buttons = []
        self.choices = [None, None]
        appearance = (space.icon, space.color)
        for group, (kind, keys) in enumerate(((QToolButton, ICONS), (_Swatch, INKS))):
            for i, key in enumerate(keys):
                name = key.replace('-', ' ').capitalize()
                button = kind(self)
                button.field, button.key = group, key
                button.setFixedSize(32, 30)
                button.setCheckable(True)
                if key == appearance[group]:
                    button.setChecked(True)
                    self.choices[group] = button
                if kind is QToolButton:
                    button.setIconSize(QSize(19, 19))
                    button.setIcon(icons.glyph(key, theme.text))
                else:
                    button.color = QColor(INKS[key][theme.light])
                button.setToolTip(name)
                button.setAccessibleName(name)
                button.clicked.connect(self._pick)
                grid.addWidget(button, 1 + 2 * group + i // 5, i % 5)
                self.buttons.append(button)
        for label, col, span in (('Automatic', 0, 3), ('Apply', 3, 2)):
            button = QToolButton(self)
            button.setText(label)
            button.setAccessibleName(label)
            button.setObjectName(label.lower())
            button.setFixedSize(36 * span - 4, 30)
            button.clicked.connect(self._commit)
            grid.addWidget(button, 5, col, 1, span)
            self.buttons.append(button)
        for button in self.buttons:
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._refresh()

    def _pick(self):
        # Picking a checked option again returns just that field to Automatic.
        choice = self.sender()
        previous = self.choices[choice.field]
        if previous is not None and previous is not choice:
            previous.setChecked(False)
        self.choices[choice.field] = choice if choice.isChecked() else None
        self._refresh()

    def _refresh(self):
        space = self.space
        self.draft = tuple(b.key if b is not None else '' for b in self.choices)
        depth = relative_depth(space, self.strip.spaces.focus_root)
        glyph = self.draft[0] or default_icon(space, depth)
        color = INKS[self.draft[1] or _default_color(space)][self.strip.profile.ink.light]
        self.preview.setPixmap(icons.glyph(glyph, color).pixmap(QSize(20, 20), self.devicePixelRatioF()))

    def _commit(self):
        values = ('', '') if self.sender().objectName() == 'automatic' else self.draft
        self.menu.close()
        self.strip.spaces.style_folder(self.space, *values)

    def eventFilter(self, watched, event):
        # _SpaceMenu receives window keys before qutebrowser. Let Qt handle Escape.
        if event.type() == QEvent.Type.MouseButtonPress:
            self.menu.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        elif event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.RightButton:
            return True  # The press that opened this popup belonged to the heading.
        elif event.type() == QEvent.Type.KeyPress:
            key = event.key()
            current = self.menu.focusWidget()
            if current not in self.buttons:
                current = self.buttons[0]
            if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                current.click()
                return True
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                # Preserve the column even when landing on the two wide footer actions.
                grid = self.layout()
                row, col, _, span = grid.getItemPosition(grid.indexOf(current))
                delta = 1 if key == Qt.Key.Key_Down else -1
                row = 1 + (row - 1 + delta) % (grid.rowCount() - 1)
                target = grid.itemAtPosition(row, col + span // 2).widget()
            elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                delta = -1 if key in (Qt.Key.Key_Left, Qt.Key.Key_Backtab) else 1
                target = self.buttons[(self.buttons.index(current) + delta) % len(self.buttons)]
            else:
                return False
            target.setFocus(Qt.FocusReason.TabFocusReason)
            return True
        return False

    def hidden(self):
        self.strip.space_picker = None


def dismiss(strip):
    menu = getattr(strip, 'space_picker', None)
    if menu is not None:
        menu.close()


def customize(strip, space, global_pos):
    dismiss(strip)
    menu = strip.space_picker = _SpaceMenu(strip.window())
    menu.setAccessibleName('Customize Space')
    panel = _Picker(strip, space, menu)
    action = QWidgetAction(menu)
    action.setDefaultWidget(panel)
    menu.addAction(action)
    menu.aboutToHide.connect(panel.hidden)
    menu.installEventFilter(panel)
    strip.spaces.changed.connect(menu.close)
    strip.profile.interface_changed.connect(menu.close)
    menu.popup(global_pos)
    panel.buttons[0].setFocus(Qt.FocusReason.PopupFocusReason)
