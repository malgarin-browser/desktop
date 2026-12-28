# SPDX-License-Identifier: GPL-3.0-or-later

"""Veto commands scoped to the initiating window and its Orbit profile."""

from pathlib import Path

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.malgarin import veto
from qutebrowser.malgarin.veto.lists import RuleLists
from qutebrowser.utils import message, objreg, standarddir, usertypes


def _protection(win_id):
    protection = veto.for_window(objreg.window_registry[win_id])
    if protection is None:
        raise cmdutils.CommandError('Veto requires a WebEngine window.')
    return protection


def _regular(win_id):
    protection = _protection(win_id)
    if protection.private:
        raise cmdutils.CommandError('Manage Veto in a regular WebEngine window.')
    return protection


def _run(win_id, action):
    try:
        _regular(win_id).update(action)
    except ValueError as error:
        raise cmdutils.CommandError(str(error)) from error


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_update(win_id: int, check: bool = False) -> None:
    """Download and validate this profile's Veto lists before replacing any rules.

    Edit `veto-sources.txt` in the profile's config directory, one `name URL`
    per line. A first update without this file creates it with `@easylist` and
    `@easyprivacy`. Choose `veto` for `content.blocking.method` to use the rules.

    Args:
        check: Validate the configured sources without installing them.
    """
    _run(win_id, 'check' if check else 'update')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_reload(win_id: int) -> None:
    """Apply edits to veto.txt using the installed lists without downloading them."""
    _run(win_id, 'reload')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_rollback(win_id: int) -> None:
    """Restore this profile's previous validated Veto subscription snapshot."""
    _run(win_id, 'rollback')


def _reply(tab, text):
    # The global message bridge also logs and broadcasts to other windows.
    window = objreg.window_registry[tab.win_id]
    window._messageview.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, text, replace='veto-command'))


def _site(tab):
    protection = veto.for_window(objreg.window_registry[tab.win_id])
    state = protection.site_protection(tab) if protection is not None else None
    if not state:
        raise cmdutils.CommandError('Open a protected HTTP(S) page first.')
    return protection, state[0]


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_status(tab):
    """Show Veto mode, site status and loaded rule coverage by layer."""
    protection = _protection(tab.win_id)
    active = protection.enabled(tab.url())
    state = protection.site_protection(tab)
    mode = 'paused here' if state and not state[1] else ('on' if active else 'off')
    if protection.private:
        _reply(tab, f'Veto {mode}.\nPrivate activity is not counted.')
        return

    from veto.diagnostics.coverage import inventory

    lists = protection.lists
    lists.restore()
    lines = [f'Veto {mode}.', lists.status]
    if lists.ready:
        lines.append(inventory(lists.rules).describe())
    if active:
        lines.append(f'Navigation guard: {protection.guard.mode} · :veto-guard')
    if protection.observing:
        lines.append('Insight active · :veto-observations')
    lines.append(f'Local: {Path(standarddir.config()) / "veto.txt"}')
    if lists.result:
        lines.append(lists.result)
    _reply(tab, '\n'.join(lines))


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_subscriptions(tab):
    """Show installed filters, compatibility results and the last operation."""
    from veto.protection.compatibility import describe

    lists = _regular(tab.win_id).lists
    lists.restore()
    lines = [lists.status, lists.automatic_status, lists.result]
    if lists.ready and lists.rules.reports:
        lines.append(describe(lists.rules.reports))
    _reply(tab, '\n'.join(filter(None, lines)))


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_pause(tab):
    """Pause Veto for the current site in this profile."""
    protection, host = _site(tab)
    protection.set_paused(host, True)
    _reply(tab, 'Veto paused here. Reload to refresh this page.')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_resume(tab):
    """Resume Veto for the current site in this profile."""
    protection, host = _site(tab)
    protection.set_paused(host, False)
    _reply(tab, 'Veto resumed here. Reload to refresh this page.')


