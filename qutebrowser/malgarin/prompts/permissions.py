# SPDX-License-Identifier: GPL-3.0-or-later

"""Present only the choices offered by the requesting WebEngine profile."""

from ..pages.settings import permissions
from .dialog import Decision


class Permission(Decision):
    normal_height = 250

    def _build(self, question):
        request = question.permission
        option, keys = request.option, request.keys
        private = request.store.private
        title, icon = permissions.PROMPTS[option]
        if not keys:
            self.normal_height = 192
        # Preserve dynamic details such as storage amounts, protocols and
        # whether screen sharing also includes audio.
        action = question.site_message
        body = {
            'record audio/video?': 'Allow this site to record audio and video?',
            'access your location?': 'Share your location with this site?',
            'show notifications?': 'Allow this site to send notifications?',
            'read and write your clipboard?': 'Allow this site to read and replace what you’ve copied? This can include passwords.',
        }.get(action, 'Allow this site to ' + action)
        if option == permissions.HANDLER and request.scheme:
            body = f'Let this site open {request.scheme} links for this session?'
            if keys:
                body += ' This applies only to this site and link type.'
        saved_block, saved_allow = permissions.saved_choices(private=private)
        if keys and option == permissions.JOINT:
            scope = 'both devices' if len(keys) == 2 else 'the ' + permissions.PROMPTS[keys[0]][0].lower()
            body += f' “{saved_allow}” and “{saved_block}” apply to {scope}.'
        if private:
            body += ' Private decisions expire when you close all private windows.'
        self._header(title, icon, body)
        deny, allow = ('Block', 'Allow') if option == permissions.HANDLER else ('Block once', 'Allow once')
        self.actions = [self._answer(deny, 'no', 191, 'text'), self._answer(allow, 'yes', 191, 'accent')]
        self.saved = []
        if keys:
            self.saved = [self._answer(saved_block, 'no', 191, 'quiet', save=True),
                          self._answer(saved_allow, 'yes', 191, 'quiet', save=True)]
