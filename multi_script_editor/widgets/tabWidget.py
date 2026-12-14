import os
import re

import multi_script_editor.vendor.Qt

from multi_script_editor import vendor
from multi_script_editor.vendor.Qt.QtCore import QEvent, QLineF, QRectF, QSize, Qt, QTimer, Signal
from multi_script_editor.vendor.Qt.QtGui import (
    QColor,
    QCursor,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QTextCursor,
)

from multi_script_editor.vendor.Qt.QtWidgets import (
    QAction,
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QShortcut,
    QTabBar,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QFileDialog,
)
from multi_script_editor.core.file_utils import (
    read_file_text,
    read_file_text_with_info,
    write_file_text_atomic,
)
from multi_script_editor.core.git_manager import GitManager
from multi_script_editor.core.diff_manager import DiffManager
from multi_script_editor.icons import icons
from multi_script_editor.widgets import inputWidget, numBarWidget
from multi_script_editor.widgets.breadcrumbsWidget import BreadcrumbBar
from multi_script_editor.widgets.git_dialogs import GitCommitDialog, GitHistoryDialog
from multi_script_editor.widgets.message_box_utils import enable_message_box_keyboard_navigation
from multi_script_editor.widgets.pythonSyntax import design


_FILTERED_EVENT_TYPES = frozenset((
    QEvent.ShortcutOverride,
    QEvent.KeyPress,
    QEvent.KeyRelease,
    QEvent.FocusOut,
    QEvent.MouseButtonPress,
    QEvent.MouseButtonRelease,
    QEvent.MouseButtonDblClick,
    QEvent.WindowDeactivate,
    QEvent.ApplicationDeactivate,
))


class TabCloseButton(QPushButton):
    """
    Custom close button for editor tabs.
    Displays Git status code (e.g. 'M', 'U', 'A') when in Git repo and modified,
    dirty circle dot when unsaved, and close icon ('x') on hover.
    """
    def __init__(self, parent=None, colors=None):
        super(TabCloseButton, self).__init__(parent)
        self.setObjectName("CustomCloseBtn")
        self._right_spacing = 4 if vendor.Qt.IsPySide6 else 0
        self.setFixedSize(16 + self._right_spacing, 16)
        self.setMouseTracking(True)
        self._git_status_code = ""
        self._is_dirty = False
        self._is_selected = False
        self._quick_index = None
        self._quick_index_font = None
        self._quick_index_color = None
        self._colors = colors or {}
        self._close_icon = None
        self._close_icon_grey = None
        self._load_icons()

    def _load_icons(self):
        try:
            p1 = icons.get('close_tab')
            p2 = icons.get('close_tab_grey')
            if p1 and os.path.exists(p1):
                self._close_icon = QIcon(p1)
            if p2 and os.path.exists(p2):
                self._close_icon_grey = QIcon(p2)
        except Exception:
            pass

    def set_colors(self, colors):
        self._colors = colors or {}
        self.update()

    def set_git_status_code(self, status_code):
        if self._git_status_code != status_code:
            self._git_status_code = status_code
            self.update()

    def set_dirty(self, state):
        if self._is_dirty != state:
            self._is_dirty = state
            self.update()

    def set_selected(self, state):
        if self._is_selected != state:
            self._is_selected = state
            self.update()

    def set_quick_index(self, index, font=None, color=None):
        self._quick_index = index
        self._quick_index_font = font
        self._quick_index_color = color
        self.update()

    def enterEvent(self, event):
        super(TabCloseButton, self).enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super(TabCloseButton, self).leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        content_rect = self.rect().adjusted(
            0,
            0,
            -self._right_spacing,
            0,
        )

        is_hovered = self.underMouse()
        has_git = bool(self._git_status_code and self._git_status_code != 'CLEAN')

        if self._quick_index is not None:
            text_color = self._quick_index_color
            if text_color is None:
                text_color = self._colors.get(
                    'line_number',
                    self._colors.get(
                        'tab_selected_text',
                        [200, 200, 200],
                    ),
                )
            if isinstance(text_color, (list, tuple)):
                text_color = QColor(*text_color)
            elif not isinstance(text_color, QColor):
                text_color = QColor(text_color)
            painter.setPen(text_color)
            font = self._quick_index_font or painter.font()
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(
                content_rect,
                Qt.AlignCenter,
                str(self._quick_index),
            )
        elif is_hovered:
            bg_color = QColor(*self._colors.get('background', [60, 60, 60])) if isinstance(self._colors.get('background'), list) else QColor(60, 60, 60)
            if bg_color.isValid():
                painter.setPen(Qt.NoPen)
                painter.setBrush(bg_color)
                painter.drawRoundedRect(content_rect, 3, 3)

            icon = self._close_icon or self._close_icon_grey
            if icon and not icon.isNull():
                icon.paint(painter, content_rect)
            else:
                painter.setPen(QColor(200, 200, 200))
                font = painter.font()
                font.setBold(True)
                font.setPointSize(10)
                painter.setFont(font)
                painter.drawText(content_rect, Qt.AlignCenter, "×")
        elif has_git:
            code = self._git_status_code
            if 'U' in code or 'A' in code:
                text_color = QColor('#73c991')
            elif 'M' in code or 'S' in code:
                text_color = QColor('#e2c08d')
            elif 'D' in code:
                text_color = QColor('#e06c75')
            else:
                text_color = QColor('#888888')

            painter.setPen(text_color)
            font = painter.font()
            font.setBold(True)
            font.setPointSize(9)
            painter.setFont(font)
            painter.drawText(content_rect, Qt.AlignCenter, code)
        elif self._is_dirty:
            dirty_color = self._colors.get('tab_selected_text', self._colors.get('window', [200, 200, 200]))
            if isinstance(dirty_color, (list, tuple)):
                painter.setBrush(QColor(*dirty_color))
            elif isinstance(dirty_color, QColor):
                painter.setBrush(dirty_color)
            elif isinstance(dirty_color, str):
                painter.setBrush(QColor(dirty_color))
            else:
                painter.setBrush(QColor(200, 200, 200))
            painter.setPen(Qt.NoPen)
            r = min(content_rect.width(), content_rect.height()) / 4.0
            cx = content_rect.x() + content_rect.width() / 2.0
            cy = content_rect.y() + content_rect.height() / 2.0
            painter.drawEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))
        else:
            if self._is_selected:
                icon = self._close_icon or self._close_icon_grey
            else:
                icon = self._close_icon_grey or self._close_icon

            if icon and not icon.isNull():
                icon.paint(painter, content_rect)
            else:
                painter.setPen(QColor(150, 150, 150) if not self._is_selected else QColor(220, 220, 220))
                font = painter.font()
                font.setBold(True)
                font.setPointSize(10)
                painter.setFont(font)
                painter.drawText(content_rect, Qt.AlignCenter, "×")
        painter.end()