def _change(tab, setting, value):
    lists = _regular(tab.win_id).lists
    try:
        setting(lists, value)
    except ValueError as error:
        raise cmdutils.CommandError(str(error)) from error


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_adopt(tab):
    """Use the installed Veto snapshot as the default blocker."""
    _change(tab, RuleLists.select_blocker, 'veto')
    _reply(tab, 'Veto is the default.')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_stock(tab):
    """Use stock blocking now and on future launches."""
    _change(tab, RuleLists.select_blocker, 'stock')
    _reply(tab, 'Built-in blocker selected.')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_on(tab):
    """Resume Veto for this session or enable it when stock blocking is off."""
    _change(tab, RuleLists.set_session, True)
    _reply(tab, 'Veto enabled for this session.')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_off(tab):
    """Disable Veto for this session."""
    _change(tab, RuleLists.set_session, False)
    _reply(tab, 'Veto disabled for this session.')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_auto_on(tab):
    """Check installed Veto subscriptions automatically in regular windows."""
    _change(tab, RuleLists.set_automatic, True)
    _reply(tab, 'Veto automatic updates on.')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_auto_off(tab):
    """Stop automatic Veto subscription checks."""
    _change(tab, RuleLists.set_automatic, False)
    _reply(tab, 'Veto automatic updates off.')


def _guard(tab, mode=None):
    protection = _protection(tab.win_id) if mode is None else _regular(tab.win_id)
    if not protection.active or not config.val.content.blocking.enabled:
        if mode is None:
            _reply(tab, 'Veto guard inactive.')
            return
        raise cmdutils.CommandError('Enable Veto blocking before changing the guard.')
    if mode is not None:
        _change(tab, RuleLists.set_guard, mode)
    detail = 'Private activity is not counted.' if protection.private else protection.guard.describe()
    _reply(tab, f'Veto guard: {protection.guard.mode}.\n{detail}')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_guard(tab):
    """Show navigation guard mode and session counts."""
    _guard(tab)


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_guard_auto(tab):
    """Restore Sentinel checks for unwanted popups, diversions and ad redirects."""
    _guard(tab, 'auto')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_guard_on(tab):
    """Block suspicious popups and redirect chains for this session."""
    _guard(tab, 'on')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_guard_watch(tab):
    """Watch suspicious navigations without changing list enforcement."""
    _guard(tab, 'watch')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_guard_off(tab):
    """Disable navigation heuristics without disabling Veto rules."""
    _guard(tab, 'off')


def _resource_completion(*, navigation_only=False):
    def complete(target, *, info):
        from veto.engine.options import NAVIGATION_TYPES, RESOURCE_TYPES
        from qutebrowser.completion.models import completionmodel, listcategory

        kinds = NAVIGATION_TYPES
        if not navigation_only:
            kinds = kinds | RESOURCE_TYPES | {'cosmetic', 'procedural', 'scriptlet'}
        model = completionmodel.CompletionModel(column_widths=(100,))
        model.add_category(listcategory.ListCategory('Request type', ((kind,) for kind in kinds)))
        return model
    return complete


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
@cmdutils.argument('resource', completion=_resource_completion())
def veto_why(tab, target: str = '', resource: str = ''):
    """Explain the Veto decision for a request, navigation or page filter.

    Args:
        target: Request URL or host (default: current page).
        resource: Request type, popup, redirect, cosmetic, procedural or scriptlet (default: document).
    """
    from qutebrowser.malgarin.veto import reports

    protection = _protection(tab.win_id)
    # A private query can inspect live rules, never open or repair the shared store.
    if not protection.private:
        protection.lists.restore()
    if not protection.lists.ready:
        raise cmdutils.CommandError('No Veto rules installed.')
    _reply(tab, reports.explain(protection, tab._widget.page(), tab.url(), target, resource))


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
@cmdutils.argument('resource', completion=_resource_completion(navigation_only=True))
def veto_allow_once(tab, target: str = '', resource: str = ''):
    """Allow one navigation retry in this tab for 30 seconds.

    Args:
        target: Destination URL (default: last denied navigation).
        resource: Navigation type: popup or redirect.
    """
    from qutebrowser.malgarin.veto.decisions import allow_once

    _site(tab)
    kind = allow_once(tab, target, resource)
    _reply(tab, f'Retry {kind} within 30s.')


