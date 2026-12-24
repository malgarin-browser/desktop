# SPDX-License-Identifier: GPL-3.0-or-later

"""Grouped list models and hit testing for painted row actions."""
from qutebrowser.qt.core import QAbstractListModel, QModelIndex, Qt
from qutebrowser.qt.widgets import QFrame, QListView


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


class ActionList(QListView):
    """Grouped rows with controls painted and hit-tested in row coordinates."""
    def __init__(self, page, painter):
        super().__init__(page)
        self.page = page
        self._press = None
        self.setAccessibleName(page.accessibleName())
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setItemDelegate(painter(self))
        page.rows.modelAboutToBeReset.connect(self._clear_targets)
        self.setModel(page.rows)

    def _clear_targets(self):
        # A replacement row may have a different action at the same position.
        self._press = None
        self.itemDelegate().targets.clear()

    def retheme(self):
        self.setStyleSheet(f'''
            QListView {{ border: none; outline: none; background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 5px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {self.page.ink.edge}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        ''')
        self.viewport().update()

    def _hit(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return None
        target = self.target_at(index, pos - self.visualRect(index).topLeft())
        if target:
            return index, target[1]
        return None

    def target_at(self, index, local):
        for target in self.itemDelegate().targets.get(index.row(), ()):
            if target[0].contains(local):
                return target
        return None
