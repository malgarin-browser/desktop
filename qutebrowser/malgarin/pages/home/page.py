# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin Home: local favorites, recent visits and one way into Malgarin search."""
from datetime import datetime
from functools import partial

from qutebrowser.browser import history
from qutebrowser.config import config
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.typography import font
from qutebrowser.misc import sql
from qutebrowser.qt.core import QPointF, Qt, QTimer, QUrl
from qutebrowser.qt.gui import QColor, QFont, QLinearGradient, QPainter, QRadialGradient
from qutebrowser.qt.widgets import QFrame, QLabel, QScrollArea, QWidget
from qutebrowser.utils import message

from ..addresses import BROWSER_PAGES, HOME_TITLE
from ..backgrounds.rendering import wallpaper
from ..base import Page
from ..shared.background import BackgroundPicker
from .controls import AddFavorite, Favorite, OpenSearch, Recents, Trail, Visit
from .preferences import Options


_CENTER = Qt.AlignmentFlag.AlignCenter
_MOD = Qt.KeyboardModifier
_KEY = Qt.Key


def _recent():
    # CompletionHistory is indexed newest-first, unique by URL and populated
    # only for non-redirects. Re-check exclusions which may have changed live.
    settings = config.val.completion.web_history
    if not settings.max_items:
        return []
    rows = history.web_history.database.query(
        "SELECT url, title, last_atime FROM CompletionHistory "
        "WHERE url LIKE 'https://%' OR url LIKE 'http://%' "
        "ORDER BY last_atime DESC, rowid DESC LIMIT :size").run(size=settings.max_items)
    excluded = settings.exclude
    visits = []
    for row in rows:
        url = QUrl(row.url)
        if (not url.isValid() or not url.host() or url.userInfo()
                or any(pattern.matches(url) for pattern in excluded)):
            continue
        visits.append((url, row.title.strip() or url.host(), row.last_atime))
        if len(visits) == 3:
            break
    return visits


