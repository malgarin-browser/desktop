# SPDX-FileCopyrightText: Imran Sobir
# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import time
import logging

import py.path
from qutebrowser.qt.core import QUrl
import pytest

from qutebrowser.browser import qutescheme, pdfjs, downloads
from qutebrowser.utils import resources
from qutebrowser.misc import guiprocess


class TestDataForUrl:
    @pytest.mark.parametrize(
        "url, expected",
        [
            # QUrl.UrlFormattingOption.StripTrailingSlash
            (QUrl("qute://abc/xyz/"), QUrl("qute://abc/xyz")),
            # QUrl.UrlFormattingOption.NormalizePathSegments
            (QUrl("qute://abc/uvw/../xyz"), QUrl("qute://abc/xyz")),
            # Adding host trailing slash
            (QUrl("qute://abc"), QUrl("qute://abc/")),
            (QUrl("qute://abc?q=42"), QUrl("qute://abc/?q=42")),
            # path -> host
            (QUrl("qute:abc"), QUrl("qute://abc/")),
            (QUrl("qute:abc?q=42"), QUrl("qute://abc/?q=42")),
        ],
        ids=lambda url: url.toString(),
    )
    def test_redirects(self, url: QUrl, expected: QUrl) -> None:
        with pytest.raises(qutescheme.Redirect) as exc:
            qutescheme.data_for_url(url)
        assert exc.value.url == expected

    def test_invalid_redirect(self) -> None:
        url = QUrl("qute:-")
        with pytest.raises(
            qutescheme.UrlInvalidError, match=r"Invalid host \(from path\): '-'"
        ):
            qutescheme.data_for_url(url)


class TestJavascriptHandler:

    """Test the qute://javascript endpoint."""

    # Tuples of fake JS files and their content.
    js_files = [
        ('foo.js', "var a = 'foo';"),
        ('bar.js', "var a = 'bar';"),
    ]

    @pytest.fixture(autouse=True)
    def patch_read_file(self, monkeypatch):
        """Patch resources.read_file to return few fake JS files."""
        def _read_file(path):
            """Faked resources.read_file."""
            for filename, content in self.js_files:
                if path == os.path.join('javascript', filename):
                    return content
            raise OSError("File not found {}!".format(path))

        monkeypatch.setattr(resources, 'read_file', _read_file)

    @pytest.mark.parametrize("filename, content", js_files)
    def test_qutejavascript(self, filename, content):
        url = QUrl("qute://javascript/{}".format(filename))
        _mimetype, data = qutescheme.qute_javascript(url)

        assert data == content

    def test_qutejavascript_404(self):
        url = QUrl("qute://javascript/404.js")

        with pytest.raises(qutescheme.SchemeOSError):
            qutescheme.data_for_url(url)

    def test_qutejavascript_empty_query(self):
        url = QUrl("qute://javascript")

        with pytest.raises(qutescheme.UrlInvalidError):
            qutescheme.qute_javascript(url)


class TestProcessHandler:

    """Test the qute://process endpoint."""

    def test_invalid_pid(self):
        with pytest.raises(qutescheme.UrlInvalidError, match='Invalid PID blah'):
            qutescheme.qute_process(QUrl('qute://process/blah'))

    def test_missing_process(self, monkeypatch):
        monkeypatch.setattr(guiprocess, 'all_processes', {})
        with pytest.raises(qutescheme.NotFoundError, match='No process 1234'):
            qutescheme.qute_process(QUrl('qute://process/1234'))

    def test_existing_process(self, qtbot, py_proc):
        proc = guiprocess.GUIProcess('testprocess')

        with qtbot.wait_signal(proc.finished, timeout=5000):
            proc.start(*py_proc("print('AT&T')"))

        _mimetype, data = qutescheme.qute_process(QUrl(f'qute://process/{proc.pid}'))
        print(data)

        assert f'<title>Process {proc.pid}</title>' in data
        assert '-c &#39;print(' in data
        assert 'Testprocess exited successfully.' in data
        assert f'<pre>AT&amp;T{os.linesep}</pre>' in data
        assert 'No output.' in data  # stderr


