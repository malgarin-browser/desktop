# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose a view for a native question; qutebrowser still owns the queue."""

from qutebrowser.utils import objreg, usertypes


def create(question, win_id):
    if question.certificate_error is not None:
        from .certificate import CertificateWarning as panel
    elif question.permission is not None:
        from ..pages.settings.permissions import PROMPTS
        if question.permission.option not in PROMPTS:
            return None
        from .permissions import Permission as panel
    elif question.site_message is not None:
        from . import sites
        mode = usertypes.PromptMode
        panel = {mode.alert: sites.Alert, mode.text: sites.SiteInput,
                 mode.yesno: sites.SiteConfirmation, mode.user_pwd: sites.SignIn}[question.mode]
    elif question.quickmark is not None:
        from .quickmarks import ReplaceMark, SaveMark
        panel = ReplaceMark if question.quickmark[0] else SaveMark
    elif question.mode == usertypes.PromptMode.download and question.suggested_filename is not None:
        from ..downloads.save import SaveDownload as panel
    elif question.mode == usertypes.PromptMode.yesno and question.confirmation == 'overwrite':
        from ..downloads.overwrite import Overwrite as panel
    elif question.confirmation is not None and question.mode == usertypes.PromptMode.yesno:
        from . import confirmations
        panel = {
            'pinned': confirmations.Pinned,
            'pinned-group': confirmations.Pinned,
            'duplicate': confirmations.DuplicateTab,
            'history': confirmations.ClearHistory,
            'close': confirmations.CloseWindow,
            'quit': confirmations.CloseWindow,
        }.get(question.confirmation)
        if panel is None:
            return None
    else:
        return None
    controller = objreg.get('malgarin-window', scope='window', window=win_id)
    return panel(question, controller.profile)
