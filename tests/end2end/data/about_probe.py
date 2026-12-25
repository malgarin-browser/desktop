# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the About artwork's controls and bundled notices in the real tab."""

from pathlib import Path
import platform
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.widgets import QLabel, QPushButton

import qutebrowser
from qutebrowser import malgarin
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, version


host, = objreg.window_registry.values()
tabs = host.tabbed_browser.widget
run = CommandRunner(host.win_id).run
source = 'https://github.com/malgarin-browser/desktop'


def until(done, reason):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, (reason, tabs.currentWidget().url())
        QTest.qWait(10)


def external(button, url):
    count = tabs.count()
    origin = tabs.currentWidget()
    button.click()
    # The offline proxy need not commit the requested page.
    until(lambda: tabs.count() == count + 1 and tabs.currentWidget().url(requested=True) == QUrl(url), url)
    run('tab-close')
    until(lambda: tabs.currentWidget() is origin, 'Return to About')


def check_credits(about):
    about.credits.click()
    credits = about.dialog
    labels = '\n'.join(label.text() for label in credits.findChildren(QLabel))
    assert 'GNU General Public License' in labels and qutebrowser.__copyright__ in labels
    assert f'Malgarin {malgarin.__version__}' in labels
    assert f'qutebrowser {qutebrowser.__version__}' in labels

    def resource(name):
        return next(btn for btn in credits.findChildren(QPushButton) if name in btn.accessibleName())

    external(resource('Malgarin source'), source)
    external(resource('qutebrowser source'), 'https://github.com/qutebrowser/qutebrowser')
    for name, notice in (('Phosphor Icons', 'Copyright (c) 2023 Phosphor Icons'),
                         ('Geist typeface', 'Copyright 2024 The Geist Project Authors')):
        button = resource(name)
        button.click()
        assert credits.notice.isVisible() and notice in credits.notice.toPlainText()
        assert tabs.currentWidget() is about.tab
        credits.back.click()
        assert button.hasFocus() and not credits.notice.isVisible()
    loaded = QSignalSpy(about.tab.load_finished)
    credits.submit.click()
    assert loaded.wait(5000) and loaded[0][0]
    assert tabs.currentWidget().url() == QUrl('qute://gpl/')
    text = []
    tabs.currentWidget().dump_async(text.append, plain=True)
    until(lambda: text, 'License text')
    assert 'GNU GENERAL PUBLIC LICENSE' in text[0]


def exercise():
    objects.qapp.setActiveWindow(host)
    run('version')
    tab = tabs.currentWidget()
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'version' and
          tab.focusProxy().isVisible(), 'Native About page')
    about = tab.focusProxy()
    assert tab.title() == 'About Malgarin'
    assert objects.qapp.applicationVersion() == malgarin.__version__ != qutebrowser.__version__
    for mode in ('light', 'dark'):
        config.instance.set_str('malgarin.appearance', mode)
        assert about.light == (mode == 'light')
    clip = objects.qapp.clipboard()
    about.version.click()
    assert clip.text() == malgarin.__version__
    assert about.version.accessibleDescription() == 'Copied'
    host.resize(442, 610)
    about.expanded.click()
    assert about.info.isVisible() and about.scroll.verticalScrollBar().maximum() > 0
    about.info.copy.click()
    summary = clip.text()
    engine = version.qtwebengine_versions()
    assert summary.splitlines() == [
        f'Malgarin: {malgarin.__version__}', f'Upstream base: qutebrowser {qutebrowser.__version__}',
        f'Operating system: {platform.system()} / {platform.machine()}',
        f'Display: {objects.qapp.platformName()}', f'Qt WebEngine: {engine.webengine}',
        f'Chromium: {engine.chromium or "Unknown"}', f'Python: {platform.python_version()}',
    ]
    assert str(Path.home()) not in summary
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Escape)
    assert not about.info.isVisible() and about.expanded.hasFocus()
    host.resize(1120, 760)
    about.links[2].click()
    assert about.dialog.preview.text() == summary and not version.pastebin_url
    about.dialog.cancel.click()
    external(about.links[3], source)
    external(about.site, 'https://qutebrowser.org/')
    check_credits(about)
    print('PASS: about and credits')
    quitter.quit_()


QTimer.singleShot(300, exercise)
