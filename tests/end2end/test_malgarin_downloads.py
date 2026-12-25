# SPDX-License-Identifier: GPL-3.0-or-later

"""Download policy across the native WebEngine and QtNetwork paths."""

import logging
from pathlib import Path

import pytest


@pytest.mark.qtwebkit_skip
def test_mixed_content_downloads(quteproc, server, ssl_server, tmp_path):
    quteproc.set_setting('downloads.location.prompt', 'true')
    quteproc.set_setting('downloads.location.directory', str(tmp_path))
    quteproc.set_setting('downloads.remove_finished', '-1')
    quteproc.set_setting('content.tls.certificate_errors', 'load-insecurely')
    page = 'data/downloads/downloads.html'
    quteproc.open_path(page, port=ssl_server.port, https=True, wait=False)
    quteproc.mark_expected(category='message', loglevel=logging.ERROR,
                           message='Certificate error: *')
    quteproc.wait_for_load_finished(page, port=ssl_server.port, https=True,
                                    load_status='warn')

    def point_link_at(path):
        url = quteproc.path_to_url(path)
        quteproc.send_cmd(':jseval --quiet console.log('
                          f'document.getElementById("download").href = "{url}")')
        quteproc.wait_for_js(url)
        return url

    def expect_block():
        quteproc.mark_expected(category='message', loglevel=logging.ERROR,
                               message='Download error: Aborting insecure download *')
        assert not list(tmp_path.iterdir())
        assert not any(line.category == 'prompt' and line.message.startswith('Asking question ')
                       and 'Save file to:' in line.message for line in quteproc._data)

    # QtNetwork knows the destination before making a request, even with an
    # explicit filename or a hint which bypasses the location prompt.
    url = point_link_at('data/downloads/download.bin')
    quteproc.send_cmd(f':download {url} --dest blocked.bin')
    expect_block()
    quteproc.send_cmd(':hint links download')
    quteproc.wait_for(message='hints: *')
    quteproc.send_cmd(':hint-follow a')
    expect_block()
    assert not server.get_requests()

    # WebEngine identifies a download only after receiving the response.
    quteproc.send_cmd(':click-element id download')
    expect_block()
    quteproc.set_setting('downloads.location.prompt', 'false')
    quteproc.set_setting('content.pdfjs', 'true')
    point_link_at('data/misc/test.pdf')
    quteproc.send_cmd(':click-element id download')
    expect_block()

    # The exception belongs to the HTTPS page, not the HTTP file server.
    quteproc.send_cmd(f':set -u https://localhost:{ssl_server.port} '
                      'downloads.prevent_mixed_content false')
    point_link_at('data/downloads/download.bin')
    quteproc.send_cmd(':click-element id download')
    quteproc.wait_for(category='downloads', message='Download download.bin finished')
    second = quteproc.path_to_url('data/downloads/download2.bin')
    quteproc.send_cmd(f':download {second}')
    quteproc.wait_for(category='downloads', message='Download download2.bin finished')

    quteproc.send_cmd(':download-clear')
    quteproc.send_cmd(':download-remove')
    quteproc.mark_expected(category='message', loglevel=logging.ERROR,
                           message="There's no download!")
    fixtures = Path(__file__).parent / 'data' / 'downloads'
    for name in ('download.bin', 'download2.bin'):
        assert (tmp_path / name).read_bytes() == (fixtures / name).read_bytes()
