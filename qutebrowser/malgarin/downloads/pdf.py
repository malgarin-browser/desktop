# SPDX-License-Identifier: GPL-3.0-or-later

"""Display and recover PDFs already downloaded without revisiting their source."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat

from qutebrowser.browser import downloads, pdfjs
from qutebrowser.qt.core import QUrl, QUrlQuery
from qutebrowser.utils import message, objreg


def document_path(url: QUrl) -> Path | None:
    """Resolve exactly one temporary basename for both PDF.js and recovery."""
    if not url.isValid() or url.scheme() != 'qute' or url.authority() != 'pdfjs':
        return None
    names = QUrlQuery(url).allQueryItemValues('filename', QUrl.ComponentFormattingOption.FullyDecoded)
    if len(names) != 1 or names[0] in ('', '.', '..'):
        return None
    name = names[0]
    if '/' in name or '\\' in name or '\0' in name:
        return None
    return Path(downloads.temp_download_manager.get_tmpdir().name) / name


@contextmanager
def open_document(path: Path):
    """Never follow a replacement link or block the GUI on a FIFO."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError('Not a regular file')
        yield stream


def _document(url):
    if url.path(QUrl.ComponentFormattingOption.FullyEncoded) != '/web/viewer.html':
        return None
    path = document_path(url)
    if path is None:
        return None
    try:
        with open_document(path) as stream:
            if b'%PDF-' not in stream.read(1024):
                return None
    except OSError:
        return None
    return path


def _name(path):
    # TempDownloadManager uses NamedTemporaryFile(suffix='_' + suggested_name).
    name = re.sub(r'^tmp[a-z0-9_]{8}_', '', path.name)
    name = re.sub(r"[^\w .()'&+-]", '_', name).strip(' .') or 'Document'
    return name if name.lower().endswith('.pdf') else name + '.pdf'


def missing(url: QUrl) -> str:
    path = _document(url)
    return _name(path) if path and not pdfjs.is_available() else ''


def download(page):
    path = _document(page.tab.url())
    if not path:
        message.error('The temporary PDF is no longer available.')
        return
    # Stream the validated local file through the native Save/overwrite flow.
    # WebEngine would send another PDF download straight back to the viewer.
    objreg.get('qtnetwork-download-manager').get(
        QUrl.fromLocalFile(str(path)), win_id=page.tab.win_id,
        suggested_fn=_name(path), prompt_download_directory=True)
