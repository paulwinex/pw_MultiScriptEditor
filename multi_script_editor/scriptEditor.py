import ctypes
import os
import sys
import webbrowser
from copy import deepcopy
from functools import partial

root_path = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(root_path)
# Only needed when this file is run directly as a script.
if not __package__ and project_root not in sys.path:
    sys.path.insert(0, project_root)
vendor_path = os.path.join(root_path, 'vendor')
if vendor_path not in sys.path:
    sys.path.insert(0, vendor_path)

import random
import time
from uuid import uuid4

from multi_script_editor import __version__, managers
import multi_script_editor.vendor.Qt
from multi_script_editor import vendor
from multi_script_editor.core.execution_manager import ExecutionManager
from multi_script_editor.core.file_utils import (
    read_file_text,
    read_file_text_with_info,
    write_file_text_atomic,
)
from multi_script_editor.core.json_store import read_json
from multi_script_editor.core.outline_parser import OutlineParser
from multi_script_editor.core.shortcut_model import ShortcutProfilesModel
from multi_script_editor.core.session_model import (
    get_restored_modified_state,
    get_session_editor_state,
    prepare_tabs_for_session_save,
)
from multi_script_editor.core.settings_model import FileStateModel, SettingsModel, SnippetsModel, ThemesModel
from multi_script_editor.docs.constants import HELP_TEXT
from multi_script_editor.icons import icons
from multi_script_editor.presenters.main_presenter import MainPresenter
from multi_script_editor.style.links import links
from multi_script_editor.vendor.help import get_help
from multi_script_editor.vendor.Qt.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from multi_script_editor.vendor.Qt.QtGui import QColor, QFont, QIcon, QKeySequence, QPalette, QTextCursor
from multi_script_editor.vendor.Qt.QtWidgets import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFontDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QShortcut,
    QSplitter,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from multi_script_editor.widgets import (
    about,
    findWidget,
    gotoLineWidget,
    outputWidget,
    shortcuts,
    snippetWidget,
    symbolWidget,
    themeEditor,
)
from multi_script_editor.widgets.commandPaletteWidget import (
    CommandPaletteWidget,
    record_menu_action_recent,
)
from multi_script_editor.widgets.diff_dialog import CompareWidget
from multi_script_editor.widgets.gitPopupWidget import GitPopupWidget
from multi_script_editor.widgets.main_window_builder import ScriptEditorUIBuilder
from multi_script_editor.widgets.message_box_utils import enable_message_box_keyboard_navigation
from multi_script_editor.widgets.pythonSyntax import design
from multi_script_editor.core.git_manager import GitManager
from multi_script_editor.core.language_registry import (
    LANGUAGE_NAME_BY_EXTENSION as _LANGUAGE_BY_EXTENSION,
    build_file_dialog_filter,
    is_extension_executable,
)

FILE_DIALOG_FILTER_STRING = build_file_dialog_filter()

_STATUS_UPDATE_CURSOR = 1
_STATUS_UPDATE_DOCUMENT = 2
_STATUS_UPDATE_CONTEXT = 4
_STATUS_UPDATE_ALL = (
    _STATUS_UPDATE_CURSOR
    | _STATUS_UPDATE_DOCUMENT
    | _STATUS_UPDATE_CONTEXT
)


def _set_widget_stylesheet(widget, css):
    getter = getattr(widget, 'styleSheet', None)
    if callable(getter):
        current = getter()
        if isinstance(current, str) and current == css:
            return
    widget.setStyleSheet(css)


