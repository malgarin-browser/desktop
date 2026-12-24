# SPDX-License-Identifier: GPL-3.0-or-later

"""Explicit commands only: address results never enter the native command parser."""

from dataclasses import dataclass

from qutebrowser.qt.core import QAbstractListModel, QEvent, QModelIndex, QRect, QSize, Qt
from qutebrowser.qt.gui import QFont, QPainter
from qutebrowser.qt.widgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QListView, QPushButton,
    QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout,
)

from qutebrowser.commands import argparser
from qutebrowser.completion.completer import CompletionInfo
from qutebrowser.completion.models import util
from qutebrowser.config import config, stylesheet
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import icons, typography
from qutebrowser.misc import objects
from qutebrowser.utils.usertypes import KeyMode


@dataclass(frozen=True)
class Result:

    """A native command or alias and its description and keys."""

    title: str
    detail: str = ''
    note: str = ''


class _Results(QAbstractListModel):

    def __init__(self, parent):
        super().__init__(parent)
        self.rows: list[Result] = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return ', '.join(filter(None, (item.title, item.note, item.detail)))
        return None

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Row(QStyledItemDelegate):

    """Leave room for the keyboard shortcut on the right."""

    def paint(self, painter, option, index):
        item = index.model().rows[index.row()]
        painter.save()
        painter.setClipRect(option.rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = option.rect.adjusted(0, 1, 0, -1)
        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            if selected:
                painter.setBrush(config.cache['colors.tabs.selected.odd.bg'])
            else:
                # The panel and tab rail can share a background. Tint the
                # actual panel instead, so hover works in both appearances.
                wash = option.palette.text().color()
                wash.setAlpha(16)
                painter.setBrush(wash)
            painter.drawRoundedRect(box, 7, 7)
        quiet = config.cache['colors.tabs.indicator.start']
        accent = config.cache['colors.tabs.indicator.stop'] if selected else quiet
        icon = QRect(box.left() + 12, box.center().y() - 8, 18, 18)
        icons.glyph('terminal-window', accent.name()).paint(painter, icon)
        text = box.adjusted(42, 0, -14, 0)
        font = QFont(option.font)
        font.setPixelSize(max(11, round(option.fontMetrics.height() * .7)))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        align = Qt.AlignmentFlag.AlignVCenter
        if item.note:
            note = metrics.elidedText(item.note, Qt.TextElideMode.ElideLeft, text.width() * 2 // 5)
            painter.setPen(accent)
            painter.drawText(text, align | Qt.AlignmentFlag.AlignRight, note)
            text.setRight(text.right() - metrics.horizontalAdvance(note) - 12)
        if item.detail:
            text.setHeight(option.fontMetrics.height() + 2)
            text.moveTop(box.center().y() - (text.height() + metrics.height()) // 2)
            line = QRect(text.left(), text.bottom() + 1, text.width(), metrics.height())
            painter.setPen(quiet)
            painter.drawText(line, align, metrics.elidedText(item.detail, Qt.TextElideMode.ElideRight, line.width()))
        painter.setFont(option.font)
        painter.setPen(config.cache['colors.tabs.selected.odd.fg' if selected else 'colors.tabs.odd.fg'])
        title = option.fontMetrics.elidedText(item.title, Qt.TextElideMode.ElideRight, text.width())
        painter.drawText(text, align, title)
        painter.restore()

    def sizeHint(self, option, index):
        height = max(50, option.fontMetrics.height() * 2 + 10) + typography.spacing()
        return QSize(1, height)


def _commands(host, tab):
    info = CompletionInfo(config.instance, config.key_instance, host.win_id, tab)
    for name, description, keys in util.get_cmd_completions(info, include_hidden=False, include_aliases=True):
        yield Result(name, description, keys)


def _command_matches(items, query):
    query = query.removeprefix(':')
    name, space, _ = query.partition(' ')
    if space:
        # Only an explicit command name can turn the rest of the field into arguments.
        for item in items:
            if name == item.title:
                return [Result(query, item.detail)]
    words = query.casefold().split()
    if not words:
        return items
    matches = []
    for item in items:
        searchable = f'{item.title} {item.detail}'.casefold()
        if all(word in searchable for word in words):
            matches.append(item)
    prefix = '-'.join(words)
    matches.sort(key=lambda item: (item.title != prefix, not item.title.startswith(prefix),
                                   prefix not in item.title))
    return matches


def _run_command(editor, text):
    # Use the status bar's existing history, alias expansion and single got_cmd connection.
    command = objects.commands.get(text)
    if command is not None and command.pos_args:
        try:
            command.parser.parse_args([])
        except argparser.ArgumentParserError:
            editor.cmd_set_text(':' + text + ' ')
            return
    editor.cmd_set_text(':' + text)
    editor.command_accept()


class CommandPalette(QFrame):

    """A child overlay, not a second top-level window or WebEngine page."""

    STYLESHEET = '''
        #malgarin-navigation { background: rgba(10, 15, 22, 82); }
        #navigation-panel {
            background: {{ conf.colors.prompts.bg }};
            border: {{ conf.colors.prompts.border }}; border-radius: 13px;
        }
        QLabel, QLineEdit, QListView, QPushButton {
            font: {{ conf.fonts.prompts }};
            color: {{ conf.colors.prompts.fg }};
            background: transparent; border: none;
        }
        QListView { font: {{ conf.fonts.completion.entry }}; }
        QLineEdit {
            border-left: {{ conf.colors.prompts.border }}; padding-left: 12px;
            selection-color: {{ conf.colors.prompts.selected.fg }};
            selection-background-color: {{ conf.colors.prompts.selected.bg }};
        }
        #navigation-scope { color: {{ conf.colors.prompts.selected.fg }}; font-weight: bold; }
        #navigation-footer, #navigation-empty, QPushButton {
            color: {{ qcolor_to_qsscolor(conf.colors.tabs.indicator.start) }};
        }
        #navigation-footer {
            border-top: {{ conf.colors.prompts.border }}; padding: 9px 12px 3px;
        }
        QListView QScrollBar:vertical {
            width: {{ conf.completion.scrollbar.width }}px;
            background: {{ conf.colors.completion.scrollbar.bg }};
        }
        QListView QScrollBar::handle:vertical {
            min-height: 14px; background: {{ conf.colors.completion.scrollbar.fg }};
            border: {{ conf.completion.scrollbar.padding }}px solid {{ conf.colors.completion.scrollbar.bg }};
        }
        QListView QScrollBar::add-line, QListView QScrollBar::sub-line { height: 0; }
        #navigation-empty { padding: 15px 0; }
        QPushButton { border: {{ conf.colors.prompts.border }}; border-radius: 5px; padding: 2px 6px; }
        QPushButton:hover { background: {{ conf.colors.prompts.selected.bg }}; }
    '''

    def __init__(self, window):
        scope, placeholder = 'Commands', 'Find or type a command'
        super().__init__(window)
        self.setObjectName('malgarin-navigation')
        self.setAccessibleName(scope)
        self.panel = QFrame(self)
        self.panel.setObjectName('navigation-panel')
        self.panel.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        layout = QVBoxLayout(self.panel)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)
        self._header = header = QHBoxLayout()
        header.setSpacing(12)
        label = QLabel(scope, self.panel)
        label.setObjectName('navigation-scope')
        self.field = QLineEdit(self.panel)
        self.field.setObjectName('navigation-input')
        self.field.setAccessibleName(placeholder)
        self.field.setPlaceholderText(placeholder)
        if window.is_private:
            self.field.setInputMethodHints(Qt.InputMethodHint.ImhSensitiveData |
                                           Qt.InputMethodHint.ImhNoPredictiveText)
        label.setBuddy(self.field)
        self.close_button = QPushButton('Esc', self.panel)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.setAccessibleName('Dismiss')
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        header.addWidget(label)
        header.addWidget(self.field, 1)
        header.addWidget(self.close_button)
        layout.addLayout(header)
        self.results = QListView(self.panel)
        self.results.setAccessibleName(f'{scope} results')
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.results.setMouseTracking(True)
        self.results.setCursor(Qt.CursorShape.PointingHandCursor)
        self.results.setUniformItemSizes(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.results.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.model = _Results(self.results)
        self.results.setModel(self.model)
        self.results.setItemDelegate(_Row(self.results))
        layout.addWidget(self.results, 1)
        self.empty = QLabel(self.panel)
        self.empty.setObjectName('navigation-empty')
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.empty)
        self.footer = QLabel('↑ ↓   Choose a command', self.panel)
        self.footer.setObjectName('navigation-footer')
        layout.addWidget(self.footer)
        stylesheet.set_register(self)
        self.setGeometry(window.rect())
        self.host = window
        self._browser = window.tabbed_browser
        self._source = self._browser.widget.currentWidget()
        self._modes = modeman.instance(window.win_id)
        self.field.textEdited.connect(self._filter)
        self.results.clicked.connect(lambda index: self._accept(self.model.rows[index.row()]))
        self.results.selectionModel().currentChanged.connect(self._hint)
        self.close_button.clicked.connect(self.dismiss)
        self._browser.shutting_down.connect(self.dismiss)
        self._browser.current_tab_changed.connect(self._switched)
        self._modes.entered.connect(self._entered)
        config.instance.changed.connect(self._config_changed)
        self.host.installEventFilter(self)
        self.field.installEventFilter(self)
        self._modes.overlay_handler = self._forward
        self._rebuild()
        self.show()
        self.raise_()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _config_changed(self, option):
        if option in ('bindings.commands', 'aliases'):
            self._rebuild()
        elif option in ('fonts.prompts', 'fonts.completion.entry', 'malgarin.density'):
            self.reflow()
        elif option.startswith('colors.tabs.'):
            self.results.viewport().update()

    def _rebuild(self):
        self._items = list(_commands(self.host, self._source))
        self._filter(self.field.text())

    def _filter(self, text):
        query = text.strip()
        rows = _command_matches(self._items, query)
        self.model.replace(rows)
        self.results.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText('No matching commands')
        self.fit()
        if query:
            self.select(0)
        self._hint()

    def _hint(self):
        self.footer.setText('↑ ↓   Select       Enter   Run command' if self.selected()
                            else '↑ ↓   Choose a command')

    def _accept(self, item):
        if item is not None and not self.isHidden():
            self.dismiss()
            _run_command(self.host.status.cmd, item.title)

    def dismiss(self):
        if self.isHidden():
            return
        self._modes.overlay_handler = None
        self.host.removeEventFilter(self)
        if self.field.hasFocus() and not self._browser.is_shutting_down:
            self._browser.on_release_focus()
        self.hide()
        self.deleteLater()

    def _switched(self, tab):
        if tab is not self._source:
            self.dismiss()
        elif not self.isHidden():
            self.field.setFocus()

    def _entered(self, mode, win_id):
        if mode not in (KeyMode.normal, KeyMode.insert):
            self.dismiss()

    def mousePressEvent(self, event):
        self.dismiss()

    def _forward(self, event):
        # ModeManager sees QWindow keys before Qt dispatches to child widgets.
        # Keep editing local even if a background tab update moved focus.
        objects.qapp.sendEvent(self.field, event)
        return True

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.host:
            if kind == QEvent.Type.Resize:
                self.setGeometry(self.host.rect())
                self.fit()
            elif kind == QEvent.Type.Hide:
                self.dismiss()
        elif watched is self.field and kind == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.dismiss()
            elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    self._accept(self.selected())
            elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                backwards = key in (Qt.Key.Key_Up, Qt.Key.Key_Backtab) or (
                    key == Qt.Key.Key_Tab and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                row = self.results.currentIndex().row()
                self.select(max(row, 0) - 1 if backwards else row + 1)
            else:
                return False
            return True
        return False

    def reflow(self):
        """Remeasure visible rows in place, keeping the query and current result."""
        self.results.doItemsLayout()
        self.fit()
        current = self.results.currentIndex()
        if current.isValid():
            self.results.scrollTo(current)

    def fit(self):
        width = min(680, max(1, self.width() - 24))
        padding = 6 + typography.spacing() // 2
        self._header.setContentsMargins(12, padding, 10, padding)
        self.field.setMinimumHeight(34 if width < 540 else 44)
        self.close_button.setVisible(width >= 340)
        self.footer.setVisible(width >= 340 and self.height() >= 220 and bool(self.model.rows))
        top = min(142, self.height() // 7)
        room = max(1, self.height() - top - 12)
        # The list's vertical size policy excludes it from the panel hint. Add
        # whole rows to the polished frame, including the border at either edge.
        height = self.panel.sizeHint().height()
        if self.model.rows:
            height += self.results.sizeHintForRow(0) * min(7, len(self.model.rows))
        self.panel.setGeometry((self.width() - width) // 2, top, width, min(room, height))

    def selected(self):
        index = self.results.currentIndex()
        return self.model.rows[index.row()] if index.isValid() else None

    def select(self, row):
        if self.model.rows:
            index = self.model.index(row % len(self.model.rows), 0)
            self.results.setCurrentIndex(index)
            self.results.scrollTo(index)
