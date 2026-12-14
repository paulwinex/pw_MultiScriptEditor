import sys
from functools import partial

import multi_script_editor.vendor.Qt

from multi_script_editor import vendor
from multi_script_editor.icons import icons
from multi_script_editor.vendor.Qt.QtCore import QRect, QSize, Qt
from multi_script_editor.vendor.Qt.QtGui import QIcon, QKeySequence
from multi_script_editor.vendor.Qt.QtWidgets import (
    QAction,
    QFrame,
    QLabel,
    QMenu,
    QMenuBar,
    QShortcut,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)
from multi_script_editor.widgets import (
    explorerWidget,
    outlineWidget,
    outputWidget,
    tabWidget,
)


class ScriptEditorUIBuilder:
    """Builds and wires the entire main window UI from a single source of truth."""

    @staticmethod
    def _call_current_edit(editor, method_name, *args):
        current_widget = editor.tab.currentWidget()
        if current_widget and hasattr(current_widget, 'edit'):
            getattr(current_widget.edit, method_name)()

    @staticmethod
    def _create_action(
        editor,
        attr_name,
        text,
        *,
        object_name=None,
        callback=None,
        toggled_callbacks=None,
        icon=None,
        optional_icon=False,
        shortcut=None,
        context=None,
        checkable=False,
        checked=None,
        status_tip=None,
        tool_tip=None,
        contextual_shortcuts=None,
        add_to_window=False,
    ):
        action = QAction(text, editor)
        action.setObjectName(object_name or attr_name)
        setattr(editor, attr_name, action)

        if checkable:
            action.setCheckable(True)
        if checked is not None:
            action.setChecked(checked)

        if icon is not None:
            if not optional_icon or icon in icons:
                action.setIcon(QIcon(icons[icon]))

        if shortcut is not None:
            if isinstance(shortcut, (list, tuple)):
                action.setShortcuts([QKeySequence(value) for value in shortcut])
            else:
                action.setShortcut(shortcut)

        if context is not None:
            action.setShortcutContext(context)

        if contextual_shortcuts is not None:
            action.setProperty('contextualShortcuts', list(contextual_shortcuts))
            action.setProperty('activeContextualShortcuts', list(contextual_shortcuts))

        if status_tip is not None:
            action.setStatusTip(status_tip)
            if tool_tip is None:
                primary_shortcut = action.shortcut()
                if primary_shortcut and not primary_shortcut.isEmpty():
                    action.setToolTip(f"{status_tip} ({primary_shortcut.toString()})")
                else:
                    action.setToolTip(status_tip)

        if tool_tip is not None:
            action.setToolTip(tool_tip)

        # Connect signals after initial checked state so startup does not trigger side effects.
        if callback is not None:
            action.triggered.connect(callback)
        if toggled_callbacks:
            for toggled_cb in toggled_callbacks:
                action.toggled.connect(toggled_cb)

        if add_to_window:
            editor.addAction(action)

        return action

    @staticmethod
    def _create_menu(
        editor,
        attr_name,
        title,
        *,
        object_name=None,
        parent=None,
        tear_off=False,
        window_title=None,
        icon=None,
        status_tip=None,
    ):
        menu = QMenu(title, parent if parent is not None else editor)
        if object_name:
            menu.setObjectName(object_name)
        if tear_off:
            menu.setTearOffEnabled(True)
        if window_title:
            menu.setWindowTitle(window_title)
        if icon is not None:
            menu.setIcon(QIcon(icons[icon]))
        if status_tip is not None and hasattr(menu, 'menuAction'):
            menu.menuAction().setStatusTip(status_tip)
        setattr(editor, attr_name, menu)
        return menu

    @staticmethod
    def _add_menu_items(menu, items):
        for item in items:
            if item is None:
                menu.addSeparator()
            elif isinstance(item, QMenu):
                menu.addMenu(item)
            else:
                menu.addAction(item)

    @classmethod
    def setup_ui(cls, editor):
        cls._build_window_shell(editor)
        cls._build_workspace_widgets(editor)
        cls._build_menus(editor)
        cls._build_actions(editor)
        cls._populate_menus(editor)
        cls._populate_toolbars(editor)
        cls._build_status_bar(editor)
        cls._build_shortcuts(editor)

    @staticmethod
    def _build_window_shell(editor):
        editor.setObjectName('pw_scriptEditor')
        editor.setContentsMargins(0, 0, 0, 0)
        editor.resize(1280, 720)
        editor.setWindowTitle(f'Multi Script Editor v{editor.ver}')

        editor.centralwidget = QWidget(editor)
        editor.centralwidget.setObjectName('centralwidget')
        editor.centralwidget.setContentsMargins(0, 0, 0, 0)

        editor.verticalLayout_2 = QVBoxLayout(editor.centralwidget)
        editor.verticalLayout_2.setSpacing(0)
        editor.verticalLayout_2.setContentsMargins(0, 0, 0, 0)
        editor.verticalLayout_2.setObjectName('verticalLayout_2')

        editor.frame_2 = QFrame(editor.centralwidget)
        editor.frame_2.setFrameShape(QFrame.NoFrame)
        editor.frame_2.setFrameShadow(QFrame.Raised)
        editor.frame_2.setObjectName('frame_2')
        editor.frame_2.setContentsMargins(0, 0, 0, 0)

        editor.verticalLayout = QVBoxLayout(editor.frame_2)
        editor.verticalLayout.setContentsMargins(3, 3, 3, 3)
        editor.verticalLayout.setSpacing(0)
        editor.verticalLayout.setObjectName('verticalLayout')

        editor.splitter = QSplitter(editor.frame_2)
        editor.splitter.setOrientation(Qt.Vertical)
        editor.splitter.setObjectName('splitter')
        editor.splitter.setContentsMargins(0, 0, 0, 0)

        editor.verticalLayoutWidget = QWidget(editor.splitter)
        editor.verticalLayoutWidget.setObjectName('verticalLayoutWidget')
        editor.out_ly = QVBoxLayout(editor.verticalLayoutWidget)
        editor.out_ly.setContentsMargins(0, 0, 0, 0)
        editor.out_ly.setSpacing(0)
        editor.out_ly.setObjectName('out_ly')

        editor.verticalLayoutWidget_2 = QWidget(editor.splitter)
        editor.verticalLayoutWidget_2.setObjectName('verticalLayoutWidget_2')
        editor.in_ly = QVBoxLayout(editor.verticalLayoutWidget_2)
        editor.in_ly.setContentsMargins(0, 0, 0, 0)
        editor.in_ly.setSpacing(0)
        editor.in_ly.setObjectName('in_ly')

        editor.verticalLayout.addWidget(editor.splitter)
        editor.verticalLayout_2.addWidget(editor.frame_2)
        editor.setCentralWidget(editor.centralwidget)

        editor.menubar = QMenuBar(editor)
        editor.menubar.setGeometry(QRect(0, 0, 800, 21))
        editor.menubar.setObjectName('menubar')
        editor.setMenuBar(editor.menubar)

        editor.toolBar = QToolBar(editor)
        editor.toolBar.setObjectName('toolBar')
        editor.toolBar.setWindowTitle('toolBar')
        editor.addToolBar(Qt.TopToolBarArea, editor.toolBar)

    @staticmethod
    def _build_workspace_widgets(editor):
        editor.stop_button = outputWidget.ExecutionStopButton(editor)
        editor.stop_button.hide()
        editor.output_stack = QStackedWidget(editor.verticalLayoutWidget)
        editor.output_stack.setObjectName('outputStack')
        editor.output_stack.setContentsMargins(0, 0, 0, 0)
        editor.shared_out = outputWidget.outputClass(
            settings_dir=editor.settings_dir,
            stop_button=editor.stop_button,
            isolated=getattr(editor, '_isolated', False),
        )
        editor.shared_out.set_scope(
            'Shared',
            dedicated=False,
            tooltip='Shared output window for tabs without a dedicated output',
        )
        editor.output_stack.addWidget(editor.shared_out)
        editor.output_stack.setCurrentWidget(editor.shared_out)
        editor.out_ly.addWidget(editor.output_stack)

        editor.tab = tabWidget.tabWidgetClass(editor)
        editor.tab.setContentsMargins(0, 0, 0, 0)
        editor.tab.execute_selected_requested.connect(editor.executeSelected)

        # Horizontal QSplitter for sidebar (Explorer / Outline) and editor tabs
        editor.horizontal_splitter = QSplitter(Qt.Horizontal)
        editor.horizontal_splitter.setContentsMargins(0, 0, 0, 0)

        editor.outline_panel = QWidget()
        editor.outline_panel.setObjectName('outlinePanel')
        editor.outline_ly = QVBoxLayout(editor.outline_panel)
        editor.outline_ly.setContentsMargins(0, 0, 0, 0)
        editor.outline_ly.setSpacing(0)

        editor.outline_widget = outlineWidget.OutlineWidget(editor)
        editor.outline_widget.symbolSelected.connect(editor._on_outline_symbol_selected)
        editor.outline_ly.addWidget(editor.outline_widget)

        # Container for editor toolbar and tab widget
        editor.editor_container = QWidget()
        editor.editor_container.setObjectName('editorContainer')
        editor.editor_container.setContentsMargins(0, 0, 0, 0)
        editor.editor_ly = QVBoxLayout(editor.editor_container)
        editor.editor_ly.setContentsMargins(0, 0, 0, 0)
        editor.editor_ly.setSpacing(0)

        editor.editor_toolbar = QToolBar(editor.editor_container)
        editor.editor_toolbar.setObjectName('editorToolBar')
        editor.editor_toolbar.setMovable(False)
        editor.editor_toolbar.setFloatable(False)
        editor.editor_toolbar.setIconSize(QSize(22, 22))

        editor.editor_ly.addWidget(editor.editor_toolbar)
        editor.editor_ly.addWidget(editor.tab)

        # Explorer panel
        editor.explorer_widget = explorerWidget.ExplorerWidget(editor)
        editor.explorer_widget.file_selected.connect(editor.loadScript)
        editor.explorer_widget.sync_to_current_tab_requested.connect(editor._sync_explorer_to_tab)

        # Left sidebar combining Explorer and Outline
        editor.sidebar_tab_widget = QTabWidget()
        editor.sidebar_tab_widget.setObjectName('sidebarTabWidget')
        editor.sidebar_tab_widget.setTabPosition(QTabWidget.North)
        editor.sidebar_tab_widget.setIconSize(QSize(14, 14))
        editor.sidebar_tab_widget.addTab(
            editor.explorer_widget,
            QIcon(icons.get('explorer_panel', icons.get('open', ''))),
            'Explorer',
        )
        editor.sidebar_tab_widget.addTab(
            editor.outline_panel,
            QIcon(icons.get('outline', '')),
            'Outline',
        )
        editor.sidebar_tab_widget.currentChanged.connect(editor._on_sidebar_tab_changed)

        editor.horizontal_splitter.addWidget(editor.sidebar_tab_widget)
        editor.horizontal_splitter.addWidget(editor.editor_container)
        editor.in_ly.addWidget(editor.horizontal_splitter)
        editor.horizontal_splitter.setStretchFactor(0, 0)
        editor.horizontal_splitter.setStretchFactor(1, 1)
        editor.horizontal_splitter.setSizes([0, 800])  # Start with sidebar collapsed

    @classmethod
    def _build_menus(cls, editor):
        tear_off_title = f'MSE {editor.ver}'

        top_level_menus = (
            cls._create_menu(
                editor,
                'file_menu',
                'File',
                object_name='file_menu',
                parent=editor.menubar,
                tear_off=True,
                window_title=tear_off_title,
                status_tip='File operations',
            ),
            cls._create_menu(
                editor,
                'bookmarks_menu',
                'Bookmarks',
                object_name='bookmarks_menu',
                parent=editor.menubar,
                tear_off=True,
                window_title=tear_off_title,
                status_tip='Manage line bookmarks',
            ),
            cls._create_menu(
                editor,
                'tools_menu',
                'Edit',
                object_name='tools_menu',
                parent=editor.menubar,
                tear_off=True,
                window_title=tear_off_title,
                status_tip='Edit text and code',
            ),
            cls._create_menu(
                editor,
                'options_menu',
                'Options',
                object_name='options_menu',
                parent=editor.menubar,
                tear_off=True,
                window_title=tear_off_title,
                status_tip='Editor options and preferences',
            ),
            cls._create_menu(
                editor,
                'run_menu',
                'Run',
                object_name='run_menu',
                parent=editor.menubar,
                tear_off=True,
                window_title=tear_off_title,
                status_tip='Execute script and code selections',
            ),
            cls._create_menu(
                editor,
                'sessions_menu',
                'Sessions',
                object_name='sessions_menu',
                parent=editor.menubar,
                status_tip='Manage and load saved sessions',
            ),
            cls._create_menu(
                editor,
                'snippets_menu',
                'Snippets',
                object_name='snippets_menu',
                parent=editor.menubar,
                status_tip='Manage code snippets',
            ),
            cls._create_menu(
                editor,
                'theme_menu',
                'Theme',
                object_name='theme_menu',
                parent=editor.menubar,
                tear_off=True,
                status_tip='Change color themes and syntax highlighting',
            ),
            cls._create_menu(
                editor,
                'view_menu',
                'View',
                object_name='view_menu',
                parent=editor.menubar,
                tear_off=True,
                status_tip='Change appearance and layout',
            ),
            cls._create_menu(
                editor,
                'help_menu',
                'Help',
                object_name='help_menu',
                parent=editor.menubar,
                tear_off=True,
                window_title=tear_off_title,
                status_tip='Help, shortcuts and documentation',
            ),
        )

        for menu in top_level_menus:
            editor.menubar.addAction(menu.menuAction())

        cls._create_menu(
            editor,
            'recent_files_menu',
            'Recent files    Ctrl+P',
            icon='file_recent',
            status_tip='Open recently accessed scripts',
        )
        cls._create_menu(
            editor,
            'saveOutput_menu',
            'Save output',
            icon='save',
            status_tip='Save output panel contents to a file or tab',
        )
        cls._create_menu(
            editor,
            'line_operations_menu',
            'Line Operations',
            object_name='line_operations_menu',
            parent=editor.tools_menu,
            icon='line_operations',
            status_tip='Sort, clean, join, align, indent, and transform lines',
        )
        cls._create_menu(
            editor,
            'sort_lines_menu',
            'Sort',
            object_name='sort_lines_menu',
            parent=editor.line_operations_menu,
            icon='sort_lines',
            status_tip='Sort selected lines or the entire document',
        )
        cls._create_menu(
            editor,
            'clean_lines_menu',
            'Clean',
            object_name='clean_lines_menu',
            parent=editor.line_operations_menu,
            icon='clean_lines',
            status_tip='Remove duplicate or blank lines',
        )
        cls._create_menu(
            editor,
            'transform_case_menu',
            'Transform Case',
            object_name='transform_case_menu',
            parent=editor.line_operations_menu,
            icon='transform_case',
            status_tip='Change letter case of selected text or current word',
        )
        cls._create_menu(
            editor,
            'align_lines_menu',
            'Align',
            object_name='align_lines_menu',
            parent=editor.line_operations_menu,
            icon='align_lines',
            status_tip='Align lines by a separator character',
        )

    @classmethod
    def _build_actions(cls, editor):
        action = partial(cls._create_action, editor)

        # File actions
        action('load_act', 'Open script', callback=editor.loadScript, icon='open', shortcut='Ctrl+O', status_tip='Open an existing script file')
        action('save_act', 'Save script', callback=editor.saveScript, icon='save', shortcut='Ctrl+S', status_tip='Save the current script')
        action('saveAs_act', 'Save script as', callback=editor.saveScriptAs, icon='save', shortcut='Ctrl+Shift+S', status_tip='Save the current script as a new file')
        action('saveSeccion_act', 'Save session', callback=lambda: editor.saveSession(True), icon='save', shortcut='Ctrl+Alt+S', status_tip='Save the current session tabs and layout')
        action('saveOutputAs_act', 'As...', callback=editor.saveOutputAs, icon='save_output_as', status_tip='Save the output panel text to a file')
        action('saveOutputToTab_act', 'To tab', callback=editor.saveOutputToTab, icon='save_output_to_tab', status_tip='Copy the output panel text to a new tab')
        action('closeAllTabs_act', 'Close all tabs', callback=editor.closeAllTabsWithConfirm, icon='close_all_tabs', shortcut='Ctrl+Shift+Alt+W', status_tip='Close all open script tabs')
        action('diffTool_act', 'Compare with...', callback=editor.openDiffDialog, icon='git_diff', shortcut='Ctrl+Alt+Shift+C', status_tip='Compare with...')
        action('quit_act', 'Quit', callback=editor.close, icon='quit', shortcut='Ctrl+Q', status_tip='Quit the application')

        # Bookmarks actions
        action(
            'toggleBookmark_act',
            'Toggle Bookmark',
            callback=partial(cls._call_current_edit, editor, 'toggle_bookmark'),
            icon='bookmark_toggle',
            optional_icon=True,
            shortcut='Ctrl+F2',
            status_tip='Toggle bookmark on the current line',
            add_to_window=True,
        )
        action(
            'nextBookmark_act',
            'Next Bookmark',
            callback=partial(cls._call_current_edit, editor, 'next_bookmark'),
            icon='bookmark_next',
            optional_icon=True,
            shortcut='F2',
            status_tip='Navigate to the next bookmark',
            add_to_window=True,
        )
        action(
            'prevBookmark_act',
            'Previous Bookmark',
            callback=partial(cls._call_current_edit, editor, 'prev_bookmark'),
            icon='bookmark_prev',
            optional_icon=True,
            shortcut='Shift+F2',
            status_tip='Navigate to the previous bookmark',
            add_to_window=True,
        )
        action(
            'clearBookmarks_act',
            'Clear Bookmarks',
            callback=partial(cls._call_current_edit, editor, 'clear_bookmarks'),
            icon='clear',
            optional_icon=True,
            shortcut='Ctrl+Shift+F2',
            status_tip='Clear all bookmarks in the current document',
            add_to_window=True,
        )
        action(
            'bookmarksFinder_act',
            'Go to bookmark...',
            callback=partial(cls._call_current_edit, editor, 'show_bookmarks_popup'),
            icon='goto_line',
            optional_icon=True,
            shortcut='Ctrl+B',
            status_tip='Search and navigate bookmarked lines',
            add_to_window=True,
        )

        # Edit actions
        action('undo_act', 'Undo', callback=editor.tab.undo, icon='undo', shortcut='Ctrl+Z', context=Qt.WidgetShortcut, status_tip='Undo the last action')
        action('redo_act', 'Redo', callback=editor.tab.redo, icon='redo', shortcut='Ctrl+Y', context=Qt.WidgetShortcut, status_tip='Redo the last action')
        action('clipboardManager_act', 'Clipboard manager', callback=editor.tab.showClipboardManager, icon='paste', shortcut='Ctrl+Shift+V', context=Qt.WindowShortcut, status_tip='Show the clipboard history manager')
        action('copy_act', 'Copy', callback=editor.tab.copy, icon='copy', shortcut='Ctrl+C', context=Qt.WidgetShortcut, status_tip='Copy the selected text to clipboard')
        action('cut_act', 'Cut', callback=editor.tab.cut, icon='cut', shortcut='Ctrl+X', context=Qt.WidgetShortcut, status_tip='Cut the selected text to clipboard')
        action('paste_act', 'Paste', callback=editor.tab.paste, icon='paste', shortcut='Ctrl+V', context=Qt.WidgetShortcut, status_tip='Paste text from the clipboard')
        action('add_quotes_act', 'Add quotes', callback=editor.tab.addQuotes, icon='add_quotes', shortcut='Alt+Q', context=Qt.WindowShortcut, status_tip='Add quotes around selected text or select text inside quotes')
        action('comment_cat', 'Comment', callback=editor.tab.comment, icon='comment', shortcut='Alt+C', context=Qt.WindowShortcut, status_tip='Toggle comment on the current line or selection')
        action('f_string_act', 'f-string', callback=editor.tab.fString, icon='f_string', shortcut='Alt+F', context=Qt.WindowShortcut, status_tip='Create an f-string from the current selection or clipboard')
        action('deleteLine_act', 'Delete line(s)', callback=editor.deleteLine, icon='delete_line', shortcut='Ctrl+D', context=Qt.WindowShortcut, status_tip='Delete the current line')
        action('duplicateLine_act', 'Duplicate line(s)', callback=editor.duplicateLine, icon='duplicate_line', shortcut='Ctrl+Shift+D', context=Qt.WindowShortcut, status_tip='Duplicate the current line or selection')
        action('moveLineUp_act', 'Move line(s) up', callback=editor.tab.move_line_up, icon='move_line_up', shortcut='Alt+Up', context=Qt.WindowShortcut, status_tip='Move the current line or selection up')
        action('moveLineDown_act', 'Move line(s) down', callback=editor.tab.move_line_down, icon='move_line_down', shortcut='Alt+Down', context=Qt.WindowShortcut, status_tip='Move the current line or selection down')
        action('selectLine_act', 'Select line(s)', callback=editor.tab.selectLine, icon='select_line', shortcut='Ctrl+L', context=Qt.WindowShortcut, status_tip='Select the current line or every line containing a cursor')
        action('sortLinesAsc_act', 'Sort lines (A-Z)', callback=editor.sortLinesAsc, icon='sort_lines_asc', status_tip='Sort selected lines alphabetically in ascending order (case-insensitive)')
        action('sortLinesDesc_act', 'Sort lines (Z-A)', callback=editor.sortLinesDesc, icon='sort_lines_desc', status_tip='Sort selected lines alphabetically in descending order (case-insensitive)')
        action('sortLinesCaseAsc_act', 'Sort lines (Case-sensitive A-Z)', callback=editor.sortLinesCaseAsc, icon='sort_lines_case_asc', status_tip='Sort selected lines alphabetically in ascending order (case-sensitive)')
        action('sortLinesCaseDesc_act', 'Sort lines (Case-sensitive Z-A)', callback=editor.sortLinesCaseDesc, icon='sort_lines_case_desc', status_tip='Sort selected lines alphabetically in descending order (case-sensitive)')
        action('sortLinesNaturalAsc_act', 'Sort lines (Natural ascending)', callback=editor.sortLinesNaturalAsc, icon='sort_lines_natural_asc', status_tip='Sort selected lines in natural ascending order (e.g. item2 before item10)')
        action('sortLinesNaturalDesc_act', 'Sort lines (Natural descending)', callback=editor.sortLinesNaturalDesc, icon='sort_lines_natural_desc', status_tip='Sort selected lines in natural descending order')
        action('sortLinesLengthAsc_act', 'Sort lines by length (Shortest first)', callback=editor.sortLinesLengthAsc, icon='sort_lines_length_asc', status_tip='Sort selected lines from shortest to longest')
        action('sortLinesLengthDesc_act', 'Sort lines by length (Longest first)', callback=editor.sortLinesLengthDesc, icon='sort_lines_length_desc', status_tip='Sort selected lines from longest to shortest')
        action('reverseLines_act', 'Reverse lines', callback=editor.reverseLines, icon='reverse_lines', status_tip='Reverse the order of selected lines')
        action('removeDuplicateLines_act', 'Remove duplicate lines', callback=editor.removeDuplicateLines, icon='remove_duplicate_lines', status_tip='Remove duplicate lines while preserving first occurrences')
        action('removeEmptyLines_act', 'Remove empty lines', callback=editor.removeEmptyLines, icon='remove_empty_lines', status_tip='Remove empty or whitespace-only lines')
        action('collapseBlankLines_act', 'Collapse blank lines', callback=editor.collapseBlankLines, icon='collapse_blank_lines', status_tip='Collapse consecutive blank lines into a single empty line')
        action('uppercase_act', 'UPPERCASE', callback=partial(editor.tab.transformCase, 'upper'), icon='case_upper', status_tip='Convert selected text or current word to uppercase')
        action('lowercase_act', 'lowercase', callback=partial(editor.tab.transformCase, 'lower'), icon='case_lower', status_tip='Convert selected text or current word to lowercase')
        action('titleCase_act', 'Title Case', callback=partial(editor.tab.transformCase, 'title'), icon='case_title', status_tip='Convert selected text or current word to title case')
        action('toggleSnakeCamel_act', 'Toggle snake_case / camelCase', callback=partial(editor.tab.transformCase, 'toggle_snake_camel'), icon='case_snake_camel', status_tip='Toggle identifiers between snake_case and camelCase')
        action('alignEquals_act', 'Align on =', callback=editor.alignLinesEquals, icon='align_equals', status_tip='Align selected lines on the first = assignment operator')
        action('alignColon_act', 'Align on :', callback=editor.alignLinesColon, icon='align_colon', status_tip='Align selected lines on the first : separator')
        action('alignHash_act', 'Align on #', callback=editor.alignLinesHash, icon='align_hash', status_tip='Align trailing # comments across selected lines')
        action('joinLines_act', 'Join lines', callback=editor.tab.joinLines, icon='join_lines', status_tip='Join selected lines or the current line with the next line')
        action(
            'insertLineAbove_act',
            'Insert line above',
            callback=editor.tab.insertLineAbove,
            icon='insert_line_above',
            shortcut='Alt+Shift+Up',
            context=Qt.WindowShortcut,
            status_tip='Insert a blank line above the current line',
        )
        action(
            'insertLineBelow_act',
            'Insert line below',
            callback=editor.tab.insertLineBelow,
            icon='insert_line_below',
            shortcut='Alt+Shift+Down',
            context=Qt.WindowShortcut,
            status_tip='Insert a blank line below the current line',
        )
        action('indentLines_act', 'Indent lines', callback=editor.tab.indentLines, icon='indent_lines', status_tip='Indent the current line or selected lines')
        action('unindentLines_act', 'Unindent lines', callback=editor.tab.unindentLines, icon='unindent_lines', status_tip='Unindent the current line or selected lines')
        action('addCursorsToLineEnds_act', 'Add cursors to line ends', callback=editor.tab.addCursorsToLineEnds, icon='add_cursors_to_line_ends', shortcut='Ctrl+Shift+I', context=Qt.WindowShortcut, status_tip='Add cursors to the end of each selected line')
        action('addCursorAbove_act', 'Add cursor above', callback=editor.tab.addCursorAbove, icon='add_cursor_above', shortcut='Ctrl+Shift+Up', context=Qt.WindowShortcut, status_tip='Add a cursor above the current line')
        action('addCursorBelow_act', 'Add cursor below', callback=editor.tab.addCursorBelow, icon='add_cursor_below', shortcut='Ctrl+Shift+Down', context=Qt.WindowShortcut, status_tip='Add a cursor below the current line')
        action('nextSelection_act', 'Next highlight/selection', callback=editor.tab.nextSelection, icon='down', shortcut='Ctrl+J', context=Qt.WindowShortcut, status_tip='Move to the next selection')
        action('previousSelection_act', 'Previous highlight/selection', callback=editor.tab.previousSelection, icon='up', shortcut='Ctrl+Shift+J', context=Qt.WindowShortcut, status_tip='Move to the previous selection')
        action('selectNextOccurrence_act', 'Select next occurrence', callback=editor.tab.selectNextOccurrence, icon='select_next_occurrence', shortcut='Ctrl+Alt+D', context=Qt.WindowShortcut, status_tip='Select the next occurrence of the current word')
        action('selectAllOccurrences_act', 'Select all occurrences', callback=editor.tab.selectAllOccurrences, icon='select_all_occurrences', shortcut='Ctrl+Shift+Alt+D', context=Qt.WindowShortcut, status_tip='Select all occurrences of the current word')
        action('commandPalette_act', 'Command palette...', callback=editor.openCommandPalette, icon='shortcut', optional_icon=True, shortcut='Ctrl+Shift+P', context=Qt.WindowShortcut, status_tip='Open Command Palette for quick search of editor actions (Ctrl+Shift+P)')
        action('find_act', 'Find', callback=editor.findWidget, icon='replace', shortcut='Ctrl+F', context=Qt.WindowShortcut, status_tip='Find text in the editor or output')
        action('replace_act', 'Replace', callback=lambda: editor.findWidget(True), icon='replace', shortcut='Ctrl+H', context=Qt.WindowShortcut, status_tip='Find and replace text in the editor')
        action('gitAction_act', 'Git action', callback=editor.openGitPopup, icon='git', optional_icon=True, shortcut='Ctrl+Shift+G', context=Qt.WindowShortcut, status_tip='Perform Git actions or show Git context menu')
        action('gotoLine_act', 'Go to line', callback=editor.gotoLine, icon='goto_line', shortcut='Ctrl+G', context=Qt.WindowShortcut, status_tip='Go to a specific line in the editor')
        action('goToSymbol_act', 'Go to symbol', callback=editor.goToSymbol, icon='goto_symbol', shortcut='Ctrl+R', context=Qt.WindowShortcut, status_tip='Go to a symbol in the editor')
        action('spacesToTabs_act', 'Spaces to tabs', callback=editor.spacesToTabs, icon='spaces_to_tabs', status_tip='Convert spaces to tabs in the current script')
        action('tabToSpaces_act', 'Tabs to spaces', callback=editor.tabsToSpaces, icon='tabs_to_spaces', status_tip='Convert tabs to spaces in the current script')
        action('trimWhitespace_act', 'Trim trailing whitespace', callback=editor.trimTrailingWhitespace, icon='trim_whitespace', shortcut='Alt+Shift+W', status_tip='Trim trailing whitespace in the current script')
        action('showAutocomplete_act', 'Show autocompletion', callback=editor.show_autocompletion, icon='show_autocomplete', shortcut='Ctrl+Space', status_tip='Show code autocompletion')

        # Options actions
        action('autocomplete_act', 'Autocomplete', shortcut='Alt+A', context=Qt.WindowShortcut, checkable=True, status_tip='Toggle code autocomplete functionality')
        action('fuzzy_autocomplete_act', 'Fuzzy autocomplete', checkable=True, status_tip='Toggle fuzzy code autocomplete functionality')
        action('show_docstrings_act', 'Show docstrings', checkable=True, status_tip='Show docstrings in the autocomplete popup')
        action('syntaxCheck_act', 'Syntax check', callback=editor.toggleSyntaxCheck, checkable=True, status_tip='Toggle live Python syntax checking')
        action('autoCloseDelimiters_act', 'Auto close delimiters', callback=editor.toggleAutoCloseDelimiters, checkable=True, status_tip='Automatically close brackets, braces, and quotes')
        action('highlightAllOccurrences_act', 'Highlight all occurrences', callback=editor.toggleHighlightAllOccurrences, checkable=True, status_tip='Highlight all occurrences of the selected text')
        action('occurrencesCaseSensitive_act', 'Occurrences are case sensitive', callback=editor.toggleOccurrencesCaseSensitive, checkable=True, status_tip='If enabled, case sensitive will be used when selecting occurrences')
        action('preferSingleQuotes_act', 'Prefer single quotes', callback=editor.togglePreferSingleQuotes, checkable=True, status_tip='If enabled, single quotes will be used when adding quotes and f-strings')
        action('quickTabSwitching_act', 'Quick tab switching', callback=editor.toggleQuickTabSwitching, checkable=True, status_tip='Enable switching tabs using Ctrl+1, Ctrl+2, etc., and display tab numbers when holding Ctrl')
        action('showStatusTips_act', 'Show status tips', callback=editor.toggleStatusTips, checkable=True, checked=True, status_tip='Toggle visibility of status bar tips')
        action('whitespace_act', 'Render whitespace', callback=editor.render_whitespace, shortcut='Ctrl+Shift+W', context=Qt.WindowShortcut, checkable=True, status_tip='Show or hide whitespace characters in the editor')
        action('trimAutoWhitespace_act', 'Trim auto whitespace', checkable=True, status_tip='Automatically trim trailing whitespace on save')
        action('versionControl_act', 'Version control (GIT)', callback=editor.toggleVersionControl, shortcut='Ctrl+Alt+G', context=Qt.WindowShortcut, checkable=True, checked=False, status_tip='Toggle Git version control features')
        action('wordWrap_act', 'Word wrap', callback=editor.tab.wordWrap, shortcut='Alt+W', context=Qt.WindowShortcut, checkable=True, status_tip='Toggle word wrap in the editor')
        action('out_wordWrap_act', 'Word wrap (output)', callback=editor.toggleOutputWordWrap, shortcut='Ctrl+Alt+W', context=Qt.WindowShortcut, checkable=True, status_tip='Toggle word wrap in the output panel')
        action('set_font_act', 'Choose font...', callback=editor.choose_font, icon='font', status_tip='Choose the font for the editor')
        action('settingsFile_act', 'Open settings folder', callback=editor.openSettingsFile, icon='settings', status_tip='Open the folder containing the settings file')
        action('startupScript_act', 'Startup script...', callback=editor.configureStartupScript, icon='settings', status_tip='Configure the script that runs when Multi Script Editor opens')
        action('shortcuts_act', 'Shortcut manager', callback=editor.shortcuts, icon='shortcut', shortcut='Ctrl+Shift+M', context=Qt.WindowShortcut, status_tip='Open the Shortcut Manager to configure keyboard shortcuts')

        # Run actions
        action('clearHistory_act', 'Clear output', callback=editor.clearHistory, icon='clear', shortcut='Ctrl+Shift+C', status_tip='Clear the output panel history')
        action('clear_exec_act', 'Clear output before execution', callback=editor.show_clear_exec, shortcut='Ctrl+Alt+C', context=Qt.WindowShortcut, checkable=True, status_tip='Clear the output panel before executing code')
        action('dir_act', 'dir()', callback=partial(editor.function_cmd, 'dir'), icon='sel', shortcut='Alt+D', context=Qt.WindowShortcut, status_tip='Execute dir() on the selected text')
        action('help_act', 'help()', callback=partial(editor.function_cmd, 'help'), icon='sel', shortcut='Alt+H', context=Qt.WindowShortcut, status_tip='Execute help() on the selected text')
        action('print_act', 'print()', callback=partial(editor.function_cmd, 'print'), icon='sel', shortcut='Alt+e', context=Qt.WindowShortcut, status_tip='Execute print() on the selected text')
        action('type_act', 'type()', callback=partial(editor.function_cmd, 'type'), icon='sel', shortcut='Alt+T', context=Qt.WindowShortcut, status_tip='Execute type() on the selected text')
        action('echo_code_act', 'Echo executed code', checkable=True, checked=True, toggled_callbacks=[editor.update_echo_command_action], status_tip='Show executed source code in the output panel')
        action('print_command_act', 'Echo executed command', checkable=True, status_tip='Echo executed commands in the output panel')
        action(
            'execAll_act',
            'Execute all',
            callback=editor.executeAll,
            icon='all',
            shortcut='Alt+Return',
            context=Qt.WidgetWithChildrenShortcut,
            contextual_shortcuts=['Enter'],
            status_tip='Execute all code in the current tab',
        )
        action(
            'execLine_act',
            'Execute line',
            callback=editor.executeLine,
            icon='line',
            shortcut=('Ctrl+Shift+Return', 'Ctrl+Shift+Enter'),
            context=Qt.WidgetWithChildrenShortcut,
            status_tip='Execute the current line',
        )
        action(
            'execSel_act',
            'Execute selected',
            callback=editor.executeSelected,
            icon='sel',
            shortcut=('Ctrl+Return', 'Ctrl+Enter'),
            context=Qt.WidgetWithChildrenShortcut,
            status_tip='Execute the selected code or current line',
        )

        # Theme actions
        action('editTheme_act', 'Edit ...', callback=editor.openThemeEditor, icon='theme', shortcut='Ctrl+Shift+T', status_tip='Edit the current color theme')

        # View actions
        action('always_ontop_act', 'Always on top', object_name='ontop_act', callback=editor.always_ontop, context=Qt.WidgetShortcut, checkable=True, status_tip='Keep the application window always on top')
        action(
            'highDpiScaling_act',
            'High DPI scaling',
            checkable=True,
            checked=False,
            toggled_callbacks=(editor.toggleHighDpiScaling,),
            status_tip='Enable High DPI scaling in standalone mode (takes effect on next restart)',
        )
        action('showExplorer_act', 'Explorer', callback=editor.toggleExplorer, shortcut='Ctrl+Alt+E', context=Qt.WindowShortcut, checkable=True, status_tip='Show or hide the file explorer panel')
        action('showOutline_act', 'Outline', callback=editor.toggleOutline, shortcut='Ctrl+Alt+O', context=Qt.WindowShortcut, checkable=True, status_tip='Show or hide the code outline panel')
        action('showBreadcrumbs_act', 'Breadcrumbs', callback=editor.toggleBreadcrumbs, shortcut='Ctrl+Alt+B', context=Qt.WindowShortcut, checkable=True, status_tip='Show or hide the breadcrumbs bar at the top of the editor')
        action('toggleMenus_act', 'Menus', callback=editor.toggleMenuBar, shortcut='Ctrl+Alt+M', context=Qt.WindowShortcut, checkable=True, status_tip='Toggle the main menu bar visibility', add_to_window=True)
        action(
            'toggleEditorToolbar_act',
            'Toolbar',
            shortcut='Ctrl+Alt+T',
            context=Qt.WindowShortcut,
            checkable=True,
            checked=True,
            toggled_callbacks=(editor.editor_toolbar.setVisible, editor.saveSettings),
            status_tip='Toggle visibility of the editor toolbar',
            add_to_window=True,
        )
        action(
            'showExecutionNavigation_act',
            'Execution navigation',
            checkable=True,
            checked=True,
            toggled_callbacks=(editor.setExecutionNavigationVisible, editor.saveSettings),
            status_tip='Show or hide navigation between output executions',
        )
        action('showOutput_act', 'Output', callback=editor.toggleOutput, shortcut='Ctrl+Alt+K', context=Qt.WindowShortcut, checkable=True, status_tip='Show or hide the output panel', add_to_window=True)
        action('outputBottom_act', 'Output at the bottom', callback=editor.toggleOutputBottom, shortcut='Ctrl+Alt+U', context=Qt.WindowShortcut, checkable=True, status_tip='Move the output panel to the bottom of the window', add_to_window=True)
        action(
            'perTabOutput_act',
            'Per-tab output',
            callback=editor.togglePerTabOutput,
            checkable=True,
            checked=False,
            status_tip='Automatically give each tab its own dedicated output window',
        )
        action(
            'recordExecutionTime_act',
            'Show execution timestamps',
            checkable=True,
            checked=True,
            toggled_callbacks=(editor.saveSettings,),
            status_tip='Show execution start and end times and elapsed duration',
        )
        action('fold_act', 'Fold', callback=editor.fold_current, icon='fold', shortcut='Alt+-', context=Qt.WindowShortcut, status_tip='Fold the current code block')
        action('unfold_act', 'Unfold', callback=editor.unfold_current, icon='unfold', shortcut='Alt++', context=Qt.WindowShortcut, status_tip='Unfold the current code block')
        action('fold_all_act', 'Fold all', callback=editor.fold_all, icon='fold_all', shortcut='Ctrl+Alt+-', context=Qt.WindowShortcut, status_tip='Fold all code blocks')
        action('unfold_all_act', 'Unfold all', callback=editor.unfold_all, icon='unfold_all', shortcut='Ctrl+Alt++', context=Qt.WindowShortcut, status_tip='Unfold all code blocks')
        action('zoom_in_act', 'Zoom in', callback=partial(editor.change_global_font_size, True), icon='zoom_in', shortcut=('Ctrl++', 'Ctrl+='), context=Qt.WindowShortcut, status_tip='Zoom in the editor font size')
        action('zoom_out_act', 'Zoom out', callback=partial(editor.change_global_font_size, False), icon='zoom_out', shortcut='Ctrl+-', context=Qt.WindowShortcut, status_tip='Zoom out the editor font size')
        action('reset_zoom_act', 'Reset zoom', callback=editor.restore_global_font_size, icon='zoom_reset', shortcut='Ctrl+0', context=Qt.WindowShortcut, status_tip='Reset the editor font size to theme default')
        action(
            'compactMode_act',
            'Compact mode',
            callback=editor.toggleCompactMode,
            shortcut='F11',
            context=Qt.WindowShortcut,
            checkable=True,
            checked=editor.compact,
            status_tip='Toggle compact mode (F11 to restore the full layout)',
            add_to_window=True,
        )

        # Help actions
        qt_major = '6' if vendor.Qt.IsPySide6 else '5'
        action('quick_help_act', 'Quick help', callback=editor.get_word_help, icon='help', shortcut='F1', context=Qt.WindowShortcut, status_tip='Show quick help for the current word')
        action('blenderManual_act', 'Blender Python API', callback=lambda: editor.openLink('blender_python_api'), icon='blender', status_tip='Open the Blender manual')
        action('openManual_act', 'GitHub', callback=lambda: editor.openLink('manual'), icon='github', status_tip='Open the GitHub repository and manual')
        action('houdini_envs_act', 'Houdini env variables', callback=lambda: editor.openLink('houdini_envs'), icon='houdini', status_tip='Open Houdini environment variables documentation')
        action('houdini_hou_act', 'Houdini hou package', callback=lambda: editor.openLink('houdini_hou'), icon='houdini', status_tip='Open Houdini hou package documentation')
        action('maya_cmds_act', 'Maya commands', callback=lambda: editor.openLink('maya_cmds'), icon='maya', status_tip='Open Maya commands documentation')
        action('nuke_dev_guide_act', 'Nuke dev guide', callback=lambda: editor.openLink('nuke_dev_guide'), icon='nuke', status_tip='Open Nuke Developer Guide')
        action(
            'python_act',
            'Python documentation',
            callback=lambda: editor.openLink(f'python{sys.version_info.major}', f'.{sys.version_info.minor}'),
            icon='python',
            status_tip='Open the official Python documentation',
        )
        action('qt_docs_act', 'Qt for Python', callback=lambda: editor.openLink(f'qt{qt_major}_docs'), icon='qt', status_tip='Open Qt for Python documentation')
        action('qt_modules_act', 'Qt modules', callback=lambda: editor.openLink(f'qt{qt_major}_modules'), icon='qt', status_tip='Open Qt Modules documentation')
        action('documentation_act', 'Documentation', callback=editor.openDocumentation, icon='docs', status_tip='Open Multi Script Editor documentation')
        action('printHelp_act', 'Help', callback=editor.mse_help, icon='print_help', status_tip='Print Multi Script Editor help in the output')
        action('donate_act', 'Support', callback=lambda: editor.openLink('donate'), icon='donate', status_tip='Support the development of Multi Script Editor')
        action('about_act', 'About', callback=editor.about, icon='about', status_tip='Show information about the application')

        # Utility & snippet actions
        action(
            'menu_toggle_act',
            'Show menus',
            callback=lambda: editor.toggleMenuBar(True),
            icon='menu',
            optional_icon=True,
            status_tip='Show the main menu bar',
            tool_tip='Show Menus',
        )
        action(
            'manageSnippet_act',
            'Insert/run/save snippet',
            callback=editor.handleSnippetShortcut,
            shortcut='Alt+S',
            context=Qt.WindowShortcut,
            status_tip='Insert(Return)/Run(Enter) a snippet, or save selection as a new snippet',
            add_to_window=True,
        )

    @classmethod
    def _populate_menus(cls, editor):
        cls._add_menu_items(
            editor.saveOutput_menu,
            (
                editor.saveOutputAs_act,
                editor.saveOutputToTab_act,
            ),
        )

        cls._add_menu_items(
            editor.file_menu,
            (
                editor.load_act,
                editor.save_act,
                editor.saveAs_act,
                None,
                editor.recent_files_menu,
                None,
                editor.saveOutput_menu,
                None,
                editor.closeAllTabs_act,
                None,
                editor.diffTool_act,
                None,
                editor.quit_act,
            ),
        )
        editor.updateRecentFilesMenu()

        cls._add_menu_items(
            editor.bookmarks_menu,
            (
                editor.toggleBookmark_act,
                editor.nextBookmark_act,
                editor.prevBookmark_act,
                editor.clearBookmarks_act,
                None,
                editor.bookmarksFinder_act,
            ),
        )

        cls._add_menu_items(
            editor.sort_lines_menu,
            (
                editor.sortLinesAsc_act,
                editor.sortLinesDesc_act,
                None,
                editor.sortLinesCaseAsc_act,
                editor.sortLinesCaseDesc_act,
                None,
                editor.sortLinesNaturalAsc_act,
                editor.sortLinesNaturalDesc_act,
                None,
                editor.sortLinesLengthAsc_act,
                editor.sortLinesLengthDesc_act,
                None,
                editor.reverseLines_act,
            ),
        )

        cls._add_menu_items(
            editor.clean_lines_menu,
            (
                editor.removeDuplicateLines_act,
                editor.removeEmptyLines_act,
                editor.collapseBlankLines_act,
            ),
        )

        cls._add_menu_items(
            editor.transform_case_menu,
            (
                editor.uppercase_act,
                editor.lowercase_act,
                editor.titleCase_act,
                None,
                editor.toggleSnakeCamel_act,
            ),
        )

        cls._add_menu_items(
            editor.align_lines_menu,
            (
                editor.alignEquals_act,
                editor.alignColon_act,
                editor.alignHash_act,
            ),
        )

        cls._add_menu_items(
            editor.line_operations_menu,
            (
                editor.deleteLine_act,
                editor.duplicateLine_act,
                editor.moveLineUp_act,
                editor.moveLineDown_act,
                editor.selectLine_act,
                None,
                editor.insertLineAbove_act,
                editor.insertLineBelow_act,
                editor.joinLines_act,
                None,
                editor.indentLines_act,
                editor.unindentLines_act,
                None,
                editor.align_lines_menu,
                editor.clean_lines_menu,
                editor.sort_lines_menu,
                editor.transform_case_menu,
            ),
        )

        cls._add_menu_items(
            editor.tools_menu,
            (
                editor.undo_act,
                editor.redo_act,
                None,
                editor.clipboardManager_act,
                editor.copy_act,
                editor.cut_act,
                editor.paste_act,
                None,
                editor.add_quotes_act,
                editor.comment_cat,
                editor.f_string_act,
                None,
                editor.addCursorsToLineEnds_act,
                editor.addCursorAbove_act,
                editor.addCursorBelow_act,
                None,
                editor.line_operations_menu,
                None,
                editor.nextSelection_act,
                editor.previousSelection_act,
                editor.selectNextOccurrence_act,
                editor.selectAllOccurrences_act,
                None,
                editor.find_act,
                editor.replace_act,
                None,
                editor.gitAction_act,
                None,
                editor.gotoLine_act,
                editor.goToSymbol_act,
                None,
                editor.spacesToTabs_act,
                editor.tabToSpaces_act,
                None,
                editor.trimWhitespace_act,
                None,
                editor.showAutocomplete_act,
            ),
        )

        cls._add_menu_items(
            editor.options_menu,
            (
                None,
                editor.autocomplete_act,
                editor.fuzzy_autocomplete_act,
                editor.show_docstrings_act,
                editor.syntaxCheck_act,
                None,
                editor.autoCloseDelimiters_act,
                None,
                editor.highlightAllOccurrences_act,
                editor.occurrencesCaseSensitive_act,
                None,
                editor.preferSingleQuotes_act,
                None,
                editor.quickTabSwitching_act,
                None,
                editor.showStatusTips_act,
                None,
                editor.whitespace_act,
                editor.trimAutoWhitespace_act,
                None,
                editor.versionControl_act,
                None,
                editor.wordWrap_act,
                editor.out_wordWrap_act,
                None,
                editor.set_font_act,
                None,
                editor.settingsFile_act,
                None,
                editor.startupScript_act,
                None,
                editor.shortcuts_act,
            ),
        )

        cls._add_menu_items(
            editor.run_menu,
            (
                None,
                editor.clearHistory_act,
                editor.clear_exec_act,
                None,
                editor.dir_act,
                editor.help_act,
                editor.print_act,
                editor.type_act,
                None,
                editor.echo_code_act,
                editor.print_command_act,
                editor.execAll_act,
                editor.execLine_act,
                editor.execSel_act,
            ),
        )

        # Register static session/snippet actions before captureDefaultShortcuts() runs
        cls._add_menu_items(
            editor.sessions_menu,
            (
                editor.saveSeccion_act,
            ),
        )

        cls._add_menu_items(
            editor.snippets_menu,
            (
                editor.manageSnippet_act,
            ),
        )

        cls._add_menu_items(
            editor.theme_menu,
            (
                editor.editTheme_act,
                None,
            ),
        )
        editor.fillThemeMenu()

        cls._add_menu_items(
            editor.view_menu,
            (
                editor.commandPalette_act,
                None,
                editor.always_ontop_act,
                editor.highDpiScaling_act,
                None,
                editor.showExplorer_act,
                editor.showOutline_act,
                None,
                editor.showBreadcrumbs_act,
                editor.toggleMenus_act,
                editor.toggleEditorToolbar_act,
                None,
                editor.showExecutionNavigation_act,
                editor.showOutput_act,
                editor.outputBottom_act,
                editor.perTabOutput_act,
                editor.recordExecutionTime_act,
                None,
                editor.fold_act,
                editor.unfold_act,
                editor.fold_all_act,
                editor.unfold_all_act,
                None,
                editor.zoom_in_act,
                editor.zoom_out_act,
                editor.reset_zoom_act,
                None,
                editor.compactMode_act,
            ),
        )

        cls._add_menu_items(
            editor.help_menu,
            (
                None,
                editor.quick_help_act,
                None,
                editor.blenderManual_act,
                None,
                editor.openManual_act,
                None,
                editor.houdini_envs_act,
                editor.houdini_hou_act,
                None,
                editor.maya_cmds_act,
                None,
                editor.nuke_dev_guide_act,
                None,
                editor.python_act,
                None,
                editor.qt_docs_act,
                editor.qt_modules_act,
                None,
                editor.documentation_act,
                editor.printHelp_act,
                None,
                editor.donate_act,
                None,
                editor.about_act,
            ),
        )

    @staticmethod
    def _populate_toolbars(editor):
        editor.stop_button.setIconSize(editor.toolBar.iconSize())
        editor.stopExecution_act = editor.toolBar.addWidget(editor.stop_button)
        editor.stopExecution_act.setStatusTip(
            'Stop the current execution; paused executions will continue'
        )
        editor.stopExecution_act.setVisible(True)
        editor.stop_button.set_toolbar_action(editor.stopExecution_act)
        editor.stop_button.set_active_count(0)
        editor.stop_button.show()

        editor.toolBar.addAction(editor.execAll_act)
        editor.toolBar.addAction(editor.execLine_act)
        editor.toolBar.addAction(editor.execSel_act)
        editor.toolBar.addAction(editor.clearHistory_act)

        tb = editor.editor_toolbar
        tb.clear()

        # File actions
        tb.addAction(editor.load_act)
        tb.addAction(editor.diffTool_act)
        tb.addAction(editor.saveOutputAs_act)
        tb.addAction(editor.saveOutputToTab_act)
        tb.addAction(editor.closeAllTabs_act)

        tb.addSeparator()

        # Bookmarks actions
        tb.addAction(editor.toggleBookmark_act)
        tb.addAction(editor.prevBookmark_act)
        tb.addAction(editor.nextBookmark_act)
        tb.addAction(editor.bookmarksFinder_act)
        tb.addAction(editor.clearBookmarks_act)

        tb.addSeparator()

        # Edit actions
        tb.addAction(editor.clipboardManager_act)
        tb.addAction(editor.find_act)
        tb.addAction(editor.gotoLine_act)
        tb.addAction(editor.goToSymbol_act)
        tb.addAction(editor.comment_cat)
        tb.addAction(editor.add_quotes_act)
        tb.addAction(editor.f_string_act)

        tb.addSeparator()

        tb.addAction(editor.deleteLine_act)
        tb.addAction(editor.duplicateLine_act)
        tb.addAction(editor.moveLineUp_act)
        tb.addAction(editor.moveLineDown_act)

        tb.addSeparator()

        tb.addAction(editor.addCursorsToLineEnds_act)
        tb.addAction(editor.addCursorAbove_act)
        tb.addAction(editor.addCursorBelow_act)

        tb.addSeparator()

        tb.addAction(editor.showAutocomplete_act)

        tb.addSeparator()

        # View actions
        tb.addAction(editor.fold_act)
        tb.addAction(editor.unfold_act)
        tb.addAction(editor.fold_all_act)
        tb.addAction(editor.unfold_all_act)
        tb.addAction(editor.zoom_in_act)
        tb.addAction(editor.zoom_out_act)
        tb.addAction(editor.reset_zoom_act)

    @staticmethod
    def _build_status_bar(editor):
        status_bar = editor.statusBar()
        status_bar.setContentsMargins(0, 0, 0, 0)
        if status_bar.layout() is not None:
            status_bar.layout().setContentsMargins(0, 0, 0, 0)
        editor.lbl_msg = QLabel('')
        editor.lbl_git = QLabel('')
        editor.lbl_git.setVisible(False)
        editor.lbl_lang = QLabel('Language')
        editor.lbl_wrap = QLabel('Wrap: OFF')
        editor.lbl_lines = QLabel('0 lines')
        editor.lbl_cursor = QLabel('Ln 1, Col 1')

        for lbl in (
            editor.lbl_msg,
            editor.lbl_git,
            editor.lbl_cursor,
            editor.lbl_lines,
            editor.lbl_lang,
            editor.lbl_wrap,
        ):
            lbl.setStyleSheet('margin: 0px; padding: 0px 5px; border: none;')
            status_bar.addPermanentWidget(lbl)

    @staticmethod
    def _build_shortcuts(editor):
        recent_files_sc = QShortcut(QKeySequence('Ctrl+P'), editor)
        recent_files_sc.setContext(Qt.WidgetWithChildrenShortcut)
        recent_files_sc.activated.connect(editor.showRecentFiles)
        editor._recent_files_sc = recent_files_sc

        open_tabs_sc = QShortcut(QKeySequence('Ctrl+Tab'), editor)
        open_tabs_sc.setContext(Qt.WidgetWithChildrenShortcut)
        open_tabs_sc.activated.connect(editor.showOpenTabs)
        editor._open_tabs_sc = open_tabs_sc

        editor.captureDefaultShortcuts()

        # Scope window/application actions to the editor widget hierarchy so
        # docked host applications (such as Maya) keep their own global shortcuts,
        # while adding actions to the main window so they work with hidden menus/toolbar.
        existing_actions = set(editor.actions())
        for action in editor.findChildren(QAction):
            if action.shortcutContext() in (Qt.WindowShortcut, Qt.ApplicationShortcut):
                action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            if action.shortcut() and not action.shortcut().isEmpty():
                if action.shortcutContext() != Qt.WidgetShortcut:
                    if action not in existing_actions:
                        editor.addAction(action)
                        existing_actions.add(action)
