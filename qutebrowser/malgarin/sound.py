# SPDX-License-Identifier: GPL-3.0-or-later

"""Live sounding-tab menus for one window or one Space subtree."""

from typing import NamedTuple

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject, QPoint
from qutebrowser.qt.gui import QAction

from qutebrowser.malgarin.sidebar.section_widgets import _SpaceMenu
from qutebrowser.utils import message, usertypes


class _Choice(NamedTuple):
    tabs: tuple
    mute: bool
    branch: bool = False


class SoundSources(QObject):

    """Use the native order and membership, including hidden split mates."""

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self.tabs = strip.browser.widget
        self.menu = None

    def _inside(self, tab, folder):
        if (sip.isdeleted(tab) or tab.pending_removal or tab.data.sleeping or
                tab.backend != usertypes.Backend.QtWebEngine):
            return False
        if folder is None:
            return True
        group = self.strip.spaces.group(tab)
        return group is not None and folder in group.ancestors()

    def candidates(self, folder):
        rows = {}
        unmuted, muted = [], []
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if not self._inside(tab, folder):
                continue
            is_muted = tab.audio.is_muted()
            if folder is not None:
                (muted if is_muted else unmuted).append(tab)
            if is_muted or tab.audio.is_recently_audible():
                rows[_Choice((tab,), not is_muted)] = index
        # The whole-Space controls also cover silent pages. Never present a
        # silent, unmuted page as an individual sound source.
        if unmuted or muted:
            rows[_Choice(tuple(unmuted), True, branch=True)] = None
            rows[_Choice(tuple(muted), False, branch=True)] = None
        return rows

    def set_muted(self, choice, folder):
        # Even the first mute can run application slots synchronously. Resolve
        # each original page just before acting, never a replacement at its index.
        for tab in choice.tabs:
            if not self._inside(tab, folder) or self.tabs.indexOf(tab) < 0:
                continue
            if tab.audio.is_muted() == choice.mute:
                continue
            if choice.branch or not choice.mute or tab.audio.is_recently_audible():
                tab.audio.set_muted(choice.mute, override=True)

    def open_menu(self, folder=None, global_pos=None):
        if self.menu is not None:
            self.menu.close()
        rows = self.candidates(folder)
        if not rows:
            if folder is None:
                self.strip.window()._messageview.show_message(message.MessageInfo(
                    usertypes.MessageLevel.info, 'No sounding or muted tabs in this window.'))
            return
        if global_pos is None:
            global_pos = self.tabs.mapToGlobal(QPoint(12, 12))
        self.menu = SoundMenu(self, folder)
        self.menu.open_at(global_pos, rows)


class SoundMenu(_SpaceMenu):

    """Keep the active action across title and order changes, not target changes."""

    def __init__(self, sources, folder):
        super().__init__(sources.strip.window())
        self.sources = sources
        self.folder = folder
        self._actions = {}
        self._pressed = self._activating = None
        self.setObjectName('malgarin-sound-menu')
        self.setAccessibleName('Sounding tabs')
        ink = sources.strip.profile.ink
        self.setStyleSheet(f'''
            QMenu {{ background: {ink.top}; color: {ink.text};
                border: 1px solid {ink.rim}; padding: 4px; }}
            QMenu::item {{ padding: 5px 12px; border-radius: 3px; }}
            QMenu::item:selected {{ background: {ink.selected}; color: {ink.text}; }}
            QMenu::item:disabled {{ color: {ink.quiet}; }}
        ''')
        self.triggered.connect(self._activate)
        self.aboutToHide.connect(self._hidden)

    def open_at(self, global_pos, rows):
        # Spaces already tracks the speaker badges. Only listen for menu
        # updates for the lifetime of this popup; Qt disconnects it on deletion.
        strip = self.sources.strip
        strip.profile.interface_changed.connect(self.close)
        strip.spaces.changed.connect(self.refresh)
        strip.browser.new_tab.connect(self._watch)
        self.sources.tabs.tab_removed.connect(self.refresh)
        self.sources.tabs.tab_bar().tabMoved.connect(self.refresh)
        for index in range(self.sources.tabs.count()):
            self._watch(self.sources.tabs.widget(index))
        self._populate(rows)
        self.popup(global_pos)

    def _watch(self, tab):
        if tab.pending_removal or tab.backend != usertypes.Backend.QtWebEngine:
            return
        from qutebrowser.qt.webenginewidgets import QWebEngineView
        tab.audio.recently_audible_changed.connect(self.refresh)
        tab.audio.muted_changed.connect(self.refresh)
        tab.findChild(QWebEngineView).page().lifecycleStateChanged.connect(self.refresh)
        tab.title_changed.connect(self._retitle)

    def _label(self, choice, index):
        verb = 'Mute' if choice.mute else 'Unmute'
        if choice.branch:
            return f"{verb} Space · {self.folder.path.replace('&', '&&')}"
        # Use the cached page title, never the renderer, address or favicon
        # driver. The native number distinguishes even identical copies.
        title = ' '.join(self.sources.tabs.page_title(index).split())
        label = f'{verb} · Tab {index + 1}'
        return label + ' · ' + title.replace('&', '&&') if title else label

    def _retitle(self):
        tab = self.sender()
        if tab.pending_removal or tab.data.sleeping:
            self.refresh()
            return
        choice = _Choice((tab,), not tab.audio.is_muted())
        action = self._actions.get(choice)
        if action is not None and (index := self.sources.tabs.indexOf(tab)) >= 0:
            action.setText(self._label(choice, index))

    def refresh(self):
        if self.sources.menu is self:
            self._populate(self.sources.candidates(self.folder))

    def _populate(self, rows):
        active = self.activeAction()
        actions = {}
        for choice, index in rows.items():
            action = self._actions.pop(choice, None)
            if action is None:
                action = QAction(self)
                action.setEnabled(bool(choice.tabs))
                action._choice = choice
                if choice.branch:
                    action.setData('mute-space' if choice.mute else 'unmute-space')
                else:
                    action.setData(choice.tabs[0].tab_id)
            action.setText(self._label(choice, index))
            actions[choice] = action
        for stale in self._actions.values():
            self.removeAction(stale)
            stale.setEnabled(False)
            stale.deleteLater()
        self._actions = actions
        if not actions:
            self.close()
            return
        current = self.actions()
        ordered = list(actions.values())
        if current != ordered:
            for action in current:
                self.removeAction(action)
            self.addActions(ordered)
        if active not in ordered:
            active = next(action for action in ordered if action.isEnabled())
        self.setActiveAction(active)

    def mousePressEvent(self, event):
        self._pressed = self.actionAt(event.pos())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        # Closing, reordering or muting a page can slide another operation
        # underneath a held pointer. Do not let QMenu activate that neighbor.
        pressed, self._pressed = self._pressed, None
        if pressed is None or pressed is not self.actionAt(event.pos()) or pressed is not self.activeAction():
            self.close()
            return
        self._activating = pressed
        super().mouseReleaseEvent(event)
        self._activating = None

    def keyPressEvent(self, event):
        self._activating = self.activeAction()
        super().keyPressEvent(event)
        self._activating = None

    def _activate(self, action):
        # QMenu hides before emitting triggered for native keys and clicks.
        # Reject a retained action from an already dismissed popup instead.
        if self.sources.menu is not self and self._activating is not action:
            return
        self.close()
        self.sources.set_muted(action._choice, self.folder)

    def _hidden(self):
        if self.sources.menu is self:
            self.sources.menu = None
