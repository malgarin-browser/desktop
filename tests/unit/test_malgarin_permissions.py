# SPDX-License-Identifier: GPL-3.0-or-later

"""Origin, policy and prompt boundaries for Malgarin site permissions."""

import pytest

from qutebrowser.qt.core import QObject, QUrl
from qutebrowser.browser import shared
from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin import permissions
from qutebrowser.utils import urlmatch


SITE = 'https://meet.example'
CAMERA = 'content.media.video_capture'
MIC = 'content.media.audio_capture'
BOTH = 'content.media.audio_video_capture'


class Profile(QObject):

    def __init__(self, *, private=False):
        super().__init__()
        self.private = private
        permissions.install(self)

    def isOffTheRecord(self):
        return self.private


@pytest.fixture
def regular(config_stub):
    return Profile()


def request(profile, option=CAMERA, url=SITE):
    return permissions.Request(profile, QUrl(url), option)


def test_exact_origin_and_selective_forget(regular):
    request(regular, url='https://MEET.example:443/a?q=b#c').save(True)
    request(regular, MIC).save(False)
    request(regular, url=SITE + ':8443').save(False)
    assert request(regular, url=SITE + '/other').resolve()[0] is True
    for other in ['http://meet.example', 'https://sub.meet.example', 'https://meet.example.org']:
        assert request(regular, url=other).resolve()[0] is None

    permissions.forget(regular, SITE, CAMERA)
    assert request(regular).resolve()[0] is None
    assert set(permissions.decisions(regular)) == {(SITE, MIC, False), (SITE + ':8443', CAMERA, False)}
    for site, option in [(SITE, CAMERA), (SITE + '/', MIC), (SITE, BOTH)]:
        with pytest.raises(ValueError):
            permissions.forget(regular, site, option)


def test_private_session_does_not_read_or_write_regular_answers(regular, qtbot, yaml_config_stub):
    with qtbot.wait_signal(yaml_config_stub.changed):
        request(regular).save(True)
    private = Profile(private=True)
    with qtbot.assert_not_emitted(yaml_config_stub.changed):
        assert request(private).resolve()[0] is None
        request(private).save(False)
        assert request(private).resolve()[0] is False
        replacement = Profile(private=True)
        assert not list(permissions.decisions(replacement))
        assert request(regular).resolve()[0] is True
        permissions.forget(private, SITE, CAMERA)
        assert request(private).resolve()[0] is None
    assert list(permissions.decisions(regular)) == [(SITE, CAMERA, True)]


@pytest.mark.parametrize('blocked', [CAMERA, MIC])
def test_combined_request_respects_device_block(regular, config_stub, blocked):
    config_stub.set_obj(BOTH, True)
    request(regular, blocked).save(False)
    assert request(regular, BOTH).resolve()[0] is False
    permissions.forget(regular, SITE, blocked)
    config_stub.set_obj(blocked, False)
    assert request(regular, BOTH).resolve()[0] is False


def test_explicit_combined_ask_overrides_saved_devices(regular, config_stub):
    request(regular, BOTH).save(True)
    config_stub.set_obj(BOTH, 'ask', pattern=urlmatch.UrlPattern(SITE))
    assert request(regular, BOTH).resolve() == (None, ())
    config_stub.set_obj(MIC, False)
    assert request(regular, BOTH).resolve()[0] is False


def test_combined_answer_only_changes_undecided_device(regular):
    request(regular, MIC).save(True)
    request(regular, BOTH).save(False)
    assert request(regular, MIC).resolve()[0] is True
    assert request(regular).resolve()[0] is False
    permissions.forget(regular, SITE, CAMERA)
    assert request(regular, BOTH).resolve()[0] is None


def test_explicit_policy_suspends_saved_grant(regular, config_stub):
    request(regular).save(True)
    config_stub.set_obj(CAMERA, False)
    assert request(regular).resolve()[0] is False
    config_stub.set_obj(CAMERA, 'ask')
    assert request(regular).resolve()[0] is True
    config_stub.set_obj(CAMERA, 'ask', pattern=urlmatch.UrlPattern(SITE))
    assert request(regular).resolve() == (None, ())
    with pytest.raises(ValueError):
        request(regular).save(False)


def test_clipboard_access_is_not_paste_permission(regular, config_stub):
    option = 'content.javascript.clipboard'
    request(regular, option).save(True)
    config_stub.set_obj(option, 'access')
    assert request(regular, option).resolve()[0] is False
    config_stub.set_obj(option, 'access-paste')
    assert request(regular, option).resolve()[0] is True


@pytest.mark.parametrize('option,url', [
    (CAMERA, 'file:///tmp/example.html'),
    (CAMERA, 'https://user@meet.example'),
    ('content.register_protocol_handler', SITE),
])
def test_no_ambiguous_saved_grants(regular, option, url):
    with pytest.raises(ValueError):
        request(regular, option, url).save(True)
    assert not list(permissions.decisions(regular))


@pytest.mark.parametrize('save,private', [(False, False), (False, True), (True, True)])
def test_prompt_session_scope(save, private, key_config_stub, qtbot, yaml_config_stub):
    profile = Profile(private=private)
    answers = []
    with qtbot.assert_not_emitted(yaml_config_stub.changed):
        question = shared.feature_permission(
            QUrl(SITE), CAMERA, 'record video', lambda: answers.append(True),
            lambda: answers.append(False), [], profile=profile)
        widget = prompt.YesNoPrompt(question)
        qtbot.add_widget(widget)
        widget.accept('yes', save=save)
        question.done()
    assert answers == [True]
    assert request(profile).resolve()[0] is (True if save else None)


def test_pending_prompt_cannot_override_new_block(regular, config_stub):
    answers = []
    question = shared.feature_permission(
        QUrl(SITE), BOTH, 'record audio/video', lambda: answers.append(True),
        lambda: answers.append(False), [], profile=regular)
    config_stub.set_obj(MIC, False)
    question.answer = True
    question.done()
    assert answers == [False]
