# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise native hints, filtering and Glance on a disposable WebEngine page."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.keyinput import modeman
from qutebrowser.keyinput.keyutils import KeySequence
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.hints.links import HintRow
from qutebrowser.misc import quitter
from qutebrowser.qt.core import QEvent, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import objreg, usertypes


_CHAPTERS = (
    ('Tutorial', 'Start here: a tour of Python’s syntax and features'),
    ('Installing Python modules', 'Third-party modules and PyPI.org'),
    ('Built-ins reference', 'Built-in functions and classes'),
    ('Extending and embedding', 'For C/C++ programmers'),
    ('Library reference', 'Keep this under your pillow'),
    ('Python’s C API', 'C API reference'),
    ('Language reference', 'Syntax and language elements'),
    ('FAQs', 'Frequently asked questions (with answers!)'),
    ('Python setup and usage', 'How to install, configure, and use Python'),
    ('Deprecations', 'Deprecated functionality'),
)

win, = objreg.window_registry.values()
manager = modeman.instance(win.win_id)
mode = usertypes.KeyMode
run = CommandRunner(win.win_id).run
tabs = win.tabbed_browser.widget
row = win.findChild(HintRow)


def until(done, reason):
    deadline = monotonic() + 5
    while not (result := done()):
        assert monotonic() < deadline, (reason, tabs.currentWidget().url(), manager.mode, QApplication.focusWidget())
        QTest.qWait(10)
    return result


def press(sequence):
    for info in KeySequence.parse(sequence):
        for event in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(win.windowHandle(), info.to_event(event))
        QTest.qWait(10)


def js(code):
    result = []
    tabs.currentWidget().run_js_async(code, result.append)
    until(lambda: result, code)
    return result[0]


def header(title='Follow link', typed=''):
    until(lambda: manager.mode == mode.hint, 'No native hints for ' + title)
    assert row.isVisible() and row.width() == win.width() and row.y() == 0, row.geometry()
    assert row.accessibleName() == title, row.accessibleName()
    assert row.accessibleDescription() == ('Typed ' + typed if typed else ''), row.accessibleDescription()
    assert not win.status.isVisible() and not win.status.txt.text(), win.status.txt.text()
    tab = tabs.currentWidget()
    assert tab.isAncestorOf(QApplication.focusWidget()), QApplication.focusWidget()
    return manager.hintmanager._context.labels


def closed():
    until(lambda: manager.mode == mode.normal, 'Did not return to normal mode')
    assert not row.isVisible() and manager.hintmanager._context is None


def fill(label, split=False):
    image = label.grab().toImage()
    ink = objreg.get('malgarin-profile').ink
    # Sample the side gutters, outside the glyphs even on dense pages.
    y = image.height() // 2
    assert image.pixelColor(3, y).name() == (ink.selected if split else ink.accent)
    assert image.pixelColor(image.width() - 4, y).name() == ink.accent


def guide(site):
    (site / 'chapter.html').write_text('<title>Chapter</title>', encoding='utf-8')
    page = '''<!doctype html><meta charset="utf-8"><title>Guide</title>
        <style>
          body { margin:0; background:#222; color:#ddd; font:17px Arial }
          a { font-size:23px; color:#8ab4f8; text-decoration:none }
          i { display:block; margin-top:6px }
          main { display:grid; grid-template-columns:432px auto; grid-auto-rows:77px;
                 padding:15px 0 0 65px }
          .light { background:white; color:#222 }
          .light a { color:#00749c }
          .dense main { padding:720px 0 840px 0; grid-auto-rows:21px; grid-template-columns:1fr }
          .dense a { font-size:15px }
          .dense i { display:none }
          @media (max-width: 850px) { .responsive main { padding-left:112px } }
        </style><main>'''
    path = site / 'guide.html'
    path.write_text(page + ''.join(
        f'<div><a href="chapter.html#{n}">{title}</a><i>{description}</i></div>'
        for n, (title, description) in enumerate(_CHAPTERS)) + '</main>', encoding='utf-8')
    tab = tabs.currentWidget()
    tab.load_url(QUrl.fromLocalFile(str(path)))
    until(lambda: tab.title() == 'Guide' and tab.load_status().name == 'success', 'Guide did not load')
    tab.setFocus()
    return tab


