# SPDX-License-Identifier: GPL-3.0-or-later

"""Sourced at startup by test_malgarin_startup_restore, before Qt's event loop."""

import qutebrowser
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


browser = objreg.get('tabbed-browser', scope='window', window=0)


def report(text):
    print('Application:', objects.qapp.applicationName())
    print('Package:', qutebrowser.basedir)
    print('URL:', bytes(browser.current_url().toEncoded()).decode('ascii'))
    print('Page:', text.strip())
    quitter.quit_(save=True)


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    browser.widget.currentWidget().dump_async(report, plain=True)


browser.cur_load_finished.connect(loaded)
