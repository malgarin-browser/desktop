# SPDX-License-Identifier: GPL-3.0-or-later

"""Site-level cookie choices backed by qutebrowser's own WebEngine filter."""
from collections.abc import Callable
from functools import cache, partial

from qutebrowser.config import config
from qutebrowser.qt.core import QUrl
from qutebrowser.utils import usertypes


GROUP = 'Cookies & site data'
ACCEPT = 'content.cookies.accept'
STORE = 'content.cookies.store'
LOCAL = 'content.local_storage'
RULES = 'malgarin.cookie_exceptions'
MANAGE = 'malgarin.stored_cookies'
POLICIES = {'all': 'Allow all', 'no-3rdparty': 'Block third-party', 'never': 'Block all'}


@cache
def load_psl() -> Callable[[bytes], bytes | None]:
    """Return a registrable-domain lookup. Bare suffixes have no registrable domain."""
    import ctypes

    # Built-in ICANN and PRIVATE rules only: psl_latest() can consult disk.
    error = 'libpsl.so.5 with a built-in Public Suffix List is unavailable'
    try:
        lib = ctypes.CDLL('libpsl.so.5')
        lib.psl_builtin.argtypes = ()
        lib.psl_builtin.restype = ctypes.c_void_p
        registrable = lib.psl_registrable_domain
        registrable.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
        registrable.restype = ctypes.c_char_p
    except (OSError, AttributeError) as exc:
        raise ValueError(error) from exc
    context = lib.psl_builtin()
    if not context:
        raise ValueError(error)
    return partial(registrable, context)


def _exact(host):
    # site_host has already validated numeric hosts as IP literals.
    return host == 'localhost' or ':' in host or host.rsplit('.', 1)[-1].isdigit()


def site(text):
    """Qt supplies the first-party site, not the full address, to its cookie filter."""
    from .values import site_host
    return _site(site_host(text))


def _site(host):
    if _exact(host):
        return host
    try:
        registrable = load_psl()
    except ValueError as error:
        raise ValueError('The public suffix list is unavailable. Cannot verify this site.') from error
    domain = registrable(host.encode('ascii'))
    if not domain:
        raise ValueError('Enter a site, not a public suffix such as co.uk.')
    return domain.decode('ascii')


def encode(rules):
    return '\n'.join(f'{host} {policy}' for host, policy in rules.items())


def decode(text, *, validate=False):
    rules = {}
    for line in text.splitlines():
        host, _, policy = line.partition(' ')
        # Never silently broaden a saved exception if a registry boundary changes.
        if policy not in POLICIES or host in rules or site(host) != host:
            raise ValueError('Choose one cookie policy per site.')
        rules[host] = policy
    if rules and validate:
        _check_manual(rules)
    return rules


def _overlaps(patterns, authority):
    urls = (QUrl('http://' + authority), QUrl('https://' + authority))
    return any(p.matches(urls[0]) or p.matches(urls[1]) or
               (p.host and p.host.endswith('.' + authority)) for p in patterns)


def _check_manual(rules):
    values = next(v for v in config.instance if v.opt.name == ACCEPT)
    manual = [s.pattern for s in values if s.pattern is not None and not s.hide_userconfig]
    if not manual:
        return
    for host in rules:
        # The native pattern index uses Qt's decoded spelling for some IDNs.
        authority = f'[{host}]' if ':' in host else QUrl('https://' + host).host()
        if _overlaps(manual, authority):
            raise ValueError(f'{host} already has a cookie rule set by a command or your profile.')


def policy(url):
    """Resolve on the WebEngine I/O thread. Never retain visited hosts."""
    rules = config.cache[RULES]
    if (rules and url is not None and url.scheme() in ('http', 'https') and
            (not config.instance.is_managed(ACCEPT) or config.instance.is_managed(RULES))):
        host = url.host(QUrl.ComponentFormattingOption.FullyEncoded).removesuffix('.')
        try:
            exception = rules.get(_site(host))
        except ValueError:
            # A suffix alone (or a missing PSL) must never widen a saved grant.
            exception = None
        if exception:
            manual = config.instance.get_obj(ACCEPT, url=url, fallback=False)
            return exception if manual is usertypes.UNSET else manual
    return config.instance.get(ACCEPT, url=url)
