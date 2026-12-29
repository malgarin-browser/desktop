# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the native privacy sheets and real cookie jars without a network request."""

from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QDateTime, QTimer, QUrl, Qt
from qutebrowser.qt.network import QNetworkCookie
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginecore import QWebEngineCookieStore
from qutebrowser.qt.widgets import QLabel

from qutebrowser.browser import history
from qutebrowser.browser.webengine import cookies as engine
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.pages.settings import browsing_data as data, cookies
from qutebrowser.malgarin.pages.settings.index import options
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, standarddir, urlmatch


visit = 'https://history.example.test/keep-bookmark'
child = 'shop.example.test'
parent = 'example.test'


def until(condition, reason):
    end = monotonic() + 5
    while not condition():
        assert monotonic() < end, reason
        QTest.qWait(10)


def settings(window):
    objects.qapp.setActiveWindow(window)
    tab = window.tabbed_browser.widget.currentWidget()
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'settings' and tab.focusProxy().isVisible(), 'Settings')
    return tab.focusProxy()


def edit(page, key):
    page.activate(options()[key], 'edit')
    return page.dialog


def exceptions(page):
    sheet = edit(page, cookies.RULES)
    sheet.address.setText('co.uk')
    sheet.add.click()
    assert sheet.error.isVisible() and not sheet.draft
    sheet.address.setText('https://shop.alice.github.io:8080/path?query=discard')
    sheet.policy.setCurrentIndex(sheet.policy.findData('no-3rdparty'))
    sheet.add.click()
    assert sheet.draft == {'alice.github.io': 'no-3rdparty'}
    sheet.submit.click()
    assert config.instance.get_obj(cookies.RULES) == {'alice.github.io': 'no-3rdparty'}
    request = QWebEngineCookieStore.FilterRequest()
    request.firstPartyUrl = QUrl('https://shop.alice.github.io/')
    request.thirdParty = False
    assert engine._accept_cookie(request)
    request.thirdParty = True
    assert not engine._accept_cookie(request)
    request.firstPartyUrl = QUrl('https://bob.github.io/')
    assert engine._accept_cookie(request)

    # Native patterns win and cannot be overwritten by an open editor.
    sheet = edit(page, cookies.RULES)
    pattern = urlmatch.UrlPattern('https://*.alice.github.io/*')
    config.instance.set_obj(cookies.ACCEPT, 'all', pattern=pattern)
    sheet.submit.click()
    assert sheet.error.isVisible()
    sheet.cancel.click()
    request.firstPartyUrl = QUrl('https://alice.github.io/')
    assert engine._accept_cookie(request)
    config.instance.unset(cookies.ACCEPT, pattern=pattern)
    assert not engine._accept_cookie(request)


def seed(page, host, path='/', domain='', name=b'login-name'):
    inventory = page.site_data
    group = domain.lstrip('.') or host
    before = inventory.count(group)
    cookie = QNetworkCookie(name, b'fixture-value')
    cookie.setExpirationDate(QDateTime.currentDateTimeUtc().addDays(1))
    cookie.setSecure(True)
    cookie.setHttpOnly(True)
    cookie.setPath(path)
    if domain:
        cookie.setDomain(domain)
    inventory.parent().cookieStore().setCookie(cookie, QUrl('https://' + host + path))
    until(lambda: inventory.count(group) == before + 1, 'Cookie insertion')
    return cookie


