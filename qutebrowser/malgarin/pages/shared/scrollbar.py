# SPDX-License-Identifier: GPL-3.0-or-later

"""Scrollbar styling for the Help and About readers."""


def scrollbar(ink):
    return f'''
        QScrollBar:vertical {{background:transparent; width:5px; margin:0}}
        QScrollBar::handle:vertical {{background:{ink.edge}; min-height:26px; border-radius:2px}}
        QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {{height:0}}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{background:transparent}}
    '''
