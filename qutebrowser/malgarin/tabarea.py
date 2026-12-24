# SPDX-License-Identifier: GPL-3.0-or-later

"""Place a single Sidebar or Cove beside (or over) the live browser pages."""

from qutebrowser.qt.core import QRect, QSize, Qt, pyqtSignal
from qutebrowser.qt.widgets import QBoxLayout, QFrame, QHBoxLayout, QToolButton, QWidget

from qutebrowser.config import config, stylesheet
from qutebrowser.malgarin import icons, spacemenu, splitcommands, typography
from qutebrowser.malgarin.motion import ChromeMotion
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.malgarin.veto.shield import Shield
from qutebrowser.malgarin.visibility import EdgeReveal


class TabArea(QWidget):

    """Own layout and edge reveal without reparenting pages on a switch."""

    command = pyqtSignal(str)
    STYLESHEET = """
        #tabRail, TabStrip {
            background: {{ conf.colors.tabs.bar.bg }};
            font: {{ conf.fonts.tabs.selected }};
        }
        QToolButton {
            color: {{ qcolor_to_qsscolor(conf.colors.tabs.indicator.stop) }};
            border: none;
            border-radius: 6px;
        }
        QToolButton:hover { background: {{ qcolor_to_qsscolor(conf.colors.tabs.selected.odd.bg) }}; }
    """

    def __init__(self, browser, parent):
        super().__init__(parent)
        self._tabs = browser.widget
        self._tabs.setParent(self)
        self._rail = QFrame(self)
        self._rail.setObjectName('tabRail')
        splits = SplitController(parent)
        self._strip = TabStrip(browser, self._rail, splits)
        self._strip.setMinimumSize(1, 1)
        self._layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self._rail)
        self._layout.setSpacing(3)
        self._tools = QHBoxLayout()
        # Five 32 px buttons, four gaps and the sidebar margins fit in 178 px.
        self._tools.setSpacing(1)
        self._switch = self._button('malgarin-layout')
        self._folders = self._button()
        self._folders.clicked.connect(self._space_menu)
        self._strip.spaces.marks_changed.connect(self._update_marks)
        self._update_marks()
        self._split = self._button()
        self._split.setToolTip('Split view')
        self._split.setAccessibleName('Split view')
        self._split.clicked.connect(self._split_menu)
        self._shield = Shield(parent, self._button())
        self._shield.visibility_changed.connect(self._arrange)
        self._tools.addStretch()
        self._new = self._button('malgarin-new-tab')
        self._new.setToolTip('New tab')
        self._new.setAccessibleName('New tab')
        self._layout.addLayout(self._tools)
        self._layout.addWidget(self._strip, 1)
        stylesheet.set_register(self._rail, self.STYLESHEET)
        self._strip.ensurePolished()

        self._mode = config.val.tabs.show
        self._edge = self._chrome = None
        browser.new_tab.connect(self._arrange)
        self._tabs.tab_removed.connect(self._arrange)
        browser.current_tab_changed.connect(self._current_changed)
        browser.cur_fullscreen_requested.connect(self._fullscreen_changed)
        config.instance.changed.connect(self._config_changed)
        self._configure()

    def install_motion(self, profile):
        self._edge = EdgeReveal(self, self._rail, profile.motion)
        self._chrome = ChromeMotion(self, self._rail, profile)

    def set_mode(self, mode):
        """Apply temporary visibility without touching the saved preference."""
        self._mode = mode
        self._arrange()

    def _fullscreen_changed(self):
        self._chrome.finish()

    def _space_menu(self):
        pos = self._folders.mapToGlobal(self._folders.rect().bottomLeft())
        spacemenu.show(self.window(), self._strip.spaces, pos)

    def _split_menu(self):
        pos = self._split.mapToGlobal(self._split.rect().bottomLeft())
        splitcommands.show_menu(self.window(), pos)

    def _update_marks(self):
        count = len(self._strip.spaces.marked)
        label = f'Spaces: {count} marked' if count else 'Spaces'
        self._folders.setToolTip(label)
        self._folders.setAccessibleName(label)
        self._folders.setText(str(count) if count < 100 else '99+')
        style = Qt.ToolButtonStyle.ToolButtonTextOnly if count else Qt.ToolButtonStyle.ToolButtonIconOnly
        self._folders.setToolButtonStyle(style)

    def _button(self, command=None):
        button = QToolButton(self._rail)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedSize(32, 32)
        button.setIconSize(QSize(18, 18))
        if command is not None:
            button.clicked.connect(lambda: self.command.emit(command))
        self._tools.addWidget(button)
        return button

    def _config_changed(self, option):
        if option in ('malgarin.tab_bar', 'tabs.position', 'tabs.show'):
            self._configure()
        elif option == 'statusbar.show':
            self._chrome.finish()
        elif option == 'tabs.width':
            self._arrange()
        elif option == 'colors.tabs.odd.fg':
            self._icons()
            self._strip.viewport().update()
        elif option == 'malgarin.density' or option.startswith('fonts.tabs.'):
            self._arrange()
            self._strip.reflow()
        elif option.startswith('colors.tabs.') or option in ('malgarin.sleep_indicator', 'tabs.indicator.width'):
            self._strip.viewport().update()

    def _icons(self):
        color = config.cache['colors.tabs.odd.fg'].name()
        name = 'rows' if self._strip.sidebar else 'sidebar-simple'
        self._switch.setIcon(icons.glyph(name, color))
        self._folders.setIcon(icons.glyph('folders', color))
        self._split.setIcon(icons.glyph('columns', color))
        self._shield.refresh()
        self._new.setIcon(icons.glyph('plus', color))

    def _configure(self):
        layout = config.val.malgarin.tab_bar
        bar = self._tabs.tab_bar()
        bar.presented_elsewhere = layout != 'native'
        bar.maybe_hide()
        self._strip.sidebar = sidebar = layout == 'sidebar'
        self._right = config.instance.get_str('tabs.position') == 'right'
        self._layout.setDirection(QBoxLayout.Direction.TopToBottom if sidebar
                                  else QBoxLayout.Direction.RightToLeft)
        margins = (7, 7, 7, 7) if sidebar else (6, 3, 6, 3)
        self._layout.setContentsMargins(*margins)
        text = 'Switch to Cove' if sidebar else 'Switch to Sidebar'
        self._switch.setAccessibleName(text)
        self._switch.setToolTip(text)
        self._icons()
        if self._chrome is None:
            self._arrange()
        else:
            self._chrome.finish()
        self._strip.reflow()

    def _current_changed(self):
        self._arrange()
        self._edge.switched()

    def _arrange(self):
        mode = self._mode
        tab = self._tabs.currentWidget()
        enabled = (self._tabs.tab_bar().presented_elsewhere and mode != 'never' and
                   (mode != 'multiple' or self._tabs.count() > 1) and
                   not (tab and tab.data.fullscreen))
        auto = enabled and mode == 'switching'
        bounds = QRect()
        page = self.rect()
        if enabled:
            if self._strip.sidebar:
                size = str(config.cache['tabs.width'])
                width = self.width() * int(size[:-1]) // 100 if size.endswith('%') else int(size)
                minimum = self._tools.minimumSize().width() + 2 * self._layout.contentsMargins().left()
                limit = self.width() if auto else self.width() // 2
                width = min(self.width(), max(minimum, min(width, limit)))
                x = self.width() - width if self._right else 0
                bounds = QRect(x, 0, width, self.height())
                if not auto:
                    page = QRect(0 if self._right else width, 0, self.width() - width, self.height())
            else:
                height = max(64, self._strip.font_height() + 28) + typography.spacing()
                bounds = QRect(0, 0, self.width(), height)
                if not auto:
                    page.setTop(height)
        self._tabs.setGeometry(page)
        if self._edge is not None:
            edge = ('right' if self._right else 'left') if self._strip.sidebar else 'top'
            self._edge.layout(edge if auto else None, bounds)
        if not auto:
            if enabled:
                self._rail.setGeometry(bounds)
            self._rail.setVisible(enabled)
        elif self._edge is None:
            self._rail.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def showEvent(self, event):
        super().showEvent(event)
        self.window().windowHandle().installEventFilter(self._edge)
        self._arrange()
