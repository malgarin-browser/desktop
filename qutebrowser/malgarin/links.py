# SPDX-License-Identifier: GPL-3.0-or-later

"""Format clipboard URLs without changing the page, its history or signed links."""

from functools import partial
from urllib.parse import unquote

from qutebrowser.config import config
from qutebrowser.qt.core import QUrl
from qutebrowser.utils import usertypes, utils


_WEB = ('http', 'https')
_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded
_TRACKERS = {
    'fbclid', 'gclid', 'dclid', 'gbraid', 'wbraid', 'msclkid', 'ttclid', 'twclid', 'yclid',
    'srsltid', 'li_fat_id', 'rdt_cid', 'igshid', 'igsh', 'mc_cid', 'mc_eid', 'mkt_tok', '_ga', '_gl',
}
# Even removing an unrelated parameter can invalidate a signature or login.
_PROTECTED = {
    'sig', 'hmac', 'key_pair_id', 'policy', 'awsaccesskeyid', 'googleaccessid', 'expires',
    'auth', 'authorization', 'authkey', 'auth_key', 'api_key', 'apikey', 'jwt', 'password',
    'code', 'state', 'nonce', 'client_id', 'redirect_uri', 'response_type', 'code_challenge',
    'samlrequest', 'samlresponse', 'session', 'session_id', 'sessionid',
}


def _protected(key):
    name = key.replace('-', '_')
    return (name in _PROTECTED or name.startswith(('x_amz_', 'x_goog_', 'oauth_')) or
            name.endswith(('token', 'signature', '_sig', '_hmac')))


def _filtered_query(url):
    """Return the encoded replacement query, or None if nothing should change."""
    if not url.hasQuery() or url.scheme() not in _WEB or not url.host() or url.userInfo():
        return None
    if not config.cache['malgarin.clean_links']:
        return None
    # qute's fallback list includes `ref`, which can be a functional reference.
    # A user-supplied list (even [] or a copy of qute's defaults) is authoritative.
    ignored = config.instance.get_obj('url.yank_ignored_parameters', fallback=False)
    if ignored is not usertypes.UNSET and not ignored:
        return None
    return _clean_query(url, url.query(_ENCODED), ignored)


def _clean_query(url, query, ignored):
    separator = ';' if '&' not in query and ';' in query else '&'
    # Decode only names for matching. Keep the order, encoding, repeated fields,
    # empty values, bare flags and literal plus signs of all remaining fields.
    fields = query.split(separator)
    kept = []
    for field in fields:
        key = unquote(field.partition('=')[0])
        lower = key.lower()
        if _protected(lower):
            return None
        if ignored is usertypes.UNSET:
            remove = lower.startswith('utm_') or lower in _TRACKERS
        else:
            remove = key in ignored
        if not remove:
            kept.append(field)
    if len(kept) == len(fields):
        return None
    # OAuth responses can carry credentials in the fragment instead of the query.
    fragment = url.fragment(_ENCODED)
    if '=' in fragment and any(_protected(unquote(field.partition('=')[0]).lower())
                               for field in fragment.split('&')):
        return None
    return separator.join(kept)


def has_original(url):
    return _filtered_query(url) is not None


def text(url: QUrl, *, pretty: bool = False, original: bool = False) -> str:
    """Keep web credentials out even when copying the original query."""
    flags = QUrl.UrlFormattingOption.RemovePassword
    if url.scheme() in _WEB:
        flags = QUrl.UrlFormattingOption.RemoveUserInfo
        if not original:
            query = _filtered_query(url)
            if query:
                url = QUrl(url)
                url.setQuery(query, QUrl.ParsingMode.StrictMode)
            elif query == '':
                flags |= QUrl.UrlFormattingOption.RemoveQuery
    elif url.scheme() == 'mailto':
        flags |= QUrl.UrlFormattingOption.RemoveScheme
    flags |= QUrl.ComponentFormattingOption.DecodeReserved if pretty else _ENCODED
    return url.toString(flags)


def address_actions(url, callback):
    yield 'Copy address', 'copy', callback
    if has_original(url):
        yield 'Copy original link', 'link-simple', partial(callback, original=True)


def copy(url, *, original=False):
    utils.set_clipboard(text(url, original=original))
