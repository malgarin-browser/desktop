# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise cancelled, restarted, private-only and normal exits in one disposable profile."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser import app
from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.qt.core import QDateTime, QTimer, QUrl
from qutebrowser.qt.network import QNetworkCookie
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg, standarddir


visit = 'https://saved.example.test/bookmark'
search = ':open winter trails'
keep = 'saved.example.test'
remove = 'remove.example.test'
review = 'review.example.test'
download = Path.home() / 'keep.txt'
selected = ['history', 'searches']


def until(condition, reason):
    end = monotonic() + 5
    while not condition():
        assert monotonic() < end, reason
        QTest.qWait(10)


def choose(page, key, *choices):
    from qutebrowser.malgarin.pages.settings.index import options

    page.activate(options()[key], 'edit')
    sheet = page.dialog
    for choice in choices:
        sheet.checks[choice].click()
    assert sheet.submit.isEnabled()
    return sheet


def seed(inventory, host):
    cookie = QNetworkCookie(b'login', b'active')
    cookie.setSecure(True)
    cookie.setHttpOnly(True)
    cookie.setExpirationDate(QDateTime.currentDateTimeUtc().addDays(1))
    inventory.parent().cookieStore().setCookie(cookie, QUrl(f'https://{host}/'))
    until(lambda: inventory.count(host) == 1, 'Cookie insertion: ' + host)


def prepare(window, tab, page, run):
    from qutebrowser.malgarin.pages.settings import browsing_data as data
    from qutebrowser.qt.webenginewidgets import QWebEngineView

    # A cookie clear approved as session-only must not reach a reattached disk jar.
    run('set -t content.cookies.store false')
    sheet = choose(page, data.CLEAR, 'cookies')
    run('set -t content.cookies.store true')
    sheet.submit.click()
    assert sheet.error.isVisible() and not page.site_data.busy
    sheet.cancel.click()

    run(f'set -t downloads.location.directory {download.parent}')
    run('set -t downloads.location.prompt false')
    tab.findChild(QWebEngineView).page().download(QUrl('data:text/plain,receipt'), download.name)
    until(lambda: download.exists() and download.read_bytes() == b'receipt', 'Completed download')
    seed(page.site_data, keep)
    seed(page.site_data, review)
    history.web_history.add_url(QUrl(visit), 'Saved visit')
    objreg.get('bookmark-manager').add(QUrl(visit), 'Saved bookmark')
    window.status.cmd.history.append(':tab-next')
    window.status.cmd.history.append(search)
    sessions.session_manager.save('archive')
    choose(page, data.ON_EXIT, *selected).submit.click()
    choose(page, data.ON_EXIT, 'cookies').cancel.click()

    run('set -t confirm_quit [always]')
    QTimer.singleShot(0, lambda: run('prompt-accept no'))
    run('quit --save cancelled')
    assert window.isVisible() and not quitter.instance.is_shutting_down
    assert not sessions.session_manager.exists('cancelled')
    run('set -t confirm_quit [never]')


def review_saved(page, stage):
    from qutebrowser.malgarin.pages.settings import cookies
    from qutebrowser.malgarin.pages.settings.index import options

    page.activate(options()[cookies.MANAGE], 'edit')
    sheet = page.dialog
    inventory = page.site_data
    if stage == 'restarted':
        sheet.search.setText(review)
        assert sheet.domains.count() == 1
        sheet.domains.setCurrentRow(0)
        sheet.view.click()
        assert sheet.entries.count() == 1 and 'login' in sheet.entries.item(0).text()
        sheet.entries.setCurrentRow(0)
        sheet.remove.click()
        sheet.submit.click()
        until(lambda: not inventory.busy and not inventory.count(review), 'Remove reloaded cookie')
    elif stage != 'restart':
        assert not inventory.count(review)
    sheet.dismiss()


def check_saved(window, inventory, *, cleared):
    commands = window.status.cmd.history.history
    assert (visit not in history.web_history) == cleared
    assert (search not in commands) == cleared
    assert ':tab-next' in commands and visit in objreg.get('bookmark-manager').marks
    assert download.read_bytes() == b'receipt' and sessions.session_manager.exists('archive')
    until(lambda: inventory.count(keep) == 1, 'Unselected persistent cookie')
    assert not inventory.count(remove)


def pending(page, stage):
    """Observe engine acknowledgements, not just the UI's busy indicator."""
    from qutebrowser.malgarin.pages.settings import browsing_data as data

    inventory = page.site_data
    profile = inventory.parent()
    events = []
    if stage == 'quit' and data.CACHE_SIGNAL:
        profile.clearHttpCacheCompleted.connect(lambda: events.append('done'))
        choose(page, data.CLEAR, 'cache').submit.click()
    else:
        seed(inventory, remove)

        def removed(cookie):
            if cookie.domain().lstrip('.') == remove:
                events.append('done')

        profile.cookieStore().cookieRemoved.connect(removed)
        if stage == 'private':
            choose(page, data.CLEAR, 'cookies').submit.click()
        else:
            inventory.remove_domain(remove)
    assert inventory.busy
    history.web_history.history_cleared.connect(lambda: events.append('history'))

    def finished():
        assert not inventory.busy
        assert events == (['done', 'history'] if stage == 'quit' else ['done']), events
        print('Exit:', 'cancellation' if stage == 'restart' else stage)

    quitter.instance.shutting_down.connect(finished)


def exercise():
    # Config sourcing unloads newly imported modules. Wait for profile setup
    # before importing Settings so its QObject types are the installed ones.
    from qutebrowser.malgarin.pages.settings import browsing_data as data

    assert Path(standarddir.data()).resolve().is_relative_to(Path.home() / 'profile')
    stage = os.environ['MALGARIN_STAGE']
    window, = objreg.window_registry.values()
    tab = window.tabbed_browser.widget.currentWidget()
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'settings' and tab.focusProxy().isVisible(), 'Settings')
    page = tab.focusProxy()
    run = CommandRunner(window.win_id).run
    # Restored regular windows have no 'private' entry in the session.
    assert bool(window.is_private) == page.site_data.private == (stage == 'private')
    if stage == 'restart':
        prepare(window, tab, page, run)
    assert runtime.instance.get_obj(data.ON_EXIT) == selected
    if stage != 'private':
        review_saved(page, stage)
        check_saved(window, page.site_data, cleared=stage == 'verify')

    if stage == 'restarted':
        assert objects.args.session == '_restart'
        # Leave the persisted policy in place for the private-only launch.
        run('set -t malgarin.clear_on_exit []')
        print('Exit: restart')
        quitter.quit_()
    elif stage == 'verify':
        sessions.session_manager.load('archive', temp=True)
        restored, = (w for w in objreg.window_registry.values() if w is not window)
        saved = restored.tabbed_browser.widget.currentWidget()
        until(lambda: saved.url() == QUrl('qute://settings/'), 'Saved session content')
        print('Exit: verify')
        quitter.quit_()
    else:
        pending(page, stage)
        if stage == 'restart':
            os.environ['MALGARIN_STAGE'] = 'restarted'
            run('restart')
            assert not quitter.instance.is_shutting_down, 'Restart launched before cookie removal finished'
        else:
            window.close()
            assert not window.isVisible()


# :restart drops positional commands but retains --config-py. Schedule the
# exercise in both processes only after QApplication has been constructed.
globals()['config'].load_autoconfig()
mainloop = app.qt_mainloop


def observe():
    QTimer.singleShot(350, exercise)
    return mainloop()


app.qt_mainloop = observe
