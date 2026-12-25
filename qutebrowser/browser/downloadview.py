# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Actions shared by the Downloads library and its transfer rows."""

import functools
from collections.abc import Callable
from typing import NamedTuple

from qutebrowser.browser import downloads
from qutebrowser.utils import utils


class ActionState(NamedTuple):
    """Capabilities that can change while a row or its menu is visible."""

    phase: str
    can_pause: bool = False
    paused: bool = False
    can_retry: bool = False


def action_state(item: downloads.AbstractDownloadItem) -> ActionState:
    if not item.done:
        return ActionState('active', can_pause=item.can_pause, paused=item.paused)
    if item.successful:
        return ActionState('complete')
    phase = 'failed' if item.error_msg is not None else 'canceled'
    return ActionState(phase, can_retry=item.can_retry)


_Action = tuple[None, None] | tuple[str, Callable[[], None]]


def get_menu_actions(model: downloads.DownloadModel,
                     item: downloads.AbstractDownloadItem | None) -> list[_Action]:
    """Keep a popup tied to the item and state it was opened on."""
    actions: list[_Action] = []
    state = action_state(item) if item is not None else None

    def add(label: str, handler: Callable[[], None]) -> None:
        def invoke() -> None:
            # A completed, retried or removed transfer can outlive the popup.
            if item is None or (item in model and action_state(item) == state):
                handler()

        actions.append((label, invoke))

    if item is not None:
        assert state is not None
        if item.done:
            if item.successful:
                add("Open", item.open_file)
                add("Open directory", functools.partial(item.open_file, open_dir=True))
            elif state.can_retry:
                add("Retry", item.try_retry)
            add("Remove", item.remove)
        else:
            if state.can_pause:
                add("Resume" if state.paused else "Pause",
                    functools.partial(item.set_paused, not state.paused))
            add("Cancel", item.cancel)
        add("Copy URL", functools.partial(utils.set_clipboard, item.url().toDisplayString()))
    if model.can_clear():
        actions.append((None, None))
        add("Remove all finished", model.download_clear)
    return actions
