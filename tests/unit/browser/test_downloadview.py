# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

import pytest

from qutebrowser.qt.core import QUrl
from qutebrowser.qt.network import QNetworkRequest

from qutebrowser.api import cmdutils
from qutebrowser.browser import downloads, qtnetworkdownloads, downloadview


class FakeDownload(downloads.AbstractDownloadItem):

    # As this is used for tests, we only override what's actually needed.
    # pylint: disable=abstract-method

    def __init__(self, done: bool, successful: bool = False) -> None:
        super().__init__(manager=None)
        self.done = done
        self.successful = successful

    def url(self) -> QUrl:
        return QUrl('https://example.org/')


@pytest.fixture
def qtnetwork_manager(config_stub, cookiejar_and_cache):
    """A QtNetwork-based download manager."""
    manager = qtnetworkdownloads.DownloadManager()
    yield manager
    manager.deleteLater()


@pytest.fixture
def model(qtnetwork_manager, qtmodeltester, qapp):
    """A simple DownloadModel."""
    model = downloads.DownloadModel(qtnetwork_manager)
    qtmodeltester.check(model)
    return model


@pytest.fixture
def view(model, qtbot):
    """A DownloadView."""
    dv = downloadview.DownloadView(model)
    qtbot.add_widget(dv)
    return dv


@pytest.mark.parametrize('can_clear', [True, False])
@pytest.mark.parametrize('item, expected', [
    # Clicking outside of a download item
    (None, []),

    # Clicking a in-progress item
    (FakeDownload(done=False), ["Cancel", "Copy URL"]),

    # Clicking a successful item
    (
        FakeDownload(done=True, successful=True),
        ["Open", "Open directory", "Remove", "Copy URL"],
    ),

    # Clicking an unsuccessful item
    (
        FakeDownload(done=True, successful=False),
        ["Retry", "Remove", "Copy URL"],
    ),
])
def test_get_menu_actions(can_clear, item, expected, view, qtnetwork_manager):
    if can_clear:
        qtnetwork_manager.downloads.append(FakeDownload(done=True))
        expected = expected.copy() + [None, "Remove all finished"]
    else:
        assert not qtnetwork_manager.downloads
        assert "Remove all finished" not in expected

    actions = view._get_menu_actions(item)
    texts = [action[0] for action in actions]
    assert texts == expected


@pytest.mark.parametrize('action', [
    'download-clear', 'download-remove', 'download-remove --all',
    'Remove', 'Remove all finished',
])
def test_remove_preserves_files_and_running_downloads(
        action, qtnetwork_manager, model, view, config_stub, message_mock,
        qtbot, qnam, tmp_path):
    """Exercise both command and context-menu handlers against real transfers."""
    config_stub.val.downloads.location.directory = str(tmp_path)
    config_stub.val.downloads.location.remember = False
    config_stub.val.downloads.remove_finished = -1
    source = tmp_path / 'source.bin'
    source.write_bytes(b'local download')
    url = QUrl.fromLocalFile(str(source))
    saved = tmp_path / 'saved.bin'
    finished = qtnetwork_manager.get_request(
        QNetworkRequest(url), qnam=qnam, target=downloads.FileDownloadTarget(str(saved)))
    qtbot.wait_until(lambda: finished.done)
    assert finished.successful

    # Keep another transfer pending at the filename prompt while clearing.
    running = qtnetwork_manager.get_request(
        QNetworkRequest(url), qnam=qnam, prompt_download_directory=True)
    question = message_mock.get_question()
    with pytest.raises(cmdutils.CommandError, match='Download 2 is not done'):
        model.download_remove(count=2)
    if action == 'download-clear':
        model.download_clear()
    elif action == 'download-remove':
        model.download_remove(count=1)
    elif action == 'download-remove --all':
        model.download_remove(all_=True)
    else:
        actions = dict(view._get_menu_actions(finished))
        actions[action]()

    assert list(model) == [running]
    assert not running.done
    assert saved.read_bytes() == b'local download'
    assert source.read_bytes() == b'local download'
    later = tmp_path / 'later.bin'
    question.answer = downloads.FileDownloadTarget(str(later))
    question.done()
    qtbot.wait_until(lambda: running.done)
    assert running.successful
    assert later.read_bytes() == b'local download'


def test_stale_remove_action(view, model, qtnetwork_manager):
    """A menu opened on an interrupted download cannot clear it after a retry."""
    item = FakeDownload(done=True)
    qtnetwork_manager._init_item(item, auto_remove=False, suggested_filename='test.bin')
    remove = dict(view._get_menu_actions(item))['Remove']
    item.done = False
    remove()
    assert list(model) == [item]
