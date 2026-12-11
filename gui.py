"""PRO Replay Player - window (PySide6 / Qt)."""
import bisect
import json
import os
import re
import subprocess
import sys
import threading
import time
import types
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QTimer, QRect, QRectF, QPoint, QPointF, QSize, QUrl, QEvent, QFileInfo, QDate, Signal
from PySide6.QtGui import (QColor, QPainter, QPixmap, QFont, QFontMetrics, QPen, QDesktopServices, QIcon,
                           QGuiApplication, QPalette, QTextCharFormat)
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                               QPushButton, QLabel, QLineEdit, QComboBox, QCheckBox, QTreeWidget,
                               QTreeWidgetItem, QHeaderView, QSplitter, QStackedWidget, QListWidget,
                               QStyledItemDelegate, QStyle, QMenu, QMessageBox, QFileDialog, QCompleter,
                               QFileIconProvider, QAbstractItemView, QFrame, QProgressBar, QCalendarWidget,
                               QWidgetAction)

import core
from core import Paths, API

# ---------------------------------------------------------------- look
BG = QColor(24, 26, 31)
PANEL = QColor(34, 37, 44)
INPUT = QColor(44, 48, 56)
ACCENT = QColor(242, 166, 60)
FG = QColor(230, 230, 230)
MUTED = QColor(150, 155, 165)
SEL = QColor(92, 70, 36)
GREEN = QColor(70, 180, 80)
WON = QColor(90, 200, 90)
LOST = QColor(230, 90, 80)
TEAM_COLORS = [QColor(60, 200, 60), QColor(225, 60, 50), QColor(60, 120, 235), QColor(235, 200, 40),
               QColor(200, 80, 225), QColor(40, 200, 200), QColor(240, 140, 40), QColor(200, 200, 200)]
FACTION_TINT = {'armada': QColor(40, 110, 240), 'cortex': QColor(220, 30, 30),
                'legion': QColor(40, 200, 40), 'random': QColor(200, 200, 200)}
MODES = {'All modes': '','Duel (1v1)': 'duel', 'Small team': 'team-small', 'Large team': 'team-large', 'FFA': 'ffa'}
LOCAL_MODES = ['All modes', 'Duel (1v1)', 'Small team', 'Large team', 'FFA', 'PvE', 'Custom', 'Not online']
LOCAL_RESULTS = ['All results', 'Won', 'Lost', 'Played', 'Not played']
STOP_TIPS = {'not_started': 'The game never began (stopped before the start, e.g. by a vote).',
             'stopped': 'The game was stopped (e.g. by a vote): it did not end normally and no team won.'}
MODE_TAGS = (
    ('duel',       (QColor(42, 74, 128),  QColor(170, 210, 255))),
    ('small',      (QColor(36, 94, 86),   QColor(150, 235, 220))),
    ('large',      (QColor(78, 58, 128),  QColor(210, 190, 255))),
    ('ffa',        (QColor(125, 58, 92),  QColor(255, 190, 220))),
    ('pve',        (QColor(126, 76, 36),  QColor(255, 212, 160))),
    ('custom',     (QColor(92, 86, 44),   QColor(240, 232, 175))),
    ('not online', (QColor(52, 56, 66),   MUTED)),
)
ROLE = Qt.UserRole + 1


def mode_tag_colors(label):
    low = (label or '').strip().lower()
    for prefix, colors in MODE_TAGS:
        if low.startswith(prefix):
            return colors
    return QColor(58, 63, 74), FG


def matches_local_mode(mode_text, filt, is_local_only=False):
    if not filt or filt == 'All modes':
        return True
    low = (mode_text or '').strip().lower()
    if filt == 'Duel (1v1)':
        return low.startswith('duel')
    if filt == 'Small team':
        return low.startswith('small')
    if filt == 'Large team':
        return low.startswith('large')
    if filt == 'FFA':
        return low.startswith('ffa')
    if filt == 'PvE':
        return low.startswith('pve')
    if filt == 'Custom':
        return low.startswith('custom')
    if filt == 'Not online':
        return low == 'not online' or bool(is_local_only)
    return True


def css(c):
    return f'rgb({c.red()},{c.green()},{c.blue()})'


LINE = QColor(62, 67, 77)
CARD2 = QColor(40, 44, 52)      # team cards inside the preview
PILL_WON = QColor(48, 112, 62)
PILL_LOST = QColor(138, 52, 46)
REWIND_FREE_KEEP_GB = 2                 # free memory below this: a paused preparation is stopped
REWIND_BG = QColor(46, 104, 140)        # "↺ Rewind": prepared for BAR-Rewind

STYLE = f"""
QMainWindow, QWidget#central {{ background: {css(BG)}; }}
QWidget {{ color: {css(FG)}; }}
QLabel {{ background: transparent; }}
QLabel[muted="true"] {{ color: {css(MUTED)}; }}
QFrame#card {{ background: {css(PANEL)}; border-radius: 10px; }}
QFrame#tabbar {{ background: {css(PANEL)}; border-radius: 19px; }}
QPushButton {{ background: transparent; color: {css(FG)}; border: 1px solid {css(LINE)}; border-radius: 8px;
              padding: 7px 16px; min-height: 20px; }}
QPushButton:hover {{ background: {css(INPUT)}; }}
QPushButton:disabled {{ color: {css(MUTED)}; border-color: {css(INPUT)}; }}
QPushButton[accent="true"] {{ background: {css(ACCENT)}; color: black; border: 1px solid {css(ACCENT)}; }}
QPushButton[accent="true"]:hover {{ background: rgb(250,186,90); }}
QPushButton[ghost="true"] {{ border: 1px solid transparent; color: {css(MUTED)}; padding: 7px 10px; }}
QPushButton[ghost="true"]:hover {{ color: {css(FG)}; background: {css(INPUT)}; }}
QPushButton[ghost="true"]:disabled {{ color: {css(LINE)}; }}
QPushButton[tab="true"] {{ border: none; border-radius: 15px; padding: 6px 18px; color: {css(MUTED)}; }}
QPushButton[tab="true"]:hover {{ color: {css(FG)}; background: transparent; }}
QPushButton[tab="true"][active="true"] {{ background: {css(LINE)}; color: {css(FG)}; }}
QLineEdit, QComboBox {{ background: {css(INPUT)}; color: {css(FG)}; border: 1px solid {css(LINE)};
                        border-radius: 15px; padding: 5px 12px; min-height: 20px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {css(ACCENT)}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {css(INPUT)}; color: {css(FG)}; selection-background-color: {css(SEL)};
                               border: 1px solid {css(LINE)}; }}
QListWidget {{ background: {css(INPUT)}; color: {css(FG)}; border: 1px solid {css(LINE)}; border-radius: 8px; }}
QListWidget::item {{ padding: 2px 8px; }}
QListWidget::item:selected {{ background: {css(SEL)}; }}
QTreeWidget {{ background: {css(PANEL)}; color: {css(FG)}; border: none; }}
QHeaderView {{ background: {css(PANEL)}; }}
QHeaderView::section {{ background: {css(PANEL)}; color: {css(MUTED)}; border: none;
                        border-bottom: 1px solid {css(LINE)}; padding: 6px 6px; }}
QSplitter::handle {{ background: {css(BG)}; }}
QCheckBox {{ color: {css(FG)}; }}
QToolTip {{ background: {css(PANEL)}; color: {css(FG)}; border: 1px solid {css(LINE)}; }}
QMenu {{ background: {css(PANEL)}; color: {css(FG)}; border: 1px solid {css(LINE)}; border-radius: 6px; }}
QMenu::item {{ padding: 5px 18px; }}
QMenu::item:selected {{ background: {css(SEL)}; }}
QMenu::item:disabled {{ color: {css(MUTED)}; }}
QMenu::separator {{ height: 1px; background: {css(LINE)}; margin: 3px 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: rgb(80,85,95); min-height: 24px; border-radius: 3px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: rgb(80,85,95); min-width: 24px; border-radius: 3px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QPushButton[datefield="true"] {{ background: {css(INPUT)}; border-radius: 15px; padding: 5px 14px;
                                 text-align: left; color: {css(MUTED)}; }}
QPushButton[datefield="true"][set="true"] {{ color: {css(FG)}; border-color: {css(ACCENT)}; }}
QMenu#calmenu {{ padding: 4px; border-radius: 8px; }}
QCalendarWidget QWidget {{ background: {css(INPUT)}; color: {css(FG)}; alternate-background-color: {css(INPUT)}; }}
QCalendarWidget QAbstractItemView {{ selection-background-color: {css(ACCENT)}; selection-color: black; outline: 0; }}
QCalendarWidget QAbstractItemView:disabled {{ color: rgb(85,90,100); }}
QCalendarWidget QToolButton {{ background: transparent; color: {css(FG)}; border: none; padding: 4px 8px;
                               font-weight: bold; }}
QCalendarWidget QToolButton:hover {{ background: {css(LINE)}; border-radius: 6px; }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; }}
QCalendarWidget QSpinBox {{ background: {css(INPUT)}; color: {css(FG)}; border: none; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {css(PANEL)}; }}
QProgressBar {{ background: {css(INPUT)}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{ background: {css(ACCENT)}; border-radius: 4px; }}
"""


class Taskbar:
    """Progress on the program's taskbar button (Windows only; elsewhere it does nothing)."""

    def __init__(self, window):
        self.window = window
        self.tb = None
        self.last = None
        if not core.IS_WIN:
            return
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [('a', ctypes.c_uint32), ('b', ctypes.c_uint16), ('c', ctypes.c_uint16),
                            ('d', ctypes.c_ubyte * 8)]

            def guid(s):
                g = GUID()
                ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
                return g
            ole32 = ctypes.oledll.ole32
            try:
                ole32.CoInitialize(None)
            except OSError:
                pass
            ptr = ctypes.c_void_p()
            ole32.CoCreateInstance(ctypes.byref(guid('{56FDF344-FD6D-11d0-958A-006097C9A090}')), None, 1,
                                   ctypes.byref(guid('{ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf}')), ctypes.byref(ptr))
            vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                               ctypes.POINTER(ctypes.c_void_p))
            proto = ctypes.WINFUNCTYPE
            # ITaskbarList3 methods: 3 HrInit, 9 SetProgressValue, 10 SetProgressState
            proto(ctypes.c_long, ctypes.c_void_p)(vtbl[3])(ptr)
            self._value = proto(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_ulonglong,
                                ctypes.c_ulonglong)(vtbl[9])
            self._state = proto(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_int)(vtbl[10])
            self.tb = ptr
        except Exception:
            self.tb = None

    def set(self, pct):
        """pct 0..100, None = moving (no percentage known), -1 = off."""
        if not self.tb or pct == self.last:
            return
        self.last = pct
        try:
            hwnd = int(self.window.winId())
            if pct == -1:
                self._state(self.tb, hwnd, 0)           # TBPF_NOPROGRESS
            elif pct is None:
                self._state(self.tb, hwnd, 1)           # TBPF_INDETERMINATE
            else:
                self._state(self.tb, hwnd, 2)           # TBPF_NORMAL
                self._value(self.tb, hwnd, int(pct), 100)
        except Exception:
            self.tb = None

POOL = ThreadPoolExecutor(8)    # map images, replay details, player list
WORK = ThreadPoolExecutor(1)    # preparing replays (downloads), one after another
SEARCH = ThreadPoolExecutor(1)


def self_command():
    """How to start this program again (for the background play process)."""
    if getattr(sys, 'frozen', False):
        return [sys.executable]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'main.py')]


def osf(s):
    return float(s) if s else 0.0


def by_os(entries):
    """Strongest first (players without OS last)."""
    return sorted(entries, key=lambda p: -osf(p['os']) if p['os'] else 0)


def button(text, width=None, accent=False):
    b = QPushButton(text)
    if width:
        b.setMinimumWidth(width)
    if accent:
        b.setProperty('accent', True)
    b.setCursor(Qt.PointingHandCursor)
    return b


def line_icon(kind, color=None, size=18):
    """A small outline icon in the text colour: 'folder' or 'share'."""
    from PySide6.QtGui import QPainterPath
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(color or MUTED, 1.4)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    s = size / 18
    path = QPainterPath()
    if kind == 'folder':
        path.moveTo(2.5 * s, 4.5 * s)
        path.lineTo(7 * s, 4.5 * s)
        path.lineTo(8.5 * s, 6.5 * s)
        path.lineTo(15.5 * s, 6.5 * s)
        path.lineTo(15.5 * s, 14 * s)
        path.lineTo(2.5 * s, 14 * s)
        path.closeSubpath()
        p.drawPath(path)
    else:   # share: a box with an arrow out of it
        path.moveTo(7 * s, 7 * s)
        path.lineTo(3.5 * s, 7 * s)
        path.lineTo(3.5 * s, 15 * s)
        path.lineTo(14.5 * s, 15 * s)
        path.lineTo(14.5 * s, 11 * s)
        p.drawPath(path)
        p.drawLine(QPointF(8 * s, 10 * s), QPointF(14.5 * s, 3.5 * s))
        p.drawLine(QPointF(10 * s, 3.5 * s), QPointF(14.5 * s, 3.5 * s))
        p.drawLine(QPointF(14.5 * s, 3.5 * s), QPointF(14.5 * s, 8 * s))
    p.end()
    icon = QIcon(pm)
    return icon


def ghost_button(text, kind):
    b = button(text)
    b.setProperty('ghost', True)
    icon = line_icon(kind)
    icon.addPixmap(line_icon(kind, FG).pixmap(18, 18), QIcon.Active)
    b.setIcon(icon)
    from PySide6.QtCore import QSize
    b.setIconSize(QSize(18, 18))
    return b


def flash(b):
    """Turns a button green for a moment: shows that a click or double-click was received."""
    if b.property('flashing'):
        return
    b.setProperty('flashing', True)
    old = b.styleSheet()
    b.setStyleSheet(f'QPushButton {{ background: {css(GREEN)}; color: black; border: 1px solid {css(GREEN)}; '
                    f'border-radius: 8px; }}')
    b.repaint()

    def restore():
        b.setStyleSheet(old)
        b.setProperty('flashing', False)
    QTimer.singleShot(1500, restore)


def caption(text):
    c = QLabel(text)
    c.setProperty('muted', True)
    c.setContentsMargins(4, 10, 0, 4)
    return c


def card(*widgets):
    """Rounded panel around widgets (lists)."""
    f = QFrame()
    f.setObjectName('card')
    lay = QVBoxLayout(f)
    lay.setContentsMargins(6, 6, 6, 6)
    lay.setSpacing(0)
    for w in widgets:
        lay.addWidget(w)
    return f


