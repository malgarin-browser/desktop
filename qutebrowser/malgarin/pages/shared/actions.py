# SPDX-License-Identifier: GPL-3.0-or-later

"""Grouped rows for native page search results."""
from qutebrowser.qt.core import QAbstractListModel, QModelIndex


class Rows(QAbstractListModel):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.items = []
        self.headers = {}

    def replace(self, items, headers):
        self.beginResetModel()
        self.items, self.headers = items, headers
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)