class StartPage(Page):
    kind = 'start'

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.intro = QWidget(self)
        self.clock = QLabel(self.intro)
        self.date = QLabel(self.intro)
        self.search = OpenSearch(self, self.intro, 'Open Malgarin', self.focus_search)
        self.search.setToolTip('Open Malgarin (o or Ctrl+L)')
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = Trail(self)
        self.scroll.setWidget(self.body)
        self.body.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        self.favorites = []
        self.recent = Recents(self, self, 'Recently visited', self._toggle_recent)
        self.recent.setCheckable(True)
        self.add = AddFavorite(self, self, 'Add favorite', lambda: self.edit_link('favorite', '', '', self.save_favorite))
        self.empty = QLabel(self.body)
        self.visits = [Visit(self, '') for _ in range(3)]
        self.empty.setAlignment(_CENTER)
        if not self.host.is_private:
            history.web_history.completion.changed.connect(self._history_changed)
        config.instance.changed.connect(self._setting)
        self.preferences = None
        self.profile.home.changed.connect(self._apply)
        try:
            options = self.profile.home.load()
        except (ValueError, OSError) as exc:
            message.error(f'Could not load {HOME_TITLE} settings: {exc}')
            options = Options(show_recent=False)
        self._apply(options)

    def _apply(self, options):
        previous, self.preferences = self.preferences, options
        self.home.setVisible(config.val.malgarin.tab_bar == 'sidebar')
        self.history_button.setVisible(options.show_history)
        self.bookmarks_button.setVisible(options.show_bookmarks)
        self._layout_header()
        self.update(0, 0, self.width(), self.header_height)
        if (previous and previous.favorites == options.favorites
                and previous.show_favorites == options.show_favorites and previous.show_recent == options.show_recent):
            return
        for button in self.favorites:
            button.hide()
            button.deleteLater()
        self.favorites = []
        if options.show_favorites:
            previous = self.search
            for link in options.favorites:
                button = Favorite(self, link)
                self.favorites.append(button)
                QWidget.setTabOrder(previous, button)
                previous = button
            QWidget.setTabOrder(previous, self.add)
        self.add.setVisible(options.show_favorites)
        self.recent.setVisible(options.show_recent)
        if not options.show_recent:
            self.recent.setChecked(False)
        self._refresh()
        self._layout()

    def save_favorite(self, name, url, *, old=None):
        links = list(self.preferences.favorites)
        if old and old not in links:
            raise ValueError('This favorite changed in another window.')
        if any(link != old and url.matches(QUrl(link[1]), QUrl.UrlFormattingOption.StripTrailingSlash)
               for link in links):
            raise ValueError('This address is already a favorite.')
        pair = (name, url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
        if old:
            links[links.index(old)] = pair
        else:
            links.append(pair)
        self.profile.home.save(self.preferences, favorites=tuple(links))

    def edit_favorite(self, link):
        self.edit_link('favorite', *link, partial(self.save_favorite, old=link))

    def remove_favorite(self, link):
        def remove():
            favorites = list(self.preferences.favorites)
            if link not in favorites:
                raise ValueError('This favorite changed in another window.')
            favorites.remove(link)
            self.profile.home.save(self.preferences, favorites=tuple(favorites))
        self.confirm('Remove favorite?', link[0], remove)

    def navigation_menu(self):
        def keys(command):
            return ''.join(shortcuts.chords('normal', command))

        def destination(kind, command=None):
            page = BROWSER_PAGES[kind]
            url = f'qute://{kind}/'
            return page.title, page.glyph, partial(self.navigate, url), keys(command or 'open -t ' + url)

        self.menu(self.home, 'Malgarin', 'squares-four-fill', [
            ('Search', 'magnifying-glass', self.focus_search, keys('malgarin')),
            destination('tabs'), destination('history'), destination('bookmarks'),
            None, destination('settings'), destination('bindings'), destination('help', 'malgarin-help'),
            (BROWSER_PAGES['version'].title, 'info', partial(self.navigate, 'qute://version/')),
        ])

    def customize(self, anchor_button):
        def toggle(key):
            try:
                self.profile.home.save(self.preferences, **{key: not getattr(self.preferences, key)})
            except (OSError, ValueError) as exc:
                message.error(f'Could not save {HOME_TITLE} settings: {exc}')

        self.menu(anchor_button, self.options.accessibleName(), 'sliders-horizontal', [
            ('Background…', 'image', partial(BackgroundPicker, self)),
            ('Appearance', 'circle-half', self.appearance), None,
            ('Hide History' if self.preferences.show_history else 'Show History', self.history_button.glyph,
             partial(toggle, 'show_history')),
            ('Hide Bookmarks' if self.preferences.show_bookmarks else 'Show Bookmarks', self.bookmarks_button.glyph,
             partial(toggle, 'show_bookmarks')), None,
            ('Hide favorites' if self.preferences.show_favorites else 'Show favorites', 'star',
             partial(toggle, 'show_favorites')),
            ('Hide recent visits' if self.preferences.show_recent else 'Show recent visits', 'clock-counter-clockwise',
             partial(toggle, 'show_recent')),
        ])

    def _setting(self, name):
        if name == 'malgarin.background':
            self.update()
        elif name == 'malgarin.tab_bar':
            self.home.setVisible(config.val.malgarin.tab_bar == 'sidebar')
        elif name in ('completion.web_history.exclude', 'completion.web_history.max_items'):
            self._refresh()

    def _toggle_recent(self):
        self.scroll.verticalScrollBar().setValue(0)
        self._layout()

    def focus_search(self):
        self.controller.navigate('all', home=True)

    def set_searching(self, active):
        self.intro.setVisible(not active)
        self.update()
        if active and self.recent.isChecked():
            self.recent.setChecked(False)
            self._toggle_recent()

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers()
        if key == _KEY.Key_Escape and self.recent.isChecked():
            self.recent.click()
            self.recent.setFocus()
            return True
        button = self.focusWidget()
        if isinstance(button, Favorite):
            if key == _KEY.Key_Menu or (key == _KEY.Key_F10 and mods == _MOD.ShiftModifier):
                button.options(button)
                return True
            if key == _KEY.Key_Delete and not mods:
                self.remove_favorite(button.link)
                return True
        return False

    def _history_changed(self):
        if self.isVisible() and self.preferences.show_recent:
            self._refresh()

    def _refresh(self):
        rows = []
        text = 'No recent visits yet.'
        if self.host.is_private:
            text = 'History is hidden in private windows.'
        elif self.preferences.show_recent and self.isVisible():
            try:
                rows = _recent()
            except sql.KnownError:
                text = 'Could not read local history.'
        self.empty.setText(text)
        for index, button in enumerate(self.visits):
            button.set_visit(rows[index] if index < len(rows) else None, index == len(rows) - 1)
        self.recent.update()
        if self.recent.isChecked():
            self._layout()

    def _tick(self):
        now = datetime.now()
        self.clock.setText(now.strftime('%H:%M'))
        self.date.setText(now.strftime('%A, %B ') + str(now.day))
        for visit in self.visits:
            if visit.isVisible():
                visit.update()
        self.timer.start((60 - now.second) * 1000 - now.microsecond // 1000)

    def showEvent(self, event):
        super().showEvent(event)
        self._tick()
        self._refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def icons_changed(self):
        self.recent.update()
        for button in self.favorites:
            button.update()
        for button in self.visits:
            button.update()

    def retheme(self):
        super().retheme()
        ink = self.ink
        self.trail_color = '#3a6574' if self.light else '#a2e6ef'
        self.clock.setStyleSheet('color: ' + ink.strong)
        self.date.setStyleSheet('color: ' + ('#24455c' if self.light else '#e4f2fe'))
        self.empty.setFont(font(15))
        self.empty.setStyleSheet('color: ' + ink.muted)
        self.scroll.setStyleSheet(f'''
            QScrollArea {{ background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 7px; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 3px; min-height: 25px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        ''')
        self.search.update()
        self.body.update()
        self.add.update()
        self.icons_changed()

    @property
    def header_height(self):
        return 56 if self.width() < 690 or self.height() < 530 else 78

    def _layout_header(self):
        w, y = self.width(), self.header_height // 2 - 19
        pad = 30 if self.header_height == 78 else 8
        wide = w >= 540
        right = w - pad - (66 if wide else 55)
        for button, width in ((self.bookmarks_button, 136), (self.history_button, 107)):
            if button.isHidden():
                continue
            width = width if wide else 40
            right -= width
            button.setGeometry(right, y, width, 38)
            right -= 8 if wide else 2
        self._place_home(pad, y, right - pad)
        self.options.setGeometry(w - pad - 32, y, 38, 38)

    def paintEvent(self, event):
        p = QPainter(self)
        self._paint_background(p, event.rect())
        if not (self.history_button.isHidden() and self.bookmarks_button.isHidden()):
            color = QColor(self.ink.text)
            color.setAlphaF(.22)
            p.fillRect(self.options.x() - 12, self.header_height // 2 - 10, 1, 20, color)
        p.end()

    def _paint_background(self, p, rect):
        key = config.val.malgarin.background
        bar = self.host._tab_area.cove
        area = self.rect()
        if bar and bar.isVisible() and self.width() == bar.width():
            area.setTop(-bar.inset.height())
        if wallpaper(p, area, key, self.light):
            self._shade_photo(p, rect)
            return

        # A portrait crop can put the bright curtain directly behind the date.
        if not self.light and self.width() < 1.35 * self.height() and self.intro.isVisible():
            center = self.intro.pos() + self.date.geometry().center()
            shade = QRadialGradient(min(center.x(), 185), center.y(), max(255, self.height() * .46))
            shade.setColorAt(0, QColor(4, 17, 33, 172))
            shade.setColorAt(1, QColor(4, 17, 33, 0))
            p.fillRect(rect, shade)
        if len(self.favorites) > max(1, self.width() // 124):
            shade = QLinearGradient(0, self.scroll.y() - 12, 0, self.scroll.y() + 72)
            shade.setColorAt(0, QColor(0, 0, 0, 0))
            tint = QColor(self.ink.bg)
            tint.setAlpha(115)
            shade.setColorAt(1, tint)
            p.fillRect(rect, shade)

    def _shade_photo(self, p, rect):
        # Back the controls with the page color, leaving the center of the photo clear.
        tint = QColor(self.ink.bg)
        clear = QColor(tint)
        clear.setAlpha(0)
        tint.setAlpha(218)
        top = QLinearGradient(0, self.header_height * .6, 0, self.header_height * 2)
        top.setColorAt(0, tint)
        top.setColorAt(1, clear)
        p.fillRect(rect, top)
        if self.intro.isVisible():
            center = QPointF(self.intro.pos()) + QPointF(106, self.intro.height() / 2)
            halo = QRadialGradient(center, max(310, self.intro.height() * 1.65))
            halo.setColorAt(0, tint)
            tint.setAlpha(172)
            halo.setColorAt(.42, tint)
            halo.setColorAt(1, clear)
            p.fillRect(rect, halo)
        edge = self.scroll.y() if self.favorites and not self.recent.isChecked() else self.recent.y()
        bottom = QLinearGradient(0, edge - self.height() * .18, 0, self.height())
        bottom.setColorAt(0, clear)
        tint.setAlpha(196)
        bottom.setColorAt(.48, tint)
        tint.setAlpha(236)
        bottom.setColorAt(1, tint)
        p.fillRect(rect, bottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout()

    def _layout(self):
        w, h = self.width(), self.height()
        pad = 30 if self.header_height == 78 else 8
        footer = min(96, max(52, h // 8))
        self.add.setGeometry(w - pad - 136, h - footer // 2 - 20, 136, 40)
        self.recent.setGeometry(pad, h - footer // 2 - 20, min(250, w - 2 * pad - 136), 40)

        size = max(40, min(116, round(h * .142), w // 6))
        left = max(pad, round(w * .083) - 6)
        top = max(self.header_height, round(h * .25 - size * .66))
        face = font(size, 300)
        face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -size * .064)
        self.clock.setFont(face)
        self.date.setFont(font(min(20, max(15, size // 5)), 500))
        tall = h >= 400
        self.date.setVisible(tall)
        self.clock.setVisible(tall)
        self.clock.setGeometry(0, 0, w - left, round(size * 1.32))
        self.date.setGeometry(7, round(size * 1.26), w - left - 7, 30)
        offset = round(size * 1.60) + 18 if tall else 0
        self.search.setFont(font(18, 500))
        width = self.search.fontMetrics().horizontalAdvance(self.search.accessibleName()) + 65
        self.search.setGeometry(0, offset, width, 46)
        self.intro.setGeometry(left, top, w - left, offset + 46)

        bottom = h - footer
        if self.recent.isChecked():
            width = min(768, w - 2 * pad)
            height = min(176, max(1, bottom - self.header_height))
        else:
            width = w
            multiline = len(self.favorites) > max(1, w // 124)
            target = max(164 if multiline else 82, round(h * .232))
            height = min(target, max(1, bottom - self.intro.geometry().bottom() - 6))
        self.scroll.setGeometry((w - width) // 2, bottom - height, width, height)
        self.body.arrange(width, height)