class DateRange(QPushButton):
    """One field for the date filter: 'All dates', or e.g. '20.11. – 30.11.2026'.
    Click: calendar; first click on a day = start, second click = end. Values as 'yyyy-MM-dd' (None = no limit)."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.start = self.end = None
        self.setProperty('datefield', True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(190)
        self.clicked.connect(self.open_calendar)
        self._update()

    def label(self):
        s, e = self.start, self.end
        if not s:
            return 'All dates'
        if s == e:
            return s.toString('dd.MM.yyyy')
        if s.year() == e.year():
            return f"{s.toString('dd.MM.')} – {e.toString('dd.MM.yyyy')}"
        return f"{s.toString('dd.MM.yyyy')} – {e.toString('dd.MM.yyyy')}"

    def _update(self):
        self.setText(self.label())
        self.setProperty('set', self.start is not None)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_range(self, start, end=None):
        if start and end and end < start:
            start, end = end, start
        self.start, self.end = start, (end or start) if start else None
        self._update()
        self.changed.emit()

    def open_calendar(self):
        menu = self.build_menu()
        menu.exec(self.mapToGlobal(QPoint(0, self.height() + 4)))

    def build_menu(self):
        menu = QMenu(self)
        menu.setObjectName('calmenu')
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(6, 6, 6, 2)
        bl.setSpacing(6)
        hint = QLabel('Click the first day')
        hint.setProperty('muted', True)
        bl.addWidget(hint)
        cal = QCalendarWidget()
        cal.setGridVisible(False)
        cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        cal.setHorizontalHeaderFormat(QCalendarWidget.ShortDayNames)
        cal.setFirstDayOfWeek(Qt.Monday)
        cal.setMaximumDate(QDate.currentDate())
        plain = QTextCharFormat()
        plain.setForeground(FG)
        for day in (Qt.Saturday, Qt.Sunday):
            cal.setWeekdayTextFormat(day, plain)
        d = self.end or QDate.currentDate()
        cal.setSelectedDate(d)
        cal.setCurrentPage(d.year(), d.month())
        cal.setFixedSize(300, 240)
        bl.addWidget(cal)
        act = QWidgetAction(menu)
        act.setDefaultWidget(box)
        menu.addAction(act)
        menu.addSeparator()
        menu.addAction('All dates').triggered.connect(lambda: self.set_range(None))

        def mark(s, e):
            # Days of the chosen range get a soft orange background
            cal.setDateTextFormat(QDate(), QTextCharFormat())
            if not s:
                return
            f = QTextCharFormat()
            f.setBackground(QColor(92, 70, 36))
            day = s
            while day <= e:
                cal.setDateTextFormat(day, f)
                day = day.addDays(1)
        mark(self.start, self.end)
        state = {'first': None}

        def pick(day):
            if state['first'] is None:
                state['first'] = day
                mark(day, day)
                hint.setText(f"From {day.toString('dd.MM.yyyy')}  –  now click the last day")
            else:
                self.set_range(state['first'], day)
                menu.close()
        cal.clicked.connect(pick)
        return menu

    def range(self):
        s, e = self.start, self.end
        return (s.toString('yyyy-MM-dd') if s else None, e.toString('yyyy-MM-dd') if e else None)

    def matches(self, date_text):
        s, e = self.range()
        day = date_text[:10]
        return (not s or day >= s) and (not e or day <= e)


def filter_box(placeholder, width=None):
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setClearButtonEnabled(True)
    if width:
        e.setFixedWidth(width)
    return e


# ---------------------------------------------------------------- replay lists
class ReplayList(QTreeWidget):
    def __init__(self, app, kind):
        super().__init__()
        self.app = app
        self.kind = kind            # 'local' or 'online'
        self.cols = []
        self.sort_asc = False
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAllColumnsShowFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setItemDelegate(ListDelegate(self))
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionsClickable(True)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        h.sectionClicked.connect(self._header_click)

    def set_columns(self, defs, flex):
        """defs: (title, width, key); the 'flex' column takes all remaining width."""
        self.clear()
        self.cols = [d[2] for d in defs]
        self.setColumnCount(len(defs))
        self.setHeaderLabels([d[0] for d in defs])
        h = self.header()
        for i, d in enumerate(defs):
            self.setColumnWidth(i, d[1])
            h.setSectionResizeMode(i, QHeaderView.Stretch if d[2] == flex else QHeaderView.Interactive)
        self.update_date_header()

    def col(self, key):
        return self.cols.index(key) if key in self.cols else -1

    def _header_click(self, i):
        # Click the "Date" header: newest first / oldest first
        if self.cols[i] != 'date':
            return
        self.sort_asc = not self.sort_asc
        self.sort_by_date()

    def sort_by_date(self):
        self.sortItems(0, Qt.AscendingOrder if self.sort_asc else Qt.DescendingOrder)
        self.update_date_header()

    def update_date_header(self):
        if self.cols and self.cols[0] == 'date':
            self.headerItem().setText(0, 'Date ' + ('▲' if self.sort_asc else '▼'))

    def items(self):
        return [self.topLevelItem(i) for i in range(self.topLevelItemCount())]


class ReplayItem(QTreeWidgetItem):
    """Tree item that sorts the Date column by its raw ISO timestamp rather than the human-friendly label."""

    def __lt__(self, other):
        tw = self.treeWidget()
        col = tw.sortColumn() if tw else 0
        if col == 0:
            t1, t2 = self.data(0, ROLE), other.data(0, ROLE)
            d1 = getattr(t1, 'date', None) if t1 else None
            d2 = getattr(t2, 'date', None) if t2 else None
            if d1 is not None and d2 is not None:
                return d1 < d2
        return super().__lt__(other)


class ListDelegate(QStyledItemDelegate):
    """Draws all cells: coloured mode tags, faction icons and OS next to player names, Won/Lost in colour."""

    def sizeHint(self, option, index):
        return QSize(50, 24)

    def paint(self, p, option, index):
        lv = self.parent()
        app = lv.app
        item = lv.itemFromIndex(index)
        tag = item.data(0, ROLE) if item else None
        b = option.rect
        p.save()
        p.fillRect(b, SEL if option.state & QStyle.State_Selected else PANEL)
        p.setClipRect(b)
        font = option.font
        fm = QFontMetrics(font)
        p.setFont(font)
        key = lv.cols[index.column()]
        teams = tag.teams if tag else None
        flags = Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine
        if key == 'mode':
            label = item.text(index.column()) if item else ''
            if label:
                bg_c, fg_c = mode_tag_colors(label)
                max_w = max(20, b.width() - 10)
                shown = fm.elidedText(label, Qt.ElideRight, max(8, max_w - 14))
                pw = min(max_w, fm.horizontalAdvance(shown) + 14)
                pr = QRectF(b.x() + 5, b.y() + (b.height() - 18) / 2, pw, 18)
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(bg_c)
                p.drawRoundedRect(pr, 9, 9)
                p.setPen(fg_c)
                p.drawText(pr.toRect(), Qt.AlignCenter, shown)
            p.restore()
            return
        if key == 'map' and lv.kind == 'local' and tag is not None:
            ready, busy = app.rewind_marks
            name = core.rewind_name(tag.path)
            mark = None
            if name in busy:
                pct = busy[name]
                mark = ('↺ ' + (f'{pct} %' if pct is not None else 'preparing'), INPUT, MUTED)
            elif name in ready:
                mark = ('↺ Rewind', REWIND_BG, FG)
            room = b.width() - 8
            if mark:
                mw = fm.horizontalAdvance(mark[0]) + 16
                pr = QRectF(b.right() - mw - 6, b.y() + (b.height() - 18) / 2, mw, 18)
                if pr.x() > b.x() + 60:
                    p.setRenderHint(QPainter.Antialiasing)
                    p.setPen(Qt.NoPen)
                    p.setBrush(mark[1])
                    p.drawRoundedRect(pr, 9, 9)
                    p.setPen(mark[2])
                    p.drawText(pr.toRect(), Qt.AlignCenter, mark[0])
                    room = int(pr.x()) - b.x() - 12
            p.setPen(FG)
            p.drawText(QRect(b.x() + 6, b.y(), room, b.height()), flags,
                       fm.elidedText(item.text(index.column()), Qt.ElideRight, room))
            p.restore()
            return
        if key not in ('players', 'result') or not teams:
            p.setPen(FG)
            p.drawText(QRect(b.x() + 6, b.y(), b.width() - 8, b.height()), flags,
                       fm.elidedText(item.text(index.column()), Qt.ElideRight, b.width() - 8))
            p.restore()
            return
        icon_size = 16
        iy = b.y() + (b.height() - icon_size) // 2
        right = b.right()

        def text(t, c, x):
            p.setPen(c)
            w = fm.horizontalAdvance(t)
            p.drawText(QRect(x, b.y(), w + 4, b.height()), flags, t)
            return x + w

        def icon(fac, x):
            if not fac:
                return
            img = app.icons.get(fac)
            if img:
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(QRect(x, iy, icon_size, icon_size), img)
            elif fac in FACTION_TINT:
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(FACTION_TINT[fac])
                p.drawEllipse(QRect(x + 2, iy + 2, icon_size - 4, icon_size - 4))

        no_plus = tag.preset in ('duel', 'ffa')
        x = b.x() + 6

        if key == 'result':
            # Searched players found in this game, in the order of the search field (My Replays: you).
            is_local = lv.kind == 'local'
            found = []
            for ti, team in enumerate(teams):
                for pl in team:
                    k = (0 if app.is_me(pl['name']) else -1) if is_local else app.searched_index(pl['name'])
                    if k >= 0:
                        found.append((k, ti, pl))
            found.sort(key=lambda f: (f[0], f[1]))
            stop = getattr(tag, 'stop_state', None) if is_local else None
            if stop:
                # the game never began (an incomplete recording), or was stopped by a vote
                text('not started' if stop == 'not_started' else 'stopped', ACCENT, x)
                p.restore()
                return
            if not found:
                if is_local:
                    text('–', MUTED, x)      # not played in it: watched or downloaded
                p.restore()
                return
            mi = found[0][1]
            mates = [f for f in found if f[1] == mi]
            others = [f for f in found if f[1] != mi]
            # Won/Lost only when the searched players played together (against each other it says nothing).
            pill = INPUT
            if not others:
                won = tag.won
                if True in won and mi < len(won):
                    text('Won', WON, x) if won[mi] else text('Lost', LOST, x)
                    pill = PILL_WON if won[mi] else PILL_LOST
                else:
                    text('–', MUTED, x)
            x = b.x() + 44

            def group(fs, x, fill):
                for n, f in enumerate(fs):
                    if n:
                        x += 6
                    if f[2]['faction']:
                        icon(f[2]['faction'], x)
                        x += icon_size + 3
                    if f[2]['os']:
                        # OS on a rounded badge: green = won, red = lost
                        w = fm.horizontalAdvance(f[2]['os']) + 14
                        p.setRenderHint(QPainter.Antialiasing)
                        p.setPen(Qt.NoPen)
                        p.setBrush(fill)
                        p.drawRoundedRect(QRectF(x, b.y() + (b.height() - 18) / 2, w, 18), 9, 9)
                        p.setPen(FG)
                        p.drawText(QRect(x, b.y(), w, b.height()), Qt.AlignCenter, f[2]['os'])
                        x += w
                return x
            x = group(mates, x, pill)
            if others:
                x = text('  vs  ', MUTED, x)
                group(others, x, INPUT)
            p.restore()
            return

        # ----- all teams in one column: per team the average OS and the strongest players, then "+N"
        for ti, full in enumerate(teams):
            if ti:
                x = text('   vs   ', MUTED, x)
            vals = [osf(e['os']) for e in full if e['os']]
            if len(full) > 1 and vals:
                x = text(f'Ø {sum(vals) / len(vals):.1f}  ', MUTED, x)
            srt = by_os(full)
            # Duels and FFA: always all names; team games: the two strongest, then "+N".
            shown = srt if no_plus or len(full) <= 3 else srt[:2]
            for pi, pl in enumerate(shown):
                if pi:
                    x = text(',  ', MUTED, x)
                if pl['faction']:
                    icon(pl['faction'], x)
                    x += icon_size + 4
                x = text(pl['name'], FG, x)
                if pl['os']:
                    x = text(f" ({pl['os']})", MUTED, x)
                if x > right:
                    break
            hidden = len(full) - len(shown)
            if hidden > 0:
                x = text(f'  +{hidden}', MUTED, x)
            if x > right:
                break
        p.restore()


# ---------------------------------------------------------------- map preview
class MapPreview(QWidget):
    """Map with start boxes and start positions, team tables below (data from the BAR replay database)."""

    def __init__(self, app, is_local):
        super().__init__()
        self.app = app
        self.is_local = is_local
        self.key = None
        self.hover = None
        self.dots = []
        self.rows = []
        self.spot_no = {}       # player -> number of the start position they stood on
        self.combo_key = None
        self.sel_team = 0
        self.filling = False
        self.setMouseTracking(True)
        self.setMinimumWidth(250)
        self.setAutoFillBackground(False)
        # Games with many players: a dropdown picks which team is listed below the map.
        self.combo = QComboBox(self)
        self.combo.setFont(app.preview_font)
        self.combo.hide()
        self.combo.currentIndexChanged.connect(self._combo_changed)

    def _combo_changed(self, i):
        if not self.filling:
            self.sel_team = max(0, i)
            self.update()

    def set_key(self, key, url, pending=False):
        self.key = key
        if key and not pending:
            d = self.app.detail_cache.get(key)
            if d is None:
                if url:
                    self.app.start_download('detail', key, url)
                else:
                    self.app.detail_cache[key] = False
            elif d:
                self.app.request_map_image(d)
        self.update()

    def is_hit(self, name):
        return self.app.is_me(name) if self.is_local else self.app.is_searched(name)

    def _hit(self, pos):
        for q in self.dots:
            if (q['x'] - pos.x()) ** 2 + (q['y'] - pos.y()) ** 2 <= 100:
                return q
        for r in self.rows:
            if r['rect'].contains(pos):
                return r
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        name = h['name'] if h else None
        if name != self.hover:
            self.hover = name
            self.update()

    def leaveEvent(self, e):
        if self.hover:
            self.hover = None
            self.update()

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if e.button() == Qt.LeftButton and self.combo.isVisible():
            # Clicking a player's dot shows that player's team in the dropdown.
            for q in self.dots:
                if (q['x'] - pos.x()) ** 2 + (q['y'] - pos.y()) ** 2 <= 100:
                    if 0 <= q['team'] < self.combo.count():
                        self.combo.setCurrentIndex(q['team'])
                    break
        elif e.button() == Qt.RightButton:
            h = self._hit(pos)
            if not h or not h['name'] or core.is_ai_name(h['name'], h.get('uid')):
                return      # nobody, or an AI ("[BARb]")
            self.app.player_menu(self, h['name'], h.get('uid'), pos)

    def resizeEvent(self, e):
        self.update()

    # ---- drawing
    def paintEvent(self, ev):
        app = self.app
        p = QPainter(self)
        p.fillRect(self.rect(), BG)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(PANEL)
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        p.setRenderHint(QPainter.Antialiasing, False)
        self.dots, self.rows = [], []
        W, H = self.width(), self.height()
        d, msg = None, None
        if not self.key:
            msg = 'Select a replay to see the map and where everyone started.'
        else:
            d = app.detail_cache.get(self.key)
            if d is None:
                msg = 'Loading…'
            elif not d:
                msg = 'No online data for this replay.\n(Offline and bot-only games are not uploaded.)'
        if msg:
            self.combo.hide()
            p.setPen(MUTED)
            p.setFont(app.font())
            p.drawText(QRect(16, 0, W - 32, H), Qt.AlignCenter | Qt.TextWordWrap, msg)
            return

        # Title: map, mode, duration
        mp = d.get('Map') or {}
        sub = [core.mode_label(d)]
        if d.get('durationMs'):
            sub.append(core.fmt_duration(d['durationMs'] / 1000))
        if d.get('_local'):
            sub.append('local replay')
        p.setFont(app.title_font)
        p.setPen(FG)
        p.drawText(QRect(10, 8, W - 20, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(app.title_font).elidedText(str(mp.get('scriptName') or ''), Qt.ElideRight, W - 20))
        p.setFont(app.font())
        p.setPen(MUTED)
        p.drawText(QRect(10, 32, W - 20, 22), Qt.AlignLeft | Qt.AlignVCenter, '   ·   '.join(s for s in sub if s))

        img = app.map_images.get(mp.get('fileName'))
        mw, mh = float(mp.get('width') or 0), float(mp.get('height') or 0)
        if not (mw > 0 and mh > 0):
            mw, mh = (img.width(), img.height()) if img else (1, 1)
        top = 62
        all_teams = d.get('AllyTeams') or []
        ally = [t for t in all_teams if core.players_of(t) or core.ais_of(t)]
        nT = len(ally)
        cols = max(1, min(nT, 4))
        sizes = [len(core.players_of(t)) + len(core.ais_of(t)) for t in ally]
        maxP, totalP = max(sizes or [0]), sum(sizes)
        lineH = 19
        blockH = 34 + maxP * lineH
        # More than 16 players: one team at a time, chosen in a dropdown
        use_drop = totalP > 16 and nT > 1
        if use_drop:
            cols, blockH = 1, 44 + maxP * lineH
            if self.combo_key != self.key:
                self.combo_key = self.key
                self.filling = True
                self.combo.clear()
                sel = 0
                for i, t in enumerate(ally):
                    c = TEAM_COLORS[all_teams.index(t) % len(TEAM_COLORS)]
                    sw = QPixmap(6, 14)
                    sw.fill(c)
                    self.combo.addItem(QIcon(sw), self.team_head(t, i))
                    self.combo.setItemData(i, c, Qt.ForegroundRole)
                    if any(self.is_hit(pl.get('name')) for pl in core.players_of(t)):
                        sel = i
                self.combo.setCurrentIndex(sel)
                self.sel_team = sel
                self.filling = False
            if self.sel_team >= nT:
                self.sel_team = 0
        else:
            self.combo.hide()
            self.combo_key = None
        tableH = blockH + 14 if use_drop else (-(-nT // cols) * blockH + 14 if nT else 0)
        availW, availH = W - 20, H - top - 10 - tableH
        availH = max(availH, 140)
        if availW < 50:
            return
        scale = min(availW / mw, availH / mh)
        fw, fh = int(mw * scale), int(mh * scale)
        fx, fy = 10 + (availW - fw) // 2, top
        map_rect = QRect(fx, fy, fw, fh)
        if img:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(map_rect, img)
        else:
            p.fillRect(map_rect, INPUT)
            p.setPen(MUTED)
            p.drawText(map_rect, Qt.AlignCenter,
                       'No map image available' if (img is False or not mp.get('fileName')) else 'Loading map…')
        p.setRenderHint(QPainter.Antialiasing)

        # Start boxes, one colour per team
        for ti, t in enumerate(all_teams):
            c = TEAM_COLORS[ti % len(TEAM_COLORS)]
            sb = t.get('startBox') or {}
            if sb.get('left') is not None and sb.get('right') is not None:
                r = QRectF(fx + sb['left'] * fw, fy + sb['top'] * fh,
                           (sb['right'] - sb['left']) * fw, (sb['bottom'] - sb['top']) * fh)
                fill = QColor(c)
                fill.setAlpha(80)
                p.fillRect(r, fill)
                edge = QColor(c)
                edge.setAlpha(170)
                p.setPen(QPen(edge, 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)

        # Numbered start positions of the map. A player standing on one fills it with their colour.
        got, spots, nums = app.spots(self.key, d)
        self.spot_no = {k: nums[i] for k, i in got.items()}
        spot_xy = {}
        if spots and mp.get('width') and mp.get('height'):
            eW, eH = mp['width'] * 512.0, mp['height'] * 512.0
            colour = {}
            for t in all_teams:
                for pl in core.players_of(t) + core.ais_of(t):
                    k = core.player_key(pl)
                    if k in got:
                        rgb = pl.get('rgbColor')
                        colour[got[k]] = QColor(rgb['r'], rgb['g'], rgb['b']) if rgb else FG
            nf = QFont(app.preview_font)
            nf.setBold(True)
            nf.setPointSizeF(nf.pointSizeF() * 0.85)
            p.setFont(nf)
            for i, sp in enumerate(spots):
                r = QRectF(fx + sp['x'] / eW * fw - 9, fy + sp['z'] / eH * fh - 9, 18, 18)
                spot_xy[i] = r.center()
                c = colour.get(i)
                if c is not None:
                    p.setPen(QPen(QColor(0, 0, 0), 1.5))
                    p.setBrush(c)
                else:
                    p.setPen(QPen(QColor(220, 220, 220, 150), 1))
                    p.setBrush(QColor(20, 22, 26, 170))
                p.drawEllipse(r)
                if c is not None:
                    p.setPen(QColor(0, 0, 0))
                    p.drawText(r.translated(1, 1), Qt.AlignCenter, str(nums[i]))
                    p.setPen(QColor(255, 255, 255))
                else:
                    p.setPen(QColor(200, 200, 200))
                p.drawText(r, Qt.AlignCenter, str(nums[i]))

        # Players: a dot in their colour at the start position
        pfm = QFontMetrics(app.preview_font)
        dots = []
        if mp.get('width') and mp.get('height'):
            elW, elH = mp['width'] * 512.0, mp['height'] * 512.0
            for t in all_teams:
                team_no = ally.index(t) if t in ally else -1
                for pl in core.players_of(t) + core.ais_of(t):
                    sp = core.start_pos(pl, t, mp)
                    if not sp:
                        continue        # unknown (did not place, or BAR refused the place: see start_pos)
                    name = core.player_key(pl)
                    ic = app.icons.get((pl.get('faction') or '').lower())
                    rgb = pl.get('rgbColor')
                    os_ = core.format_skill(pl)
                    dots.append({'x': fx + sp['x'] / elW * fw, 'y': fy + sp['z'] / elH * fh, 'name': name,
                                 'icon': ic, 'team': team_no, 'uid': pl.get('userId'),
                                 'color': QColor(rgb['r'], rgb['g'], rgb['b']) if rgb else FG,
                                 'rank': (1000 if self.is_hit(name) else 0) + osf(os_),
                                 'w': (16 if ic else 0) + pfm.horizontalAdvance(name)})
        self.dots = dots
        p.setPen(QPen(QColor(0, 0, 0), 1.5))
        for q in dots:
            if q['name'] in self.spot_no:
                # counted as that numbered spot; if they stood outside its circle, their dot shows where
                c = spot_xy.get(got.get(q['name']))
                if c is None:
                    continue
                dx, dy = q['x'] - c.x(), q['y'] - c.y()
                dist = (dx * dx + dy * dy) ** 0.5
                if dist < 9:
                    continue        # inside the circle: the numbered circle is enough
                # outside the circle: their own dot as well, like players away from every spot
            q['small'] = True
            p.setBrush(q['color'])
            p.drawEllipse(QRectF(q['x'] - 5, q['y'] - 5, 10, 10))

        # Names: players shown by a small dot first, then strongest (and searched) players. Each name goes
        # right, left, above or below its dot. A small dot always gets its name (on top of others if need be);
        # a player in a numbered circle whose name has no free place is left out (hover the dot or row).
        taken = [QRectF(q['x'] - 10, q['y'] - 10, 20, 20) for q in dots]
        for q in sorted(dots, key=lambda q: (not q.get('small'), -q['rank'])):
            spots = [(q['x'] + 12, q['y'] - 8), (q['x'] - 12 - q['w'], q['y'] - 8),
                     (q['x'] - q['w'] / 2, q['y'] - 25), (q['x'] - q['w'] / 2, q['y'] + 8)]
            # dots at the map's edge: the same places, pushed back onto the map
            spots += [(min(max(cx, fx), fx + fw - q['w']), min(max(cy, fy), fy + fh - 16)) for cx, cy in spots]
            fallback = None
            for cx, cy in spots:
                r = QRectF(cx, cy, q['w'], 16)
                if r.left() < fx - 2 or r.right() > fx + fw + 2 or r.top() < fy - 2 or r.bottom() > fy + fh + 2:
                    continue
                fallback = fallback or (cx, cy, r)
                if any(r.intersects(t) for t in taken):
                    continue
                self.draw_label(p, q, int(cx), int(cy), False)
                taken.append(r)
                break
            else:
                if q.get('small') and fallback:
                    cx, cy, r = fallback
                    self.draw_label(p, q, int(cx), int(cy), False)
                    taken.append(r)

        # Hovered player: ring around the dot, name on a dark box
        if self.hover:
            q = next((q for q in dots if q['name'] == self.hover), None)
            if q:
                p.setPen(QPen(QColor(255, 255, 255), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QRectF(q['x'] - 11, q['y'] - 11, 22, 22))
                lx = int(q['x'] - 14 - q['w']) if q['x'] + 14 + q['w'] > fx + fw else int(q['x'] + 14)
                self.draw_label(p, q, lx, int(q['y'] - 8), True)
        p.setRenderHint(QPainter.Antialiasing, False)
        tables_top = fy + fh + 14
        if use_drop:
            g = QRect(10, tables_top, min(360, W - 20), 26)
            if self.combo.geometry() != g:
                self.combo.setGeometry(g)
            if not self.combo.isVisible():
                self.combo.show()
            self.draw_tables(p, d, ally, cols, blockH, lineH, tables_top, W, self.sel_team)
        else:
            self.draw_tables(p, d, ally, cols, blockH, lineH, tables_top, W)

    @staticmethod
    def team_head(t, i):
        """'Team 2   Ø 24.2   ·   Won'"""
        vals = [osf(core.format_skill(pl)) for pl in core.players_of(t) if core.format_skill(pl)]
        head = f'Team {i + 1}'
        if len(vals) > 1:
            head += f'   Ø {sum(vals) / len(vals):.1f}'
        if t.get('winningTeam') is True:
            head += '   ·   Won'
        return head

    def draw_label(self, p, q, lx, ly, boxed):
        if boxed:
            p.fillRect(QRect(lx - 4, ly - 2, int(q['w']) + 8, 20), QColor(20, 22, 26, 230))
        if q['icon']:
            p.drawPixmap(QRect(lx, ly, 15, 15), q['icon'])
        tx = lx + (16 if q['icon'] else 0)
        p.setFont(self.app.preview_font)
        r = QRect(tx, ly, int(q['w']) + 10, 16)
        p.setPen(QColor(0, 0, 0))
        p.drawText(r.translated(1, 1), Qt.AlignLeft | Qt.AlignVCenter, q['name'])
        c = q['color']
        if c.red() * 0.299 + c.green() * 0.587 + c.blue() * 0.114 < 120:    # dark colours are hard to read
            c = QColor((c.red() + 255) // 2, (c.green() + 255) // 2, (c.blue() + 255) // 2)
        p.setPen(c)
        p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, q['name'])

    def draw_tables(self, p, d, ally, cols, blockH, lineH, top, W, only=-1):
        """Team tables below the map: one block per team, players sorted by OS."""
        app = self.app
        gap = 24
        top += 4
        bw = int((W - 32 - (cols - 1) * gap) / cols)
        all_teams = d.get('AllyTeams') or []
        fm = QFontMetrics(app.font())
        for i, t in enumerate(ally):
            if only >= 0 and i != only:
                continue
            tc = TEAM_COLORS[all_teams.index(t) % len(TEAM_COLORS)]
            bx = 16 + (i % cols) * (bw + gap)
            by = top + (i // cols) * blockH
            if only >= 0:
                bx, by = 16, top + 18       # below the dropdown, which shows the team header
            n = len(core.players_of(t)) + len(core.ais_of(t))
            # Team card: darker rounded box with a bar in the team colour on the left
            ch = (22 if only < 0 else 0) + n * lineH + 10
            cy = by - 5 if only < 0 else by + 22 - 6
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(CARD2)
            p.drawRoundedRect(QRectF(bx - 8, cy, bw + 16, ch), 8, 8)
            p.setBrush(tc)
            p.drawRoundedRect(QRectF(bx - 8, cy, 3, ch), 1.5, 1.5)
            p.setRenderHint(QPainter.Antialiasing, False)
            entries = [{'name': str(pl.get('name') or ''), 'os': core.format_skill(pl), 'faction': pl.get('faction'),
                        'color': pl.get('rgbColor'), 'uid': pl.get('userId')} for pl in core.players_of(t)]
            entries += [{'name': f"[{a.get('shortName')}]", 'os': None, 'faction': a.get('faction'),
                         'color': a.get('rgbColor'), 'uid': None} for a in core.ais_of(t)]
            entries.sort(key=lambda e: e['name'])
            entries = by_os(entries)
            if only < 0:
                p.setFont(app.preview_font)
                p.setPen(tc)
                p.drawText(QRect(bx, by, bw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(app.preview_font).elidedText(self.team_head(t, i), Qt.ElideRight, bw))
            y = by + 22
            for e in entries:
                row = QRect(bx - 3, y, bw + 6, lineH)
                self.rows.append({'name': e['name'], 'rect': row, 'uid': e['uid']})
                if self.hover == e['name']:
                    p.fillRect(row, INPUT)
                c = e['color']
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c['r'], c['g'], c['b']) if c else FG)
                p.drawEllipse(QRectF(bx + 1, y + 5, 8, 8))
                p.setRenderHint(QPainter.Antialiasing, False)
                x = bx + 14
                ic = app.icons.get((e['faction'] or '').lower())
                if ic:
                    p.drawPixmap(QRect(x, y + 2, 15, 15), ic)
                x += 19
                osW = 38
                pn = self.spot_no.get(e['name'])
                if pn:
                    osW += 34
                    p.setFont(app.preview_font)
                    p.setPen(MUTED)
                    p.drawText(QRect(bx + bw - osW, y, 30, lineH), Qt.AlignRight | Qt.AlignVCenter, f'#{pn}')
                hit = self.is_hit(e['name'])     # the searched players online, yourself on "My Replays"
                f = app.bold_font if hit else app.font()
                p.setFont(f)
                p.setPen(ACCENT if hit else FG)
                p.drawText(QRect(x, y, bx + bw - x - osW, lineH), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(f).elidedText(e['name'], Qt.ElideRight, bx + bw - x - osW))
                if e['os']:
                    p.setFont(app.font())
                    p.setPen(MUTED)
                    p.drawText(QRect(bx + bw - 38, y, 38, lineH), Qt.AlignRight | Qt.AlignVCenter, e['os'])
                y += lineH


# ---------------------------------------------------------------- drop zone
class DropZone(QLabel):
    def __init__(self, app):
        super().__init__('Drop replays here\n(.sdfz, and .curves Rewind files)')
        self.app = app
        self.setAlignment(Qt.AlignCenter)
        f = QFont(app.font())
        f.setPointSize(14)
        self.setFont(f)
        self.setFixedHeight(130)
        self.setCursor(Qt.PointingHandCursor)
        self.hot = False

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(52, 46, 36) if self.hot else PANEL)
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        pen = QPen(ACCENT, 1.6)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(10, 10, self.width() - 20, self.height() - 20), 8, 8)
        p.end()
        super().paintEvent(e)

    def mousePressEvent(self, e):
        files, _ = QFileDialog.getOpenFileNames(self, 'Open replays', Paths.demos if os.path.isdir(Paths.demos) else '',
                                                'BAR replays (*.sdfz)')
        if files:
            self.app.add_local_replays(files)


# ---------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self, files=None):
        super().__init__()
        self.start_files = files or []
        self.setWindowTitle(core.APP_NAME)
        icon = self._bar_icon()
        if icon:
            self.setWindowIcon(icon)
        base = QApplication.font()
        self.bold_font = QFont(base)
        self.bold_font.setBold(True)
        self.preview_font = QFont(base)
        self.preview_font.setPointSizeF(8.5)
        self.preview_font.setWeight(QFont.DemiBold)
        self.title_font = QFont(base)
        self.title_font.setPointSizeF(11)
        self.title_font.setWeight(QFont.DemiBold)

        # state
        self.detail_cache = {}      # key -> replay details, or False when there is no online data
        self.map_images = {}        # map file name -> QPixmap, or False when there is none
        self.pending = []           # running downloads: {kind, key, url, future}
        self.header_cache = {}      # path -> (game_id, length_seconds)
        self.header_pending = {}    # path -> Future[(game_id, length_seconds)]
        self.local_parse_pending = {}   # path -> Future[detail_dict | None]
        self.local_parse_queue = deque()
        self.started_queue, self.started_future, self.stop_states = deque(), None, {}
        self.local_cache = core.load_local_cache()  # filename -> {size, mtime, gid, sec, status, checked_at}
        self._local_cache_dirty = False
        self._local_cache_last_save = time.monotonic()
        self._file_stats = {}       # path -> (size, int_mtime)
        self.detail_tries = {}
        self.detail_queue = deque()     # online results whose details are still missing
        self.local_queue = deque()      # local replays whose details are still missing
        self.icons = {}
        self.my_name_selected = ''
        self.my_names = set()       # lower case
        self.my_ids = set()
        self.name_owner = {}        # searched name (and old names), lower case -> number of the searched player
        self.id_owner = {}
        self.searched_count = 0
        self.player_mode = False
        self.column_layout = None
        self.users, self.users_lower = [], []
        self.users_future = None
        self.map_names = []
        self.map_pos = core.load_map_positions()    # map file name -> numbered start positions
        self.spot_cache = {}
        self.real_starts = {}       # game id -> future reading where players really started (or None: done)
        self.maps_future = None if core.file_fresh(core.MAP_POS_CACHE, 3) else POOL.submit(core.fetch_maps)
        self.spots_future = POOL.submit(core.load_map_meta)        # BAR's start position lists, per map
        self.search_cancel = None
        self.searched_once = False
        self.online_ready = False
        self.page = 1
        self.last_query = ''
        self.size_filter = ''
        self.search_future = None
        self.search_more = False
        self.search_spot = None             # (position number, searched names) while filtering by position
        self.search_progress = {'done': 0, 'total': 0}
        self.result_note = ''
        self.search_checked = 0
        self.prep_queue = deque()
        self.play_queue = deque()      # (replay file, in BAR-Rewind)
        self.rewind = None             # BAR-Rewind running: {'name', 'text', 'pct', 'lines', 'played'}
        self.rewind_bg = None          # preparing in the background: {'proc', 'replay', 'log', 'name', 'pct'}
        self.bar_seen = True           # BAR (spring) was running at the last check (unknown at first)
        self.bar_future = None
        self.bg_next_look = 0.0        # when to look for the next replay to prepare
        self.bg_next = None            # looking for it (may download a full recording): a future
        self.rewind_marks = (set(), {})  # (names prepared for Rewind, {name: percent or None} being prepared)
        self.worker = None
        self.worker_item = None
        self.prep_progress = core.Progress()
        self.starting = None        # time the game was started, until it has loaded
        self.running = None
        self.running_name = ''

        self._build()
        self.setAcceptDrops(True)

        for ms, fn in ((250, self.tick_queue), (2000, self.tick_rewind_bg),(150, self.tick_downloads), (700, self.tick_details)):
            t = QTimer(self)
            t.timeout.connect(fn)
            t.start(ms)

        # Load everything before the window becomes visible
        self.show_page('local')
        me = core.my_name() or ''
        self.my_name_selected = me
        if me:
            self.my_names.add(me.lower())
        self.icons = {k: QPixmap(v) for k, v in core.extract_faction_icons().items()}
        self.load_list()
        if self.my_names:
            # Second pass ensures aliases learned from newer replays apply to older ones too.
            for k, d in self.detail_cache.items():
                if k.startswith('local:') and d:
                    self.add_my_aliases(d)

    def _bar_icon(self):
        # The app's own logo (title bar, taskbar, Alt+Tab)
        ico = core.resource_path('icon.png')
        return QIcon(ico) if os.path.isfile(ico) else None

    # ---------------------------------------------------------------- layout
    def _build(self):
        central = QWidget()
        central.setObjectName('central')
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(16, 12, 16, 4)
        outer.setSpacing(0)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 10)
        tabbar = QFrame()
        tabbar.setObjectName('tabbar')
        tl = QHBoxLayout(tabbar)
        tl.setContentsMargins(4, 4, 4, 4)
        tl.setSpacing(2)
        self.tab_local = button('My Replays')
        self.tab_online = button('Search Online')
        for b in (self.tab_local, self.tab_online):
            b.setProperty('tab', True)
            tl.addWidget(b)
        self.tab_local.clicked.connect(lambda: self.show_page('local'))
        self.tab_online.clicked.connect(lambda: self.show_page('online'))
        nav.addWidget(tabbar)
        nav.addStretch(1)
        outer.addLayout(nav)

        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)

        # ---------- page 1: My Replays
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.split_local = QSplitter(Qt.Horizontal)
        self.split_local.setHandleWidth(12)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        self.drop = DropZone(self)
        ll.addWidget(self.drop)
        fl1 = QHBoxLayout()
        fl1.setContentsMargins(0, 10, 0, 0)
        fl1.setSpacing(10)
        self.local_player = filter_box('Filter player (several: comma)')
        self.local_map = filter_box('Filter map')
        fl1.addWidget(self.local_player, 1)
        fl1.addWidget(self.local_map, 1)
        ll.addLayout(fl1)
        fl2 = QHBoxLayout()
        fl2.setContentsMargins(0, 8, 0, 0)
        fl2.setSpacing(10)
        self.local_date = DateRange()
        self.local_mode = QComboBox()
        self.local_mode.addItems(LOCAL_MODES)
        self.local_mode.setMinimumWidth(130)
        self.local_result = QComboBox()
        self.local_result.addItems(LOCAL_RESULTS)
        self.local_result.setMinimumWidth(120)
        fl2.addWidget(self.local_date)
        fl2.addWidget(self.local_mode)
        fl2.addWidget(self.local_result)
        fl2.addStretch(1)
        ll.addLayout(fl2)
        self.local_caption = caption('Recent replays on this PC (double-click to play)')
        ll.addWidget(self.local_caption)
        self.list = ReplayList(self, 'local')
        # Same columns as the online search; mode, result and duration come from the online database.
        self.list.set_columns([('Date', 142, 'date'), ('Mode', 132, 'mode'), ('Map', 200, 'map'),
                               ('Result', 112, 'result'), ('Duration', 80, 'dur')], 'map')
        ll.addWidget(card(self.list), 1)
        self.preview_local = MapPreview(self, True)
        self.split_local.addWidget(left)
        self.split_local.addWidget(self.preview_local)
        self.split_local.setStretchFactor(0, 1)
        self.split_local.setCollapsible(0, False)
        self.split_local.setCollapsible(1, False)
        pl.addWidget(self.split_local, 1)
        # file actions quiet on the left, playing on the right with Play the one filled button
        self.btn_play = button('Play', 130, accent=True)
        self.btn_play.setToolTip('Play the replay in BAR (forward only).')
        self.btn_folder = ghost_button('Open replay folder', 'folder')
        self.btn_folder.setToolTip('Opens the folder with your replays.')
        self.btn_rewind = button('Play with Rewind', 150)
        self.btn_rewind.setToolTip('Play the replay in BAR-Rewind: jump anywhere and play it backwards.\n'
                                   'The first time, the replay is re-simulated once in the background\n'
                                   '(about a minute for 15 minutes of game).')
        self.btn_rewind_file = ghost_button('Share Rewind file', 'share')
        self.btn_rewind_file.setToolTip("Shows the selected replay's Rewind file (.curves) in its folder.\n"
                                        'Share it together with the replay (.sdfz): whoever drops both into\n'
                                        'the app can Rewind at once, without preparing it.')
        self.chk_rewind_bg = QCheckBox('Prepare Rewind in the background')
        self.chk_rewind_bg.setToolTip(
            f'Prepares the {core.REWIND_BG_COUNT} newest replays for Rewind, one at a time and at the lowest\n'
            'priority, so Rewind starts at once.\n'
            'Each takes a minute or two, about 2 CPU cores and up to 5 GB of memory.')
        self.chk_rewind_bg.setChecked(core.rewind_bg_enabled())
        self.chk_rewind_bg_bar = QCheckBox('also while BAR runs')
        self.chk_rewind_bg_bar.setToolTip(
            'Goes on preparing while BAR is open, so a replay is usually ready for Rewind\n'
            'right after the game. It runs at the lowest priority on another CPU core;\n'
            'it waits while a replay or game loads and stops when memory runs low.\n'
            'Off: it pauses while BAR runs and goes on afterwards.')
        self.chk_rewind_bg_bar.setChecked(core.rewind_bg_with_bar())
        self.chk_rewind_bg_bar.setEnabled(self.chk_rewind_bg.isChecked())
        if not core.rewind_dir():
            self.btn_rewind.hide()
            self.btn_rewind_file.hide()
            self.chk_rewind_bg.hide()
            self.chk_rewind_bg_bar.hide()
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 8, 0, 0)
        bar.setSpacing(6)
        bar.addWidget(self.btn_folder)
        bar.addWidget(self.btn_rewind_file)
        bar.addSpacing(18)
        bar.addWidget(self.chk_rewind_bg)
        bar.addWidget(self.chk_rewind_bg_bar)
        bar.addStretch(1)
        bar.addWidget(self.btn_rewind)
        bar.addSpacing(4)
        bar.addWidget(self.btn_play)
        pl.addLayout(bar)
        self.pages.addWidget(page)

        # ---------- page 2: Search Online
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.split_online = QSplitter(Qt.Horizontal)
        self.split_online.setHandleWidth(12)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        grid = QHBoxLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        self.txt_player = QLineEdit()
        self.txt_player.setPlaceholderText('Player  (several: separate with commas)')
        self.cmb_map = QComboBox()
        self.cmb_map.setEditable(True)
        self.cmb_map.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_map.addItem('(all maps)')
        self.cmb_pos = QComboBox()
        self.cmb_pos.addItem('Any position')
        self.cmb_pos.setEnabled(False)
        self.cmb_pos.setToolTip('Only games where a searched player started on this numbered position\n'
                                '(numbered per team, as BAR shows them in the game). Choose a map first.\n'
                                'Greyed out for maps without BAR start positions.')
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(list(MODES))
        self.btn_search = button('Search', 120, accent=True)
        self.btn_search.setStyleSheet('QPushButton { border-radius: 16px; }')
        grid.addWidget(self.txt_player, 36)
        grid.addWidget(self.cmb_map, 30)
        grid.addWidget(self.cmb_pos, 16)
        grid.addWidget(self.cmb_mode, 20)
        grid.addWidget(self.btn_search)
        ll.addLayout(grid)
        checks = QHBoxLayout()
        checks.setContentsMargins(4, 10, 0, 0)
        self.chk_nobots = QCheckBox('No bots')
        self.chk_nobots.setChecked(True)
        self.chk_ended = QCheckBox('Only games that ended normally')
        self.online_date = DateRange()
        checks.addWidget(self.chk_nobots)
        checks.addSpacing(16)
        checks.addWidget(self.chk_ended)
        checks.addStretch(1)
        checks.addWidget(self.online_date)
        ll.addLayout(checks)
        self.results_caption = caption('Results (double-click: download and play)')
        ll.addWidget(self.results_caption)
        self.results = ReplayList(self, 'online')
        ll.addWidget(card(self.results), 1)
        self.preview_online = MapPreview(self, False)
        self.split_online.addWidget(left)
        self.split_online.addWidget(self.preview_online)
        self.split_online.setStretchFactor(0, 1)
        self.split_online.setCollapsible(0, False)
        self.split_online.setCollapsible(1, False)
        pl.addWidget(self.split_online, 1)
        self.btn_more = button('Load more', 120)
        self.btn_more.setEnabled(False)
        self.btn_download = button('Download only', 150)
        self.btn_dlplay = button('Download && play', 170, accent=True)     # '&&' shows one '&'
        pl.addLayout(self._button_bar([self.btn_more, self.btn_download, self.btn_dlplay]))
        self.pages.addWidget(page)
        self.set_result_columns(False)

        # Status line: text, progress bar while a replay is prepared/started, details
        srow = QWidget()
        srow.setFixedHeight(30)
        sl = QHBoxLayout(srow)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(12)
        self.status = QLabel('Ready.')
        self.status.setProperty('muted', True)
        self.status_bar = QProgressBar()
        self.status_bar.setTextVisible(False)
        self.status_bar.setFixedSize(260, 8)
        self.status_bar.hide()
        self.status_detail = QLabel('')
        self.status_detail.setProperty('muted', True)
        ver = QLabel('v' + core.APP_VERSION)
        ver.setProperty('muted', True)
        ver.setToolTip(f'{core.APP_NAME} version {core.APP_VERSION}')
        sl.addWidget(ver)
        sl.addWidget(self.status)
        sl.addWidget(self.status_bar)
        sl.addWidget(self.status_detail, 1)
        outer.addWidget(srow)
        self.taskbar = Taskbar(self)

        # name suggestions float above the page
        self.sugg = QListWidget(central)
        self.sugg.setFocusPolicy(Qt.NoFocus)
        self.sugg.hide()
        self.sugg.itemClicked.connect(lambda it: self.select_suggestion(it.text()))

        # events
        self.btn_play.clicked.connect(lambda: (flash(self.btn_play), self.play_selected_local()))
        self.chk_rewind_bg.toggled.connect(self.toggle_rewind_bg)
        self.chk_rewind_bg_bar.toggled.connect(self.toggle_rewind_bg_bar)
        self.btn_rewind.clicked.connect(lambda: (flash(self.btn_rewind), self.play_selected_local(rewind=True)))
        self.list.itemDoubleClicked.connect(lambda *_: self.play_selected_auto())
        self.btn_folder.clicked.connect(self.open_folder)
        self.btn_rewind_file.clicked.connect(self.show_rewind_file)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.list_menu)
        self.btn_search.clicked.connect(lambda: self.search(False))
        self.btn_more.clicked.connect(lambda: self.search(True))
        self.btn_download.clicked.connect(lambda: self.add_selected_online(False))
        self.btn_dlplay.clicked.connect(lambda: (flash(self.btn_dlplay), self.add_selected_online(True)))
        self.results.itemDoubleClicked.connect(lambda *_: (flash(self.btn_dlplay), self.add_selected_online(True)))
        self.results.itemSelectionChanged.connect(self.online_selection)
        self.list.itemSelectionChanged.connect(self.local_selection)
        self.list.itemSelectionChanged.connect(self.update_share_button)
        self.txt_player.textEdited.connect(lambda *_: self.update_suggestions())
        self.txt_player.returnPressed.connect(lambda: self.search(False))
        self.txt_player.installEventFilter(self)
        self.cmb_map.lineEdit().returnPressed.connect(lambda: self.search(False))
        self.cmb_map.currentTextChanged.connect(lambda _t: self.update_pos_combo())
        # choosing another position after a search searches again right away
        self.cmb_pos.activated.connect(lambda _i: self.search(False) if self.searched_once else None)
        self.local_date.changed.connect(lambda: self.apply_filter(self.list))
        self.local_mode.currentTextChanged.connect(lambda *_: self.apply_filter(self.list))
        self.local_result.currentTextChanged.connect(lambda *_: self.apply_filter(self.list))
        self.local_player.textChanged.connect(lambda *_: self.apply_filter(self.list))
        self.local_map.textChanged.connect(lambda *_: self.apply_filter(self.list))
        self.online_date.changed.connect(lambda: self.apply_filter(self.results))

    def _local_row_result(self, tag):
        """Return 'won', 'lost', 'unknown', 'not_played', or None (still loading) for a My Replays row."""
        teams = getattr(tag, 'teams', None) if tag else None
        if not teams:
            return None
        found = [(ti, pl) for ti, team in enumerate(teams) for pl in team if self.is_me(pl['name'])]
        if not found:
            return 'not_played'
        mi = found[0][0]
        if any(ti != mi for ti, _pl in found):
            return 'unknown'
        won = getattr(tag, 'won', None) or []
        if True in won and mi < len(won):
            return 'won' if won[mi] else 'lost'
        return 'unknown'

    def _matches_row(self, lv, it):
        if lv is self.list:
            rng = self.local_date
            mp = self.local_map.text().strip().lower()
            md = self.local_mode.currentText()
            res_f = self.local_result.currentText()
            pl_terms = [s.strip().lower() for s in self.local_player.text().split(',') if s.strip()]
        else:
            rng, mp, md, res_f, pl_terms = self.online_date, '', 'All modes', 'All results', []
        tag = it.data(0, ROLE)
        raw_date = getattr(tag, 'date', None) if tag else None
        date_val = raw_date if raw_date is not None else it.text(0)
        if not rng.matches(date_val):
            return False
        if mp and mp not in it.text(lv.col('map')).lower():
            return False
        if lv is self.list:
            if not matches_local_mode(it.text(lv.col('mode')), md, getattr(tag, 'is_local_only', False)):
                return False
            if pl_terms:
                teams = getattr(tag, 'teams', None) if tag else None
                if not teams:
                    return False
                names = [pl['name'].lower() for team in teams for pl in team if pl.get('name')]
                if not all(any(term in nm for nm in names) for term in pl_terms):
                    return False
            if res_f != 'All results':
                r = self._local_row_result(tag)
                if res_f == 'Won' and r != 'won':
                    return False
                if res_f == 'Lost' and r != 'lost':
                    return False
                if res_f == 'Played' and r not in ('won', 'lost', 'unknown'):
                    return False
                if res_f == 'Not played' and r != 'not_played':
                    return False
        return True

    def _update_local_caption(self):
        total = self.list.topLevelItemCount()
        if not total:
            self.local_caption.setText('Recent replays on this PC (double-click to play)')
            return
        shown = sum(1 for it in self.list.items() if not it.isHidden())
        if shown != total:
            self.local_caption.setText(f'Recent replays on this PC — {shown} of {total} shown (double-click to play)')
        else:
            self.local_caption.setText('Recent replays on this PC (double-click to play)')

    def apply_filter(self, lv):
        """Date range / mode / result / player / map filter: hides the rows that do not match."""
        shown = 0
        for it in lv.items():
            ok = self._matches_row(lv, it)
            it.setHidden(not ok)
            shown += ok
        if lv is self.list:
            self._update_local_caption()
        elif lv is self.results and self.results.topLevelItemCount():
            extra = f'{shown} of ' if shown != self.results.topLevelItemCount() else ''
            self.results_caption.setText(f'{extra}{self.results.topLevelItemCount()} results{self.result_note} '
                                         '(double-click: download and play)')

    @staticmethod
    def _button_bar(buttons):
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 8, 0, 0)
        bar.addStretch(1)
        for b in buttons:
            bar.addWidget(b)
        return bar

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, '_shown', False):
            return
        self._shown = True
        w = self.split_local.width()
        # On "My Replays" the map takes the larger part; online the list has more columns.
        pw = max(440, int(w * 0.39))
        self.split_local.setSizes([w - pw, pw])
        pw = max(400, int(w * 0.33))
        self.split_online.setSizes([w - pw, pw])
        if self.start_files:
            QTimer.singleShot(0, lambda: self.add_local_replays(self.start_files))

    # ---------------------------------------------------------------- pages and status
    def show_page(self, which):
        online = which == 'online'
        self.pages.setCurrentIndex(1 if online else 0)
        for b, active in ((self.tab_online, online), (self.tab_local, not online)):
            b.setProperty('active', active)
            b.style().unpolish(b)
            b.style().polish(b)
        if online and not self.online_ready:
            self.status.setText('Loading maps and players…')
            self.status.repaint()
            QApplication.processEvents()
            self.init_online()
            self.update_status()

    def update_status(self):
        """Status line (and taskbar): what is being prepared or started, with a progress bar."""
        playing = self.running and self.running.poll() is None
        text, pct, details, busy = None, None, [], False
        if self.worker:
            st = self.prep_progress.state
            text, pct, busy = st['text'], st['pct'], True
            if pct is not None:
                details.append(f'{pct} %')
            if st['detail']:
                details.append(st['detail'])
            details.append(f"step {st['step']} of {core.Progress.STEPS}")
        elif playing and self.rewind and not self.rewind['played']:
            st = self.rewind
            if st.get('live'):
                text, pct, busy = f"Rewind: {st['name']} plays, the rest is being prepared", st['pct'], True
            else:
                text, pct, busy = f"Rewind: preparing {st['name']}", st['pct'], True
            details.append(st['text'])
        elif playing and self.starting:
            text, busy = f'Starting game: {self.running_name}', True
            details.append(f'step {core.Progress.STEPS} of {core.Progress.STEPS}')
        extra = []
        if playing and self.rewind:
            if self.rewind['played']:
                extra.append(f'Rewind: {self.running_name}')
        elif playing and not self.starting:
            extra.append(f'Playing: {self.running_name}')
        waiting = len(self.prep_queue) + len(self.play_queue)
        if waiting:
            extra.append(f'{waiting} queued')
        if self.rewind_bg:
            bg = self.rewind_bg
            extra.append(('Rewind preparation paused while BAR runs: ' if bg['frozen'] else
                          'Preparing Rewind in the background: ') + bg['name']
                         + (f" ({bg['pct']} %)" if bg['pct'] is not None else ''))
        if self.search_future:
            pr = self.search_progress
            extra.append(f"Checking start positions … {pr['done']} / {pr['total']}" if self.search_spot and pr['total']
                         else 'Searching…')
        if text is None:
            text = extra.pop(0) if extra else 'Ready.'
        if self.status.text() != text:
            self.status.setText(text)
        muted = not busy
        if self.status.property('muted') != muted:
            self.status.setProperty('muted', muted)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        detail_text = '   ·   '.join(details + extra)
        if self.status_detail.text() != detail_text:
            self.status_detail.setText(detail_text)
        if busy:
            if pct is None:
                if self.status_bar.maximum() != 0:
                    self.status_bar.setRange(0, 0)      # no percentage known: moving bar
            else:
                if self.status_bar.maximum() != 100:
                    self.status_bar.setRange(0, 100)
                if self.status_bar.value() != pct:
                    self.status_bar.setValue(pct)
            if not self.status_bar.isVisible():
                self.status_bar.show()
        elif self.status_bar.isVisible():
            self.status_bar.hide()
        self.taskbar.set(pct if busy else -1)

    def error(self, text):
        QMessageBox.warning(self, core.APP_NAME, text)

    # ---------------------------------------------------------------- drag & drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.drop.hot = True
            self.drop.update()

    def dragLeaveEvent(self, e):
        self.drop.hot = False
        self.drop.update()

    def dropEvent(self, e):
        self.drop.hot = False
        self.drop.update()
        self.show_page('local')
        dropped = [u.toLocalFile() for u in e.mimeData().urls()]
        if not self.import_dropped_rewind_files(dropped):
            return
        # replays prepared for Rewind open in Rewind; for the others it is asked
        ready, paths = self.split_rewind_ready(dropped)
        if ready:
            self.add_local_replays(ready, rewind=True)
            if not any(p and p.lower().endswith('.sdfz') for p in paths):
                return
        rewind = False
        if core.rewind_dir() and any(p and p.lower().endswith('.sdfz') for p in paths):
            box = QMessageBox(self)
            box.setWindowTitle('Play replay')
            box.setText('Play the replay normally, or with Rewind (backwards and seeking in both directions)?')
            b_play = box.addButton('Play', QMessageBox.AcceptRole)
            b_rewind = box.addButton('Play with Rewind', QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(b_play)
            box.exec()
            if box.clickedButton() not in (b_play, b_rewind):
                return
            rewind = box.clickedButton() is b_rewind
        self.add_local_replays(paths, rewind=rewind)

    def import_dropped_rewind_files(self, dropped):
        """Rewind files (.curves) dropped together with their replays: kept for those replays. A file
        pairs with the replay of the same name, or with the one replay if one of each was dropped."""
        curves = [p for p in dropped if p and p.lower().endswith('.curves')]
        if not curves:
            return True
        if not core.rewind_dir():
            self.error('Rewind files (.curves) need the Windows version with Rewind.')
            return False
        replays = [p for p in dropped if p and p.lower().endswith('.sdfz')]
        by_name = {os.path.splitext(os.path.basename(r))[0].lower(): r for r in replays}
        unpaired, bad = [], []
        for c in curves:
            r = by_name.get(os.path.splitext(os.path.basename(c))[0].lower())
            if r is None and len(curves) == 1 and len(replays) == 1:
                r = replays[0]
            if r is None:
                unpaired.append(os.path.basename(c))
            elif not core.import_rewind_file(c, r):
                bad.append(os.path.basename(c))
        if bad:
            self.error('Not a Rewind file:\n' + '\n'.join(bad))
        if unpaired:
            self.error('Drop a Rewind file together with its replay (.sdfz):\n' + '\n'.join(unpaired))
        self.refresh_rewind_marks()
        return bool(replays)

    def update_share_button(self):
        sel = self.list.selectedItems()
        self.btn_rewind_file.setEnabled(any(core.rewind_ready(it.data(0, ROLE).path) for it in sel))

    def show_rewind_file(self):
        sel = [it.data(0, ROLE).path for it in self.list.selectedItems()]
        if not sel:
            self.status.setText('Please select a replay first.')
            return
        ready = [p for p in sel if core.rewind_ready(p)]
        if not ready:
            self.status.setText('This replay has no Rewind file yet: Rewind it once to make one.')
            return
        core.show_in_folder(core.rewind_curves(ready[0]))

    def list_menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        path = it.data(0, ROLE).path
        m = QMenu(self.list)
        m.addAction('Show replay file').triggered.connect(lambda: core.show_in_folder(path))
        if core.rewind_dir():
            a = m.addAction('Show Rewind file (to share it with the replay)')
            a.setEnabled(core.rewind_ready(path))
            a.triggered.connect(lambda: core.show_in_folder(core.rewind_curves(path)))
        m.exec(self.list.viewport().mapToGlobal(pos))

    # ---------------------------------------------------------------- queues: preparing and playing
    def add_local_replays(self, paths, rewind=False):
        ok = [os.path.abspath(p) for p in paths if p and p.lower().endswith('.sdfz') and os.path.isfile(p)]
        if not ok:
            self.status.setText('No .sdfz file found.')
            return
        for p in ok:
            self.add_prep({'kind': 'local', 'value': p, 'play': True, 'rewind': rewind,
                           'label': os.path.splitext(os.path.basename(p))[0]})

    def add_prep(self, item):
        self.prep_queue.append(item)
        self.start_next_prep()
        self.update_status()

    def start_next_prep(self):
        if self.worker or not self.prep_queue:
            return
        item = self.prep_queue.popleft()
        self.worker_item = item
        self.prep_progress = core.Progress(f"Preparing: {item['label']}")
        self.worker = WORK.submit(core.prepare_replay, item['kind'], item['value'], self.prep_progress)

    def complete_prep(self):
        f, item = self.worker, self.worker_item
        self.worker = self.worker_item = None
        exc = f.exception()
        if exc is None:
            if item['play']:
                self.play_queue.append((f.result(), item.get('rewind', False)))
            self.load_list()
        else:
            self.error(f"Could not prepare replay:\n{item['label']}\n\n{exc}")

    def start_next_play(self):
        if self.running and self.running.poll() is None:
            return
        self.running = None
        if not self.play_queue:
            return
        replay, rewind = self.play_queue.popleft()
        # BAR is about to start: the background work is frozen (Rewind re-simulates in the same work
        # folder itself, so then it is stopped)
        if rewind:
            self.cancel_rewind_bg()
        else:
            self.freeze_bg(True)
        if not core.find_engine(core.replay_engine_version(replay)):
            self.error(f'The engine for {os.path.basename(replay)} is missing.')
            return
        if rewind:
            self.start_rewind(replay)
            return
        try:
            # Its own background process: backs up the settings, plays, restores the settings
            # (also works if this window is closed in the meantime).
            kw = {'creationflags': core.NO_WINDOW} if core.IS_WIN else {'start_new_session': True}
            try:
                os.remove(self.started_file())
            except OSError:
                pass
            self.running = subprocess.Popen(self_command() + ['--play', replay], **kw)
            self.running_name = os.path.splitext(os.path.basename(replay))[0]
            self.starting = time.monotonic()
        except OSError as ex:
            self.error(f'Failed to start:\n{ex}')

    def start_rewind(self, replay):
        """Starts BAR-Rewind (a program of its own) on a replay; its progress lines are read in a thread."""
        cmd = core.rewind_command(replay)
        if not cmd:
            self.error('BAR-Rewind is not installed next to this program.')
            return
        # Its output goes to a file (not a pipe), so it carries on when this window is closed.
        log = os.path.join(core.REWIND_OUT, 'pipeline.log')
        try:
            os.makedirs(core.REWIND_OUT, exist_ok=True)
            kw = {'creationflags': core.NO_WINDOW} if core.IS_WIN else {'start_new_session': True}
            with open(log, 'w', encoding='utf-8') as out:
                proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                        env=core.rewind_env(), **kw)
        except OSError as ex:
            self.error(f'Failed to start BAR-Rewind:\n{ex}')
            return
        state = {'name': os.path.splitext(os.path.basename(replay))[0], 'text': 'starting', 'pct': None,
                 'lines': deque(maxlen=12), 'played': False}

        def read():
            with open(log, encoding='utf-8', errors='replace') as f:
                while True:
                    line = f.readline()
                    if not line:
                        if proc.poll() is not None:
                            break
                        time.sleep(0.3)
                        continue
                    line = line.strip()
                    if not line:
                        continue
                    state['lines'].append(line)
                    if line in ('parsed', 'cached'):
                        state['played'] = True
                    elif line == 'playing while the rest is prepared':
                        state['live'] = True        # BAR plays what is ready; the rest follows
                    else:
                        state['pct'], state['text'] = core.rewind_progress(line)
        threading.Thread(target=read, daemon=True).start()
        self.running, self.rewind = proc, state
        self.running_name = state['name']

    # ---------------------------------------------------------------- Rewind in the background
    def toggle_rewind_bg(self, on):
        if on:
            total, _ = core.memory_gb()
            if total is not None and total < core.REWIND_BG_WARN_RAM_GB - 0.5:
                answer = QMessageBox.warning(
                    self, core.APP_NAME,
                    f'This PC has {total:.0f} GB of memory.\n\n'
                    'Preparing a replay for Rewind uses up to 5 GB of memory and about 2 CPU cores for a few '
                    'minutes. Other programs can get slow meanwhile.\n\n'
                    'It runs at the lowest priority and stops when memory runs low.\n\n'
                    'Switch it on anyway?',
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if answer != QMessageBox.Yes:
                    self.chk_rewind_bg.blockSignals(True)
                    self.chk_rewind_bg.setChecked(False)
                    self.chk_rewind_bg.blockSignals(False)
                    return
        core.set_rewind_bg(on)
        self.chk_rewind_bg_bar.setEnabled(on)
        self.bg_next_look = 0.0
        if not on:
            self.cancel_rewind_bg()
        self.update_status()

    def toggle_rewind_bg_bar(self, on):
        core.set_rewind_bg_with_bar(on)
        self.bg_next_look = 0.0
        self.update_status()

    def cancel_rewind_bg(self):
        bg, self.rewind_bg = self.rewind_bg, None
        if bg:
            core.stop_rewind_bg(bg['proc'])
            self.bg_next_look = time.monotonic() + 30

    def freeze_bg(self, frozen):
        bg = self.rewind_bg
        if bg and bg['frozen'] != frozen and bg['proc'].poll() is None:
            core.freeze_rewind_bg(bg['proc'], frozen)
            bg['frozen'] = frozen
            self.update_status()

    def rewind_bg_allowed(self):
        """Whether the background preparation may run now. "Also while BAR runs": it only waits while a
        replay started here loads; otherwise anything BAR runs pauses it."""
        if self.chk_rewind_bg_bar.isChecked():
            busy = self.starting or self.play_queue
        else:
            busy = (self.running and self.running.poll() is None) or self.starting or self.play_queue or self.bar_seen
        return self.chk_rewind_bg.isChecked() and not busy and bool(Paths.data)

    def rewind_bg_must_stop(self):
        """Not only frozen but stopped: switched off, a Rewind of its own (same work folder), or so little
        memory left that the frozen engine's should go back to the game."""
        if not self.chk_rewind_bg.isChecked() or self.rewind or any(r for _, r in self.play_queue):
            return True
        _, avail = core.memory_gb()
        return avail is not None and avail < REWIND_FREE_KEEP_GB

    def refresh_rewind_marks(self):
        """The Rewind marks in the list: prepared replays, and the one being prepared with its progress."""
        if not core.rewind_dir():
            return
        self.update_share_button()
        busy = {}
        if self.rewind_bg:
            busy[os.path.splitext(os.path.basename(self.rewind_bg['replay']))[0]] = self.rewind_bg['pct']
        if self.rewind and not self.rewind['played']:
            busy[self.rewind['name']] = self.rewind['pct']
        marks = (core.rewind_ready_names(), busy)
        if marks != self.rewind_marks:
            self.rewind_marks = marks
            self.list.viewport().update()

    def tick_rewind_bg(self):
        self.refresh_rewind_marks()
        if not core.rewind_dir() or not (self.chk_rewind_bg.isChecked() or self.rewind_bg):
            return
        # whether BAR runs is asked in a thread (tasklist takes a moment); its answer is used next tick
        if self.bar_future is None or self.bar_future.done():
            if self.bar_future is not None:
                try:
                    self.bar_seen = self.bar_future.result()
                except Exception:
                    self.bar_seen = True
            import play
            self.bar_future = POOL.submit(play._bar_running)
        bg = self.rewind_bg
        if bg:
            if bg['proc'].poll() is not None:
                self.rewind_bg = None
                if bg['proc'].returncode == 0 and core.rewind_ready(bg['replay']):
                    core.trim_rewind_cache()
                else:
                    core.mark_rewind_failed(bg['replay'])
                    core.cleanup_rewind_files()
                self.update_status()
            elif not self.rewind_bg_allowed():
                if self.rewind_bg_must_stop():
                    self.cancel_rewind_bg()
                    self.update_status()
                else:
                    self.freeze_bg(True)            # BAR runs: paused, goes on afterwards
            else:
                self.freeze_bg(False)
                try:
                    with open(bg['log'], encoding='utf-8', errors='replace') as f:
                        lines = [x.strip() for x in f.read().splitlines() if x.strip()]
                    if lines:
                        bg['pct'] = core.rewind_progress(lines[-1])[0]
                except OSError:
                    pass
            return
        if not self.rewind_bg_allowed() or time.monotonic() < self.bg_next_look:
            return
        if self.bg_next is None:
            _, avail = core.memory_gb()
            if avail is not None and avail < core.REWIND_BG_MIN_FREE_GB:
                self.bg_next_look = time.monotonic() + 30
                return
            self.bg_next = POOL.submit(core.rewind_bg_next)
            return
        if not self.bg_next.done():
            return
        future, self.bg_next = self.bg_next, None
        self.bg_next_look = time.monotonic() + 30     # look again in 30 s when nothing is to do
        try:
            replay = future.result()
        except Exception:
            replay = None
        if not replay:
            return
        log = os.path.join(core.REWIND_OUT, 'background.log')
        try:
            proc = core.start_rewind_bg(replay, log)
        except OSError:
            proc = None
        if proc:
            self.rewind_bg = {'proc': proc, 'replay': replay, 'log': log, 'pct': None, 'frozen': False,
                              'name': os.path.splitext(os.path.basename(replay))[0]}
            self.update_status()

    def finish_rewind(self):
        st, code = self.rewind, self.running.returncode
        self.rewind = None
        # BAR-Rewind's own BAR may still be loading: count BAR as running until a fresh check says not
        self.bar_seen, self.bar_future = True, None
        if code:
            last = '\n'.join(list(st['lines'])[-4:])
            self.error(f"BAR-Rewind stopped:\n{st['name']}\n\n{last}")

    def tick_queue(self):
        if QApplication.activeModalWidget():
            return
        if self.worker and self.worker.done():
            self.complete_prep()
            self.start_next_prep()
        if self.running and self.running.poll() is not None:
            if self.rewind:
                self.finish_rewind()
            self.running = None
        # "Starting game" ends when the seek widget reports in (or after 3 minutes, or when the game closed)
        if self.starting and (not self.running or os.path.isfile(self.started_file())
                              or time.monotonic() - self.starting > 180):
            self.starting = None
        self.start_next_play()
        self.update_status()

    @staticmethod
    def started_file():
        return os.path.join(Paths.data, 'LuaUI', 'Config', 'bar_replay_seek_started.txt')

    def play_selected_local(self, rewind=False):
        self.add_local_replays([it.data(0, ROLE).path for it in self.list.selectedItems()], rewind)

    @staticmethod
    def split_rewind_ready(paths):
        """The replays already prepared for Rewind, and the others."""
        if not core.rewind_dir():
            return [], list(paths)
        ready = [p for p in paths if p and core.rewind_ready(p)]
        return ready, [p for p in paths if p not in ready]

    def play_selected_auto(self):
        """Double-click: replays prepared for Rewind open in Rewind, the others play normally."""
        ready, other = self.split_rewind_ready([it.data(0, ROLE).path for it in self.list.selectedItems()])
        flash(self.btn_rewind if ready and not other else self.btn_play)
        if ready:
            self.add_local_replays(ready, rewind=True)
        if other:
            self.add_local_replays(other)

    def add_selected_online(self, play):
        sel = self.results.selectedItems()
        if not sel:
            self.status.setText('Please select a replay first.')
            return
        for it in sel:
            t = it.data(0, ROLE)
            self.add_prep({'kind': 'online', 'value': t.id, 'play': play, 'label': t.label})

    def open_folder(self):
        os.makedirs(Paths.demos, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(Paths.demos))

    # ---------------------------------------------------------------- downloads for the previews
    def start_download(self, kind, key, url):
        if any(p['kind'] == kind and p['key'] == key for p in self.pending):
            return
        self.pending.append({'kind': kind, 'key': key, 'url': url, 'future': POOL.submit(core.http_get, url)})

    def request_map_image(self, d):
        name = (d.get('Map') or {}).get('fileName')
        if not name or name in self.map_images:
            return
        f = os.path.join(core.MAP_CACHE_DIR, name + '.jpg')
        if os.path.isfile(f):
            pm = QPixmap(f)
            if not pm.isNull():
                self.map_images[name] = pm
                return
        self.start_download('map', name, f'{API}/maps/{core.q(name)}/texture-mq.jpg')

    def tick_downloads(self):
        if self.search_future and self.search_future.done():
            self.finish_search()
        elif self.search_future and self.search_spot:
            self.update_status()        # progress of the position check
        for key, fu in list(self.real_starts.items()):
            if fu is not None and fu.done():
                self.real_starts[key] = None
                self._got_real_starts(key, fu)
        if self.spots_future and self.spots_future.done():
            self.spots_future = None
            self.set_map_positions(self.map_pos)
        if self.maps_future and self.maps_future.done():
            try:
                self.set_map_positions(self.maps_future.result())
                if self.online_ready and not self.map_names:
                    self._load_map_names()
            except Exception:
                pass
            self.maps_future = None
        if self.users_future and self.users_future.done():
            try:
                self.set_users(self.users_future.result())
            except Exception:
                pass
            self.users_future = None
        if self.header_pending:
            for path, f in list(self.header_pending.items()):
                if not f.done():
                    continue
                self.header_pending.pop(path, None)
                try:
                    gid, sec = f.result()
                except Exception:
                    gid, sec = None, 0
                self._finish_header(path, gid, sec)
        if self.local_parse_pending:
            parsed_any = False
            for path, f in list(self.local_parse_pending.items()):
                if not f.done():
                    continue
                self.local_parse_pending.pop(path, None)
                parsed_any = True
                try:
                    d = f.result()
                except Exception:
                    d = None
                key = 'local:' + path
                if d:
                    core.save_local_detail(os.path.basename(path), d)
                    self.detail_cache[key] = d
                    if self.preview_local.key == key:
                        self.request_map_image(d)
                    self.update_local_item(path)
                else:
                    self.detail_cache[key] = False
                    self.update_local_item(path)
            if parsed_any:
                self.preview_local.update()
        if not self.pending:
            return
        changed = False
        for p in list(self.pending):
            f = p['future']
            if not f.done():
                continue
            self.pending.remove(p)
            changed = True
            exc = f.exception()
            if p['kind'] == 'detail':
                d = False
                if exc is None:
                    try:
                        raw = f.result()
                        d = json.loads(raw.decode('utf-8'))
                        m = re.search(r'/replays/([0-9a-f]{32})$', p['url'])
                        if d and m:
                            os.makedirs(core.DETAIL_CACHE_DIR, exist_ok=True)
                            with open(os.path.join(core.DETAIL_CACHE_DIR, m.group(1) + '.json'), 'wb') as fh:
                                fh.write(raw)
                            core.record_meta(d)
                    except (ValueError, OSError):
                        d = False
                key = p['key']
                if not d and key.startswith('local:') and getattr(exc, 'code', None) == 429:
                    # Server busy: try this local replay again later.
                    path = key[6:]
                    self.detail_tries[path] = self.detail_tries.get(path, 0) + 1
                    if self.detail_tries[path] < 8:
                        self.local_queue.append(path)
                        continue
                if not d and key.startswith('online:'):
                    # Online games always have details: the server was just busy. Try again a bit later.
                    gid = key[7:]
                    self.detail_tries[gid] = self.detail_tries.get(gid, 0) + 1
                    if self.detail_tries[gid] < 8:
                        self.detail_queue.append(gid)
                        continue
                if key.startswith('local:'):
                    path = key[6:]
                    gid, sec = self.header_cache.get(path, (None, 0))
                    if d:
                        self.detail_cache[key] = d
                        self.request_map_image(d)
                        m = re.search(r'/replays/([0-9a-f]{32})$', p['url'])
                        self._record_local_cache(path, gid or (m.group(1) if m else None), sec, 'ok')
                        self.update_local_item(path)
                    else:
                        if getattr(exc, 'code', None) == 404:
                            self._record_local_cache(path, gid, sec, 'not_found')
                        # Offline / unlisted replay: extract map, teams, start positions and winner locally.
                        self.start_local_parse(path)
                else:
                    self.detail_cache[key] = d
                    if d:
                        self.request_map_image(d)
                    if d and key.startswith('online:'):
                        self.update_result_item(key[7:])
            else:
                img = False
                if exc is None:
                    pm = QPixmap()
                    data = f.result()
                    if pm.loadFromData(data):
                        img = pm
                        try:
                            os.makedirs(core.MAP_CACHE_DIR, exist_ok=True)
                            with open(os.path.join(core.MAP_CACHE_DIR, p['key'] + '.jpg'), 'wb') as fh:
                                fh.write(data)
                        except OSError:
                            pass
                self.map_images[p['key']] = img
        if changed:
            self.preview_local.update()
            self.preview_online.update()

    def tick_started(self):
        """Marks recordings whose game never began or was stopped by a vote, one file at a time in the
        background."""
        f = self.started_future
        if f is not None:
            if not f.done():
                return
            path = self.started_path
            self.started_future = None
            try:
                state = f.result()
            except Exception:
                state = 'ok'
            if state in STOP_TIPS:          # None: the server could not be asked now
                self.stop_states[path] = state
                for it in self.list.items():
                    if it.data(0, ROLE).path == path:
                        it.data(0, ROLE).stop_state = state
                        it.setToolTip(3, STOP_TIPS[state])
                self.list.viewport().update()
        if self.started_queue:
            self.started_path = self.started_queue.popleft()
            self.started_future = POOL.submit(core.replay_state, self.started_path)

    def tick_details(self):
        self.tick_started()
        self.update_detail_queue()
        self.update_local_queue()
        while self.local_parse_queue and len(self.local_parse_pending) < 4:
            self.start_local_parse(self.local_parse_queue.popleft())
        self._save_local_cache()

    def closeEvent(self, e):
        self.cancel_rewind_bg()
        self._save_local_cache(force=True)
        core.save_map_meta()
        super().closeEvent(e)

    def detail_downloads(self):
        return sum(1 for p in self.pending if p['kind'] == 'detail')

    @staticmethod
    def disk_detail(gid):
        f = os.path.join(core.DETAIL_CACHE_DIR, gid + '.json')
        if os.path.isfile(f):
            try:
                with open(f, encoding='utf-8') as fh:
                    return json.load(fh)
            except (ValueError, OSError):
                pass
        return None

    # ---------------------------------------------------------------- My Replays
    def is_me(self, name):
        return bool(name) and name.lower() in self.my_names

    def set_my_name(self, name):
        name = (name or '').strip()
        if name == self.my_name_selected:
            return
        core.save_my_name(name)
        if not name:                        # cleared: back to the automatically found name
            name = core.my_name() or ''
        self.my_name_selected = name
        self.my_names.clear()
        self.my_ids.clear()
        if name:
            self.my_names.add(name.lower())
            local_details = [v for k, v in self.detail_cache.items() if k.startswith('local:') and v]
            for d in local_details:
                self.add_my_aliases(d)
            for d in local_details:
                self.add_my_aliases(d)
        self.apply_filter(self.list)
        self.list.viewport().update()
        self.preview_local.update()

    def _record_local_cache(self, path, gid, sec, status):
        st = self._file_stats.get(path)
        if st is None:
            try:
                sr = os.stat(path)
                st = (sr.st_size, int(sr.st_mtime))
                self._file_stats[path] = st
            except OSError:
                return
        self.local_cache[os.path.basename(path)] = {
            'size': st[0], 'mtime': st[1], 'gid': gid, 'sec': sec,
            'status': status, 'checked_at': int(time.time()),
        }
        self._local_cache_dirty = True

    def _save_local_cache(self, force=False):
        if not self._local_cache_dirty:
            return
        if not force and time.monotonic() - self._local_cache_last_save < 2.0:
            return
        core.save_local_cache(self.local_cache)
        self._local_cache_dirty = False
        self._local_cache_last_save = time.monotonic()

    def add_my_aliases(self, d):
        """Old names of yours (after a rename) are linked through the account ID."""
        players = [p for t in d.get('AllyTeams') or [] for p in core.players_of(t) if p.get('userId') and p.get('name')]
        for p in players:
            if self.is_me(p['name']):
                self.my_ids.add(p['userId'])
        for p in players:
            if p['userId'] in self.my_ids:
                self.my_names.add(p['name'].lower())

    def start_local_parse(self, path):
        key = 'local:' + path
        if self.detail_cache.get(key):
            return
        fname = os.path.basename(path)
        d = core.load_local_detail(fname)
        if d:
            core.enrich_map_info(d.get('Map'), self.map_pos)
            self.detail_cache[key] = d
            if self.preview_local.key == key:
                self.request_map_image(d)
                self.preview_local.update()
            self.update_local_item(path)
            return
        if path not in self.local_parse_pending:
            self.local_parse_pending[path] = POOL.submit(core.parse_local_replay, path, dict(self.map_pos))

    def load_list(self):
        selected = {it.data(0, ROLE).path for it in self.list.selectedItems()}
        self.list.clear()
        self.local_queue.clear()
        self.local_parse_queue.clear()
        entries = []
        try:
            with os.scandir(Paths.demos) as it_dir:
                for de in it_dir:
                    if not de.name.lower().endswith('.sdfz'):
                        continue
                    try:
                        sr = de.stat()
                        st = (sr.st_size, int(sr.st_mtime))
                    except OSError:
                        continue
                    self._file_stats[de.path] = st
                    entries.append((core.replay_file_info(de.path), de.path, de.name, st))
        except OSError:
            entries = []
        entries.sort(key=lambda r: r[0][0], reverse=True)
        now = time.time()
        for (date, mapname, ver), path, fname, (size, mtime) in entries[:150]:
            it = ReplayItem([core.fmt_human_date(date), '', mapname, '', ''])
            it.setData(0, ROLE, types.SimpleNamespace(path=path, date=date, teams=None, won=[], preset=None,
                                                      is_local_only=False))
            for c in range(5):
                it.setToolTip(c, f'Engine {ver}' if ver else '')
            self.list.addTopLevelItem(it)
            it.data(0, ROLE).stop_state = self.stop_states.get(path)
            self.started_queue.append(path)
            if path in selected:
                it.setSelected(True)
            key = 'local:' + path
            d = self.detail_cache.get(key)
            need_local_parse = False
            if d is None:
                ce = self.local_cache.get(fname)
                if ce and ce.get('size') == size and ce.get('mtime') == mtime:
                    gid, sec = ce.get('gid'), ce.get('sec') or 0
                    self.header_cache[path] = (gid, sec)
                    status = ce.get('status')
                    if status == 'ok' and gid:
                        d = self.disk_detail(gid)
                        if d:
                            self.detail_cache[key] = d
                    elif status == 'no_gid' or (
                        status == 'not_found'
                        and ((ce.get('checked_at') or 0) >= mtime + 3600 or now - (ce.get('checked_at') or 0) < 600)
                    ):
                        ld = core.load_local_detail(fname)
                        if ld:
                            core.enrich_map_info(ld.get('Map'), self.map_pos)
                            d = self.detail_cache[key] = ld
                        else:
                            need_local_parse = True
            if d:
                self.set_local_item(it, d)
            elif d is False:
                it.setText(1, 'not online')
                sec = self.header_cache.get(path, (None, 0))[1]
                if sec > 0:
                    it.setText(4, core.fmt_duration(sec))
            elif need_local_parse:
                self.local_parse_queue.append(path)
            else:
                self.local_queue.append(path)
        self.list.sort_by_date()
        self.apply_filter(self.list)

    def set_local_item(self, it, d):
        it.setText(1, core.mode_label(d))
        if d.get('durationMs'):
            it.setText(4, core.fmt_duration(d['durationMs'] / 1000))
        tip = core.format_teams(d).replace('  vs  ', '\n  vs\n')
        for c in range(5):
            it.setToolTip(c, tip)
        t = it.data(0, ROLE)
        t.teams = core.team_data(d)
        t.preset = d.get('preset')
        t.won = core.won_list(d)
        t.is_local_only = bool(d.get('_local'))
        if self.my_names:
            self.add_my_aliases(d)

    def update_local_item(self, path):
        d = self.detail_cache.get('local:' + path)
        for it in self.list.items():
            if it.data(0, ROLE).path != path:
                continue
            if d:
                self.set_local_item(it, d)
            elif d is False:
                it.setText(1, 'not online')     # offline/bot game, or not uploaded yet
                sec = self.header_cache.get(path, (None, 0))[1]
                if sec > 0:
                    it.setText(4, core.fmt_duration(sec))
            it.setHidden(not self._matches_row(self.list, it))
        self._update_local_caption()
        self.list.viewport().update()

    def _finish_header(self, path, gid, sec):
        self.header_cache[path] = (gid, sec)
        key = 'local:' + path
        if self.detail_cache.get(key) is not None:
            self.update_local_item(path)
        elif not gid:
            self._record_local_cache(path, None, sec, 'no_gid')
            self.start_local_parse(path)
        else:
            d = self.disk_detail(gid)
            if d:
                self._record_local_cache(path, gid, sec, 'ok')
                self.detail_cache[key] = d
                if self.preview_local.key == key:
                    self.request_map_image(d)
                self.update_local_item(path)
            else:
                self._record_local_cache(path, gid, sec, 'pending')
                if self.detail_downloads() >= 2 and self.preview_local.key != key:
                    self.local_queue.appendleft(path)
                else:
                    self.start_download('detail', key, f'{API}/replays/{gid}')
        if self.preview_local.key == key:
            self.preview_local.update()

    def update_local_queue(self):
        # Details saved on disk are filled in right away; file headers are read in the background.
        t0 = time.monotonic()
        while self.local_queue and time.monotonic() - t0 < 0.15:
            if self.detail_downloads() >= 2:
                return
            path = self.local_queue.popleft()
            key = 'local:' + path
            if self.detail_cache.get(key) is not None:
                self.update_local_item(path)
                continue
            hdr = self.header_cache.get(path)
            if hdr is None:
                if path in self.header_pending:
                    continue
                if len(self.header_pending) >= 4:
                    self.local_queue.appendleft(path)
                    return
                self.header_pending[path] = POOL.submit(core.replay_header_info, path)
                continue
            gid, sec = hdr
            if not gid:
                self._record_local_cache(path, None, sec, 'no_gid')
                self.start_local_parse(path)
                continue
            d = self.disk_detail(gid)
            if d:
                self._record_local_cache(path, gid, sec, 'ok')
                self.detail_cache[key] = d
                self.update_local_item(path)
                continue
            self.start_download('detail', key, f'{API}/replays/{gid}')
            return

    def local_selection(self):
        it = self.list.currentItem()
        if not it or not it.isSelected():
            sel = self.list.selectedItems()
            if not sel:
                return
            it = sel[0]
        path = it.data(0, ROLE).path
        key = 'local:' + path
        url = None
        if key not in self.detail_cache:
            if path in self.local_parse_pending:
                self.preview_local.set_key(key, None, pending=True)
                return
            hdr = self.header_cache.get(path)
            if hdr is None:
                if path not in self.header_pending:
                    self.header_pending[path] = POOL.submit(core.replay_header_info, path)
                self.preview_local.set_key(key, None, pending=True)
                return
            gid = hdr[0]
            if gid:
                d = self.disk_detail(gid)
                if d:
                    self.detail_cache[key] = d
                    self.update_local_item(path)
                else:
                    # Check if already known not_found -> parse locally right away instead of polling 404 again
                    ce = self.local_cache.get(os.path.basename(path))
                    if ce and ce.get('status') == 'not_found':
                        self.start_local_parse(path)
                        if key not in self.detail_cache:
                            self.preview_local.set_key(key, None, pending=True)
                            return
                    else:
                        url = f'{API}/replays/{gid}'
            else:
                self.start_local_parse(path)
                if key not in self.detail_cache:
                    self.preview_local.set_key(key, None, pending=True)
                    return
        self.preview_local.set_key(key, url)

    # ---------------------------------------------------------------- Search Online
    def _load_map_names(self):
        if os.path.isfile(core.MAPS_CACHE):
            with open(core.MAPS_CACHE, encoding='utf-8-sig') as fh:
                self.map_names = [l.strip() for l in fh if l.strip()]
            bases = sorted({core.map_base_name(n) for n in self.map_names})
            self.cmb_map.clear()
            self.cmb_map.addItem('(all maps)')
            self.cmb_map.addItems(bases)
            comp = QCompleter(bases, self.cmb_map)
            comp.setCaseSensitivity(Qt.CaseInsensitive)
            comp.setFilterMode(Qt.MatchContains)
            self.cmb_map.setCompleter(comp)

    def init_online(self):
        if self.online_ready:
            return
        self.online_ready = True

        def fresh(f, days):
            return os.path.isfile(f) and time.time() - os.path.getmtime(f) < days * 86400
        if not fresh(core.MAPS_CACHE, 3) and not self.maps_future:
            self.maps_future = POOL.submit(core.fetch_maps)
        self._load_map_names()
        if not self.icons:
            self.icons = {k: QPixmap(v) for k, v in core.extract_faction_icons().items()}
        # Players (large list): cached, refreshed in the background once a week
        if os.path.isfile(core.USERS_CACHE):
            with open(core.USERS_CACHE, encoding='utf-8-sig') as fh:
                self.set_users(fh.read().splitlines())
        if not fresh(core.USERS_CACHE, 7):
            self.users_future = POOL.submit(fetch_users)

    def set_users(self, names):
        names = sorted({n for n in names if n}, key=str.lower)
        self.users = names
        self.users_lower = [n.lower() for n in names]

    def resolve_name(self, name):
        """Player names are case-sensitive: look up the correct spelling in the player list."""
        name = name.strip()
        if not name or not self.users:
            return name
        i = bisect.bisect_left(self.users_lower, name.lower())
        if i < len(self.users) and self.users_lower[i] == name.lower():
            return self.users[i]
        return name

    def is_searched(self, name):
        return bool(name) and name.lower() in self.name_owner

    def set_map_positions(self, pos):
        self.map_pos = pos
        self.spot_cache.clear()
        for k, d in self.detail_cache.items():
            if k.startswith('local:') and isinstance(d, dict) and d.get('_local'):
                core.enrich_map_info(d.get('Map'), pos)
                if self.preview_local.key == k:
                    self.request_map_image(d)
        self.update_pos_combo()
        self.preview_local.update()
        self.preview_online.update()

    def update_pos_combo(self):
        """Position choice for the chosen map: 1 .. highest number of its start positions."""
        if not hasattr(self, 'cmb_pos'):
            return
        text = self.cmb_map.currentText().strip()
        top = 0
        if text and text != '(all maps)':
            for fn, e in self.map_pos.items():
                if e['name'] == text or core.map_base_name(e['name']) == text:
                    nums = core.map_spots(self.map_pos, {'fileName': fn, 'scriptName': e['name']})[1]
                    top = max([top] + nums)
        cur = self.cmb_pos.currentIndex()
        if self.cmb_pos.count() == top + 1:
            self.cmb_pos.setEnabled(top > 0)
            return
        self.cmb_pos.blockSignals(True)
        self.cmb_pos.clear()
        self.cmb_pos.addItem('Any position')
        self.cmb_pos.addItems([f'Position {i}' for i in range(1, top + 1)])
        self.cmb_pos.setCurrentIndex(cur if 0 <= cur <= top else 0)
        self.cmb_pos.setEnabled(top > 0)
        self.cmb_pos.blockSignals(False)

    def _got_real_starts(self, key, fu):
        try:
            starts = fu.result()
        except Exception:
            starts = None
        d = self.detail_cache.get(key)
        if starts is None or not isinstance(d, dict):
            return          # not readable now: shown without the refused positions
        core.apply_real_starts(d, starts)
        gid = str(d.get('id') or '')
        if key.startswith('local:'):
            core.save_local_detail(os.path.basename(key[6:]), d)
        elif re.fullmatch(r'[0-9a-f]{32}', gid):        # kept, so it is read only once
            try:
                with open(os.path.join(core.DETAIL_CACHE_DIR, gid + '.json'), 'w', encoding='utf-8') as fh:
                    json.dump(d, fh, separators=(',', ':'))
            except OSError:
                pass
        self.spot_cache.pop(key, None)
        self.preview_online.update()
        self.preview_local.update()

    def spots(self, key, d):
        """Numbered start positions of a replay: (who -> index, positions, numbers)."""
        if key not in self.real_starts and core.needs_real_starts(d):
            # a start position BAR refused: read the real ones from the start of the replay file
            self.real_starts[key] = POOL.submit(core.fetch_starts, d)
        s = self.spot_cache.get(key)
        if s is None:
            s = self.spot_cache[key] = core.replay_spots(d, self.map_pos)
        return s

    def searched_index(self, name):
        return self.name_owner.get(name.lower(), -1) if name else -1

    def add_searched_aliases(self, src):
        """Old names of searched players (after a rename) are linked through the account ID."""
        players = [p for t in src.get('AllyTeams') or [] for p in core.players_of(t) if p.get('userId')]
        new_id = False
        for p in players:
            k = self.searched_index(p.get('name'))
            if k >= 0 and p['userId'] not in self.id_owner:
                self.id_owner[p['userId']] = k
                new_id = True
        if not self.id_owner:
            return
        games = [src]
        if new_id:      # a newly learned ID can also concern games loaded before
            games += [v for k, v in self.detail_cache.items() if k.startswith('online:') and v]
        added = False
        for g in games:
            for t in g.get('AllyTeams') or []:
                for p in core.players_of(t):
                    uid, nm = p.get('userId'), p.get('name')
                    if uid and nm and uid in self.id_owner and nm.lower() not in self.name_owner:
                        self.name_owner[nm.lower()] = self.id_owner[uid]
                        added = True
        if added:
            self.results.viewport().update()
            self.preview_online.update()

    def set_result_columns(self, player_mode):
        key = f'{player_mode}/{self.searched_count}'
        if self.results.cols and self.column_layout == key:
            return
        self.column_layout = key
        self.player_mode = player_mode
        if player_mode:
            n = self.searched_count
            rw = 112 + (30 + 70 * (min(4, n) - 1) if n > 1 else 0)
            # Team mates and opponents are listed under the map, so the list only shows the result.
            self.results.set_columns([('Date', 142, 'date'), ('Mode', 132, 'mode'), ('Map', 140, 'map'),
                                      ('Result', rw, 'result'), ('Duration', 80, 'dur')], 'map')
        else:
            self.results.set_columns([('Date', 142, 'date'), ('Mode', 112, 'mode'), ('Map', 160, 'map'),
                                      ('Players (OS)', 520, 'players'), ('Duration', 80, 'dur')], 'players')

    def build_query(self):
        q = []
        for p in self.txt_player.text().split(','):
            n = self.resolve_name(p)
            if n:
                q.append('players=' + core.q(n))
        map_text = self.cmb_map.currentText().strip()
        if map_text and map_text != '(all maps)':
            matching = [m for m in self.map_names if m == map_text or core.map_base_name(m) == map_text]
            if not matching:
                matching = [m for m in self.map_names if map_text.lower() in m.lower()][:30]
            if not matching:
                matching = [map_text]
            q += ['maps=' + core.q(m) for m in matching]
        preset = MODES.get(self.cmb_mode.currentText(), '')
        if preset:
            q.append('preset=' + preset.split('-')[0])
        if self.chk_nobots.isChecked():
            q.append('hasBots=false')
        if self.chk_ended.isChecked():
            q.append('endedNormally=true')
        return '&'.join(q)

    def search(self, more):
        if self.search_future:
            if more:
                return
            self.search_cancel.set()        # a new search replaces the running one
            self.search_future = None
        self.hide_suggestions()
        if more:
            self.page += 1
        else:
            self.page = 1
            self.last_query = self.build_query()
            self.name_owner.clear()
            self.id_owner.clear()
            self.searched_count = 0
            for n in self.txt_player.text().split(','):
                n = self.resolve_name(n)
                if n and n.lower() not in self.name_owner:
                    self.name_owner[n.lower()] = self.searched_count
                    self.searched_count += 1
            self.set_result_columns(self.searched_count > 0)
            self.detail_queue.clear()
        self.size_filter = MODES.get(self.cmb_mode.currentText(), '')
        self.search_more = more
        if not more:
            spot = self.cmb_pos.currentIndex() if self.cmb_pos.isEnabled() else 0
            if spot and not self.name_owner:
                self.error('To search by start position, enter the player as well.')
                return
            self.search_spot = (spot, set(self.name_owner)) if spot else None
            self.result_note = ''
        self.search_progress = {'done': 0, 'total': 0}
        cached = {k[7:]: v for k, v in self.detail_cache.items() if k.startswith('online:') and v}
        self.search_cancel = threading.Event()
        self.searched_once = True
        if not more:
            self.results.clear()
            self.results_caption.setText('Searching…')
        self.search_future = SEARCH.submit(run_search, self.page, self.last_query, self.size_filter, cached,
                                           self.search_spot, self.map_pos, self.search_progress, self.search_cancel)
        self.btn_more.setEnabled(False)
        self.update_status()

    def finish_search(self):
        f = self.search_future
        self.search_future = None
        core.save_map_meta()
        self.update_pos_combo()             # the games just loaded may have brought the map's list
        try:
            data, full_page, page, details = f.result()
        except Exception as ex:
            self.update_status()
            self.error(f'Search failed:\n{ex}')
            return
        self.page = page
        if not self.search_more:
            self.results.clear()
            self.search_checked = 0
        ncols = len(self.results.cols)
        for d in data:
            full = details.get(d['id'])
            start = core.fmt_start(d.get('startTime'))
            dur = core.fmt_duration(d['durationMs'] / 1000) if d.get('durationMs') else ''
            mp = (d.get('Map') or {}).get('scriptName') or ''
            it = ReplayItem([core.fmt_human_date(start), '', mp] + [''] * (ncols - 4) + [dur])
            it.setData(0, ROLE, types.SimpleNamespace(id=d['id'], date=start, label=f'{mp}, {start}', teams=None,
                                                      won=[], preset=d.get('preset')))
            self.set_result_item(it, full or d, bool(full))
            if full:
                self.detail_cache['online:' + d['id']] = full
            else:
                self.detail_queue.append(d['id'])      # loaded later in the background
            self.results.addTopLevelItem(it)
        self.results.sort_by_date()
        self.btn_more.setEnabled(full_page)
        if self.search_spot:
            self.result_note = (f'   ·   position {self.search_spot[0]}   ·   '
                                f'{self.search_checked + self.search_progress["total"]} games checked')
            self.search_checked += self.search_progress['total']
        self.results_caption.setText(f'{self.results.topLevelItemCount()} results{self.result_note} '
                                     '(double-click: download and play)')
        self.apply_filter(self.results)
        self.update_status()

    def set_result_item(self, it, src, is_full):
        if is_full and self.name_owner:
            self.add_searched_aliases(src)
        teams = core.format_teams(src)
        it.setText(1, core.mode_label(src) if is_full else '')
        c = self.results.col('players')
        if c >= 0:
            it.setText(c, teams)
        tip = teams.replace('  vs  ', '\n  vs\n')
        for i in range(len(self.results.cols)):
            it.setToolTip(i, tip)
        t = it.data(0, ROLE)
        t.teams = core.team_data(src)
        if src.get('preset'):
            t.preset = src['preset']
        t.won = core.won_list(src)

    def update_detail_queue(self):
        # Details the server refused (it limits many requests in a short time) are loaded one by one later.
        if not self.detail_queue or self.detail_downloads() >= 2:
            return
        gid = self.detail_queue.popleft()
        if self.detail_cache.get('online:' + gid):
            self.update_result_item(gid)
            return
        d = self.disk_detail(gid)
        if d:
            self.detail_cache['online:' + gid] = d
            self.update_result_item(gid)
            return
        self.start_download('detail', 'online:' + gid, f'{API}/replays/{gid}')

    def update_result_item(self, gid):
        full = self.detail_cache.get('online:' + gid)
        if not full:
            return
        for it in self.results.items():
            if it.data(0, ROLE).id == gid:
                self.set_result_item(it, full, True)
        self.results.viewport().update()

    def online_selection(self):
        it = self.results.currentItem()
        if not it or not it.isSelected():
            sel = self.results.selectedItems()
            if not sel:
                return
            it = sel[0]
        gid = it.data(0, ROLE).id
        self.preview_online.set_key('online:' + gid, f'{API}/replays/{gid}')

    # ---------------------------------------------------------------- player menu
    def player_menu(self, widget, name, uid, pos):
        m = QMenu(widget)
        h = m.addAction(name)
        h.setEnabled(False)
        m.addSeparator()
        a = m.addAction('Open player profile (server4.beyondallreason.info)')
        a.setEnabled(bool(uid))
        a.triggered.connect(lambda: QDesktopServices.openUrl(QUrl(core.PROFILE_URL + str(uid))))
        m.addAction(f'Find replays of {name}').triggered.connect(lambda: self.find_player(name, False))
        cur = self.txt_player.text().strip()
        if cur and name.lower() not in [s.strip().lower() for s in cur.split(',')]:
            m.addAction(f'Find replays of {name} together with {cur}').triggered.connect(
                lambda: self.find_player(name, True))
        m.addSeparator()
        m.addAction(f'Set {name} as my player name').triggered.connect(lambda: self.set_my_name(name))
        m.addAction('Copy name').triggered.connect(lambda: QGuiApplication.clipboard().setText(name))
        m.exec(widget.mapToGlobal(pos))

    def find_player(self, name, add):
        cur = self.txt_player.text().strip().rstrip(',')
        already = name.lower() in [s.strip().lower() for s in cur.split(',')]
        if add and cur and not already:
            self.txt_player.setText(f'{cur}, {name}')
        elif not (add and cur):
            self.txt_player.setText(name)
        self.hide_suggestions()
        self.show_page('online')
        self.search(False)

    # ---------------------------------------------------------------- name suggestions
    def name_segment(self):
        t = self.txt_player.text()
        i = t.rfind(',')
        return t[:i + 1], t[i + 1:].strip()

    def hide_suggestions(self):
        self.sugg.hide()

    def update_suggestions(self):
        seg = self.name_segment()[1]
        if not self.users or not seg or not self.txt_player.hasFocus():
            self.hide_suggestions()
            return
        low = seg.lower()
        i = bisect.bisect_left(self.users_lower, low)
        hits = []
        while i < len(self.users) and len(hits) < 12 and self.users_lower[i].startswith(low):
            hits.append(self.users[i])
            i += 1
        if not hits or (len(hits) == 1 and hits[0] == seg):
            self.hide_suggestions()
            return
        self.sugg.clear()
        self.sugg.addItems(hits)
        pos = self.txt_player.mapTo(self.centralWidget(), QPoint(0, self.txt_player.height()))
        rh = self.sugg.sizeHintForRow(0)
        self.sugg.setGeometry(pos.x(), pos.y(), self.txt_player.width(), len(hits) * rh + 4)
        self.sugg.show()
        self.sugg.raise_()

    def select_suggestion(self, name=None):
        if not self.sugg.isVisible():
            return
        if name is None:
            cur = self.sugg.currentItem()
            name = cur.text() if cur and cur.isSelected() else self.sugg.item(0).text()
        before = self.name_segment()[0]
        self.txt_player.setText(f'{before.rstrip()} {name}' if before else name)
        self.txt_player.setCursorPosition(len(self.txt_player.text()))
        self.hide_suggestions()
        self.txt_player.setFocus()

    def eventFilter(self, obj, e):
        if obj is self.txt_player:
            if e.type() == QEvent.KeyPress and self.sugg.isVisible():
                k = e.key()
                n = self.sugg.count()
                r = self.sugg.currentRow() if self.sugg.currentItem() and self.sugg.currentItem().isSelected() else -1
                if k == Qt.Key_Down:
                    self.sugg.setCurrentRow(min(n - 1, r + 1))
                    return True
                if k == Qt.Key_Up:
                    if r <= 0:
                        self.sugg.clearSelection()
                        self.sugg.setCurrentRow(-1)
                    else:
                        self.sugg.setCurrentRow(r - 1)
                    return True
                if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
                    self.select_suggestion()
                    return True
                if k == Qt.Key_Escape:
                    self.hide_suggestions()
                    return True
            elif e.type() == QEvent.FocusOut:
                if not self.sugg.geometry().contains(self.centralWidget().mapFromGlobal(self.cursor().pos())):
                    self.hide_suggestions()
        return super().eventFilter(obj, e)


