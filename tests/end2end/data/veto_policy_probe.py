# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Settings, native provider handoff and the profile's real update job."""

from dataclasses import replace
import os
from pathlib import Path
from time import monotonic

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.components import braveadblock, hostblock
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin import veto
from qutebrowser.malgarin.pages.settings import blocking
from qutebrowser.malgarin.pages.settings.index import options
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.utils import objreg, standarddir, urlmatch


origin = os.environ['MALGARIN_VETO_ORIGIN']
regular, = objreg.window_registry.values()


def until(done, message):
    deadline = monotonic() + 6
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def settings(window):
    objects.qapp.setActiveWindow(window)
    tab = window.tabbed_browser.tabopen(QUrl('qute://settings/#ad-blocking'), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0], tab.url()
    until(lambda: (tab.focusProxy().objectName() == 'malgarin-settings' and tab.focusProxy().isVisible()
                   and tab.focusProxy().section == 'Privacy & security'),
          'Native Settings did not appear')
    return tab.focusProxy()


def select(page, key, label):
    row, = (i for i, item in enumerate(page.rows.items) if item.key == key)
    index = page.rows.index(row)
    page.results.setCurrentIndex(index)
    page.results.scrollTo(index)
    page.activate(page.rows.items[row], 'edit')
    until(objects.qapp.activePopupWidget, 'No menu for ' + key)
    menu = objects.qapp.activePopupWidget()
    action, = (entry for entry in menu.actions() if entry.text() == label)
    assert QTest.qWaitForWindowExposed(menu)
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: objects.qapp.activePopupWidget() is None, 'Menu stayed open')


def toggle(page, key):
    item, = (item for item in page.rows.items if item.key == key)
    assert not page.inactive(item) and not page.lock(item), key
    before = page.value(key)
    page.activate(item, 'edit')
    assert page.value(key) != before, key


def visible(page, key):
    return any(item.key == key for item in page.rows.items)


def provider(protection, mode):
    stock = hostblock.host_blocker.enabled or (braveadblock.ad_blocker is not None and braveadblock.ad_blocker.enabled)
    assert not (stock and protection.active)
    assert (stock and config.val.content.blocking.enabled) == (mode == 'stock')
    assert protection.enabled(QUrl(origin)) == (mode == 'veto')


def controls(page, protection):
    run = CommandRunner(regular.win_id).run
    lists = protection.lists
    assert lists.ready and not lists.updating and not lists.automatic
    assert page.inactive(options()[blocking.AUTOMATIC])
    assert page.value(blocking.LEVEL) == 'standard'
    select(page, blocking.LEVEL, 'Strict')
    assert protection.guard.mode == 'on' and page.value(blocking.STRICT) == 'true'
    toggle(page, blocking.NOTICES)
    toggle(page, blocking.MEDIA)
    toggle(page, blocking.REDIRECTS)
    assert page.value(blocking.LEVEL) == 'custom' and not lists.media and not lists.redirects
    toggle(page, blocking.NAVIGATION)
    assert protection.guard.mode == 'off' and all(page.inactive(options()[k]) for k in blocking.GUARD_OPTIONS)
    toggle(page, blocking.NAVIGATION)
    assert protection.guard.mode == 'auto' and not lists.redirects
    select(page, blocking.LEVEL, 'Standard')
    assert lists.media and lists.redirects and not lists.notices
    select(page, blocking.LEVEL, 'Custom')
    assert page.value(blocking.LEVEL) == 'custom' and protection.guard.mode == 'auto'
    page.apply(options()[blocking.LEVEL], None)
    run('veto-guard-watch')
    assert page.value(blocking.NAVIGATION) == 'false' and page.inactive(options()[blocking.MEDIA])
    run('veto-guard-on')
    assert page.value(blocking.LEVEL) == 'strict' and 'this session' in page.note(options()[blocking.LEVEL])
    toggle(page, blocking.MEDIA)
    assert protection.guard.mode == 'on' and page.store.value(blocking.PROTECTION) == 'auto'
    select(page, blocking.LEVEL, 'Standard')
    assert protection.guard.mode == 'auto' and lists.media

    # The native method is the only provider selector. Neither session changes
    # nor switching providers may wipe URL patterns or persist a temporary mute.
    pattern = urlmatch.UrlPattern('except.test')
    config.instance.set_obj(blocking.ENABLED, False, pattern=pattern)
    select(page, blocking.ENABLED, 'Veto')
    run('save yaml-config')
    path = Path(standarddir.config(auto=True)) / 'autoconfig.yml'
    saved = path.read_bytes()
    assert b'content.blocking.method' in saved and b'malgarin.veto_notices' in saved
    toggle(page, blocking.SESSION)
    until(lambda: not visible(page, blocking.LEVEL), 'Stale Veto controls')
    assert page.value(blocking.ENABLED) == 'veto' and 'Built-in' in page.note(options()[blocking.SESSION])
    provider(protection, 'stock')
    run('save yaml-config')
    assert path.read_bytes() == saved
    toggle(page, blocking.SESSION)
    provider(protection, 'veto')
    select(page, blocking.ENABLED, 'Built-in')
    provider(protection, 'stock')
    select(page, blocking.ENABLED, 'Off')
    provider(protection, 'off')
    run('veto-on')
    until(lambda: visible(page, blocking.SESSION), 'No temporary Veto controls')
    provider(protection, 'veto')
    toggle(page, blocking.SESSION)
    provider(protection, 'off')
    assert 'blocking is off' in page.note(options()[blocking.SESSION])
    run('veto-adopt')
    until(lambda: visible(page, blocking.LEVEL), 'No Veto controls after adoption')
    provider(protection, 'veto')
    assert not protection.enabled(QUrl('https://except.test/'))


