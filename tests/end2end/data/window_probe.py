# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise window commands in the running browser, including deferred Qt deletion."""

from pathlib import Path

from qutebrowser.qt import sip
from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QTest

from qutebrowser.commands import runners
from qutebrowser.mainwindow import mainwindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


regular, = objreg.window_registry.values()
tabs = regular.tabbed_browser
runner = runners.CommandRunner(regular.win_id)
opened = []


def finish(text):
    print('Active page:', text.strip())
    print('New tabs:', ', '.join(opened))
    quitter.quit_()


def after_close(controller):
    print('Closed controller destroyed:', sip.isdeleted(controller))
    objects.qapp.setActiveWindow(regular)
    runner.run('mode-enter insert')
    QTest.keyClick(regular.windowHandle(), Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)


def exercise(text):
    print('First page:', text.strip())
    private = mainwindow.MainWindow(private=True)
    # Target the new window before it has focus or its first tab.
    controller = objreg.get('malgarin-window', scope='window', window=private.win_id)
    runners.CommandRunner(private.win_id).run('malgarin-new-tab')
    private.show()
    print(f'Private tabs: {private.tabbed_browser.widget.count()}, '
          f'regular tabs: {tabs.widget.count()}')

    override = Path.cwd() / 'updated.py'
    for _ in range(2):
        runner.run(f'config-source "{override}"')

    tabs.new_tab.connect(lambda *_: opened.append('regular'))
    private.tabbed_browser.new_tab.connect(lambda *_: opened.append('private'))
    # Qt destroys children after emitting their parent's destroyed signal.
    private.destroyed.connect(lambda: QTimer.singleShot(0, lambda: after_close(controller)))
    private.close()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    callback = finish if opened else exercise
    tabs.widget.currentWidget().dump_async(callback, plain=True)


tabs.cur_load_finished.connect(loaded)
