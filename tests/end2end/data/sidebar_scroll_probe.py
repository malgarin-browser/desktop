# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep the first painted row at the sidebar seam, not its old scroll value."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.spaces import Space
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
spaces = strip.spaces
scroll = strip.verticalScrollBar()
run = CommandRunner(window.win_id).run


def rect(item):
    if isinstance(item, Space):
        return strip.header_rect(item)
    return strip.tab_rect(tabs.indexOf(item))


def check(item, gap=-4):
    row = rect(item)
    assert row.top() - strip.body_rect().top() == gap, (row, strip.body_rect(), gap)
    assert strip._at(row.center()) == (item if isinstance(item, Space) else tabs.indexOf(item))
    assert strip.rail.handle.value() == scroll.value()


def park(item, gap=-4):
    scroll.setValue(scroll.value() + rect(item).top() - strip.body_rect().top() - gap)
    check(item, gap)


def settled(name):
    end = monotonic() + 3
    objects.qapp.processEvents()
    while not strip.transitions.isHidden() or strip.rail._motion.isActive():
        assert monotonic() < end, name
        QTest.qWait(10)
    if folder := os.environ.get('QUTE_PHASE2_CAPTURE'):
        strip.grab().save(str(Path(folder) / f'scroll-{name}.png'))


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1040, 390)
    selected = tabs.currentWidget()
    loose, early, pin, *regular = [browser.tabopen(background=True, idx=tabs.count()) for _ in range(15)]
    loose.set_pinned(True)
    spaces.restore([(['Reading', 'Queue'], False, [early], '', ''),
                    (['Work', 'Design', 'Sketch'], False, [pin], '', ''),
                    (['Archive', 'Old'], False, [], '', '')])
    design, sketch = spaces.find('Work/Design'), spaces.find('Work/Design/Sketch')
    archive = spaces.find('Archive')
    settled('initial')
    shelf = rect(loose)
    assert shelf.isValid()

    # The branch crosses another heading. A rename, a new sibling and both
    # inverses must track the same live descendant, including its breadcrumb.
    park(sketch)
    settled('before')
    start = scroll.value()
    run('space-move Work/Design Archive')
    check(sketch)
    assert scroll.value() > start and design.parent is archive
    assert any(b.isVisible() and b.accessibleDescription() == 'Archive/Design' for b in strip.stations.buttons)
    settled('moved')
    run('space-undo')
    check(sketch)
    assert scroll.value() == start
    run('space-rename Work/Design Studio')
    spaces.style_folder(design, 'books', 'amber')
    run('space-create Reading/Inserted')
    check(sketch)
    assert sketch.path == 'Work/Studio/Sketch' and scroll.value() > start
    run('space-undo')
    run('space-delete Reading/Inserted')
    check(sketch)
    assert sketch.path == 'Work/Design/Sketch' and scroll.value() == start

    # Folding above a pin keeps its partial row. Folding the pin away reveals
    # the first surviving ancestor in full, not the clipped top of its label.
    park(pin, -7)
    run('space-toggle Reading')
    settled('pin')
    check(pin, -7)
    run('space-toggle Work/Design')
    check(design, 0)
    assert rect(pin).isEmpty()
    run('space-toggle Work/Design')
    park(pin)
    run('space-toggle Archive')
    spaces.file((pin,), archive)
    check(archive, 0)
    spaces.undo()
    assert spaces.group(pin) is sketch
    check(archive, 0)
    run('space-toggle Archive')
    park(sketch)
    run('space-toggle')
    assert scroll.value() == 0 and rect(sketch).isEmpty()

    # A regular tab survives the entire section hiding. Also move native
    # indices before the old first row, then undo without changing selection.
    row = regular[2]
    park(row)
    strip.stations.disclosure.click()
    settled('open')
    check(row)
    assert rect(sketch).isValid()
    strip.stations.disclosure.click()
    settled('closed')
    check(row)
    assert rect(sketch).isEmpty() and rect(loose) == shelf
    run('space-toggle')
    spaces.apply_batch('file', (regular[0], regular[-1]), archive)
    check(row)
    spaces.undo()
    check(row)
    assert tabs.currentWidget() is selected

    # Keep the pending travel as well as the painted frame when the layout
    # shifts. Focus has its own bookmark, independent of edits inside it.
    rail = strip.rail
    rail.glide(scroll.value() + 32)
    run('space-toggle Reading')
    check(row)
    settled('glide')
    assert rect(row).top() == strip.body_rect().top() - 36
    park(sketch)
    run('space-focus Reading')
    run('space-create Reading/Another')
    run('space-rename Work/Design Studio')
    run('space-unfocus')
    check(sketch)
    run('space-delete Work/Studio/Sketch')
    check(design, 0)
    assert spaces.group(pin) is design and tabs.currentWidget() is selected
    tabs.setCurrentWidget(regular[-1])
    settled('selected')
    assert strip.body_rect().contains(rect(regular[-1]))
    run('space-toggle Reading')
    assert scroll.value() == scroll.maximum() and strip.body_rect().contains(rect(regular[-1]))
    print('Sidebar: anchored edits, folds, focus, filing and undo')
    quitter.quit_()


QTimer.singleShot(300, exercise)
