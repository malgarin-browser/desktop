# SPDX-License-Identifier: GPL-3.0-or-later

"""Veto controls for the current document, never a hovered link."""

from qutebrowser.qt.core import QPoint, QRect, Qt, QUrl, pyqtSignal
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QSizePolicy, QToolButton

from qutebrowser.malgarin import icons, veto
from qutebrowser.malgarin.cove.popup import PopupMenu


class _ShieldMenu(PopupMenu):

    def __init__(self, button, tab):
        self.tab = tab
        self.page = tab._widget.page()
        self.url = tab.url()
        self.site = button.state[0]
        self.protection = button.protection
        super().__init__(button, ('shield-check', self.site), wide=True, compact=True)
        self.toggle = self.addAction('Protect this website')
        self.toggle.setObjectName('veto-toggle')
        self.toggle.setCheckable(True)
        self.toggle.triggered.connect(self._protect)
        self.popups = self.addAction('')
        self.redirects = self.addAction('')
        self.popups.setEnabled(False)
        self.redirects.setEnabled(False)
        self.addSeparator()
        self.add_item('Reload page', 'arrow-clockwise', self._reload)
        if not self.host.is_private:
            self.add_item('Manage protection', 'gear-six', self._manage)
        self.host.tabbed_browser.widget.currentChanged.connect(self.invalidate)
        tab.url_changed.connect(self.invalidate)
        tab.before_load_started.connect(self.invalidate)
        tab.load_started.connect(self.invalidate)
        self.page.shutting_down.connect(self.invalidate)
        self.sync(button.state)

    def retheme(self):
        super().retheme()
        self.setMinimumWidth(max(330, self.fontMetrics().horizontalAdvance('Protect this website') + 122))

    def sync(self, state):
        if not state or state[0] != self.site:
            self.invalidate()
            return
        active = state[1]
        self.toggle.setChecked(active)
        self.status = 'Veto active' if active else 'Veto paused'
        self.setAccessibleName(f'{self.status} for {self.site}')
        mode = self.protection.guard.mode
        guard = {'auto': 'Standard', 'on': 'Strict'}.get(mode, 'Off')
        chains = mode in ('auto', 'on') and self.protection.lists.redirects
        redirects = 'On' if chains else 'Off'
        self.popups.setText('Pop-up checks: ' + (guard if active else 'Paused'))
        self.redirects.setText('Redirect chains: ' + (redirects if active else 'Paused'))
        self.update()

    def invalidate(self):
        # QMenu closes before dispatching ordinary actions. A queued action
        # must stay inert even after switching back or reloading the same URL.
        self.tab = None
        self.close()

    def _current(self):
        if self.tab is None or self.host.tabbed_browser.widget.currentWidget() is not self.tab:
            return False
        state = self.protection.site_protection(self.tab)
        return (state and state[0] == self.site and self.tab._widget.page() is self.page
                and self.tab.url() == self.url)

    def _protect(self, enabled):
        if not self._current():
            self.invalidate()
            return
        self.protection.set_paused(self.site, not enabled)

    def _reload(self):
        if self._current():
            tab = self.tab
            if panel := self.parentWidget().panel:
                panel.dismiss()
            tab.reload()

    def _manage(self):
        if self._current():
            self.host.tabbed_browser.tabopen(QUrl('qute://settings/#ad-blocking'), background=False)

    # Unlike a normal menu command, the switch leaves the status and Reload
    # action in view. Never replay a form submission as a side effect of a pause.
    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton and self.activeAction() is self.toggle
                and self.actionAt(event.position().toPoint()) is self.toggle):
            self.toggle.trigger()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.activeAction() is self.toggle and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if not event.isAutoRepeat():
                self.toggle.trigger()
            return
        super().keyPressEvent(event)

    def _paint_row(self, p, ink, action, rect):
        if action in self.legends:
            return super()._paint_row(p, ink, action, rect)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = rect.center().y()
        box = rect.adjusted(11, 0, -11, 0)
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        if action is self.header:
            on = self.toggle.isChecked()
            tone = ink.accent if on else ink.gold
            self._icon(p, 'shield-check' if on else 'shield-pause', cy, tone, rect.left())
            p.setFont(self.bold)
            p.setPen(QColor(tone))
            p.drawText(box, right, self.status)
            space = box.adjusted(29, 0, -p.fontMetrics().horizontalAdvance(self.status) - 12, 0)
            p.setFont(self.mono)
            p.setPen(QColor(ink.text))
            p.drawText(space, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(
                self.site, Qt.TextElideMode.ElideMiddle, space.width()))
        elif action is self.toggle:
            if self.activeAction() is action:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(ink.hover))
                p.drawRoundedRect(rect.adjusted(0, 1, 0, -1), 9, 9)
            p.setFont(self.bold)
            p.setPen(QColor(ink.text))
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter, action.text())
            on = action.isChecked()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink.accent if on else ink.quiet))
            p.drawRoundedRect(box.right() - 38, cy - 11, 38, 22, 11, 11)
            p.setBrush(QColor(ink.top))
            p.drawEllipse(box.right() - (19 if on else 35), cy - 8, 16, 16)
        else:
            label, _, value = action.text().partition(': ')
            p.setPen(QColor(ink.quiet))
            p.setFont(self.face)
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter, label)
            p.drawText(box, right, value)


