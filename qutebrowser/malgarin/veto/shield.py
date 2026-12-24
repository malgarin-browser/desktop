# SPDX-License-Identifier: GPL-3.0-or-later

"""Veto controls for the current document, never a hovered link."""

from qutebrowser.qt.core import QObject, QUrl, pyqtSignal
from qutebrowser.qt.widgets import QMenu

from qutebrowser.config import config
from qutebrowser.malgarin import icons, veto
from qutebrowser.utils import message


class Shield(QObject):

    """Share one tool button between Sidebar and Cove in this window."""

    visibility_changed = pyqtSignal()

    def __init__(self, window, button):
        super().__init__(button)
        self._window = window
        self._browser = window.tabbed_browser
        self._button = button
        self._protection = None
        button.setObjectName('veto-shield')
        button.hide()
        button.clicked.connect(self._open)
        self._browser.widget.currentChanged.connect(self.refresh)
        self._browser.cur_url_changed.connect(self.refresh)

    def _site(self, tab):
        if tab is None or self._browser.is_shutting_down:
            return ''
        url = tab.url()
        host = veto.site_host(url)
        if not host:
            return ''
        # The window's profile is attached after the rail is constructed.
        if self._protection is None:
            self._protection = veto.for_window(self._window)
            if self._protection is None:
                return ''
            self._protection.changed.connect(self.refresh)
        return host if self._protection.enabled(url) else ''

    def refresh(self):
        host = self._site(self._browser.widget.currentWidget())
        label = ''
        if host:
            paused = self._protection.paused(host)
            label = f'Veto {"paused" if paused else "active"} for {host}'
            name = 'shield-pause' if paused else 'shield-check'
            self._button.setIcon(icons.glyph(name, config.cache['colors.tabs.odd.fg'].name()))
        self._button.setToolTip(label)
        self._button.setAccessibleName(label)
        if self._button.isHidden() == bool(host):
            self._button.setVisible(bool(host))
            self.visibility_changed.emit()

    def _open(self):
        browser = self._browser
        tab = browser.widget.currentWidget()
        host = self._site(tab)
        if not host:
            return
        protection = self._protection
        paused = protection.paused(host)
        menu = QMenu(self._window)
        menu.aboutToHide.connect(menu.deleteLater)
        browser.widget.currentChanged.connect(menu.close)
        browser.cur_url_changed.connect(menu.close)
        browser.cur_load_started.connect(menu.close)
        protection.changed.connect(menu.close)

        # Recheck at activation, even if the popup is pending deletion.
        def current():
            return browser.widget.currentWidget() is tab and self._site(tab) == host

        def toggle():
            if current():
                protection.set_paused(host, not paused)

        def reload_page():
            if current():
                tab.reload()

        def update():
            try:
                protection.update()
            except ValueError as error:
                message.error(str(error))

        menu.setAccessibleName(self._button.accessibleName())
        menu.addAction(host.replace('&', '&&')).setEnabled(False)
        if not self._window.is_private:
            menu.addAction(f'Blocked this session: {protection.count(host)}').setEnabled(False)
        menu.addSeparator()
        verb = 'Resume' if paused else 'Pause'
        menu.addAction(f'{verb} Veto for this site', toggle).setObjectName('veto-toggle')
        menu.addAction('Reload page', reload_page)
        if not self._window.is_private:
            menu.addSeparator()
            menu.addAction('Settings', lambda: browser.tabopen(QUrl('qute://settings/#ad-blocking'), background=False))
            menu.addAction('Update lists', update).setEnabled(not protection.updating)
        menu.popup(self._button.mapToGlobal(self._button.rect().bottomLeft()))
