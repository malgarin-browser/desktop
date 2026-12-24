# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the real gallery, live light/dark crops and saved personal images."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.gui import QColor, QImage
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.pages.backgrounds.personal import path_for, saved_images
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


win, = objreg.window_registry.values()
run = CommandRunner(win.win_id).run
source = Path.cwd() / 'wallpaper.png'


def until(condition, reason):
    end = monotonic() + 6
    while not (value := condition()):
        assert monotonic() < end, reason
        QTest.qWait(10)
    return value


def click(widget):
    window = widget.window()
    window._messageview.clear_messages()
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton,
                     pos=widget.mapTo(window, widget.rect().center()))

def choose(label):
    menu = until(QApplication.activePopupWidget, 'Missing menu for ' + label)
    action = next((item for item in menu.actions() if label in item.text() or label == item.data()), None)
    assert action, [item.text() for item in menu.actions()]
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: not QApplication.activePopupWidget(), 'Menu did not dismiss')


def home(window):
    tab = window.tabbed_browser.widget.currentWidget()
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'start', 'No Home')
    return tab.focusProxy()


def backgrounds(page):
    click(page.options)
    choose('Background')
    return until(lambda: page.dialog, 'Missing backgrounds')


def sample(target):
    return target.grab().scaled(64, 40).toImage().copy(24, 12, 38, 12)


def thumbnails(gallery):
    # Exclude borders, checkmarks and captions: compare the actual artwork.
    return {t.text(): t.grab().scaled(96, 64).toImage().copy(9, 8, 46, 24)
            for t in gallery.group.buttons()}


def catalogue(page, peer):
    gallery = backgrounds(page)
    original = sample(peer)
    assert gallery.group.checkedButton().text() == 'Hush Bay'
    names = [tile.text() for tile in gallery.group.buttons() if not tile.isChecked()]
    paired = {'Undercurrent', 'Moonpine', 'Sirocco', 'Sunward', 'Saltglass', 'Ridgeline'}
    assert paired.issubset(names)
    light_previews = thumbnails(gallery)
    assert len(names) == 18
    run('malgarin-theme dark')
    dark_previews = thumbnails(gallery)
    assert {name for name in dark_previews if dark_previews[name] != light_previews[name]} == paired | {'Hush Bay'}
    for previews in (dark_previews, light_previews):
        seen = []
        for name, image in previews.items():
            assert not image.isNull() and image not in seen, name
            seen.append(image)
    night = sample(peer)
    assert night != original
    run('malgarin-theme light')
    rendered, dark = [original], [night]
    for name in names:
        tile = next(tile for tile in gallery.group.buttons() if tile.text() == name)
        gallery.ensureWidgetVisible(tile)
        click(tile)
        assert gallery.group.checkedButton() is tile, name
        gallery.ensureWidgetVisible(gallery.submit)
        click(gallery.submit)
        assert not page.dialog and runtime.val.malgarin.background == tile.key
        image = sample(peer)
        assert image not in rendered, name
        rendered.append(image)
        if name in paired:
            run('malgarin-theme dark')
            night = sample(peer)
            assert night != image and night not in dark, name
            dark.append(night)
            run('malgarin-theme light')
            assert sample(peer) == image, name
        gallery = backgrounds(page)
        assert gallery.group.checkedButton().text() == name
    # A change in another window must win over a stale selection.
    runtime.instance.set_obj('malgarin.background', 'hush-bay')
    gallery.submit.click()
    assert gallery.error.isVisible() and sample(peer) == original
    gallery.cancel.click()
    runtime.instance.set_obj('malgarin.background', 'missing-scene')
    assert sample(peer) == original
    runtime.instance.set_obj('malgarin.background', 'hush-bay')


def upload(page, color):
    image = QImage(640, 360, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(source))
    gallery = backgrounds(page)
    gallery._load(str(source))
    until(lambda: gallery.pending, 'No draft preview')
    assert not path_for(gallery.pending[0]).exists()
    return gallery


def exercise():
    win.resize(1280, 820)
    run('malgarin-theme light')
    page = home(win)
    assert page.intro.isVisible()  # Explicit URLs must not auto-open search.
    if os.environ['MALGARIN_STAGE'] == 'choose':
        other = MainWindow(private=False)
        other.tabbed_browser.tabopen(QUrl('qute://start/'))
        other.show()
        peer = home(other)
        objects.qapp.setActiveWindow(win)
        catalogue(page, peer)
        before = sample(peer)
        gallery = upload(page, '#00abff')
        gallery.cancel.click()
        assert not saved_images() and sample(peer) == before
        gallery = upload(page, '#e04060')
        chosen, _ = gallery.pending
        gallery.submit.click()
        assert saved_images() == [chosen] and sample(peer) != before
        source.unlink()
        print('Gallery: 19 scenes, 7 pairs, thumbnails, cancel and apply')
    else:
        key, = saved_images()
        assert not source.exists() and key == runtime.val.malgarin.background
        pixel = sample(page).pixelColor(25, 7)
        assert pixel.red() > 200 and pixel.green() < 90 and pixel.blue() < 115, pixel.name()
        gallery = backgrounds(page)
        assert gallery.group.checkedButton().key == key
        gallery.remove.click()
        gallery.cancel.click()
        assert saved_images() == [key]
        print('Restart: only the applied copy survived')
    quitter.quit_()


QTimer.singleShot(350, exercise)