class TestHistoryHandler:

    """Test the qute://history endpoint."""

    @pytest.fixture(scope="module")
    def now(self):
        return int(time.time())

    @pytest.fixture
    def entries(self, now):
        """Create fake history entries."""
        # create 12 history items spaced 6 hours apart, starting from now
        entry_count = 12
        interval = 6 * 60 * 60

        items = []
        for i in range(entry_count):
            entry_atime = now - i * interval
            entry = {"atime": str(entry_atime),
                     "url": QUrl("http://www.x.com/" + str(i)),
                     "title": "Page " + str(i)}
            items.insert(0, entry)

        return items

    @pytest.fixture(autouse=True)
    def fake_history(self, web_history, fake_args, entries):
        """Create fake history."""
        for item in entries:
            web_history.add_url(**item)

    @pytest.mark.parametrize("start_time_offset, expected_item_count", [
        (0, 4),
        (24*60*60, 4),
        (48*60*60, 4),
        (72*60*60, 0)
    ])
    def test_qutehistory_data(self, start_time_offset, expected_item_count,
                              now):
        """Ensure qute://history/data returns correct items."""
        start_time = now - start_time_offset
        url = QUrl("qute://history/data?start_time=" + str(start_time))
        _mimetype, data = qutescheme.qute_history(url)
        items = json.loads(data)

        assert len(items) == expected_item_count

        # test times
        end_time = start_time - 24*60*60
        for item in items:
            assert item['time'] <= start_time
            assert item['time'] > end_time

    def test_exclude(self, web_history, now, config_stub):
        """Make sure the completion.web_history.exclude setting is not used."""
        config_stub.val.completion.web_history.exclude = ['www.x.com']

        url = QUrl("qute://history/data?start_time={}".format(now))
        _mimetype, data = qutescheme.qute_history(url)
        items = json.loads(data)
        assert items

    def test_qute_history_benchmark(self, web_history, benchmark, now):
        r = range(20000)
        entries = {
            'atime': [int(now - t) for t in r],
            'url': ['www.x.com/{}'.format(t) for t in r],
            'title': ['x at {}'.format(t) for t in r],
            'redirect': [False for _ in r],
        }

        web_history.insert_batch(entries)
        url = QUrl("qute://history/data?start_time={}".format(now))
        _mimetype, data = benchmark(qutescheme.qute_history, url)
        assert len(json.loads(data)) > 1


class TestHelpHandler:

    """Tests for qute://help."""

    @pytest.fixture
    def data_patcher(self, monkeypatch):
        def _patch(path, data):
            def _read_file(name):
                assert path == name
                return data.decode('utf-8')

            def _read_file_binary(name):
                assert path == name
                return data

            monkeypatch.setattr(qutescheme.resources, 'read_file', _read_file)
            monkeypatch.setattr(qutescheme.resources,
                                'read_file_binary', _read_file_binary)
        return _patch

    def test_quickstart_after_move(self, config_stub, key_config_stub):
        config_stub.val.bindings.commands = {'normal': {'<Ctrl+l>': None, ',xx': 'malgarin --edit'}}
        html = qutescheme.documents.reference('quickstart.html')
        assert '<kbd>,xx</kbd>' in html
        assert '&lt;Ctrl+l&gt;' not in html

    def test_unknown_file_type(self, data_patcher):
        data_patcher('html/doc/foo.bin', b'\xff')
        mimetype, data = qutescheme.qute_help(QUrl('qute://help/foo.bin'))
        assert mimetype == 'application/octet-stream'
        assert data == b'\xff'