class Shield(QToolButton):

    """One control for the Sidebar, status row and Cove, or an untouched Ctrl+L address."""

    visibility_changed = pyqtSignal()

    def __init__(self, window, parent, profile, *, panel=None):
        super().__init__(parent)
        self.host = window
        self.profile = profile
        self.panel = panel
        self.popup = None
        self.state = None
        self.protection = None
        self._invalid = False
        self.setObjectName('veto-shield')
        self.hide()
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._open)
        browser = window.tabbed_browser
        if panel:
            panel.field.textChanged.connect(self._invalidate)
            browser.cur_url_changed.connect(self._invalidate)
            browser.cur_load_started.connect(self._invalidate)
        else:
            self.setFixedWidth(28)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
            browser.widget.currentChanged.connect(self.refresh)
            browser.cur_url_changed.connect(self.refresh)
        # loadingChanged distinguishes an aborted navigation from an error
        # document just after qutebrowser publishes its final load status.
        browser.cur_load_status_changed.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        profile.interface_changed.connect(self.update)
        self.refresh()

    def _invalidate(self):
        if not self._invalid:
            self._invalid = True
            self.refresh()

    def _site(self, tab):
        if self._invalid or tab is None or self.host.tabbed_browser.is_shutting_down:
            return None
        if self.protection is None:
            self.protection = veto.for_window(self.host)
            if self.protection is None:
                return None
            self.protection.changed.connect(self.refresh)
        return self.protection.site_protection(tab)

    def refresh(self):
        state = self._site(self.host.tabbed_browser.widget.currentWidget())
        if self.popup:
            self.popup.sync(state)
        if state == self.state:
            return
        changed = bool(self.state) != bool(state)
        self.state = state
        name = f'Veto {"active" if state[1] else "paused"} for {state[0]}' if state else ''
        self.setAccessibleName(name)
        self.setToolTip(name + (' (Alt+P)' if self.panel and state else ''))
        self.update()
        if changed:
            if not state:
                self.hide()
            self.visibility_changed.emit()

    def _open(self):
        if not self.state or self.popup or not self.isVisible():
            return
        tab = self.host.tabbed_browser.widget.currentWidget()
        if self._site(tab) != self.state:
            return
        menu = self.popup = _ShieldMenu(self, tab)
        menu.aboutToHide.connect(self._closed)
        size = menu.sizeHint()
        x, y = self.width() - size.width(), self.height() + 5
        if not self.panel and self.host._tab_area.cove is None:
            anchor = self.mapTo(self.host, QPoint())
            if anchor.y() > self.host.height() // 2:
                y = -size.height() - 5
            if anchor.x() < self.host.width() // 2:
                x = 0
        menu.open_at(self.mapToGlobal(QPoint(x, y)))

    def _closed(self):
        self.popup = None
        self.update()

    def hideEvent(self, event):
        if self.popup:
            self.popup.invalidate()
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.state:
            return
        active = self.state[1]
        ink = self.profile.ink
        color = ink.accent if active else ink.gold
        icon = icons.glyph('shield-check' if active else 'shield-pause', color)
        with QPainter(self) as p:
            if not self.panel and (topbar := self.host._tab_area.cove):
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                topbar.paint_action(p, self, size=24, active=self.popup is not None)
            elif self.underMouse() or self.popup:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(Qt.PenStyle.NoPen)
                wash = QColor(color)
                wash.setAlpha(32)
                p.setBrush(wash)
                p.drawRoundedRect(self.rect(), 6, 6)
            size = 22 if self.panel else min(18, self.height())
            icon.paint(p, QRect((self.width() - size) // 2, (self.height() - size) // 2, size, size))
