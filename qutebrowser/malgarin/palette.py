# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin's native widget defaults. Never change the application or WebEngine palette."""

from qutebrowser.qt.gui import QColor


def _mix(base: QColor, tint: QColor, amount: float) -> QColor:
    rgb = zip(base.getRgbF()[:3], tint.getRgbF()[:3])
    return QColor.fromRgbF(*(a + (b - a) * amount for a, b in rgb))


def _luminance(color: QColor) -> float:
    def linear(c: float) -> float:
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4

    return sum(w * linear(c) for w, c in zip((.2126, .7152, .0722), color.getRgbF()))


def _tones(raw: str, panel: str, light: bool) -> tuple[str, str]:
    """Preserve the hue, adjusting only as far as needed for text on a selection."""
    base = QColor(panel)
    tint = QColor(raw)
    pole = QColor('black' if light else 'white')
    for step in range(21):
        accent = _mix(tint, pole, step / 20)
        selected = _mix(base, accent, .12)
        fg, bg = _luminance(accent) + .05, _luminance(selected) + .05
        if (bg / fg if light else fg / bg) >= 4.6:
            break
    return accent.name(), selected.name()


def defaults(raw: str, *, light: bool) -> dict[str, str | list[str]]:
    """Map the shared interface palette to the existing configurable Qt roles."""
    if light:
        base, panel, bar = '#f5f7fa', '#fafbfd', '#eef2f7'
        text, quiet, rule = '#152137', '#526177', '#c8d3df'
        danger, warning, private, private_bg = '#b43835', '#865009', '#6548a7', '#ebe6f7'
    else:
        base, panel, bar = '#191f29', '#1b222d', '#151b24'
        text, quiet, rule = '#edf1f7', '#a8b4c6', '#414d5e'
        danger, warning, private, private_bg = '#ffaaa2', '#f4cd8d', '#c5b1fc', '#282337'
    accent, selected = _tones(raw, panel, light)

    colors: dict[str, str | list[str]] = {}

    def pair(name: str, fg: str, bg: str) -> None:
        colors[f'colors.{name}.fg'] = fg
        colors[f'colors.{name}.bg'] = bg

    pair('statusbar.normal', accent, bar)
    pair('statusbar.command', text, panel)
    pair('statusbar.insert', accent, selected)
    pair('statusbar.passthrough', warning, bar)
    pair('statusbar.caret', warning, bar)
    pair('statusbar.caret.selection', text, selected)
    pair('statusbar.private', private, private_bg)
    pair('statusbar.command.private', private, private_bg)
    colors['colors.statusbar.progress.bg'] = accent
    colors['colors.statusbar.url.fg'] = text
    colors['colors.statusbar.url.hover.fg'] = accent
    colors['colors.statusbar.url.success.http.fg'] = text
    colors['colors.statusbar.url.success.https.fg'] = accent
    colors['colors.statusbar.url.warn.fg'] = warning
    colors['colors.statusbar.url.error.fg'] = danger

    pair('tooltip', text, panel)
    pair('contextmenu.menu', text, panel)
    pair('contextmenu.selected', accent, selected)
    pair('contextmenu.disabled', quiet, panel)
    pair('prompts', text, panel)
    pair('prompts.selected', accent, selected)
    colors['colors.prompts.border'] = f'1px solid {rule}'
    for level, tone in [('error', danger), ('warning', warning), ('info', accent)]:
        pair(f'messages.{level}', tone, panel)
        colors[f'colors.messages.{level}.border'] = tone

    colors['colors.completion.fg'] = [text, quiet, quiet]
    colors['colors.completion.odd.bg'] = colors['colors.completion.even.bg'] = panel
    pair('completion.category', quiet, base)
    pair('completion.item.selected', text, selected)
    pair('completion.scrollbar', quiet, panel)
    for edge in ['top', 'bottom']:
        colors[f'colors.completion.category.border.{edge}'] = rule
        colors[f'colors.completion.item.selected.border.{edge}'] = selected
    colors['colors.completion.match.fg'] = accent
    colors['colors.completion.item.selected.match.fg'] = accent

    colors['colors.tabs.bar.bg'] = base
    colors['colors.tabs.indicator.start'] = quiet
    colors['colors.tabs.indicator.stop'] = accent
    colors['colors.tabs.indicator.error'] = danger
    for group in ['tabs', 'tabs.pinned']:
        for parity in ['odd', 'even']:
            pair(f'{group}.{parity}', quiet, base)
            pair(f'{group}.selected.{parity}', text, selected)
    return colors
