# SPDX-License-Identifier: GPL-3.0-or-later

"""Report completed navigations in the browser process, including new windows."""

import json
from time import monotonic

from qutebrowser.misc import objects
from qutebrowser.qt.core import QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg


def clear(page, selection):
    from qutebrowser.malgarin.pages.settings import browsing_data, cookies
    from qutebrowser.malgarin.pages.settings.index import options

    def until(done):
        deadline = monotonic() + 5
        while not done():
            assert monotonic() < deadline, selection
            QTest.qWait(10)

    if selection.startswith('domain:'):
        domain = selection.removeprefix('domain:')
        page.details(options()[cookies.MANAGE])
        sheet = page.dialog
        sheet.search.setText(domain)
        until(lambda: sheet.domains.count() == 1)
        sheet.domains.setCurrentRow(0)
        sheet.remove.click()
        sheet.submit.click()
        until(lambda: domain not in page.site_data.domains())
        sheet.cancel.click()
    else:
        page.details(options()[browsing_data.CLEAR])
        page.dialog.checks[selection].click()
        page.dialog.submit.click()
        if selection == 'cookies':
            until(lambda: not page.site_data.domains())
    until(lambda: not page.site_data.busy)
    assert page.dialog is None


def watch(window):
    tabs = window.tabbed_browser

    def report(text):
        state = {
            'window': window.win_id,
            'private': window.is_private,
            'windows': len(objreg.window_registry),
            'tabs': tabs.widget.count(),
            'page': text.strip(),
            'marks': objreg.get('bookmark-manager').marks,
        }
        print('Orbit:', json.dumps(state), flush=True)

    def clear_selected(tab):
        selection = tab.url().fragment()
        clear(tab.focusProxy(), selection)
        report('Cleared ' + selection)

    def loaded(ok):
        tab = tabs.widget.currentWidget()
        if ok and tab.url().host() == 'settings' and tab.url().fragment():
            QTimer.singleShot(0, lambda: clear_selected(tab))
        elif ok:
            tab.dump_async(report, plain=True)
        else:
            report('Load failed')

    tabs.cur_load_finished.connect(loaded)


objects.qapp.new_window.connect(watch)
watch(objreg.window_registry[0])