# ---------------------------------------------------------------- background jobs
def fetch_users():
    raw = core.http_get(f'{API}/cached-users', timeout=120).decode('utf-8')
    names = [json.loads('"' + m + '"') for m in re.findall(r'"username":"((?:[^"\\]|\\.)*)"', raw)]
    with open(core.USERS_CACHE, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(names) + '\n')
    return names


def _search_page(page, query, size_filter):
    r = core.http_json(f'{API}/replays?page={page}&limit=50' + (f'&{query}' if query else ''))
    rows = r.get('data') or []
    full_page = len(rows) >= 50
    if size_filter == 'team-small':
        rows = [x for x in rows if core.team_size(x) <= 5]
    elif size_filter == 'team-large':
        rows = [x for x in rows if core.team_size(x) >= 6]
    return rows, full_page


def _load_details(ids, cached, progress=None, retry=False, cancel=None):
    """Full details of replays: memory, disk cache, else downloaded in parallel (and kept on disk)."""
    details, missing = {}, []
    for gid in ids:
        d = cached.get(gid) or MainWindow.disk_detail(gid)
        if d:
            details[gid] = d
        else:
            missing.append(gid)
    if progress is not None:
        progress['done'] += len(details)

    def one(gid):
        raw = core.http_get(f'{API}/replays/{gid}')
        d = json.loads(raw.decode('utf-8'))
        try:
            os.makedirs(core.DETAIL_CACHE_DIR, exist_ok=True)
            with open(os.path.join(core.DETAIL_CACHE_DIR, gid + '.json'), 'wb') as fh:
                fh.write(raw)
        except OSError:
            pass
        core.record_meta(d)
        return d
    failed = []
    if missing:
        with ThreadPoolExecutor(16) as ex:
            futs = {gid: ex.submit(one, gid) for gid in missing}
            for gid, fu in futs.items():
                try:
                    details[gid] = fu.result(timeout=30)
                except Exception:
                    failed.append(gid)  # loaded later one by one (the server limits many requests in a short time)
                if progress is not None:
                    progress['done'] += 1
    if retry:       # the position check needs them now: try again slowly
        for gid in failed:
            for _ in range(2):
                if cancel is not None and cancel.is_set():
                    return details
                time.sleep(1.5)
                try:
                    details[gid] = one(gid)
                    break
                except Exception:
                    pass
    return details


