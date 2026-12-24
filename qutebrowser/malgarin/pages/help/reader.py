# SPDX-License-Identifier: GPL-3.0-or-later

"""Help document rendering, local resources and in-article navigation."""
from bisect import bisect_right
from html import escape
from operator import itemgetter
from urllib.parse import quote

from qutebrowser.qt.core import QEvent, QPoint, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QImage, QKeyEvent, QPainter, QTextCursor, QTextOption
from qutebrowser.qt.widgets import QApplication, QAbstractButton, QListWidgetItem, QTextBrowser
from qutebrowser.utils import message

from qutebrowser.config import config
from qutebrowser.malgarin.typography import font

from ..addresses import HELP_TITLE
from ..shared.drawing import box, glyph, text
from . import guides
from .articles import GETTING_STARTED
from .guides import DOCS, SHORTCUTS


_EXAMPLE = ':open -t https://qutebrowser.org'
_HEADING_POSITION = itemgetter(0)


_KEY_NAMES = {'Return': 'Enter', 'Escape': 'Esc', 'PgUp': 'Page Up', 'PgDown': 'Page Down', 'Ins': 'Insert'}


def _chord(info):
    label = str(info)
    if not info.is_special():
        return ('Shift', label) if label.isascii() and label.isupper() else (label,)
    # A literal plus (e.g. Ctrl++) is a key, not another separator.
    body = label[1:-1]
    if body.endswith('++'):
        return (*body[:-2].split('+'), '+')
    *mods, key = body.split('+')
    return (*mods, key.upper() if len(key) == 1 else _KEY_NAMES.get(key, key))


def _shortcut(mode, command):
    """Prefer a still-active default, then a user shortcut for the same action."""
    custom = config.val.bindings.commands[mode]
    for seq, action in config.val.bindings.default[mode].items():
        if action == command and seq not in custom:
            return seq
    return next((seq for seq, action in custom.items() if action == command), None)


def _keycap(match):
    mode, command = match.groups()
    mode = mode or 'normal'
    sequence = _shortcut(mode, command)
    if not sequence:
        return f'(<a href="{SHORTCUTS}#{mode}">no shortcut assigned</a>)'
    return ' → '.join(
        f'<img src="key:{quote(chord, safe="")}" alt="{escape(chord)}" style="vertical-align:middle">'
        for chord in ('+'.join(_chord(info)) for info in sequence))


