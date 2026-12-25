# SPDX-License-Identifier: GPL-3.0-or-later

"""Classify top-level Chromium failures. Never infer an error from site content."""
from functools import partial

from qutebrowser.qt.core import Qt, QUrl
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.webenginecore import QWebEngineLoadingInfo

from qutebrowser.malgarin.downloads import pdf

from .addresses import HOME_TITLE
from .base import Page
from .shared.recovery import RecoveryView, certificate_code, certificate_reason
from .shared.widgets import Sheet


# Chromium net errors, not HTTP response codes. Leave unknown failures alone.
_ERRORS = {
    -106: ('offline', 'ERR_INTERNET_DISCONNECTED'),
    -105: ('dns', 'ERR_NAME_NOT_RESOLVED'),
    -137: ('dns', 'ERR_NAME_RESOLUTION_FAILED'),
    -7: ('timeout', 'ERR_TIMED_OUT'),
    -118: ('timeout', 'ERR_CONNECTION_TIMED_OUT'),
    -803: ('timeout', 'ERR_DNS_TIMED_OUT'),
    -100: ('unreachable', 'ERR_CONNECTION_CLOSED'),
    -101: ('unreachable', 'ERR_CONNECTION_RESET'),
    -102: ('unreachable', 'ERR_CONNECTION_REFUSED'),
    -104: ('unreachable', 'ERR_CONNECTION_FAILED'),
    -109: ('unreachable', 'ERR_ADDRESS_UNREACHABLE'),
}


def failure(info):
    if info.url().scheme() not in ('http', 'https'):
        return None
    number = info.errorCode()
    if info.errorDomain() == QWebEngineLoadingInfo.ErrorDomain.CertificateErrorDomain:
        return 'certificate', certificate_code(number, info.errorString()), number, info.errorString()
    if number in _ERRORS:
        return _ERRORS[number]
    return None


def _host(url):
    # The displayed origin is separate from any path, userinfo and query.
    host = url.host(QUrl.ComponentFormattingOption.FullyEncoded)
    if ':' in host:
        host = '[' + host + ']'
    if url.port() != -1:
        host += ':' + str(url.port())
    return host


class RecoveryPage(Page):
    def __init__(self, tab, window, state, detach):
        self.kind = state[0]
        self.detach = detach
        self.target = tab.url()
        super().__init__(tab, window)
        self.bookmarks_button.hide()
        self.history_button.hide()
        self.view = self._build(state)
        self.setAccessibleName(self.view.title)

    def _build(self, state):
        if self.kind == 'pdf':
            return RecoveryView(self, 'pdf', 'PDF viewer unavailable', (
                ('Malgarin couldn’t find PDF.js to display ', state[1], '.'),
                'Download the file to open it in another app.',
            ), [('Download PDF', 'download-simple', '', partial(pdf.download, self)),
                ('Set up viewer', 'book-open', '', self.show_original)])
        if self.kind == 'suspended':
            previous = self.tab._widget.history().backItem().url()
            host = _host(previous) if previous.scheme() in ('http', 'https') else ''
            line = ('This tab was paused on ', host, '.') if host else 'This tab was paused to save memory.'
            if self.tab.history.can_go_back():
                action = ('Restore tab', 'arrow-counter-clockwise', 'H', self._back)
                hint = 'Restore the tab to pick up where you left off.'
            else:
                action = (f'Open {HOME_TITLE}', 'arrow-left', '', self._back)
                hint = 'There’s no previous page to restore.'
            return RecoveryView(self, 'suspended', 'Tab suspended', (line, hint), [action])

        host = _host(self.tab.url())
        if self.kind == 'certificate':
            return RecoveryView(self, self.kind, 'Your connection isn’t private', (
                ('Malgarin couldn’t verify the identity of ', host, '.'),
                'Someone could intercept your passwords or messages.',
            ), [('Back to safety', 'arrow-left', 'Esc', self._back),
                ('Certificate details', 'caret-down', '', partial(self._certificate, host, state))], state[1])

        retry = ('Try again', 'arrow-clockwise', 'r', self._retry)
        if self.tab.history.can_go_back():
            back = ('Go back', 'arrow-left', 'H', self._back)
        else:
            back = (f'Open {HOME_TITLE}', 'arrow-left', '', self._back)
        if self.kind == 'dns':
            edit = partial(self.controller.navigate, 'all', edit=True)
            return RecoveryView(self, 'dns', 'Site not found', (
                ('Malgarin couldn’t find ', host, '.'), 'Check the spelling of the address or try again.',
            ), [('Edit address', 'pencil-simple', 'Ctrl L', edit), retry], state[1])
        if self.kind == 'timeout':
            return RecoveryView(self, self.kind, 'Connection timed out', (
                ('', host, ' took too long to respond.'), 'Wait a moment, then try again.',
            ), [retry, back], state[1])
        if self.kind == 'offline':
            return RecoveryView(self, self.kind, 'You’re offline', (
                ('Malgarin couldn’t reach ', host, '.'), 'Check your internet connection and try again.',
            ), [retry, back], state[1])
        return RecoveryView(self, 'dns', 'Site unreachable', (
            ('Malgarin couldn’t connect to ', host, '.'), 'Check the address or try again later.',
        ), [retry, back], state[1])

    def _retry(self):
        # A pending click must not reload a later navigation or a different tab.
        if (self.tab.focusProxy() is self and self.tab.url() == self.target and
                not self.tab._widget.page().isLoading()):
            self.tab.reload()

    def _certificate(self, host, state):
        _, code, number, native = state
        details = Sheet(self, 'Certificate details', None, None)
        details.body.addWidget(details.label(host, 'keys'))
        if reason := certificate_reason(number):
            details.body.addWidget(details.label(reason))
        if native and native.removeprefix('net::') != code.removeprefix('NET::'):
            details.body.addWidget(details.label(native))
        details.body.addWidget(details.label(code))
        details.present(details.cancel)

    def show_original(self):
        self.detach()
        self.tab.setFocus()

    def handle_key(self, event):
        # Let qutebrowser keep its native reload, address edit and history bindings.
        if (self.kind == 'certificate' and event.key() == Qt.Key.Key_Escape
                and not event.modifiers() and not event.isAutoRepeat()):
            self._back()
            return True
        return False

    def retheme(self):
        super().retheme()
        self.view.retheme()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.view.setGeometry(0, self.header_height, self.width(), max(1, self.height() - self.header_height))

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.fillRect(event.rect(), QColor(self.ink.bg))
