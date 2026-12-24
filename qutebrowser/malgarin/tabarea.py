# SPDX-License-Identifier: GPL-3.0-or-later

"""Place a single Sidebar or Cove beside (or over) the live browser pages."""

from qutebrowser.qt.core import QRect, QSize, Qt, pyqtSignal
from qutebrowser.qt.widgets import QFrame, QToolButton, QWidget

from qutebrowser.config import config, stylesheet
from qutebrowser.malgarin.motion import ChromeMotion
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.malgarin.veto.shield import Shield
from qutebrowser.malgarin.visibility import EdgeReveal


class TabArea(QWidget):

    """Own layout and edge reveal without reparenting pages on a switch."""

    command = pyqtSignal(str)
    STYLESHEET = """
        TabStrip {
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
        self.cove = None
        self._veto = QToolButton(self._rail)
        self._veto.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._veto.setFixedSize(28, 28)
        self._veto.setIconSize(QSize(18, 18))
        self._shield = Shield(parent, self._veto)
        self._shield.visibility_changed.connect(self._place_shield)
        stylesheet.set_register(self._rail, self.STYLESHEET)
        self._strip.ensurePolished()
        self._strip.command.connect(self.command)

        self._mode = config.val.tabs.show
        self._edge = self._chrome = None
        browser.new_tab.connect(self._arrange)
        self._tabs.tab_removed.connect(self._arrange)
        browser.current_tab_changed.connect(self._current_changed)
        browser.cur_fullscreen_requested.connect(self._fullscreen_changed)
        config.instance.changed.connect(self._config_changed)
        self._configure()

    def install_motion(self, profile):
        self._strip.install(self, profile, self._veto)
        self._strip.grip.resized.connect(self._arrange)
        profile.interface_changed.connect(self._interface_changed)
        self._veto.setParent(self._strip.stations.footer)
        self._edge = EdgeReveal(self, self._rail, profile.motion)
        self._chrome = ChromeMotion(self, self._rail, profile)
        self._configure()

    def _interface_changed(self):
        if self.cove is not None:
            self.cove.retheme()
        self._arrange()

    def _choose_view(self, layout):
        strip = self._strip
        strip.reset_gesture()
        strip.sidebar = layout == 'sidebar'
        strip.setVisible(strip.sidebar)
        if strip.profile is None:
            return  # The profile is attached synchronously before tabs open.
        if layout == 'top' and self.cove is None:
            from qutebrowser.malgarin.cove.bar import TopBar
            self._veto.removeEventFilter(strip.rail)
            self.cove = TopBar(self._rail, strip)
            self.cove.show()
        elif layout != 'top' and self.cove is not None:
            previous, self.cove = self.cove, None
            previous.dispose()
            self._rail.clearMask()
            self._veto.setParent(strip.stations.footer)
            self._veto.installEventFilter(strip.rail)
        self._shield.refresh()

    def _place_shield(self):
        if self.cove is not None:
            self.cove.schedule()
        elif self._strip.sidebar and self._strip.isVisible():
            self._strip.place_footer()

    def reveal_cove(self):
        if self.cove is None:
            return False
        return self._edge.reveal_top() or self._rail.isVisible()

    def set_mode(self, mode):
        """Apply temporary visibility without touching the saved preference."""
        self._mode = mode
        self._arrange()

    def _fullscreen_changed(self):
        self._chrome.finish()

    def set_inset(self, height):
        """Only Cove's clearance animates. The page stack stays in this window."""
        page = self.rect()
        page.setTop(height)
        self._tabs.setGeometry(page)

    def _config_changed(self, option):
        if option in ('malgarin.tab_bar', 'tabs.position', 'tabs.show'):
            self._configure()
        elif option == 'statusbar.show':
            self._chrome.finish()
        elif option == 'tabs.width':
            self._strip.grip.configured_width_changed()
            self._arrange()
        elif option == 'colors.tabs.odd.fg':
            self._shield.refresh()
            self._strip.viewport().update()
        elif option == 'malgarin.tab_layout' or option.startswith('fonts.tabs.') or option == 'tabs.padding':
            self._interface_changed()
            self._strip.reflow()
        elif option.startswith('colors.tabs.') or option in ('malgarin.sleep_indicator', 'tabs.indicator.width'):
            self._strip.viewport().update()

    def _configure(self):
        layout = config.val.malgarin.tab_bar
        bar = self._tabs.tab_bar()
        bar.presented_elsewhere = layout != 'native'
        bar.maybe_hide()
        self._choose_view(layout)
        self._right = config.instance.get_str('tabs.position') == 'right'
        self._strip.right = self._right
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
        if self.cove is not None:
            self.cove.inset.resize(self.width(), self.cove.inset.height())
            self.cove.inset.set_docked(enabled and not auto)
        if enabled:
            if self._strip.sidebar:
                if self._strip.profile is None:
                    return  # The per-profile width is installed before the window is shown.
                width = self._strip.grip.width_for(self.width(), auto)
                x = self.width() - width if self._right else 0
                bounds = QRect(x, 0, width, self.height())
                if not auto:
                    page = QRect(0 if self._right else width, 0, self.width() - width, self.height())
            else:
                if self.cove is None:
                    return
                bounds = QRect(0, 0, self.width(), self.cove.height())
                self.cove.resize(bounds.size())
                page.setTop(self.cove.inset.height())
        self._tabs.setGeometry(page)
        if self._edge is not None:
            edge = ('right' if self._right else 'left') if self._strip.sidebar else 'top'
            self._edge.layout(edge if auto else None, bounds)
            if self._strip.sidebar and enabled:
                self._strip.resize(bounds.size())
            # Reserve the full switching rail even while it glides offscreen.
            self._strip.batch.place(bounds.width() if auto and self._strip.sidebar else 0)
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