class scriptEditorClass(QMainWindow):
    execute_command_requested = Signal(str, bool)
    startup_script_requested = Signal(str, bool)
    query_command_requested = Signal(str)
    mel_query_command_requested = Signal(str)
    update_outline_requested = Signal(str, str)
    save_settings_requested = Signal(dict)
    load_settings_requested = Signal()

    def __init__(self, parent=None, *, settings_dir=None, compact=False, isolated=False, embedded=False):
        super(scriptEditorClass, self).__init__(parent)
        self.settings_dir = settings_dir or os.environ.get('MSE_SETTINGS_DIR')
        self.compact = bool(compact)
        self._isolated = bool(isolated)
        self._embedded = bool(embedded)
        if self._embedded:
            self.setWindowFlags(Qt.Widget)
        if self._isolated:
            # Embedded editors must never schedule or run the user's startup script.
            self._startup_script_scheduled = True
        py_ver = sys.version.split(' ')[0]
        self.ver = f"{__version__} · Python-{py_ver} · {vendor.Qt.__binding__}-{vendor.Qt.__binding_version__}"

        # State variables initialized before building the UI
        self._startup_in_progress = True
        self._current_settings = {}
        self._shortcut_profiles_model = ShortcutProfilesModel(
            folder=SettingsModel(owner=self, read_only=self._isolated)._get_user_pref_folder()
        )
        self._default_shortcut_mapping = {}
        self._session_shutdown_saved = False
        self._pending_status_bar_updates = 0
        main_namespace = __import__('__main__').__dict__
        self.namespace = dict(main_namespace) if self._isolated else main_namespace
        self.dial = None

        # Build and wire the entire main window UI
        ScriptEditorUIBuilder.setup_ui(self)
        if hasattr(self, 'menubar') and self.menubar:
            self.menubar.triggered.connect(self._record_menu_action_recent)

        defaults = {
            'self_main': self,
            'self_version': self.ver,
            'self_output': self.out,
            'self_help': self.mse_help,
            'self_context': managers.context,
        }
        if self._isolated:
            self.namespace.update(defaults)
        else:
            self.updateNamespace(defaults)

        # Runtime timers
        self.outline_timer = QTimer(self)
        self.outline_timer.setSingleShot(True)
        self.outline_timer.timeout.connect(self._updateOutlineNow)

        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self.autoSave)
        if not self._isolated:
            self.autosave_timer.start(60000)

        self.session_save_timer = QTimer(self)
        self.session_save_timer.setSingleShot(True)
        self.session_save_timer.timeout.connect(self.autoSave)

        self.status_bar_timer = QTimer(self)
        self.status_bar_timer.setSingleShot(True)
        self.status_bar_timer.timeout.connect(self._updateStatusBarInfo)

        app = QApplication.instance()
        if not self._isolated and app and hasattr(app, 'aboutToQuit'):
            app.aboutToQuit.connect(self._save_session_on_app_quit)

        if hasattr(self, 'explorer_widget'):
            self.explorer_widget.options_changed.connect(self.saveSettings)
        if hasattr(self, 'outline_widget'):
            self.outline_widget.options_changed.connect(self.saveSettings)

        self.tab.currentChanged.connect(self.statusBar().clearMessage)
        self.tab.currentChanged.connect(self._sync_active_output_for_current_tab)
        if getattr(self, 'shared_out', None) is not None and hasattr(self.shared_out, 'font_size_changed'):
            self.shared_out.font_size_changed.connect(self._on_output_font_size_changed)
        self.tab.currentChanged.connect(self.updateStatusBarInfo)
        self.tab.currentChanged.connect(self.updateGitStatusBarInfo)
        self.tab.currentChanged.connect(self._on_tab_changed_sync_explorer)
        self.tab.currentChanged.connect(self._on_tab_changed_sync_outline)
        self.tab.currentChanged.connect(self._schedule_session_autosave)
        self.tab.tabCloseRequested.connect(self._schedule_session_autosave)
        self.tab.tabBar().tabMoved.connect(self._schedule_session_autosave)
        self.wordWrap_act.toggled.connect(self.updateStatusBarInfo)

        # start
        self._initializing_theme = True
        self._exec_manager = ExecutionManager()
        self.appContextMenu()
        self._presenter = MainPresenter(self, self._exec_manager)
        if not self._isolated:
            self.fillSessionsMenu()
            self.fillSnippetsMenu()
        if self._isolated:
            self.tab.addNewTab('startup_script.py', '')
        else:
            self.loadSession()
        if self.tab.count() > 0 and not self.compact:
            QTimer.singleShot(100, self._focus_initial_tab)
        if not self._isolated:
            self.fillThemeMenu()
        current_theme = self._current_settings.get('theme', 'Multi Script Editor')
        self._initializing_theme = False
        self.applyTheme(current_theme)
        self._sync_active_output_for_current_tab()
        self.tab.update_all_tabs_output_indicators()
        dcc_bridge = getattr(self, '_dcc_log_bridge', None)
        if dcc_bridge is not None:
            dcc_bridge.flush_initial_history()
        if not self._isolated:
            self.addArgs()
        self.updateStatusBarInfo()
        self.tab.currentChanged.connect(self.applyCompactLayout)
        self.applyCompactLayout()
        if self._isolated:
            self._configure_isolated_shortcuts()
        self._startup_in_progress = False
        if hasattr(self, 'tab') and hasattr(self.tab, '_install_app_event_filter'):
            self.tab._install_app_event_filter()

    def _configure_isolated_shortcuts(self):
        """Restrict isolated embedded editors to local editing shortcuts only."""
        for attr in ('_recent_files_sc', '_open_tabs_sc'):
            shortcut = getattr(self, attr, None)
            if shortcut is not None:
                shortcut.setEnabled(False)
                shortcut.setKey(QKeySequence())

        if hasattr(self, 'tab'):
            tab_shortcuts = list(self.tab.findChildren(QShortcut))
            for shortcut in getattr(self.tab, '_tab_shortcuts', ()):
                if shortcut not in tab_shortcuts:
                    tab_shortcuts.append(shortcut)
            for shortcut in tab_shortcuts:
                shortcut.setEnabled(False)
                shortcut.setKey(QKeySequence())
            if getattr(self.tab, 'new_tab_button', None) is not None:
                self.tab.new_tab_button.setShortcut(QKeySequence())

        disabled_action_attrs = (
            'execAll_act',
            'execLine_act',
            'execSel_act',
            'clearHistory_act',
            'clear_exec_act',
            'dir_act',
            'help_act',
            'print_act',
            'type_act',
            'clipboardManager_act',
            'load_act',
            'save_act',
            'saveAs_act',
            'saveSeccion_act',
            'saveOutputAs_act',
            'saveOutputToTab_act',
            'closeAllTabs_act',
            'diffTool_act',
            'quit_act',
            'compactMode_act',
            'toggleMenus_act',
            'toggleEditorToolbar_act',
            'showOutput_act',
            'outputBottom_act',
            'perTabOutput_act',
            'showExecutionNavigation_act',
            'recordExecutionTime_act',
            'showExplorer_act',
            'showOutline_act',
            'showBreadcrumbs_act',
            'always_ontop_act',
            'highDpiScaling_act',
            'commandPalette_act',
            'gitAction_act',
            'shortcuts_act',
            'editTheme_act',
            'startupScript_act',
            'set_font_act',
            'settingsFile_act',
            'manageSnippet_act',
            'quick_help_act',
            'versionControl_act',
            'out_wordWrap_act',
        )
        for attr in disabled_action_attrs:
            act = getattr(self, attr, None)
            if act is not None:
                act.setEnabled(False)
                act.setShortcuts([])
                act.setProperty('activeContextualShortcuts', [])

        existing_actions = set(self.actions())
        for act in self.findChildren(QAction):
            if not act.isEnabled() or not act.shortcuts():
                continue
            if act.shortcutContext() in (Qt.WindowShortcut, Qt.ApplicationShortcut):
                act.setShortcutContext(Qt.WidgetWithChildrenShortcut)
                if act not in existing_actions:
                    self.addAction(act)
                    existing_actions.add(act)

    @property
    def out(self):
        stack = getattr(self, 'output_stack', None)
        if stack is not None:
            current = stack.currentWidget()
            if current is not None:
                return current
        return getattr(self, 'shared_out', None)

    @property
    def output_navigation(self):
        output = self.out
        return output.execution_navigation if output is not None else None

    def iter_outputs(self):
        seen = set()
        shared = getattr(self, 'shared_out', None)
        if shared is not None:
            seen.add(id(shared))
            yield shared
        stack = getattr(self, 'output_stack', None)
        if stack is not None:
            for index in range(stack.count()):
                widget = stack.widget(index)
                if widget is not None and id(widget) not in seen:
                    seen.add(id(widget))
                    yield widget

    def tab_uses_dedicated_output(self, container):
        if container is None:
            return False
        global_enabled = (
            hasattr(self, 'perTabOutput_act')
            and self.perTabOutput_act.isChecked()
        )
        return bool(global_enabled or getattr(container, 'has_dedicated_output', False))

    def _create_output_widget(self, tab_label=None):
        theme_name = self._current_settings.get('theme', 'Multi Script Editor')
        colors = getattr(self, '_current_colors_cache', None)
        qss = getattr(self, '_current_editor_style_cache', None)
        main_css = getattr(self, '_current_main_css_cache', qss)
        output = outputWidget.outputClass(
            theme=theme_name,
            settings_dir=self.settings_dir,
            stop_button=self.stop_button,
            isolated=getattr(self, '_isolated', False),
        )
        output.applyHightLighter(theme_name, qss=qss, colors=colors)
        if qss:
            output.setStyleSheet(qss)
        out_font_data = getattr(self, '_current_out_font_data', None)
        if out_font_data:
            output.set_start_font(out_font_data)
        elif getattr(self, 'shared_out', None) is not None:
            output.setFont(QFont(self.shared_out.font()))
            output.fs = self.shared_out.getFontSize()
        output.font_size_changed.connect(self._on_output_font_size_changed)
        output.wordWrap(self.out_wordWrap_act.isChecked())
        output.render_whitespace(self.whitespace_act.isChecked())
        output.execution_navigation.setVisible(
            self.showExecutionNavigation_act.isChecked()
        )
        output.execution_navigation.setStyleSheet(main_css or '')
        output.apply_scope_theme(colors)
        output.sync_navigation_font()
        label = tab_label or 'Tab'
        output.set_scope(
            label,
            dedicated=True,
            tooltip=f'Dedicated output window for tab "{label}"',
        )
        self.output_stack.addWidget(output)
        return output

    def _on_output_font_size_changed(self, size):
        if getattr(self, '_syncing_output_font_size', False):
            return
        self._syncing_output_font_size = True
        try:
            if getattr(self, '_current_out_font_data', None):
                self._current_out_font_data['pointSize'] = size
            for output in self.iter_outputs():
                if output.getFontSize() != size:
                    output.setFontSize(size)
        finally:
            self._syncing_output_font_size = False

    def refresh_tab_output_scope(self, container):
        if container is None:
            return
        output = getattr(container, 'output_widget', None)
        if output is None or output is self.shared_out:
            return
        index = self.tab.indexOf(container)
        label = self.tab.tabText(index) if index >= 0 else 'Tab'
        output.set_scope(
            label,
            dedicated=True,
            tooltip=f'Dedicated output window for tab "{label}"',
        )

    def ensure_tab_output(self, container):
        if container is None or not self.tab_uses_dedicated_output(container):
            return self.shared_out
        output = getattr(container, 'output_widget', None)
        if output is None:
            index = self.tab.indexOf(container)
            label = self.tab.tabText(index) if index >= 0 else 'Tab'
            output = self._create_output_widget(tab_label=label)
            container.output_widget = output
        else:
            self.refresh_tab_output_scope(container)
        return output

    def get_execution_output(self):
        self._sync_active_output_for_current_tab()
        return self.out

    def _sync_active_output_for_current_tab(self, *_args):
        if not hasattr(self, 'output_stack') or not hasattr(self, 'tab'):
            return
        container = self.tab.currentWidget()
        if container is not None and self.tab_uses_dedicated_output(container):
            target = self.ensure_tab_output(container)
        else:
            target = self.shared_out
            self.shared_out.set_scope(
                'Shared',
                dedicated=False,
                tooltip='Shared output window for tabs without a dedicated output',
            )
        if self.output_stack.currentWidget() is not target:
            self.output_stack.setCurrentWidget(target)
        if hasattr(self, 'namespace'):
            self.namespace['self_output'] = target

    def discard_tab_output(self, container):
        if container is None:
            return
        output = getattr(container, 'output_widget', None)
        container.output_widget = None
        if output is not None and output is not getattr(self, 'shared_out', None):
            if hasattr(self, 'output_stack'):
                if self.output_stack.currentWidget() is output:
                    self.output_stack.setCurrentWidget(self.shared_out)
                self.output_stack.removeWidget(output)
            output.mark_discarded()
            if hasattr(self, 'namespace') and self.namespace.get('self_output') is output:
                self.namespace['self_output'] = self.out

    def set_tab_dedicated_output(self, index, enabled):
        if index < 0 or index >= self.tab.count():
            return
        container = self.tab.widget(index)
        if container is None:
            return
        container.has_dedicated_output = bool(enabled)
        if not enabled and not self.perTabOutput_act.isChecked():
            self.discard_tab_output(container)
        self.tab.update_tab_output_indicator(index)
        if index == self.tab.currentIndex():
            self._sync_active_output_for_current_tab()
        self._schedule_session_autosave()

    def togglePerTabOutput(self, state=None):
        if state is None:
            state = self.perTabOutput_act.isChecked()
        state = bool(state)
        self.perTabOutput_act.setChecked(state)
        if not state:
            for index in range(self.tab.count()):
                container = self.tab.widget(index)
                if container is not None and not getattr(container, 'has_dedicated_output', False):
                    self.discard_tab_output(container)
        self.tab.update_all_tabs_output_indicators()
        self._sync_active_output_for_current_tab()
        if not getattr(self, '_loading_settings', False):
            self.saveSettings()

    def toggleOutputWordWrap(self, state=None):
        if state is None:
            state = self.out_wordWrap_act.isChecked()
        for output in self.iter_outputs():
            output.wordWrap(state)

    def setExecutionNavigationVisible(self, visible):
        visible = bool(visible)
        for output in self.iter_outputs():
            output.execution_navigation.setVisible(visible)

    def toggleCompactMode(self, checked):
        self.compact = checked
        self.applyCompactLayout()
        current = self.tab.current()
        if current is not None:
            current.setFocus()

    def applyCompactLayout(self, *_args):
        self.compactMode_act.setChecked(self.compact)
        widgets = [self.menubar, self.editor_toolbar, self.toolBar,
                   self.out_ly.parentWidget(), self.sidebar_tab_widget, self.statusBar(),
                   self.tab.tabBar(), self.tab.corner_widget]
        right_corner = getattr(self.tab, 'right_corner_widget', None)
        if right_corner is not None:
            widgets.append(right_corner)
        if self.compact:
            if not hasattr(self, '_compact_visibility'):
                self._compact_visibility = [(widget, widget.isHidden()) for widget in widgets]
            for widget in widgets:
                widget.hide()
        elif hasattr(self, '_compact_visibility'):
            for widget, hidden in self._compact_visibility:
                widget.setVisible(not hidden)
            del self._compact_visibility
        else:
            return
        for index in range(self.tab.count()):
            self.tab.widget(index).breadcrumbs.setVisible(
                not self.compact and self.showBreadcrumbs_act.isChecked()
            )

    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.refresh_git_status()
        elif (
            event.type() == QEvent.ParentChange
            and managers.context == 'nuke'
            and not self.isWindow()
            and self.parentWidget() is not None
        ):
            nuke_mgr = sys.modules.get('multi_script_editor.managers._nuke')
            if nuke_mgr is not None and hasattr(nuke_mgr, 'clear_nuke_panel_margins'):
                nuke_mgr.clear_nuke_panel_margins(self)
        super(scriptEditorClass, self).changeEvent(event)

    def refresh_git_status(self):
        if getattr(self, '_version_control_enabled', False):
            if hasattr(self, 'tab') and hasattr(self.tab, 'update_all_tabs_git_status'):
                self.tab.update_all_tabs_git_status()
            self.updateGitStatusBarInfo()
        else:
            self.lbl_git.setVisible(False)
            if hasattr(self, 'tab') and hasattr(self.tab, 'update_all_tabs_git_status'):
                has_stale_git_status = any(
                    getattr(self.tab.widget(i), '_git_status_info', None) is not None
                    for i in range(self.tab.count())
                )
                if has_stale_git_status:
                    self.tab.update_all_tabs_git_status()

    def showStatusMessage(self, msg):
        self.lbl_msg.setText(msg)

    def _schedule_status_bar_update(self, updates):
        self._pending_status_bar_updates = (
            getattr(self, '_pending_status_bar_updates', 0)
            | updates
        )
        self.status_bar_timer.start(50)

    def updateStatusBarInfo(self, *args):
        self._schedule_status_bar_update(_STATUS_UPDATE_ALL)

    def updateCursorStatusBarInfo(self, *args):
        self._schedule_status_bar_update(_STATUS_UPDATE_CURSOR)

    def updateDocumentStatusBarInfo(self, *args):
        self._schedule_status_bar_update(
            _STATUS_UPDATE_CURSOR | _STATUS_UPDATE_DOCUMENT
        )

    def _updateStatusBarInfo(self):
        updates = (
            getattr(self, '_pending_status_bar_updates', 0)
            or _STATUS_UPDATE_ALL
        )
        self._pending_status_bar_updates = 0

        idx = self.tab.currentIndex()
        if idx < 0:
            self.lbl_lang.setText("")
            self.lbl_lines.setText("0 lines")
            self.lbl_cursor.setText("Ln 1, Col 1")
            if hasattr(self, 'diffTool_act'):
                self.diffTool_act.setEnabled(False)
            return

        w = self.tab.widget(idx)
        if not w or not hasattr(w, 'edit'):
            return

        if updates & _STATUS_UPDATE_CURSOR:
            cursor = w.edit.textCursor()
            line = cursor.blockNumber() + 1
            col = cursor.columnNumber() + 1
            self.lbl_cursor.setText(f"Ln {line}, Col {col}")

            multi_cursor = getattr(
                w.edit,
                'multi_cursor_manager',
                None,
            )
            if multi_cursor and multi_cursor.has_cursors():
                count = len(multi_cursor.multi_cursors)
                if getattr(multi_cursor, 'is_auto_populated', False):
                    self.lbl_msg.setText(f"{count} occurrences")
                else:
                    self.lbl_msg.setText(
                        f"{count} occurrences selected"
                    )
            else:
                self.lbl_msg.setText("")

        if updates & _STATUS_UPDATE_DOCUMENT:
            total_lines = w.edit.document().blockCount()
            self.lbl_lines.setText(f"{total_lines} lines")

        if updates & _STATUS_UPDATE_CONTEXT:
            wrap_state = (
                "ON" if self.wordWrap_act.isChecked() else "OFF"
            )
            self.lbl_wrap.setText(f"Wrap: {wrap_state}")

            file_path = getattr(w, 'file_path', None)
            if hasattr(w, 'effective_extension'):
                ext = w.effective_extension()
            elif file_path:
                ext = os.path.splitext(file_path)[1].lower()
            else:
                ext = ''
            if ext:
                lang = _LANGUAGE_BY_EXTENSION.get(
                    ext,
                    'Plain Text',
                )
            else:
                lang = 'Python'

            self.lbl_lang.setText(lang)

            is_isolated = getattr(self, '_isolated', False)
            can_execute = (
                is_extension_executable(ext, managers.context)
                and not is_isolated
            )
            for act in (
                self.execAll_act,
                self.execLine_act,
                self.execSel_act,
                self.clear_exec_act,
            ):
                if hasattr(self, act.objectName()):
                    act.setEnabled(can_execute)

            has_file_path = bool(
                file_path and os.path.exists(file_path)
            ) and not is_isolated
            if hasattr(self, 'diffTool_act'):
                self.diffTool_act.setEnabled(has_file_path)

    def updateGitStatusBarInfo(self):
        idx = self.tab.currentIndex()
        if idx < 0:
            self.lbl_git.setVisible(False)
            return

        w = self.tab.widget(idx)
        if not w:
            return

        file_path = getattr(w, 'file_path', None)
        if file_path and os.path.exists(file_path) and getattr(self, '_version_control_enabled', False):
            if hasattr(self.tab, 'git_status_for_tab'):
                git_info = self.tab.git_status_for_tab(idx)
            else:
                git_info = GitManager.get_file_status(file_path)
            if not git_info:
                self.lbl_git.setVisible(False)
                return
            if git_info.get('in_repo'):
                branch = git_info.get('branch', 'HEAD')
                status_code = git_info.get('status_code', 'CLEAN')
                self.lbl_git.setText(f"Git: {branch} [{status_code}]")
                self.lbl_git.setToolTip(
                    f"Repo: {git_info.get('repo_root')}\nBranch: {branch}\nStatus: {git_info.get('status_text')}"
                )
                self.lbl_git.setVisible(True)
            else:
                self.lbl_git.setVisible(False)
        else:
            self.lbl_git.setVisible(False)

    def render_whitespace(self, state):
        wrap_state = self.wordWrap_act.isChecked()
        out_wrap_state = self.out_wordWrap_act.isChecked()
        self.tab.render_whitespace(state)
        self.tab.wordWrap(not wrap_state)
        self.tab.wordWrap(wrap_state)
        for output in self.iter_outputs():
            output.render_whitespace(state)
            output.wordWrap(not out_wrap_state)
            output.wordWrap(out_wrap_state)

    def choose_font(self):
        editor_font = self.tab.widget(0).edit.font()
        font_dialog = QFontDialog(self)
        font_dialog.setCurrentFont(editor_font)
        font_dialog.resize(self.width() * 0.8, self.height() * 0.7)
        if hasattr(font_dialog, 'exec'):
            accept_dialog = getattr(font_dialog, 'exec')()
        else:
            accept_dialog = font_dialog.exec_()

        if accept_dialog:
            font = font_dialog.currentFont()

            font_data = {
                "family": font.family(),
                "pointSize": font.pointSize(),
                "weight": font.weight(),
                "italic": font.italic()
            }
            self._temporary_zoom_delta = 0
            self._current_settings['font'] = font_data
            current_theme = self._current_settings.get('theme', 'Multi Script Editor')
            self.applyTheme(current_theme)
            self.saveSettings()

    def show_clear_exec(self):
        if self.clear_exec_act.isChecked():
            self.toolBar.setStyleSheet("""
                QToolBar {
                        border: 1px solid rgba(255, 255, 255, 64);
                        border-radius: 4px;
                        margin: 1px;
                    }
                """)
        else:
            self.toolBar.setStyleSheet("""
                QToolBar {
                        border: 1px solid rgba(255, 255, 255, 0);
                        margin: 1px;
                    }
                """)

    def update_echo_command_action(self, enabled):
        if not hasattr(self, 'print_command_act'):
            return
        if not enabled:
            self.print_command_act.setChecked(False)
        self.print_command_act.setEnabled(bool(enabled))

    def _focus_initial_tab(self):
        if getattr(self, '_session_shutdown_saved', False):
            return
        try:
            current = self.tab.widget(self.tab.currentIndex())
            if current is not None and hasattr(current, 'edit'):
                current.edit.setFocus()
        except RuntimeError:
            pass

    def __del__(self):
        if getattr(self, '_session_shutdown_saved', False):
            return
        if hasattr(self, 'tab'):
            try:
                self.saveSession()
            except RuntimeError:
                pass

    def mse_help(self):
        txt = HELP_TEXT % self.ver
        self.out.appendHtml(txt)
        self.out.moveCursor(QTextCursor.End)
        self.out.ensureCursorVisible()

    def showEvent(self, event):
        super(scriptEditorClass, self).showEvent(event)
        if (
            managers.context == 'nuke'
            and not self.isWindow()
            and self.parentWidget() is not None
        ):
            nuke_mgr = sys.modules.get('multi_script_editor.managers._nuke')
            if nuke_mgr is not None and hasattr(nuke_mgr, 'clear_nuke_panel_margins'):
                nuke_mgr.clear_nuke_panel_margins(self)
        if not getattr(self, '_isolated', False):
            colors = getattr(self, '_current_colors_cache', None)
            if colors is not None:
                self._apply_windows_title_bar(colors)
            data = self._current_settings
            if not data:
                self.saveSettings()
        # Restore scroll positions of active tab once the window is shown
        current_widget = self.tab.currentWidget()
        if current_widget and hasattr(current_widget, 'edit'):
            edit = current_widget.edit
            if hasattr(edit, 'needs_loading_scroll_v'):
                scroll_v = edit.needs_loading_scroll_v
                delattr(edit, 'needs_loading_scroll_v')
                edit.verticalScrollBar().setValue(scroll_v)
        if not getattr(self, '_startup_script_scheduled', False):
            self._startup_script_scheduled = True
            QTimer.singleShot(0, self.runStartupScript)

    def configureStartupScript(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Startup script')
        dialog.setMinimumWidth(560)
        settings = self._current_settings
        dialog_size = settings.get('startup_script_dialog_size')
        if (
            isinstance(dialog_size, (list, tuple))
            and len(dialog_size) == 2
            and all(isinstance(v, (int, float)) and v > 0 for v in dialog_size)
        ):
            dialog.resize(max(560, int(dialog_size[0])), max(320, int(dialog_size[1])))
        else:
            dialog.resize(680, 560)
        layout = QVBoxLayout(dialog)

        enabled = QCheckBox('Enable startup script', dialog)
        enabled.setChecked(settings.get('startup_script_enabled', False))
        enabled.setStatusTip('Run the selected startup script when Multi Script Editor opens')
        layout.addWidget(enabled)

        mode = QComboBox(dialog)
        mode.addItem('File', 'file')
        mode.addItem('Inline code', 'inline')
        mode.addItem('Inline code + File', 'inline_and_file')
        current_mode = settings.get('startup_script_mode', 'file')
        mode_index = mode.findData(current_mode)
        mode.setCurrentIndex(mode_index if mode_index >= 0 else 0)
        mode.setStatusTip('Choose which configured startup script runs')
        layout.addWidget(QLabel('Run:', dialog))
        layout.addWidget(mode)

        file_layout = QHBoxLayout()
        file_path = QLineEdit(settings.get('startup_script_path', ''), dialog)
        file_path.setPlaceholderText('Path to a Python file')
        file_path.setStatusTip('Configured startup script file')
        browse = QPushButton('Browse...', dialog)
        browse.setAutoDefault(False)
        browse.setStatusTip('Choose a startup script file')
        file_layout.addWidget(file_path)
        file_layout.addWidget(browse)
        layout.addWidget(QLabel('File script path:', dialog))
        layout.addLayout(file_layout)

        editors_splitter = QSplitter(Qt.Vertical, dialog)
        editors_splitter.setChildrenCollapsible(False)
        editors_splitter.setHandleWidth(3)

        inline_section = QWidget(editors_splitter)
        inline_section_layout = QVBoxLayout(inline_section)
        inline_section_layout.setContentsMargins(0, 0, 0, 0)
        inline_label = QLabel('Inline script:', inline_section)
        inline_section_layout.addWidget(inline_label)
        inline_editor_index = inline_section_layout.count()

        file_section = QWidget(editors_splitter)
        file_section_layout = QVBoxLayout(file_section)
        file_section_layout.setContentsMargins(0, 0, 0, 0)
        file_label = QLabel('File script:', file_section)
        file_section_layout.addWidget(file_label)
        file_editor_index = file_section_layout.count()

        editors_splitter.addWidget(inline_section)
        editors_splitter.addWidget(file_section)
        layout.addWidget(editors_splitter, 1)

        def _current_inline_code():
            return inline_editor.tab.current()

        def _current_file_code():
            return file_editor.tab.current()

        loaded_file_path = None
        loaded_file_text = ''
        loaded_file_lossy = False
        file_buffer_dirty = False
        suppress_dirty_tracking = False

        def _has_unsaved_file_edits():
            return file_buffer_dirty

        def choose_file():
            path, _ = QFileDialog.getOpenFileName(
                dialog,
                'Select startup script',
                file_path.text() or os.path.expanduser('~'),
                'Python files (*.py *.pyw);;All files (*.*)',
            )
            if path:
                if _has_unsaved_file_edits() and path != loaded_file_path:
                    msg_box = QMessageBox(dialog)
                    msg_box.setWindowTitle('Discard unsaved edits')
                    msg_box.setText(
                        'Discard unsaved edits in the file script editor and load:\n\n{0}'.format(path)
                    )
                    msg_box.setIcon(QMessageBox.Question)
                    msg_box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
                    msg_box.setDefaultButton(QMessageBox.Cancel)
                    self._apply_dialog_font(msg_box, self.menubar.font())
                    enable_message_box_keyboard_navigation(
                        msg_box,
                        default_button=msg_box.button(QMessageBox.Cancel),
                    )
                    reply = msg_box.exec() if hasattr(msg_box, 'exec') else msg_box.exec_()
                    if reply != QMessageBox.Ok:
                        return
                    file_path.setText(path)
                    load_file_editor(force=True)
                else:
                    file_path.setText(path)

        browse.clicked.connect(choose_file)

        buttons = QHBoxLayout()
        run_btn = QPushButton('Run', dialog)
        run_btn.setAutoDefault(False)
        run_btn.setStatusTip('Run the current startup script to test it for errors')
        run_status = QLabel('', dialog)
        run_status.setStatusTip('Result of the last startup script test run')
        buttons.addWidget(run_btn)
        buttons.addWidget(run_status)
        buttons.addStretch(1)
        cancel = QPushButton('Cancel', dialog)
        cancel.setAutoDefault(False)
        cancel.setStatusTip('Discard startup script changes')
        save = QPushButton('Save', dialog)
        save.setAutoDefault(False)
        save.setStatusTip('Save startup script settings')
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        cancel.clicked.connect(dialog.reject)

        # Apply the UI font before inserting embedded editors so their monospace code fonts stay intact.
        self._apply_dialog_font(dialog, self.menubar.font())

        parent_theme = self._current_settings.get('theme', 'Multi Script Editor')

        def _make_compact_editor(parent, status_tip):
            editor = create_editor_instance(
                parent=parent,
                settings_dir=self.settings_dir,
                compact=True,
                isolated=True,
            )
            editor.setWindowFlags(Qt.Widget)
            editor.setMinimumHeight(140)
            editor.setStatusTip(status_tip)
            if editor._current_settings.get('theme') != parent_theme:
                editor.applyTheme(parent_theme)
            return editor

        inline_editor = _make_compact_editor(inline_section, 'Configured inline startup script')
        inline_code = inline_editor.tab.current()
        inline_code.setPlainText(settings.get('startup_script_code', ''))
        inline_code.setPlaceholderText('Python code to run at startup')
        inline_code.setStatusTip('Configured inline startup script')
        inline_code.document().clearUndoRedoStacks()
        inline_code.document().setModified(False)
        inline_section_layout.insertWidget(inline_editor_index, inline_editor, 1)

        file_editor = _make_compact_editor(file_section, 'Configured file startup script')
        file_code = file_editor.tab.current()
        file_code.setStatusTip('Configured file startup script')
        file_section_layout.insertWidget(file_editor_index, file_editor, 1)

        def _on_file_code_changed():
            nonlocal file_buffer_dirty
            if suppress_dirty_tracking:
                return
            text = _current_file_code().toPlainText()
            if loaded_file_path is not None:
                file_buffer_dirty = text != loaded_file_text
            else:
                file_buffer_dirty = bool(text)

        def _set_file_code_text(text):
            nonlocal file_buffer_dirty, suppress_dirty_tracking
            code_edit = _current_file_code()
            suppress_dirty_tracking = True
            try:
                code_edit.setPlainText(text)
                code_edit.document().clearUndoRedoStacks()
                code_edit.document().setModified(False)
                file_buffer_dirty = False
            finally:
                suppress_dirty_tracking = False

        file_code.textChanged.connect(_on_file_code_changed)

        dialog._startup_script_editor = inline_editor
        dialog._startup_script_file_editor = file_editor
        dialog._startup_script_editor_label = inline_label
        dialog._startup_script_file_label = file_label
        dialog._startup_script_inline_section = inline_section
        dialog._startup_script_file_section = file_section
        dialog._startup_script_splitter = editors_splitter
        dialog._startup_script_run_button = run_btn
        dialog._startup_script_run_status = run_status

        def load_file_editor(force=False):
            nonlocal loaded_file_path, loaded_file_text, loaded_file_lossy
            code_edit = _current_file_code()
            path = file_path.text().strip()
            has_unsaved_edits = _has_unsaved_file_edits()
            if not path:
                code_edit.setReadOnly(True)
                code_edit.setPlaceholderText('Select or enter a Python file path to edit its code')
                if force or not has_unsaved_edits:
                    _set_file_code_text('')
                    loaded_file_path = None
                    loaded_file_text = ''
                    loaded_file_lossy = False
            elif os.path.isdir(path):
                code_edit.setReadOnly(True)
                code_edit.setPlaceholderText('Path is a directory; enter a Python file path')
                if force or not has_unsaved_edits:
                    _set_file_code_text('')
                    loaded_file_path = None
                    loaded_file_text = ''
                    loaded_file_lossy = False
            elif os.path.isfile(path):
                if path == loaded_file_path and not force:
                    code_edit.setReadOnly(False)
                    code_edit.setPlaceholderText('Python code in startup script file')
                    return
                if has_unsaved_edits and not force:
                    code_edit.setReadOnly(False)
                    return
                try:
                    content, used_replacement = read_file_text_with_info(path)
                    content = content or ''
                    _set_file_code_text(content)
                    code_edit.setReadOnly(False)
                    code_edit.setPlaceholderText('Python code in startup script file')
                    loaded_file_path = path
                    loaded_file_text = content
                    loaded_file_lossy = used_replacement
                except Exception:
                    _set_file_code_text('')
                    code_edit.setReadOnly(True)
                    code_edit.setPlaceholderText('Unable to read startup script file')
                    loaded_file_path = None
                    loaded_file_text = ''
                    loaded_file_lossy = False
            else:
                if loaded_file_path is not None and (force or not has_unsaved_edits):
                    _set_file_code_text('')
                    loaded_file_path = None
                    loaded_file_text = ''
                    loaded_file_lossy = False
                code_edit.setReadOnly(False)
                code_edit.setPlaceholderText('New file — will be created when saved')

        def update_mode():
            selected_mode = mode.currentData()
            uses_file = selected_mode in ('file', 'inline_and_file')
            uses_inline = selected_mode in ('inline', 'inline_and_file')
            file_path.setEnabled(uses_file)
            browse.setEnabled(uses_file)
            inline_section.setVisible(uses_inline)
            file_section.setVisible(uses_file)
            run_status.setText('')
            if uses_file and loaded_file_path != file_path.text().strip():
                load_file_editor()

        def run_current_script():
            selected_mode = mode.currentData()
            scripts = []
            if selected_mode in ('inline', 'inline_and_file'):
                text = _current_inline_code().toPlainText()
                if text.strip():
                    scripts.append(text)
            if selected_mode in ('file', 'inline_and_file'):
                text = _current_file_code().toPlainText()
                if text.strip():
                    scripts.append(text)
            if not scripts:
                run_status.setText('Nothing to run')
                run_status.setToolTip('')
                return

            clear_first = self.clear_exec_act.isChecked()
            had_error = False
            was_stopped = False
            for index, script in enumerate(scripts):
                outcome = self._presenter.handle_execute_command(
                    script,
                    clear_first if index == 0 else False,
                    record_execution=False,
                    echo_code=False,
                    track_query_range=False,
                )
                if outcome == 'stopped':
                    was_stopped = True
                    break
                if outcome is False:
                    had_error = True

            if was_stopped:
                run_status.setText('Stopped')
                run_status.setToolTip('Startup script execution was stopped')
            elif had_error:
                run_status.setText('Error — see Output panel')
                run_status.setToolTip('Startup script raised an error; check the Output panel for details')
            else:
                run_status.setText('Executed successfully')
                run_status.setToolTip('Startup script ran without errors')

        def save_and_accept():
            nonlocal loaded_file_path, loaded_file_text, loaded_file_lossy, file_buffer_dirty
            selected_mode = mode.currentData()
            target_path = file_path.text().strip()
            is_enabled = enabled.isChecked()
            current_file_text = _current_file_code().toPlainText()
            if selected_mode in ('file', 'inline_and_file') and target_path:
                if os.path.isdir(target_path):
                    if is_enabled:
                        msg_box = QMessageBox(dialog)
                        msg_box.setWindowTitle('Invalid startup script')
                        msg_box.setText('The selected path is a directory:\n\n{0}'.format(target_path))
                        msg_box.setIcon(QMessageBox.Warning)
                        msg_box.setStandardButtons(QMessageBox.Ok)
                        self._apply_dialog_font(msg_box, self.menubar.font())
                        msg_box.exec() if hasattr(msg_box, 'exec') else msg_box.exec_()
                        return
                elif not os.path.exists(target_path):
                    if is_enabled or bool(current_file_text.strip()):
                        msg_box = QMessageBox(dialog)
                        msg_box.setWindowTitle('Create startup script')
                        msg_box.setText(
                            'The file does not exist:\n\n{0}\n\nDo you want to create it?'.format(target_path)
                        )
                        msg_box.setIcon(QMessageBox.Question)
                        msg_box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
                        msg_box.setDefaultButton(QMessageBox.Ok)
                        self._apply_dialog_font(msg_box, self.menubar.font())
                        enable_message_box_keyboard_navigation(
                            msg_box,
                            default_button=msg_box.button(QMessageBox.Ok),
                        )
                        reply = msg_box.exec() if hasattr(msg_box, 'exec') else msg_box.exec_()
                        if reply != QMessageBox.Ok:
                            return
                        try:
                            parent_dir = os.path.dirname(target_path)
                            if parent_dir:
                                os.makedirs(parent_dir, exist_ok=True)
                            write_file_text_atomic(target_path, current_file_text)
                            loaded_file_path = target_path
                            loaded_file_text = current_file_text
                            loaded_file_lossy = False
                            file_buffer_dirty = False
                        except OSError as error:
                            err_box = QMessageBox(dialog)
                            err_box.setWindowTitle('Create startup script')
                            err_box.setText(
                                'Unable to create startup script file:\n\n{0}'.format(error)
                            )
                            err_box.setIcon(QMessageBox.Warning)
                            err_box.setStandardButtons(QMessageBox.Ok)
                            self._apply_dialog_font(err_box, self.menubar.font())
                            err_box.exec() if hasattr(err_box, 'exec') else err_box.exec_()
                            self.out.showMessage('>>> Unable to save startup script: {0}'.format(error))
                            return
                elif os.path.isfile(target_path):
                    if loaded_file_path and target_path == loaded_file_path:
                        if current_file_text != loaded_file_text:
                            if loaded_file_lossy:
                                warn_box = QMessageBox(dialog)
                                warn_box.setWindowTitle('Save startup script')
                                warn_box.setText(
                                    'This file contains non-UTF-8 characters that were decoded with '
                                    'replacement characters.\n\n'
                                    'Saving will overwrite the file as UTF-8:\n\n{0}'.format(target_path)
                                )
                                warn_box.setIcon(QMessageBox.Warning)
                                warn_box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
                                warn_box.setDefaultButton(QMessageBox.Cancel)
                                self._apply_dialog_font(warn_box, self.menubar.font())
                                enable_message_box_keyboard_navigation(
                                    warn_box,
                                    default_button=warn_box.button(QMessageBox.Cancel),
                                )
                                reply = warn_box.exec() if hasattr(warn_box, 'exec') else warn_box.exec_()
                                if reply != QMessageBox.Ok:
                                    return
                            try:
                                write_file_text_atomic(target_path, current_file_text)
                                loaded_file_text = current_file_text
                                loaded_file_lossy = False
                                file_buffer_dirty = False
                            except OSError as error:
                                err_box = QMessageBox(dialog)
                                err_box.setWindowTitle('Save startup script')
                                err_box.setText(
                                    'Unable to save startup script file:\n\n{0}'.format(error)
                                )
                                err_box.setIcon(QMessageBox.Warning)
                                err_box.setStandardButtons(QMessageBox.Ok)
                                self._apply_dialog_font(err_box, self.menubar.font())
                                err_box.exec() if hasattr(err_box, 'exec') else err_box.exec_()
                                self.out.showMessage('>>> Unable to save startup script: {0}'.format(error))
                                return
                    elif file_buffer_dirty:
                        try:
                            disk_text, disk_lossy = read_file_text_with_info(target_path)
                        except Exception:
                            disk_text, disk_lossy = None, False
                        if disk_text is None or current_file_text != disk_text:
                            warn_box = QMessageBox(dialog)
                            warn_box.setWindowTitle('Save startup script')
                            extra_note = (
                                '\n\nThe existing file contains non-UTF-8 characters; saving will overwrite it as UTF-8.'
                                if disk_lossy
                                else ''
                            )
                            warn_box.setText(
                                'Overwrite existing startup script file with your unsaved edits?\n\n{0}{1}'.format(
                                    target_path,
                                    extra_note,
                                )
                            )
                            warn_box.setIcon(QMessageBox.Warning)
                            warn_box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
                            warn_box.setDefaultButton(QMessageBox.Cancel)
                            self._apply_dialog_font(warn_box, self.menubar.font())
                            enable_message_box_keyboard_navigation(
                                warn_box,
                                default_button=warn_box.button(QMessageBox.Cancel),
                            )
                            reply = warn_box.exec() if hasattr(warn_box, 'exec') else warn_box.exec_()
                            if reply != QMessageBox.Ok:
                                return
                            try:
                                write_file_text_atomic(target_path, current_file_text)
                                loaded_file_path = target_path
                                loaded_file_text = current_file_text
                                loaded_file_lossy = False
                                file_buffer_dirty = False
                            except OSError as error:
                                err_box = QMessageBox(dialog)
                                err_box.setWindowTitle('Save startup script')
                                err_box.setText(
                                    'Unable to save startup script file:\n\n{0}'.format(error)
                                )
                                err_box.setIcon(QMessageBox.Warning)
                                err_box.setStandardButtons(QMessageBox.Ok)
                                self._apply_dialog_font(err_box, self.menubar.font())
                                err_box.exec() if hasattr(err_box, 'exec') else err_box.exec_()
                                self.out.showMessage('>>> Unable to save startup script: {0}'.format(error))
                                return
            dialog.accept()

        run_btn.clicked.connect(run_current_script)
        save.clicked.connect(save_and_accept)
        mode.currentIndexChanged.connect(update_mode)
        file_path.textChanged.connect(lambda _text: load_file_editor())
        load_file_editor(force=True)
        update_mode()

        initial_size = [[dialog.width(), dialog.height()]]

        class _InitialSizeTracker(QObject):
            def __init__(self, parent_dialog):
                super(_InitialSizeTracker, self).__init__(parent_dialog)
                self._captured = False

            def eventFilter(self, obj, event):
                if not self._captured and obj is dialog and event.type() == QEvent.Show:
                    self._captured = True
                    initial_size[0] = [dialog.width(), dialog.height()]
                return False

        dialog._initial_size_tracker = _InitialSizeTracker(dialog)
        dialog.installEventFilter(dialog._initial_size_tracker)
        try:
            result = dialog.exec() if hasattr(dialog, 'exec') else dialog.exec_()
            inline_text = _current_inline_code().toPlainText()
            new_size = [dialog.width(), dialog.height()]
        finally:
            inline_editor.close()
            inline_editor.deleteLater()
            file_editor.close()
            file_editor.deleteLater()

        size_changed = new_size != initial_size[0]
        if size_changed:
            settings['startup_script_dialog_size'] = new_size

        if result != QDialog.Accepted:
            if size_changed:
                self.saveSettings()
            return

        selected_mode = mode.currentData()
        saved_path = file_path.text().strip()
        settings['startup_script_enabled'] = enabled.isChecked()
        settings['startup_script_mode'] = selected_mode
        settings['startup_script_path'] = saved_path
        settings['startup_script_code'] = inline_text
        settings['startup_script_dialog_size'] = new_size
        self.saveSettings()

    def _read_startup_script_file(self):
        path = self._current_settings.get('startup_script_path', '')
        if not path:
            return ''
        if not os.path.isfile(path):
            self.out.showMessage('>>> Startup script not found: {0}'.format(path))
            return ''
        try:
            return read_file_text(path) or ''
        except Exception as error:
            self.out.showMessage('>>> Unable to read startup script: {0}'.format(error))
            return ''

    def _startup_scripts(self):
        settings = self._current_settings
        if not settings.get('startup_script_enabled', False):
            return []
        mode = settings.get('startup_script_mode', 'file')
        scripts = []
        if mode in ('inline', 'inline_and_file'):
            inline_code = settings.get('startup_script_code', '')
            if inline_code:
                scripts.append(inline_code)
        if mode in ('file', 'inline_and_file'):
            file_code = self._read_startup_script_file()
            if file_code:
                scripts.append(file_code)
        return scripts

    def _startup_script_text(self):
        return '\n'.join(self._startup_scripts())

    def runStartupScript(self):
        scripts = self._startup_scripts()
        clear_first = self.clear_exec_act.isChecked()
        for index, script in enumerate(scripts):
            self.startup_script_requested.emit(
                script,
                clear_first if index == 0 else False,
            )

    def checkUnsavedChanges(self):
        unsaved_tabs = []
        for i in range(self.tab.count()):
            widget = self.tab.widget(i)
            file_path = getattr(widget, 'file_path', None)

            edit = getattr(widget, 'edit', None)
            if edit and hasattr(edit, 'needs_loading_file'):
                if getattr(edit, 'needs_loading_modified', False) and file_path:
                    unsaved_tabs.append((i, file_path))
                continue

            if file_path:
                is_dirty = bool(
                    edit and (
                        getattr(edit, 'needs_loading_modified', False)
                        or edit.document().isModified()
                    )
                )
                if not os.path.exists(file_path):
                    if is_dirty:
                        unsaved_tabs.append((i, file_path))
                elif is_dirty:
                    unsaved_tabs.append((i, file_path))

        if unsaved_tabs:
            msg = "The following files have unsaved changes:\n\n"
            for _, fp in unsaved_tabs:
                msg += "- %s\n" % os.path.basename(fp)
            msg += "\nDo you want to save them before exiting?"

            res = self.show_question_msg(
                "Unsaved Changes",
                msg,
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save
            )

            if res == QMessageBox.Save:
                for i, file_path in unsaved_tabs:
                    text = self.tab.getTabText(i)
                    try:
                        write_file_text_atomic(file_path, text)
                        w = self.tab.widget(i)
                        if w is not None:
                            w._loaded_mtime = os.path.getmtime(file_path)
                            w._encoding_lossy = False
                            if hasattr(w, 'edit') and w.edit:
                                w.edit.document().setModified(False)
                                if hasattr(w.edit, 'needs_loading_modified'):
                                    w.edit.needs_loading_modified = False
                                if hasattr(w.edit, 'needs_loading_text'):
                                    w.edit.needs_loading_text = text
                    except Exception as e:
                        err_msg = 'Error saving file: %s (%s)' % (file_path, str(e))
                        self.out.showMessage(err_msg)
                        self.show_warning_msg('Save Error', err_msg)
                        return False
                return True
            elif res == QMessageBox.Discard:
                return True
            else:
                return False
        return True

    def closeEvent(self, event):
        if not getattr(self, '_isolated', False):
            if not self.checkUnsavedChanges():
                event.ignore()
                return

            self._save_session_on_app_quit()
        for timer_name in (
            'autosave_timer',
            'session_save_timer',
            'outline_timer',
            'status_bar_timer',
        ):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
        if hasattr(self, 'tab') and hasattr(self.tab, '_remove_app_event_filter'):
            self.tab._remove_app_event_filter()
        process = getattr(self._presenter, '_autocomplete_process', None)
        if process is not None:
            process.close()
        self._cleanup_dcc_log_bridge()
        event.accept()

    def _save_session_on_app_quit(self):
        if getattr(self, '_isolated', False):
            return
        if getattr(self, '_session_shutdown_saved', False):
            return
        if not hasattr(self, '_presenter'):
            return
        session_saved = False
        try:
            self.saveSession()
            session_saved = True
        except Exception as e:
            if hasattr(self, 'out'):
                self.out.showMessage('Error saving session on quit: %s' % str(e))
        try:
            self.saveSettings()
        except Exception as e:
            if hasattr(self, 'out'):
                self.out.showMessage('Error saving settings on quit: %s' % str(e))
        if session_saved:
            self._session_shutdown_saved = True
            if hasattr(self, '_presenter'):
                self._presenter.remove_backup()

    def _schedule_session_autosave(self, *args):
        if getattr(self, '_isolated', False):
            return
        if getattr(self, '_startup_in_progress', False):
            return
        if hasattr(self, 'session_save_timer'):
            self.session_save_timer.start(1000)

    def appContextMenu(self):
        if managers.context in managers.contextMenus:
            menu = managers.contextMenus[managers.context](self)
            self.context_menu = menu
            self.menubar.insertMenu(self.menubar.actions()[0], menu)
            if (
                not getattr(self, '_isolated', False)
                and hasattr(menu, 'create_log_bridge')
            ):
                self._dcc_log_bridge = menu.create_log_bridge(self._get_dcc_log_output)
                self.destroyed.connect(self._cleanup_dcc_log_bridge)
            return menu

    def _get_dcc_log_output(self):
        return [
            output
            for output in self.iter_outputs()
            if output is not None and not getattr(output, '_discarded', False)
        ]

    def _cleanup_dcc_log_bridge(self, *_args):
        bridge = getattr(self, '_dcc_log_bridge', None)
        if bridge is not None:
            bridge.stop()

    def addArgs(self):
        if sys.argv:
            f = sys.argv[-1]
            if os.path.exists(f):
                if not os.path.basename(f) == os.path.basename(__file__):
                    if os.path.splitext(f)[-1] in ['.txt', '.py']:
                        self.out.showMessage(os.path.splitext(f)[-1])
                        self.out.showMessage('Open File: ' + f)
                        text = read_file_text(f)
                        self.tab.addNewTab(os.path.basename(f), text, file_path=f, insert_index=self.tab.count())

    def fillThemeMenu(self):
        self.theme_menu.clear()
        self.theme_menu.addAction(self.editTheme_act)

        # Randomize custom theme at startup action
        randomize_act = QAction('Randomize custom at startup', self, triggered=self.toggleRandomizeCustomAtStartup)
        randomize_act.setCheckable(True)
        randomize_act.setChecked(self._current_settings.get('randomize_custom_at_startup', False))
        randomize_act.setStatusTip("If active, a random theme is chosen from the custom themes at startup")
        self.theme_menu.addSeparator()
        self.theme_menu.addAction(randomize_act)
        self.randomize_custom_act = randomize_act

        self.theme_menu.addSeparator()
        current_theme = self._current_settings.get('theme', 'Multi Script Editor')
        for t in sorted(design.predefinedThemes.keys()):
            act = QAction(t, self, triggered=lambda checked=False, x=t: self.applyTheme(x))
            act.setCheckable(True)
            act.setChecked(t == current_theme)
            act.setStatusTip(f"Apply theme: {t}")
            self.theme_menu.addAction(act)

        theme_settings = ThemesModel(owner=self).read_settings()
        if theme_settings.get('colors'):
            added_separator = False
            for t in sorted(theme_settings.get('colors').keys()):
                if t not in design.predefinedThemes:
                    if not added_separator:
                        self.theme_menu.addSeparator()
                        added_separator = True
                    act = QAction(t, self, triggered=lambda checked=False, x=t: self.applyTheme(x))
                    act.setCheckable(True)
                    act.setChecked(t == current_theme)
                    act.setStatusTip(f"Apply theme: {t}")
                    self.theme_menu.addAction(act)

    def getCustomThemes(self):
        # Retrieve all custom themes created by the user
        theme_settings = ThemesModel(owner=self).read_settings()
        custom_themes = []
        if theme_settings.get('colors'):
            for t in theme_settings.get('colors').keys():
                if t not in design.predefinedThemes:
                    custom_themes.append(t)
        return sorted(custom_themes)

    def toggleRandomizeCustomAtStartup(self, checked):
        # Update settings and save when the randomize custom option is toggled
        self._current_settings['randomize_custom_at_startup'] = checked
        self.saveSettings()

    def change_global_font_size(self, increase):
        theme_name = self._current_settings.get('theme', 'Multi Script Editor')
        delta = 1 if increase else -1

        self._temporary_zoom_delta = getattr(self, '_temporary_zoom_delta', 0) + delta
        self.applyTheme(theme_name)

    def restore_global_font_size(self):
        theme_name = self._current_settings.get('theme', 'Multi Script Editor')

        # Load from disk
        disk_settings = self._presenter.settings_model.read_settings_from_disk()

        self._temporary_zoom_delta = 0
        disk_font = disk_settings.get('font', {})
        self._current_settings['font'] = disk_font.copy()

        self.applyTheme(theme_name)

    def fold_all(self):
        editor = self.tab.current()
        if editor:
            editor.fold_all()

    def unfold_all(self):
        editor = self.tab.current()
        if editor:
            editor.unfold_all()

    def fold_current(self):
        editor = self.tab.current()
        if editor:
            editor.fold_current()

    def unfold_current(self):
        editor = self.tab.current()
        if editor:
            editor.unfold_current()

    def _compute_outline_font(self, colors, font_data=None):
        if not font_data:
            font_data = colors.get('font')
            if not font_data:
                font_data = self._current_settings.get('font', {}).copy()
            else:
                font_data = font_data.copy()
        if not font_data:
            font_data = {'pointSize': 10}
        secondary_default = max(1, int(font_data.get('pointSize', 10) * 0.9))
        base_font = QFont(font_data.get('family', ''))
        base_font.setStyleHint(QFont.Monospace)
        base_font.setPointSize(font_data.get('pointSize', 10))
        if colors.get('use_theme_font_on_outline', True):
            outline_font = QFont(base_font)
        else:
            outline_font = QApplication.font("QListWidget")
        if 'outline_text_size' in colors:
            outline_font.setPointSize(max(1, int(colors['outline_text_size'])))
        elif 'textsize' in colors:
            outline_font.setPointSize(max(1, int(colors['textsize'])))
        else:
            outline_font.setPointSize(secondary_default)
        return outline_font

    def applyTheme(self, name):
        # Resolve inherited host styles before installing our own QSS (Qt5).
        self.ensurePolished()
        colors = design.getColors(name, owner=self).copy()
        qss = design.applyColorToMainStyle(colors)
        self._current_editor_style_cache = qss

        zoom_delta = getattr(self, '_temporary_zoom_delta', 0)
        if zoom_delta:
            size_keys = [
                'textsize', 'output_text_size', 'outline_text_size',
                'menu_text_size', 'status_bar_text_size', 'tab_text_size',
                'symbols_text_size', 'line_numbers_text_size', 'completer_text_size'
            ]
            for k in size_keys:
                if k in colors:
                    colors[k] = max(1, int(colors[k]) + zoom_delta)

        self._current_colors_cache = colors

        main_css = design.applyColorToMainStyle(colors) if zoom_delta else qss
        self._current_main_css_cache = main_css
        if main_css:
            _set_widget_stylesheet(self.menubar, main_css)

        outputs = (
            list(self.iter_outputs())
            if hasattr(self, 'iter_outputs')
            else [self.out]
        )
        for output in outputs:
            output.applyHightLighter(name, qss=qss, colors=colors)
            _set_widget_stylesheet(output, qss)
        _set_widget_stylesheet(self.outline_panel, qss)

        for act in self.theme_menu.actions():
            if act.isCheckable():
                if hasattr(self, 'randomize_custom_act') and act == self.randomize_custom_act:
                    continue
                act.setChecked(act.text() == name)

        for i in range(self.tab.count()):
            w = self.tab.widget(i)
            w.edit.applyHightLighter(
                name,
                colors=colors,
                style=qss,
            )

        font_data = colors.get('font')
        if not font_data:
            font_data = self._current_settings.get('font', {}).copy()
        else:
            font_data = font_data.copy()

        if not font_data:
            font_data = {'pointSize': 10}

        if zoom_delta:
            font_data['pointSize'] = max(1, font_data.get('pointSize', 10) + zoom_delta)

        secondary_default = max(1, int(font_data.get('pointSize', 10) * 0.9))

        if 'tab_text_size' not in colors and 'textsize' not in colors:
            colors_for_tab = colors.copy()
            colors_for_tab['tab_text_size'] = secondary_default
            self.tab._tab_text_size = secondary_default
            self.tab.apply_tab_style(colors_for_tab)
        else:
            self.tab._tab_text_size = colors.get('tab_text_size', None)
            self.tab.apply_tab_style(colors)

        if name not in design.predefinedThemes:
            self.set_font_act.setEnabled(False)
            self.set_font_act.setText("Choose Font (from theme)")
        else:
            self.set_font_act.setEnabled(not getattr(self, '_isolated', False))
            self.set_font_act.setText("Choose Font...")

        if font_data:
            self.tab.set_start_font(font_data)

            out_font_data = font_data.copy()
            secondary_default = max(1, int(font_data.get('pointSize', 10) * 0.9))

            if 'output_text_size' in colors:
                out_font_data['pointSize'] = max(1, int(colors['output_text_size']))
            elif 'textsize' in colors:
                out_font_data['pointSize'] = max(1, int(colors['textsize']))
            else:
                out_font_data['pointSize'] = secondary_default
            self._current_out_font_data = out_font_data.copy()
            for output in outputs:
                output.set_start_font(out_font_data)

            base_font = QFont(font_data.get('family', ''))
            base_font.setStyleHint(QFont.Monospace)
            base_font.setPointSize(font_data.get('pointSize', 10))
            self.theme_font = QFont(base_font)

            tooltip_font = QFont(base_font)
            tab_text_size = colors.get('tab_text_size', None)
            if tab_text_size is not None:
                tooltip_font.setPointSize(max(1, int(tab_text_size)))
            elif 'textsize' in colors:
                tooltip_font.setPointSize(max(1, int(colors['textsize'])))
            else:
                tooltip_font.setPointSize(secondary_default)
            QToolTip.setFont(tooltip_font)

            if colors.get('use_theme_font_on_outline', True):
                outline_font = QFont(base_font)
            else:
                outline_font = QApplication.font("QListWidget")
            if 'outline_text_size' in colors:
                outline_font.setPointSize(max(1, int(colors['outline_text_size'])))
            elif 'textsize' in colors:
                outline_font.setPointSize(max(1, int(colors['textsize'])))
            else:
                outline_font.setPointSize(secondary_default)

            self.current_outline_font = outline_font
            if hasattr(self, 'outline_widget'):
                self.outline_widget.apply_theme(colors, outline_font)
            for i in range(self.tab.count()):
                w = self.tab.widget(i)
                if hasattr(w, 'breadcrumbs'):
                    w.breadcrumbs.apply_theme(colors, outline_font)

            if hasattr(self, 'explorer_widget'):
                self.explorer_widget.apply_theme(colors, outline_font)

            if hasattr(self, 'sidebar_tab_widget'):
                if colors.get('use_theme_font_on_tabs', True):
                    sidebar_tab_font = QFont(base_font)
                else:
                    sidebar_tab_font = QApplication.font("QTabBar")
                if 'tab_text_size' in colors:
                    sidebar_tab_font.setPointSize(max(1, int(colors['tab_text_size'])))
                elif 'textsize' in colors:
                    sidebar_tab_font.setPointSize(max(1, int(colors['textsize'])))
                else:
                    sidebar_tab_font.setPointSize(secondary_default)

                self.sidebar_tab_widget.setFont(sidebar_tab_font)
                self.sidebar_tab_widget.tabBar().setFont(sidebar_tab_font)
                family = sidebar_tab_font.family()
                pt_size = sidebar_tab_font.pointSize()
                size_css = f"font-size: {pt_size}pt;" if pt_size > 0 else ""
                _set_widget_stylesheet(
                    self.sidebar_tab_widget,
                    f"QTabBar::tab {{ font-family: '{family}'; {size_css} }}",
                )

            if colors.get('use_theme_font_on_menus', False):
                menu_font = QFont(base_font)
            else:
                menu_font = QApplication.font("QMenu")

            if colors.get('use_theme_font_on_status_bar', False):
                status_bar_font = QFont(base_font)
            else:
                status_bar_font = QApplication.font("QStatusBar")

            if 'menu_text_size' in colors:
                menu_font.setPointSize(max(1, int(colors['menu_text_size'])))
            else:
                if 'textsize' in colors and colors.get('use_theme_font_on_menus', False):
                    menu_font.setPointSize(max(1, int(colors['textsize'])))
                else:
                    menu_font.setPointSize(secondary_default)

            self.menubar.setFont(menu_font)
            for menu in self.findChildren(QMenu):
                menu.setFont(menu_font)

            if 'status_bar_text_size' in colors:
                status_bar_font.setPointSize(max(1, int(colors['status_bar_text_size'])))
            else:
                if 'textsize' in colors and colors.get('use_theme_font_on_status_bar', False):
                    status_bar_font.setPointSize(max(1, int(colors['textsize'])))
                else:
                    status_bar_font.setPointSize(secondary_default)

            if self.statusBar():
                self.statusBar().setFont(status_bar_font)
                for lbl in (self.lbl_msg, self.lbl_git, self.lbl_lang, self.lbl_wrap, self.lbl_lines, self.lbl_cursor):
                    lbl.setFont(status_bar_font)

        for output in outputs:
            nav = getattr(output, 'execution_navigation', None)
            if nav is not None:
                _set_widget_stylesheet(nav, main_css or '')
            if hasattr(output, 'apply_scope_theme'):
                output.apply_scope_theme(colors)
            output.sync_navigation_font()
        if not hasattr(self, 'iter_outputs') and getattr(self, 'output_navigation', None) is not None:
            _set_widget_stylesheet(self.output_navigation, main_css or '')

        s = self._current_settings
        theme_changed = s.get('theme') != name
        s['theme'] = name
        if (theme_changed or not getattr(self, '_startup_in_progress', False)) and not getattr(self, '_isolated', False):
            self.save_settings_requested.emit(s)

        for i in range(self.tab.count()):
            w = self.tab.widget(i)
            w.edit.autocomplete_timer.stop()
            w.edit.completer.hideMe()
            w.edit._skip_autocomplete_once = True

        self.setWindowStyle(colors)

    def setWindowStyle(self, colors=None):
        if colors is None:
            theme = self._current_settings.get('theme', 'Multi Script Editor')
            colors = design.getColors(theme, owner=self)
        if 'window' in colors and self.isVisible():
            self._apply_windows_title_bar(colors)
        if (
            colors is getattr(self, '_current_colors_cache', None)
            and getattr(self, '_current_main_css_cache', None)
        ):
            css = self._current_main_css_cache
        else:
            css = design.applyColorToMainStyle(colors)
        if css:
            _set_widget_stylesheet(self, css)

            # Qt5 may not apply QSS handle dimensions until a later repolish.
            for splitter in (
                getattr(self, 'splitter', None),
                getattr(self, 'horizontal_splitter', None),
            ):
                if splitter is not None:
                    splitter.setHandleWidth(3)

            # Sync workaround for PySide2: set palette explicitly so it doesn't default to black
            fg = colors.get('tab_text')
            if fg and hasattr(self, 'outline_widget'):
                color = QColor(*fg) if isinstance(fg, (list, tuple)) else QColor(fg)
                pal = self.outline_widget.filter_le.palette()
                pal.setColor(QPalette.Text, color)
                if hasattr(QPalette, 'PlaceholderText'):
                    pal.setColor(QPalette.PlaceholderText, color)
                self.outline_widget.filter_le.setPalette(pal)

            if managers.context is None:
                self.setWindowIcon(QIcon(icons['pw']))

    def _apply_windows_title_bar(self, colors):
        if sys.platform != 'win32' or not self.isWindow():
            return

        background = colors['window']
        color = QColor(*background) if isinstance(background, (list, tuple)) else QColor(background)
        if not color.isValid():
            return

        hwnd = ctypes.c_void_p(int(self.winId()))
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        # Windows 11 accepts a COLORREF (0x00BBGGRR) for the native caption.
        caption = ctypes.c_uint32(color.red() | (color.green() << 8) | (color.blue() << 16))
        if set_attribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption)) == 0:
            return

        # Windows 10 supports a light/dark flag instead of a custom caption color.
        dark = ctypes.c_int(color.lightness() < 128)
        if set_attribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark)) != 0:
            set_attribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))

    def _apply_dialog_font(self, dialog, font=None):
        font = font or getattr(self, 'theme_font', getattr(self, 'current_outline_font', self.font()))
        if font:
            dialog.setFont(font)
            family = font.family()
            size = font.pointSize()
            dialog.setStyleSheet(f"QMessageBox, QLabel, QPushButton {{ font-family: '{family}'; font-size: {size}pt; }}")
            for w in dialog.findChildren(QWidget):
                w.setFont(font)
            for lbl in dialog.findChildren(QLabel):
                lbl.setFont(font)

    def show_question_msg(self, title, text, buttons=QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.Yes):
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setIcon(QMessageBox.Question)
        msg_box.setStandardButtons(buttons)
        if isinstance(defaultButton, QPushButton):
            target_btn = defaultButton
            msg_box.setDefaultButton(defaultButton)
            defaultButton.setFocus()
        else:
            btn = msg_box.button(defaultButton)
            target_btn = btn
            if btn:
                msg_box.setDefaultButton(btn)
                btn.setFocus()
            else:
                msg_box.setDefaultButton(defaultButton)

        self._apply_dialog_font(msg_box)
        enable_message_box_keyboard_navigation(msg_box, default_button=target_btn)

        if hasattr(msg_box, "exec"):
            return msg_box.exec()
        else:
            return msg_box.exec_()

    def show_warning_msg(self, title, text):
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setIcon(QMessageBox.Warning)
        msg_box.setStandardButtons(QMessageBox.Ok)
        ok_btn = msg_box.button(QMessageBox.Ok)
        if ok_btn:
            msg_box.setDefaultButton(ok_btn)
            ok_btn.setFocus()
        self._apply_dialog_font(msg_box)
        enable_message_box_keyboard_navigation(msg_box, default_button=ok_btn)
        return msg_box.exec_()

    def show_syntax_errors(self, errors):
        # Pass the errors to the active tab's input widget (for highlighting line numbers if needed)
        w = self.tab.currentWidget()
        if w and hasattr(w, 'edit'):
            w.edit.syntax_errors = errors
            if hasattr(w, 'lineNum'):
                w.lineNum.update()

        # Update Outline
        if hasattr(self, 'updateOutline'):
            self.updateOutline()

        # Update StatusBar
        if self.statusBar():
            if errors:
                first_err_line = list(errors.keys())[0]
                msg = errors[first_err_line]
                self.statusBar().showMessage("Syntax Error on line {0}: {1}".format(first_err_line, msg))
            else:
                current_msg = self.statusBar().currentMessage()
                if current_msg.startswith("Syntax Error"):
                    self.statusBar().clearMessage()

    @staticmethod
    def _shortcut_text(sequence):
        return QKeySequence(sequence).toString(QKeySequence.PortableText)

    def shortcutEntries(self):
        entries = []
        seen = set()

        def visit_menu(menu, path):
            for action in menu.actions():
                submenu = action.menu()
                if submenu is not None:
                    title = submenu.title().replace('&', '').strip()
                    visit_menu(submenu, path + ([title] if title else []))
                    continue
                action_id = action.objectName()
                label = action.text().replace('&', '').strip()
                if not action_id or not label or action.isSeparator() or action_id in seen:
                    continue
                seen.add(action_id)
                entries.append({
                    'id': action_id,
                    'label': label,
                    'menu': ' > '.join(path),
                    'action': action,
                })

        for menu_action in self.menubar.actions():
            menu = menu_action.menu()
            if menu is not None:
                title = menu.title().replace('&', '').strip()
                visit_menu(menu, [title] if title else [])
        return entries

    def captureDefaultShortcuts(self):
        self._default_shortcut_mapping = {}
        for entry in self.shortcutEntries():
            action = entry['action']
            sequences = [
                self._shortcut_text(sequence)
                for sequence in action.shortcuts()
                if self._shortcut_text(sequence)
            ]
            for sequence in action.property('contextualShortcuts') or []:
                text = self._shortcut_text(sequence)
                if text and text not in sequences:
                    sequences.append(text)
            self._default_shortcut_mapping[entry['id']] = sequences

    def defaultShortcutMapping(self):
        return {
            action_id: list(sequences)
            for action_id, sequences in self._default_shortcut_mapping.items()
        }

    def shortcutProfileNames(self):
        return self._shortcut_profiles_model.list_profiles()

    def activeShortcutProfile(self):
        return self._current_settings.get(
            'shortcut_profile',
            ShortcutProfilesModel.DEFAULT_PROFILE,
        )

    def shortcutProfileMapping(self, profile_name):
        mapping = self.defaultShortcutMapping()
        if profile_name != ShortcutProfilesModel.DEFAULT_PROFILE:
            overrides = self._shortcut_profiles_model.read_profile(profile_name)
            for action_id, sequences in overrides.items():
                if action_id in mapping:
                    mapping[action_id] = list(sequences)
        return mapping

    def applyShortcutMapping(self, mapping):
        defaults = self.defaultShortcutMapping()
        for entry in self.shortcutEntries():
            action = entry['action']
            sequences = mapping.get(entry['id'], defaults.get(entry['id'], []))
            normalized = []
            for sequence in sequences:
                text = self._shortcut_text(sequence)
                if text and text not in normalized:
                    normalized.append(text)
            contextual = [
                self._shortcut_text(sequence)
                for sequence in action.property('contextualShortcuts') or []
            ]
            active_contextual = [
                sequence for sequence in normalized
                if sequence in contextual
            ]
            action.setProperty('activeContextualShortcuts', active_contextual)
            non_contextual = [
                QKeySequence(sequence)
                for sequence in normalized
                if sequence not in contextual
            ]
            action.setShortcuts(non_contextual)
            if non_contextual and action.shortcutContext() != Qt.WidgetShortcut:
                if action.shortcutContext() in (Qt.WindowShortcut, Qt.ApplicationShortcut):
                    action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
                if action not in self.actions():
                    self.addAction(action)

            tip = action.statusTip()
            if tip:
                suffix = ' ({0})'.format(', '.join(normalized)) if normalized else ''
                action.setToolTip(tip + suffix)

    def applyShortcutProfile(self, profile_name, persist=False):
        names = self.shortcutProfileNames()
        canonical_name = next(
            (name for name in names if name.casefold() == (profile_name or '').casefold()),
            ShortcutProfilesModel.DEFAULT_PROFILE,
        )
        self.applyShortcutMapping(self.shortcutProfileMapping(canonical_name))
        self._current_settings['shortcut_profile'] = canonical_name
        if persist and hasattr(self, '_presenter'):
            self.saveSettings()
        return canonical_name

    def saveShortcutProfile(self, profile_name, mapping, activate=True):
        self._shortcut_profiles_model.write_profile(profile_name, mapping)
        if activate:
            self.applyShortcutMapping(mapping)
            self._current_settings['shortcut_profile'] = profile_name
            if hasattr(self, '_presenter'):
                self.saveSettings()

    def deleteShortcutProfile(self, profile_name):
        self._shortcut_profiles_model.delete_profile(profile_name)
        if self.activeShortcutProfile().casefold() == profile_name.casefold():
            self.applyShortcutProfile(ShortcutProfilesModel.DEFAULT_PROFILE, persist=True)

    def loadSession(self, sessions=None):
        if sessions is None:
            sessions = self._presenter.get_session_tabs()
        self.tab.clear()
        active_index = -1
        if sessions:
            git_statuses = {}
            if getattr(self, '_version_control_enabled', False):
                git_statuses = GitManager.get_files_status(
                    [s.get('file_path') for s in sessions]
                )
            self.tab.blockSignals(True)
            for i, s in enumerate(sessions):
                text = s.get('text')
                file_path = s.get('file_path')
                modified = get_restored_modified_state(
                    file_path,
                    s.get('modified', False),
                )
                if file_path and not modified and ('bookmarks' in s or 'folds' in s):
                    FileStateModel(owner=self).migrate_file_state(
                        file_path, s.get('bookmarks', ''), s.get('folds', '')
                    )
                is_active = s.get('active', False)

                if file_path and not os.path.exists(file_path):
                    self.out.showMessage('Warning: File does not exist: %s' % os.path.normpath(file_path))

                tab_count = self.tab.count()
                git_status = git_statuses.get(
                    os.path.normcase(os.path.abspath(file_path))
                ) if file_path else None
                tab_language = s.get('language')
                add_tab_kwargs = {
                    'file_path': file_path,
                    'make_current': False,
                    'insert_index': self.tab.count(),
                    'git_status': git_status,
                }
                if tab_language:
                    add_tab_kwargs['language'] = tab_language
                w = self.tab.addNewTab(
                    s.get('name', 'tab'), None,
                    **add_tab_kwargs,
                )
                if self.tab.count() > tab_count:
                    container = self.tab.widget(self.tab.count() - 1)
                    container.session_id = s.get('session_id', uuid4().hex)
                    container.has_dedicated_output = bool(
                        s.get('dedicated_output', False)
                    )

                # Store bookmarks, line, column, and scroll positions to be loaded when text is populated
                w.needs_loading_bookmarks = s.get('bookmarks', "")
                w.needs_loading_line = s.get('line', 1)
                w.needs_loading_column = s.get('column', 0)
                w.needs_loading_scroll_v = s.get('scroll_v', 0)
                w.needs_loading_folds = s.get('folds', [])
                w._session_file_state = modified
                w._loaded_file_state = None

                if is_active:
                    active_index = i
                    if (
                        file_path
                        and os.path.exists(file_path)
                        and not modified
                    ):
                        try:
                            text = read_file_text(file_path)
                        except OSError:
                            is_active = False
                if is_active:
                    if text or modified:
                        w.addText(text or "")
                        w.document().clearUndoRedoStacks()
                        w.document().setModified(modified)
                        if hasattr(w, 'needs_loading_folds') and w.needs_loading_folds:
                            if hasattr(w, 'set_folded_blocks'):
                                w.set_folded_blocks(w.needs_loading_folds)
                            delattr(w, 'needs_loading_folds')
                        if hasattr(w, 'set_bookmarks') and w.needs_loading_bookmarks:
                            w.set_bookmarks(w.needs_loading_bookmarks)
                            delattr(w, 'needs_loading_bookmarks')
                        # Jump to the saved line and column!
                        if hasattr(w, 'needs_loading_line'):
                            line_num = w.needs_loading_line
                            column_num = getattr(w, 'needs_loading_column', 0)
                            if line_num > 1 or column_num > 0:
                                block = w.document().findBlockByNumber(line_num - 1)
                                if block.isValid():
                                    cursor = w.textCursor()
                                    col = min(column_num, max(0, block.length() - 1))
                                    cursor.setPosition(block.position() + col)
                                    w.setTextCursor(cursor)
                                    if hasattr(w, 'highlight_current_line'):
                                        w.highlight_current_line()
                    if hasattr(w, 'needs_loading_line'):
                        delattr(w, 'needs_loading_line')
                    if hasattr(w, 'needs_loading_column'):
                        delattr(w, 'needs_loading_column')
                    if hasattr(w, 'needs_loading_folds'):
                        delattr(w, 'needs_loading_folds')
                else:
                    w.needs_loading_file = file_path
                    w.needs_loading_text = text
                    w.needs_loading_modified = modified

                if s.get('size'):
                    # w is the edit widget from addNewTab
                    if hasattr(w, 'setFontSize'):
                        w.setFontSize(s.get('size'))

            self.tab.blockSignals(False)
            if active_index != -1:
                index_changed = self.tab.currentIndex() != active_index
                self.tab.setCurrentIndex(active_index)
                if not index_changed:
                    if hasattr(self.tab, 'onTabChanged'):
                        self.tab.onTabChanged(active_index)
                    self._on_tab_changed_sync_explorer(active_index)

        if self.tab.count() == 0:
            self.tab.addNewTab()

        for index in range(self.tab.count()):
            container = self.tab.widget(index)
            if not hasattr(container.edit, 'needs_loading_file'):
                container.edit.restore_file_state(getattr(container, 'file_path', None))
        self.tab.update_all_tabs_output_indicators()
        self._sync_active_output_for_current_tab()

    def _get_tabs_data(self, save_full_text=False):
        tabs = []
        index = self.tab.currentIndex()
        zoom_delta = getattr(self, '_temporary_zoom_delta', 0)
        for item in range(self.tab.count()):
            widget = self.tab.widget(item)
            if not widget:
                continue
            name = self.tab.tabText(item)
            edit = getattr(widget, 'edit', None)
            file_path = getattr(widget, 'file_path', None)
            text, modified = get_session_editor_state(
                edit,
                "",
            )
            is_deferred = (
                edit is not None
                and hasattr(edit, 'needs_loading_text')
            )
            if (
                edit is not None
                and not is_deferred
                and (
                    save_full_text
                    or not file_path
                    or modified
                )
            ):
                text = self.tab.getTabText(item)

            size = 12
            if edit and hasattr(edit, 'getFontSize'):
                size = edit.getFontSize()
            size = max(1, size - zoom_delta)

            bookmarks = []
            if edit is not None:
                if (
                    is_deferred
                    and hasattr(edit, 'needs_loading_bookmarks')
                ):
                    bookmarks = edit.needs_loading_bookmarks
                elif hasattr(edit, 'get_bookmarks'):
                    bookmarks = edit.get_bookmarks()

            line = 1
            column = 0
            scroll_v = 0
            if hasattr(widget, 'edit'):
                if (
                    is_deferred
                    and hasattr(widget.edit, 'needs_loading_line')
                ):
                    line = widget.edit.needs_loading_line
                    column = getattr(widget.edit, 'needs_loading_column', 0)
                elif hasattr(widget.edit, 'textCursor'):
                    line = widget.edit.textCursor().blockNumber() + 1
                    column = widget.edit.textCursor().columnNumber()

                if (
                    is_deferred
                    and hasattr(widget.edit, 'needs_loading_scroll_v')
                ):
                    scroll_v = widget.edit.needs_loading_scroll_v
                else:
                    scroll_v = widget.edit.verticalScrollBar().value()

            folds = []
            if edit is not None:
                if is_deferred and hasattr(edit, 'needs_loading_folds'):
                    folds = edit.needs_loading_folds
                elif hasattr(edit, 'get_folded_blocks'):
                    folds = edit.get_folded_blocks()

            session_id = getattr(widget, 'session_id', None)
            if session_id is None:
                session_id = uuid4().hex
                widget.session_id = session_id
            tab = {
                'session_id': session_id,
                'name': name,
                'text': text if (
                    save_full_text
                    or not file_path
                    or modified
                ) else "",
                'modified': modified,
                'active': item == index,
                'size': size,
                'file_path': file_path,
                'line': line,
                'column': column,
                'scroll_v': scroll_v,
            }
            if getattr(widget, 'language', None):
                tab['language'] = widget.language
            if getattr(widget, 'has_dedicated_output', False):
                tab['dedicated_output'] = True
            if not file_path or modified:
                tab.update(bookmarks=bookmarks, folds=folds)
            elif edit is not None and not is_deferred and (bookmarks or folds):
                edit.save_file_state()
            tabs.append(tab)
        return tabs

    def saveSession(self, verbos=False):
        if getattr(self, '_isolated', False) or not hasattr(self, '_presenter'):
            return
        tabs = prepare_tabs_for_session_save(
            self._get_tabs_data(save_full_text=False)
        )
        path = self._presenter.save_session(tabs)
        self.tab.mark_untitled_tabs_session_saved()
        if verbos:
            self.out.showMessage('>>> Session saved: %s' % path.replace('\\', '/'))

    def closeAllTabsWithConfirm(self):
        dirty_names = [
            self.tab.tabText(i)
            for i in range(self.tab.count())
            if self.tab.tabNeedsSaving(i)
        ]
        if dirty_names:
            listing = "\n".join("- %s" % name for name in dirty_names)
            msg = (
                "The following tabs have unsaved changes that will be lost:\n\n"
                "%s\n\nAre you sure you want to close all tabs?" % listing
            )
        else:
            msg = "Are you sure you want to close all tabs?"
        res = self.show_question_msg(
            "Close All Tabs",
            msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if res == QMessageBox.Yes:
            self.tab.clear()
            self.tab.addNewTab()

    def _command_comment_prefix(self):
        current = self.tab.currentWidget() if hasattr(self, 'tab') else None
        edit = getattr(current, 'edit', None)
        return getattr(edit, 'comment_prefix', '#') or '#'

    def executeAll(self):
        if getattr(self, '_isolated', False):
            return
        if hasattr(self, 'execAll_act') and not self.execAll_act.isEnabled():
            return
        allText = self.tab.getCurrentText()
        if self.print_command_act.isChecked():
            allText += f'\n{self._command_comment_prefix()} Execute All'
        if allText:
            self.execute_command_requested.emit(allText.strip(), self.clear_exec_act.isChecked())

    def executeLine(self):
        if getattr(self, '_isolated', False):
            return
        if hasattr(self, 'execLine_act') and not self.execLine_act.isEnabled():
            return
        text = self.tab.getCurrentLine()
        if self.print_command_act.isChecked():
            text += f'\n{self._command_comment_prefix()} Execute Line'
        if text:
            self.execute_command_requested.emit(text, self.clear_exec_act.isChecked())

    def executeSelected(self):
        if getattr(self, '_isolated', False):
            return
        if hasattr(self, 'execSel_act') and not self.execSel_act.isEnabled():
            return
        text = self.tab.getCurrentSelectedText()
        if self.print_command_act.isChecked():
            text += f'\n{self._command_comment_prefix()} Execute Selected'
        if text:
            self.execute_command_requested.emit(text, self.clear_exec_act.isChecked())

    def deleteLine(self):
        i = self.tab.currentIndex()
        if i >= 0:
            self.tab.widget(i).edit.deleteLine()

    def duplicateLine(self):
        i = self.tab.currentIndex()
        if i >= 0:
            self.tab.widget(i).edit.duplicate()

    def _run_multiline_line_operation(self, operation_label, editor_method_name, **kwargs):
        edit = self.tab.current()
        if edit is None:
            return
        if edit.has_line_selection():
            getattr(edit, editor_method_name)(whole_document=False, **kwargs)
            return

        response = self.show_question_msg(
            'Multi Script Editor',
            f'No text is selected.\nDo you want to apply "{operation_label}" to the entire document?',
            buttons=QMessageBox.Yes | QMessageBox.No,
            defaultButton=QMessageBox.No,
        )
        if response == QMessageBox.Yes:
            getattr(edit, editor_method_name)(whole_document=True, **kwargs)

    def sortLinesAsc(self):
        self._run_multiline_line_operation('Sort lines (A-Z)', 'sort_lines', reverse=False)

    def sortLinesDesc(self):
        self._run_multiline_line_operation('Sort lines (Z-A)', 'sort_lines', reverse=True)

    def sortLinesCaseAsc(self):
        self._run_multiline_line_operation(
            'Sort lines (Case-sensitive A-Z)',
            'sort_lines',
            reverse=False,
            case_sensitive=True,
        )

    def sortLinesCaseDesc(self):
        self._run_multiline_line_operation(
            'Sort lines (Case-sensitive Z-A)',
            'sort_lines',
            reverse=True,
            case_sensitive=True,
        )

    def sortLinesNaturalAsc(self):
        self._run_multiline_line_operation(
            'Sort lines (Natural ascending)',
            'sort_lines',
            reverse=False,
            natural=True,
        )

    def sortLinesNaturalDesc(self):
        self._run_multiline_line_operation(
            'Sort lines (Natural descending)',
            'sort_lines',
            reverse=True,
            natural=True,
        )

    def sortLinesLengthAsc(self):
        self._run_multiline_line_operation(
            'Sort lines by length (Shortest first)',
            'sort_lines',
            reverse=False,
            by_length=True,
        )

    def sortLinesLengthDesc(self):
        self._run_multiline_line_operation(
            'Sort lines by length (Longest first)',
            'sort_lines',
            reverse=True,
            by_length=True,
        )

    def reverseLines(self):
        self._run_multiline_line_operation('Reverse lines', 'reverse_lines')

    def removeDuplicateLines(self):
        self._run_multiline_line_operation('Remove duplicate lines', 'remove_duplicate_lines')

    def removeEmptyLines(self):
        self._run_multiline_line_operation('Remove empty lines', 'remove_empty_lines')

    def collapseBlankLines(self):
        self._run_multiline_line_operation('Collapse blank lines', 'collapse_blank_lines')

    def alignLinesEquals(self):
        self._run_multiline_line_operation('Align on =', 'align_lines', separator='=')

    def alignLinesColon(self):
        self._run_multiline_line_operation('Align on :', 'align_lines', separator=':')

    def alignLinesHash(self):
        self._run_multiline_line_operation('Align on #', 'align_lines', separator='#')

    def get_word_help(self):
        i = self.tab.currentIndex()
        text = self.tab.widget(i).edit.get_current_word()
        get_help(text)

    def function_cmd(self, function):
        i = self.tab.currentIndex()
        container = self.tab.widget(i)
        text = container.edit.function_cmd(function)
        if text:
            if (
                function in ('help', 'print')
                and hasattr(container, 'is_mel')
                and container.is_mel()
            ):
                self.mel_query_command_requested.emit(text)
            else:
                self.query_command_requested.emit(text)

    def updateNamespace(self, namespace):
        self.namespace.update(namespace)

    def get_namespace(self):
        return self.namespace

    def clearHistory(self):
        self.out.clear()

    def show_autocompletion(self):
        idx = self.tab.currentIndex()
        if idx >= 0:
            w = self.tab.widget(idx)
            if hasattr(w, 'edit'):
                w.edit.parseText(force=True)

    def _popup_style_args(self, edit_widget=None, apply_symbols_size=True):
        theme_name = self._current_settings.get('theme', 'Dark')
        qss = getattr(self, '_current_editor_style_cache', None)
        if qss is None:
            qss = design.editorStyle(theme_name, owner=self)
        colors = getattr(self, '_current_colors_cache', None)
        if colors is None:
            colors = design.getColors(theme_name, owner=self)

        if colors.get('use_theme_font_on_symbols', True):
            font_data = colors.get('font')
            if font_data:
                font = QFont(
                    font_data.get('family', ''),
                    font_data.get('pointSize', 10),
                    font_data.get('weight', -1),
                    font_data.get('italic', False),
                )
            elif edit_widget:
                font = QFont(edit_widget.font())
            else:
                font = QApplication.font("QListWidget")
        else:
            font = QApplication.font("QListWidget")

        if apply_symbols_size:
            if 'symbols_text_size' in colors:
                font.setPointSize(max(1, int(colors['symbols_text_size'])))
            else:
                font.setPointSize(max(1, int(font.pointSize() * 0.9)))

        return qss, colors, font

    def _jump_editor_to_line(self, edit_widget, line_num):
        block = edit_widget.document().findBlockByNumber(line_num - 1)
        if block.isValid():
            cursor = edit_widget.textCursor()
            cursor.setPosition(block.position())
            edit_widget.setTextCursor(cursor)
            edit_widget.centerCursor()
            edit_widget.setFocus()

    def gotoLine(self):
        index = self.tab.currentIndex()
        if index < 0:
            return

        edit_widget = self.tab.widget(index).edit
        max_lines = edit_widget.document().blockCount()

        qss, colors, font = self._popup_style_args(edit_widget)

        highlighter_class = None
        if hasattr(edit_widget, 'hgl'):
            highlighter_class = edit_widget.hgl.__class__

        self.goto_line_widget = gotoLineWidget.GotoLineWidget(edit_widget, max_lines, self, edit_widget, qss=qss, font=font, colors=colors, highlighter_class=highlighter_class)

        self.goto_line_widget.lineSelected.connect(lambda line_num: self._jump_editor_to_line(edit_widget, line_num))
        self.goto_line_widget.show()
        self.goto_line_widget.search_le.setFocus()
    def goToSymbol(self):
        index = self.tab.currentIndex()

        if index < 0:
            return

        container = self.tab.widget(index)
        edit_widget = container.edit

        # Determine extension from container language/file_path or fallback to .py
        if hasattr(container, 'effective_extension'):
            ext = container.effective_extension() or '.py'
        elif getattr(container, 'file_path', None):
            _, ext = os.path.splitext(container.file_path)
            ext = ext.lower() or '.py'
        else:
            ext = '.py'

        cache_key = (edit_widget.document().revision(), ext)
        if cache_key == getattr(edit_widget, '_outline_cache_key', None):
            symbols = getattr(edit_widget, '_outline_cached_symbols', ())
        else:
            code = self.tab.getTabText(index)
            symbols = OutlineParser.parse(code, ext)
            edit_widget._outline_cache_key = cache_key
            edit_widget._outline_cached_symbols = symbols
        if not symbols:
            return

        qss, colors, font = self._popup_style_args(edit_widget)

        self.symbol_widget = symbolWidget.SymbolWidget(symbols, self, edit_widget, qss=qss, font=font, colors=colors, ext=ext)

        self.symbol_widget.symbolSelected.connect(lambda line_num: self._jump_editor_to_line(edit_widget, line_num))
        self.symbol_widget.show()
        self.symbol_widget.search_le.setFocus()

    def _show_generic_symbol_widget(self, symbols, callback, hide_search=False, placeholder_text="Search symbol...", auto_accept_on_ctrl_release=False, allow_delete=False, delete_callback=None):
        qss, colors, font = self._popup_style_args(self.tab.current())

        center_widget = self.tab.current() or self.out
        self.generic_symbol_widget = symbolWidget.SymbolWidget(
            symbols, self, center_widget, qss=qss, font=font, colors=colors, ext='.generic',
            placeholder_text=placeholder_text, auto_accept_on_ctrl_release=auto_accept_on_ctrl_release,
            allow_delete=allow_delete
        )

        if hide_search:
            self.generic_symbol_widget.search_le.hide()

        self.generic_symbol_widget.symbolSelected.connect(callback)
        if delete_callback:
            self.generic_symbol_widget.symbolDeleted.connect(delete_callback)
        self.generic_symbol_widget.show()
        if not hide_search:
            self.generic_symbol_widget.search_le.setFocus()
        else:
            self.generic_symbol_widget.list_widget.setFocus()

    def showRecentFiles(self):
        if hasattr(self, 'generic_symbol_widget') and self.generic_symbol_widget.isVisible():
            self.generic_symbol_widget.navigate_next(wrap=True)
            return

        recent = self._current_settings.get('recent_files', [])
        if not recent:
            return

        symbols = []
        open_icon = QIcon(icons['open'])
        missing_icon = QIcon(icons['missing'])

        for path in recent:
            name = os.path.basename(path) + ' - ' + os.path.dirname(path)
            if not os.path.exists(path):
                icon = missing_icon
            else:
                icon = open_icon
            symbols.append({'name': name, 'line': path, 'indent': 0, 'icon': icon})

        self._show_generic_symbol_widget(
            symbols, self.openRecentFile,
            placeholder_text="Search files by name...",
            auto_accept_on_ctrl_release=False,
            allow_delete=True,
            delete_callback=self.removeRecentFile
        )
        # Keep Ctrl+P cycling scoped to the popup while it owns focus.
        recent_next_sc = QShortcut(
            QKeySequence('Ctrl+P'),
            self.generic_symbol_widget,
            lambda: self.generic_symbol_widget.navigate_next(wrap=True),
        )
        recent_next_sc.setContext(Qt.WidgetWithChildrenShortcut)

    def removeRecentFile(self, path, prompt=True):
        if prompt:
            reply = self.show_question_msg(
                'Remove Recent File',
                f'Are you sure you want to remove this file from the recent list?\n{path}',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes
            )
            if reply != QMessageBox.Yes:
                return

        recent = self._current_settings.get('recent_files', [])
        if path in recent:
            recent.remove(path)
            self._current_settings['recent_files'] = recent
            self.saveSettings()
            self.updateRecentFilesMenu()

        if hasattr(self, 'generic_symbol_widget') and self.generic_symbol_widget.isVisible():
            self.generic_symbol_widget.remove_item_by_data(path)

    def showOpenTabs(self):
        if hasattr(self, 'generic_symbol_widget') and self.generic_symbol_widget.isVisible():
            self.generic_symbol_widget.navigate_next(wrap=True)
            return

        symbols = []
        mru_widgets = getattr(self.tab, '_mru_tabs', [])
        ordered_indices = []

        for w in mru_widgets:
            idx = self.tab.indexOf(w)
            if idx >= 0 and idx not in ordered_indices:
                ordered_indices.append(idx)

        for i in range(self.tab.count()):
            if i not in ordered_indices:
                ordered_indices.append(i)

        for i in ordered_indices:
            text = self.tab.tabText(i)
            widget = self.tab.widget(i)
            path = widget.file_path if hasattr(widget, 'file_path') else ''
            name = text
            if path:
                name += ' - ' + os.path.dirname(path)
            symbols.append({'name': name, 'line': i, 'indent': 0})

        def on_tab_selected(index):
            if 0 <= index < self.tab.count():
                self.tab.setCurrentIndex(index)
                current_widget = self.tab.widget(index)
                if current_widget and hasattr(current_widget, 'edit'):
                    current_widget.edit.setFocus()

        self._show_generic_symbol_widget(
            symbols, on_tab_selected,
            hide_search=True,
            auto_accept_on_ctrl_release=True
        )
        # Keep Ctrl+Tab / Ctrl+Shift+Tab cycling scoped to the popup while it owns focus.
        open_tabs_next_sc = QShortcut(
            QKeySequence('Ctrl+Tab'),
            self.generic_symbol_widget,
            lambda: self.generic_symbol_widget.navigate_next(wrap=True),
        )
        open_tabs_next_sc.setContext(Qt.WidgetWithChildrenShortcut)
        open_tabs_prev_sc = QShortcut(
            QKeySequence('Ctrl+Shift+Tab'),
            self.generic_symbol_widget,
            lambda: self.generic_symbol_widget.navigate_prev(wrap=True),
        )
        open_tabs_prev_sc.setContext(Qt.WidgetWithChildrenShortcut)

        if self.tab.count() > 1:
            self.generic_symbol_widget.navigate_next()

    def saveScriptAs(self):
        index = self.tab.currentIndex()
        if index < 0:
            return
        cont = self.tab.widget(index)

        d = os.getenv('HOME')
        if not d:
            d = os.path.expanduser('~')
        if hasattr(cont, 'file_path') and cont.file_path:
            d = os.path.dirname(cont.file_path)

        path = QFileDialog.getSaveFileName(self, 'Save script as', d, FILE_DIALOG_FILTER_STRING)
        if path[0]:
            norm_target = os.path.normcase(os.path.realpath(path[0]))
            existing_idx = None
            for i in range(self.tab.count()):
                w = self.tab.widget(i)
                w_fp = getattr(w, 'file_path', None)
                if w_fp and os.path.normcase(os.path.realpath(w_fp)) == norm_target:
                    existing_idx = i
                    break
            if existing_idx is not None and existing_idx != index and self.tab.tabNeedsSaving(existing_idx):
                res = self.show_question_msg(
                    'Unsaved Changes',
                    'The open tab "%s" has unsaved changes.\n\n'
                    'Do you want to discard them and overwrite this file?'
                    % self.tab.tabText(existing_idx),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if res != QMessageBox.Yes:
                    return
            if self.trimAutoWhitespace_act.isChecked():
                self.trimTrailingWhitespace()
            text = self.tab.getCurrentText()
            try:
                write_file_text_atomic(path[0], text)
                self.addRecentFile(path[0])
                if existing_idx is not None:
                    existing_w = self.tab.widget(existing_idx)
                    if existing_idx == index:
                        if hasattr(existing_w, 'edit') and existing_w.edit:
                            existing_w.edit.document().setModified(False)
                            existing_w.edit.save_file_state()
                    else:
                        if hasattr(existing_w, 'edit') and existing_w.edit:
                            for attr in (
                                'needs_loading_file',
                                'needs_loading_text',
                                'needs_loading_modified',
                            ):
                                if hasattr(existing_w.edit, attr):
                                    delattr(existing_w.edit, attr)
                            existing_w.edit.setPlainText(text)
                            existing_w.edit.document().setModified(False)
                        self.tab.setCurrentIndex(existing_idx)
                    existing_w._loaded_mtime = os.path.getmtime(path[0])
                    existing_w._encoding_lossy = False
                else:
                    self.tab.addNewTab(os.path.basename(path[0]), text, file_path=path[0])
                self.out.showMessage('Saved to: %s' % os.path.normpath(path[0]))
            except Exception as e:
                err_msg = 'Error saving file: %s (%s)' % (os.path.normpath(path[0]), str(e))
                self.out.showMessage(err_msg)
                self.show_warning_msg('Save Error', err_msg)


    def saveScript(self):
        index = self.tab.currentIndex()
        if index < 0:
            return
        cont = self.tab.widget(index)
        if self.trimAutoWhitespace_act.isChecked():
            self.trimTrailingWhitespace()

        text = self.tab.getCurrentText()

        # Check if the tab already has an associated file path
        if hasattr(cont, 'file_path') and cont.file_path and os.path.exists(os.path.dirname(cont.file_path)):
            if getattr(cont, '_encoding_lossy', False):
                res = self.show_question_msg(
                    'Encoding Warning',
                    'This file was opened with unsupported characters replaced. '
                    'Saving it now as UTF-8 may overwrite original characters.\n\nDo you want to continue?',
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if res != QMessageBox.Yes:
                    return
            loaded_mtime = getattr(cont, '_loaded_mtime', None)
            if loaded_mtime is not None and os.path.exists(cont.file_path):
                try:
                    disk_mtime = os.path.getmtime(cont.file_path)
                    if abs(disk_mtime - loaded_mtime) > 1e-6:
                        res = self.show_question_msg(
                            'File Modified Externally',
                            'The file "%s" has been modified outside the editor.\n\nDo you want to overwrite it?'
                            % os.path.basename(cont.file_path),
                            QMessageBox.Yes | QMessageBox.No,
                            QMessageBox.No,
                        )
                        if res != QMessageBox.Yes:
                            return
                except OSError:
                    pass
            try:
                write_file_text_atomic(cont.file_path, text)
                cont._loaded_mtime = os.path.getmtime(cont.file_path)
                cont._encoding_lossy = False
                self.out.showMessage('Saved to: %s' % os.path.normpath(cont.file_path))
                cont.edit.document().setModified(False)
                cont.edit.save_file_state()
                self.tab.update_tab_git_status(index)
                self.updateStatusBarInfo()
            except Exception as e:
                err_msg = 'Error saving file: %s (%s)' % (os.path.normpath(cont.file_path), str(e))
                self.out.showMessage(err_msg)
                self.show_warning_msg('Save Error', err_msg)
            return

        # Otherwise do Save As
        d = os.getenv('HOME')
        if not d:
            d = os.path.expanduser('~')
        path = QFileDialog.getSaveFileName(self, 'Save script', d, FILE_DIALOG_FILTER_STRING)
        if path[0]:
            try:
                write_file_text_atomic(path[0], text)
                cont._loaded_mtime = os.path.getmtime(path[0])
                cont._encoding_lossy = False
                self.addRecentFile(path[0])
                if hasattr(cont, 'file_path'):
                    cont.file_path = path[0]
                if hasattr(cont, 'language'):
                    cont.language = None
                self.tab.setTabText(index, os.path.basename(path[0]))
                self.tab.setTabToolTip(index, os.path.normpath(path[0]))
                self.tab.update_tab_output_indicator(index)
                self.refresh_tab_output_scope(cont)
                self.out.showMessage('Saved to: %s' % os.path.normpath(path[0]))
                self.tab.update_tab_git_status(index)
                self.updateStatusBarInfo()
                cont.edit.document().setModified(False)
                cont.edit._shared_state_path = path[0]
                cont.edit.save_file_state()
                if hasattr(cont, 'edit') and hasattr(cont.edit, 'applyHightLighter'):
                    cont.edit.applyHightLighter(self._current_settings.get('theme', 'Multi Script Editor'))
            except Exception as e:
                err_msg = 'Error saving file: %s (%s)' % (os.path.normpath(path[0]), str(e))
                self.out.showMessage(err_msg)
                self.show_warning_msg('Save Error', err_msg)

    def openDiffDialog(self):
        idx = self.tab.currentIndex()
        if idx < 0:
            return

        current_widget = self.tab.widget(idx)
        current_file = getattr(current_widget, 'file_path', "") if current_widget else ""
        if not current_file or not os.path.exists(current_file):
            return

        edit_widget = getattr(current_widget, 'edit', None) if current_widget else None
        center_w = edit_widget if edit_widget else self

        qss, colors, font = self._popup_style_args(edit_widget, apply_symbols_size=False)

        popup = CompareWidget(self.tab, idx, parent=self, center_widget=center_w, qss=qss, font=font, colors=colors)
        if hasattr(popup, 'exec'):
            popup.exec()
        else:
            popup.exec_()

    def openGitPopup(self):
        if not getattr(self, '_version_control_enabled', False):
            self.showStatusMessage("Version Control (GIT) is disabled in options.")
            return

        idx = self.tab.currentIndex()
        if idx < 0:
            return

        current_widget = self.tab.widget(idx)
        file_path = getattr(current_widget, 'file_path', "") if current_widget else ""

        if not file_path or not os.path.exists(file_path):
            self.showStatusMessage("Current tab does not have a saved file on disk.")
            return

        if not GitManager.is_in_repo(file_path):
            self.showStatusMessage("Current file is not in a Git repository.")
            return

        edit_widget = getattr(current_widget, 'edit', None) if current_widget else None
        center_w = edit_widget if edit_widget else self

        qss, colors, font = self._popup_style_args(edit_widget)

        popup = GitPopupWidget(
            parent=self,
            center_widget=center_w,
            qss=qss,
            font=font,
            colors=colors,
            file_path=file_path,
            tab_widget=self.tab,
            tab_index=idx
        )
        if hasattr(popup, 'exec'):
            popup.exec()
        else:
            popup.exec_()

    def _record_menu_action_recent(self, action):
        record_menu_action_recent(self, action)

    def openCommandPalette(self):
        idx = self.tab.currentIndex()
        current_widget = self.tab.widget(idx) if idx >= 0 else None
        edit_widget = getattr(current_widget, 'edit', None) if current_widget else None
        center_w = edit_widget if edit_widget else self

        qss, colors, font = self._popup_style_args(edit_widget)

        popup = CommandPaletteWidget(
            parent=self,
            center_widget=center_w,
            qss=qss,
            font=font,
            colors=colors,
            editor=self,
        )
        if hasattr(popup, 'exec'):
            popup.exec()
        else:
            popup.exec_()

    def _on_tab_changed_sync_explorer(self, index):
        if hasattr(self, 'explorer_widget') and getattr(self.explorer_widget, 'auto_sync_tab_btn', None):
            if self.explorer_widget.auto_sync_tab_btn.isChecked():
                self._sync_explorer_to_tab()

    def _sync_explorer_to_tab(self):
        index = self.tab.currentIndex()
        if index >= 0:
            w = self.tab.widget(index)
            if hasattr(w, 'file_path') and w.file_path and os.path.exists(w.file_path):
                if (
                    not getattr(self.explorer_widget, '_is_initialized', True)
                    and hasattr(self.explorer_widget, 'set_pending_root_path')
                ):
                    self.explorer_widget._pending_select_file = os.path.abspath(w.file_path)
                    self.explorer_widget.set_pending_root_path(w.file_path)
                else:
                    self.explorer_widget.select_file(w.file_path)

    def loadScript(self, file_path=None):
        if file_path and isinstance(file_path, str) and os.path.exists(file_path):
            try:
                text, used_replacement = read_file_text_with_info(file_path)
            except OSError as e:
                self.show_warning_msg('Open Error', 'Error opening file: %s (%s)' % (file_path, e))
                return
            self.tab.addNewTab(os.path.basename(file_path), text, file_path=file_path)
            current_w = self.tab.currentWidget()
            if current_w is not None:
                current_w._encoding_lossy = used_replacement
            self.addRecentFile(file_path)
            return

        d = os.getenv('HOME')
        if not d:
            d = os.path.expanduser('~')
        path = QFileDialog.getOpenFileName(self, 'Open script', d, FILE_DIALOG_FILTER_STRING)
        if path[0]:
            if os.path.exists(path[0]):
                try:
                    text, used_replacement = read_file_text_with_info(path[0])
                except OSError as e:
                    self.show_warning_msg('Open Error', 'Error opening file: %s (%s)' % (path[0], e))
                    return
                self.tab.addNewTab(os.path.basename(path[0]), text, file_path=path[0])
                current_w = self.tab.currentWidget()
                if current_w is not None:
                    current_w._encoding_lossy = used_replacement
                self.addRecentFile(path[0])

    def addRecentFile(self, path):
        data = self._current_settings
        recent = data.get('recent_files', [])
        if path in recent:
            recent.remove(path)
        recent.insert(0, path)
        recent = recent[:20]
        data['recent_files'] = recent
        if not getattr(self, '_isolated', False):
            self.save_settings_requested.emit(data)
        self.updateRecentFilesMenu()

    def updateRecentFilesMenu(self):
        if not hasattr(self, 'recent_files_menu'):
            return
        self.recent_files_menu.clear()
        data = self._current_settings
        recent = data.get('recent_files', [])
        if not recent:
            a = self.recent_files_menu.addAction("No recent files")
            a.setEnabled(False)
            return
        open_icon = QIcon(icons['open'])
        missing_icon = QIcon(icons['missing'])

        for path in recent:
            act = QAction(os.path.basename(path), self)
            act.setToolTip(path)
            if os.path.exists(path):
                act.setIcon(open_icon)
                act.setStatusTip(f"Open recent file: {path}")
            else:
                act.setIcon(missing_icon)
                act.setStatusTip(f"Missing recent file: {path}")
            act.triggered.connect(partial(self.openRecentFile, path))
            self.recent_files_menu.addAction(act)

        self.recent_files_menu.addSeparator()
        clear_act = QAction("Clear recent", self)
        clear_act.setStatusTip("Clear the list of recent files")
        clear_act.triggered.connect(self.clearRecentFiles)
        self.recent_files_menu.addAction(clear_act)

    def clearRecentFiles(self):
        reply = self.show_question_msg(
            'Clear Recent Files',
            'Are you sure you want to clear the recent files list?',
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            data = self._current_settings
            data['recent_files'] = []
            if not getattr(self, '_isolated', False):
                self.save_settings_requested.emit(data)
            self.updateRecentFilesMenu()

    def openRecentFile(self, path):
        if os.path.exists(path):
            try:
                text, used_replacement = read_file_text_with_info(path)
            except OSError as e:
                self.show_warning_msg('Open Error', 'Error opening file: %s (%s)' % (path, e))
                return
            curr_idx = self.tab.currentIndex()
            insert_idx = curr_idx + 1 if curr_idx >= 0 else None
            self.tab.addNewTab(os.path.basename(path), text, file_path=path, insert_index=insert_idx)
            current_w = self.tab.currentWidget()
            if current_w is not None:
                current_w._encoding_lossy = used_replacement
            self.addRecentFile(path)
        else:
            reply = self.show_question_msg(
                'File not found',
                f'The file {path} does not exist.\nDo you want to remove it from the recent list?',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                self.removeRecentFile(path, prompt=False)

    def _replace_document_text_preserving_undo(self, edit, new_text):
        document = edit.document()
        cursor = edit.textCursor()
        old_pos = cursor.position()
        edit_cursor = QTextCursor(document)
        edit_cursor.beginEditBlock()
        try:
            edit_cursor.select(QTextCursor.Document)
            edit_cursor.insertText(new_text)
        finally:
            edit_cursor.endEditBlock()
        restored = edit.textCursor()
        restored.setPosition(min(old_pos, max(0, document.characterCount() - 1)))
        edit.setTextCursor(restored)

    def tabsToSpaces(self):
        edit = self.tab.current() if hasattr(self.tab, 'current') else None
        if edit and hasattr(edit, 'isReadOnly') and edit.isReadOnly():
            return
        current_text = self.tab.getCurrentText()
        converted_text = current_text.replace('\t', '    ')
        if converted_text == current_text:
            return
        if edit and hasattr(edit, 'textCursor') and hasattr(edit, 'setTextCursor'):
            self._replace_document_text_preserving_undo(edit, converted_text)
        else:
            self.tab.setCurrentText(converted_text)
            current_index = self.tab.currentIndex()
            self.tab.widget(current_index).edit.document().setModified(True)

    def spacesToTabs(self):
        edit = self.tab.current() if hasattr(self.tab, 'current') else None
        if edit and hasattr(edit, 'isReadOnly') and edit.isReadOnly():
            return
        current_text = self.tab.getCurrentText()
        converted_text = current_text.replace('    ', '\t')
        if converted_text == current_text:
            return
        if edit and hasattr(edit, 'textCursor') and hasattr(edit, 'setTextCursor'):
            self._replace_document_text_preserving_undo(edit, converted_text)
        else:
            self.tab.setCurrentText(converted_text)
            current_index = self.tab.currentIndex()
            self.tab.widget(current_index).edit.document().setModified(True)

    def trimTrailingWhitespace(self):
        index = self.tab.currentIndex()
        if index < 0:
            return
        cont = self.tab.widget(index)
        if not hasattr(cont, 'edit'):
            return

        edit = cont.edit
        if edit.isReadOnly():
            return
        cursor = edit.textCursor()
        cursor.beginEditBlock()
        changed = False

        document = edit.document()
        for i in range(document.blockCount()):
            block = document.findBlockByNumber(i)
            text = block.text()
            if text.endswith(' ') or text.endswith('\t'):
                stripped = text.rstrip(' \t')
                diff = len(text) - len(stripped)
                if diff > 0:
                    c = QTextCursor(block)
                    c.movePosition(QTextCursor.EndOfBlock)
                    c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, diff)
                    c.removeSelectedText()
                    changed = True

        cursor.endEditBlock()
        if changed:
            edit._cancel_pending_autocomplete()

    def insertText(self, text):
        self.tab.addToCurrent(text)

    def always_ontop(self):
        """Set the window to always be on top or turn off the feature."""
        state = self.always_ontop_act.isChecked()
        flags = self.windowFlags()
        if state:
            flags |= Qt.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowStaysOnTopHint

        # Workaround for PySide6: ensure window buttons remain enabled
        flags |= Qt.WindowCloseButtonHint | Qt.WindowMinMaxButtonsHint

        self.setWindowFlags(flags)
        self.show()

    def toggleHighDpiScaling(self, state=None):
        """Persist High DPI scaling preference for standalone restarts."""
        if getattr(self, '_loading_settings', False):
            return
        self.saveSettings()
        if self.statusBar():
            self.statusBar().showMessage(
                'High DPI scaling will take effect on next restart',
                5000,
            )

    def apply_settings(self, settings):
        self._current_settings = deepcopy(settings) if getattr(self, '_isolated', False) else settings
        self.applyShortcutProfile(self._current_settings.get('shortcut_profile'))
        self.loadSettings()
    def loadSettings(self):
        self._loading_settings = True
        try:
            data = self._current_settings
            self.recordExecutionTime_act.setChecked(data.get('record_execution_time', True))
            self.showExecutionNavigation_act.setChecked(data.get('show_execution_navigation', True))
            self.setExecutionNavigationVisible(self.showExecutionNavigation_act.isChecked())
            self.highDpiScaling_act.setChecked(bool(data.get('high_dpi_scaling', False)))
            per_tab_output = bool(data.get('per_tab_output', False))
            self.perTabOutput_act.setChecked(per_tab_output)

            always_ontop = data.get('always_ontop', False)
            center = data.get('center', None)
            clear_exec = data.get('clear_execute', None)
            echo_exec = data.get('echo_execute', False)
            echo_code = bool(data.get('echo_executed_code', True))
            self.echo_code_act.setChecked(echo_code)
            geo = data.get('geometry', None)
            is_max = data.get('maximized', False)
            out_wrap = data.get('out_wrap', None)
            outFontSize = data.get('outFontSize', 10)
            splitter = data.get('splitter', [400, 600])
            horizontal_splitter_sizes = data.get('horizontal_splitter', [280, 520])
            wrap = data.get('wrap', None)
            show_whitespace = data.get('show_whitespace', False)
            font = data.get('font', False)
            autocomplete = data.get('autocomplete', True)
            fuzzy_autocomplete = data.get('fuzzy_autocomplete', True)
            show_docstrings = data.get('show_docstrings', True)
            trim_auto_whitespace = data.get('trim_auto_whitespace', False)

            if not getattr(self, '_isolated', False) and not getattr(self, '_embedded', False):
                if geo:
                    self.move(geo[0], geo[1])
                    self.resize(geo[2], geo[3])
                else:
                    self.resize(1090, 1080)

                if is_max:
                    self.showMaximized()

                if center:
                    x, y = center
                    geo = self.geometry()
                    geo.moveCenter(QPoint(x, y))
                    self.setGeometry(geo)

            output_bottom = data.get('output_bottom', False)
            self.outputBottom_act.setChecked(output_bottom)
            self.toggleOutputBottom(output_bottom)

            if splitter:
                if all(s > 0 for s in splitter):
                    self._last_splitter_sizes = splitter
                    self.splitter.setSizes(splitter)
                else:
                    default_sizes = self.getDefaultSplitterSizes()
                    self._last_splitter_sizes = default_sizes
                    self.splitter.setSizes(default_sizes)
            else:
                default_sizes = self.getDefaultSplitterSizes()
                self._last_splitter_sizes = default_sizes
                self.splitter.setSizes(default_sizes)

            if horizontal_splitter_sizes:
                if horizontal_splitter_sizes[0] > 0 and horizontal_splitter_sizes[0] < 280:
                    horizontal_splitter_sizes[0] = 280
                self._last_horizontal_splitter_sizes = horizontal_splitter_sizes
            if out_wrap is not None:
                self.out_wordWrap_act.setChecked(out_wrap)
                self.toggleOutputWordWrap(out_wrap)
            if wrap is not None:
                self.wordWrap_act.setChecked(wrap)
                self.tab.wordWrap(wrap)
            if clear_exec:
                self.clear_exec_act.setChecked(clear_exec)
                self.show_clear_exec()
            self.print_command_act.setChecked(bool(echo_exec) and echo_code)
            self.update_echo_command_action(echo_code)
            self.always_ontop_act.setChecked(always_ontop)
            if not getattr(self, '_isolated', False) and not getattr(self, '_embedded', False):
                current_flags = self.windowFlags()
                new_flags = current_flags

                if always_ontop:
                    new_flags |= Qt.WindowStaysOnTopHint
                else:
                    new_flags &= ~Qt.WindowStaysOnTopHint

                # PySide6 workaround to keep window controls enabled
                new_flags |= Qt.WindowCloseButtonHint | Qt.WindowMinMaxButtonsHint

                if current_flags != new_flags:
                    self.setWindowFlags(new_flags)
                    if self.isVisible():
                        self.show()
            if show_whitespace is not None:
                self.tab.render_whitespace(show_whitespace)
                for output in self.iter_outputs():
                    output.render_whitespace(show_whitespace)
                self.whitespace_act.setChecked(show_whitespace)
            if font:
                self.tab.set_start_font(font)
                for output in self.iter_outputs():
                    output.set_start_font(font)

                outline_font = QFont(self.out.font())
                if outline_font.pointSize() > 0:
                    outline_font.setPointSize(max(1, int(outline_font.pointSize() * 0.8)))
                elif outline_font.pixelSize() > 0:
                    outline_font.setPixelSize(max(1, int(outline_font.pixelSize() * 0.8)))
                if hasattr(self, 'outline_widget'):
                    self.outline_widget.set_font(outline_font)
                self.current_outline_font = outline_font
            self.autocomplete_act.setChecked(autocomplete)
            self.fuzzy_autocomplete_act.setChecked(fuzzy_autocomplete)
            self.show_docstrings_act.setChecked(show_docstrings)
            self.trimAutoWhitespace_act.setChecked(trim_auto_whitespace)

            for output in self.iter_outputs():
                f = output.font()
                f.setPointSize(outFontSize)
                output.setFont(f)

            show_explorer = data.get('show_explorer', False)
            if hasattr(self, 'explorer_widget'):
                bookmarks = data.get('explorer_bookmarks', [])
                if bookmarks:
                    self.explorer_widget.set_bookmarks(bookmarks)
                path = data.get('explorer_current_path', '')
                if path and os.path.exists(path):
                    if show_explorer or not hasattr(self.explorer_widget, 'set_pending_root_path'):
                        self.explorer_widget.set_root_path(path)
                    else:
                        self.explorer_widget.set_pending_root_path(path)
                if getattr(self.explorer_widget, 'auto_sync_tab_btn', None):
                    auto_sync = data.get('explorer_auto_sync', False)
                    self.explorer_widget.auto_sync_tab_btn.blockSignals(True)
                    self.explorer_widget.auto_sync_tab_btn.setChecked(auto_sync)
                    self.explorer_widget.auto_sync_tab_btn.blockSignals(False)
                    if auto_sync:
                        self._sync_explorer_to_tab()
                if getattr(self.explorer_widget, 'filter_supported_btn', None):
                    filter_supported = data.get('explorer_filter_supported', data.get('explorer_show_all_files', True))
                    self.explorer_widget.filter_supported_btn.setChecked(filter_supported)
                    self.explorer_widget.proxy_model.setFilterSupportedOnly(filter_supported)

            if hasattr(self, 'outline_widget'):
                if hasattr(self.outline_widget, 'sort_btn'):
                    self.outline_widget.sort_btn.setChecked(data.get('outline_sort_alphabetical', False))
                if hasattr(self.outline_widget, 'sync_btn'):
                    self.outline_widget.sync_btn.setChecked(data.get('outline_follow_cursor', False))

            if show_explorer:
                self.toggleExplorer(True)
            else:
                show_outline = data.get('show_outline', False)
                self.showOutline_act.setChecked(show_outline)
                self.toggleOutline(show_outline)


            show_output = data.get('show_output', True)
            self.showOutput_act.setChecked(show_output)
            self.toggleOutput(show_output)

            show_menus = data.get('show_menus', True)
            self.toggleMenus_act.setChecked(show_menus)
            self.toggleMenuBar(show_menus)

            show_toolbar = data.get('show_toolbar', True)
            self.toggleEditorToolbar_act.blockSignals(True)
            self.toggleEditorToolbar_act.setChecked(show_toolbar)
            self.toggleEditorToolbar_act.blockSignals(False)
            self.editor_toolbar.setVisible(show_toolbar)

            syntax_check = data.get('syntax_check', True)
            self.syntaxCheck_act.setChecked(syntax_check)
            self.toggleSyntaxCheck(syntax_check)

            highlight_all = data.get('highlight_all_occurrences', True)
            self.highlightAllOccurrences_act.setChecked(highlight_all)

            occurrences_case_sensitive = data.get('occurrences_case_sensitive', False)
            self.occurrencesCaseSensitive_act.setChecked(occurrences_case_sensitive)

            prefer_single_quotes = data.get('prefer_single_quotes', False)
            self.preferSingleQuotes_act.setChecked(prefer_single_quotes)

            quick_tab_switching = data.get('quick_tab_switching', True)
            self.quickTabSwitching_act.setChecked(quick_tab_switching)

            show_status_tips = data.get('show_status_tips', True)
            self.showStatusTips_act.setChecked(show_status_tips)
            self.toggleStatusTips(show_status_tips)

            version_control = data.get('version_control', False)
            self.versionControl_act.setChecked(version_control)
            self.toggleVersionControl(version_control)

            auto_close_delimiters = data.get('auto_close_delimiters', True)
            self.autoCloseDelimiters_act.setChecked(auto_close_delimiters)

            show_breadcrumbs = data.get('show_breadcrumbs', False)
            self.showBreadcrumbs_act.setChecked(show_breadcrumbs)
            for i in range(self.tab.count()):
                container = self.tab.widget(i)
                if container and hasattr(container, 'breadcrumbs'):
                    container.breadcrumbs.setVisible(show_breadcrumbs)

            if hasattr(self, 'randomize_custom_act'):
                self.randomize_custom_act.setChecked(data.get('randomize_custom_at_startup', False))

            self.updateRecentFilesMenu()

            theme = data.get('theme', 'Multi Script Editor')
            if (
                not getattr(self, '_isolated', False)
                and data.get('randomize_custom_at_startup', False)
                and not getattr(self, '_theme_randomized', False)
            ):
                self._theme_randomized = True
                custom_themes = self.getCustomThemes()
                if custom_themes:
                    theme = random.choice(custom_themes)
                    data['theme'] = theme
            if theme == 'default':
                theme = 'Multi Script Editor'
            self._current_settings['theme'] = theme
            if getattr(self, '_initializing_theme', False):
                self._current_colors_cache = design.getColors(theme, owner=self)
                self._current_editor_style_cache = design.applyColorToMainStyle(
                    self._current_colors_cache
                )
                self.current_outline_font = self._compute_outline_font(
                    self._current_colors_cache
                )
            else:
                self.applyTheme(theme)
            self.togglePerTabOutput(per_tab_output)
            dcc_bridge = getattr(self, '_dcc_log_bridge', None)
            if dcc_bridge is not None:
                dcc_settings = data.get('dcc_log_settings') or {}
                ctx_cfg = dcc_settings.get(managers.context, {}) if isinstance(dcc_settings, dict) else {}
                if not ctx_cfg and managers.context == 'maya':
                    ctx_cfg = {
                        'enabled': data.get('maya_log_enabled', True),
                        'levels': data.get('maya_log_levels'),
                    }
                dcc_bridge.set_levels(ctx_cfg.get('levels'))
                dcc_bridge.set_enabled(bool(ctx_cfg.get('enabled', True)))
                context_menu = getattr(self, 'context_menu', None)
                if context_menu is not None and hasattr(context_menu, 'sync_from_bridge'):
                    context_menu.sync_from_bridge()
                if not getattr(self, '_startup_in_progress', False):
                    dcc_bridge.flush_initial_history()
        finally:
            self._loading_settings = False
            self.applyCompactLayout()

    def saveSettings(self):
        if getattr(self, '_isolated', False) or getattr(self, '_loading_settings', False):
            return
        settings = self._current_settings
        geo = self.normalGeometry() if hasattr(self, 'normalGeometry') else self.geometry()
        frame_offset_x = self.geometry().x() - self.x()
        frame_offset_y = self.geometry().y() - self.y()
        sGeo = [geo.x() - frame_offset_x, geo.y() - frame_offset_y, geo.width(), geo.height()]
        center = [geo.center().x(), geo.center().y()]
        is_max = self.isMaximized()
        out_pt = self.out.getFontSize()
        size = max(8, out_pt)
        split_sizes = self.splitter.sizes()
        if not self.showOutput_act.isChecked() or any(s == 0 for s in split_sizes):
            split_sizes = getattr(self, '_last_splitter_sizes', self.getDefaultSplitterSizes())
        horizontal_split_sizes = self.horizontal_splitter.sizes()
        if horizontal_split_sizes[0] == 0:
            horizontal_split_sizes = getattr(self, '_last_horizontal_splitter_sizes', [280, 520])
        out_word_wrap = self.out_wordWrap_act.isChecked()
        clear_execute = self.clear_exec_act.isChecked()
        echo_execute = self.print_command_act.isChecked()
        word_wrap = self.wordWrap_act.isChecked()
        always_ontop = self.always_ontop_act.isChecked()
        show_whitespace = self.whitespace_act.isChecked()

        show_outline = self.showOutline_act.isChecked()
        show_explorer = self.showExplorer_act.isChecked()
        explorer_bookmarks = self.explorer_widget.get_bookmarks() if hasattr(self, 'explorer_widget') else []
        explorer_current_path = self.explorer_widget.get_current_root() if hasattr(self, 'explorer_widget') else ""
        explorer_auto_sync = self.explorer_widget.auto_sync_tab_btn.isChecked() if hasattr(self, 'explorer_widget') and getattr(self.explorer_widget, 'auto_sync_tab_btn', None) else False
        explorer_filter_supported = self.explorer_widget.filter_supported_btn.isChecked() if hasattr(self, 'explorer_widget') and getattr(self.explorer_widget, 'filter_supported_btn', None) else True
        outline_sort_alphabetical = self.outline_widget._sort_alphabetical if hasattr(self, 'outline_widget') else False
        outline_follow_cursor = self.outline_widget._follow_cursor if hasattr(self, 'outline_widget') else False
        show_output = self.showOutput_act.isChecked()
        show_menus = self.toggleMenus_act.isChecked()
        show_toolbar = self.toggleEditorToolbar_act.isChecked()
        syntax_check = self.syntaxCheck_act.isChecked()
        highlight_all = self.highlightAllOccurrences_act.isChecked()
        occurrences_case_sensitive = self.occurrencesCaseSensitive_act.isChecked()
        prefer_single_quotes = self.preferSingleQuotes_act.isChecked()
        output_bottom = self.outputBottom_act.isChecked()
        quick_tab_switching = self.quickTabSwitching_act.isChecked()
        show_status_tips = self.showStatusTips_act.isChecked()
        version_control = self.versionControl_act.isChecked()
        auto_close_delimiters = self.autoCloseDelimiters_act.isChecked()
        autocomplete = self.autocomplete_act.isChecked()
        fuzzy_autocomplete = self.fuzzy_autocomplete_act.isChecked()
        show_docstrings = self.show_docstrings_act.isChecked()
        trim_auto_whitespace = self.trimAutoWhitespace_act.isChecked()
        randomize_custom = self.randomize_custom_act.isChecked() if hasattr(self, 'randomize_custom_act') else False

        current_theme_name = settings.get('theme', 'Multi Script Editor')
        theme_colors = design.getColors(current_theme_name, owner=self)
        theme_has_custom_font = 'font' in theme_colors and theme_colors['font']

        font_data = dict()
        if not theme_has_custom_font and self.tab.count() > 0 and self.tab.widget(0) and hasattr(self.tab.widget(0), 'edit'):
            editor_font = self.tab.widget(0).edit.font()
            pt_size = self.tab.widget(0).edit.getFontSize()

            zoom_delta = getattr(self, '_temporary_zoom_delta', 0)
            if zoom_delta:
                pt_size = max(1, pt_size - zoom_delta)

            font_data.update({
                "family": editor_font.family(),
                "pointSize": pt_size,
                "weight": editor_font.weight(),
                "italic": editor_font.italic()
            })
        else:
            font_data = settings.get('font', {})

        dcc_log_settings = dict(settings.get('dcc_log_settings') or {})
        dcc_bridge = getattr(self, '_dcc_log_bridge', None)
        if dcc_bridge is not None and managers.context:
            dcc_log_settings[managers.context] = {
                'enabled': dcc_bridge.is_enabled(),
                'levels': dcc_bridge.levels(),
            }

        data = dict(
            geometry=sGeo,
            maximized=is_max,
            center=center,
            outFontSize=size,
            splitter=split_sizes,
            horizontal_splitter=horizontal_split_sizes,
            wrap=word_wrap,
            out_wrap=out_word_wrap,
            echo_execute=echo_execute,
            echo_executed_code=self.echo_code_act.isChecked(),
            record_execution_time=self.recordExecutionTime_act.isChecked(),
            show_execution_navigation=self.showExecutionNavigation_act.isChecked(),
            clear_execute=clear_execute,
            always_ontop=always_ontop,
            high_dpi_scaling=self.highDpiScaling_act.isChecked(),
            show_whitespace=show_whitespace,
            font=font_data,
            show_outline=show_outline,
            show_explorer=show_explorer,
            explorer_bookmarks=explorer_bookmarks,
            explorer_current_path=explorer_current_path,
            explorer_auto_sync=explorer_auto_sync,
            explorer_filter_supported=explorer_filter_supported,
            outline_sort_alphabetical=outline_sort_alphabetical,
            outline_follow_cursor=outline_follow_cursor,
            show_output=show_output,
            show_menus=show_menus,
            show_toolbar=show_toolbar,
            syntax_check=syntax_check,
            highlight_all_occurrences=highlight_all,
            occurrences_case_sensitive=occurrences_case_sensitive,
            prefer_single_quotes=prefer_single_quotes,
            output_bottom=output_bottom,
            per_tab_output=self.perTabOutput_act.isChecked(),
            quick_tab_switching=quick_tab_switching,
            show_status_tips=show_status_tips,
            version_control=version_control,
            auto_close_delimiters=auto_close_delimiters,
            autocomplete=autocomplete,
            fuzzy_autocomplete=fuzzy_autocomplete,
            show_docstrings=show_docstrings,
            trim_auto_whitespace=trim_auto_whitespace,
            randomize_custom_at_startup=randomize_custom,
            show_breadcrumbs=self.showBreadcrumbs_act.isChecked(),
            dcc_log_settings=dcc_log_settings,
            maya_log_enabled=(
                dcc_bridge.is_enabled()
                if dcc_bridge is not None and managers.context == 'maya'
                else bool(settings.get('maya_log_enabled', True))
            ),
            maya_log_levels=(
                dcc_bridge.levels()
                if dcc_bridge is not None and managers.context == 'maya'
                else settings.get(
                    'maya_log_levels',
                    SettingsModel.get_defaults()['maya_log_levels'],
                )
            ),
        )
        settings.update(data)
        settings.pop('measure_execution_duration', None)
        if 'colors' in settings:
            del settings['colors']
        self.save_settings_requested.emit(settings)
        self.applyCompactLayout()

    def openSettingsFile(self):
        path = SettingsModel(owner=self)._get_user_pref_folder()
        self.out.showMessage('>>> Settings folder: %s' % path.replace('\\', '/'))

        if os.path.exists(path):
            self.openFolder(path)
        else:
            self.out.showMessage('>>> Not created!')

    def openThemeEditor(self):
        self.dial = themeEditor.themeEditorClass(self)
        getattr(self.dial, 'exec', self.dial.exec_)()
        self.fillThemeMenu()

    def moveEvent(self, event):
        self.adjustColmpeters()
        super(scriptEditorClass, self).moveEvent(event)

    def adjustColmpeters(self):
        for i in range(self.tab.count()):
            w = self.tab.widget(i).edit
            if w.completer.isVisible():
                w.moveCompleter()

    def resizeEvent(self, event):
        self.adjustColmpeters()
        super(scriptEditorClass, self).resizeEvent(event)

    def openLink(self, name, extra=""):
        webbrowser.open(f"{links[name]}{extra}")

    def openDocumentation(self):
        doc_path = os.path.join(os.path.dirname(__file__), 'docs', 'mse.html')
        webbrowser.open('file://' + doc_path.replace('\\', '/'))

    def about(self):
        dial = about.aboutClass(self)
        if hasattr(dial, 'exec'):
            dial.exec()
        else:
            dial.exec_()

    def shortcuts(self):
        dial = shortcuts.shortcutsClass(self)
        if hasattr(dial, 'exec'):
            dial.exec()
        else:
            dial.exec_()

    def findWidget(self, replace_mode=False):
        focus_widget = QApplication.focusWidget()
        target = 'input'
        anchor_widget = None

        if not replace_mode and (focus_widget == self.out or self.out.isAncestorOf(focus_widget)):
            target = 'output'

        selected_text = ""
        if target == 'output':
            anchor_widget = self.out
            cursor = self.out.textCursor()
            if cursor.hasSelection():
                selected_text = cursor.selectedText()
        else:
            current_widget = self.tab.currentWidget()
            if current_widget and hasattr(current_widget, 'edit'):
                anchor_widget = current_widget.edit
                cursor = current_widget.edit.textCursor()
                if cursor.hasSelection():
                    selected_text = cursor.selectedText()

        if anchor_widget is None:
            return

        for existing in self.findChildren(findWidget.findWidgetClass):
            existing.hide()
            existing.close()
            existing.deleteLater()
        self._find_widget = None

        popup_edit = anchor_widget if target == 'input' else None
        _, _, popup_font = self._popup_style_args(popup_edit)
        w = findWidget.findWidgetClass(anchor_widget, anchor_widget, font=popup_font)
        self._find_widget = w

        def clear_find_widget_reference():
            if getattr(self, '_find_widget', None) is w:
                self._find_widget = None

        w.destroyed.connect(clear_find_widget_reference)
        if selected_text:
            # Replace paragraph separators with spaces or newlines (Qt quirk)
            selected_text = selected_text.replace('\u2029', '\n')
            # Only use first line if multiline
            if '\n' in selected_text:
                selected_text = selected_text.split('\n')[0]
            if '\r' in selected_text:
                selected_text = selected_text.split('\r')[0]
            w.find_le.setText(selected_text)
            w.find_le.selectAll()

        # Restore case sensitive state
        is_case_sensitive = self._current_settings.get('search_case_sensitive', False)
        w.case_cb.setChecked(is_case_sensitive)

        # Save case sensitive state when toggled
        def on_case_toggled(checked):
            self._current_settings['search_case_sensitive'] = checked
            self.saveSettings()

        w.case_cb.toggled.connect(on_case_toggled)

        if target == 'output':
            w.setReplaceEnabled(False)
            w.searchSignal.connect(self.out.search)
            w.setWindowTitle("Find in Log")
        else:
            w.setReplaceEnabled(replace_mode)
            w.searchSignal.connect(self.tab.search)
            if replace_mode:
                w.replaceSignal.connect(self.tab.replace)
                w.replaceAllSignal.connect(self.tab.replaceAll)
            w.setWindowTitle("Replace in Editor" if replace_mode else "Find in Editor")

        w.show()
        w.raise_()

    def openFolder(self, path):
        if os.name == 'nt':
            os.startfile(path)
        elif os.name == 'posix':
            os.system('xdg-open "%s"' % path)
        elif os.name == 'os2':
            os.system('open "%s"' % path)

    # NEW FEATURES METHODS
    def _on_sidebar_tab_changed(self, index):
        if not hasattr(self, 'horizontal_splitter'):
            return
        if self.horizontal_splitter.sizes()[0] > 0:
            if index == 0:
                self.showExplorer_act.setChecked(True)
                self.showOutline_act.setChecked(False)
                if hasattr(self, 'explorer_widget') and hasattr(self.explorer_widget, 'ensure_initialized'):
                    self.explorer_widget.ensure_initialized()
            elif index == 1:
                self.showExplorer_act.setChecked(False)
                self.showOutline_act.setChecked(True)
                self._updateOutlineNow()
        if hasattr(self, 'tab') and hasattr(self.tab, 'toggleExplorer_btn'):
            self.tab.toggleExplorer_btn.blockSignals(True)
            self.tab.toggleExplorer_btn.setChecked(self.showExplorer_act.isChecked())
            self.tab.toggleExplorer_btn.blockSignals(False)

    def toggleExplorer(self, state=None):
        if not hasattr(self, 'sidebar_tab_widget'):
            return

        if state is None:
            sizes = self.horizontal_splitter.sizes()
            is_collapsed = sizes[0] == 0
            is_current_tab = self.sidebar_tab_widget.currentIndex() == 0

            if is_collapsed or not is_current_tab:
                self.sidebar_tab_widget.setCurrentIndex(0)
                restore_sizes = getattr(self, '_last_horizontal_splitter_sizes', [280, 520])
                if not restore_sizes or restore_sizes[0] < 280:
                    restore_sizes = [280, 520]
                self.horizontal_splitter.setSizes(restore_sizes)
                if hasattr(self, 'explorer_widget') and hasattr(self.explorer_widget, 'ensure_initialized'):
                    self.explorer_widget.ensure_initialized()
                self.showExplorer_act.setChecked(True)
                self.showOutline_act.setChecked(False)
            else:
                if sizes[0] != 0:
                    self._last_horizontal_splitter_sizes = sizes
                self.horizontal_splitter.setSizes([0, 800])
                self.showExplorer_act.setChecked(False)
                self.showOutline_act.setChecked(False)
        else:
            self.showExplorer_act.setChecked(state)
            if state:
                self.sidebar_tab_widget.setCurrentIndex(0)
                restore_sizes = getattr(self, '_last_horizontal_splitter_sizes', [280, 520])
                if not restore_sizes or restore_sizes[0] < 280:
                    restore_sizes = [280, 520]
                self.horizontal_splitter.setSizes(restore_sizes)
                if hasattr(self, 'explorer_widget') and hasattr(self.explorer_widget, 'ensure_initialized'):
                    self.explorer_widget.ensure_initialized()
                self.showOutline_act.setChecked(False)
            else:
                if self.horizontal_splitter.sizes()[0] != 0:
                    self._last_horizontal_splitter_sizes = self.horizontal_splitter.sizes()
                self.horizontal_splitter.setSizes([0, 800])

        if hasattr(self, 'tab') and hasattr(self.tab, 'toggleExplorer_btn'):
            self.tab.toggleExplorer_btn.blockSignals(True)
            self.tab.toggleExplorer_btn.setChecked(self.showExplorer_act.isChecked())
            self.tab.toggleExplorer_btn.blockSignals(False)

    def toggleOutline(self, state=None):
        if not hasattr(self, 'sidebar_tab_widget'):
            return

        if state is None:
            sizes = self.horizontal_splitter.sizes()
            is_collapsed = sizes[0] == 0
            is_current_tab = self.sidebar_tab_widget.currentIndex() == 1

            if is_collapsed or not is_current_tab:
                self.sidebar_tab_widget.setCurrentIndex(1)
                restore_sizes = getattr(self, '_last_horizontal_splitter_sizes', [280, 520])
                if not restore_sizes or restore_sizes[0] < 280:
                    restore_sizes = [280, 520]
                self.horizontal_splitter.setSizes(restore_sizes)
                self.showOutline_act.setChecked(True)
                self.showExplorer_act.setChecked(False)
                self._updateOutlineNow()
            else:
                if sizes[0] != 0:
                    self._last_horizontal_splitter_sizes = sizes
                self.horizontal_splitter.setSizes([0, 800])
                self.showOutline_act.setChecked(False)
                self.showExplorer_act.setChecked(False)
        else:
            self.showOutline_act.setChecked(state)
            if state:
                self.sidebar_tab_widget.setCurrentIndex(1)
                restore_sizes = getattr(self, '_last_horizontal_splitter_sizes', [280, 520])
                if not restore_sizes or restore_sizes[0] < 280:
                    restore_sizes = [280, 520]
                self.horizontal_splitter.setSizes(restore_sizes)
                self.showExplorer_act.setChecked(False)
                self._updateOutlineNow()
            else:
                if self.horizontal_splitter.sizes()[0] != 0:
                    self._last_horizontal_splitter_sizes = self.horizontal_splitter.sizes()
                self.horizontal_splitter.setSizes([0, 800])

        if hasattr(self, 'tab') and hasattr(self.tab, 'toggleExplorer_btn'):
            self.tab.toggleExplorer_btn.blockSignals(True)
            self.tab.toggleExplorer_btn.setChecked(self.showExplorer_act.isChecked())
            self.tab.toggleExplorer_btn.blockSignals(False)

    def getDefaultSplitterSizes(self):
        bottom = self.outputBottom_act.isChecked()
        return [600, 400] if bottom else [400, 600]

    def toggleOutput(self, state=None):
        if state is None:
            state = self.showOutput_act.isChecked()
        self.showOutput_act.setChecked(state)
        if not state:
            sizes = self.splitter.sizes()
            if all(s > 0 for s in sizes):
                self._last_splitter_sizes = sizes
        self.verticalLayoutWidget.setVisible(state)
        if state:
            sizes = getattr(self, '_last_splitter_sizes', self.getDefaultSplitterSizes())
            if any(s == 0 for s in sizes):
                sizes = self.getDefaultSplitterSizes()
            self.splitter.setSizes(sizes)

    def toggleMenuBar(self, state=None):
        if state is None:
            state = self.toggleMenus_act.isChecked()
        self.menubar.setVisible(state)
        self.toggleMenus_act.setChecked(state)

        # Dynamic toolbar menu button insertion/removal
        if hasattr(self, 'editor_toolbar') and hasattr(self, 'menu_toggle_act'):
            if not state:
                # Add to toolbar if not already present
                if self.menu_toggle_act not in self.editor_toolbar.actions():
                    self.editor_toolbar.addAction(self.menu_toggle_act)
            else:
                self.editor_toolbar.removeAction(self.menu_toggle_act)

    def toggleOutputBottom(self, state=None):
        if state is None:
            state = self.outputBottom_act.isChecked()
        sizes = self.splitter.sizes()
        if state:
            self.splitter.insertWidget(0, self.verticalLayoutWidget_2)
            self.splitter.insertWidget(1, self.verticalLayoutWidget)
        else:
            self.splitter.insertWidget(0, self.verticalLayoutWidget)
            self.splitter.insertWidget(1, self.verticalLayoutWidget_2)

        if sum(sizes) > 0:
            self.splitter.setSizes(sizes[::-1])
        if hasattr(self, '_last_splitter_sizes') and self._last_splitter_sizes:
            self._last_splitter_sizes = self._last_splitter_sizes[::-1]

    def saveOutputAs(self):
        file_path, _ = QFileDialog.getSaveFileName(self, "Save output as", "", "Python Files (*.py);;All Files (*)")
        if file_path:
            text = self.out.toPlainText()
            try:
                write_file_text_atomic(file_path, text)
            except Exception as e:
                err_msg = f"Failed to save output: {str(e)}"
                self.out.showMessage(err_msg)
                self.showStatusMessage(err_msg)
            else:
                ok_msg = f"Output saved to {file_path}"
                self.out.showMessage(ok_msg)
                self.showStatusMessage(ok_msg)

    def saveOutputToTab(self):
        current_time = time.strftime("%H:%M:%S")
        tab_name = f"output {current_time}"
        text = self.out.toPlainText()
        curr_idx = self.tab.currentIndex()
        insert_idx = curr_idx + 1 if curr_idx >= 0 else None
        self.tab.addNewTab(tab_name, text, insert_index=insert_idx)

    def toggleQuickTabSwitching(self, state=None):
        state = self.quickTabSwitching_act.isChecked()
        self._current_settings['quick_tab_switching'] = state
        self.saveSettings()
        if not state:
            self.tab._ctrl_pressed = False
            self.tab.show_tab_numbers(False)

    def toggleStatusTips(self, state=None):
        state = self.showStatusTips_act.isChecked()
        self._show_status_tips = state
        self._current_settings['show_status_tips'] = state
        self.saveSettings()
        if not state:
            self.statusBar().clearMessage()

    def toggleVersionControl(self, state=None):
        state = self.versionControl_act.isChecked()
        self._version_control_enabled = state
        self._current_settings['version_control'] = state
        self.saveSettings()
        # Clear or update status message if needed
        if state:
            if self.lbl_msg.text() == "Version Control (GIT) is disabled in options.":
                self.showStatusMessage("")
        else:
            self.showStatusMessage("Version Control (GIT) is disabled in options.")
        # Refresh all tabs Git status badges
        if hasattr(self, 'tab') and hasattr(self.tab, 'update_all_tabs_git_status'):
            self.tab.update_all_tabs_git_status()
        # Reuse the current tab result for the status bar.
        self.updateGitStatusBarInfo()

    def toggleAutoCloseDelimiters(self, state=None):
        state = self.autoCloseDelimiters_act.isChecked()
        self._current_settings['auto_close_delimiters'] = state
        self.saveSettings()

    def toggleSyntaxCheck(self, state=None):
        state = self.syntaxCheck_act.isChecked()
        self._current_settings['syntax_check'] = state
        self.saveSettings()

        if state:
            edit = self.tab.current()
            if edit is not None:
                edit.runLinter()
            return

        for i in range(self.tab.count()):
            w = self.tab.widget(i)
            if hasattr(w, 'edit'):
                edit = w.edit
                lint_timer = getattr(edit, '_lint_timer', None)
                if lint_timer is not None:
                    lint_timer.stop()
                edit._last_lint_key = None
                edit.syntax_errors = {}
                if hasattr(w, 'lineNum'):
                    w.lineNum.update()

        self.show_syntax_errors({})
        self.statusBar().clearMessage()

    def toggleHighlightAllOccurrences(self, state=None):
        state = self.highlightAllOccurrences_act.isChecked()
        self._current_settings['highlight_all_occurrences'] = state
        self.saveSettings()
        for i in range(self.tab.count()):
            w = self.tab.widget(i)
            if hasattr(w, 'edit'):
                if state:
                    w.edit.auto_select_all_occurrences()
                else:
                    if w.edit.multi_cursor_manager.has_cursors():
                        w.edit.multi_cursor_manager.clear()
                        w.edit.highlight_current_line()

    def toggleOccurrencesCaseSensitive(self, state=None):
        state = self.occurrencesCaseSensitive_act.isChecked()
        self._current_settings['occurrences_case_sensitive'] = state
        self.saveSettings()
        for i in range(self.tab.count()):
            w = self.tab.widget(i)
            if hasattr(w, 'edit'):
                if self.highlightAllOccurrences_act.isChecked():
                    w.edit.auto_select_all_occurrences()

    def togglePreferSingleQuotes(self, state=None):
        state = self.preferSingleQuotes_act.isChecked()
        self._current_settings['prefer_single_quotes'] = state
        self.saveSettings()

    def toggleBreadcrumbs(self, state=None):
        if state is None:
            state = self.showBreadcrumbs_act.isChecked()
        self.showBreadcrumbs_act.setChecked(state)
        self._current_settings['show_breadcrumbs'] = state
        self.saveSettings()

        for i in range(self.tab.count()):
            container = self.tab.widget(i)
            if container and hasattr(container, 'breadcrumbs'):
                container.breadcrumbs.setVisible(state)

        if state:
            self._updateOutlineNow()

    def _is_symbol_parsing_needed(self):
        outline_active = hasattr(self, 'showOutline_act') and self.showOutline_act.isChecked() and (
            not hasattr(self, 'horizontal_splitter') or self.horizontal_splitter.sizes()[0] != 0
        )
        breadcrumbs_active = hasattr(self, 'showBreadcrumbs_act') and self.showBreadcrumbs_act.isChecked()
        return outline_active or breadcrumbs_active

    def updateOutline(self):
        if not self._is_symbol_parsing_needed():
            return
        self.outline_timer.start(500)

    def _updateOutlineNow(self):
        if not self._is_symbol_parsing_needed():
            return
        edit = self.tab.current()
        if not edit:
            return

        w = self.tab.widget(self.tab.currentIndex())
        if w and hasattr(w, 'effective_extension'):
            ext = w.effective_extension() or '.py'
        elif w and getattr(w, 'file_path', None):
            ext = os.path.splitext(w.file_path)[1].lower() or '.py'
        else:
            ext = '.py'

        if hasattr(edit, 'syntax_errors') and edit.syntax_errors:
            if hasattr(self, 'outline_widget'):
                self.outline_widget.set_symbols([])
            return

        cache_key = (edit.document().revision(), ext)
        if cache_key == getattr(edit, '_outline_cache_key', None):
            symbols = getattr(edit, '_outline_cached_symbols', ())
            self.set_outline_symbols(symbols, ext)
            return

        code = self.tab.getTabText(self.tab.currentIndex())
        self.update_outline_requested.emit(code, ext)

    def set_outline_symbols(self, symbols, ext='.py'):
        theme_colors = getattr(self, '_current_colors_cache', None)
        if theme_colors is None and hasattr(self, '_current_settings'):
            theme_name = self._current_settings.get('theme', 'Dark')
            theme_colors = design.getColors(theme_name, owner=self)

        font = getattr(self, 'current_outline_font', None)
        if hasattr(self, 'outline_widget'):
            self.outline_widget.set_symbols(symbols, theme_colors, font, ext=ext)

        current_container = self.tab.widget(self.tab.currentIndex())
        edit = getattr(current_container, 'edit', None)
        if edit is not None:
            edit._outline_cache_key = (
                edit.document().revision(),
                ext,
            )
            edit._outline_cached_symbols = symbols

        if current_container and hasattr(current_container, 'breadcrumbs'):
            file_path = getattr(current_container, 'file_path', None)
            fallback_name = self.tab.tabText(self.tab.currentIndex())
            line_num = edit.textCursor().blockNumber() + 1 if edit else 1
            current_container.breadcrumbs.set_outline_context(
                symbols,
                file_path=file_path,
                fallback_name=fallback_name,
                ext=ext,
                theme_colors=theme_colors,
                font=font,
                line_num=line_num,
            )

    def _on_outline_symbol_selected(self, line):
        if line:
            edit = self.tab.current()
            if not edit:
                return
            block = edit.document().findBlockByNumber(line - 1)
            if block.isValid():
                cursor = edit.textCursor()
                cursor.setPosition(block.position())
                edit.setTextCursor(cursor)
                edit.centerCursor()
                edit.highlight_current_line()
                edit.setFocus()

    def _on_editor_cursor_changed(self):
        if hasattr(self, 'outline_widget') and self.outline_widget.is_follow_cursor_enabled():
            edit = self.tab.current()
            if edit:
                line_num = edit.textCursor().blockNumber() + 1
                self.outline_widget.highlight_symbol_at_line(line_num)

    def _on_tab_changed_sync_outline(self, index):
        self.updateOutline()
        edit = self.tab.current()
        if edit and not getattr(edit, '_outline_cursor_connected', False):
            edit.cursorPositionChanged.connect(self._on_editor_cursor_changed)
            edit._outline_cursor_connected = True

    def autoSave(self):
        if getattr(self, '_isolated', False) or not hasattr(self, '_presenter'):
            return
        tabs = self._get_tabs_data(save_full_text=True)
        if tabs == getattr(self, '_last_backup_tabs', None):
            return
        self._presenter.save_backup(tabs)
        self._presenter.save_session(
            prepare_tabs_for_session_save(
                self._get_tabs_data(save_full_text=False)
            )
        )
        self._last_backup_tabs = tabs

    def fillSessionsMenu(self):
        self.sessions_menu.clear()
        self.sessions_menu.addAction(self.saveSeccion_act)

        save_act = QAction("Save current session as...", self)
        save_act.setIcon(QIcon(icons['save']))
        save_act.setStatusTip("Save the current state as a named session")
        save_act.triggered.connect(self.saveNamedSession)
        self.sessions_menu.addAction(save_act)

        restore_backup_act = QAction("Restore crash backup", self)
        restore_backup_act.setIcon(QIcon(icons['restore_backup']))
        restore_backup_act.setStatusTip("Restore the last auto-saved backup session")
        restore_backup_act.triggered.connect(self.restoreBackupSession)
        if not self._presenter.backup_exists():
            restore_backup_act.setEnabled(False)
        self.sessions_menu.addAction(restore_backup_act)

        self.delete_session_menu = QMenu("Delete session", self.sessions_menu)
        self.delete_session_menu.setFont(self.sessions_menu.font())
        self.delete_session_menu.setStyleSheet(self.sessions_menu.styleSheet())
        self.delete_session_menu.setIcon(QIcon(icons["clear"]))
        self.delete_session_menu.menuAction().setStatusTip("Delete a saved session")
        self.sessions_menu.addMenu(self.delete_session_menu)

        self.sessions_menu.addSeparator()

        names = self._presenter.get_named_sessions()
        if names:
            for name in names:
                act = QAction(name, self)
                act.setStatusTip(f"Load session: {name}")
                act.setIcon(QIcon(icons['saved_session']))
                act.triggered.connect(lambda checked=False, n=name: self.loadNamedSession(n))
                self.sessions_menu.addAction(act)

                del_act = QAction(name, self)
                del_act.setStatusTip(f"Delete session: {name}")
                del_act.setIcon(QIcon(icons['saved_session']))
                del_act.triggered.connect(lambda checked=False, n=name: self.deleteNamedSession(n))
                self.delete_session_menu.addAction(del_act)
        else:
            no_sessions_act = QAction("No saved sessions", self)
            no_sessions_act.setIcon(QIcon(icons['saved_session']))
            no_sessions_act.setEnabled(False)
            self.sessions_menu.addAction(no_sessions_act)

            no_del_act = QAction("No saved sessions", self)
            no_del_act.setIcon(QIcon(icons['saved_session']))
            no_del_act.setEnabled(False)
            self.delete_session_menu.addAction(no_del_act)

    def saveNamedSession(self):
        dlg = QInputDialog(self)
        dlg.setWindowTitle("Save Named Session")
        dlg.setLabelText("Enter session name:")
        self._apply_dialog_font(dlg)
        ok = dlg.exec_() == QInputDialog.Accepted
        name = dlg.textValue()
        if ok and name.strip():
            name = name.strip()
            existing_sessions = self._presenter.get_named_sessions()
            if name in existing_sessions:
                res = self.show_question_msg(
                    "Overwrite Session",
                    "A session with the name '{0}' already exists. Do you want to overwrite it?".format(name),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if res != QMessageBox.Yes:
                    return

            tabs = self._get_tabs_data(save_full_text=True)
            self._presenter.save_named_session(name, tabs)
            self.out.showMessage(">>> Named session '{0}' saved successfully.".format(name))
            self.fillSessionsMenu()

    def loadNamedSession(self, name):
        res = self.show_question_msg(
            "Load Session",
            "Loading session '{0}' will replace all current tabs. Do you want to proceed?".format(name),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if res == QMessageBox.Yes:
            sessions = self._presenter.get_named_session_tabs(name)
            self.loadSession(sessions)
            self.out.showMessage(">>> Loaded named session '{0}'.".format(name))

    def deleteNamedSession(self, name):
        res = self.show_question_msg(
            "Delete Session",
            "Are you sure you want to delete session '{0}'?".format(name),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if res == QMessageBox.Yes:
            self._presenter.delete_named_session(name)
            self.out.showMessage(">>> Deleted named session '{0}'.".format(name))
            self.fillSessionsMenu()

    def restoreBackupSession(self):
        if self._presenter.backup_exists():
            sessions = self._presenter.get_backup_tabs()
            if sessions:
                res = self.show_question_msg(
                    "Restore Crash Backup",
                    "Restoring the crash backup will replace all current tabs. Do you want to proceed?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if res != QMessageBox.Yes:
                    return
                self.loadSession(sessions)
                self.out.showMessage("Crash backup restored successfully.")
            else:
                self.out.showMessage("Crash backup is empty or invalid.")
        else:
            self.out.showMessage("No crash backup found.")


    def handleSnippetShortcut(self):
        index = self.tab.currentIndex()
        if index < 0:
            return
        edit_widget = self.tab.widget(index).edit
        if edit_widget.textCursor().hasSelection():
            self.saveSnippet()
        else:
            self.insertSnippet()

    def _get_snippets(self):
        snippets_model = SnippetsModel(owner=self)
        self._snippets_model = snippets_model
        snippets_data = snippets_model.read_settings()
        user_snippets = snippets_data.get('snippets', {})
        defaults = snippets_model.get_defaults().get('snippets', {})

        if not user_snippets:
            # Fallback for migration
            settings = SettingsModel(owner=self)
            old_data = settings.read_settings()
            if 'snippets' in old_data and old_data['snippets']:
                old_snippets = old_data['snippets']
                filtered_old = {k: v for k, v in old_snippets.items() if k not in defaults or defaults[k] != v}
                if filtered_old:
                    user_snippets = filtered_old
                    snippets_data['snippets'] = filtered_old
                    snippets_model.write_settings(snippets_data)

        # Build final dict with user snippets first, then defaults
        all_snippets = {}
        for k in sorted(user_snippets.keys()):
            all_snippets[k] = user_snippets[k]

        for k in sorted(defaults.keys()):
            if k not in all_snippets:
                all_snippets[k] = defaults[k]

        return all_snippets

    def _save_snippets(self, snippets_dict):
        snippets_model = getattr(self, '_snippets_model', None) or SnippetsModel(owner=self)
        defaults = snippets_model.get_defaults().get('snippets', {})
        user_snippets = {}
        for k, v in snippets_dict.items():
            if k not in defaults or defaults[k] != v:
                user_snippets[k] = v
        snippets_model.write_settings({'snippets': user_snippets})

    def importSnippets(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Import Snippets', '', "JSON Files (*.json);;All Files (*.*)")
        if not path:
            return

        try:
            data = read_json(path)
            imported_snippets = data.get("snippets", {}) if isinstance(data, dict) else {}
        except Exception as e:
            msg_box = QMessageBox(self)
            msg_box.setIcon(QMessageBox.Critical)
            msg_box.setWindowTitle("Error")
            msg_box.setText(f"Could not read the file:\n{e}")
            self._apply_dialog_font(msg_box)
            msg_box.exec_()
            return

        if not imported_snippets:
            msg_box = QMessageBox(self)
            msg_box.setIcon(QMessageBox.Information)
            msg_box.setWindowTitle("Import Snippets")
            msg_box.setText("No snippets found in the selected file.")
            self._apply_dialog_font(msg_box)
            msg_box.exec_()
            return

        current_snippets = self._get_snippets()
        conflicts = [name for name in imported_snippets if name in current_snippets]

        overwrite = False
        if conflicts:
            reply = self.show_question_msg(
                "Import Snippets",
                f"{len(conflicts)} snippets already exist. Do you want to overwrite them?",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.No
            )
            if reply == QMessageBox.Cancel:
                return
            overwrite = (reply == QMessageBox.Yes)

        added = 0
        for name, code in imported_snippets.items():
            if name in conflicts and not overwrite:
                continue
            current_snippets[name] = code
            added += 1

        if added > 0:
            self._save_snippets(current_snippets)
            self.fillSnippetsMenu()
            self.out.showMessage(f">>> Successfully imported {added} snippet(s).")
        else:
            self.out.showMessage(">>> No new snippets were imported.")

    def fillSnippetsMenu(self):
        self.snippets_menu.clear()

        self.manageSnippet_act.setIcon(QIcon(icons['snippets']))
        self.snippets_menu.addAction(self.manageSnippet_act)

        import_act = QAction("Import snippets...", self)
        import_act.setStatusTip("Import snippets from another file")
        import_act.setIcon(QIcon(icons["open"]))
        import_act.triggered.connect(self.importSnippets)
        self.snippets_menu.addAction(import_act)

        self.delete_snippet_menu = QMenu("Delete snippet", self.snippets_menu)
        self.delete_snippet_menu.setFont(self.snippets_menu.font())
        self.delete_snippet_menu.setStyleSheet(self.snippets_menu.styleSheet())
        self.delete_snippet_menu.setIcon(QIcon(icons["clear"]))
        self.delete_snippet_menu.menuAction().setStatusTip("Delete a saved snippet")
        self.snippets_menu.addMenu(self.delete_snippet_menu)

        self.snippets_menu.addSeparator()

        snippets = self._get_snippets()

        if snippets:
            snippets_model = SnippetsModel(owner=self)
            defaults = snippets_model.get_defaults().get('snippets', {})
            added_defaults_separator = False
            user_snippet_names = {
                name for name, code in snippets.items()
                if name not in defaults or code != defaults[name]
            }
            has_user_snippets = bool(user_snippet_names)

            for name in snippets.keys():
                if name not in user_snippet_names and not added_defaults_separator:
                    if has_user_snippets:
                        self.snippets_menu.addSeparator()
                    added_defaults_separator = True

                act = QAction(name, self)
                act.setStatusTip(f"Insert snippet: {name}")
                act.setIcon(QIcon(icons['saved_snippet']))
                act.triggered.connect(lambda checked=False, n=name: self._insert_snippet_text(snippets[n]))
                self.snippets_menu.addAction(act)

                if name in user_snippet_names:
                    del_act = QAction(name, self)
                    del_act.setStatusTip(f"Delete snippet: {name}")
                    del_act.setIcon(QIcon(icons['saved_snippet']))
                    del_act.triggered.connect(lambda checked=False, n=name: self.deleteSnippet(n))
                    self.delete_snippet_menu.addAction(del_act)

            if not has_user_snippets:
                no_del_act = QAction("No saved snippets", self)
                no_del_act.setIcon(QIcon(icons['saved_snippet']))
                no_del_act.setEnabled(False)
                self.delete_snippet_menu.addAction(no_del_act)
        else:
            no_snippets_act = QAction("No saved snippets", self)
            no_snippets_act.setIcon(QIcon(icons['saved_snippet']))
            no_snippets_act.setEnabled(False)
            self.snippets_menu.addAction(no_snippets_act)

            no_del_act = QAction("No saved snippets", self)
            no_del_act.setIcon(QIcon(icons['saved_snippet']))
            no_del_act.setEnabled(False)
            self.delete_snippet_menu.addAction(no_del_act)
    def saveSnippet(self):
        index = self.tab.currentIndex()

        if index < 0:
            return

        edit_widget = self.tab.widget(index).edit
        cursor = edit_widget.textCursor()
        selected_text = cursor.selectedText()
        # Replace the special paragraph separator used by Qt with newlines
        selected_text = selected_text.replace('\u2029', '\n')

        if not selected_text:
            self.out.showMessage(">>> No text selected to save as snippet.")
            return

        snippets = self._get_snippets()

        qss, colors, font = self._popup_style_args(edit_widget)

        self.snippet_widget = snippetWidget.SnippetWidget(snippets, self, edit_widget, qss=qss, font=font, colors=colors, mode="save")

        def do_save(name):
            snippets[name] = selected_text
            self._save_snippets(snippets)
            self.out.showMessage(">>> Snippet '{0}' saved successfully.".format(name))
            self.fillSnippetsMenu()

        def do_delete(name):
            if hasattr(self, 'snippet_widget') and self.snippet_widget:
                self.snippet_widget.reject()
            self.deleteSnippet(name)

        self.snippet_widget.snippetNameSelected.connect(do_save)
        self.snippet_widget.snippetDeleted.connect(do_delete)
        if hasattr(self.snippet_widget, 'exec'):
            self.snippet_widget.exec()
        else:
            self.snippet_widget.exec_()

    def insertSnippet(self):
        snippets = self._get_snippets()

        if not snippets:
            self.out.showMessage(">>> No snippets saved yet.")
            return

        index = self.tab.currentIndex()
        if index < 0:
            return

        edit_widget = self.tab.widget(index).edit

        qss, colors, font = self._popup_style_args(edit_widget)

        self.snippet_widget = snippetWidget.SnippetWidget(snippets, self, edit_widget, qss=qss, font=font, colors=colors)

        def do_delete(name):
            if hasattr(self, 'snippet_widget') and self.snippet_widget:
                self.snippet_widget.reject()
            self.deleteSnippet(name)

        self.snippet_widget.snippetSelected.connect(self._insert_snippet_text)
        self.snippet_widget.snippetExecuted.connect(self._execute_snippet_text)
        self.snippet_widget.snippetDeleted.connect(do_delete)
        if hasattr(self.snippet_widget, 'exec'):
            self.snippet_widget.exec()
        else:
            self.snippet_widget.exec_()

    def _insert_snippet_text(self, text):
        index = self.tab.currentIndex()
        if index < 0:
            return
        edit_widget = self.tab.widget(index).edit
        cursor = edit_widget.textCursor()
        cursor.insertText(text + "\n")
        edit_widget.setFocus()

    def _execute_snippet_text(self, text):
        if self.print_command_act.isChecked():
            text += '\n# Execute Snippet'
        if text:
            self.execute_command_requested.emit(text, self.clear_exec_act.isChecked())

    def deleteSnippet(self, name):
        res = self.show_question_msg(
            "Delete Snippet",
            "Are you sure you want to delete snippet '{0}'?".format(name),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if res == QMessageBox.Yes:
            snippets = self._get_snippets()
            if name in snippets:
                del snippets[name]
                self._save_snippets(snippets)

                snippets_model = SnippetsModel(owner=self)
                defaults = snippets_model.get_defaults().get('snippets', {})
                if name in defaults:
                    self.out.showMessage(">>> Reverted snippet '{0}' to default.".format(name))
                else:
                    self.out.showMessage(">>> Deleted snippet '{0}'.".format(name))
                self.fillSnippetsMenu()

    def event(self, e):
        if e.type() == QEvent.StatusTip:
            if not getattr(self, '_show_status_tips', True):
                return True
        return super(scriptEditorClass, self).event(e)

def _configure_standalone_high_dpi(settings_dir=None):
    if os.environ.get('QT_ENABLE_HIGHDPI_SCALING') is not None:
        return
    enabled = False
    try:
        settings = SettingsModel(
            settings_dir=settings_dir,
            read_only=True,
        ).read_settings_from_disk()
        enabled = bool((settings or {}).get('high_dpi_scaling', False))
    except Exception:
        enabled = False
    os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '1' if enabled else '0'


def create_editor_instance(parent=None, *, settings_dir=None, compact=False, isolated=False, embedded=False):
    w = scriptEditorClass(parent, settings_dir=settings_dir, compact=compact, isolated=isolated, embedded=embedded)
    return w


def show():
    _configure_standalone_high_dpi()
    app = QApplication.instance()
    if not app:
        app = QApplication()

    w = create_editor_instance()
    w.show()

    if hasattr(app, "exec"):
        app.exec()
    else:
        app.exec_()


if __name__ == '__main__':
    show()