def letters(tab):
    press('f')
    labels = header()
    assert labels['as'].elem['href'] == 'chapter.html#1'
    for name, label in labels.items():
        assert label.text() == name and label.isVisible()
        rect = label.elem.rect_on_view()
        assert label.geometry().right() < rect.left()
        assert abs(label.geometry().center().y() - rect.center().y()) < 2
    fill(labels['as'])
    press('a')
    header(typed='a')
    assert {name for name, label in labels.items() if label.isVisible()} == {'aa', 'as', 'ad', 'aj'}
    fill(labels['as'], split=True)
    press('<Backspace>')
    assert all(label.isVisible() for label in header().values())
    fill(labels['as'])
    press('<Escape>')
    closed()
    assert win.status.isHidden() and tab.title() == 'Guide' and tabs.count() == 1

    press('F')
    header('Open in new tab')
    press('a')
    # The current selection and native parser must survive profile changes.
    js('document.body.className = "light"')
    run('set -t malgarin.appearance light')
    run('set -t hints.uppercase true')
    run('bind --mode hint <Ctrl-j> hint-follow')
    labels = header('Open in new tab', 'a')
    assert labels['as'].isVisible() and not labels['sa'].isVisible()
    assert labels['as'].text() == 'AS'
    fill(labels['as'], split=True)
    run('set -t hints.uppercase false')
    press('s')
    closed()
    until(lambda: tabs.count() == 2 and tabs.currentWidget().url().fragment() == '1', 'F did not open #1')
    other = tabs.currentWidget()
    until(lambda: other.title() == 'Chapter', 'Background page not ready')
    tabs.setCurrentWidget(tab)
    run('tab-split')
    until(lambda: other.isVisible() and tab.isVisible(), 'Missing split')
    press('f')
    labels = header()
    assert all(label.parentWidget() is tab and tab.rect().contains(label.geometry())
               for label in labels.values() if not label.target.isEmpty())
    press('a')
    run('split-focus')
    closed()
    assert tabs.currentWidget() is other and other.isAncestorOf(QApplication.focusWidget())
    assert tab.title() == 'Guide' and other.url().fragment() == '1'
    run('split-separate')
    run('tab-close')
    until(lambda: tabs.currentWidget() is tab and tab.width() > 850, 'Original tab missing')
    # Chromium receives the expanded viewport after Qt has resized the split.
    until(lambda: js('window.innerWidth') > 850, 'Guide still laid out at split width')


def manual(tab):
    run('set -t hints.auto_follow never')
    press(',g')
    header('Preview in Glance')
    press('as')
    header('Preview in Glance', 'as')
    glance = win.findChild(Glance)
    assert glance.preview is None and row.context.to_follow == 'as'
    press('<Backspace>')
    labels = header('Preview in Glance', 'a')
    assert labels['ad'].isVisible() and row.context.to_follow is None
    assert labels['ad'].elem['href'] == 'chapter.html#2', labels['ad'].elem['href']
    press('<Return>')
    assert manager.mode == mode.hint and glance.preview is None
    win._messageview.clear_messages()
    press('d')
    assert row.context.to_follow == 'ad' and glance.preview is None
    run('unbind --mode hint <Return>')
    assert row.confirm_key == 'Ctrl + J', row.confirm_key
    press('<Ctrl-j>')
    closed()
    until(lambda: glance.preview and glance.preview.url().fragment() == '2', 'Glance did not preview #2')
    press('<Escape>')
    until(lambda: glance.preview is None, 'Escape did not dismiss Glance')
    assert tabs.currentWidget() is tab and tabs.count() == 1

    run('hint --mode number')
    header()
    press('py')
    numeric = header(typed='py')
    assert {label.elem['href'] for label in numeric.values()} == {
        'chapter.html#1', 'chapter.html#5', 'chapter.html#8'}
    press('<Space>c')
    assert row.context.to_follow == '00'
    press('<Backspace>')
    assert row.context.to_follow is None and len(header(typed='py ')) == 3
    press('0<Backspace>')
    assert len(header(typed='py ')) == 3 and row.context.to_follow is None
    press('<Escape>')
    closed()
    run('set -t hints.auto_follow unique-match')