def tick(lists):
    # Drive the actual single-shot timer without waiting for a publisher interval.
    timeout = QSignalSpy(lists._timer.timeout)
    lists._timer.start(1)
    assert timeout.wait(2000)


def subscribed(protection, number):
    url = QUrl(f'{origin}/subscription-{number}')
    return protection.match_rule(url, QUrl(origin), url.host(), 'script') is not None


def subscriptions(page, protection):
    lists = protection.lists
    directory = Path(standarddir.config())
    manifest = directory / 'veto-sources.txt'
    source = f'fixture {origin}/policy-list.txt\n'
    manifest.write_text(source, encoding='utf-8')
    generation = protection.generation
    protection.update()
    assert lists.updating and generation is protection.generation
    until(lambda: not lists.updating, 'Manual update did not finish')
    assert subscribed(protection, 1) and not subscribed(protection, 2), lists.result
    assert generation is not protection.generation
    generation = protection.generation
    assert not lists.automatic
    manifest.write_text(source.replace('policy-list', 'changed'), encoding='utf-8')
    try:
        page.apply(options()[blocking.AUTOMATIC], 'true')
    except ValueError as error:
        assert 'fixture' not in str(error) and str(directory) not in str(error)
    else:
        raise AssertionError('Granted consent to an uninstalled publisher')
    manifest.write_text(source, encoding='utf-8')

    # Age the actual receipt, not the clock or a replacement scheduler.
    store = lists._repository.store
    version = store.head()
    state = store.refresh(version)
    feed, = state.feeds
    store.set_refresh(version, replace(state, feeds=(replace(feed, due=1),)), previous=state)
    tick(lists)
    assert not lists.updating and not lists.automatic and not lists._timer.isActive()
    toggle(page, blocking.AUTOMATIC)
    assert lists._timer.isActive() and store.refresh(version).enabled
    # Withdraw consent during preparation, before a transfer can be dispatched.
    started = []

    def cancel():
        started.append(lists.auto_updating)
        lists.set_automatic(False)

    lists._timer.timeout.connect(cancel)
    tick(lists)
    lists._timer.timeout.disconnect(cancel)
    until(lambda: not lists.updating, 'Opt-out did not cancel the job')
    assert started == [True] and not store.refresh(version).enabled and not lists._timer.isActive()
    assert protection.generation is generation
    CommandRunner(regular.win_id).run('veto-auto-on')
    assert page.value(blocking.AUTOMATIC) == 'true'
    return version


def private_only(lists):
    private = MainWindow(private=True)
    private.show()
    view = settings(private)
    assert veto.for_window(private).lists is lists
    assert not any(item.key in blocking.VETO_ONLY for item in view.rows.items)
    assert view.inactive(options()[blocking.ENABLED])
    view.field.setText('malgarin.veto_')
    assert not view.rows.items
    for command in ('veto-update', 'veto-auto-on', 'veto-auto-off'):
        try:
            CommandRunner(private.win_id).run(command)
        except cmdutils.CommandError as error:
            assert 'regular' in str(error).lower(), error
        else:
            raise AssertionError('Private command accepted: ' + command)
    regular.close()
    until(lambda: all(w.is_private for w in objreg.window_registry.values()), 'Regular window did not close')
    assert not lists._timer.isActive()
    tick(lists)  # A timeout already queued at close cannot start a private-only job.
    assert not lists.updating and lists.automatic
    return private


def exercise():
    protection = veto.for_window(regular)
    lists = protection.lists
    page = settings(regular)
    controls(page, protection)
    version = subscriptions(page, protection)
    private = private_only(lists)
    windows = []
    for _ in range(2):
        window = MainWindow(private=False)
        window.show()
        windows.append(window)
        settings(window)
        assert veto.for_window(window).lists is lists
    assert lists._timer.isActive()
    generation = protection.generation
    # A scheduled update must never install an unpublished local draft.
    (Path(standarddir.config()) / 'veto.txt').write_text('||invalid draft^\n', encoding='utf-8')
    tick(lists)
    until(lambda: not lists.updating, 'Automatic job did not finish')
    assert subscribed(protection, 2) and not subscribed(protection, 1), lists.result
    assert lists._repository.store.head() != version and lists.automatic
    assert protection.generation is not generation and 'next check' in lists.automatic_status
    tick(lists)
    assert not lists.updating  # the fresh receipt is not due again
    CommandRunner(windows[0].win_id).run('veto-rollback')
    until(lambda: not lists.updating, 'Rollback did not finish')
    assert subscribed(protection, 1) and not subscribed(protection, 2), lists.result
    assert not lists.automatic and not lists._timer.isActive()
    private.close()
    print('PASS: veto-policy', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
