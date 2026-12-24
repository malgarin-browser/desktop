# SPDX-License-Identifier: GPL-3.0-or-later

"""Category navigation and controls specific to Settings."""
from ..index import CATEGORIES
from ...shared.frames import FrameButton, SidebarFrame


class SettingsFrame(SidebarFrame):
    kind = 'settings'

    def __init__(self, tab, window):
        super().__init__(tab, window, 'Settings', CATEGORIES, 'Search settings')
        self.setAccessibleName('Settings')
        self.filter = FrameButton(self, 'Modified', 'funnel-simple', self.filter_changed, role='filter')
        self.help = FrameButton(self, 'Shortcuts', 'keyboard', self.help_sheet)

    def _section_title(self):
        return self.section or ('Modified settings' if self.modified else 'Search results')

    def _layout_tools(self, x, end, mid):
        if self.in_rail:
            self.help.setGeometry(end - self._help_width, mid - 20, self._help_width, 40)
            self.heading.setRight(self.help.x() - 14)
            return self.filter
        if self.rail:
            self.filter.setGeometry(end - 140, mid - 21, 140, 42)
            field_width = min(310, max(180, self.content_width - 474))
            self.field.setGeometry(end - 154 - field_width, mid - 21, field_width, 42)
            self.heading.setRight(self.field.x() - 14)
            return self.help
        y = self.panel.y()
        self.field.setGeometry(x + 48, y + 10, max(1, self.content_width - 96), 40)
        self.filter.setGeometry(end - 40, y + 10, 40, 40)
        self.help.setGeometry(end - 36, y + 58, 36, 36)
        self.heading.setWidth(max(1, self.content_width - 44))
