# SPDX-License-Identifier: GPL-3.0-or-later

"""Collections are top-level folders. Browsing and filing use the same paths."""
from functools import partial

from qutebrowser.utils import message

from ..shared.widgets import Sheet
from . import duplicates


def label(path):
    return path.replace('/', ' › ')


def _kind(path):
    return 'folder' if '/' in path else 'collection'


def _moved(page, marks, folder):
    if page.bulk.active:
        page.bulk.toggle()
    destination = label(page.collections.paths[folder]) if folder else 'Unfiled'
    count = '1 item' if len(marks) == 1 else f'{len(marks)} items'
    message.info(f'Moved {count} to {destination}.')
    page.results.setFocus()


def _name(page, revision, *, parent=None, rename=None, marks=()):
    store = page.collections
    old = store.paths.get(rename, '')
    kind = 'folder' if parent else _kind(old)
    title = ('Rename ' if rename else 'New ') + kind

    def save():
        store.check(revision)
        folder = store.name_folder(sheet.name.text(), parent=parent, rename=rename, marks=marks)
        if marks:
            _moved(page, marks, folder)
        else:
            page.set_folder(folder)

    action = 'Rename' if rename else 'Create and move' if marks else 'Create'
    sheet = Sheet(page, title, action, save)
    if parent:
        sheet.body.addWidget(sheet.label('Inside ' + label(store.paths[parent])))
    sheet.name = sheet.field('Name', old.rpartition('/')[2])
    sheet.name.setPlaceholderText('e.g. Articles' if kind == 'folder' else 'e.g. Research')
    sheet.present(sheet.name)
    sheet.name.selectAll()


def _remove(page, revision, folder):
    store = page.collections
    branch = store.branch(folder)
    path = store.paths[folder]
    count = sum(key in branch for key in store.locations.values())
    detail = label(path)
    if len(branch) > 1:
        detail += ' and all its subfolders'
    detail += ' will be removed.'
    if count:
        detail += (' 1 item' if count == 1 else f' {count} items') + ' will move to Unfiled.'

    def remove():
        store.check(revision)
        store.remove(branch)
        page.set_folder('' if count else None)

    page.confirm(f'Remove {_kind(path)}?', detail + ' No bookmarks or quickmarks will be deleted.', remove)


def show(page, anchor, marks=()):
    store = page.collections
    if store.error:
        message.error(store.error)
        return
    revision = store.revision
    current = page.folder
    if marks:
        locations = {store.locations.get((item.kind, item.key), '') for item in marks}
        current = next(iter(locations)) if len(locations) == 1 else None

    def choose(folder):
        if marks:
            store.assign(marks, folder)
            _moved(page, marks, folder)
        else:
            page.set_folder(folder)

    def checked(callback):
        try:
            store.check(revision)
            callback()
        except (ValueError, OSError) as error:
            message.error(str(error))

    items = []

    def add(title, icon, callback):
        items.append((title, icon, partial(checked, callback)))

    def destination(folder, title, icon):
        add(title, 'check' if current == folder else icon, partial(choose, folder))

    if not marks:
        destination(None, 'All saved pages', 'bookmark-simple')
    destination('', 'Unfiled', 'archive')
    if store.paths:
        items.append(None)
        for folder, path in sorted(store.paths.items(), key=lambda pair: pair[1].casefold().split('/')):
            destination(folder, label(path), 'folder-simple' if '/' in path else 'folder')
    items.append(None)
    add('New collection…', 'plus', partial(_name, page, revision, marks=marks))
    if page.folder in store.paths:
        add('New folder…', 'folder-open', partial(_name, page, revision, parent=page.folder, marks=marks))
        if not marks:
            kind = _kind(store.paths[page.folder])
            add(f'Rename {kind}…', 'pencil-simple', partial(_name, page, revision, rename=page.folder))
            add(f'Remove {kind}…', 'trash-simple', partial(_remove, page, revision, page.folder))
    if not marks and not page.bulk.active and page.scope != 'quickmark':
        items.append(None)
        add('Find duplicates…', 'copy', partial(duplicates.review, page))
    page.menu(anchor, 'Move to' if marks else 'Collections', 'folder-open', items, wide=True)