class tabWidgetClass(QTabWidget):
    execute_selected_requested = Signal()

    def __init__(self, parent=None):
        super(tabWidgetClass, self).__init__(parent)
        self._dedicated_output_icon_cache = {}
        self._maya_tab_icon_cache = None
        self._combined_tab_icon_cache = {}
        self._current_tab_colors = None
        self.setIconSize(QSize(32, 16))
        self.apply_tab_style()
        # variables
        self.p = parent
        self.lastSearch = [0, None]
        self._ctrl_pressed = False
        self._mru_tabs = []
        self._selected_close_button = None
        self._current_editor = None
        # ui
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setAcceptDrops(True)
        # Ensure scroll buttons are shown instead of squeezing tabs when they exceed the width
        self.setUsesScrollButtons(True)
        self.tabBar().setExpanding(False)
        self.tabBar().setElideMode(Qt.ElideNone)
        self.tabCloseRequested.connect(self.closeTab)
        self.currentChanged.connect(self.update_custom_close_buttons)
        self.tabBar().setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabBar().customContextMenuRequested.connect(self.openMenu)
        # Corner Widget Layout
        self.corner_widget = QWidget(self)
        self.corner_layout = QHBoxLayout(self.corner_widget)
        self.corner_layout.setContentsMargins(0, 0, 10, 0)
        self.corner_layout.setSpacing(2)

        self.toggleExplorer_btn = QToolButton(self.corner_widget)
        self.toggleExplorer_btn.setMaximumWidth(30)
        self.toggleExplorer_btn.setCursor(Qt.ArrowCursor)
        self.toggleExplorer_btn.setIcon(QIcon(icons.get('explorer_panel', icons.get('open', ''))))
        self.toggleExplorer_btn.setIconSize(QSize(24, 24))
        self.toggleExplorer_btn.setToolTip("Toggle Explorer")
        self.toggleExplorer_btn.setStatusTip("Show or hide the file explorer panel")
        self.toggleExplorer_btn.setCheckable(True)
        self.toggleExplorer_btn.toggled.connect(self.toggle_explorer)

        newTabButton = QToolButton(self.corner_widget)
        self.new_tab_button = newTabButton
        newTabButton.setMaximumWidth(30)
        newTabButton.setCursor(Qt.ArrowCursor)
        newTabButton.setIcon(QIcon(icons['add_tab']))
        newTabButton.setIconSize(QSize(24, 24))
        newTabButton.clicked.connect(lambda checked=False: self.addNewTab())
        newTabButton.setToolTip("New Tab (Ctrl+T)")
        newTabButton.setStatusTip("Open a new empty editor tab")
        newTabButton.setShortcut('Ctrl+T')

        self.corner_layout.addWidget(self.toggleExplorer_btn)
        self.corner_layout.addWidget(newTabButton)
        self.setCornerWidget(self.corner_widget, Qt.TopLeftCorner)

        if hasattr(self.p, 'toolBar'):
            self.right_corner_widget = QWidget(self)
            self.right_corner_layout = QHBoxLayout(self.right_corner_widget)
            self.right_corner_layout.setContentsMargins(15, 0, 0, 0)
            self.right_corner_layout.setSpacing(0)
            self.right_corner_layout.addWidget(self.p.toolBar)
            self.setCornerWidget(self.right_corner_widget, Qt.TopRightCorner)

        self.desk = None

        # We will render whitespace initially based on presenter, but for now we default to False
        # and wait for apply_settings to trigger it.

        # connects
        shortcut_parent = parent if isinstance(parent, QWidget) else self
        self._tab_shortcuts = []

        def _add_tab_shortcut(sequence, callback):
            sc = QShortcut(QKeySequence(sequence), shortcut_parent, callback)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            self._tab_shortcuts.append(sc)
            return sc

        _add_tab_shortcut("Ctrl+W", self.close_current_tab)
        _add_tab_shortcut("Alt+R", self.renameTab)
        _add_tab_shortcut("Alt+Shift+C", self.copyFilePath)
        self.reload_file_shortcut = _add_tab_shortcut(
            "Ctrl+Alt+Shift+L",
            self.reloadFile,
        )
        self.dedicated_output_shortcut = _add_tab_shortcut(
            "Alt+Shift+D",
            self.toggle_current_tab_dedicated_output,
        )

        for i in range(1, 10):
            _add_tab_shortcut(
                "Ctrl+%d" % i,
                lambda i=i: self.switch_to_tab_index(i - 1),
            )

        self.currentChanged.connect(self.onTabChanged)
        self.tabBarClicked.connect(self._schedule_editor_focus_after_tab_click)
        self.tabBarDoubleClicked.connect(self.on_tab_bar_double_clicked)
        self._app_event_filter_installed = False
        self._pending_close_tab_timer = QTimer(self)
        self._pending_close_tab_timer.setSingleShot(True)
        self._pending_close_tab_timer.timeout.connect(self._run_deferred_close_current_tab)
        if parent is None or not getattr(parent, '_startup_in_progress', False):
            self._install_app_event_filter()

    def _install_app_event_filter(self):
        if getattr(self, '_app_event_filter_installed', False):
            return
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._app_event_filter_installed = True

    def _remove_app_event_filter(self):
        if not getattr(self, '_app_event_filter_installed', False):
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._app_event_filter_installed = False

    def showEvent(self, event):
        self._install_app_event_filter()
        super(tabWidgetClass, self).showEvent(event)

    def closeEvent(self, event):
        self._pending_close_tab_timer.stop()
        self._remove_app_event_filter()
        super(tabWidgetClass, self).closeEvent(event)

    def on_tab_bar_double_clicked(self, index):
        if index >= 0:
            self.renameTab(index)

    def _editor_root_widget(self):
        return self.p if isinstance(self.p, QWidget) else self

    def _is_widget_inside_editor(self, widget):
        root = self._editor_root_widget()
        if not isinstance(widget, QWidget):
            return False
        if widget is root or root.isAncestorOf(widget):
            return True
        popup = getattr(self.p, 'generic_symbol_widget', None) if self.p is not None else None
        if popup is not None and popup.isVisible():
            return widget is popup or popup.isAncestorOf(widget)
        return False

    def _has_editor_focus(self):
        root = self._editor_root_widget()
        if not root.isVisible() or not self.isVisible():
            return False
        return self._is_widget_inside_editor(QApplication.focusWidget())

    def _is_event_inside_editor(self, obj):
        root = self._editor_root_widget()
        if not root.isVisible() or not self.isVisible():
            return False
        if isinstance(obj, QWidget):
            if not self._is_widget_inside_editor(obj):
                return False
            focus_widget = QApplication.focusWidget()
            if focus_widget is not None and not self._is_widget_inside_editor(focus_widget):
                return False
            return True
        # Non-QWidget targets (such as QWidgetWindow) receive KeyPress before the focused QWidget.
        return self._is_widget_inside_editor(QApplication.focusWidget())

    def _handle_editor_shortcut_event(self, obj, event):
        """Claim Ctrl+Tab and Ctrl+W before host ApplicationShortcuts while focused."""
        if getattr(self.p, '_isolated', False):
            return False
        if not (hasattr(event, 'key') and hasattr(event, 'modifiers')):
            return False
        mods = event.modifiers()
        if not (mods & Qt.ControlModifier) or (mods & (Qt.AltModifier | Qt.MetaModifier)):
            return False
        key = event.key()
        if key not in (Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_W):
            return False
        if not self._is_event_inside_editor(obj):
            return False

        popup = getattr(self.p, 'generic_symbol_widget', None) if self.p is not None else None
        popup_visible = bool(popup is not None and popup.isVisible())
        if key == Qt.Key_W:
            if popup_visible or (mods & Qt.ShiftModifier):
                return False
            if event.type() == QEvent.ShortcutOverride:
                event.accept()
                return True
            if event.isAutoRepeat():
                event.accept()
                return True
            if self._ctrl_pressed:
                self._ctrl_pressed = False
                self.show_tab_numbers(False)
            if not self._pending_close_tab_timer.isActive():
                self._pending_close_tab_timer.start(0)
            event.accept()
            return True

        if not popup_visible and ((mods & Qt.ShiftModifier) or key != Qt.Key_Tab):
            return False

        if event.type() == QEvent.ShortcutOverride:
            event.accept()
            return True

        if popup_visible:
            if key == Qt.Key_Backtab or (mods & Qt.ShiftModifier):
                popup.navigate_prev(wrap=True)
            else:
                popup.navigate_next(wrap=True)
            event.accept()
            return True

        if self.p is not None and hasattr(self.p, 'showOpenTabs'):
            self.p.showOpenTabs()
            event.accept()
            return True
        return False

    def eventFilter(self, obj, event):
        event_type = event.type()
        if event_type not in _FILTERED_EVENT_TYPES:
            return False

        if (
            event_type == QEvent.KeyPress
            and obj == getattr(self, '_rename_edit', None)
            and hasattr(event, 'key')
            and event.key() == Qt.Key_Escape
        ):
            self.finishRename(commit=False)
            return True

        if (
            event_type == QEvent.MouseButtonDblClick
            and hasattr(event, 'button')
            and event.button() == Qt.LeftButton
            and obj is self.tabBar()
        ):
            pos = (
                event.position().toPoint()
                if hasattr(event, 'position')
                else event.pos()
            )
            index = self.tabBar().tabAt(pos)
            if index >= 0:
                QTimer.singleShot(0, lambda i=index: self.renameTab(i))
                return True

        if event_type in (
            QEvent.MouseButtonPress,
            QEvent.MouseButtonRelease,
            QEvent.MouseButtonDblClick,
        ) and hasattr(event, 'button') and event.button() == Qt.MiddleButton:
            if getattr(self, '_rename_edit', None):
                return True
            # Check if click is on the tab bar or one of its children
            p = obj
            is_tabbar_click = False
            while p:
                if p == self.tabBar():
                    is_tabbar_click = True
                    break
                p = p.parent()
            if is_tabbar_click:
                if event_type == QEvent.MouseButtonPress:
                    event_pos = (
                        event.position().toPoint()
                        if hasattr(event, 'position')
                        else event.pos()
                    )
                    pos = self.tabBar().mapFrom(obj, event_pos)
                    index = self.tabBar().tabAt(pos)
                    if index >= 0:
                        QTimer.singleShot(
                            0,
                            lambda i=index: self.closeTab(i),
                        )
                return True

        if event_type not in (
            QEvent.ShortcutOverride,
            QEvent.KeyPress,
            QEvent.KeyRelease,
            QEvent.FocusOut,
            QEvent.WindowDeactivate,
            QEvent.ApplicationDeactivate,
        ):
            return False

        if event_type in (QEvent.ShortcutOverride, QEvent.KeyPress):
            if self._handle_editor_shortcut_event(obj, event):
                return True

        if event_type == QEvent.KeyPress:
            if not self._is_event_inside_editor(obj) or not hasattr(event, 'key'):
                return False
            key = event.key()
            if key == Qt.Key_Control and not self._ctrl_pressed:
                quick_tab_switching = True
                if hasattr(self.p, 'quickTabSwitching_act'):
                    try:
                        quick_tab_switching = self.p.quickTabSwitching_act.isChecked()
                    except RuntimeError:
                        quick_tab_switching = False
                if quick_tab_switching:
                    self._ctrl_pressed = True
                    self.show_tab_numbers(True)
            elif (
                key in (Qt.Key_PageUp, Qt.Key_PageDown)
                and hasattr(event, 'modifiers')
                and (event.modifiers() & Qt.ControlModifier)
            ):
                previous_index = self.currentIndex()
                QTimer.singleShot(
                    0,
                    lambda index=previous_index: (
                        self._focus_editor_after_keyboard_tab_change(index)
                    ),
                )
        elif event_type == QEvent.KeyRelease:
            if hasattr(event, 'key') and event.key() == Qt.Key_Control and self._ctrl_pressed:
                self._ctrl_pressed = False
                self.show_tab_numbers(False)
        elif event_type == QEvent.FocusOut:
            if self._ctrl_pressed and not self._has_editor_focus():
                self._ctrl_pressed = False
                self.show_tab_numbers(False)
        elif event_type == QEvent.WindowDeactivate:
            if self._ctrl_pressed and (
                obj is self._editor_root_widget().window()
                or not self._has_editor_focus()
            ):
                self._ctrl_pressed = False
                self.show_tab_numbers(False)
        else:
            if self._ctrl_pressed:
                self._ctrl_pressed = False
                self.show_tab_numbers(False)
        return False

    def _focus_editor_after_keyboard_tab_change(self, previous_index):
        if self.currentIndex() == previous_index:
            return
        self._focus_current_editor()

    def _schedule_editor_focus_after_tab_click(self, index):
        QTimer.singleShot(
            0,
            lambda clicked_index=index: (
                self._focus_editor_after_tab_click(clicked_index)
            ),
        )

    def _focus_editor_after_tab_click(self, index):
        if self.currentIndex() != index:
            return
        self._focus_current_editor()

    def _focus_current_editor(self):
        current_widget = self.currentWidget()
        edit = getattr(current_widget, 'edit', None)
        if edit is not None:
            edit.setFocus()

    def get_line_num_font_and_color(self, edit):
        font = edit.font()
        pt_size = font.pointSizeF()
        if pt_size > 0:
            if hasattr(edit, '_line_num_size_cache') and edit._line_num_size_cache is not None:
                font.setPointSizeF(float(edit._line_num_size_cache))
            else:
                font.setPointSizeF(max(1.0, pt_size * 0.8))
        else:
            px_size = font.pixelSize()
            if px_size > 0:
                if hasattr(edit, '_line_num_size_cache') and edit._line_num_size_cache is not None:
                    font.setPixelSize(edit._line_num_size_cache)
                else:
                    font.setPixelSize(max(1, int(px_size * 0.8)))

        color = None
        if hasattr(edit, '_line_num_text_cache') and edit._line_num_text_cache:
            color = QColor.fromRgb(*edit._line_num_text_cache)

        return font, color

    def show_tab_numbers(self, show):
        for i in range(min(self.count(), 9)):
            button = self.tabBar().tabButton(i, QTabBar.RightSide)
            if isinstance(button, TabCloseButton):
                font = None
                color = None
                tab_widget = self.widget(i)
                if show and tab_widget and hasattr(tab_widget, 'edit'):
                    font, color = self.get_line_num_font_and_color(
                        tab_widget.edit
                    )
                button.set_quick_index(
                    i + 1 if show else None,
                    font,
                    color,
                )

    def toggle_explorer(self, state):
        if hasattr(self.p, 'toggleExplorer'):
            self.p.toggleExplorer(state)

    def onTabChanged(self, index):
        container = self.widget(index) if index >= 0 else None
        edit = getattr(container, 'edit', None)
        previous_editor = self._current_editor
        if previous_editor is not None and previous_editor is not edit:
            try:
                completer = getattr(previous_editor, 'completer', None)
                if completer is not None:
                    completer.hideMe()
            except RuntimeError:
                pass
        self._current_editor = edit

        if index >= 0:
            self.git_status_for_tab(index)
            if hasattr(self, '_mru_tabs'):
                if container in self._mru_tabs:
                    self._mru_tabs.remove(container)
                self._mru_tabs.insert(0, container)

            if edit is not None:
                if hasattr(edit, 'needs_loading_file') or hasattr(edit, 'needs_loading_text'):
                    text = ""
                    file_path = getattr(edit, 'needs_loading_file', None)
                    modified = bool(
                        getattr(edit, 'needs_loading_modified', False)
                    )
                    if file_path and not modified and (
                        os.path.exists(file_path) or hasattr(edit, '_read_error_read_only')
                    ):
                        try:
                            text, used_replacement = read_file_text_with_info(file_path)
                        except OSError as e:
                            if not hasattr(edit, '_read_error_read_only'):
                                edit._read_error_read_only = edit.isReadOnly()
                            edit.setReadOnly(True)
                            if hasattr(self.p, 'out'):
                                self.p.out.showMessage('Error opening file: %s (%s)' % (file_path, e))
                            return
                        if hasattr(edit, '_read_error_read_only'):
                            edit.setReadOnly(edit._read_error_read_only)
                            delattr(edit, '_read_error_read_only')
                        container._encoding_lossy = used_replacement
                        try:
                            container._loaded_mtime = os.path.getmtime(file_path)
                        except OSError:
                            pass
                        if not text:
                            text = getattr(edit, 'needs_loading_text', "") or ""
                    else:
                        text = getattr(edit, 'needs_loading_text', "") or ""

                    if text or modified:
                        edit.addText(text)
                        # Restore line and column once text is loaded
                        if hasattr(edit, 'needs_loading_line'):
                            line_num = edit.needs_loading_line
                            column_num = getattr(edit, 'needs_loading_column', 0)
                            delattr(edit, 'needs_loading_line')
                            if hasattr(edit, 'needs_loading_column'):
                                delattr(edit, 'needs_loading_column')
                            if line_num > 1 or column_num > 0:
                                block = edit.document().findBlockByNumber(line_num - 1)
                                if block.isValid():
                                    cursor = edit.textCursor()
                                    col = min(column_num, max(0, block.length() - 1))
                                    cursor.setPosition(block.position() + col)
                                    edit.setTextCursor(cursor)
                                    if hasattr(edit, 'highlight_current_line'):
                                        edit.highlight_current_line()
                                else:
                                    edit.moveCursor(QTextCursor.Start)
                                    edit.highlight_current_line()
                            else:
                                edit.moveCursor(QTextCursor.Start)
                                edit.highlight_current_line()
                        else:
                            edit.moveCursor(QTextCursor.Start)
                            edit.highlight_current_line()

                        # Restore scroll once text is loaded
                        if hasattr(edit, 'needs_loading_scroll_v'):
                            scroll_v = edit.needs_loading_scroll_v
                            delattr(edit, 'needs_loading_scroll_v')
                            edit.verticalScrollBar().setValue(scroll_v)

                        edit.document().clearUndoRedoStacks()
                        edit.document().setModified(modified)
                        if hasattr(edit, 'needs_loading_folds') and edit.needs_loading_folds:
                            if hasattr(edit, 'set_folded_blocks'):
                                edit.set_folded_blocks(edit.needs_loading_folds)
                            delattr(edit, 'needs_loading_folds')
                    else:
                        if hasattr(edit, 'needs_loading_line'):
                            delattr(edit, 'needs_loading_line')
                        if hasattr(edit, 'needs_loading_column'):
                            delattr(edit, 'needs_loading_column')
                        if hasattr(edit, 'needs_loading_scroll_v'):
                            delattr(edit, 'needs_loading_scroll_v')
                        if hasattr(edit, 'needs_loading_folds'):
                            delattr(edit, 'needs_loading_folds')
                        edit.moveCursor(QTextCursor.Start)
                        edit.highlight_current_line()

                    # Restore bookmarks once text is loaded
                    if hasattr(edit, 'set_bookmarks') and hasattr(edit, 'needs_loading_bookmarks'):
                        if edit.needs_loading_bookmarks:
                            edit.set_bookmarks(edit.needs_loading_bookmarks)
                        delattr(edit, 'needs_loading_bookmarks')

                    if hasattr(edit, 'needs_loading_folds'):
                        delattr(edit, 'needs_loading_folds')

                    if hasattr(edit, 'needs_loading_file'):
                        delattr(edit, 'needs_loading_file')
                    if hasattr(edit, 'needs_loading_text'):
                        delattr(edit, 'needs_loading_text')
                    if hasattr(edit, 'needs_loading_modified'):
                        delattr(edit, 'needs_loading_modified')
                    edit.restore_file_state(getattr(edit.parent(), 'file_path', None))

                if (not hasattr(edit, 'needs_loading_file')
                        and not edit.document().isModified()):
                    edit.restore_file_state(getattr(container, 'file_path', None))
                syntax_action = getattr(self.p, 'syntaxCheck_act', None)
                if (
                    syntax_action is None
                    or syntax_action.isChecked()
                ):
                    lint_timer = getattr(edit, '_lint_timer', None)
                    if lint_timer is not None:
                        lint_timer.start(0)
                    elif hasattr(edit, 'runLinter'):
                        edit.runLinter()

    def _run_deferred_close_current_tab(self):
        root = self._editor_root_widget()
        if not self.isVisible() or not root.isVisible():
            return
        if QApplication.activeModalWidget() is not None:
            return
        self.close_current_tab()

    def close_current_tab(self):
        index = self.currentIndex()
        self.closeTab(index)
        # set focus on previous Tab
        current_widget = self.currentWidget()
        if current_widget:
            current_widget.edit.setFocus()

    def tabNeedsSaving(self, i):
        widget = self.widget(i)
        if not widget or not hasattr(widget, 'edit'):
            return False
        if hasattr(widget, 'file_path') and widget.file_path:
            if hasattr(widget.edit, 'needs_loading_modified'):
                return bool(widget.edit.needs_loading_modified)
            return widget.edit.document().isModified()
        if isinstance(getattr(widget.edit, 'needs_loading_text', None), str):
            return bool(widget.edit.needs_loading_text.strip())
        return bool(self.getCurrentText(i).strip())

    def closeTab(self, i):
        if getattr(self, '_rename_edit', None):
            self.finishRename(commit=False)
        removed = False
        widget_to_remove = self.widget(i)
        target_index = i - 1 if i > 0 else 0

        if self.tabNeedsSaving(i):
            if self.yes_no_question(
                'Close this tab without saving?\n' + self.tabText(i),
                QMessageBox.No,
            ):
                self.removeTab(i)
                removed = True
        else:
            self.removeTab(i)
            removed = True

        if removed:
            if hasattr(self.p, 'discard_tab_output'):
                self.p.discard_tab_output(widget_to_remove)
            if hasattr(self, '_mru_tabs') and widget_to_remove in self._mru_tabs:
                self._mru_tabs.remove(widget_to_remove)
            if self.count() == 0:
                self.addNewTab()
            else:
                target_index = min(target_index, self.count() - 1)
                self.setCurrentIndex(target_index)

            current_widget = self.currentWidget()
            if current_widget and hasattr(current_widget, 'edit'):
                current_widget.edit.setFocus()

    def clear(self):
        containers = [self.widget(i) for i in range(self.count())]
        was_blocked = self.blockSignals(True)
        try:
            super(tabWidgetClass, self).clear()
        finally:
            self.blockSignals(was_blocked)
        if hasattr(self.p, 'discard_tab_output'):
            for container in containers:
                self.p.discard_tab_output(container)
        if hasattr(self.p, '_sync_active_output_for_current_tab'):
            self.p._sync_active_output_for_current_tab()

    def closeOtherTabs(self, keep_index=None):
        if keep_index is None or isinstance(keep_index, bool):
            keep_index = self.currentIndex()
        keep_widget = self.widget(keep_index)
        for i in range(self.count() - 1, -1, -1):
            if self.widget(i) != keep_widget:
                self.closeTab(i)

    def closeAllTabs(self):
        for i in range(self.count() - 1, -1, -1):
            self.closeTab(i)

    def openMenu(self, pos=None):
        if pos is not None and not isinstance(pos, bool):
            index = self.tabBar().tabAt(pos)
        else:
            index = self.currentIndex()

        if index < 0:
            return

        widget = self.widget(index)
        has_file = hasattr(widget, 'file_path') and bool(widget.file_path)

        menu = QMenu(self)

        def on_hover(action):
            if hasattr(self.p, 'statusBar'):
                if action and action.statusTip():
                    if getattr(self.p, '_show_status_tips', True):
                        self.p.statusBar().showMessage(action.statusTip())
                else:
                    self.p.statusBar().clearMessage()

        menu.hovered.connect(on_hover)

        if hasattr(self.p, 'menubar') and self.p.menubar:
            menu.setFont(self.p.menubar.font())
            menu.setStyleSheet(self.p.menubar.styleSheet())

        # Git menu (if file exists in git repo and version control is enabled)
        if has_file and getattr(self.p, '_version_control_enabled', False):
            file_path = getattr(widget, 'file_path', None)
            if file_path and os.path.exists(file_path):
                if GitManager.is_in_repo(file_path):
                    git_menu = menu.addMenu('Git')
                    if hasattr(self.p, 'menubar') and self.p.menubar:
                        git_menu.setFont(self.p.menubar.font())
                        git_menu.setStyleSheet(self.p.menubar.styleSheet())
                    elif menu.font():
                        git_menu.setFont(menu.font())
                        git_menu.setStyleSheet(menu.styleSheet())
                    if 'git' in icons:
                        git_menu.setIcon(QIcon(icons['git']))
                    git_menu.hovered.connect(on_hover)
                    self.build_git_menu(git_menu, index)
                    menu.addSeparator()

        # Tab management actions (available for all tabs)
        close_action = QAction('Close Tab', menu)
        close_action.setShortcut('Ctrl+W')
        close_action.setStatusTip('Close this tab')
        if 'close_tab' in icons:
            close_action.setIcon(QIcon(icons['close_tab']))
        close_action.triggered.connect(lambda checked=False, idx=index: self.closeTab(idx))
        menu.addAction(close_action)

        if self.count() > 1:
            close_others_action = QAction('Close Other Tabs', menu)
            close_others_action.setStatusTip('Close all tabs except this one')
            if 'close_other_tabs' in icons:
                close_others_action.setIcon(QIcon(icons['close_other_tabs']))
            close_others_action.triggered.connect(lambda checked=False, idx=index: self.closeOtherTabs(idx))
            menu.addAction(close_others_action)

            close_all_action = QAction('Close All Tabs', menu)
            close_all_action.setStatusTip('Close all open tabs')
            if 'close_all_tabs' in icons:
                close_all_action.setIcon(QIcon(icons['close_all_tabs']))
            close_all_action.triggered.connect(lambda checked=False: self.closeAllTabs())
            menu.addAction(close_all_action)

        menu.addSeparator()

        del_action = QAction('Delete file', menu)
        del_action.setStatusTip('Delete the file associated with this tab')
        if 'delete_file' in icons:
            del_action.setIcon(QIcon(icons['delete_file']))
        del_action.triggered.connect(lambda checked=False, idx=index: self.deleteFile(idx))
        menu.addAction(del_action)

        dup_title = 'Duplicate file' if has_file else 'Duplicate Tab'
        dup_action = QAction(dup_title, menu)
        dup_action.setStatusTip(
            'Duplicate this file into a new tab' if has_file else 'Duplicate this tab'
        )
        if 'duplicate_file' in icons:
            dup_action.setIcon(QIcon(icons['duplicate_file']))
        dup_action.triggered.connect(lambda checked=False, idx=index: self.duplicateTab(idx))
        menu.addAction(dup_action)

        ren_title = 'Rename File' if has_file else 'Rename Tab'
        ren_action = QAction(ren_title, menu)
        ren_action.setShortcut('Alt+R')
        ren_action.setStatusTip(
            'Rename the file associated with this tab' if has_file else 'Rename this tab'
        )
        if 'rename_file' in icons:
            ren_action.setIcon(QIcon(icons['rename_file']))
        ren_action.triggered.connect(lambda checked=False, idx=index: self.renameTab(idx))
        menu.addAction(ren_action)

        # File specific actions (only when tab has a file_path)
        if has_file:
            reload_action = QAction('Reload file', menu)
            reload_action.setShortcut('Ctrl+Alt+Shift+L')
            reload_action.setStatusTip('Reload this file from disk')
            reload_action.setEnabled(os.path.exists(widget.file_path))
            if 'clear' in icons:
                reload_action.setIcon(QIcon(icons['clear']))
            reload_action.triggered.connect(
                lambda checked=False, idx=index: self.reloadFile(idx)
            )
            menu.addAction(reload_action)

            menu.addSeparator()

            copy_action = QAction('Copy file path', menu)
            copy_action.setShortcut('Alt+Shift+C')
            copy_action.setStatusTip('Copy the full file path to the clipboard')
            if 'copy' in icons:
                copy_action.setIcon(QIcon(icons['copy']))
            copy_action.triggered.connect(lambda checked=False, idx=index: self.copyFilePath(idx))
            menu.addAction(copy_action)


            compare_menu = menu.addMenu('Compare with...')
            compare_tip = 'Compare this file with another open tab or file'
            compare_menu.setStatusTip(compare_tip)
            compare_menu.menuAction().setStatusTip(compare_tip)
            if 'git_diff' in icons:
                compare_menu.setIcon(QIcon(icons['git_diff']))
            if hasattr(self.p, 'menubar') and self.p.menubar:
                compare_menu.setFont(self.p.menubar.font())
                compare_menu.setStyleSheet(self.p.menubar.styleSheet())
            elif menu.font():
                compare_menu.setFont(menu.font())
                compare_menu.setStyleSheet(menu.styleSheet())
            compare_menu.hovered.connect(on_hover)
            self.build_compare_menu(compare_menu, index)

        if hasattr(self.p, 'menubar') and not self.p.menubar.isVisible():
            menu.addSeparator()
            show_menus_action = QAction("Show menus\tCtrl+Alt+M", menu)
            show_menus_action.setStatusTip('Show or hide the menu bar')
            if 'menu' in icons:
                show_menus_action.setIcon(QIcon(icons['menu']))
            if hasattr(self.p, 'toggleMenus_act'):
                show_menus_action.triggered.connect(self.p.toggleMenus_act.trigger)
            menu.addAction(show_menus_action)

        menu.addSeparator()

        global_per_tab = (
            hasattr(self.p, 'perTabOutput_act')
            and self.p.perTabOutput_act.isChecked()
        )
        has_dedicated = bool(getattr(widget, 'has_dedicated_output', False))
        if global_per_tab:
            dedicated_label = 'Dedicated Output Window (Global)'
        elif has_dedicated:
            dedicated_label = 'Disable Dedicated Output'
        else:
            dedicated_label = 'Dedicated Output Window'
        dedicated_output_action = QAction(dedicated_label, menu)
        dedicated_output_action.setCheckable(True)
        dedicated_output_action.setShortcut('Alt+Shift+D')
        dedicated_output_action.setIcon(
            self._dedicated_output_icon(self._current_tab_colors)
        )
        if global_per_tab:
            dedicated_output_action.setChecked(True)
            dedicated_output_action.setEnabled(False)
            dedicated_tip = (
                'Dedicated output is active for all tabs (View > Per-tab output)'
            )
        else:
            dedicated_output_action.setChecked(has_dedicated)
            dedicated_output_action.setEnabled(
                hasattr(self.p, 'set_tab_dedicated_output')
            )
            dedicated_tip = (
                'Discard this tab\'s dedicated output window and return to Shared Output'
                if has_dedicated
                else 'Give this tab its own dedicated output window'
            )
            if hasattr(self.p, 'set_tab_dedicated_output'):
                dedicated_output_action.triggered.connect(
                    lambda *_args, idx=index, enabled=not has_dedicated: (
                        self.p.set_tab_dedicated_output(idx, enabled)
                    )
                )
        dedicated_output_action.setStatusTip(dedicated_tip)
        dedicated_output_action.setToolTip(dedicated_tip)
        menu.addAction(dedicated_output_action)

        try:
            menu.exec_(QCursor.pos())
        finally:
            menu.deleteLater()

    def build_git_menu(self, git_menu, index):
        widget = self.widget(index)
        file_path = getattr(widget, 'file_path', None)
        if not file_path:
            return

        if hasattr(self.p, 'menubar') and self.p.menubar:
            git_menu.setFont(self.p.menubar.font())
            git_menu.setStyleSheet(self.p.menubar.styleSheet())
        elif git_menu.parentWidget() and hasattr(git_menu.parentWidget(), 'font'):
            git_menu.setFont(git_menu.parentWidget().font())
            git_menu.setStyleSheet(git_menu.parentWidget().styleSheet())

        status_info = GitManager.get_file_status(file_path)
        branch = status_info.get('branch', 'HEAD')
        status_text = status_info.get('status_text', 'Clean')

        branch_act = git_menu.addAction(f"Branch: {branch} ({status_text})")
        branch_act.setStatusTip("Current branch and file status")
        branch_act.setEnabled(False)
        if 'git_branch' in icons:
            branch_act.setIcon(QIcon(icons['git_branch']))
        git_menu.addSeparator()

        commit_act = git_menu.addAction("Commit File...")
        commit_act.setStatusTip("Commit this file")
        if 'git_commit' in icons:
            commit_act.setIcon(QIcon(icons['git_commit']))
        commit_act.triggered.connect(lambda checked=False, fp=file_path: self.git_commit_dialog(fp))

        if status_info.get('is_modified'):
            discard_act = git_menu.addAction("Discard Changes...")
            discard_act.setStatusTip("Discard local changes to this file")
            if 'git_discard' in icons:
                discard_act.setIcon(QIcon(icons['git_discard']))
            discard_act.triggered.connect(lambda checked=False, idx=index, fp=file_path: self.git_discard_changes(idx, fp))

        diff_act = git_menu.addAction("Git Diff (vs HEAD)")
        diff_act.setStatusTip("Compare current file with HEAD revision")
        if 'git_diff' in icons:
            diff_act.setIcon(QIcon(icons['git_diff']))
        diff_act.triggered.connect(lambda checked=False, fp=file_path: self.run_git_diff(fp))

        if status_info.get('is_staged'):
            unstage_act = git_menu.addAction("Unstage File")
            unstage_act.setStatusTip("Unstage this file")
            if 'git_unstage' in icons:
                unstage_act.setIcon(QIcon(icons['git_unstage']))
            unstage_act.triggered.connect(lambda checked=False, fp=file_path: self.git_unstage(fp))
        else:
            stage_act = git_menu.addAction("Stage File")
            stage_act.setStatusTip("Stage this file for commit")
            if 'git_stage' in icons:
                stage_act.setIcon(QIcon(icons['git_stage']))
            stage_act.triggered.connect(lambda checked=False, fp=file_path: self.git_stage(fp))

        git_menu.addSeparator()

        rel_path = status_info.get('relative_path', '')
        if rel_path:
            copy_rel_act = git_menu.addAction("Copy Path Relative to Repo")
            copy_rel_act.setStatusTip("Copy file path relative to repository root")
            if 'copy' in icons:
                copy_rel_act.setIcon(QIcon(icons['copy']))
            copy_rel_act.triggered.connect(lambda checked=False, rp=rel_path: QApplication.clipboard().setText(rp))

        log_act = git_menu.addAction("File History / Log...")
        log_act.setStatusTip("View file history and commits")
        if 'git_history' in icons:
            log_act.setIcon(QIcon(icons['git_history']))
        log_act.triggered.connect(lambda checked=False, fp=file_path: self.git_history_dialog(fp))


    def run_git_diff(self, file_path):
        head_path = GitManager.get_head_file_temp_path(file_path)
        if head_path and os.path.exists(head_path):
            DiffManager.run_diff(head_path, file_path, parent=self.p)
        else:
            QMessageBox.information(self, "Git Diff", "No previous HEAD revision found for this file.")

    def git_stage(self, file_path):
        success, msg = GitManager.stage_file(file_path)
        self.update_tab_git_status(self.currentIndex())
        if hasattr(self.p, 'updateStatusBarInfo'):
            self.p.updateStatusBarInfo()

    def git_unstage(self, file_path):
        success, msg = GitManager.unstage_file(file_path)
        self.update_tab_git_status(self.currentIndex())
        if hasattr(self.p, 'updateStatusBarInfo'):
            self.p.updateStatusBarInfo()

    def git_commit_dialog(self, file_path):
        dlg = GitCommitDialog(parent=self.p, file_path=file_path)
        if dlg.exec_():
            self.update_tab_git_status(self.currentIndex())
            if hasattr(self.p, 'updateStatusBarInfo'):
                self.p.updateStatusBarInfo()

    def git_history_dialog(self, file_path):
        dlg = GitHistoryDialog(parent=self.p, file_path=file_path)
        dlg.exec_()

    def _apply_parent_theme_font(self, widget, fallback_font=None):
        font = getattr(self.p, 'theme_font', None) or fallback_font
        if not font:
            return
        widget.setFont(font)
        size_css = f" font-size: {font.pointSize()}pt;" if font.pointSize() > 0 else ""
        widget.setStyleSheet(f"* {{ font-family: '{font.family()}';{size_css} }}")
        for child in widget.findChildren(QWidget):
            child.setFont(font)
        if hasattr(widget, 'buttons'):
            for btn in widget.buttons():
                btn.setFont(font)

    def git_discard_changes(self, index, file_path):
        if hasattr(self.p, 'show_question_msg'):
            reply = self.p.show_question_msg(
                "Discard Changes",
                f"Are you sure you want to discard working modifications to:\n{file_path}?\n\nThis action cannot be undone.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
        else:
            msg_box = QMessageBox(self)
            msg_box.setWindowTitle("Discard Changes")
            msg_box.setText(f"Are you sure you want to discard working modifications to:\n{file_path}?\n\nThis action cannot be undone.")
            msg_box.setIcon(QMessageBox.Question)
            msg_box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            msg_box.setDefaultButton(QMessageBox.No)
            msg_box.button(QMessageBox.No).setFocus()
            fallback_font = getattr(self.p, 'current_outline_font', self.font())
            self._apply_parent_theme_font(msg_box, fallback_font)
            enable_message_box_keyboard_navigation(
                msg_box,
                default_button=msg_box.button(QMessageBox.No),
            )
            reply = msg_box.exec_()

        if reply == QMessageBox.Yes:
            success, msg = GitManager.discard_changes(file_path)
            if success:
                self.reloadFile(index, confirm=False)
                self.update_tab_git_status(index)
                if hasattr(self.p, 'updateStatusBarInfo'):
                    self.p.updateStatusBarInfo()

    def update_tab_git_status(self, index, status_info=None):
        if index < 0 or index >= self.count():
            return
        widget = self.widget(index)
        file_path = getattr(widget, 'file_path', None)
        btn = getattr(widget, '_custom_close_btn', None)

        if not file_path or not os.path.exists(file_path):
            widget._git_status_info = None
            widget._git_status_file_path = None
            if btn and hasattr(btn, 'set_git_status_code'):
                btn.set_git_status_code("")
            return

        norm_path = os.path.normpath(file_path)
        cache_path = os.path.normcase(os.path.abspath(file_path))
        if not getattr(self.p, '_version_control_enabled', False):
            widget._git_status_info = None
            widget._git_status_file_path = cache_path
            self.setTabToolTip(index, norm_path)
            if btn and hasattr(btn, 'set_git_status_code'):
                btn.set_git_status_code("")
            return

        if status_info is None:
            status_info = GitManager.get_file_status(file_path)
        widget._git_status_info = status_info
        widget._git_status_file_path = cache_path
        git_code = ""
        if status_info.get('in_repo'):
            tooltip = f"{norm_path}\nGit: {status_info['branch']} [{status_info['status_text']}]"
            git_code = status_info.get('status_code', '')
            if git_code == 'CLEAN':
                git_code = ''
        else:
            tooltip = norm_path

        self.setTabToolTip(index, tooltip)
        if btn and hasattr(btn, 'set_git_status_code'):
            btn.set_git_status_code(git_code)
        return status_info

    def git_status_for_tab(self, index):
        if index < 0 or index >= self.count():
            return None
        widget = self.widget(index)
        file_path = getattr(widget, 'file_path', None)
        if not file_path or not os.path.exists(file_path):
            return None
        cache_path = os.path.normcase(os.path.abspath(file_path))
        if getattr(widget, '_git_status_file_path', None) == cache_path:
            return getattr(widget, '_git_status_info', None)
        return self.update_tab_git_status(index)

    def update_all_tabs_git_status(self):
        if not getattr(self.p, '_version_control_enabled', False):
            for index in range(self.count()):
                self.update_tab_git_status(index)
            return

        tabs = []
        for index in range(self.count()):
            widget = self.widget(index)
            file_path = getattr(widget, 'file_path', None)
            if file_path and os.path.exists(file_path):
                tabs.append((index, file_path))
            else:
                self.update_tab_git_status(index)

        statuses = GitManager.get_files_status(
            [file_path for _, file_path in tabs]
        )
        for index, file_path in tabs:
            cache_path = os.path.normcase(os.path.abspath(file_path))
            self.update_tab_git_status(
                index,
                statuses.get(cache_path),
            )

    def build_compare_menu(self, compare_menu, index):
        if index < 0 or index >= self.count():
            return

        current_widget = self.widget(index)
        current_file = getattr(current_widget, 'file_path', "")

        # 1. List other open tabs with file paths
        other_tabs_count = 0
        for i in range(self.count()):
            if i == index:
                continue
            w = self.widget(i)
            other_file = getattr(w, 'file_path', "")
            if other_file and os.path.exists(other_file):
                other_tabs_count += 1
                tab_title = self.tabText(i)
                act_text = f"{tab_title}  ({other_file})"
                act = compare_menu.addAction(act_text)
                act.triggered.connect(
                    lambda checked=False, f1=current_file, f2=other_file: DiffManager.run_diff(
                        f1, f2, parent=self.p
                    )
                )

        if other_tabs_count == 0:
            no_act = compare_menu.addAction("No other open saved files")
            no_act.setEnabled(False)

        compare_menu.addSeparator()

        # 2. Browse File option
        browse_file_act = compare_menu.addAction("Browse File...")
        def _browse_file(checked=False, f1=current_file):
            path, _ = QFileDialog.getOpenFileName(self, "Select File to Compare")
            if path:
                DiffManager.run_diff(f1, path, parent=self.p)
        browse_file_act.triggered.connect(_browse_file)

        compare_menu.addSeparator()

        # 4. Configure Diff Tool option
        cfg_act = compare_menu.addAction("Configure Diff Tool...")
        cfg_act.triggered.connect(lambda checked=False: DiffManager.configure_diff_tool(parent=self.p))

    def deleteFile(self, index=None):
        if index is None or isinstance(index, bool):
            index = self.currentIndex()
        if index < 0:
            return
        widget = self.widget(index)
        if not (hasattr(widget, 'file_path') and widget.file_path):
            return

        file_path = widget.file_path
        filename = os.path.basename(file_path)

        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Question)
        msg_box.setWindowTitle('Delete File')
        msg_box.setText('Are you sure you want to delete "%s" from disk?' % filename)
        msg_box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        msg_box.setDefaultButton(QMessageBox.No)
        msg_box.button(QMessageBox.No).setFocus()
        self._apply_parent_theme_font(msg_box)
        enable_message_box_keyboard_navigation(
            msg_box,
            default_button=msg_box.button(QMessageBox.No),
        )

        reply = msg_box.exec_()

        if reply == QMessageBox.Yes:
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
                if hasattr(widget, 'edit') and hasattr(widget.edit, 'document'):
                    widget.edit.document().setModified(False)
                self.closeTab(index)
                if hasattr(self.p, 'out'):
                    self.p.out.showMessage('Deleted file: %s' % os.path.normpath(file_path))
                elif hasattr(self.p, 'showStatusMessage'):
                    self.p.showStatusMessage('Deleted file: %s' % os.path.normpath(file_path))
            except Exception as e:
                err_box = QMessageBox(self)
                err_box.setIcon(QMessageBox.Critical)
                err_box.setWindowTitle('Delete File Error')
                err_box.setText('Could not delete file:\n%s' % str(e))
                self._apply_parent_theme_font(err_box)
                err_box.exec_()

    def reloadFile(self, index=None, confirm=True):
        if index is None or isinstance(index, bool):
            index = self.currentIndex()
        if index < 0:
            return

        widget = self.widget(index)
        file_path = getattr(widget, 'file_path', None)
        edit = getattr(widget, 'edit', None)
        if not file_path or not edit or not os.path.exists(file_path):
            return

        if confirm and (
            edit.document().isModified()
            or getattr(edit, 'needs_loading_modified', False)
        ):
            if not self.yes_no_question(
                'Discard unsaved changes and reload file?\n' + os.path.basename(file_path),
                QMessageBox.No,
            ):
                return

        cursor = edit.textCursor()
        line = getattr(
            edit,
            'needs_loading_line',
            cursor.blockNumber() + 1,
        ) - 1
        column = getattr(
            edit,
            'needs_loading_column',
            cursor.columnNumber(),
        )
        scroll_v = getattr(
            edit,
            'needs_loading_scroll_v',
            edit.verticalScrollBar().value(),
        )
        scroll_h = edit.horizontalScrollBar().value()
        try:
            text, used_replacement = read_file_text_with_info(file_path, raise_on_error=True)
        except OSError as e:
            err_msg = 'Error reloading file: %s (%s)' % (os.path.normpath(file_path), str(e))
            if hasattr(self.p, 'out'):
                self.p.out.showMessage(err_msg)
            elif hasattr(self.p, 'showStatusMessage'):
                self.p.showStatusMessage(err_msg)
            return

        widget._encoding_lossy = used_replacement
        try:
            widget._loaded_mtime = os.path.getmtime(file_path)
        except OSError:
            widget._loaded_mtime = None

        if hasattr(edit, 'addText'):
            edit.addText(text)
        else:
            edit.setPlainText(text)
        edit.document().clearUndoRedoStacks()
        edit.document().setModified(False)

        if (
            hasattr(edit, 'needs_loading_folds')
            and edit.needs_loading_folds
            and hasattr(edit, 'set_folded_blocks')
        ):
            edit.set_folded_blocks(edit.needs_loading_folds)
        if (
            hasattr(edit, 'needs_loading_bookmarks')
            and edit.needs_loading_bookmarks
            and hasattr(edit, 'set_bookmarks')
        ):
            edit.set_bookmarks(edit.needs_loading_bookmarks)

        block = edit.document().findBlockByNumber(line)
        if not block.isValid():
            block = edit.document().lastBlock()
        if block.isValid():
            cursor = edit.textCursor()
            column = min(column, max(0, block.length() - 1))
            cursor.setPosition(block.position() + column)
            edit.setTextCursor(cursor)

        edit.verticalScrollBar().setValue(scroll_v)
        edit.horizontalScrollBar().setValue(scroll_h)
        for attribute in (
            'needs_loading_file',
            'needs_loading_text',
            'needs_loading_modified',
            'needs_loading_line',
            'needs_loading_column',
            'needs_loading_scroll_v',
            'needs_loading_folds',
            'needs_loading_bookmarks',
        ):
            if hasattr(edit, attribute):
                delattr(edit, attribute)
        if index == self.currentIndex():
            status_update = getattr(
                self.p,
                'updateDocumentStatusBarInfo',
                getattr(self.p, 'updateStatusBarInfo', None),
            )
            if status_update:
                status_update()
        message = 'Reloaded file: %s' % os.path.normpath(file_path)
        if hasattr(self.p, 'out'):
            self.p.out.showMessage(message)
        elif hasattr(self.p, 'showStatusMessage'):
            self.p.showStatusMessage(message)

    def copyFilePath(self, index=None):
        if index is None or isinstance(index, bool):
            index = self.currentIndex()
        if index >= 0:
            widget = self.widget(index)
            if hasattr(widget, 'file_path') and widget.file_path:
                QApplication.clipboard().setText(os.path.normpath(widget.file_path))
                if hasattr(self.p, 'out'):
                    out_message = "File path: %s" % os.path.normpath(widget.file_path)
                    self.p.out.showMessage(out_message)
                if hasattr(self.p, 'showStatusMessage'):
                    message = "File path copied to clipboard"
                    self.p.showStatusMessage(message)

    def duplicateTab(self, index=None):
        if index is None or isinstance(index, bool):
            index = self.currentIndex()
        if index < 0:
            return
        widget = self.widget(index)
        text = self.getCurrentText(index)
        old_path = getattr(widget, 'file_path', None) if widget else None
        language = getattr(widget, 'language', None)
        if old_path and os.path.splitext(old_path)[1].lower() == '.mel':
            language = 'mel'
        target_index = index + 1

        if old_path:
            dir_name = os.path.dirname(old_path)
            base_name, ext = os.path.splitext(os.path.basename(old_path))
            copy_name = "%s (copy)%s" % (base_name, ext)
            new_path = os.path.join(dir_name, copy_name)
            counter = 2
            while os.path.exists(new_path):
                copy_name = "%s (copy %d)%s" % (base_name, counter, ext)
                new_path = os.path.join(dir_name, copy_name)
                counter += 1

            try:
                write_file_text_atomic(new_path, text or '')
                new_tab_name = os.path.basename(new_path)
                self.addNewTab(new_tab_name, text, file_path=new_path, insert_index=target_index)
                if hasattr(self.p, 'addRecentFile'):
                    self.p.addRecentFile(new_path)
                norm_new_path = os.path.normpath(new_path)
                if hasattr(self.p, 'out'):
                    self.p.out.showMessage('Duplicated file saved to: %s' % norm_new_path)
                elif hasattr(self.p, 'showStatusMessage'):
                    self.p.showStatusMessage('Duplicated file saved to: %s' % norm_new_path)
            except Exception as e:
                if hasattr(self.p, 'out'):
                    self.p.out.showMessage('Error duplicating file: %s' % str(e))
                name = self.tabText(index) + " (copy)"
                self.addNewTab(name, text, insert_index=target_index, language=language)
        else:
            name = self.tabText(index) + " (copy)"
            self.addNewTab(name, text, insert_index=target_index, language=language)

    def finishRename(self, commit=True):
        edit = getattr(self, '_rename_edit', None)
        if not edit:
            return
        widget = getattr(edit, '_widget_to_rename', None)
        self._rename_edit = None
        try:
            edit.editingFinished.disconnect()
        except Exception:
            pass
        if commit:
            if widget:
                new_text = edit.text().strip()
                idx = self.indexOf(widget)
                if new_text and idx >= 0:
                    old_path = getattr(widget, 'file_path', None)
                    if old_path:
                        if (
                            new_text in ('.', '..')
                            or '/' in new_text
                            or '\\' in new_text
                            or os.path.basename(new_text) != new_text
                        ):
                            err_msg = 'Invalid file name: path separators are not allowed.'
                            if hasattr(self.p, 'out'):
                                self.p.out.showMessage(err_msg)
                            elif hasattr(self.p, 'showStatusMessage'):
                                self.p.showStatusMessage(err_msg)
                            edit.hide()
                            edit.deleteLater()
                            return
                        dir_name = os.path.dirname(old_path)
                        _, old_ext = os.path.splitext(os.path.basename(old_path))
                        new_base, new_ext = os.path.splitext(new_text)

                        # Preserve original extension if not provided in new_text
                        if not new_ext and old_ext:
                            new_text = new_text + old_ext

                        new_path = os.path.join(dir_name, new_text)
                        norm_new_path = os.path.normpath(new_path)

                        if os.path.normpath(old_path) != norm_new_path:
                            if (
                                os.path.normcase(os.path.abspath(old_path))
                                != os.path.normcase(os.path.abspath(new_path))
                                and os.path.lexists(new_path)
                            ):
                                err_msg = 'Cannot rename: target file already exists: %s' % norm_new_path
                                if hasattr(self.p, 'out'):
                                    self.p.out.showMessage(err_msg)
                                elif hasattr(self.p, 'showStatusMessage'):
                                    self.p.showStatusMessage(err_msg)
                                edit.hide()
                                edit.deleteLater()
                                return
                            if os.path.exists(old_path):
                                try:
                                    os.rename(old_path, new_path)
                                    widget.file_path = new_path
                                    self.setTabToolTip(idx, norm_new_path)
                                    self.setTabText(idx, os.path.basename(new_path))
                                    if hasattr(widget, 'edit') and hasattr(widget.edit, 'applyHightLighter') and hasattr(self.p, '_current_settings'):
                                        widget.edit.applyHightLighter(self.p._current_settings.get('theme', 'Multi Script Editor'))
                                    if hasattr(self.p, 'out'):
                                        self.p.out.showMessage('Renamed file to: %s' % norm_new_path)
                                    elif hasattr(self.p, 'showStatusMessage'):
                                        self.p.showStatusMessage('Renamed file to: %s' % norm_new_path)
                                except Exception as e:
                                    if hasattr(self.p, 'out'):
                                        self.p.out.showMessage('Error renaming file: %s' % str(e))
                                    elif hasattr(self.p, 'showStatusMessage'):
                                        self.p.showStatusMessage('Error renaming file: %s' % str(e))
                            else:
                                widget.file_path = new_path
                                self.setTabToolTip(idx, os.path.normpath(new_path))
                                self.setTabText(idx, os.path.basename(new_path))
                        else:
                            self.setTabText(idx, os.path.basename(new_path))
                    else:
                        self.setTabText(idx, new_text)
                    if hasattr(self.p, 'refresh_tab_output_scope'):
                        self.p.refresh_tab_output_scope(widget)
                    if hasattr(self, 'update_tab_output_indicator'):
                        self.update_tab_output_indicator(idx)
                    if hasattr(self.p, 'updateStatusBarInfo'):
                        self.p.updateStatusBarInfo()
        edit.hide()
        edit.deleteLater()
        QTimer.singleShot(
            0,
            lambda target=widget: self._focus_editor_after_rename(target),
        )

    def _focus_editor_after_rename(self, widget):
        if (
            widget is not None
            and self.currentWidget() is widget
            and getattr(self, '_rename_edit', None) is None
        ):
            edit = getattr(widget, 'edit', None)
            if edit is not None:
                edit.setFocus()

    def renameTab(self, index=None):
        if index is None or isinstance(index, bool):
            index = self.currentIndex()
        if index < 0:
            return

        if getattr(self, '_rename_edit', None):
            self.finishRename(commit=True)

        widget_to_rename = self.widget(index)
        rect = self.tabBar().tabRect(index)

        edit = QLineEdit(self.tabBar())
        edit.setObjectName('tabRenameEdit')
        edit._widget_to_rename = widget_to_rename
        self._rename_edit = edit
        tab_font = getattr(self, '_tab_label_font', None) or self.tabBar().font()
        edit.setFont(tab_font)
        family = tab_font.family()
        pt_size = tab_font.pointSizeF()
        px_size = tab_font.pixelSize()
        if pt_size > 0:
            size_css = "font-size: %spt;" % pt_size
        elif px_size > 0:
            size_css = "font-size: %spx;" % px_size
        else:
            size_css = ""

        if family:
            edit.setStyleSheet("QLineEdit#tabRenameEdit { font-family: '%s'; %s }" % (family, size_css))

        edit.setText(self.tabText(index))
        edit.selectAll()

        # Adjust geometry slightly to fit nicely within the tab
        edit.setGeometry(rect.adjusted(3, 1, -1, -1))
        edit.installEventFilter(self)

        edit.editingFinished.connect(lambda: self.finishRename(commit=True))
        edit.show()
        edit.setFocus()

    def currentTabName(self):
        index = self.currentIndex()
        text = self.tabText(index)
        return text

    def _next_untitled_tab_name(self, base_name='New'):
        names = [self.tabText(index) for index in range(self.count())]
        presenter = getattr(self.p, '_presenter', None)
        session_model = getattr(presenter, 'session_model', None)
        if session_model and not getattr(self.p, '_isolated', False):
            names.extend(session_model.getSessionTabNames())
        pattern = re.compile(r'^{0} (\d+)$'.format(re.escape(base_name)))
        numbers = [
            int(match.group(1))
            for name in names
            for match in [pattern.match(name)]
            if match
        ]
        return '{0} {1}'.format(base_name, max(numbers, default=0) + 1)

    def addNewMelTab(self, text=None, make_current=True):
        return self.addNewTab(
            name='MEL',
            text=text,
            make_current=make_current,
            language='mel',
        )

    def addNewTab(self, name='New', text=None, file_path=None, make_current=True, insert_index=None, git_status=None, language=None):
        language = language.lower() if isinstance(language, str) and language.strip() else None
        # Ensure name is a string and handle PySide6 signal boolean parameter
        if isinstance(name, bool) or name is None:
            name = 'MEL' if language == 'mel' else 'New'
        else:
            name = str(name)
        if name == 'New' and language == 'mel':
            name = self._next_untitled_tab_name('MEL')
        elif name == 'New':
            name = self._next_untitled_tab_name('New')
        elif name == 'MEL':
            name = self._next_untitled_tab_name('MEL')

        if file_path:
            norm_file_path = os.path.normcase(os.path.abspath(file_path))
            for i in range(self.count()):
                w = self.widget(i)
                w_file_path = getattr(w, 'file_path', None)
                if w_file_path and os.path.normcase(os.path.abspath(w_file_path)) == norm_file_path:
                    if make_current:
                        self.setCurrentIndex(i)
                    return w.edit

        cont = EditorTabContainer(
            text,
            self.p,
            self.desk,
            file_path=file_path,
            fallback_name=name,
            language=language,
        )
        cont.edit.executeSignal.connect(self.execute_selected_requested.emit)
        if hasattr(self.p, 'showStatusMessage'):
            cont.edit.messageSignal.connect(self.p.showStatusMessage)

        if insert_index is None:
            curr = self.currentIndex()
            if curr >= 0:
                insert_index = curr + 1

        if insert_index is not None and 0 <= insert_index <= self.count():
            self.insertTab(insert_index, cont, name)
        else:
            self.addTab(cont, name)

        new_index = self.indexOf(cont)

        presenter = getattr(self.p, '_presenter', None)
        settings = presenter.settings_model.read_settings() if presenter else {}
        colors = {}
        if presenter:
            colors = getattr(self.p, '_current_colors_cache', None)
            if colors is None:
                theme_name = settings.get('theme', 'Multi Script Editor')
                colors = design.getColors(theme_name, owner=self)

        btn = TabCloseButton(colors=colors)
        is_selected = new_index == self.currentIndex()
        btn.set_selected(is_selected)
        btn.clicked.connect(lambda checked=False, c=cont: self.tabCloseRequested.emit(self.indexOf(c)))
        self.tabBar().setTabButton(new_index, QTabBar.RightSide, btn)
        cont._custom_close_btn = btn
        if is_selected:
            self._selected_close_button = btn

        if file_path:
            try:
                cont._loaded_mtime = os.path.getmtime(file_path)
            except OSError:
                cont._loaded_mtime = None
            self.setTabToolTip(new_index, os.path.normpath(file_path))
            self.update_tab_git_status(new_index, git_status)
        self.update_tab_output_indicator(new_index)

        if hasattr(self.p, 'updateStatusBarInfo'):
            cursor_status_update = getattr(
                self.p,
                'updateCursorStatusBarInfo',
                self.p.updateStatusBarInfo,
            )
            document_status_update = getattr(
                self.p,
                'updateDocumentStatusBarInfo',
                self.p.updateStatusBarInfo,
            )
            cont.edit.cursorPositionChanged.connect(
                cursor_status_update
            )
            cont.edit.textChanged.connect(document_status_update)

        cont.edit.document().modificationChanged.connect(lambda state, c=cont: self.mark_tab_dirty(c, state))
        cont.edit.moveCursor(QTextCursor.Start)
        cont.edit.highlight_current_line()
        if make_current:
            self.setCurrentIndex(new_index)

        # Apply settings from presenter instead of trying to find actions in MainWindow
        if presenter:
            show_whitespace = settings.get('show_whitespace', False)
            wrap = settings.get('wrap', False)

            cont.edit.render_whitespace(show_whitespace)
            cont.edit.wordWrap(wrap)

        if make_current and not getattr(self.p, 'compact', False):
            cont.edit.setFocus()

        if getattr(self.p, 'compact', False):
            self.p.applyCompactLayout()
        cont.edit.restore_file_state(file_path)
        return cont.edit

    def getTabText(self, i):
        edit = self.widget(i).edit
        needs_loading_modified = bool(getattr(edit, 'needs_loading_modified', False))
        needs_loading_file = getattr(edit, 'needs_loading_file', None)
        needs_loading_text = getattr(edit, 'needs_loading_text', None)
        if (
            not needs_loading_modified
            and isinstance(needs_loading_file, str)
            and os.path.exists(needs_loading_file)
        ):
            return read_file_text(needs_loading_file)
        if isinstance(needs_loading_text, str):
            return needs_loading_text
        if isinstance(needs_loading_file, str):
            if os.path.exists(needs_loading_file):
                return read_file_text(needs_loading_file)
            return ''
        document_text = getattr(edit, '_document_text', None)
        if callable(document_text):
            return document_text()
        return edit.toPlainText()

    def addToCurrent(self, text):
        i = self.currentIndex()
        self.widget(i).edit.insertPlainText(text)

    def getCurrentSelectedText(self):
        i = self.currentIndex()
        text = self.widget(i).edit.get_current_word()
        return text

    def getCurrentText(self, i=None):
        if i is None:
            i = self.currentIndex()
        return self.getTabText(i)

    def getCurrentLine(self, i=None):
        if i is None:
            i = self.currentIndex()

        edit = self.widget(i).edit
        cursor = edit.textCursor()
        return cursor.block().text()

    def setCurrentText(self, text):
        i = self.currentIndex()
        self.widget(i).edit.setPlainText(text)
        self.widget(i).edit.document().clearUndoRedoStacks()

    def _iter_editors(self):
        for i in range(self.count()):
            widget = self.widget(i)
            if widget and hasattr(widget, 'edit'):
                yield widget.edit

    def current(self):
        w = self.widget(self.currentIndex())
        if w:
            return w.edit
        return None

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super(tabWidgetClass, self).dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super(tabWidgetClass, self).dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = url.toLocalFile()
                    if os.path.exists(file_path):
                        if os.path.isfile(file_path):
                            if hasattr(self.p, 'loadScript'):
                                self.p.loadScript(file_path)
                            elif hasattr(self.p, 'openRecentFile'):
                                self.p.openRecentFile(file_path)
                        elif os.path.isdir(file_path):
                            if hasattr(self.p, 'explorer_widget'):
                                self.p.explorer_widget.set_root_path(file_path)
            return
        super(tabWidgetClass, self).dropEvent(event)

    ############################## editor commands
    def update_custom_close_buttons(self, index=None):
        index = self.currentIndex() if index is None else index
        container = self.widget(index) if index >= 0 else None
        current_button = getattr(container, '_custom_close_btn', None)
        previous_button = self._selected_close_button

        if previous_button is current_button:
            return

        self._set_close_button_selected(previous_button, False)
        self._set_close_button_selected(current_button, True)
        self._selected_close_button = current_button

    @staticmethod
    def _set_close_button_selected(button, state):
        if button is None:
            return
        try:
            if hasattr(button, 'set_selected'):
                button.set_selected(state)
            else:
                button.setProperty('isSelected', state)
                button.style().unpolish(button)
                button.style().polish(button)
        except RuntimeError:
            pass

    def mark_tab_dirty(self, container, state):
        if not hasattr(container, '_custom_close_btn'):
            return

        btn = container._custom_close_btn
        if hasattr(btn, 'set_dirty'):
            btn.set_dirty(state)
            return

        btn.setProperty('isDirty', state)

        if state:
            theme_name = 'Multi Script Editor'
            if hasattr(self.p, '_presenter'):
                theme_name = self.p._presenter.settings_model.read_settings().get('theme', theme_name)
            colors = design.getColors(theme_name, owner=self)
            dirty_color = colors.get('tab_selected_text', colors.get('window', [200, 200, 200]))

            pixmap = QPixmap(btn.size())
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            if isinstance(dirty_color, (list, tuple)):
                painter.setBrush(QColor(*dirty_color))
            elif isinstance(dirty_color, QColor):
                painter.setBrush(dirty_color)
            elif isinstance(dirty_color, str):
                painter.setBrush(QColor(dirty_color))
            else:
                painter.setBrush(QColor(200, 200, 200))
            painter.setPen(Qt.NoPen)

            r = min(pixmap.width(), pixmap.height()) / 4.0
            cx = pixmap.width() / 2.0
            cy = pixmap.height() / 2.0
            painter.drawEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))
            painter.end()

            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(btn.size())
        else:
            btn.setIcon(QIcon())

        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def mark_untitled_tabs_session_saved(self):
        for index in range(self.count()):
            container = self.widget(index)
            if not container or getattr(container, 'file_path', None):
                continue
            edit = getattr(container, 'edit', None)
            if not edit:
                continue
            if hasattr(edit, 'needs_loading_modified'):
                edit.needs_loading_modified = False
            edit.document().setModified(False)
            self.mark_tab_dirty(container, False)

    def _dedicated_output_icon(self, colors=None):
        palette_colors = colors or self._current_tab_colors or design.defaultColors
        raw = palette_colors.get(
            'tab_selected_text',
            palette_colors.get(
                'line_num_text',
                palette_colors.get('tab_text', (175, 175, 175)),
            ),
        )
        if isinstance(raw, QColor) and raw.isValid():
            color = QColor(raw)
        elif isinstance(raw, (list, tuple)) and len(raw) >= 3:
            color = QColor(*raw[:3])
        elif isinstance(raw, str):
            color = QColor(raw)
            if not color.isValid():
                color = QColor(175, 175, 175)
        else:
            color = QColor(175, 175, 175)
        color.setAlpha(185)

        cache_key = (color.red(), color.green(), color.blue(), color.alpha())
        cached = self._dedicated_output_icon_cache.get(cache_key)
        if cached is not None:
            return cached

        icon = QIcon()
        size = QSize(14, 14)
        for scale in (1, 2):
            pixmap = QPixmap(size * scale)
            pixmap.setDevicePixelRatio(scale)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            pen = QPen(color, 1.3)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(1.0, 2.0, 12.0, 10.0), 2.0, 2.0)
            # Draw ">_" prompt inside the console frame.
            painter.drawLine(QLineF(3.5, 5.2, 6.0, 7.0))
            painter.drawLine(QLineF(6.0, 7.0, 3.5, 8.8))
            painter.drawLine(QLineF(7.4, 8.8, 10.4, 8.8))
            painter.end()
            icon.addPixmap(pixmap)

        self._dedicated_output_icon_cache[cache_key] = icon
        return icon

    def _maya_tab_icon(self):
        if self._maya_tab_icon_cache is not None:
            return self._maya_tab_icon_cache
        icon = QIcon()
        source = QPixmap(icons.get('maya_color', icons['maya']))
        if not source.isNull():
            size = QSize(14, 14)
            for scale in (1, 2):
                pixmap = source.scaled(
                    size * scale,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
                pixmap.setDevicePixelRatio(scale)
                icon.addPixmap(pixmap)
        self._maya_tab_icon_cache = icon
        return icon

    def _combined_tab_icon(self, show_mel, show_dedicated, colors=None):
        if not show_mel and not show_dedicated:
            return QIcon()
        if show_mel and not show_dedicated:
            return self._maya_tab_icon()
        if show_dedicated and not show_mel:
            return self._dedicated_output_icon(colors)

        dedicated_icon = self._dedicated_output_icon(colors)
        maya_icon = self._maya_tab_icon()
        palette_colors = colors or self._current_tab_colors or design.defaultColors
        raw = palette_colors.get(
            'tab_selected_text',
            palette_colors.get(
                'line_num_text',
                palette_colors.get('tab_text', (175, 175, 175)),
            ),
        )
        cache_key = str(raw)
        cached = self._combined_tab_icon_cache.get(cache_key)
        if cached is not None:
            return cached

        icon = QIcon()
        size = QSize(31, 14)
        for scale in (1, 2):
            pixmap = QPixmap(size * scale)
            pixmap.setDevicePixelRatio(scale)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.drawPixmap(0, 0, maya_icon.pixmap(QSize(14, 14)))
            painter.drawPixmap(17, 0, dedicated_icon.pixmap(QSize(14, 14)))
            painter.end()
            icon.addPixmap(pixmap)
        self._combined_tab_icon_cache[cache_key] = icon
        return icon

    def update_tab_output_indicator(self, index):
        if index < 0 or index >= self.count():
            return
        container = self.widget(index)
        if container is None:
            return
        if hasattr(self.p, 'tab_uses_dedicated_output'):
            dedicated = self.p.tab_uses_dedicated_output(container)
        else:
            dedicated = bool(getattr(container, 'has_dedicated_output', False))
        is_mel = bool(hasattr(container, 'is_mel') and container.is_mel())
        self.setTabIcon(index, self._combined_tab_icon(is_mel, dedicated, self._current_tab_colors))

    def update_all_tabs_output_indicators(self):
        for i in range(self.count()):
            self.update_tab_output_indicator(i)

    def toggle_current_tab_dedicated_output(self):
        index = self.currentIndex()
        if index < 0 or not hasattr(self.p, 'set_tab_dedicated_output'):
            return
        if (
            hasattr(self.p, 'perTabOutput_act')
            and self.p.perTabOutput_act.isChecked()
        ):
            return
        widget = self.widget(index)
        enabled = not bool(getattr(widget, 'has_dedicated_output', False))
        self.p.set_tab_dedicated_output(index, enabled)

    def apply_tab_style(self, colors=None):
        if not colors:
            colors = design.defaultColors

        self._current_tab_colors = colors
        self._use_theme_font_on_tab_label = colors.get('use_theme_font_on_tab_label', True)

        for i in range(self.count()):
            cont = self.widget(i)
            if hasattr(cont, '_custom_close_btn') and hasattr(cont._custom_close_btn, 'set_colors'):
                cont._custom_close_btn.set_colors(colors)
        self.update_all_tabs_output_indicators()

        tab_text_size = colors.get('tab_text_size', None)
        if tab_text_size is not None:
            self._tab_text_size = float(tab_text_size)
        elif 'textsize' in colors:
            self._tab_text_size = float(colors['textsize'])
        else:
            self._tab_text_size = 10.0

        ss = self.styleSheet()
        font_match = re.search(r'/\*TAB_FONT_START\*/.*/\*TAB_FONT_END\*/', ss, flags=re.DOTALL)
        new_ss = font_match.group(0) if font_match else ''
        if new_ss != ss:
            self.setStyleSheet(new_ss)

    def undo(self):
        self.current().undo()

    def redo(self):
        self.current().redo()

    def cut(self):
        self.current().cut()

    def copy(self):
        self.current().copy()

    def showClipboardManager(self):
        if hasattr(self.current(), 'show_clipboard_popup'):
            self.current().show_clipboard_popup()

    def switch_to_tab_index(self, index):
        if hasattr(self.p, 'quickTabSwitching_act') and not self.p.quickTabSwitching_act.isChecked():
            return
        if 0 <= index < self.count():
            self.setCurrentIndex(index)
            current_widget = self.widget(index)
            if current_widget and hasattr(current_widget, 'edit'):
                current_widget.edit.setFocus()

    def _apply_tab_font(self, font):
        use_theme_font = getattr(self, '_use_theme_font_on_tab_label', True)
        if use_theme_font:
            tab_font = QFont(font)
            family = tab_font.family()
        else:
            tab_font = QApplication.font("QTabBar")
            family = tab_font.family() or "sans-serif"

        pt_size = tab_font.pointSizeF()
        custom_size = getattr(self, '_tab_text_size', None)
        if custom_size is None:
            if pt_size > 0:
                custom_size = pt_size * 0.8
            else:
                custom_size = tab_font.pixelSize() * 0.8 if tab_font.pixelSize() > 0 else 10.0

        if pt_size > 0:
            tab_font.setPointSizeF(custom_size)
            size_css = "font-size: %spt;" % custom_size
        else:
            px_size = tab_font.pixelSize()
            if px_size > 0:
                tab_font.setPixelSize(int(custom_size))
                size_css = "font-size: %spx;" % int(custom_size)
            else:
                size_css = ""

        self._tab_label_font = QFont(tab_font)
        self.tabBar().setFont(tab_font)

        css = "\n/*TAB_FONT_START*/\nQTabBar::tab { font-family: '%s'; %s }\nQTabBar::scroller { width: 0px; }\n/*TAB_FONT_END*/\n" % (family, size_css)
        old_ss = self.styleSheet()
        ss = re.sub(r'/\*TAB_FONT_START\*/.*/\*TAB_FONT_END\*/', '', old_ss, flags=re.DOTALL)
        new_ss = ss + css
        if new_ss != old_ss:
            self.setStyleSheet(new_ss)

    def render_whitespace(self, state):
        for current_edit in self._iter_editors():
            current_edit.render_whitespace(state)

    def wordWrap(self, state):
        for current_edit in self._iter_editors():
            current_edit.wordWrap(state)
        # update line numbers
        self.update()

    def set_font(self, font):
        self._apply_tab_font(font)
        for current_edit in self._iter_editors():
            current_edit.setFont(font)

    def set_start_font(self, font_d=None):
        if font_d:
            family = font_d.get('family', 'monospace')
            size = font_d.get('pointSize', 10)
            weight = font_d.get('weight', -1)
            italic = font_d.get('italic', False)

            if family:
                font = QFont(family, size, weight, italic)
                font.setStyleHint(QFont.Monospace)
                self._apply_tab_font(font)
        for current_edit in self._iter_editors():
            current_edit.set_start_font(font_d)

    def paste(self):
        self.current().paste()

    def search(self, text=None, case_sensitive=False):
        if text:
            if not hasattr(self, 'lastSearch') or len(self.lastSearch) < 3:
                self.lastSearch = [text, 0, case_sensitive]
            if text == self.lastSearch[0] and case_sensitive == self.lastSearch[2]:
                self.lastSearch[1] += 1
            else:
                self.lastSearch = [text, 0, case_sensitive]
            self.lastSearch[1] = self.current().selectWord(text, self.lastSearch[1], case_sensitive=case_sensitive)

    def replace(self, parts, case_sensitive=False):
        find, rep = parts
        if not find:
            return
        if (
            not hasattr(self, 'lastSearch')
            or len(self.lastSearch) < 3
            or self.lastSearch[0] != find
            or self.lastSearch[2] != case_sensitive
        ):
            self.lastSearch = [find, 0, case_sensitive]
        self.lastSearch[1] = self.current().selectWord(find, self.lastSearch[1], rep, case_sensitive=case_sensitive)
        self.current().selectWord(find, self.lastSearch[1], case_sensitive=case_sensitive)

    def replaceAll(self, parts, case_sensitive=False):
        find, rep = parts
        self.current().replaceAll(find, rep, case_sensitive=case_sensitive)

    def move_line_up(self):
        self.current().move_line_up()

    def move_line_down(self):
        self.current().move_line_down()

    def selectLine(self):
        self.current().select_line()

    def comment(self):
        self.current().commentSelected()

    def addQuotes(self):
        prefer_single_quotes = self.p.preferSingleQuotes_act.isChecked() if hasattr(self.p, 'preferSingleQuotes_act') else False
        self.current().addQuotesSelected(prefer_single_quotes)

    def fString(self):
        prefer_single_quotes = self.p.preferSingleQuotes_act.isChecked() if hasattr(self.p, 'preferSingleQuotes_act') else False
        self.current().fStringSelected(prefer_single_quotes)

    def selectNextOccurrence(self):
        self.current().select_next_occurrence()

    def selectAllOccurrences(self):
        self.current().select_all_occurrences()

    def nextSelection(self):
        self.current().next_selection()

    def previousSelection(self):
        self.current().previous_selection()

    def addCursorsToLineEnds(self):
        self.current().add_cursors_to_line_ends()

    def addCursorAbove(self):
        self.current().add_cursor_above()

    def addCursorBelow(self):
        self.current().add_cursor_below()

    def joinLines(self):
        current = self.current()
        if current is not None:
            current.join_lines()

    def insertLineAbove(self):
        current = self.current()
        if current is not None:
            current.insert_line_above()

    def insertLineBelow(self):
        current = self.current()
        if current is not None:
            current.insert_line_below()

    def transformCase(self, mode):
        current = self.current()
        if current is not None:
            current.transform_case(mode)

    def indentLines(self):
        current = self.current()
        if current is not None:
            current.indent_lines()

    def unindentLines(self):
        current = self.current()
        if current is not None:
            current.unindent_lines()



    def yes_no_question(self, question, default_button=QMessageBox.Yes):
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Warning)
        msg_box.setWindowTitle("Multi Script Editor")
        msg_box.setText(question)
        yes_button = msg_box.addButton("Yes", QMessageBox.YesRole)
        no_button = msg_box.addButton("No", QMessageBox.NoRole)
        button = yes_button if default_button == QMessageBox.Yes else no_button
        msg_box.setDefaultButton(button)
        button.setFocus()
        self._apply_parent_theme_font(msg_box)
        enable_message_box_keyboard_navigation(msg_box, default_button=button)
        msg_box.exec_()
        return msg_box.clickedButton() == yes_button