def manage(page):
    seed(page, child, domain='.' + parent)
    seed(page, child)
    seed(page, child, '/cart')
    sheet = edit(page, cookies.MANAGE)
    assert sheet.domains.count() == 2
    sheet.search.setText('SHOP')
    sheet.domains.setCurrentRow(0)
    assert sheet.domains.count() == 1
    row = sheet.domains.item(0)
    assert row.data(Qt.ItemDataRole.UserRole) == child and '2 cookies' in row.text()
    sheet.remove.click()
    assert child in sheet.warning.text()
    for text in [row.text(), *(label.text() for label in sheet.findChildren(QLabel))]:
        assert 'fixture-value' not in text and 'login-name' not in text
    sheet.cancel.click()
    assert page.site_data.count(child) == 2 and not sheet.submit.isEnabled()
    sheet.remove.click()
    seed(page, child, '/changed')
    assert not sheet.submit.isEnabled()  # Confirmation expired when the set changed.
    until(lambda: '3 cookies' in row.text(), 'Live cookie count')
    sheet.remove.click()
    sheet.submit.click()
    until(lambda: not page.site_data.count(child), 'Remove both host paths and the new cookie')
    assert page.site_data.count(parent) == 1
    sheet.dismiss()


def individual(page):
    inventory = page.site_data
    store = inventory.parent().cookieStore()
    sibling = 'news.example.test'
    seed(page, sibling, '/cart')
    seed(page, child)
    target = seed(page, child, '/cart')
    seed(page, child, '/cart', domain='.' + child)
    seed(page, child, '/cart', name=b'other')
    sheet = edit(page, cookies.MANAGE)
    sheet.search.setText('SHOP')
    sheet.domains.setCurrentRow(0)
    sheet.view.click()
    assert sheet.entries.count() == 4 and child in sheet.scope.text()

    def select_cart():
        rows = [sheet.entries.item(i) for i in range(sheet.entries.count())]
        assert all('fixture-value' not in row.text() and 'fixture-value' not in row.toolTip() for row in rows)
        cart, = [row for row in rows if 'login-name' in row.text() and '/cart' in row.text()
                 and 'Host only' in row.text()]
        sheet.entries.setCurrentItem(cart)
        QTest.keyClick(sheet.entries, Qt.Key.Key_Delete)
        assert sheet.submit.isEnabled() and child in sheet.warning.text() and '/cart' in sheet.warning.text()
        assert all('fixture-value' not in label.text() for label in sheet.findChildren(QLabel))

    select_cart()
    sheet.cancel.click()
    assert inventory.count(child) == 4 and not sheet.submit.isEnabled()
    select_cart()
    sheet.entries.setCurrentRow((sheet.entries.currentRow() + 1) % 4)
    assert not sheet.submit.isEnabled()
    select_cart()
    target.setValue(b'rotated-fixture-value')
    store.setCookie(target, QUrl('https://' + child + '/cart'))
    until(lambda: not sheet.submit.isEnabled() and inventory.count(child) == 4, 'Same-key replacement')
    sheet.submit.click()
    until(sheet.remove.isEnabled, 'Updated cookie list')
    select_cart()
    removed = []
    connection = store.cookieRemoved.connect(lambda c: removed.append((c.domain(), bytes(c.name()), c.path())))
    sheet.submit.click()
    until(lambda: not inventory.busy and sheet.entries.count() == 3, 'Single cookie removal')
    assert removed == [(child, b'login-name', '/cart')]
    store.disconnect(connection)
    assert inventory.count(parent) == inventory.count(sibling) == 1
    assert set(inventory.identities(child)) == {
        (child, b'login-name', '/'), (child, b'other', '/cart'), ('.' + child, b'login-name', '/cart')}
    sheet.view.click()
    assert '3 cookies' in sheet.domains.currentItem().text()
    sheet.cancel.click()


def clear_guidance(page, *, private):
    page.choose('Privacy & security')
    row, = (i for i, item in enumerate(page.rows.items) if item.key == data.CLEAR)
    index = page.rows.index(row)
    for role in (Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.ToolTipRole):
        text = index.data(role).casefold()
        assert 'cookies' in text and 'cached files' in text
        if private:
            assert 'private windows' in text and 'regular browsing data' in text
            assert 'history' not in text and 'searches' not in text
        else:
            assert 'history' in text and 'recent searches' in text
    for query in ('history', 'recent searches', 'cookies', 'cached files'):
        page.field.setText(query)
        shown = any(item.key == data.CLEAR for item in page.rows.items)
        assert shown == (not private or query in ('cookies', 'cached files')), query
    page.field.clear()


