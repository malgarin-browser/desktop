# SPDX-License-Identifier: GPL-3.0-or-later

"""A tab-local reader for Malgarin Help and the installed qutebrowser manual."""
from dataclasses import dataclass
from functools import partial

from qutebrowser.config import config
from qutebrowser.qt.core import QEvent, Qt, QUrl
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QApplication, QLabel, QListWidget
from qutebrowser.utils import message

from qutebrowser.malgarin.typography import font, spacing

from ..addresses import HELP_IMAGES, HELP_TITLE, HOME_TITLE
from ..shared.controls import footer
from ..shared.drawing import glyph, text
from ..shared.frames import FrameButton, SidebarFrame
from ..shared.lists import Hint
from ..shared.scrollbar import scrollbar
from ..shared.support import ReportSheet
from . import guides
from .articles import GETTING_STARTED, GUIDES, ISSUES, NEW_ISSUE, REFERENCE, TROUBLESHOOTING
from .guides import DOCS, SHORTCUTS
from .reader import CopyExample, Reader
from .results import Results, Rows
from .search import Search


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier
_ROOT = 'qute://help/'
_TOPICS = {title: path for path, (title, _, _) in GUIDES.items()}
_CATEGORIES = tuple((title, symbol) for title, symbol, _ in GUIDES.values())


@dataclass(frozen=True)
class _SearchPosition:
    origin: QUrl
    query: str
    row: int
    offset: int


