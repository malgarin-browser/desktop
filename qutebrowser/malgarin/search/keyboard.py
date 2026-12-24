# SPDX-License-Identifier: GPL-3.0-or-later

"""Route search and quick-action keys without sending query text to command mode."""

from qutebrowser.qt.core import Qt

from qutebrowser.malgarin.search import actions


_KEY = Qt.Key
_MOD = Qt.KeyboardModifier


def _action_key(panel, event):
    key = event.key()
    mods = event.modifiers() & ~_MOD.KeypadModifier
    name = actions.shortcut(key, mods)
    if key in (_KEY.Key_Tab, _KEY.Key_Backtab, _KEY.Key_Up, _KEY.Key_Down):
        panel._move(-1 if key in (_KEY.Key_Backtab, _KEY.Key_Up) or mods & _MOD.ShiftModifier else 1)
    elif key == _KEY.Key_Home:
        panel.select(0)
    elif key == _KEY.Key_End:
        panel.select(len(panel.quick.names) - 1)
    elif not event.isAutoRepeat():
        if key == _KEY.Key_Escape or name == 'menu':
            panel._back()
        elif not mods and key in (_KEY.Key_Return, _KEY.Key_Enter, _KEY.Key_Space):
            panel._run_action(panel.quick.names[panel.results.currentIndex().row()])
        elif name:
            name = actions.resolve_shortcut(panel.quick.target, name)
            if name == 'pin' and 'unpin' in panel.quick.names:
                name = 'unpin'
            if name in panel.quick.names:
                panel._run_action(name)
    return True


def handle_key(panel, event):
    if panel.quick:
        return _action_key(panel, event)
    key = event.key()
    mods = event.modifiers() & ~_MOD.KeypadModifier
    if panel.scope_key(event):
        return True
    if panel.scope == 'quickmarks' and (
            (key == _KEY.Key_D and mods == _MOD.ControlModifier)
            or (key == _KEY.Key_Delete and mods == _MOD.ShiftModifier)):
        if not event.isAutoRepeat() and panel._pending is None:
            panel._request('quickmark')
        return True
    if mods and (name := actions.shortcut(key, mods)):
        if not event.isAutoRepeat():
            if name == 'pin':
                name = 'toggle_pin'
            panel._request(name)
        return True
    if event.text() == ':' and not panel.field.text():
        panel._filter('commands')
    elif key == _KEY.Key_Backspace and not mods and not panel.field.text():
        if not event.isAutoRepeat():
            if panel.scope != 'all':
                panel._filter('all')
            elif panel.engine != 'DEFAULT':
                panel._set_engine('DEFAULT')
    elif key == _KEY.Key_Escape:
        panel.dismiss()
    elif key in (_KEY.Key_Return, _KEY.Key_Enter):
        if not event.isAutoRepeat():
            panel._request('accept')
    elif key in (_KEY.Key_Tab, _KEY.Key_Backtab, _KEY.Key_Up, _KEY.Key_Down):
        step = -1 if key in (_KEY.Key_Backtab, _KEY.Key_Up) or mods & _MOD.ShiftModifier else 1
        if mods & _MOD.ControlModifier:
            scopes = panel.search_scopes
            scope = 'bookmarks' if panel.scope == 'quickmarks' else panel.scope
            panel._filter(scopes[(scopes.index(scope) + step) % len(scopes)])
            return True
        panel._flush_edit()
        if panel._pending is not None:
            if not panel._intent:
                panel._terms = ()
                panel._moves += step
        elif key == _KEY.Key_Tab and not mods and panel.actions and panel.actions[0].kind == 'prefix':
            actions.perform(panel, panel.selected(), 'complete')
        else:
            panel._move(step)
    elif panel.scope == 'profiles' and mods == _MOD.AltModifier and key in (_KEY.Key_E, _KEY.Key_D):
        return True
    elif mods == _MOD.AltModifier and key == _KEY.Key_P and panel.shield_button and panel.shield_button.isVisible():
        panel.shield_button.click()
    elif mods == _MOD.AltModifier and key == _KEY.Key_E:
        panel._choose_engine()
    elif mods == _MOD.AltModifier and key == _KEY.Key_D:
        panel._choose_destination()
    elif mods == _MOD.ControlModifier and key == _KEY.Key_L:
        panel.field.selectAll()
    else:
        return False
    return True
