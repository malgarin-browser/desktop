# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise duplicate decisions and undo with two live histories for one URL."""

from time import monotonic

from qutebrowser.qt.core import QCoreApplication, QEvent, QTimer, Qt, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView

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
    QTimer.singleShot(0, opening)


def until(condition):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, 'Timed out waiting for WebEngine'
        QTest.qWait(10)


def discard(tab):
    page = tab.findChild(QWebEngineView).page()
    assert not page.isVisible()
    page.setLifecycleState(QWebEnginePage.LifecycleState.Discarded)
    until(lambda: tab.data.sleeping)


def opening():
    pin = widget.currentWidget()
    url = first.url()
    run('set -t malgarin.duplicate_tabs allow')
    copy = browser.tabopen(url, background=False, idx=widget.count())
    assert copy is not first and widget.currentWidget() is copy
    assert QSignalSpy(copy.load_finished).wait(5000)
    run('set -t malgarin.duplicate_tabs switch')
    assert browser.tabopen(url, background=False) is copy
    forced = browser.tabopen(url, background=True, force_new=True, idx=widget.count())
    assert forced not in (first, copy) and widget.currentWidget() is copy
    assert QSignalSpy(forced.load_finished).wait(5000)
    widget.setCurrentWidget(pin)
    discard(first)
    assert browser.tabopen(url, background=True) is copy
    assert first.data.sleeping and widget.currentWidget() is pin
    discard(copy)
    discard(forced)
    assert browser.tabopen(url, background=True) is first and first.data.sleeping
    assert browser.tabopen(url, background=False) is first
    until(lambda: not first.data.sleeping)
    assert widget.currentWidget() is first and copy.data.sleeping and forced.data.sleeping
    print('Duplicates: current, awake, then sleeping; allow and force-new preserved')

    # Change the matching page in the prompt's nested loop, before replying Yes.
    widget.setCurrentWidget(pin)
    run('set -t tabs.pinned.frozen true')
    run('set -t malgarin.duplicate_tabs ask')
    address = pin.url()
    fragment = address.resolved(QUrl('#section'))

    def moved(url):
        if url == fragment:
            pin.url_changed.disconnect(moved)
            answer(Qt.Key.Key_Y)

    pin.url_changed.connect(moved)
    QTimer.singleShot(0, lambda: click(pin, '#section'))
    fresh = browser.tabopen(address, background=False)
    assert fresh is not pin and fresh is widget.currentWidget() and widget.count() == 5
    assert QSignalSpy(fresh.load_finished).wait(5000)
    assert fresh.url() == address and pin.url() == fragment
    print('Ask: changed address opened a fresh copy')
    run('set -t malgarin.duplicate_tabs switch')
    pin_links(pin, fresh, fragment)


def click(tab, href):
    tab.run_js_async(f'''{{
        const link = document.createElement('a');
        link.href = "{href}";
        document.body.append(link);
        link.click();
    }}''')


def pin_links(pin, current, fragment):
    opened = []
    browser.tab_created.connect(lambda tab, opener: opened.append((tab, opener)))
    # A background source must not attribute its child to the selected page.
    click(pin, '1.txt?background')
    until(lambda: opened)
    child, source = opened[0]
    assert source is pin and widget.currentWidget() is current
    until(lambda: child.url() == fragment.resolved(QUrl('1.txt?background')))
    widget.setCurrentWidget(pin)
    click(pin, '1.txt?foreground')
    until(lambda: len(opened) == 2)
    child, source = opened[1]
    assert source is pin and widget.currentWidget() is child
    until(lambda: child.url() == fragment.resolved(QUrl('1.txt?foreground')))
    assert pin.data.pinned and pin.url() == fragment and not child.data.pinned

    widget.setCurrentWidget(pin)
    run('set -t tabs.pinned.frozen false')
    click(pin, '1.txt?unlocked')
    until(lambda: pin.url() == fragment.resolved(QUrl('1.txt?unlocked')))
    assert pin.data.pinned and widget.currentWidget() is pin and len(opened) == 2
    print('Pins: fragment stayed, frozen links kept their opener, unfrozen link navigated')
    quitter.quit_()


after_load(start)
