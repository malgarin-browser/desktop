# SPDX-License-Identifier: GPL-3.0-or-later

"""Display metadata for native completion items; never parse page titles as commands."""

from dataclasses import dataclass

from qutebrowser.completion.models.completionmodel import CompletionModel
from qutebrowser.qt.core import QUrl
from qutebrowser.qt.gui import QIcon


@dataclass(frozen=True)
class TabResult:
    title: str
    location: str
    icon: QIcon | None = None
    sleeping: bool = False
    badges: tuple[str, ...] = ()
    glyph: str = ''
    branch: str | None = None


def tab_address(url):
    if url.scheme() in ('data', 'javascript'):
        return url.scheme() + ':…'
    return url.toDisplayString(QUrl.UrlFormattingOption.RemoveUserInfo)


def tab_location(url):
    if url.isLocalFile():
        return f'Local file  ·  {url.fileName()}' if url.fileName() else 'Local file'
    if url.scheme() in ('about', 'qute'):
        return tab_address(url)
    return url.host() or 'No address'


class PickerModel(CompletionModel):
    """Keep row artwork separate from the native matcher and its column-zero tokens."""

    def __init__(self, *, column_widths=(100,), results=None, labels=None,
                 accept_double_click=False, resolve=None):
        super().__init__(column_widths=column_widths)
        self.results = results
        self.labels = labels
        self.accept_double_click = accept_double_click
        self.resolve = resolve