class HelpPage(SidebarFrame):
    kind = 'help'

    def __init__(self, tab, window):
        super().__init__(tab, window, HELP_TITLE, _CATEGORIES, 'Search guides, commands, settings and the manual')
        self.setAccessibleName(HELP_TITLE)
        self.path, self.fragment, self.title = None, '', ''
        self.pending_jump = self.pending_render = False
        self.size_px, self.toc_open, self.searching = 17, False, False
        self.query = None
        self._url = None
        # The reader unmounts when a result opens Keyboard shortcuts.
        # Keep only native view state on the tab, never in a URL or session.
        if not hasattr(tab, '_malgarin_help_searches'):
            tab._malgarin_help_searches = {}
        self._searches = tab._malgarin_help_searches
        self._restored = None
        self.anchors = []
        self.categories.label('Topics', 'books')
        self.shortcuts_link = FrameButton(self, 'Keyboard shortcuts', 'keyboard', partial(self.go, SHORTCUTS), role='guide')
        self.sizes = FrameButton(self, 'Text size', 'text-aa', self.size_menu, role='mode')
        self.on_page = FrameButton(self, 'On this page', 'list-dashes', self.toggle_contents)
        self.on_page.setCheckable(True)
        self.link = FrameButton(self, 'Copy page link', 'link-simple', self.copy_link)
        self.support = FrameButton(self, 'Get support', 'question', partial(self.go, TROUBLESHOOTING + '#get-support'),
                                   role='guide')
        self.rows = Rows(self)
        self.results = Results(self)
        self.notice = QLabel(self)
        self.notice.setTextFormat(Qt.TextFormat.RichText)
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                            Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.notice.linkActivated.connect(self._open_malgarin)
        self.notice.hide()
        self.reader = Reader(self)
        self.example = CopyExample(self)
        self.contents = QListWidget(self)
        self.contents.setAccessibleName('On this page')
        self.contents.setAccessibleDescription('Use Up and Down to choose a section, Enter to open it, or Escape to return.')
        self.contents.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.contents.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.contents.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.contents.setCursor(Qt.CursorShape.PointingHandCursor)
        self.contents.setWordWrap(True)
        self.contents.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.contents.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.contents.itemClicked.connect(self.open_section)
        self.reader.verticalScrollBar().valueChanged.connect(self.reader.track)
        self.hints = [(Hint(self, '/', 'Search', self.find), 99),
                      (Hint(self, 'j k', 'Scroll', partial(self.reader.scroll_by, 64)), 113),
                      (Hint(self, 'Tab', 'Next link', self.reader.next_link), 126),
                      (Hint(self, '↵', 'Open link', self.reader.open_link), 120),
                      (Hint(self, '→', 'Sections', self.toggle_contents), 110)]
        self.help = Hint(self, '?', 'Key guide', self.show_keys)
        config.instance.changed.connect(self._bindings_changed)

    def choose(self, category):
        self.go(_TOPICS[category])

    def _bindings_changed(self, key):
        if key in ('bindings.commands', 'bindings.default') and (
                self.path in GUIDES or self.path == 'quickstart.html' and guides.LIVE_QUICKSTART):
            self.render()

    def go(self, path):
        self.follow(QUrl(path))

    def _open_malgarin(self):
        _, _, target = self.reader.manual_info
        if self.path == 'settings.html':
            from ..settings.index import options
            item = options().get(self.reader.visible_anchor)
            if item and item.linkable:
                target += '#input-' + item.key
        self.go(target)

    def follow(self, link):
        # Only the bundled guide can offer this local action. Opening a URL
        # directly never starts a report or changes the clipboard.
        if self.path == TROUBLESHOOTING and link == QUrl('#review-report'):
            ReportSheet(self)
            return
        url = QUrl(_ROOT + (self.path if self.path in DOCS else '')).resolved(link)
        if not url.isValid() or url.userInfo():
            return
        if self.path == TROUBLESHOOTING and url.toString() in (ISSUES, NEW_ISSUE):
            self.navigate(url, new=True)
        elif self.reader.manual_info and url.scheme() in ('http', 'https') and url.host():
            self.navigate(url)
        elif url.scheme() == 'qute' and not url.hasQuery():
            path = url.path().removeprefix('/')
            if url.authority() == 'help' and (path in ('', 'index.html') or path in DOCS or path in HELP_IMAGES):
                if url == self.tab.url():
                    self.set_url(url, revisit=True)
                else:
                    self.navigate(url)
            elif (url.authority() in ('settings', 'version', 'bindings', 'bookmarks', 'history', 'tabs')
                  and url.path() in ('', '/')):
                self.navigate(url)

    def set_url(self, url, *, revisit=False):
        path = url.path().removeprefix('/')
        if not path or path == 'index.html' and path not in DOCS:
            path = GETTING_STARTED
        # Bookmarks from before the guide moved out of Quick Start.
        if path == 'quickstart.html' and (url.fragment() in ('work-with-tabs', 'run-a-command', 'find-text')
                                         or url.fragment() == 'open-a-page' and not guides.LIVE_QUICKSTART):
            path = GETTING_STARTED
        # A command can mount the reader before Chromium announces the URL.
        # Don't clear a query already typed into that same page.
        if not revisit and url == self._url:
            return
        self._restored = None
        self.reader.jump_offset = None
        self._url = url
        changed = path != self.path
        self.path, self.fragment = path, url.fragment()
        self._close_search()
        self.toc_open = False
        if changed:
            self.title = self.reader.set_topic(path)
        self.category = DOCS[REFERENCE] if self.reader.manual_info else DOCS[path]
        self._select_category()
        self.pending_jump = True
        if self.isVisible():
            self._layout()
        if changed:
            self.render()
        if self.isVisible():
            self.jump(revisit=revisit)

    def jump(self, *, revisit=False):
        self.pending_jump = False
        self.reader.jump()
        # Opening the exact topic already on screen creates no history entry.
        # Show the article now; / can still bring the results back.
        if self._searches and not revisit:
            history = self.tab.history
            slot = history.current_idx()
            saved = self._searches.get(slot)
            if saved and saved.origin == self._url and history.can_go_forward():
                self.find()
            elif saved:
                del self._searches[slot]

    def showEvent(self, event):
        super().showEvent(event)
        if self.pending_render:
            self.render()
        if self.pending_jump:
            self.jump()

    def copy_link(self):
        url = QUrl(_ROOT + self.path)
        anchor = self.reader.visible_anchor
        if anchor:
            url.setFragment(anchor)
        QApplication.clipboard().setText(url.toString())
        message.info('Section link copied' if anchor else 'Page link copied')

    def _select_category(self):
        for title, button in self.nav.items():
            button.setChecked(self.results.isHidden() and title == self.category)

    def category_menu(self):
        items = [(title, 'check' if title == self.category else symbol, partial(self.choose, title))
                 for title, symbol in self.sections.items()]
        items.extend((None, ('Keyboard shortcuts', 'keyboard', partial(self.go, SHORTCUTS)),
                      (HOME_TITLE, 'house', self.home.activate)))
        self.menu(self.categories, HELP_TITLE, 'books', items, wide=True)

    def size_menu(self):
        self.menu(self.sizes, 'Text size', 'text-aa', [
            (name, 'check' if px == self.size_px else 'text-aa', partial(self.set_size, px))
            for name, px in (('Small', 15), ('Default', 17), ('Large', 21), ('Extra large', 24))])

    def set_size(self, px):
        if self.size_px != px:
            self.size_px = px
            self.render()

    def toggle_contents(self):
        closing = self.toc_open or self.contents.hasFocus()
        self._close_search()
        self.toc_open = not closing and not self.side
        self._layout()
        if not closing:
            self.contents.setFocus(Qt.FocusReason.TabFocusReason)
            self.contents.scrollToItem(self.contents.currentItem())

    def eventFilter(self, watched, event):
        if watched is self.field and event.type() == QEvent.Type.MouseButtonPress and self.results.isHidden():
            self.find()
        elif watched is self.contents and event.type() == QEvent.Type.FocusOut and self.side:
            # A toolbar click ends keyboard preview without opening its row.
            self.reader.track()
        return super().eventFilter(watched, event)

    def find(self, query=''):
        slot = self.tab.history.current_idx()
        if query:
            self._searches.pop(slot, None)
            self._restored = None
            self.field.setText(query)
        elif self.results.isHidden():
            saved = self._searches.get(slot)
            if saved and saved.query:
                self.field.setText(saved.query)
            else:
                self.search('', suggest=True)
            if saved:
                index = self.rows.index(saved.row)
                self.results.setCurrentIndex(index)
                self.results.verticalScrollBar().setValue(saved.offset)
                self.results.scrollTo(index)
                self._restored = slot
        self.field.setFocus()
        self.field.selectAll()

    def _close_search(self):
        if self.field.text():
            self.field.clear()
        elif not self.results.isHidden():
            self.search('')
        self.setFocus()

    def search(self, query, *, suggest=False):
        if self._restored is not None:
            del self._searches[self._restored]
            self._restored = None
        self.clear_search.setVisible(bool(query))
        self.searching = bool(query.strip())
        self.query = Search(query) if self.searching else None
        self.toc_open = False
        if self.query:
            found, headers = self.query.results(guides.catalog())
        else:
            found, headers = guides.suggestions() if suggest else [], {}
        self.rows.replace(found, headers)
        self.results.setVisible(self.searching or suggest)
        # The shortcuts page unmounts Help. On Back the router
        # focuses the newly mounted page after its saved search has been restored.
        self.setFocusProxy(self.field if self.searching or suggest else None)
        self.results.setAccessibleName('Suggested topics' if suggest else 'Search results')
        if found:
            self.results.setCurrentIndex(self.rows.index(0))
            self.results.scrollToTop()
        self._select_category()
        self._layout()

    def open_result(self, index):
        if index.isValid():
            path = self.rows.items[index.row()].path
            if not self.tab.navigation_blocked():
                slot = self.tab.history.current_idx()
                self._searches[slot] = _SearchPosition(
                    self._url, self.field.text(), index.row(), self.results.verticalScrollBar().value())
            self.go(path)

    def open_section(self, item):
        if item is not None:
            self.go('#' + self.anchors[self.contents.row(item)])

    def render(self):
        if self.path is None:
            return
        self.pending_render = not self.isVisible()
        if self.pending_render:
            return
        old, has_sections = self.reader.populate()
        self.link.label('Copy section link' if has_sections else 'Copy page link', 'link-simple')
        self._layout()
        self.reader.restore_position(old)

    def _advance(self, forward, focus):
        if not self.dialog and not self.notice.isHidden() and not forward and (
                focus is self or (focus is self.reader and not self.reader.textCursor().hasSelection())):
            self.notice.setFocus(Qt.FocusReason.BacktabFocusReason)
        elif not self.dialog and not self.reader.isHidden() and focus in (self, self.reader, self.notice):
            self.reader.next_link(forward)
        else:
            super()._advance(forward, focus)

    def show_keys(self):
        self.shortcuts([('/ or Ctrl + F', 'See suggested topics or search Help.'),
                        ('→', 'Focus On this page.'), ('↑  ↓', 'Choose a result or section.'),
                        ('←', 'Return to the article without opening a section.'),
                        ('j  k', 'Scroll down or up.'), ('Tab / Shift + Tab', 'Focus the next or previous link.'),
                        ('Enter', 'Open a link, result or section.'), ('H / L', 'Go back or forward.'),
                        ('Esc', 'Close search or sections.')])

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        sections = self.contents.hasFocus() or self.toc_open
        if key == _KEY.Key_F and mods == _MOD.ControlModifier:
            self.find()
        elif key == _KEY.Key_Escape and (not self.results.isHidden() or sections or self.field.hasFocus()):
            if sections:
                self.toggle_contents()
            else:
                self._close_search()
        elif not self.results.isHidden() and not mods and key in (_KEY.Key_Down, _KEY.Key_Up):
            row = self.results.currentIndex().row() + (1 if key == _KEY.Key_Down else -1)
            if 0 <= row < len(self.rows.items):
                self.results.setCurrentIndex(self.rows.index(row))
        elif not self.results.isHidden() and not mods and key in (_KEY.Key_Return, _KEY.Key_Enter):
            self.open_result(self.results.currentIndex())
        elif self.notice.hasFocus() and not mods and key in (_KEY.Key_Return, _KEY.Key_Enter):
            self._open_malgarin()
        elif self.field.hasFocus():
            return False
        elif not mods and key == _KEY.Key_Right and self.reader.isVisible() and self.anchors:
            if not sections:
                self.toggle_contents()
        elif sections and not mods and key == _KEY.Key_Left:
            self.toggle_contents()
        elif sections and not mods and key in (_KEY.Key_Down, _KEY.Key_Up, _KEY.Key_J, _KEY.Key_K):
            row = self.contents.currentRow() + (1 if key in (_KEY.Key_Down, _KEY.Key_J) else -1)
            self.contents.setCurrentRow(max(0, min(self.contents.count() - 1, row)))
        elif sections and not mods and key in (_KEY.Key_Home, _KEY.Key_End, _KEY.Key_PageUp, _KEY.Key_PageDown):
            self.contents.keyPressEvent(event)
        elif sections and not mods and key in (_KEY.Key_Return, _KEY.Key_Enter):
            self.open_section(self.contents.currentItem())
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif key == _KEY.Key_Question or event.text() == '?':
            self.show_keys()
        elif key == _KEY.Key_C and mods == _MOD.ControlModifier and self.reader.textCursor().hasSelection():
            self.reader.copy()
        elif mods:
            return False
        elif key in (_KEY.Key_J, _KEY.Key_K, _KEY.Key_Down, _KEY.Key_Up):
            self.reader.scroll_by(64 if key in (_KEY.Key_J, _KEY.Key_Down) else -64)
        elif key in (_KEY.Key_PageDown, _KEY.Key_PageUp, _KEY.Key_Space):
            self.reader.scroll_by(max(40, self.reader.height() - 45) * (-1 if key == _KEY.Key_PageUp else 1))
        elif key in (_KEY.Key_Home, _KEY.Key_End):
            bar = self.reader.verticalScrollBar()
            bar.setValue(0 if key == _KEY.Key_Home else bar.maximum())
        elif key in (_KEY.Key_Return, _KEY.Key_Enter) and self.reader.hasFocus():
            self.reader.open_link()
        else:
            return False
        return True

    def retheme(self):
        super().retheme()
        c = self.ink
        self.reader.setStyleSheet(scrollbar(c) + f'''
            QTextBrowser {{border:0; background:transparent; color:{c.label};
                          selection-background-color:{c.selectededge}; selection-color:{c.strong}}}
        ''')
        face = font(14)
        self.notice.setFont(face)
        self.notice.setStyleSheet(f'''
            QLabel {{color:{c.label}; background:transparent; padding:2px 0 2px 10px;
                    border:1px solid transparent; border-left:2px solid {c.accent}}}
            QLabel:focus {{border-color:{c.accent}}}
        ''')
        self.contents.setStyleSheet(scrollbar(c) + f'''
            QListWidget {{background:transparent; border:1px solid transparent; border-radius:8px;
                         outline:none; color:{c.label};
                         font:{face.pixelSize()}px '{face.family()}'}}
            QListWidget:focus {{border-color:{c.accent}}}
            QListWidget::item {{padding:{8 + spacing() // 2}px 12px; border-left:2px solid {self.outline}}}
            QListWidget::item:hover {{background:{self.control}}}
            QListWidget::item:selected {{background:{c.selected}; color:{c.accent}; border-left-color:{c.accent};
                                        border-top-right-radius:8px; border-bottom-right-radius:8px}}
        ''')
        self.render()
        self.example.update()

    def _section_title(self):
        if not self.results.isHidden():
            return self.results.accessibleName()
        return 'On this page' if self.toc_open else self.title

    def _layout_tools(self, x, end, mid):
        width = self.content_width
        self.side = width >= 754 and bool(self.contents.count())
        if self.side:
            self.toc_open = False
        elif self.contents.hasFocus() and self.results.isHidden():
            self.toc_open = True
        self.shortcuts_link.setVisible(bool(self.rail))
        self.on_page.setVisible(not self.side and bool(self.contents.count()) and self.results.isHidden())
        self.on_page.setChecked(self.toc_open)
        self.link.setVisible(self.results.isHidden() and not self.toc_open)
        self.sizes.setVisible(self.results.isHidden() and not self.toc_open)
        right = end
        if not self.rail:
            y = self.panel.y() + 10
            self.options.setGeometry(end - 40, y, 40, 40)
            self.sizes.setGeometry(end - 88, y, 40, 40)
            self.field.setGeometry(x + 48, y, max(1, width - (96 if self.sizes.isHidden() else 144)), 40)
        else:
            self.options.setGeometry(right - 40, mid - 20, 40, 40)
            right -= 48
        self.options.show()
        if not self.on_page.isHidden():
            self.on_page.setGeometry(right - 40, mid - 20, 40, 40)
            right -= 48
        if not self.link.isHidden():
            self.link.setGeometry(right - 40, mid - 20, 40, 40)
            right -= 48
        if self.rail and not self.sizes.isHidden():
            size_width = QFontMetrics(font(15, 500)).horizontalAdvance(self.sizes.text()) + 82
            if right - self.heading.x() < size_width + (345 if self.in_rail else 545):
                size_width = 40
            self.sizes.setGeometry(right - size_width, mid - 20, size_width, 40)
            right -= size_width + 10
        if self.rail and not self.in_rail:
            field_width = min(328, max(168, right - self.heading.x() - 340))
            self.field.setGeometry(right - field_width, mid - 20, field_width, 40)
            right -= field_width + 10
        self.heading.setRight(right - 5)
        self.field.setPlaceholderText('Search' if self.field.width() < 180 else 'Search Help')
        return self.shortcuts_link

    def _layout(self):
        super()._layout()
        x, top = self.results.x() + 8, self.results.y()
        width = self.content_width
        end = x + width
        reading = self.results.isHidden() and not self.toc_open
        self.notice.setVisible(reading and self.reader.manual_info is not None)
        self.reader.setVisible(reading)
        self.contents.setVisible(self.results.isHidden() and (self.side or self.toc_open))
        self.support.setVisible(not self.contents.isHidden())
        if reading:
            self.foot = footer(self, x, end, self.hints, self.help, bottom=self.panel.bottom() + 1)
            if not self.anchors:
                self.hints[-1][0].hide()
        else:
            for hint, _ in self.hints:
                hint.hide()
            self.help.hide()
            self.foot = self.panel.bottom() - 12
        if not self.results.isHidden():
            return
        top += 23 if self.rail else 15
        if not self.notice.isHidden():
            height = self.notice.heightForWidth(width)
            self.notice.setGeometry(x, top, width, height)
            top += height + 16
        margin = min(250, max(198, width // 4)) if self.side else 0
        reader_width = width - (margin + 35 if self.side else 0)
        old_width = self.reader.width()
        self.reader.setGeometry(x, top, max(1, reader_width), max(1, self.foot - top - 8))
        if not self.contents.isHidden():
            side_x = end - margin if self.side else x
            side_top = top + 37 if self.side else top
            self.contents.setGeometry(side_x, side_top, end - side_x, max(1, self.foot - side_top - 68))
            self.support.setGeometry(side_x, self.foot - 55, min(158, end - side_x), 40)
        if old_width != self.reader.width() and not self.reader.image.isNull():
            self.render()
        self.reader.track()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.results.isHidden():
            return
        with QPainter(self) as p:
            x = self.reader.x()
            if not self.toc_open:
                p.fillRect(x, self.foot, self.content_width, 1, QColor(self.divider))
            if self.side:
                left, y = self.contents.x(), self.contents.y() - 25
                glyph(p, 'list-dashes', self.ink.muted, left + 10, y, 18)
                text(p, left + 29, y, self.contents.width() - 29, 'On this page', self.ink.strong, 15, 600)
            if not self.support.isHidden():
                p.fillRect(self.contents.x(), self.support.y() - 8, self.contents.width(), 1, QColor(self.divider))
