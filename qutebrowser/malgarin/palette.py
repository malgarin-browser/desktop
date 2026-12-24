# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin's native widget defaults. Never change the application or WebEngine palette."""

from functools import lru_cache

from qutebrowser.qt.gui import QColor

from qutebrowser.malgarin import desktoptheme


DEFAULT_ACCENT = '#8ae4d6'


def _mix(base: QColor, tint: QColor, amount: float) -> QColor:
    rgb = zip(base.getRgbF()[:3], tint.getRgbF()[:3])
    return QColor.fromRgbF(*(a + (b - a) * amount for a, b in rgb))


def _luminance(color: QColor) -> float:
    def linear(c: float) -> float:
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4

    return sum(w * linear(c) for w, c in zip((.2126, .7152, .0722), color.getRgbF()))


@lru_cache(maxsize=32)
def _tones(raw: str, light: bool) -> tuple[str, str, str]:
    """Preserve the hue, adjusting only as far as needed for text on a selection."""
    if raw == DEFAULT_ACCENT:
        return ('#006c62', '#d8f2ed', '#8bbdb8') if light else ('#8ae4d6', '#233e43', '#446b6c')
    base = QColor('#f5f7fa' if light else '#1b222d')
    tint = QColor(raw)
    pole = QColor('black' if light else 'white')
    for step in range(21):
        accent = _mix(tint, pole, step / 20)
        selected = _mix(base, accent, .12)
        fg, bg = _luminance(accent) + .05, _luminance(selected) + .05
        if (bg / fg if light else fg / bg) >= 4.6:
            break
    return accent.name(), selected.name(), _mix(base, accent, .34).name()


class Ink:

    """Reference surfaces and contrast pairs for Malgarin-painted controls."""

    def __init__(self, raw: str, *, light: bool, desktop: dict[str, str] | None = None) -> None:
        self.light = light
        self.custom = raw.lower() != DEFAULT_ACCENT
        self.top, self.base, self.foot = (('#fafbfd', '#f5f7fa', '#eef2f7') if light else
                                          ('#1b222d', '#191f29', '#151b24'))
        self.text, self.quiet = ('#152137', '#526177') if light else ('#edf1f7', '#a8b4c6')
        self.accent, self.selected, self.edge = _tones(raw.lower(), light)
        self.rim, self.rule = ('#9cafc1', '#d2dae3') if light else ('#495361', '#333c49')
        self.key, self.hover = ('#e7edf4', '#e8eef5') if light else ('#262e3a', '#242c38')
        self.field, self.track = ('#ffffff', '#d9e3ee') if light else ('#121a24', '#364352')
        self.danger, self.gold = ('#b43835', '#915909') if light else ('#ffaaa2', '#f4cd8d')
        self.violet = '#6548a7' if light else '#c5b1fc'
        self.native = _native(self, desktop)

def _native(ink: Ink, desktop: dict[str, str] | None) -> dict[str, str]:
    # The bundled desktop palette is dark. Fill in missing light colors from
    # Ink instead, so partial themes never put dark text on a dark panel.
    if ink.light:
        source = {'background': ink.base, 'lighter_background': ink.top, 'foreground': ink.text,
                  'selection': ink.selected, 'muted': ink.rim, 'accent': ink.accent,
                  'red': ink.danger, 'yellow': ink.gold, 'green': '#28663b'}
    else:
        source = desktoptheme.BUNDLED
    return source | desktop if desktop else source


def defaults(ink: Ink) -> dict[str, str | list[str]]:
    """Map the desktop palette to native Qt roles, never to website settings."""
    source = ink.native
    base, panel, text = source['background'], source['lighter_background'], source['foreground']
    rule, selected = source['muted'], source['selection']
    danger, warning, success = source['red'], source['yellow'], source['green']
    quiet = _mix(QColor(text), QColor(base), .2).name()
    accent = ink.accent if ink.custom else source['accent']
    highlight = ink.accent if ink.custom else text
    bar = '#d7' + base[1:]

    colors: dict[str, str | list[str]] = {}

    def pair(name: str, fg: str, bg: str) -> None:
        colors[f'colors.{name}.fg'] = fg
        colors[f'colors.{name}.bg'] = bg

    pair('statusbar.normal', highlight, bar)
    pair('statusbar.command', text, bar)
    pair('statusbar.insert', success, bar)
    pair('statusbar.passthrough', warning, bar)
    pair('statusbar.caret', warning, bar)
    pair('statusbar.caret.selection', text, '#dd' + selected[1:])
    pair('statusbar.private', text, '#dd' + panel[1:])
    pair('statusbar.command.private', text, '#dd' + panel[1:])
    colors['colors.statusbar.progress.bg'] = accent
    colors['colors.statusbar.url.fg'] = text
    colors['colors.statusbar.url.hover.fg'] = highlight
    colors['colors.statusbar.url.success.http.fg'] = quiet
    colors['colors.statusbar.url.success.https.fg'] = accent
    colors['colors.statusbar.url.warn.fg'] = warning
    colors['colors.statusbar.url.error.fg'] = danger

    pair('tooltip', text, panel)
    pair('contextmenu.menu', text, panel)
    pair('contextmenu.selected', text, selected)
    pair('contextmenu.disabled', quiet, panel)
    pair('prompts', text, panel)
    pair('prompts.selected', highlight, selected)
    colors['colors.prompts.border'] = f'1px solid {rule}'
    for level, tone in [('error', danger), ('warning', warning), ('info', highlight)]:
        pair(f'messages.{level}', tone, panel)
        colors[f'colors.messages.{level}.border'] = rule if level == 'info' else tone

    colors['colors.completion.fg'] = [text, quiet, quiet]
    colors['colors.completion.odd.bg'] = colors['colors.completion.even.bg'] = panel
    pair('completion.category', text, panel)
    pair('completion.item.selected', text, selected)
    pair('completion.scrollbar', quiet, panel)
    for edge in ['top', 'bottom']:
        colors[f'colors.completion.category.border.{edge}'] = panel
        colors[f'colors.completion.item.selected.border.{edge}'] = rule
    colors['colors.completion.match.fg'] = accent
    colors['colors.completion.item.selected.match.fg'] = text

    pair('hints', base, accent)
    colors['colors.hints.match.fg'] = panel
    colors['hints.border'] = f'1px solid {quiet}'
    colors['colors.downloads.bar.bg'] = base
    pair('downloads.start', text, selected)
    pair('downloads.stop', success, selected)
    pair('downloads.error', danger, panel)

    colors['colors.tabs.bar.bg'] = ink.base
    colors['colors.tabs.indicator.start'] = ink.quiet
    colors['colors.tabs.indicator.stop'] = ink.accent
    colors['colors.tabs.indicator.error'] = ink.danger
    for group in ['tabs', 'tabs.pinned']:
        for parity in ['odd', 'even']:
            pair(f'{group}.{parity}', ink.text, ink.base)
            pair(f'{group}.selected.{parity}', ink.text, ink.selected)
    return colors