class EditorTabContainer(QWidget):
    def __init__(
        self,
        text,
        parent,
        desk,
        file_path=None,
        fallback_name="Untitled",
        language=None,
    ):
        super(EditorTabContainer, self).__init__()
        self.file_path = file_path
        self.language = language.lower() if isinstance(language, str) and language.strip() else None
        self.has_dedicated_output = False
        self.output_widget = None
        self.setMinimumWidth(0)
        self.setContentsMargins(0, 0, 0, 0)

        vbox = QVBoxLayout(self)
        vbox.setSpacing(0)
        vbox.setContentsMargins(0, 0, 0, 0)

        # Breadcrumbs Bar
        self.breadcrumbs = BreadcrumbBar(
            self,
            file_path=file_path,
            fallback_name=fallback_name,
            theme_colors=getattr(parent, '_current_colors_cache', None),
            font=getattr(parent, 'current_outline_font', None),
        )
        self.breadcrumbs.symbolSelected.connect(self._on_breadcrumb_symbol_selected)
        self.breadcrumbs.fileSelected.connect(self._on_breadcrumb_file_selected)
        show_b = False
        if hasattr(parent, 'showBreadcrumbs_act'):
            show_b = parent.showBreadcrumbs_act.isChecked()
        self.breadcrumbs.setVisible(show_b)
        vbox.addWidget(self.breadcrumbs)

        editor_hbox = QHBoxLayout()
        editor_hbox.setSpacing(0)
        editor_hbox.setContentsMargins(0, 2, 0, 0)

        # Input widget
        file_extension = self.effective_extension() or None
        self.edit = inputWidget.inputClass(
            parent,
            desk,
            file_extension=file_extension,
        )
        if text:
            self.edit.addText(text)
            self.edit.document().clearUndoRedoStacks()
            self.edit.document().setModified(False)
        self.lineNum = numBarWidget.lineNumberBarClass(self.edit, self)
        self.lineNum.setContentsMargins(0, 0, 0, 0)
        self.edit.updateRequest.connect(self.lineNum.update_from_editor)
        self.edit.document().blockCountChanged.connect(lambda: self.lineNum.update())
        self.edit.cursorPositionChanged.connect(self.lineNum.request_repaint)
        self.edit.cursorPositionChanged.connect(self._on_cursor_changed_update_breadcrumbs)
        self.lineNum.update()
        self._initial_horizontal_scroll_pending = True

        editor_hbox.addWidget(self.lineNum)
        editor_hbox.addWidget(self.edit)

        vbox.addLayout(editor_hbox)

    def effective_extension(self):
        if self.file_path:
            return os.path.splitext(self.file_path)[1].lower()
        if self.language == 'mel':
            return '.mel'
        return ''

    def is_mel(self):
        return self.effective_extension() == '.mel'

    def showEvent(self, event):
        super(EditorTabContainer, self).showEvent(event)
        if self._initial_horizontal_scroll_pending:
            QTimer.singleShot(0, self._restore_initial_horizontal_scroll)

    def _restore_initial_horizontal_scroll(self):
        if not self.isVisible():
            return
        self._initial_horizontal_scroll_pending = False
        self.edit.reset_horizontal_scroll_for_cursor()

    def _on_cursor_changed_update_breadcrumbs(self):
        line_num = self.edit.textCursor().blockNumber() + 1
        self.breadcrumbs.set_cursor_line(line_num)

    def _on_breadcrumb_symbol_selected(self, line):
        if line:
            block = self.edit.document().findBlockByNumber(line - 1)
            if block.isValid():
                cursor = self.edit.textCursor()
                cursor.setPosition(block.position())
                self.edit.setTextCursor(cursor)
                self.edit.centerCursor()
                self.edit.highlight_current_line()
                self.edit.setFocus()

    def _on_breadcrumb_file_selected(self, file_path):
        if not file_path or not os.path.exists(file_path):
            return

        parent = getattr(self.edit, 'p', None)
        if not parent:
            return

        if hasattr(parent, 'tab'):
            tab_widget = parent.tab
            for i in range(tab_widget.count()):
                container = tab_widget.widget(i)
                if container and getattr(container, 'file_path', None) == file_path:
                    tab_widget.setCurrentIndex(i)
                    return

        if hasattr(parent, 'openRecentFile'):
            parent.openRecentFile(file_path)

        self.edit.setFocus()

if __name__ == '__main__':
    app = QApplication([])
    w = tabWidgetClass()
    w.show()
    app.exec_()