def geometry(tab):
    # Zoom changes the responsive padding; scaling the original rectangles
    # alone would leave the badges on the wrong side of the new gutter.
    js('document.body.className = "light responsive"')
    press('f')
    first = header()['aa']
    assert first.elem.rect_on_view().left() == 65
    press('a')
    tab.zoom.set_factor(1.25)
    until(lambda: first.elem.rect_on_view().left() == 140, 'Zoom did not refresh the original target')
    assert 0 < first.elem.rect_on_view().left() - first.geometry().right() < 16, first.geometry()
    assert header(typed='a')['aa'] is first
    tab.zoom.set_factor(1)
    until(lambda: first.elem.rect_on_view().left() == 65, 'Zoom did not restore geometry')
    press('<Escape>')
    closed()

    run('set -t statusbar.show always')
    run('set -t hints.uppercase true')
    win.resize(320, 360)
    js('document.body.className = "light dense"; scrollTo(0, 699)')
    until(lambda: tab.scroller.pos_px().y() == 699, 'Guide did not scroll')
    press('f')
    labels = header()
    assert labels['as'].text() == 'AS'
    rects = []
    for label in labels.values():
        rect = label.geometry()
        assert tab.rect().contains(rect), (rect, tab.rect())
        assert rect.left() > label.elem.rect_on_view().right(), rect
        assert not any(rect.intersects(other) for other in rects), (rect, rects)
        rects.append(rect)
    # Pages can scroll themselves while hinting. An offscreen tag must not
    # cover a visible one or disappear from the native filter.
    js('scrollBy(0, 70)')
    first = labels['aa']
    until(lambda: not tab.rect().intersects(first.geometry()), 'Scrolled tag pinned at viewport edge')
    assert first.isVisible() and labels['aj'].y() == rects[3].y() - 70
    until(lambda: first.elem.rect_on_view().bottom() < 0, 'Mouse target did not follow scroll')
    js('scrollBy(0, -70)')
    until(lambda: first.geometry() == rects[0], 'Scrolled tag did not return')
    press('a')
    header(typed='a')
    runtime.instance.set_obj('colors.hints.bg', '#aa1122')
    assert labels['aj'].grab().toImage().pixelColor(4, 4).name() == '#aa1122'
    runtime.instance.unset('colors.hints.bg')
    fill(labels['aj'], split=True)
    press('j')
    closed()
    until(lambda: tab.url().fragment() == '3' and tab.title() == 'Chapter' and
          tab.load_status().name == 'success', 'f did not follow #3')
    assert tabs.count() == 1 and win.status.isVisible()


def mouse_target(tab):
    # A button uses native mouse events, unlike an ordinary link. After the
    # scroll the second button occupies the first one's initial coordinates.
    js('''document.body.innerHTML = `<style>
        body { height:1200px } button { position:absolute; left:90px }
        </style><button style=\"top:100px\">First</button><button style=\"top:170px\">Second</button>`;
        document.addEventListener('click', e => { document.title = e.target.textContent; });
        scrollTo(0, 0)''')
    until(lambda: tab.scroller.pos_px().y() == 0, 'Chapter not at top')
    press('f')
    labels = header()
    assert labels['as'].elem.rect_on_view().top() == 170
    js('scrollBy(0, 70)')
    until(lambda: labels['as'].elem.rect_on_view().top() == 100, 'Stale button coordinates')
    press('aa')
    closed()
    until(lambda: tab.title() == 'First', 'Scrolled click did not reach its original button')


def exercise():
    QApplication.setActiveWindow(win)
    win.resize(964, 460)
    for setting in ('tabs.show never', 'statusbar.show never', 'tabs.background false',
                    'malgarin.appearance dark', 'hints.chars asdj', 'hints.min_chars 2',
                    'hints.scatter false', 'hints.uppercase false'):
        run('set -t ' + setting)
    with TemporaryDirectory() as folder:
        tab = guide(Path(folder))
        letters(tab)
        manual(tab)
        geometry(tab)
        mouse_target(tab)
    print('PASS: links', flush=True)
    quitter.quit_()


QTimer.singleShot(300, exercise)
