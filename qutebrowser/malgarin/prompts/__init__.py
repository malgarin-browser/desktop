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
    else:
        return None
    controller = objreg.get('malgarin-window', scope='window', window=win_id)
    return panel(question, controller.profile)
