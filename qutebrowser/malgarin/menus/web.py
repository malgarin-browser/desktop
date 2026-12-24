# SPDX-License-Identifier: GPL-3.0-or-later

"""Compose page context menus while keeping Chromium's native actions alive."""

from functools import partial

from qutebrowser.api import cmdutils
from qutebrowser.browser import shared
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.malgarin import glance
from qutebrowser.malgarin.cove import links
from qutebrowser.malgarin.cove.popup import PopupMenu
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.qt.core import QUrl
from qutebrowser.qt.webenginecore import QWebEngineContextMenuRequest, QWebEnginePage
from qutebrowser.utils import message, objreg, usertypes, utils


_Web = QWebEnginePage.WebAction
_Media = QWebEngineContextMenuRequest.MediaType
_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded


def _address(url):
    # Keep the real ASCII host first. Never display credentials, tokens, a
    # script/data payload, or page-controlled bidi controls in browser chrome.
    if url.scheme() in ('https', 'http'):
        remove = QUrl.UrlFormattingOption
        flags = remove.RemoveScheme | remove.RemoveUserInfo | remove.RemoveQuery | remove.RemoveFragment
        address = bytes(url.toEncoded(flags)).decode('ascii').removeprefix('//')
        return address.removesuffix('/') if url.path() == '/' else address
    if url.isLocalFile():
        return url.fileName(_ENCODED) or 'Local file'
    return url.scheme() + ':' if url.scheme() else 'Page'


class _WebMenu(PopupMenu):
    native_icons = {
        _Web.Back.value: 'arrow-left', _Web.Forward.value: 'arrow-right',
        _Web.Reload.value: 'arrow-clockwise', _Web.SavePage.value: 'download-simple',
        _Web.ViewSource.value: 'code', _Web.InspectElement.value: 'code',
        _Web.Copy.value: 'copy', _Web.PasteAndMatchStyle.value: 'clipboard-text',
        _Web.Unselect.value: 'selection-all', _Web.SelectAll.value: 'selection-all',
        _Web.CopyMediaUrlToClipboard.value: 'link-simple', _Web.DownloadMediaToDisk.value: 'download-simple',
        _Web.ToggleMediaControls.value: 'video-camera', _Web.ToggleMediaLoop.value: 'arrow-clockwise',
        _Web.ToggleMediaPlayPause.value: 'video-camera', _Web.ToggleMediaMute.value: 'headphones',
    }


