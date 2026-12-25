# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the original partial-key overlay on the live desktop dispatcher."""
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime_config
from qutebrowser.misc import quitter
from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import objreg


win, = objreg.window_registry.values()
tabs = win.tabbed_browser.widget
run = CommandRunner(win.win_id).run
key = Qt.Key


def until(done, reason):
    deadline = monotonic() + 5
    while not (result := done()):
        assert monotonic() < deadline, (reason, tabs.currentWidget().url(), QApplication.focusWidget())
        QTest.qWait(10)
    return result


def exercise():
    win.resize(1100, 700)
    QApplication.setActiveWindow(win)

    def press(k):
        QTest.keyClick(win.windowHandle(), k)

    def shortcuts():
        press(key.Key_Comma)
        press(key.Key_F)
        until(win._keyhint.isVisible, 'Missing ,f shortcuts')
        rows = win._keyhint.rows
        return {rows.topLevelItem(i).text(0): rows.topLevelItem(i).text(1)
                for i in range(rows.topLevelItemCount())}

    run('set keyhint.delay 30')
    hints = shortcuts()
    assert hints['m'] == ':space-move' and hints['t'] == 'space-mark', hints
    assert not win._keyhint.rows.hasFocus()
    assert win._keyhint.rows.verticalScrollBar().maximum() == 0, 'Full set of seven shortcuts should fit'
    press(key.Key_M)
    until(lambda: win.status.cmd.hasFocus() and win.status.cmd.text().strip() == ':space-move',
          'Popup intercepted the rest of the shortcut')
    assert win._keyhint.isHidden()
    press(key.Key_Escape)
    runtime_config.instance.set_obj('keyhint.blacklist', [',fm'])
    assert 'm' not in shortcuts()
    press(key.Key_Escape)
    press(key.Key_Comma)
    press(key.Key_F)
    press(key.Key_Escape)
    QTest.qWait(70)
    assert win._keyhint.isHidden(), 'A cancelled prefix reopened the popup'
    press(key.Key_G)
    until(win._keyhint.isVisible, 'No g shortcuts')
    win.resize(340, 250)
    until(lambda: win.rect().contains(win._keyhint.geometry()), 'Hints overflow the window')
    assert win._keyhint.rows.verticalScrollBar().maximum() > 0, 'Long bindings are unreachable'
    press(key.Key_Escape)
    assert win._keyhint.isHidden()
    # Expiry must cancel both the prefix and any repeat count, even
    # when the user keeps typing after a pause.
    run('set -t input.partial_timeout 350')
    run('set -t keyhint.delay 0')
    press(key.Key_2)
    press(key.Key_G)
    until(win._keyhint.isVisible, 'No immediate hints for a counted shortcut')
    until(win._keyhint.isHidden, 'Expired shortcut still visible')
    press(key.Key_Comma)
    press(key.Key_F)
    until(win._keyhint.isVisible, 'Expired count filtered the next shortcut')
    assert win._keyhint.accessibleName() == 'Shortcuts after ,f'
    press(key.Key_Escape)
    # A delayed popup must not flash at expiry or reopen after it.
    shown = []
    win._keyhint.update_geometry.connect(lambda: shown.append(win._keyhint.isVisible()))
    for delay in (120, 220):
        run('set -t input.partial_timeout 120')
        run(f'set -t keyhint.delay {delay}')
        press(key.Key_G)
        QTest.qWait(300)
        assert not any(shown) and win._keyhint.isHidden()
    run('set -t input.partial_timeout 0')
    run('set -t keyhint.delay 2147483648')
    press(key.Key_G)
    assert win._keyhint.isHidden()
    run('set -t keyhint.delay 0')
    until(win._keyhint.isVisible, 'Correcting a delay did not show the pending shortcuts')
    runtime_config.instance.set_obj('keyhint.blacklist', ['*'])
    assert win._keyhint.isHidden()
    press(key.Key_Escape)
    runtime_config.instance.set_obj('keyhint.blacklist', [])
    run('set -t input.partial_timeout 350')
    run('set -t keyhint.delay 750')
    press(key.Key_Comma)
    press(key.Key_F)
    assert win._keyhint.isHidden()
    run('set -t input.partial_timeout 0')
    until(win._keyhint.isVisible, 'Turning off the timeout lost the pending shortcut')
    press(key.Key_M)
    until(lambda: win.status.cmd.text().strip() == ':space-move', 'Delayed shortcut did not complete')
    press(key.Key_Escape)
    run('set -t keyhint.delay 0')
    press(key.Key_G)
    until(win._keyhint.isVisible, 'No prefix in normal mode')
    run('mode-enter insert')
    assert win._keyhint.isHidden()
    press(key.Key_Escape)
    assert 'm' in shortcuts()
    print('PASS: prefixes', flush=True)
    quitter.quit_()


QTimer.singleShot(300, exercise)
