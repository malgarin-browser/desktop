# SPDX-License-Identifier: GPL-3.0-or-later

"""Downloads settings."""
TITLE = 'Downloads'
ICON = 'download-simple'


def register(group):
    add = group('Saving files', 'downloads')
    add('downloads.location.directory', 'Download folder', 'Default folder for saved files.',
        icon='folder-open', kind='folder')
    add('downloads.location.prompt', 'Ask where to save files', 'Choose a folder and file name before each download.')
    add('downloads.location.remember', 'Remember last folder', 'Start in the last folder you chose this session.')

    add = group('Download behavior', 'downloads')
    add('downloads.remove_finished', 'Completed downloads',
        'Choose when to hide new downloads. Files stay on disk.')
    add('downloads.prevent_mixed_content', 'Block insecure downloads',
        'Stop secure pages from downloading files over an unencrypted connection.')

    add = group('File handling', 'pdfs')
    add('content.pdfjs', 'Open PDFs in Malgarin', 'Read PDFs in a tab instead of downloading them.', icon='file-pdf')