class WebContextMenu(_WebMenu):
    """Snapshot request values synchronously; Qt invalidates the request on return."""

    def __init__(self, view, tab, request):
        link, image = request.linkUrl(), request.mediaUrl()
        editing = request.isContentEditable()
        picture = request.mediaType() == _Media.MediaTypeImage
        if editing:
            heading = ('text-aa', 'Text field')
        elif link.isValid():
            heading = ('link-simple', _address(link))
        elif request.mediaType() in (_Media.MediaTypeAudio, _Media.MediaTypeVideo):
            heading = (('headphones', 'Audio') if request.mediaType() == _Media.MediaTypeAudio
                       else ('video-camera', 'Video'))
        elif picture:
            name = image.fileName(_ENCODED) if image.scheme() in ('file', 'https', 'http') else ''
            heading = ('image', name or 'Image')
        else:
            heading = ('globe-simple', _address(view.url()))
        super().__init__(view, heading, host=objreg.window_registry[tab.win_id],
                         wide=link.isValid() or picture, compact=editing or picture)
        self.tab = tab
        self.view = view
        # Keep Chromium's own QActions and their owner until after dispatch.
        native = view.createStandardContextMenu()
        native.setParent(self, native.windowFlags())
        self.targets = {
            _Web.CopyLinkToClipboard.value: (link, 'Copy original link'),
            _Web.CopyImageUrlToClipboard.value: (image, 'Copy original image link'),
            _Web.CopyMediaUrlToClipboard.value: (image, 'Copy original media link'),
        }
        browser = self.host.tabbed_browser
        browser.current_tab_changed.connect(self.close)
        view.page().shutting_down.connect(self.close)
        view.loadStarted.connect(self.close)
        # A detached preview or inactive pane is not qute's command target.
        if tab.data.is_preview or tab is not browser.widget.currentWidget():
            for action in native.actions():
                self._native_action(action)
            return
        self.remaining = native.actions()
        self.native = {a.data(): a for a in self.remaining if isinstance(a.data(), int)}
        if editing:
            self._edit()
        elif link.isValid():
            self._link(link, request.linkText())
        elif request.mediaType() == _Media.MediaTypeNone and not request.selectedText():
            self._page()
        if picture:
            self._image(image, linked=link.isValid())

        # Chromium also offers page navigation on links and images. Keep it
        # accessible in the heading without crowding out the target's actions.
        grouped = [_Web.PasteAndMatchStyle.value] if editing else []
        if link.isValid() or picture:
            grouped.extend((_Web.Back.value, _Web.Forward.value, _Web.Reload.value, _Web.SavePage.value))
        extra = [a for a in self.remaining if a.data() in grouped]
        if extra:
            title = ('text-aa', 'Text options') if editing else ('globe-simple', 'Page actions')
            more = _WebMenu(self, title, compact=True)
            more.addActions(extra)
            if _Web.PasteAndMatchStyle.value in self.native:
                self.shortcuts['Ctrl+Shift+V'] = self.native[_Web.PasteAndMatchStyle.value]
            self.header.setText(title[1])
            self.header.setMenu(more)
            self.header.setEnabled(True)
        self.addSeparator()
        for action in self.remaining:
            if action not in extra:
                self._native_action(action)
                if action.data() == _Web.Copy.value:
                    self.set_legend(action, 'Copy', 'copy', 'Ctrl+C')

    def _native_action(self, action):
        # Only substitute web address actions, including in detached previews.
        # Leave selected text, image data and non-web links to Chromium.
        target = self.targets.get(action.data())
        if target is None or target[0].scheme() not in ('http', 'https'):
            self.addAction(action)
            return action
        url, label = target
        copy = self.addAction(action.text())
        copy.setData(action.data())
        copy.setEnabled(action.isEnabled())
        copy.triggered.connect(lambda: links.copy(url))
        if links.has_original(url):
            self.add_item(label, 'link-simple', partial(links.copy, url, original=True)).setEnabled(action.isEnabled())
        return copy

    def _add(self, name, icon, keys='', *, web=None, callback=None, enabled=True):
        action = self.native.get(web.value) if web is not None else None
        if action is not None:
            self.remaining.remove(action)
            self.set_legend(self._native_action(action), name, icon, keys)
        elif callback is not None:
            self.add_item(name, icon, callback, keys).setEnabled(bool(enabled))

    def _page(self):
        run = CommandRunner(self.tab.win_id, parent=self).run_safely
        self._add('Back', 'arrow-left', 'H', web=_Web.Back)
        self._add('Forward', 'arrow-right', 'L', web=_Web.Forward)
        self._add('Reload', 'arrow-clockwise', 'r', web=_Web.Reload)
        self._add('Stop', 'x', web=_Web.Stop)
        self.addSeparator()
        url = self.tab.url()
        self._add('Copy page URL', 'copy', 'yy', callback=partial(links.copy, url))
        if links.has_original(url):
            self._add('Copy original link', 'link-simple', callback=partial(links.copy, url, original=True))
        self._add('Save quickmark', 'star', 'm', callback=partial(run, 'quickmark-save'))
        self._add('Add bookmark', 'bookmark-simple', 'M', callback=partial(run, 'bookmark-add'))
        self.addSeparator()
        self._add('Save page as…', 'download-simple', 'gd', web=_Web.SavePage, callback=partial(run, 'download'))
        self._add('Print…', 'printer', 'Ctrl+Alt+P', callback=partial(run, 'print'))
        self._add('View source', 'code', 'gf', web=_Web.ViewSource, callback=partial(run, 'view-source'))

    def _edit(self):
        self._add('Undo', 'arrow-u-up-left', 'Ctrl+Z', web=_Web.Undo)
        self._add('Redo', 'arrow-u-up-right', 'Ctrl+Y', web=_Web.Redo)
        self.addSeparator()
        self._add('Cut', 'scissors', 'Ctrl+X', web=_Web.Cut)
        self._add('Copy', 'copy', 'Ctrl+C', web=_Web.Copy)
        self._add('Paste', 'clipboard-text', 'Ctrl+V', web=_Web.Paste)
        self.addSeparator()
        self._add('Select all', 'selection-all', 'Ctrl+A', web=_Web.SelectAll)

    def _tab_link(self, url, label, icon, keys, *, background):
        # qute maps Chromium's Ctrl-click disposition according to tabs.background.
        web = (_Web.OpenLinkInNewBackgroundTab if background == config.val.tabs.background
               else _Web.OpenLinkInNewTab)
        if url.scheme() in ('http', 'https') and config.cache['malgarin.duplicate_tabs'] != 'allow':
            # Chromium creates an empty tab before providing its URL. Pass the
            # URL directly so tabopen can decide whether to reuse a live copy.
            action = self.native.get(web.value)
            if action is not None:
                self.remaining.remove(action)
            callback = partial(self.host.tabbed_browser.tabopen, url, background=background, opener=self.tab)
            self._add(label, icon, keys, callback=callback, enabled=action is None or action.isEnabled())
        else:
            self._add(label, icon, keys, web=web, callback=partial(self.view.triggerPageAction, web))

    def _link(self, url, text):
        preview = glance.can_preview(self.tab, url)
        controller = objreg.get('malgarin-glance', scope='window', window=self.tab.win_id)
        splits = self.host.findChild(SplitController)
        self._add('Open link', 'arrow-up-right', web=_Web.OpenLinkInThisWindow,
                  callback=partial(self.view.triggerPageAction, _Web.OpenLinkInThisWindow))
        self._tab_link(url, 'Open in new tab', 'plus-square', 'F', background=False)
        self._tab_link(url, 'Open in background tab', 'browsers', ';b', background=True)
        self._add('Open in new window', 'arrow-square-out', web=_Web.OpenLinkInNewWindow,
                  callback=partial(self.view.triggerPageAction, _Web.OpenLinkInNewWindow))
        self.addSeparator()
        self._add('Preview in Glance', 'eye', ',g', callback=partial(controller.open_link, self.tab, url),
                  enabled=preview)
        self._add('Open in split', 'columns', callback=partial(self._split, splits, url),
                  enabled=preview and not config.val.tabs.tabs_are_windows and splits.partner(self.tab) is None)
        self.addSeparator()
        self._add('Copy link address', 'link-simple', ';y', web=_Web.CopyLinkToClipboard)
        self._add('Copy link text', 'text-aa', callback=partial(utils.set_clipboard, text), enabled=text)
        self._add('Save link as…', 'download-simple', ';d', web=_Web.DownloadLinkToDisk)

    def _split(self, splits, url):
        partner = self.host.tabbed_browser.tabopen(url, background=True, force_new=True, opener=self.tab)
        try:
            splits.split(partner)
        except cmdutils.CommandError as exc:
            message.error(str(exc))

    def _image(self, url, *, linked):
        allowed = glance.can_preview(self.tab, url) or url.scheme() in ('data', 'blob')
        self.addSeparator()
        self._add('Open image in new tab', 'plus-square',
                  callback=partial(self.host.tabbed_browser.tabopen, url, background=False, opener=self.tab),
                  enabled=allowed)
        self._add('Open image in new window' if linked else 'Open in new window', 'arrow-square-out',
                  callback=partial(self._image_window, url), enabled=allowed)
        self.addSeparator()
        self._add('Copy image', 'copy', web=_Web.CopyImageToClipboard)
        self._add('Copy image address', 'link-simple', web=_Web.CopyImageUrlToClipboard)
        self._add('Save image as…', 'download-simple', web=_Web.DownloadImageToDisk)
        self.addSeparator()
        self._add('Inspect', 'code', web=_Web.InspectElement, callback=self._inspect)

    def _image_window(self, url):
        shared.get_tab(self.tab.win_id, usertypes.ClickTarget.window).load_url(url)

    def _inspect(self):
        if self.view.page().devToolsPage() is None:
            CommandRunner(self.tab.win_id).run_safely('devtools')
        self.view.triggerPageAction(_Web.InspectElement)