def _on_spot(d, spot, names, ids, map_pos):
    """Whether a searched player (by name, or by account ID for games under an old name) started on
    the numbered position spot."""
    got, _pos, nums = core.replay_spots(d, map_pos)
    uid = {core.player_key(p): p.get('userId') for t in d.get('AllyTeams') or [] for p in core.players_of(t)}
    return any(nums[i] == spot and (k.lower() in names or uid.get(k) in ids) for k, i in got.items())


def _searched_ids(details, names):
    """Account IDs of the searched players: the server also finds their games under former names."""
    return {p['userId'] for d in details for t in d.get('AllyTeams') or [] for p in core.players_of(t)
            if p.get('userId') and str(p.get('name') or '').lower() in names}


def run_search(page, query, size_filter, cached, spot=None, map_pos=None, progress=None, cancel=None):
    """Search pages (small/large team games: filtered by team size, so more pages are fetched), then the
    full details (OS ratings, mode) of the results in parallel.
    spot = (position number, searched names): only games where a searched player started on that numbered
    position. The server can't filter that, so pages are checked one by one until enough games are found."""
    data, details, fetched = [], {}, 0
    checked = []                # (row, detail) of every game looked at in position mode
    while True:
        if cancel is not None and cancel.is_set():
            return [], False, page, {}
        rows, full_page = _search_page(page, query, size_filter)
        fetched += 1
        if spot:
            progress['total'] += len(rows)
            det = _load_details([x['id'] for x in rows], cached, progress, retry=True, cancel=cancel)
            checked += [(x, det[x['id']]) for x in rows if det.get(x['id'])]
            ids = _searched_ids([d for _x, d in checked], spot[1])
            hits = [(x, d) for x, d in checked if _on_spot(d, spot[0], spot[1], ids, map_pos)]
            data = [x for x, _d in hits]
            details = {x['id']: d for x, d in hits}
            if not full_page or len(data) >= 20 or fetched >= 10:
                break
        else:
            data += rows
            if not full_page or len(data) >= 30 or fetched >= 5:
                break
        page += 1
    if not spot:
        details = _load_details([x['id'] for x in data], cached)
    return data, full_page, page, details


