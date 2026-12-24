# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise duplicate decisions and undo with two live histories for one URL."""

from qutebrowser.qt.core import QCoreApplication, QEvent, QTimer, Qt, QUrl
from qutebrowser.qt.test import QTest

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
widget = browser.widget
run = CommandRunner(window.win_id).run
first = widget.currentWidget()
created = []


def after_load(callback):
    def loaded(ok):
        browser.cur_load_finished.disconnect(loaded)
        if not ok:
            quitter.instance.shutdown(status=1)
            return
        QTimer.singleShot(0, callback)

    browser.cur_load_finished.connect(loaded)


def answer(key):
    def respond():
        QTest.keyClick(window.windowHandle(), key)
        # Exercise cleanup before the blocking prompt returns to its caller.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    QTimer.singleShot(0, respond)


def start():
    objects.qapp.setActiveWindow(window)
    run('set -t tabs.last_close close')
    run('set -t confirm_quit [always]')
    answer(Qt.Key.Key_Escape)
    run('tab-close')
    if first is widget.currentWidget() and first.isVisible():
        print(f'Cancel close: original page visible, {len(browser.undo_stack)} undo entries')
    run('set -t confirm_quit [never]')
    run('set -t tabs.last_close default-page')
    after_load(duplicates)
    run('open -t ' + first.url().resolved(QUrl('2.txt')).toString())


def duplicates():
    second = widget.currentWidget()
    assert list(browser.widgets()) == [second, first]
    browser.new_tab.connect(lambda tab, index: created.append(tab))
    url = first.url().toString()

    def report(action):
        current = widget.currentWidget()
        name = 'first' if current is first else 'second' if current is second else 'third'
        print(f'{action}: {name} tab, {len(created)} created')

    run('set -t malgarin.duplicate_tabs ask')
    answer(Qt.Key.Key_Escape)
    run('open -t ' + url)
    report('Cancel duplicate')
    run('set -t malgarin.duplicate_tabs switch')
    run('open -b ' + url)
    report('Background')
    run('open -t ' + url)
    report('Switch')
    run('tab-focus --no-last 1')
    run('set -t malgarin.duplicate_tabs ask')
    answer(Qt.Key.Key_Y)
    run('open -t ' + url)
    report('Yes')
    answer(Qt.Key.Key_N)
    after_load(navigate)
    run('open -t ' + url)
    report('No')


def navigate():
    run('tab-close')
    run('tab-focus --no-last 1')
    after_load(close_pin)
    # Navigate in place. The two pages now share a URL but not a back stack.
    run('open ' + first.url().toString())


def close_pin():
    run('tab-pin')
    run('tab-close --force')
    run('set -t malgarin.duplicate_tabs switch')
    after_load(restored)
    run('undo')


def restored():
    pin = widget.currentWidget()
    if (widget.widget(1) is first and pin.data.pinned and pin.url() == first.url() and
            not first.data.pinned and not first.history.can_go_back()):
        print(f'Restored: {widget.count()} tabs, pin at {widget.currentIndex() + 1}, '
              'original history intact')
    after_load(lambda: pin.dump_async(finish, plain=True))
    run('back')


def finish(text):
    print('Back:', text.strip())
    quitter.quit_()


after_load(start)
