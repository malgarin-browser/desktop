# SPDX-License-Identifier: GPL-3.0-or-later

"""Native, window-scoped Orbit profile management."""

from collections.abc import Callable
from typing import TYPE_CHECKING, Optional, cast

from qutebrowser.qt.core import QEvent, QObject, QRect, Qt
from qutebrowser.qt.gui import QColor, QKeyEvent, QPainter, QPaintEvent, QResizeEvent
from qutebrowser.qt.widgets import QAbstractButton, QLineEdit, QWidget

from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.orbit.registry import Profile, Registry, Snapshot
from qutebrowser.malgarin.orbit.ui.artwork import Artwork, TEXT, font
from qutebrowser.malgarin.orbit.ui.confirmation import Confirmation
from qutebrowser.malgarin.orbit.ui.controls import STYLE, button, text_label
from qutebrowser.malgarin.orbit.ui.editor import Editor
from qutebrowser.malgarin.orbit.ui.importview import ImportView
from qutebrowser.malgarin.orbit.ui.picker import Picker
from qutebrowser.misc import objects
from qutebrowser.utils.usertypes import KeyMode

if TYPE_CHECKING:
    from qutebrowser.mainwindow.mainwindow import MainWindow


_KEY = Qt.Key
_EVENT = QEvent.Type


