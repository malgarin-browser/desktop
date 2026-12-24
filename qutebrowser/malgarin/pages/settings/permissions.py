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
QUOTA = 'content.persistent_storage'
HANDLER = 'content.register_protocol_handler'
DEVICES = (CAMERA, MICROPHONE, LOCATION, SCREEN)
PROMPTS = {
    CAMERA: ('Video camera', 'video-camera'),
    MICROPHONE: ('Microphone', 'microphone'),
    JOINT: ('Camera and microphone', 'video-camera'),
    LOCATION: ('Location', 'map-pin'),
    SCREEN: ('Screen sharing', 'browsers'),
    NOTIFICATIONS: ('Notifications', 'bell-simple'),
    CLIPBOARD: ('Clipboard access', 'clipboard-text'),
    'content.mouse_lock': ('Mouse pointer', 'lock'),
    QUOTA: ('Site storage', 'archive'),
    HANDLER: ('Link handling', 'arrow-square-out'),
}
