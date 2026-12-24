# SPDX-License-Identifier: GPL-3.0-or-later

"""Decorate the native editor with a removable provider badge and inline suggestions."""

from html import escape

from qutebrowser.qt.core import QCoreApplication, QEvent, Qt
from qutebrowser.qt.gui import (QColor, QFontMetrics, QMouseEvent, QPainter,
                                  QRegion, QTextLayout, QTextOption)
from qutebrowser.qt.widgets import QFrame, QHBoxLayout, QLabel, QStyle, QStyleOptionFrame

from .routing import SHORT_CHIPS, provider_match, search_icon


class EngineBadge(QFrame):
    """An editable, removable decoration over the native selector glyphs."""

    def __init__(self, command, panel):
        super().__init__(command)
        self.setObjectName('engine-mask')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._command = command
        self._panel = panel
        self._match = None
        self._layout_key = None
        self._preedit = False
        self._selected = None
        self._clip = None
        self._pill = QFrame(self)
        self._pill.setObjectName('engine-pill')
        self._pill.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(self._pill)
        row.setSpacing(0)
        self._label = QLabel(self._pill)
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self._label)
        self.hide()
        command.textChanged.connect(self.sync)
        command.cursorPositionChanged.connect(self.sync)
        command.selectionChanged.connect(self.sync)
        command.installEventFilter(self)
        self.refresh_theme(panel.ink)

    def refresh_theme(self, ink):
        self._background = ink.top
        self._pill_background, self._pill_foreground = ink.selected, ink.accent
        self._selection_background, self._selection_foreground = ink.edge, ink.text
        self._selected = None
        self._layout_key = None
        self.sync()

    def sync(self, *_args):
        self._match, self._provider = provider_match(self._command.text()) or (None, None)
        self.position_badge()

    def _style(self, selected):
        if selected == self._selected:
            return
        self._selected = selected
        background = (self._selection_background if selected
                      else self._pill_background)
        foreground = (self._selection_foreground if selected
                      else self._pill_foreground)
        self.setStyleSheet(f'''
            QFrame#engine-mask {{
                background: {self._background}; border: none;
            }}
            QFrame#engine-pill {{
                background: {background}; color: {foreground};
                border: none; border-radius: {self._pill_height // 2}px;
            }}
            QLabel {{
                background: transparent; color: {foreground};
                border: none; padding: 0px;
            }}
        ''')

    def position_badge(self):
        command = self._command
        match = self._match
        if match is None or self._preedit:
            self.hide()
            return
        start, end = match.span('engine')
        cursor = command.cursorPosition()
        selection_start = command.selectionStart()
        selection_end = command.selectionEnd()
        overlaps = selection_start < end and selection_end > start
        selected = selection_start <= start and selection_end >= end
        # Reveal raw text for precise native editing and partial selections.
        if ((not command.hasSelectedText() and start <= cursor < end)
                or (overlaps and not selected)):
            self.hide()
            return
        key = (command.displayText(), command.font().toString(), start, end, self._provider)
        if self._layout_key != key:
            self._layout_key = key
            self._text_layout = QTextLayout(key[0], command.font())
            option = QTextOption()
            option.setTextDirection(Qt.LayoutDirection.LayoutDirectionAuto)
            option.setFlags(QTextOption.Flag.IncludeTrailingSpaces)
            self._text_layout.setTextOption(option)
            self._text_layout.setCursorMoveStyle(command.cursorMoveStyle())
            self._text_layout.beginLayout()
            self._line = self._text_layout.createLine()
            self._text_layout.endLayout()
            token_width = round(self._x(end) - self._x(start))
            name = self._provider.name
            label = SHORT_CHIPS.get(name, name)
            self._label.setAccessibleName(name)
            self.setAccessibleName(name)
            self.setToolTip(f'<qt>{escape(name)} search engine</qt>')
            # Put the breathing room inside the capsule; only one pixel at
            # each end of the selector is needed to clear the native caret.
            pad = max(3, min(10, token_width // 6))
            width = token_width - 2 * pad - 2
            self._pill.layout().setContentsMargins(pad, 0, pad, 0)
            font = command.font()
            pixel_size = max(11, round(command.fontMetrics().height() * .8))
            font.setPixelSize(pixel_size)
            while pixel_size > 11 and QFontMetrics(font).horizontalAdvance(label) > width:
                pixel_size -= 1
                font.setPixelSize(pixel_size)
            self._label.setFont(font)
            if QFontMetrics(font).horizontalAdvance(label) <= width:
                self._label.setText(label)
                self._pill_height = QFontMetrics(font).height() + 10
            else:
                # A one-letter shortcut can't fit a full name. Never cover
                # adjacent query text or shrink the label to unreadable type.
                size = min(16, width)
                icon = search_icon(self._provider, private=self._panel.host.is_private)
                self._label.setPixmap(icon.pixmap(size, size))
                self._pill_height = size + 8
            self._token_width = token_width
            self._selected = None
        # Qt's native cursor damage rectangle extends 5px before the caret.
        # Match QWidgetLineControl's QTextLayout to retain shaping, bidi,
        # UTF-16 positions and the native horizontal scroll offset.
        origin = command.cursorRect().x() + 5 - round(self._x(cursor))
        x = origin + round(self._x(start))
        y = (command.height() - self._pill_height) // 2
        self.setGeometry(x, 0, self._token_width, command.height())
        self._pill.setGeometry(1, y, self._token_width - 2, self._pill_height)
        option = QStyleOptionFrame()
        command.initStyleOption(option)
        contents = command.style().subElementRect(
            QStyle.SubElement.SE_LineEditContents, option, command)
        visible = contents.intersected(self.geometry())
        if visible.isEmpty():
            self.hide()
            return
        clip = visible.translated(-x, 0)
        if clip != self._clip:
            self._clip = clip
            self.setMask(QRegion(clip))
        self._style(selected)
        self.show()

    def _x(self, position):
        return self._line.cursorToX(position)[0]

    def remove_engine(self):
        command = self._command
        match = self._match
        if match is None:
            return
        raw = command.text()
        start, end = match.span('engine')
        cursor = command.cursorPosition()
        if start == 1:
            # A bare alias must become :open, not an invalid :query command.
            replacement = 'open' if end < len(raw) else 'open '
        else:
            replacement = ''
            while end < len(raw) and raw[end] in ' \t':
                end += 1
        command.setSelection(start, end - start)
        command.insert(replacement)
        if cursor >= end:
            cursor += len(replacement) - (end - start)
        elif cursor > start:
            cursor = start + len(replacement)
        command.setCursorPosition(cursor)
        command.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def eventFilter(self, watched, event):
        if watched is self._command:
            kind = event.type()
            if kind == QEvent.Type.KeyPress and self._match is not None:
                end = self._match.end('engine')
                if (event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)
                        and event.modifiers() == Qt.KeyboardModifier.NoModifier
                        and not self._command.hasSelectedText()
                        and self._command.cursorPosition() >= end
                        and not self._command.text()[end:].strip()):
                    self.remove_engine()
                    return True
            elif kind == QEvent.Type.InputMethod:
                self._preedit = bool(event.preeditString())
            elif kind in (QEvent.Type.FontChange, QEvent.Type.Resize,
                          QEvent.Type.Show):
                self.position_badge()
        return super().eventFilter(watched, event)

    def event(self, event):
        # Keep native mouse placement, drag-selection and double-click editing.
        if event.type() in (QEvent.Type.MouseButtonPress,
                            QEvent.Type.MouseButtonRelease,
                            QEvent.Type.MouseButtonDblClick,
                            QEvent.Type.MouseMove):
            local = event.position() + self.pos().toPointF()
            forwarded = QMouseEvent(event.type(), local, event.globalPosition(),
                                    event.button(), event.buttons(),
                                    event.modifiers())
            QCoreApplication.sendEvent(self._command, forwarded)
            event.setAccepted(forwarded.isAccepted())
            return True
        return super().event(event)


def _draw_ghost(field, suffix, ink):
    """Paint a completion after the native caret without editing the field."""
    if (not suffix or not field.hasFocus() or field.hasSelectedText()
            or field.inputMethodQuery(Qt.InputMethodQuery.ImTextAfterCursor)):
        return
    room = field.rect().adjusted(field.cursorRect().center().x() + 2, 0, -2, 0)
    if room.width() > 0:
        p = QPainter(field)
        p.setPen(QColor(ink.quiet))
        p.drawText(room, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   field.fontMetrics().elidedText(suffix, Qt.TextElideMode.ElideRight, room.width()))
        p.end()


def command_ghost(view):
    """Preview only the part of the first Tab result that extends this token."""
    if (not view._active or view.isHidden() or not view.pattern
            or getattr(view.model(), 'results', None) is not None):
        return None
    text = view._cmd.text()
    # Native completion strips quotes for matching and handles re-quoting
    # itself on Tab. Never paint past a closing quote or a finished token.
    if not text.startswith(':') or not text.endswith(view.pattern):
        return None
    value = view.model().first_item().data()
    if not value or not value.startswith(view.pattern) or value == view.pattern:
        return None
    return text, value[len(view.pattern):]


def set_ghost(view, hint=None):
    field = view._cmd
    view.panel.ghost = hint
    # Let QLineEdit scroll long arguments just enough for the hint. This
    # leaves the cursor, undo stack and the actual completion entirely native.
    reserve = min(field.width() // 3, field.fontMetrics().horizontalAdvance(hint[1]) + 4) if hint else 0
    if field.textMargins().right() != reserve:
        field.setTextMargins(0, 0, reserve, 0)
    field.update()


def paint_command(command):
    # QLineEdit updates horizontal scrolling inside paintEvent, after the
    # text/cursor signals. Anchor both decorations to the final caret position.
    command.badge.position_badge()
    if command.badge._preedit:
        return
    panel = command.panel
    view = panel.results
    if (panel.ghost and view.isVisible() and not view.currentIndex().isValid()
            and command.text() == panel.ghost[0]):
        _draw_ghost(command, panel.ghost[1], panel.ink)
