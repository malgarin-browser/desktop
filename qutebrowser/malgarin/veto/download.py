# SPDX-License-Identifier: GPL-3.0-or-later

"""Fetch a prepared Veto subscription batch without a page or browser profile."""

from codecs import BOM_UTF8
from collections.abc import Callable
from email.utils import format_datetime, parsedate_to_datetime
import re
from time import monotonic

from veto.subscriptions import delta
from veto.subscriptions.refresh import Request, Transfer, Validator, url_key
from veto.subscriptions.sources import check_url_text, validate_url

from qutebrowser.qt.core import (
    QCoreApplication, QObject, Qt, QThreadPool, QTimer, QUrl, pyqtSignal, pyqtSlot,
)
from qutebrowser.qt.network import QNetworkAccessManager, QNetworkReply, QNetworkRequest, QSslSocket


_MAX_BODY = 8 * 1024 * 1024
_MAX_TOTAL = 24 * 1024 * 1024
_TIMEOUT_MS = 30_000
_MAX_REDIRECTS = 3
_CHUNK = 64 * 1024
_REDIRECTS = {301, 302, 303, 307, 308}
_SCHEME = re.compile(r'[a-z][a-z0-9+.-]*:', re.I | re.ASCII)
_STRICT = QUrl.ParsingMode.StrictMode
_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded


def _url(text: str) -> QUrl:
    validate_url(text)
    url = QUrl(text, _STRICT)
    if not url.isValid():
        raise ValueError('invalid list URL')
    return url


def _origin(url: QUrl) -> tuple[str, str, int]:
    return url.scheme(), url.host(), url.port(443 if url.scheme() == 'https' else 80)


def _redirect(base: QUrl, location: str) -> QUrl:
    # Check raw Locations before Qt gets a chance to normalize ambiguous bytes.
    check_url_text(location)
    if location.startswith('//'):
        target = _url(base.scheme() + ':' + location)
    elif _SCHEME.match(location):
        target = _url(location)
    else:
        relative = QUrl(location, _STRICT)
        if not relative.isValid():
            raise ValueError('invalid redirect')
        target = _url(base.resolved(relative).toString(_ENCODED))
    if _origin(base) != _origin(target):
        raise ValueError('cross-origin redirect refused')
    return target


def _validator(endpoint: str, etag: str, modified: str) -> Validator:
    # Only replay one ASCII entity tag (not '*' or a list) and a canonical IMF-fixdate.
    if len(etag) > 256 or not re.fullmatch(r'(?:W/)?"[!#-~]*"', etag):
        etag = ''
    if re.fullmatch(r'[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} '
                    r'[0-9]{2}:[0-9]{2}:[0-9]{2} GMT', modified):
        try:
            date = parsedate_to_datetime(modified)
            if format_datetime(date, usegmt=True) == modified:
                return Validator(endpoint, etag, modified)
        except ValueError:
            pass
    return Validator(endpoint, etag)