class CopyExample(QAbstractButton):
    def __init__(self, page):
        super().__init__(page.reader.viewport())
        self.page = page
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName('Copy example: ' + _EXAMPLE)
        self.setToolTip('Copy example')
        self.clicked.connect(self.copy)
        self.hide()

    def copy(self):
        QApplication.clipboard().setText(_EXAMPLE)
        message.info('Example copied')

    def paintEvent(self, event):
        ink, w, h = self.page.ink, self.width(), self.height()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            hot = self.underMouse() or self.hasFocus()
            box(p, self.rect(), self.page.control, ink.accent if hot else self.page.outline)
            glyph(p, 'copy', ink.accent if hot else ink.label, w - 24, h // 2, 19)
            x = 46 if w >= 460 else 12
            if x == 46:
                glyph(p, 'terminal-window', ink.muted, 23, h // 2, 20)
            size = min(self.page.size_px - 2, max(12, (w - x - 44) // 19))
            for word, tone in ((':open ', ink.accent), ('-t ', ink.label), ('https://qutebrowser.org', ink.text)):
                x += text(p, x, h // 2, w - x - 44, word, tone, size, mono=True)


class Reader(QTextBrowser):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setAcceptDrops(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self.anchorClicked.connect(page.follow)
        self._positions = {}
        self._headings = []
        self.visible_anchor = ''
        self.jump_offset = None

    def set_topic(self, path):
        title = DOCS[path]
        self.setAccessibleName(f'{HELP_TITLE}: {title}')
        return title

    def loadResource(self, kind, url):
        # No base-class fallback: not even file:, data: or relative resources.
        if url.scheme() != 'key':
            return None
        key, ink = url.path(), self.page.ink
        size = self.page.size_px - 3
        metrics = QFontMetrics(font(size, 550))
        width = max(27, metrics.horizontalAdvance(key) + 15)
        image = QImage(width + 2, metrics.height() + 11, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            area = image.rect().adjusted(1, 0, -1, -3)
            box(p, area.translated(0, 2), self.page.outline, radius=7)
            box(p, area, ink.panel if self.page.light else ink.key, self.page.outline, 7)
            text(p, 0, area.center().y(), image.width(), key, ink.text, size, 550, center=True)
        return image

    def populate(self):
        """Build the document and contents together; preserve the block for after layout."""
        page = self.page
        c = page.ink
        bar = self.verticalScrollBar()
        old = self.cursorForPosition(QPoint(0, 1)).blockNumber() if bar.value() else 0
        body = guides.BINDING.sub(_keycap, guides.article(page.path))
        self._headings.clear()
        self.jump_offset = None
        self.visible_anchor = ''
        self._positions.clear()
        page.anchors.clear()
        page.contents.clear()
        px = page.size_px
        doc = self.document()
        face = font(px)
        mono = font(px - 1, mono=True)
        doc.setDefaultFont(face)
        px = face.pixelSize()
        doc.setDefaultStyleSheet(f'''
            body {{color:{c.label}; font-family:'{face.family()}'; font-size:{px}px}}
            h2,h3,h4 {{color:{c.strong};font-weight:600;margin-top:27px;margin-bottom:6px}}
            h2 {{font-size:{px+4}px}} h3 {{font-size:{px+2}px}} h4 {{font-size:{px}px}}
            p {{margin:6px 0;line-height:125%}} li {{margin-bottom:6px}}
            a {{color:{c.accent};text-decoration:none}}
            code {{color:{c.text};font-family:'{mono.family()}';font-size:{mono.pixelSize()}px}}
        ''')
        self.setHtml('<body>' + body + '</body>')
        self._slot = doc.find('\u2060') if page.path == GETTING_STARTED else None
        page.example.setVisible(self._slot is not None)
        self._index(doc, body)
        return old, bool(self._headings)

    def _index(self, doc, body):
        page = self.page
        block = doc.begin()
        for heading in guides.HEADING.finditer(body):
            level, anchor, title = heading.groups()
            depth = int(level)
            while block.isValid() and block.blockFormat().headingLevel() != depth:
                block = block.next()
            if not block.isValid():
                break
            if depth == 2:
                page.anchors.append(anchor)
                item = QListWidgetItem(guides.plain(title), page.contents)
                item.setToolTip(escape(item.text()))
            pos = block.position()
            self._positions[anchor] = pos
            self._headings.append((pos, anchor, len(page.anchors) - 1))
            block = block.next()

    def restore_position(self, old):
        page = self.page
        if old:
            doc = self.document()
            block = doc.findBlockByNumber(old)
            if block.isValid():
                self.verticalScrollBar().setValue(round(doc.documentLayout().blockBoundingRect(block).top()))
        self.track()
        if page.fragment and not page.pending_jump:
            self._mark_topic()

    def jump(self):
        page = self.page
        bar = self.verticalScrollBar()
        bar.setValue(0)
        if page.fragment:
            self.scrollToAnchor(page.fragment)
        cursor = self.cursorForPosition(QPoint(0, 1))
        row = page.anchors.index(page.fragment) if page.fragment in page.anchors else None
        if row is not None:
            # Near the end Qt can't scroll the heading to the top. Tab
            # should still start at the requested topic, not the previous one.
            cursor.setPosition(self._positions[page.fragment])
            self.jump_offset = bar.value()
        self.setTextCursor(cursor)
        self.track()
        # A short final section may be visible without reaching the top.
        if page.fragment in self._positions:
            self.visible_anchor = page.fragment
        if row is not None:
            page.contents.setCurrentRow(row)
        self._mark_topic()

    def _mark_topic(self):
        page = self.page
        if page.fragment not in page.anchors:
            self.setExtraSelections([])
            return
        # A visual marker, not a selection for Copy or Enter.
        marker = self.ExtraSelection()
        cursor = QTextCursor(self.document())
        cursor.setPosition(self._positions[page.fragment])
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        marker.cursor = cursor
        marker.format.setBackground(QColor(page.ink.selected))
        marker.format.setForeground(QColor(page.ink.accent))
        self.setExtraSelections([marker])

    def track(self):
        page = self.page
        if not page.example.isHidden():
            rect = self.cursorRect(self._slot)
            page.example.setGeometry(0, rect.center().y() - 25, max(1, self.viewport().width() - 6), 51)
        if self._headings:
            bar = self.verticalScrollBar()
            # Qt revises its estimated scroll range after laying out the last
            # blocks. Clamping an explicit jump isn't a scroll to the final topic.
            if self.jump_offset is not None and bar.value() == min(self.jump_offset, bar.maximum()):
                self.jump_offset = bar.value()
                self.visible_anchor = page.fragment
                row = page.anchors.index(page.fragment)
            elif bar.maximum() and bar.value() == bar.maximum():
                self.jump_offset = None
                _, self.visible_anchor, row = self._headings[-1]
            else:
                self.jump_offset = None
                pos = self.cursorForPosition(QPoint(0, 12)).position()
                index = bisect_right(self._headings, pos, key=_HEADING_POSITION)
                _, self.visible_anchor, row = self._headings[max(0, index - 1)]
            # The keyboard cursor can preview a different section without
            # moving the article. Only the reading position is shareable.
            current = page.contents.currentRow()
            if row != current and (current < 0 or not (page.toc_open or page.contents.hasFocus())):
                page.contents.setCurrentRow(row)

    def scroll_by(self, delta):
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + delta)

    def next_link(self, forward=True):
        self.setFocus()
        # Qt starts from the document boundary for a collapsed cursor. Use
        # the highlighted heading as the starting range on the first Tab.
        cursor = self.textCursor()
        if not cursor.hasSelection() and (markers := self.extraSelections()):
            self.setTextCursor(markers[0].cursor)
            if self.focusNextPrevChild(forward):
                return
            self.setTextCursor(cursor)
        self.focusNextPrevChild(forward)

    def open_link(self):
        if not self.textCursor().hasSelection():
            self.next_link()
        self.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