def run(files):
    app = QApplication.instance()
    win = MainWindow(files)
    geo = QGuiApplication.primaryScreen().availableGeometry()
    win.resize(min(1480, geo.width() - 40), min(780, geo.height() - 40))
    win.setMinimumSize(680, 480)
    win.show()
    return app.exec()


def setup_app():
    if core.IS_WIN:
        # Own taskbar entry with our logo (otherwise it can show Python's icon when run from source)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('PRO.ReplayPlayer')
        except Exception:
            pass
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(core.APP_NAME)
    ico = core.resource_path('icon.png')
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))
    app.setStyle('Fusion')
    pal = QPalette()
    for role, c in ((QPalette.Window, BG), (QPalette.WindowText, FG), (QPalette.Base, INPUT),
                    (QPalette.AlternateBase, PANEL), (QPalette.Text, FG), (QPalette.Button, PANEL),
                    (QPalette.ButtonText, FG), (QPalette.Highlight, SEL), (QPalette.HighlightedText, FG),
                    (QPalette.ToolTipBase, PANEL), (QPalette.ToolTipText, FG)):
        pal.setColor(role, c)
    app.setPalette(pal)
    if core.IS_WIN:
        app.setFont(QFont('Segoe UI', 10))
    # Small chevron for the dropdowns (the style sheet needs it as an image file)
    arrow = os.path.join(core.APP_DIR, 'arrow.png')
    pm = QPixmap(20, 20)
    pm.fill(Qt.transparent)
    ap = QPainter(pm)
    ap.setRenderHint(QPainter.Antialiasing)
    ap.setPen(QPen(MUTED, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    ap.drawPolyline([QPoint(5, 8), QPoint(10, 13), QPoint(15, 8)])
    ap.end()
    pm.save(arrow)
    app.setStyleSheet(STYLE + 'QComboBox::down-arrow { image: url("%s"); width: 12px; height: 12px; }'
                      % arrow.replace('\\', '/'))
    return app