class Download(QObject):

    """Deliver ordered transfers or one error, always after construction returns."""

    _ready = pyqtSignal(object)

    def __init__(self, requests: tuple[Request, ...],
                 done: Callable[[tuple[Transfer, ...] | None, str | None], None], *,
                 allowed: Callable[[], bool] | None = None) -> None:
        super().__init__(QCoreApplication.instance())
        self._requests = requests
        self._done = done
        self._allowed = allowed
        self._ready.connect(self._patched, Qt.ConnectionType.QueuedConnection)
        self._applying = False
        self._patches: dict[str, bytes] = {}
        self._payload: list[Transfer] = []
        self._total = 0
        self._remaining = _MAX_TOTAL  # Result texts, independent of bytes transferred.
        self._reply: QNetworkReply | None = None
        self._patch_url: str | None = None
        self._label = ''
        # Use qutebrowser's application proxy factory, but no shared cookies, auth or cache.
        self._manager = QNetworkAccessManager(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._timeout)
        self._deadline = monotonic() + _TIMEOUT_MS / 1000
        self._timer.start(_TIMEOUT_MS)
        QTimer.singleShot(0, self._start)

    @pyqtSlot()
    def _start(self) -> None:
        if self._done is None:
            return
        # The repository validated the manifest. Make sure Qt can represent every
        # configured URL before contacting even the first publisher.
        try:
            urls = tuple(_url(request.url) for request in self._requests)
        except ValueError as exc:
            self._finish(None, str(exc))
            return
        self._entries = zip(self._requests, urls, strict=True)
        self._next()

    def _next(self) -> None:
        if monotonic() >= self._deadline:
            self._timeout()
            return
        entry = next(self._entries, None)
        if entry is None:
            self._finish(tuple(self._payload), None)
            return
        self._request, self._base = entry
        self._label = self._request.label
        if self._request.skip:
            if self._request.previous is None:
                self._fail('missing previous list')
            else:
                self._accept(self._request.previous, self._request.validator, 'skipped')
            return
        patch = self._request.patch
        if (patch is None or self._request.previous is None or
                patch.path.startswith('//') or _SCHEME.match(patch.path)):
            self._full()
            return
        try:
            url = _redirect(self._base, patch.path)
        except ValueError:
            self._full()
            return
        self._patch_url = url.toString(_ENCODED)
        if patch.resource and self._patch_url in self._patches:
            self._apply(self._patches[self._patch_url])
        else:
            self._redirects = 0
            self._get(url)

    def _full(self) -> None:
        self._patch_url = None
        self._redirects = 0
        self._get(self._base)

    def _get(self, url: QUrl) -> None:
        if monotonic() >= self._deadline:
            self._timeout()
            return
        if self._allowed is not None and not self._allowed():
            self.cancel()
            return
        req = QNetworkRequest(url)
        attr = QNetworkRequest.Attribute
        req.setAttribute(attr.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.ManualRedirectPolicy.value)
        for control in (attr.CookieLoadControlAttribute, attr.CookieSaveControlAttribute,
                        attr.AuthenticationReuseAttribute):
            req.setAttribute(control, QNetworkRequest.LoadControl.Manual.value)
        req.setRawHeader(b'Accept-Encoding', b'identity')  # Disable Qt's automatic inflate.
        if url.scheme() == 'https':
            ssl = req.sslConfiguration()
            ssl.setPeerVerifyMode(QSslSocket.PeerVerifyMode.VerifyPeer)
            req.setSslConfiguration(ssl)

        # Re-evaluate every hop. Neither a patch nor its recovery GET may borrow
        # validators from the previous full representation.
        self._endpoint = url_key(url.toString(_ENCODED))
        self._sent = Validator()
        prior = self._request.validator
        if (self._request.patch is None and self._request.previous is not None and
                prior.endpoint == self._endpoint):
            self._sent = _validator(prior.endpoint, prior.etag, prior.modified)
            if self._sent.etag:
                req.setRawHeader(b'If-None-Match', self._sent.etag.encode('ascii'))
            if self._sent.modified:
                req.setRawHeader(b'If-Modified-Since', self._sent.modified.encode('ascii'))
        self._body = bytearray()
        self._received = 0
        self._length: int | None = None
        self._status: int | None = None
        self._target: QUrl | None = None
        self._rejected = False
        reply = self._reply = self._manager.get(req)
        reply.setReadBufferSize(_CHUNK)
        reply.metaDataChanged.connect(self._headers)
        reply.readyRead.connect(self._read)
        reply.finished.connect(self._finished)

    def _check_not_modified(self, reply: QNetworkReply) -> None:
        if not (self._sent.etag or self._sent.modified):
            self._reject('unsolicited HTTP status 304')
        elif self._sent.etag and reply.hasRawHeader(b'ETag'):
            tag = bytes(reply.rawHeader(b'ETag')).decode('latin-1')
            if tag.removeprefix('W/') != self._sent.etag.removeprefix('W/'):
                self._fail('mismatched HTTP validator')
        elif (not self._sent.etag and reply.hasRawHeader(b'Last-Modified') and
              bytes(reply.rawHeader(b'Last-Modified')) != self._sent.modified.encode('ascii')):
            self._fail('mismatched HTTP validator')

    @pyqtSlot()
    def _headers(self) -> None:
        reply = self._reply
        if reply is None or self.sender() is not reply:
            return
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status is None:
            return
        self._status = status
        if reply.hasRawHeader(b'Content-Range'):
            self._reject('partial response refused')
            return
        if bytes(reply.rawHeader(b'Content-Encoding')).strip().lower() not in (b'', b'identity'):
            self._reject('encoded response refused')
            return
        if bytes(reply.rawHeader(b'Transfer-Encoding')).strip().lower() not in (b'', b'chunked'):
            self._reject('unsupported transfer encoding')
            return
        if reply.hasRawHeader(b'Content-Length'):
            raw = bytes(reply.rawHeader(b'Content-Length'))
            if len(raw) > 20 or not raw.isdigit() or reply.hasRawHeader(b'Transfer-Encoding'):
                self._reject('invalid response length')
                return
            # A 304 describes the size of a *200* representation; it has no body.
            if status != 304:
                self._length = int(raw)
                if self._length > min(_MAX_BODY, _MAX_TOTAL - self._total + self._received):
                    self._fail('download size limit exceeded')
                    return
        self._handle_status(reply, status)

    def _handle_status(self, reply: QNetworkReply, status: int) -> None:
        if status == 304:
            self._check_not_modified(reply)
        elif status in _REDIRECTS:
            if self._redirects == _MAX_REDIRECTS:
                self._reject('too many redirects')
                return
            try:
                location = bytes(reply.rawHeader(b'Location')).decode('ascii')
                self._target = _redirect(reply.url(), location)
            except ValueError:
                self._reject('invalid or cross-origin redirect')
        elif status != 200:
            self._reject(f'HTTP status {status}')

    def _reject(self, reason: str) -> None:
        if self._patch_url is None:
            self._fail(reason)
        else:
            # Drain rejected patch bodies against the same wire budget before fallback.
            self._rejected = True

    @pyqtSlot()
    def _read(self) -> None:
        reply = self._reply
        if reply is None or self.sender() is not reply:
            return
        while available := reply.bytesAvailable():
            if self._status == 304:
                self._fail('unexpected response body')
                return
            if available > min(_MAX_BODY - self._received, _MAX_TOTAL - self._total):
                self._fail('download size limit exceeded')
                return
            chunk = reply.read(min(_CHUNK, available))
            if not chunk:
                self._fail('incomplete response')
                return
            self._received += len(chunk)
            self._total += len(chunk)
            if not self._rejected and self._status not in _REDIRECTS:
                self._body.extend(chunk)

    @pyqtSlot()
    def _finished(self) -> None:
        reply = self._reply
        if reply is None or self.sender() is not reply:
            return
        if self._status is None:
            self._headers()
        self._read()
        if self._reply is None:
            return
        self._reply = None
        reply.deleteLater()
        failed = reply.error() != QNetworkReply.NetworkError.NoError or self._status is None
        incomplete = self._length is not None and self._length != self._received
        if failed or incomplete or self._rejected:
            if self._patch_url is not None:
                self._full()
            else:
                self._fail('network or TLS error' if failed else 'incomplete response')
        elif self._target is not None:
            self._redirects += 1
            self._get(self._target)
        elif self._patch_url is not None:
            diff = bytes(self._body)
            self._body.clear()
            if self._request.patch.resource:
                self._patches[self._patch_url] = diff
            self._apply(diff)
        elif self._status == 304:
            self._accept(self._request.previous, self._sent, 'unchanged')
        else:
            try:
                text = self._body.decode('utf-8-sig')
            except UnicodeDecodeError:
                self._fail('invalid UTF-8')
                return
            validator = _validator(self._endpoint, bytes(reply.rawHeader(b'ETag')).decode('latin-1'),
                                   bytes(reply.rawHeader(b'Last-Modified')).decode('latin-1'))
            size = self._received - (len(BOM_UTF8) if self._body.startswith(BOM_UTF8) else 0)
            self._accept(text, validator, 'full', size)

    def _apply(self, diff: bytes) -> None:
        request = self._request
        limit = min(_MAX_BODY, self._remaining)

        def work() -> None:
            try:
                text = delta.apply(request.previous, request.patch, diff, limit=limit)
            except ValueError:
                text = None
            self._ready.emit(text)

        self._applying = True
        QThreadPool.globalInstance().start(work)

    @pyqtSlot(object)
    def _patched(self, text: str | None) -> None:
        self._applying = False
        if self._done is None:  # Timed out or cancelled while the worker was running.
            self.deleteLater()
        elif text is None:
            self._full()
        else:
            self._accept(text, Validator(url_key(self._base.toString(_ENCODED))), 'patch')

    def _accept(self, text: str, validator: Validator, method: str, size: int | None = None) -> None:
        if size is None:
            size = len(text) if text.isascii() else len(text.encode('utf-8'))
        if size > min(_MAX_BODY, self._remaining):
            self._fail('download size limit exceeded')
            return
        self._remaining -= size
        self._payload.append(Transfer(text, validator, method))
        self._next()

    def cancel(self) -> None:
        self._finish(None, 'cancelled')

    def _timeout(self) -> None:
        self._fail('download timed out')

    def _fail(self, reason: str) -> None:
        self._finish(None, f'{self._label}: {reason}' if self._label else reason)

    def _finish(self, payload: tuple[Transfer, ...] | None, error: str | None) -> None:
        if self._done is None:
            return
        done, self._done = self._done, None
        self._timer.stop()
        reply, self._reply = self._reply, None
        if reply is not None:
            if not reply.isFinished():
                reply.abort()
            reply.deleteLater()
        self._payload.clear()
        self._patches.clear()
        if not self._applying:
            self.deleteLater()
        done(payload, error)