class Orbit(QWidget):

    """Cover one browser window with the picker, editor or removal confirmation."""

    def __init__(self, window: 'MainWindow', registry: Registry,
                 launch: Callable[[Profile], None]) -> None:
        # Invalid registries must not leave a partially constructed child in the window.
        snapshot = registry.load()
        current = snapshot.current(objects.args.basedir)
        super().__init__(window)
        self.host = window
        self.registry = registry
        self.snapshot = snapshot
        self.current = current
        self._launch = launch
        self.art = Artwork()
        self.setObjectName('orbit')
        self.setAccessibleName('Orbit profiles')
        self.setAccessibleDescription('Left and right to select, Enter to open, N to create, '
                                      'I to import, E to edit, D to set default, Delete to remove, Escape to go back.')
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setStyleSheet(STYLE)
        self.new = button(self, 'new', 'New profile', self.create, glyph='plus', tip='New profile (N)')
        self.import_button = button(self, 'import', 'Import', lambda: self.import_workspace(),
                                    tip='Import into the current profile (I)')
        self.import_button.setVisible(self._can_import())
        self.close_button = button(self, 'back', '', self.back, glyph='x', tip='Back (Esc)')
        self.notice = text_label(self, '', 15)
        self.notice.setObjectName('orbit-notice')
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet('color: #ffb6b6; background: #141f30; border-radius: 10px;')
        self.notice.hide()
        self.picker = Picker(self)
        self.editor: Optional[Editor] = None
        self.confirmation: Optional[Confirmation] = None
        self.import_view: Optional[ImportView] = None
        self.body: QWidget = self.picker
        self._select()
        self.setGeometry(window.rect())
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.ShortcutFocusReason)
        objects.qapp.installEventFilter(self)
        window.tabbed_browser.shutting_down.connect(self.dismiss)
        modeman.instance(window.win_id).entered.connect(self._mode)

    def _mode(self, mode: KeyMode, win_id: int) -> None:
        if mode not in (KeyMode.normal, KeyMode.insert):
            self.dismiss()

    def dismiss(self) -> None:
        if self.isHidden():
            return
        objects.qapp.removeEventFilter(self)
        # Restore focus explicitly before hiding, as for the browser's own prompts.
        # Otherwise Qt can tab into the page's first link.
        browser = self.host.tabbed_browser
        focus = self.host.focusWidget()
        if not browser.is_shutting_down and (focus is self or self.isAncestorOf(focus)):
            browser.on_release_focus()
        self.hide()
        self.deleteLater()

    def _view(self, body: QWidget, focus: QWidget) -> None:
        self.notice.hide()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.body.hide()
        self.body = body
        self.new.setVisible(body is self.picker)
        self.import_button.setVisible(body is self.picker and self._can_import())
        self._layout()
        body.show()
        self.update()
        focus.setFocus(Qt.FocusReason.OtherFocusReason)

    def _select(self, preferred: Optional[str] = None) -> None:
        key = preferred or (self.current.shortcut if self.current else self.snapshot.default)
        index = next((i for i, p in enumerate(self.snapshot.profiles) if p.shortcut == key), 0)
        self.picker.select(index, animate=False)

    def _refresh(self, snapshot: Snapshot, preferred: Optional[str] = None) -> None:
        self.current = snapshot.current(objects.args.basedir)
        self.snapshot = snapshot
        self._select(preferred)
        if self.body is self.picker:
            self.import_button.setVisible(self._can_import())
            self.notice.hide()
            self.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self._view(self.picker, self)

    def _reload(self) -> None:
        # Never replace a draft or the identity being confirmed in another window.
        if self.body is self.picker:
            try:
                snapshot = self.registry.load()
                if snapshot != self.snapshot:
                    self._refresh(snapshot, self.picker.selected.shortcut)
            except (OSError, ValueError) as error:
                self.show_error(str(error))

    def show_error(self, text: str) -> None:
        self.notice.setText(text)
        self.notice.show()

    def back(self) -> None:
        if self.body is self.picker:
            self.dismiss()
        else:
            self._view(self.picker, self)
            self._reload()

    def _can_import(self) -> bool:
        return not self.host.is_private and self.current is not None and bool(self.current.directory)

    def import_workspace(self, directory: str = '') -> None:
        if not self._can_import():
            self.show_error('To import, open a named Orbit profile in a regular window.')
            return
        if self.import_view is None:
            self.import_view = ImportView(self)
        self.import_view.begin(directory)
        self._view(self.import_view, self.import_view.directory)

    def _edit(self, profile: Optional[Profile]) -> None:
        if self.editor is None:
            self.editor = Editor(self)
        self.editor.begin(profile)
        self._view(self.editor, self.editor.name)
        self.editor.preview.animate()

    def create(self) -> None:
        self._edit(None)

    def edit(self) -> None:
        self._edit(self.picker.selected)

    def save(self) -> None:
        editor = self.editor
        assert editor is not None
        shortcut = editor.shortcut.text()
        try:
            snapshot = self.registry.save(
                editor.previous, name=editor.name.text(), shortcut=shortcut,
                planet=editor.planet, make_default=editor.default.isEnabled() and editor.default.isChecked())
            self._refresh(snapshot, shortcut)
        except (OSError, ValueError) as error:
            self.show_error(str(error))
            return
        if editor.previous is None:
            self.launch()

    def set_default(self) -> None:
        profile = self.picker.selected
        if profile.shortcut != self.snapshot.default:
            try:
                self._refresh(self.registry.set_default(profile), profile.shortcut)
            except (OSError, ValueError) as error:
                self.show_error(str(error))

    def removable(self, profile: Profile) -> bool:
        return profile != self.current and profile.shortcut not in ('main', self.snapshot.default)

    def confirm(self) -> None:
        profile = self.picker.selected
        if not self.removable(profile):
            self.show_error('Main, the current profile and the default profile cannot be removed.')
            return
        if self.confirmation is None:
            self.confirmation = Confirmation(self)
        self.confirmation.title.setText(f'Remove {profile.name} from Orbit?')
        self.confirmation.setAccessibleName(self.confirmation.title.text())
        self._view(self.confirmation, self.confirmation.cancel)

    def remove(self) -> None:
        if self.body is not self.confirmation:
            return
        try:
            self._refresh(self.registry.remove(self.picker.selected))
        except (OSError, ValueError) as error:
            self.show_error(str(error))

    def launch(self) -> None:
        try:
            self._launch(self.picker.selected)
        except (OSError, ValueError) as error:
            self.show_error(str(error))
        else:
            self.dismiss()

    def _layout(self) -> None:
        w, h = self.width(), self.height()
        top = max(48, min(140, round(h * .133)))
        edge = min(52, max(6, w // 15 - 24))
        bh = max(32, min(44, top - 12))
        y = (top - bh) // 2
        self.close_button.setGeometry(w - edge - bh, y, bh, bh)
        self.new.setGeometry(w - edge - bh - 161, y, 150, bh)
        self.import_button.setGeometry(w - edge - bh - 268, y, 96, bh)
        footer = max(40, min(150, round(h * .15)))
        self.body.setGeometry(0, top, w, max(1, h - top - footer))
        notice_width = min(w - 20, 580)
        self.notice.setGeometry((w - notice_width) // 2, h - footer, notice_width, min(footer, 64))

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._layout()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        planet = self.body.planet if isinstance(self.body, Editor) else self.picker.selected.planet
        self.art.paint_sky(painter, self.rect(), planet)
        y = self.close_button.geometry().center().y()
        x = self.width() - self.close_button.geometry().right()
        painter.drawPixmap(QRect(x, y - 17, 35, 35), self.art.logo)
        if self.width() >= (540 if self.import_button.isVisible() else 390):
            painter.setPen(QColor(TEXT))
            painter.setFont(font(24, 600))
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            painter.drawText(QRect(x + 46, y - 20, 112, 40), align, 'Malgarin')

    def focusNextPrevChild(self, forward: bool) -> bool:
        # Tab must not move into the covered web view or hidden controls.
        start = self.focusWidget() or self
        item = start
        while True:
            item = item.nextInFocusChain() if forward else item.previousInFocusChain()
            if item is start:
                return True
            if (self.isAncestorOf(item) and item.isVisible() and item.isEnabled()
                    and item.focusPolicy() & Qt.FocusPolicy.TabFocus):
                reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
                item.setFocus(reason)
                return True

    def _key(self, event: QKeyEvent, target: QWidget) -> bool:
        key = event.key()
        if key == _KEY.Key_Escape:
            if not event.isAutoRepeat():
                self.back()
            return True
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        if key in (_KEY.Key_Enter, _KEY.Key_Return) and isinstance(target, (QAbstractButton, QLineEdit)):
            # Consume Return once: a field's returnPressed would otherwise bubble
            # up to the newly visible picker after saving an edit.
            if not event.isAutoRepeat():
                if isinstance(target, QLineEdit):
                    if self.body is self.import_view and self.import_view is not None:
                        self.import_view.start()
                    else:
                        self.save()
                else:
                    target.click()
            return True
        if self.body is not self.picker:
            return False
        if key in (_KEY.Key_Left, _KEY.Key_Right):
            self.picker.step(-1 if key == _KEY.Key_Left else 1)
            self.setFocus()
            return True
        action = {_KEY.Key_N: self.create, _KEY.Key_I: self.import_workspace,
                  _KEY.Key_E: self.edit, _KEY.Key_D: self.set_default,
                  _KEY.Key_Delete: self.confirm, _KEY.Key_Return: self.launch, _KEY.Key_Enter: self.launch}.get(key)
        if not action:
            return False
        if not event.isAutoRepeat():
            action()
        return True

    def eventFilter(self, watched: Optional[QObject], event: Optional[QEvent]) -> bool:
        assert event is not None
        kind = event.type()
        if watched is self.host:
            if kind == _EVENT.Resize:
                self.setGeometry(self.host.rect())
            elif kind == _EVENT.WindowActivate:
                self._reload()
            elif kind == _EVENT.Hide:
                self.dismiss()
        elif kind in (_EVENT.ShortcutOverride, _EVENT.KeyPress, _EVENT.KeyRelease):
            # Dispatch this window's native input before the browser's QWindow
            # filter interprets it as commands. Fields still own editing and IME.
            if watched is self.host.windowHandle() and not objects.qapp.activePopupWidget():
                objects.qapp.sendEvent(self.focusWidget() or self, event)
                return True
            if kind == _EVENT.KeyPress and isinstance(watched, QWidget):
                if watched is self or self.isAncestorOf(watched):
                    return self._key(cast(QKeyEvent, event), watched)
        return False