def _repair_choices(*, info):
    from qutebrowser.completion.models import completionmodel, listcategory
    if info.cur_tab is None:
        return None
    protection = veto.for_window(objreg.window_registry[info.cur_tab.win_id])
    session = protection.repair if protection is not None else None
    if session is None or session.page is not info.cur_tab._widget.page():
        return None
    rows = [(row.number, row.label()) for row in session.findings.choices()]
    rows.append(('stop', 'Cancel the retry and clear this diagnosis'))
    model = completionmodel.CompletionModel(column_widths=(15, 85))
    model.add_category(listcategory.ListCategory('Retry one trusted resource', rows, sort=False))
    return model


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
@cmdutils.argument('choice', completion=_repair_choices)
def veto_repair(tab, choice: str = ''):
    """Diagnose broken controls without pausing Veto. Repeat the action, then review.

    Args:
        choice: Number to allow one exact GET, or stop to cancel and clear.
    """
    from qutebrowser.malgarin.veto import harmony

    protection = _regular(tab.win_id)
    page = tab._widget.page()
    session = protection.repair
    if session is not None and session.page is not page:
        raise cmdutils.CommandError('Finish the repair in its original tab first.')
    if choice == 'stop':
        if session is not None:
            session.end()
        _reply(tab, 'Repair cleared.')
        return
    state = protection.site_protection(tab)
    if not state or not state[1] or tab.url().userInfo():
        raise cmdutils.CommandError('Repair needs a loaded, protected HTTP(S) page without credentials.')
    if protection.observing:
        raise cmdutils.CommandError('End shadow checks with :veto-observe --stop first.')
    if session is None:
        if choice:
            raise cmdutils.CommandError('Start with :veto-repair, then reproduce the problem.')
        session = protection.repair = harmony.Session(protection, tab, tab.url())
    findings = session.findings
    _reply(tab, findings.arm(choice) if choice else findings.report())


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
@cmdutils.argument('stop', flag='S')
def veto_observe(tab, shadow: bool = False, stop: bool = False) -> None:
    """Count local Veto decisions without changing enforcement.

    Args:
        shadow: Compare veto-shadow.txt when present, without installing it.
        stop: Stop observing and discard the counts.
    """
    from qutebrowser.malgarin.veto import observations

    protection = _regular(tab.win_id)
    if shadow and stop:
        raise cmdutils.CommandError('Choose --shadow or --stop.')
    if stop:
        if not protection.observing:
            raise cmdutils.CommandError('No observation is active.')
        protection.shadow = None
        _reply(tab, 'Veto Insight stopped.')
        return
    if not protection.active or not config.val.content.blocking.enabled:
        raise cmdutils.CommandError('Enable Veto blocking before observation.')
    if protection.repair is not None:
        raise cmdutils.CommandError('End the repair with :veto-repair stop first.')
    candidate = None
    if shadow:
        try:
            candidate = observations.load_candidate(Path(standarddir.config()) / observations.DRAFT)
        except FileNotFoundError:
            pass  # A draft is optional.
        except OSError:
            raise cmdutils.CommandError('Cannot read veto-shadow.txt.') from None
        except ValueError as error:
            raise cmdutils.CommandError(str(error)) from None
    protection.shadow = observations.Observations(candidate)
    note = f'{len(candidate):,} draft rules' if candidate else 'Diagnostics only'
    _reply(tab, f'Veto Insight active.\n{note}. Blocking unchanged.\nResults: :veto-observations')


@cmdutils.register(no_cmd_split=True, no_replace_variables=True)
@cmdutils.argument('tab', value=cmdutils.Value.cur_tab)
def veto_observations(tab):
    """Show unmatched requests, exceptions and draft rule checks."""
    protection = _regular(tab.win_id)
    if not protection.observing:
        raise cmdutils.CommandError('Start with :veto-observe or :veto-observe --shadow.')
    _reply(tab, 'Veto Insight.\n' + protection.shadow.describe())