class TestPDFJSHandler:

    """Test the qute://pdfjs endpoint."""

    @pytest.fixture(autouse=True)
    def fake_pdfjs(self, monkeypatch):
        def get_pdfjs_res(path):
            if path == '/existing/file.html':
                return b'foobar'
            raise pdfjs.PDFJSNotFound(path)

        monkeypatch.setattr(pdfjs, 'get_pdfjs_res', get_pdfjs_res)

    @pytest.fixture
    def download_tmpdir(self):
        tdir = downloads.temp_download_manager.get_tmpdir()
        yield py.path.local(tdir.name)
        downloads.temp_download_manager.cleanup()

    def test_existing_resource(self):
        """Test with a resource that exists."""
        _mimetype, data = qutescheme.data_for_url(
            QUrl('qute://pdfjs/existing/file.html'))
        assert data == b'foobar'

    def test_nonexisting_resource(self, caplog):
        """Test with a resource that does not exist."""
        with caplog.at_level(logging.WARNING, 'misc'):
            with pytest.raises(qutescheme.NotFoundError):
                qutescheme.data_for_url(QUrl('qute://pdfjs/no/file.html'))

        expected = 'pdfjs resource requested but not found: /no/file.html'
        assert caplog.messages == [expected]

    def test_viewer_page(self, data_tmpdir, download_tmpdir):
        """Load the /web/viewer.html page."""
        filename = 'foobar.pdf'
        path = download_tmpdir / filename

        # Make sure that the file exists otherwise the handler will attempt to
        # redirect to source (it's not necessary to make sure that it's valid
        # PDF content)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('<pdf content>')

        _mimetype, data = qutescheme.data_for_url(
            QUrl('qute://pdfjs/web/viewer.html?filename=' + filename))
        assert b'PDF.js' in data

    def test_viewer_no_filename(self):
        with pytest.raises(qutescheme.UrlInvalidError,
                           match='Missing filename'):
            qutescheme.data_for_url(QUrl('qute://pdfjs/web/viewer.html'))

    def test_viewer_inexistent_file(self):
        with pytest.raises(qutescheme.Redirect):
            qutescheme.data_for_url(QUrl('qute://pdfjs/web/viewer.html?'
                                         'filename=foobar&source=example.org'))

    def test_viewer_inexistent_file_no_source(self):
        with pytest.raises(qutescheme.UrlInvalidError,
                           match='Missing source'):
            qutescheme.data_for_url(
                QUrl('qute://pdfjs/web/viewer.html?filename=foobar'))

    def test_file(self, download_tmpdir):
        """Load a file via qute://pdfjs/file."""
        (download_tmpdir / 'testfile').write_binary(b'foo')
        _mimetype, data = qutescheme.data_for_url(
            QUrl('qute://pdfjs/file?filename=testfile'))
        assert data == b'foo'

    def test_file_no_filename(self):
        with pytest.raises(qutescheme.UrlInvalidError):
            qutescheme.data_for_url(QUrl('qute://pdfjs/file'))

    @pytest.mark.parametrize('route', ['file', 'web/viewer.html'])
    @pytest.mark.parametrize('name', [
        '../outside', '..%2Foutside', '..%5Coutside', '%00', '.', '..', 'a&filename=b',
    ])
    def test_unsafe_filename(self, route, name):
        url = QUrl(f'qute://pdfjs/{route}?filename={name}')
        with pytest.raises(qutescheme.RequestDeniedError):
            qutescheme.data_for_url(url)

    @pytest.mark.parametrize('route', ['file', 'web/viewer.html'])
    def test_symlink(self, download_tmpdir, route):
        target = download_tmpdir / 'document.pdf'
        target.write_binary(b'%PDF-1.7')
        (download_tmpdir / 'link.pdf').mksymlinkto(target)
        with pytest.raises(qutescheme.SchemeOSError):
            qutescheme.data_for_url(QUrl(f'qute://pdfjs/{route}?filename=link.pdf'))

    def test_encoded_name(self, data_tmpdir, download_tmpdir):
        filename = 'A&B #1 = 100%20.pdf'
        (download_tmpdir / filename).write_binary(b'%PDF-1.7')
        url = pdfjs.get_main_url(filename, QUrl('https://example.org/source'))
        # A misdecoded name would redirect to source, downloading it again.
        assert b'PDF.js' in qutescheme.data_for_url(url)[1]
        url.setPath('/file')
        assert qutescheme.data_for_url(url)[1] == b'%PDF-1.7'


@pytest.mark.parametrize('url, title', [
    ('qute://bindings/#insert', b'Keyboard shortcuts'),
    ('qute://log/', b'Browser messages'),
    ('qute://log/?plain&level=debug&logfilter=message', b'Browser messages'),
    ('qute://configdiff/', b'Configuration changes'),
    ('qute://configdiff/?include_hidden=true', b'Configuration changes'),
])
def test_inert_diagnostic_document(url, title, config_stub):
    """Even plain and hidden modes must never expose profile data to WebEngine."""
    config_stub.set_obj('content.headers.custom', {'X-Secret': 'private-header'})
    mime, data = qutescheme.data_for_url(QUrl(url))
    assert mime == 'text/html' and b'<title>' + title + b'</title>' in data
    assert b"default-src 'none'" in data
    assert b'private-header' not in data and b'content.headers.custom' not in data


@pytest.mark.parametrize('url', ['qute://log/dump', 'qute://configdiff/raw', 'qute://log:80/'])
def test_no_legacy_diagnostic_fallback(url):
    with pytest.raises(qutescheme.NotFoundError):
        qutescheme.data_for_url(QUrl(url))
