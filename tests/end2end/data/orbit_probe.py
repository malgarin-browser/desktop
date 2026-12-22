# SPDX-License-Identifier: GPL-3.0-or-later

"""Report completed navigations in the browser process, including new windows."""

import json

from qutebrowser.misc import objects
from qutebrowser.utils import objreg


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

    def loaded(ok):
        if ok:
            tabs.widget.currentWidget().dump_async(report, plain=True)
        else:
            report('Load failed')

    tabs.cur_load_finished.connect(loaded)


objects.qapp.new_window.connect(watch)
watch(objreg.window_registry[0])
