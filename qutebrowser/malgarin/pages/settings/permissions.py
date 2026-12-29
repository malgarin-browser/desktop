# SPDX-License-Identifier: GPL-3.0-or-later

"""Native settings keys and display metadata for website requests."""

SAVED = 'malgarin.site_permissions'
CAMERA = 'content.media.video_capture'
MICROPHONE = 'content.media.audio_capture'
JOINT = 'content.media.audio_video_capture'
LOCATION = 'content.geolocation'
SCREEN = 'content.desktop_capture'
NOTIFICATIONS = 'content.notifications.enabled'
CLIPBOARD = 'content.javascript.clipboard'
MOUSE = 'content.mouse_lock'
QUOTA = 'content.persistent_storage'
HANDLER = 'content.register_protocol_handler'
MEDIA = (CAMERA, MICROPHONE)
DEVICES = (*MEDIA, LOCATION, SCREEN)
PROMPTS = {
    CAMERA: ('Video camera', 'video-camera'),
    MICROPHONE: ('Microphone', 'microphone'),
    JOINT: ('Camera and microphone', 'video-camera'),
    LOCATION: ('Location', 'map-pin'),
    SCREEN: ('Screen sharing', 'browsers'),
    NOTIFICATIONS: ('Notifications', 'bell-simple'),
    CLIPBOARD: ('Clipboard access', 'clipboard-text'),
    MOUSE: ('Mouse pointer', 'lock'),
    QUOTA: ('Site storage', 'archive'),
    HANDLER: ('Link handling', 'arrow-square-out'),
}


def saved_choices(*, private):
    """Block and allow labels shared by site requests and Saved permissions."""
    return ('Block this session', 'Allow this session') if private else ('Always block', 'Always allow')