def private_data(page):
    window = MainWindow(private=True)
    window.show()
    window.tabbed_browser.tabopen(QUrl('qute://settings/'), background=False)
    private = settings(window)
    assert private.site_data.private and not private.value(cookies.RULES)
    clear_guidance(private, private=True)
    for key in (cookies.RULES, data.ON_EXIT):
        assert private.inactive(options()[key])
    seed(private, child)
    sheet = edit(private, cookies.MANAGE)
    assert sheet.domains.count() == 1 and sheet.domains.item(0).data(Qt.ItemDataRole.UserRole) == child
    sheet.domains.setCurrentRow(0)
    sheet.view.click()
    assert sheet.entries.count() == 1
    sheet.remove.click()
    sheet.submit.click()
    until(lambda: not private.site_data.busy and not private.site_data.count(child), 'Private cookie removal')
    assert page.site_data.count(child) == 3
    sheet.dismiss()
    seed(private, child)
    sheet = edit(private, data.CLEAR)
    assert set(sheet.checks) == {'cookies', 'cache'}
    assert any('regular browsing data' in label.text().casefold() for label in sheet.findChildren(QLabel))
    sheet.checks['cookies'].click()
    sheet.checks['cache'].click()
    sheet.submit.click()
    until(lambda: not private.site_data.busy and not private.site_data.domains(), 'Private cookies and cache')
    assert page.site_data.count(parent) == 1 and visit in history.web_history
    window.close()


def exercise():
    assert Path(standarddir.data()).resolve().is_relative_to(Path.home() / 'profile')
    host, = objreg.window_registry.values()
    page = settings(host)
    marks = objreg.get('bookmark-manager')
    if page.value(data.ON_EXIT):
        assert page.value(data.ON_EXIT) == 'history,cookies'
        assert page.value(cookies.RULES) == 'alice.github.io no-3rdparty'
        assert visit not in history.web_history and visit in marks.marks
        # The new cookie acknowledges the reopened jar's initial load.
        seed(page, child)
        assert page.site_data.domains() == [child]
        print('Settings: normal quit cleared selected data')
        quitter.quit_()
        return

    exceptions(page)
    manage(page)
    individual(page)
    history.web_history.add_url(QUrl(visit), 'Disposable visit')
    marks.add(QUrl(visit), 'Keep this bookmark')
    commands = host.status.cmd.history
    commands.append(':tab-next')
    commands.append(':open winter trails')
    private_data(page)
    assert ':open winter trails' in commands.history and visit in marks.marks
    objects.qapp.setActiveWindow(host)
    clear_guidance(page, private=False)
    sheet = edit(page, data.CLEAR)
    assert set(sheet.checks) == {'history', 'searches', 'cookies', 'cache'}
    assert not sheet.submit.isEnabled()
    sheet.checks['history'].click()
    sheet.cancel.click()
    assert visit in history.web_history
    sheet = edit(page, data.CLEAR)
    sheet.checks['searches'].click()
    sheet.submit.click()
    assert ':open winter trails' not in commands.history and ':tab-next' in commands.history
    assert visit in history.web_history

    sheet = edit(page, data.ON_EXIT)
    sheet.checks['history'].click()
    config.instance.set_obj(data.ON_EXIT, ['cookies'])
    sheet.submit.click()
    assert sheet.error.isVisible() and page.value(data.ON_EXIT) == 'cookies'
    sheet.cancel.click()
    sheet = edit(page, data.ON_EXIT)
    sheet.checks['history'].click()
    sheet.submit.click()
    assert page.value(data.ON_EXIT) == 'history,cookies'
    assert visit in history.web_history and page.site_data.count(parent) == 1
    print('Settings: cookies and data isolation')
    quitter.quit_()


QTimer.singleShot(350, exercise)
