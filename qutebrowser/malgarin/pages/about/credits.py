# SPDX-License-Identifier: GPL-3.0-or-later

"""About Malgarin attribution. Read packaged notices without opening local file URLs."""
from functools import partial

import qutebrowser
from qutebrowser.qt.core import Qt
from qutebrowser.qt.widgets import QHBoxLayout, QPlainTextEdit, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget
from qutebrowser.utils import resources

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.typography import font

from ..help.articles import SOURCE
from ..shared import support
from ..shared.artwork import logo
from ..shared.scrollbar import scrollbar
from ..shared.widgets import Sheet


def _notice_text(content):
    # The bundled notices are hard-wrapped for terminals. Reflow paragraphs,
    # keeping headings separate so narrow windows don't wrap each line twice.
    paragraphs = []
    for block in content.strip().split('\n\n'):
        lines = block.strip().splitlines()
        if lines and lines[0].startswith('---'):
            paragraphs.append('\n'.join(lines))
            continue
        if len(lines) > 1 and len(lines[0]) < 32 and lines[0].isupper():
            paragraphs.append(lines.pop(0))
        paragraphs.append(' '.join(line.strip() for line in lines))
    return '\n\n'.join(paragraphs)


class CreditsSheet(Sheet):
    def __init__(self, page):
        super().__init__(page, 'Credits and licenses', 'Read GPL', partial(page.navigate, 'qute://gpl/'))
        self.cancel.setText('Done')
        self.card.setMaximumWidth(574)
        self.body.addSpacerItem(QSpacerItem(510, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.overview = QWidget(self.card)
        self.body.addWidget(self.overview)
        self.items = QVBoxLayout(self.overview)
        self.items.setContentsMargins(0, 0, 0, 0)
        self.items.setSpacing(3)
        self.external = []
        self.malgarin = self._project('Malgarin', support.MALGARIN_VERSION, 'Naol Selemon and contributors',
                                     'GPL v3 or later', SOURCE)
        self.malgarin.setPixmap(logo().pixmap(34, 34))
        self.items.addSpacing(12)
        self.browser = self._project('qutebrowser', qutebrowser.__version__, qutebrowser.__copyright__,
                                     'GPL v3 or later', 'https://github.com/qutebrowser/qutebrowser')
        self.items.addSpacing(12)
        self.items.addWidget(self.label('Software and artwork', 'section'))
        self._credit('Phosphor Icons', 'MIT license', 'icons/malgarin/LICENSE')
        self._credit('Geist typeface · The Geist Project Authors', 'SIL OFL 1.1',
                     'malgarin/orbit/assets/fonts/OFL.txt')
        self._credit('uBlock Origin · Raymond Hill and contributors', 'GPL v3 or later', self.save)
        self._credit('Mozilla Public Suffix List', 'MPL 2.0', 'https://mozilla.org/MPL/2.0/')
        self._credit('Photography · Unsplash', 'Unsplash License', 'https://unsplash.com/license')
        self._credit('Orbit Earth textures · three.js', 'Source',
                     'https://github.com/mrdoob/three.js/tree/dev/examples/textures/planets')
        planets = QHBoxLayout()
        planets.addWidget(self.label('Orbit maps · Recolored and relit'), 1)
        self._link(planets, 'Solar System Scope', 'https://www.solarsystemscope.com/textures/')
        self._link(planets, 'CC BY 4.0', 'https://creativecommons.org/licenses/by/4.0/')
        self.items.addLayout(planets)
        self.items.addWidget(self.label('The GNU General Public License permits redistribution and modification. '
                                        'This software comes without warranty.', 'note'))

        self.back = self.button(self.body, 'Back to credits', self._back)
        self.back.hide()
        self.notice = QPlainTextEdit(self.card)
        self.notice.setReadOnly(True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                            Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.notice.setTabChangesFocus(True)
        self.notice.setFixedHeight(max(160, min(420, page.height() - 250)))
        self.body.addWidget(self.notice)
        self.notice.hide()
        QWidget.setTabOrder(self.external[-1], self.cancel)
        QWidget.setTabOrder(self.cancel, self.submit)
        self.present(self.cancel)

    def _link(self, row, label, url, *, name=None):
        button = self.button(row, label, partial(self.page.navigate, url, new=True))
        button.setAccessibleName(name or label)
        button.setToolTip(url)
        button.setObjectName('link')
        button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.external.append(button)

    def _project(self, name, version, author, license_name, url):
        row = QHBoxLayout()
        row.setSpacing(12)
        mark = self.label('')
        mark.setFixedSize(36, 36)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(mark)
        copy = QVBoxLayout()
        copy.setSpacing(3)
        copy.addWidget(self.label(f'{name} {version}', 'project'))
        copy.addWidget(self.label(f'{author}\n{license_name}', 'byline'))
        row.addLayout(copy, 1)
        self._link(row, 'Source', url, name=f'{name} source code on GitHub')
        self.items.addLayout(row)
        return mark

    def _credit(self, name, license_name, target):
        row = QHBoxLayout()
        row.addWidget(self.label(name), 1)
        title = f'{name}: {license_name}'
        if isinstance(target, str) and target.startswith('https://'):
            self._link(row, license_name, target, name=title)
        else:
            action = target if callable(target) else lambda: self._read(button, target)
            button = self.button(row, license_name, action)
            button.setObjectName('link')
            button.setAccessibleName(title)
        self.items.addLayout(row)

    def _read(self, button, path):
        try:
            content = resources.read_file(path)
        except OSError:
            self.error.setText('The license file is missing or unreadable. Reinstall Malgarin to restore it.')
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return
        self.error.hide()
        self.origin = button
        self.notice.setAccessibleName(button.accessibleName())
        self.notice.setPlainText(_notice_text(content))
        self.overview.hide()
        self.submit.hide()
        self.back.show()
        self.notice.show()
        self.notice.setFocus()

    def _back(self):
        self.notice.hide()
        self.back.hide()
        self.overview.show()
        self.submit.show()
        self.origin.setFocus()

    def retheme(self):
        super().retheme()
        c = self.page.ink
        small = font(14)
        self.browser.setPixmap(icon('globe-simple', c.accent).pixmap(30, 30))
        for button in self.external:
            button.setIcon(icon('arrow-up-right', c.accent))
        self.setStyleSheet(self.styleSheet() + scrollbar(c) + f'''
            QLabel#project, QLabel#section {{ color: {c.strong}; font-size: {font(16).pixelSize()}px; font-weight: 600; }}
            QLabel#section {{ border-top: 1px solid {c.rule}; padding: 14px 0 6px; }}
            QLabel#byline, QLabel#note {{ color: {c.muted}; font-size: {small.pixelSize()}px; }}
            QLabel#note {{ border-top: 1px solid {c.rule}; padding-top: 12px; }}
            QPushButton#link {{ color: {c.accent}; background: transparent; padding: 0 6px; font-size: {small.pixelSize()}px; }}
            QPushButton#link:focus, QPushButton#link:hover {{ background: {c.selected}; border-color: {c.accent}; }}
            QPlainTextEdit {{ color: {c.text}; background: {c.field}; border: 1px solid {c.edge};
                border-radius: 10px; padding: 10px; font: {small.pixelSize()}px "{small.family()}"; }}
            QPlainTextEdit:focus {{ border-color: {c.accent}; }}''')
