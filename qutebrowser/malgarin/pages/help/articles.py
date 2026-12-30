# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin Help articles. [command] and [mode|command] show the reader's active shortcuts."""

from qutebrowser.malgarin.orbit.launcher import terminal_command

SOURCE = 'https://github.com/malgarin-browser/desktop'
ISSUES = SOURCE + '/issues'
NEW_ISSUE = ISSUES + '/new?template=01-bug.yml'


GETTING_STARTED = 'getting-started.html'
REFERENCE = 'advanced-reference.html'
TROUBLESHOOTING = 'troubleshooting.html'

GUIDES = {
    GETTING_STARTED: ('Getting started', 'compass', '''
        <h2><a name="open-a-page"></a>Open a page</h2>
        <p>Open Malgarin search [malgarin], type an address or a few words, then press Enter.
        To keep this page open, start in a new tab [malgarin-new-tab].</p>
        <h2><a name="work-with-tabs"></a>Work with tabs</h2>
        <p>Switch to the next tab [tab-next] or the previous one [tab-prev].
        Close the current tab [tab-close] or reopen the last one you closed [undo].</p>
        <h2><a name="run-a-command"></a>Run a command</h2>
        <p>Open the command bar [cmd-set-text :]. Type the part after the colon and press Enter.
        This example opens a website in a new tab:</p>
        <p style="font-size:54px;line-height:100%">\u2060</p>
        <p><a href="commands.html">Browse qutebrowser commands</a></p>
        <h2><a name="find-text"></a>Find text</h2>
        <p>On a website, open Find [cmd-set-text /], type a word and press Enter.
        In Malgarin Help, <strong>/</strong> searches guides, commands, settings and the offline manual instead.
        Try <em>restore a tab</em>, <code>:open</code> or <code>tabs.position</code>.</p>
        <h2><a name="shortcuts"></a>Use shortcuts</h2>
        <p>In Normal mode, keys control the browser. In Insert mode, they type into a website.
        Leave Insert mode [insert|mode-leave] to use browser shortcuts again.</p>
        <p>Open Malgarin Help [malgarin-help] or run <code>:malgarin-help</code> followed by your question.
        <a href="qute://bindings/">Keyboard shortcuts</a> [open -t qute://bindings/] shows the keys for each mode.
        In <a href="qute://settings/#keyboard">Settings → Keyboard</a> [open -t qute://settings/], open
        <strong>Keyboard shortcuts</strong>. Choose an action, record the new keys, then save.</p>
        <p>For help with a setting, click the question mark beside it or use the arrow keys
        and [malgarin-help] to open its guide in a new tab.</p>
        <p>If you prefer to stay in Normal mode when a site focuses a field, turn off
        <a href="qute://settings/#input-input.insert_mode.auto_load">Type on page load</a>. You can still click
        a field to type with <strong>Type on click</strong> on. <strong>Tab through links</strong>
        includes links as you move between fields and buttons.</p>
        <h2><a name="link-hints"></a>Use link hints</h2>
        <p>On a website, show link hints [hint], then type the label beside a link.
        In Settings → Keyboard, choose letters, numbers or words under
        <a href="qute://settings/#input-hints.mode">Hint style</a>. <strong>Hint keys</strong> changes
        the letters you can type. Choose <strong>Manual</strong> under
        <a href="qute://settings/#input-hints.auto_follow">Follow a link</a> to confirm with Enter
        rather than following the last matching link immediately.</p>
        <h2><a name="new-tabs"></a>New tab page</h2>
        <p>In Settings → General, choose Malgarin Home, a blank page or your own address.
        If you want to see that page before you type, turn off
        <a href="qute://settings/#input-malgarin.auto_search">Open Malgarin search on new tabs</a>.
        Press Esc to dismiss search just this once.</p>
        <p>On Home, choose <strong>Add favorite</strong> to add a shortcut. Right-click a favorite
        to edit or remove it. Favorites are separate from your bookmarks.</p>
        <p>To change what opens when you launch Malgarin, see <a href="tabs-and-spaces.html#startup">Startup pages</a>.</p>
        <h2><a name="appearance"></a>Theme and wallpaper</h2>
        <p>Type <code>about:preference</code> in Malgarin search to open Settings → Appearance.
        Choose <strong>System</strong> to follow your desktop or choose Light or Dark.
        You can also run <code>:malgarin-theme</code> [malgarin-theme].</p>
        <p>Hush Bay is the default. It and six other scenes switch between light and dark versions
        with your theme. Select <strong>View all</strong> to choose a background or add your own image.
        On Home, choose <strong>Customize → Background</strong>. Your choice appears on Malgarin Home
        and behind Settings and Help. About always shows Hush Bay.</p>
        <p>To change how sites look, see <a href="advanced-reference.html#page-display">Website display</a>.
        To change the browser itself, open <a href="qute://settings/#appearance">Settings → Appearance</a>.</p>
        <h2><a name="interface"></a>Browser controls</h2>
        <p>Change the interface font or size to make tabs, menus and results easier to read.
        Density changes their spacing. The accent color marks selections and active controls.
        Choose reduced animations to limit movement in Malgarin without changing websites.</p>
        <p>If only the page is too small, change <a href="advanced-reference.html#zoom">website zoom</a> instead.</p>'''),

    'tabs-and-spaces.html': ('Tabs & spaces', 'browsers', '''
        <h2><a name="find-a-tab"></a>Find an open tab</h2>
        <p>Open Malgarin search [malgarin] and type <code>@tabs</code> followed by part of the title or address.
        Select a result to switch to that tab instead of opening a copy.</p>
        <p>Run <code>:malgarin -s</code> (<code>--switch</code>) to search open tabs directly.
        Use a capital S in <code>:malgarin -S</code> (<code>--spaces</code>) to search Spaces and pinned tabs.</p>
        <p>To search this window by title, address or Space, open the tab switcher [malgarin-tab-search].
        Use ↑ and ↓ to choose a result and Enter to switch. Press Esc to cancel.</p>
        <p>To retrace the path that led to the current tab, open its Trail [cmd-set-text -s :trail].</p>
        <p>For an overview, choose <a href="qute://tabs/">Open tabs</a> from the Malgarin menu.
        Each window lists pins outside Spaces first, followed by your Spaces and unpinned tabs.
        Regular windows show only regular tabs. Private windows show only private tabs.</p>
        <p>Press <code>/</code> or <code>Ctrl + F</code> to search by title, address or Space.
        Press <code>↓</code> to focus the first match and <code>Enter</code> to switch to it.
        Use <code>←</code> to return to a heading and collapse it, or <code>→</code> to expand it.
        Press <code>Space</code> on a tab for actions like pinning or moving it to a Space.</p>
        <p>Choose <strong>Pinned</strong>, <strong>Sleeping</strong> or <strong>Playing audio</strong>
        to narrow the list. Counts follow your search and window choice. Muted tabs don’t count as playing.
        In a narrow window, open the filter menu beside <strong>Recently closed</strong>.
        Choose <strong>All</strong> (<strong>All tabs</strong> in the menu) to clear the filter but keep your search.</p>
        <p>Start a selection with <strong>Select</strong>, <code>Ctrl + click</code> or <code>Ctrl + Space</code>.
        Extend it with <code>Shift + click</code> or <code>Shift + Space</code>. Use
        <code>Ctrl + A</code> for all matches in expanded groups. Pin, unpin or close the
        selection, or choose tabs in one window to move them to a Space. Press <code>Esc</code> to cancel.</p>
        <p><strong>Duplicates</strong> groups tabs with the same web address, including the query and
        fragment. Review the tabs marked <strong>Keep</strong>, then choose <strong>Close extras</strong>.
        Only expanded groups are included. Pinned, active, split-view and audio tabs stay open.
        To choose which copies to close, use <strong>Select</strong>. <strong>Select extras</strong>,
        <code>Ctrl + A</code> and range selection skip tabs marked <strong>Keep</strong>.
        You can still select those tabs individually.</p>
        <h2><a name="pin-tabs"></a>Pin a tab</h2>
        <p>Pin the current tab [tab-pin] to keep it before your other tabs. Use the same shortcut to unpin it.
        The sidebar’s <strong>Clear</strong> action keeps your pins and the current tab.
        In split view, it closes the other pane unless that tab is pinned.</p>
        <p>In Cove, pins outside Spaces appear beside the navigation buttons. Hover over an
        icon to see its title and address. Click the count beside the icons to search the remaining
        pins. In narrow windows, use the pin button or <strong>Malgarin menu → Pinned tabs</strong>.</p>
        <p>Hold <strong>Alt</strong> to see pin shortcuts. By default, <strong>Alt + 1</strong> through
        <strong>Alt + 9</strong> select the first nine pins and <strong>Alt + 0</strong> selects the tenth.
        Shortcuts follow tab order, even when the sidebar groups pins by Space. Folded pins
        still count, and a split counts once at its active pane.
        See <a href="qute://bindings/">Keyboard shortcuts</a> for your current assignments.</p>
        <p>Run <code>:pinned-tabs-status</code> to see each pin’s tab number, title and state without waking it.
        <strong>Not loaded</strong> means the tab is waiting to be restored.
        <strong>Discarded</strong> means the browser unloaded it to free memory.</p>
        <p><a href="qute://settings/#input-malgarin.protect_pinned">Protect pinned tabs</a> asks before closing a pin.
        <a href="qute://settings/#input-tabs.pinned.frozen">Lock pinned tab URLs</a> opens new addresses in
        another tab so the pin stays on its original page.</p>
        <h2><a name="spaces"></a>Organize Spaces</h2>
        <p>A Space is a folder for pinned tabs. Create one with <code>:space-create Work</code>,
        then run <code>:space-add Work</code> to pin the current tab there.
        Use <code>:space-create Work/Docs</code> for a folder inside Work.</p>
        <p>When you fold, move or rename a Space, the sidebar keeps the first visible row in place.
        If a fold hides that row, the sidebar shows the enclosing Space instead.</p>
        <p>To move several tabs, mark each one [space-mark], then choose a Space [space-file-picker].
        Run <code>:space-undo</code> to undo the move.</p>
        <p>For pins outside Spaces, open <strong>Manage Spaces</strong> → <strong>Pin rows…</strong>.
        Enter a size from 1 to 4 for each row, separated by spaces. For example, <code>3 1 2</code>
        puts three pins in the first row, one in the second and two in the third.
        Replace the sizes with <code>auto</code> to reset.</p>
        <h2><a name="split-view"></a>Split the window</h2>
        <p>Show a neighboring tab beside this one [tab-split]. Switch panes [split-focus] to work on the other page.
        Run <code>:split-separate</code> to return to separate tabs.</p>
        <p>When two tabs move together, marking either pane selects both. Pairing or separating
        them clears their marks without changing the rest of your selection. A pin and an unpinned
        tab keep separate marks.</p>
        <h2><a name="reopen-tabs"></a>Reopen closed tabs</h2>
        <p>Reopen the last closed tab [undo]. Search this window by title or address with
        <code>:recently-closed</code> followed by a search term.</p>
        <p>Open the Recently closed picker [cmd-set-text -s :recently-closed] to choose a result.
        Choose <a href="qute://tabs/">Open tabs</a> → <strong>Recently closed</strong> to search the selected
        window or <strong>All windows</strong>. Each result shows where it will reopen. Tabs closed together
        reopen as one group per window. Unloaded background tabs stay asleep until you select them.</p>
        <p>Set <a href="qute://settings/#input-tabs.undo_stack_size">Recently closed limit</a> above zero to keep a
        history of closes. Zero disables recovery. Turn off
        <a href="qute://settings/#input-malgarin.close_notification">Show Undo after closing</a>
        to hide only the notification.</p>
        <h2><a name="sidebar"></a>Sidebar or Cove</h2>
        <p>In <strong>Settings → Tabs &amp; windows</strong>, open
        <a href="qute://settings/#input-malgarin.tab_bar">Tab bar layout</a>.
        Choose <strong>Sidebar</strong> for vertical tabs or <strong>Cove</strong> for tabs across the top.</p>
        <p>Run <code>:malgarin-layout</code> to switch layouts, <code>:malgarin-layout top</code>
        for Cove or <code>:malgarin-layout sidebar</code> for Sidebar.</p>
        <p>Sidebar and Cove share <a href="qute://settings/#input-tabs.show">Tab bar visibility</a>,
        tab appearance and hover delays. With <strong>Auto-hide</strong>, move to the top edge for Cove
        or to the chosen side for the sidebar. Press [malgarin-toggle-compact] to toggle compact tabs
        without changing your saved preference. With the sidebar this also toggles the status bar.
        With Cove the status bar stays independent.</p>
        <p>In <strong>Cove</strong>, click the active tab or press [malgarin --edit] to edit the current address.
        When the strip fills up, scroll over the tabs or use the arrows without switching pages.
        Hover over an unpinned tab to close it. Open <strong>Downloads</strong> from the Malgarin menu.</p>
        <p>Hold <strong>Alt</strong> to see tab numbers without moving focus. A label such as
        <strong>#12</strong> means <code>:tab-focus 12</code>, not a pin shortcut.
        Release Alt to return to the usual view.</p>
        <p>Click the tab count to browse previews, or search open tabs [malgarin-tab-search].
        Type a title, address or Space name. Use ↑ and ↓ to choose a result and Enter to switch.
        Esc clears the search, then closes the switcher. For tabs in other windows,
        use <code>@tabs</code> in Malgarin search.</p>
        <p>Right-click a tab or pin to copy its address, pin it to a Space or close it.
        <strong>Duplicate tab</strong> opens an unpinned copy in the background with its browsing history.
        In the tab switcher, press <code>Shift+F10</code> on a tab to open the same menu.</p>
        <p>Click the speaker on a tab or pin to mute it without leaving your page. Click the
        crossed-out speaker to unmute it. Both controls also work in the tab switcher.
        To find every playing or muted tab in this window, use [sounding-tabs].</p>
        <p>Drag a tab to reorder it. The highlighted gap shows where it will land. Hold near either
        end of a full strip to scroll, or press <strong>Esc</strong> to cancel.</p>
        <p>In the sidebar, drag a pin to another Space. Drop it on the heading to file it, or on
        the upper or lower half of a pin to place it before or after that pin. Pause over a folded
        heading to open it. Use <code>:space-undo</code> to undo the move.</p>
        <p>With Cove set to <strong>Always visible</strong>, scroll down to let the page pass under the controls.
        To reach a fixed website header, scroll up a little or choose <strong>Show page header</strong> in the
        Malgarin menu. Tab and link hints also make room for the page.</p>
        <p>With <strong>Sidebar</strong>, choose a <a href="qute://settings/#input-tabs.position">side</a>
        and drag the sidebar edge to adjust its width.</p>
        <p>In both Sidebar and Cove, <a href="qute://settings/#input-malgarin.tab_layout">Tab appearance</a>
        controls what unpinned tabs show. Choose <strong>Icon only</strong> to save space or
        <strong>Icon, title and URL</strong> to tell pages on the same site apart.
        To use icons on unpinned tabs, set <strong>Show favicons</strong> to <strong>All tabs</strong>.</p>
        <p>Loading progress shows which pages are still opening. In either layout, turn on
        <a href="qute://settings/#input-tabs.tooltips">Tab previews on hover</a> to see the title and site.
        Cove can also show a recent snapshot of a background tab. Private windows and sleeping
        tabs show no snapshot. Increase <strong>Preview delay</strong> if previews appear too soon.
        <a href="troubleshooting.html#missing-sidebar">Missing tab bar?</a></p>
        <h2><a name="opening-tabs"></a>Open and close tabs</h2>
        <p>New tabs and links opened in tabs can appear in different places. To keep reading while you open
        links, turn on <a href="qute://settings/#input-tabs.background">Open links in the background</a> and middle-click a link.
        Choose <strong>Switch to existing</strong> under <a href="qute://settings/#input-malgarin.duplicate_tabs">Duplicate tabs</a>
        to reuse an exact web address in this window.</p>
        <p>Choose which tab becomes active after a close and what happens when you close the last tab.
        Middle-click can close a tab. If the wheel changes tabs instead of scrolling the sidebar,
        turn off <strong>Switch tabs with the wheel</strong>.</p>
        <h2><a name="startup"></a>Startup and restore</h2>
        <p>Under <a href="qute://settings/#input-auto_save.session">On startup</a>, choose
        <strong>Continue where you left off</strong> to reopen your last session.
        <a href="qute://settings/#input-session.lazy_restore">Load restored tabs on demand</a> opens visible pages first
        and waits until you select other tabs. Choose <strong>Specific pages</strong> to start with the same set each time.</p>
        <p>For unexpected exits, see <a href="troubleshooting.html#missing-tabs">Missing tabs</a>.</p>
        <h2><a name="sleeping-tabs"></a>Sleeping tabs</h2>
        <p>After the delay you choose, Malgarin can put inactive tabs to sleep. A dashed ring marks a sleeping tab
        when the indicator is on. Select the tab to wake it.</p>
        <p>Keep audio tabs awake for music, or keep pinned tabs awake for frequent use.
        Add a site to <strong>Never sleep these sites</strong> to include its subdomains.
        Tabs with unsaved forms, active calls or downloads stay awake.
        See <a href="troubleshooting.html#high-memory">High memory usage</a> if Malgarin still feels slow.</p>
        <h2><a name="windows"></a>Window behavior</h2>
        <p>For links from other apps, choose whether to reuse a tab, open another one or start a new window.
        The window choice applies when opening in an existing window. <strong>Use windows instead of tabs</strong>
        affects new tabs, not the ones already open.</p>
        <p>Turn on closing confirmation to avoid interrupting downloads. Your desktop may override saved
        window positions or frame settings. Under <strong>Website fullscreen</strong>, choose Window only
        to keep videos inside the browser window.</p>'''),

    'search-and-browsing.html': ('Search & browsing', 'magnifying-glass', '''
        <h2><a name="search-engines"></a>Choose an engine</h2>
        <p>Type <code>@</code> in Malgarin search to see your shortcuts. Try <code>@duckduckgo northern lights</code>
        to search with DuckDuckGo once without changing your default engine.</p>
        <p>Choose your default engine in <a href="qute://settings/#input-url.searchengines">Settings</a>.
        Under Search, use <strong>Manage search engines</strong> or <strong>Site search</strong> to add or change a shortcut.
        Try <code>@wiki Saturn</code>.</p>
        <h2><a name="saved-pages"></a>Bookmarks and quickmarks</h2>
        <p>A <strong>bookmark</strong> saves a page with a title. A <strong>quickmark</strong> gives a page
        an alias, like <code>gh</code> for GitHub. You can save both for the same page and remove either
        without losing the other.</p>
        <p>On a website, save a bookmark [bookmark-add] or a quickmark [quickmark-save].
        To open a quickmark, use the quickmark picker [malgarin --quickmarks], type the alias and press Enter.</p>
        <p>Open <a href="qute://bookmarks/">Bookmarks</a> to manage both. Choose <strong>Quickmarks</strong>
        to see just your aliases. Select a row and press <strong>e</strong> to edit it.</p>
        <p>In Bookmarks, press <code>Ctrl+F</code> to search titles, addresses and aliases together.
        Type <code>site:example.com notes</code> or choose <strong>Filter by this site</strong> from
        a page’s menu to search one exact website. Editing a result keeps your search.
        Press <strong>Esc</strong> to leave the field, then again to clear it.</p>
        <p>Open <strong>Collections</strong> and choose <strong>New collection…</strong>. Inside a
        collection, use <strong>New folder…</strong> to group related pages. A collection includes
        its subfolders. Use the up arrow beside the folder path or press <code>Alt+↑</code>
        to go up one level without losing your search, sort order or type filter.
        With no search or selection, <strong>Esc</strong> in the list also goes up one level.</p>
        <p>Use <strong>Move to…</strong> or press <code>m</code> to file one page or a selection.
        A bookmark and a quickmark for the same address can live in different folders.
        New pages added here go into the current folder. Choose <strong>Unfiled</strong> to take pages
        out of a folder. Removing a collection or folder moves its contents to Unfiled without
        deleting saved pages. Choose <strong>All saved pages</strong> to see everything again.</p>
        <p>Choose <strong>Collections → Find duplicates…</strong> to compare web bookmarks in the
        current folder and search. Malgarin ignores common tracking tags, default ports and a missing
        slash at the site root. <strong>Select extras</strong> keeps one copy per folder, preferring
        the clean address. Click a copy or press <code>Space</code> to change which ones stay.
        At the final confirmation, choose <strong>Cancel</strong> or press <code>Esc</code> to
        return to your choices. Quickmarks are never included.</p>
        <p>Choose <strong>Select</strong> or press <code>Ctrl+Space</code> on a result. Shift-click to
        select a range, or press <code>Ctrl+A</code> in the list to select all matches. Changing the
        search, type filter or folder clears the checks. Sorting keeps them. In selection mode, press
        <code>Shift+Space</code> to extend a range. <strong>Deselect all</strong> clears the checks
        without leaving selection mode.</p>
        <p><strong>Open</strong> (<code>Ctrl+Enter</code>) opens each address once in the background.
        <strong>Copy addresses</strong> (<code>Ctrl+C</code>) copies one link per line.
        <strong>Remove</strong> asks before deleting only checked bookmarks and quickmarks.
        Press <code>Esc</code> to cancel selection.</p>
        <p>After removing a bookmark, quickmark or duplicate, choose <strong>Undo</strong> in the
        notification or press <code>Ctrl+Z</code> in the Bookmarks list while it is visible.
        This restores the last removal in this window. Newer bookmarks and aliases are never
        overwritten. If a folder no longer exists, its pages return to <strong>Unfiled</strong>.</p>
        <p>In Malgarin search [malgarin], type <code>@bookmarks</code> followed by a title, address or alias.
        Try <code>@bookmarks gh</code>. This works even if you hide these pages from general search.</p>
        <h2><a name="find-visits"></a>Find a page in history</h2>
        <p>Use <code>@history</code> in Malgarin search to find a page you visited.</p>
        <p>In <a href="qute://history/">History</a>, press <code>Ctrl+F</code> to search titles and addresses.
        Type <code>site:example.com notes</code> or choose <strong>Filter by this site</strong> from a visit
        to search that exact website. Choose <strong>Custom…</strong> in the date filters to include
        all visits from the first day through the last.</p>
        <p>Press <code>↓</code> to go from search to the highlighted visit. Use <code>j</code> and
        <code>k</code> to move down and up, or <code>Home</code> and <code>End</code> to reach the newest
        and oldest matches. Press <code>Space</code> for visit actions or <code>?</code> for shortcuts.</p>
        <p>Each row is one visit. Press <code>Delete</code> to review removing just that visit.
        Choose <strong>Select</strong> or press <code>Ctrl+Space</code> to start selecting visits.
        Shift-click to include a range. <code>Ctrl+A</code> selects all visits matching your search and dates,
        including older results. Changing the search or dates clears the checks.</p>
        <p><strong>Reopen</strong> and <strong>Bookmark</strong> use each address once.
        <strong>Remove</strong> deletes only checked visits after confirmation. Press <code>Esc</code> to cancel.
        Open the row menu to remove all visits to the same page or
        all pages on that exact website. Both options cover all dates, even when filtered.
        Removing visits does not delete bookmarks or cookies.</p>
        <p><strong>Clear history</strong> covers all sites in this profile, even when your search shows fewer
        results. Choose a time range and check the dates and visit count before clearing. <strong>Last 24 hours</strong>
        counts back from now. <strong>Today</strong> starts at local midnight. Custom ranges include both days.
        Cookies, bookmarks and open tabs stay. This cannot be undone.</p>
        <p>Type <code>@</code> to see other local shortcuts. Turning off recent searches hides them;
        <strong>Clear recent searches</strong> removes the search suggestions without clearing browsing history.</p>
        <h2><a name="glance"></a>Preview a link</h2>
        <p>Right-click a link and choose <strong>Preview in Glance</strong>, or start Glance [glance] and type the label beside the link.
        Press Esc to dismiss the preview or Ctrl + Enter to keep it as a tab.</p>
        <h2><a name="find-in-page"></a>Find in page</h2>
        <p>Search forward [cmd-set-text /] or backward [cmd-set-text ?]. Type a phrase and press Enter.
        Once Find closes, go to the next match [search-next] or the previous one [search-prev].</p>
        <p>Change <a href="qute://settings/#input-search.ignore_case">Case sensitivity</a> or
        <a href="qute://settings/#input-malgarin.find_keep_open">Keep Find open on Enter</a> in Settings.</p>
        <h2><a name="suggestions"></a>Online suggestions</h2>
        <p>With <a href="qute://settings/#input-malgarin.online_suggestions">Suggest as you type</a> on, Google or DuckDuckGo
        can receive your text before you press Enter. This works with the default engine or one you select
        with <code>@google</code>, <code>@duckduckgo</code> or the engine menu.
        Private searches, custom engines and site searches such as <code>@maps</code> never request suggestions.</p>
        <p>Run <code>:malgarin-suggestions</code> to check the setting. Use <code>:malgarin-suggestions on</code>
        or <code>:malgarin-suggestions off</code> in a regular window to change it for this profile.</p>
        <p>Increase <a href="qute://settings/#input-malgarin.suggestion_minimum">Minimum characters</a> or
        <a href="qute://settings/#input-malgarin.suggestion_delay">Typing delay</a> to send fewer partial searches.
        The suggestion limit changes how many answers you see, not what you send.</p>
        <h2><a name="search-behavior"></a>Control search results</h2>
        <p>Turn off automatic web search if you want to use an explicit engine shortcut for searches.
        With <strong>Open site for empty shortcuts</strong> on, Enter opens the shortcut’s home page;
        Tab selects it so you can keep typing.</p>
        <p>Priority and the local result limit affect general results, not a dedicated search like <code>@tabs</code>.
        Choose where results open. Selecting an already open tab still switches to it.</p>
        <h2><a name="downloads"></a>Save and find downloads</h2>
        <p>Automatic downloads go to the configured download folder. Turn on
        <a href="qute://settings/#input-downloads.location.prompt">Ask where to save files</a> to choose each time.
        Remembering the last folder changes where the next prompt starts for this session.</p>
        <p>Hiding completed downloads removes them from the list, not from disk.
        Keep insecure downloads blocked: files sent over HTTP can be changed in transit.
        If a transfer stops, see <a href="troubleshooting.html#download-failed">Download failed</a>.</p>
        <h2><a name="pdfs"></a>Open or save PDFs</h2>
        <p>Turn on <a href="qute://settings/#input-content.pdfjs">Open PDFs in Malgarin</a> to read a PDF in a tab.
        Use the viewer’s download button to save a copy. The viewer needs PDF.js. If it’s unavailable,
        turn this option off to use your normal <a href="#downloads">download settings</a>.</p>'''),

    'privacy-and-security.html': ('Privacy & security', 'shield-check', f'''
        <h2><a name="private-windows"></a>Private windows</h2>
        <p>Open a private window [open -p] to browse without saving visits to your history.
        Bookmarks and downloaded files stay on your device. Websites and your network can still see your activity.</p>
        <h2><a name="profiles"></a>Separate profiles</h2>
        <p>For separate work and personal sign-ins, run <code>:orbit</code> or type <code>about:profiles</code>
        or <code>@profiles</code> in Malgarin search. Choose or create a profile in Orbit.
        Each profile has its own cookies, bookmarks and sessions.</p>
        <p>To open a profile from a terminal, use its shortcut. For example, if you chose
        <code>work</code>, run <code>{terminal_command('work')}</code>.</p>
        <p>Run <code>:orbit-import</code> in a new profile to import supported preferences, shortcuts,
        bookmarks, quickmarks and named sessions. Existing items win on repeat imports.
        Reopen a saved workspace with <code>:session-load</code>.</p>
        <h2><a name="cookies"></a>Clear site data</h2>
        <p>In <a href="qute://settings/#clear-data">Settings → Privacy &amp; security</a>, open
        <strong>Stored cookies</strong> to remove one cookie or all cookies for a domain. This can sign you out of that site.</p>
        <p>In a regular window, <strong>Clear browsing data</strong> lets you remove history, recent searches,
        cookies or cached files. In a private window, you can clear only cookies and cached files.
        This affects all private windows in the same profile and leaves regular browsing data untouched.</p>
        <p>Changing the <a href="qute://settings/#input-content.cookies.accept">cookie policy</a> controls future access.
        Use a cookie exception for a trusted site instead of relaxing the policy everywhere.
        Keeping cookies between sessions can keep you signed in. Removing cookies does not clear
        <a href="#site-storage">local storage</a>.</p>
        <p><strong>Clear data on exit</strong> runs on a normal quit after using a regular window.
        It does not run on a crash, restart or private-only session. Downloaded files and bookmarks stay.</p>
        <h2><a name="permissions"></a>Site permissions</h2>
        <p>To undo a camera, microphone or notification decision, go to
        <a href="qute://settings/#permissions">Settings → Site permissions</a> → <strong>Saved permissions</strong>.
        Find the site and forget the decision.
        Malgarin will use your default the next time the site asks.</p>
        <p>Blocking new requests does not erase remembered decisions. Blocking either camera or microphone
        can also block a combined request. You can still copy and paste manually when clipboard access
        is blocked. Private permissions expire when you close the last private window.</p>
        <p>Having trouble? See <a href="troubleshooting.html#permission-denied">Permission denied</a>
        or <a href="troubleshooting.html#no-notifications">No notifications</a>.</p>
        <h2><a name="ad-blocking"></a>Ad blocking</h2>
        <p>Choose a blocker under <a href="qute://settings/#ad-blocking">Settings → Ad blocking &amp; Veto</a>.
        To use Veto, update the lists first, then select Veto. Run <code>:veto-status</code> to check the result
        or <code>:veto-rollback</code> to restore the previous lists.</p>
        <p>Start with <strong>Standard</strong>. Strict blocks more but can interrupt sign-ins.
        Changing individual checks selects Custom.</p>
        <p>Look for the Veto shield at the bottom of the Sidebar. In Insert mode it moves beside
        the current page address when that address is visible. In Cove it stays in the active tab.
        You can also open the address bar and press <strong>Alt+P</strong> before editing the address.</p>
        <p>Use <strong>Protect this website</strong> to pause or resume protection on the current host.
        New requests change immediately. Choose <strong>Reload page</strong> to refresh existing content.
        Private windows keep separate pauses and no counts.</p>
        <p>For a trusted blocked pop-up, open <strong>Details → Allow once</strong> and repeat the action
        in the same tab within 30 seconds. Nothing is sent automatically.</p>
        <p>In a regular window, run <code>:veto-repair</code>, repeat a broken action and run it again
        to review blocked resources. Only retry a resource you trust. Cancel with <code>:veto-repair stop</code>.</p>
        <p>Use <code>:veto-observe</code> and <code>:veto-observations</code> to inspect local counts without
        changing blocking. Clear them with <code>:veto-observe --stop</code>. Automatic list updates are opt-in.
        <a href="troubleshooting.html#page-not-loading">Fix a page that won’t load</a>.</p>
        <h2><a name="tracking"></a>Limit tracking</h2>
        <p><a href="qute://settings/#input-malgarin.global_privacy_control">Global Privacy Control</a>
        asks sites not to sell or share your data. Do Not Track sends a separate preference that
        many sites ignore. Neither stops all tracking. Use <code>:malgarin-gpc</code> to check
        the current signal, or add <code>on</code>, <code>off</code> or <code>reset</code>.</p>
        <p>Block link pings to stop extra click reports, limit referrer sharing to reveal less about the previous
        page, or prevent early DNS lookups. <a href="qute://settings/#input-malgarin.clean_links">Clean copied links</a>
        removes common tracking tags without changing the page you open. Use <code>:malgarin-clean-links</code>
        to check the setting, or add <code>on</code>, <code>off</code> or <code>reset</code>.
        To keep the full query, choose <strong>Copy original link</strong> or run
        <code>:malgarin-copy-original</code> for the current page. Both omit web usernames and passwords.</p>
        <h2><a name="fingerprinting"></a>Fingerprinting protection</h2>
        <p>WebRTC protection limits which IP addresses a call can reveal. Restart Malgarin after changing it.
        Canvas protection stops sites reading image pixels. If a trusted editor cannot export an image,
        check this setting before changing other protections.</p>
        <h2><a name="certificates"></a>Certificate warnings</h2>
        <p>A certificate error means Malgarin cannot verify the connection. Check the address and your device’s
        clock before continuing. Avoid entering passwords or payment details until the error is resolved.</p>
        <p>Under <a href="qute://settings/#input-content.tls.certificate_errors">Certificate protection</a>,
        <strong>Balanced</strong> asks about the page and blocks embedded content with invalid certificates.
        <strong>Strict</strong> blocks both. <strong>Ask first</strong> prompts for both.</p>
        <h2><a name="website-behavior"></a>Website behavior</h2>
        <p>Turn off autoplay to keep a site from playing media before you interact with it.
        Blocking automatic pop-ups still lets you follow links. If forms or sign-ins stop working,
        check whether JavaScript is allowed and reload the page.
        See <a href="troubleshooting.html#site-not-working">Sign-in problems</a>.</p>
        <h2><a name="site-storage"></a>Website storage</h2>
        <p>Local storage lets sites remember preferences on this device. Turning it off does not erase saved data.
        Persistent storage is a separate request to keep site data when the browser needs to free space.</p>
        <h2><a name="external-links"></a>External links</h2>
        <p>For external apps, choose <strong>Only after interaction</strong> so a site cannot request an app launch
        until you interact with the page. Choose Block to prevent those requests.</p>
        <p>Link handlers let a website offer to open a particular kind of link, such as email.
        A saved choice applies only to that site and link type. Blocking new requests does not remove
        handlers already registered.</p>'''),

    TROUBLESHOOTING: ('Troubleshooting', 'question', f'''
        <h2><a name="missing-sidebar"></a>Missing Sidebar or Cove</h2>
        <p>Check <a href="qute://settings/#input-malgarin.tab_bar">Tab bar layout</a>.
        Move the pointer to the top edge for Cove or to the selected side for Sidebar.
        If the bar is hidden, press [malgarin-toggle-compact] to show it temporarily or set
        <a href="qute://settings/#input-tabs.show">Tab bar visibility</a> to <strong>Always visible</strong>.</p>
        <p>For temporary access choose <strong>Auto-hide</strong> and turn on
        <a href="qute://settings/#input-malgarin.reveal_on_hover">Reveal on hover</a>.
        Shorten the reveal delay to see tabs sooner, or lengthen the hide delay to give yourself time to return.
        The delay after switching tabs is separate.</p>
        <h2><a name="shortcut-not-working"></a>Fix a shortcut</h2>
        <p>If a key types into the page, leave Insert mode [insert|mode-leave].
        In <a href="qute://bindings/">Keyboard shortcuts</a>, choose the mode you were using.
        Search by key to check what that shortcut does without running it.</p>
        <p>If a sequence expires while you wait for hints, choose a shorter
        <a href="qute://settings/#input-keyhint.delay">Key hint delay</a> or a longer
        <a href="qute://settings/#input-input.partial_timeout">Shortcut timeout</a>.
        With <strong>No timeout</strong>, press Esc to cancel an unfinished sequence.</p>
        <h2><a name="page-not-loading"></a>Page won’t load</h2>
        <p><strong>Try another site.</strong> If neither opens, check your internet connection,
        reconnect and reload [reload]. If only one fails, check the address [malgarin --edit].
        If the connection timed out, wait a moment before retrying.</p>
        <p><strong>Blank or partly loaded page?</strong> Check whether the site needs
        <a href="qute://settings/#input-content.javascript.enabled">JavaScript</a>. If you use Veto,
        open the address bar [malgarin --edit] and use the shield to pause blocking on that trusted
        site only. Reload to test, then resume protection.</p>
        <p>For a <a href="privacy-and-security.html#certificates">certificate warning</a>, choose
        <strong>Back to safety</strong>. Check the address and your device’s clock before trying again.</p>
        <h2><a name="site-not-working"></a>Sign-in problems</h2>
        <p>If a site keeps sending you back to sign-in, check that you’re in the right
        <a href="privacy-and-security.html#profiles">profile</a>. In Settings → Privacy &amp; security,
        check <strong>Cookie exceptions</strong> for that site before changing the
        <a href="privacy-and-security.html#cookies">cookie policy</a> for every site.</p>
        <p>If the sign-in window never opens, look for a Veto notification. Allow the redirect once
        only if you recognize the destination. If the form itself is blank, see
        <a href="#page-not-loading">Page won’t load</a>.</p>
        <h2><a name="download-failed"></a>Download failed</h2>
        <p>Open Downloads [download-toggle] and choose <strong>Failed</strong>. Check the error beside
        the file. If the connection dropped, reconnect and select <strong>Retry</strong> or run
        <code>:download-retry</code>. If the link expired, return to the original site and start a fresh download.</p>
        <p><strong>Can’t save the file?</strong> Check free disk space. Turn on
        <a href="qute://settings/#input-downloads.location.prompt">Ask where to save files</a>,
        then start the download again and choose a folder you can write to.</p>
        <p>If a secure page offers a file over HTTP, look for an HTTPS link from the publisher.
        Keep <strong>Block insecure downloads</strong> on. For a finished file, choose
        <strong>Complete</strong> → <strong>Open folder</strong>. Use <code>:download-clear</code>
        to remove finished items from the list without deleting the files.</p>
        <h2><a name="high-memory"></a>High memory usage</h2>
        <p>Save your work first. Close unused tabs one at a time, starting with video streams
        or large web apps. Check your system’s memory usage after each one.</p>
        <p>To keep tabs open without keeping every page active, turn on
        <a href="qute://settings/#input-malgarin.sleep_tabs">Automatically sleep inactive tabs</a>
        and choose a shorter <a href="qute://settings/#input-malgarin.sleep_minutes">Sleep tabs after</a> delay.
        Select a sleeping tab to wake it.</p>
        <p>Tabs with unsaved forms, calls or downloads stay awake. Check
        <strong>Never sleep these sites</strong> and the audio and pinned tab exceptions under
        <a href="tabs-and-spaces.html#sleeping-tabs">Sleeping tabs</a>.</p>
        <h2><a name="missing-tabs"></a>Missing tabs</h2>
        <p><strong>Still open?</strong> Check your profile. In Malgarin search [malgarin], type
        <code>@tabs</code> and part of the title. For a tab you just closed, use Undo [undo]
        in the same window. Search <code>@history</code> for older pages.</p>
        <p><strong>After a restart:</strong> select a restored tab to load it on demand.
        For future launches, set <a href="qute://settings/#input-auto_save.session">On startup</a>
        to <strong>Continue where you left off</strong>.</p>
        <p><strong>After a crash:</strong> choose <strong>Restore open pages</strong> if prompted,
        or reopen Malgarin normally in the same profile.
        If <a href="qute://settings/#input-malgarin.crash_recovery">Recover after a crash</a> was on,
        Malgarin can restore sleeping tabs and each tab’s Back and Forward history from the last snapshot.
        Private windows aren’t restored. Turning recovery on now won’t recover an unsaved session.</p>
        <h2><a name="permission-denied"></a>Permission denied</h2>
        <p>In Settings → Site permissions → <strong>Saved permissions</strong>, find the exact site.
        If you blocked it by mistake, forget just that decision. Check that the permission is set
        to <strong>Ask</strong>, then reload the site and try the action again.</p>
        <p>For a video call, check both <a href="qute://settings/#input-content.media.video_capture">Camera</a>
        and <a href="qute://settings/#input-content.media.audio_capture">Microphone</a>. Blocking either can
        stop a combined request. If the site has access but the device is still unavailable,
        check your system’s privacy controls and the device selected in the call.</p>
        <h2><a name="no-notifications"></a>No notifications</h2>
        <p>Set <a href="qute://settings/#input-content.notifications.enabled">Notifications</a> to
        <strong>Ask</strong>. If you previously denied access, <a href="#permission-denied">forget
        the saved decision</a>. Reopen the site, turn on alerts there and allow its request.</p>
        <p>If the site already has permission, check the site’s own alert preferences and
        turn off <strong>Do Not Disturb</strong> on your device while testing.</p>
        <h2><a name="get-support"></a>Report a problem</h2>
        <p><a href="#review-report">Review report</a> to see exactly which system details Malgarin can copy.
        Choose <strong>Copy details</strong> to copy just those lines. Nothing is sent automatically.</p>
        <p>Check <a href="{ISSUES}">existing Malgarin Desktop issues</a> first.
        If yours is new, <a href="{NEW_ISSUE}">open a bug report</a> or choose <strong>Open GitHub issue</strong>
        in the report dialog. Paste the details under <strong>Browser version and Linux setup</strong>
        and fill in the other sections on GitHub.</p>
        <p><strong>Reporting outside GitHub?</strong> Choose <strong>Copy offline draft</strong>,
        paste it into a text editor and fill it in before sharing it with whoever provided Malgarin.</p>
        <p>Remove personal details, private addresses and sensitive screenshots before sharing.
        GitHub issues are public. To copy just the system details, open <a href="qute://version/">About Malgarin</a>
        → <strong>System information</strong> → <strong>Copy details</strong>.</p>'''),

    REFERENCE: ('Advanced reference', 'books', '''
        <h2><a name="manual"></a>Malgarin and qutebrowser</h2>
        <p>Malgarin Desktop is built on qutebrowser. Open the <a href="quickstart.html">Quick start</a>
        for the basics. The qutebrowser manual shows default keys. See
        <a href="qute://bindings/">Keyboard shortcuts</a> for your current bindings in Malgarin.</p>
        <p>Search Help for a heading or a phrase in the manual. Open a result to jump to that
        section, then go back to return to your search.</p>
        <h2><a name="commands"></a>Command lookup</h2>
        <p>Run <code>:help :open</code> to see what <a href="commands.html#open">:open</a> does and which options it accepts.
        <a href="commands.html">Browse qutebrowser commands</a>. For Malgarin commands, type
        <code>:malgarin-</code> in the command bar to see completions.</p>
        <h2><a name="settings"></a>Setting lookup</h2>
        <p>Run <code>:help tabs.position</code> to read about <a href="settings.html#tabs.position">tabs.position</a>.
        To change it in Malgarin, open <a href="qute://settings/#input-tabs.position">Sidebar position</a>.</p>
        <p><a href="qute://settings/">Malgarin Settings</a> shows common controls, not every option in the
        <a href="settings.html">settings reference</a>. For technical options, use
        <code>:set</code> with the option name or edit <code>config.py</code>.</p>
        <h2><a name="zoom"></a>Zoom and text size</h2>
        <p>Change <a href="qute://settings/#input-zoom.default">Default zoom</a> to resize text and images on new pages.
        Set a minimum text size instead if only small print is hard to read. Reload open pages to apply it.</p>
        <p>Zoom increments control keyboard steps. Ctrl and the mouse wheel have a separate speed;
        turning wheel zoom off leaves keyboard zoom available.</p>
        <h2><a name="page-display"></a>Website display</h2>
        <p>Website theme tells sites which colors you prefer. Force dark mode also darkens sites without a
        dark theme. If colors look wrong, try the preference alone. Neither changes the browser interface.</p>
        <p>Smooth scrolling changes how the page moves. Reduced motion asks sites to limit their own effects.
        Scrollbars can appear only when Find has matches. Restart Malgarin after changing the theme preference,
        reduced motion or switching into or out of overlay scrollbars.</p>
        <h2><a name="messages"></a>Keep messages visible</h2>
        <p>Hover over a browser message to pause its timer. For more reading time, increase
        <a href="qute://settings/#input-messages.timeout">Browser message duration</a> or keep messages until you dismiss them.</p>
        <h2><a name="more"></a>More from qutebrowser</h2>
        <p><a href="commands.html">Commands</a> ·
        <a href="settings.html">Settings reference</a></p>'''),
}
