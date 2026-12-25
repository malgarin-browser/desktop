# SPDX-License-Identifier: GPL-3.0-or-later

"""Native, window-scoped Orbit profile management."""

from typing import TYPE_CHECKING, Optional, cast

from qutebrowser.qt.core import QEvent, QObject, QRect, Qt, QThreadPool, pyqtSignal, pyqtSlot
from qutebrowser.qt.gui import QColor, QKeyEvent, QPainter, QPaintEvent, QResizeEvent
from qutebrowser.qt.widgets import QAbstractButton, QLineEdit, QWidget

from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.orbit import launcher
from qutebrowser.malgarin.orbit.listing import ProfileList
from qutebrowser.malgarin.orbit.registry import NewProfile, Profile, Snapshot
from qutebrowser.malgarin.orbit.ui.artwork import Artwork, TEXT, World, font
from qutebrowser.malgarin.orbit.ui.confirmation import Confirmation
from qutebrowser.malgarin.orbit.ui.controls import STYLE, button, text_label
from qutebrowser.malgarin.orbit.ui.editor import Editor
from qutebrowser.malgarin.orbit.ui.importview import ImportView
from qutebrowser.malgarin.orbit.ui.picker import Picker
from qutebrowser.misc import objects
from qutebrowser.utils import message
from qutebrowser.utils.usertypes import KeyMode

if TYPE_CHECKING:
    from qutebrowser.mainwindow.mainwindow import MainWindow
    from qutebrowser.malgarin import application


_KEY = Qt.Key
_EVENT = QEvent.Type


class _Creation(QObject):

    """Prepare files off the GUI thread. Only a still-open editor can publish."""

    finished = pyqtSignal(object, object)

    def __init__(self, draft: NewProfile) -> None:
        super().__init__()
        self.draft = draft

    def run(self) -> None:
        try:
            self.draft.prepare()
        except (OSError, ValueError) as error:
            self.finished.emit(self, error)
        else:
            self.finished.emit(self, None)


class Orbit(QWidget):

    """Cover one browser window with the picker, editor or removal confirmation."""

    def __init__(self, window: 'MainWindow', services: 'application.Profile') -> None:
        # Invalid registries must not leave a partially constructed child in the window.
        model = ProfileList(window, services.orbit)
        super().__init__(window)
        self.host = window
        self.services = services
        self.registry = services.orbit
        self.model = model
        model.setParent(self)
        self.creation: _Creation | None = None
        self.art = Artwork(services.motion)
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
        model.changed.connect(self.picker.refresh_status)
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

    @property
    def current(self) -> Profile | None:
        return self.model.current

    @property
    def snapshot(self) -> Snapshot:
        return self.model.snapshot

    def _mode(self, mode: KeyMode, win_id: int) -> None:
        if mode not in (KeyMode.normal, KeyMode.insert):
            self.dismiss()

    def dismiss(self) -> None:
        if self.isHidden():
            return
        self._release_creation()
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
        self._release_creation()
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
        self.model.reset(snapshot)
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
                    directory = self.picker.selected.directory
                    preferred = next((p.shortcut for p in snapshot.profiles if p.directory == directory), None)
                    self._refresh(snapshot, preferred)
                self.model.refresh()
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

    def _release_creation(self) -> None:
        if self.creation is not None:
            # The worker owns staging until it finishes. Invalidate its right to publish.
            self.creation = None
            assert self.editor is not None
            self.editor.preparing(False)

    def save(self) -> None:
        editor = self.editor
        assert editor is not None
        if self.creation is not None:
            return
        shortcut = editor.shortcut.text()
        fields = dict(name=editor.name.text(), shortcut=shortcut, planet=editor.planet,
                      make_default=editor.default.isEnabled() and editor.default.isChecked())
        try:
            if editor.previous is None:
                self.creation = _Creation(self.registry.prepare(**fields))
                self.creation.finished.connect(self._created, Qt.ConnectionType.QueuedConnection)
                self.notice.hide()
                editor.preparing(True)
                self.setFocus()
                QThreadPool.globalInstance().start(self.creation.run)
                return
            active = editor.previous == self.current
            self._refresh(self.registry.save(editor.previous, **fields), shortcut)
            if active:
                self.services.orbit_identity_changed.emit()
        except (OSError, ValueError) as error:
            self.show_error(str(error))

    @pyqtSlot(object, object)
    def _created(self, job: _Creation, error: Exception | None) -> None:
        draft = job.draft
        try:
            if job is not self.creation:
                return
            self._release_creation()
            if error is not None:
                raise error
            snapshot = draft.publish()
        except (OSError, ValueError) as exc:
            assert self.editor is not None
            self.editor.name.setFocus()
            self.show_error(str(exc))
            return
        finally:
            draft.discard()
        self._refresh(snapshot, draft.profile.shortcut)
        if not draft.seeded:
            message.warning('Veto could not validate Main’s public lists. Using the stock blocker.')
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
            launcher.launch(self.registry, self.picker.selected, private=self.host.is_private)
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
        if (key in (_KEY.Key_Enter, _KEY.Key_Return) and isinstance(target, (QAbstractButton, QLineEdit))
                and not isinstance(target, World)):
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
