import datetime
import os
from functools import lru_cache

from multi_script_editor.core.git_manager import GitManager
from multi_script_editor.icons import icons
from multi_script_editor.vendor.Qt.QtGui import QCursor, QFont, QFontDatabase, QFontMetrics, QIcon, QKeySequence, QTextOption
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QMenu, QPlainTextEdit, QTextEdit


@lru_cache(maxsize=1)
def get_font_families():
    try:
        families = QFontDatabase.families()
    except TypeError:
        families = QFontDatabase().families()
    return frozenset(families)


def resolve_font_family(family):
    families = get_font_families()
    if family in families:
        return family

    variations = (
        family.replace(" NFM", " Nerd Font Mono"),
        family.replace(" Nerd Font Mono", " NFM"),
        family.replace(" NFP", " Nerd Font Propo"),
        family.replace(" Nerd Font Propo", " NFP"),
        family.replace(" NF", " Nerd Font"),
        family.replace(" Nerd Font", " NF"),
        family.replace(" Nerd Font Mono", " Nerd Font"),
        family.replace(" Nerd Font Propo", " Nerd Font"),
        family.replace(" Nerd Font", " Nerd Font Mono"),
        family.replace(" Nerd Font", " Nerd Font Propo"),
    )
    return next((name for name in variations if name in families), family)


class BaseTextWidgetMixin:
    """
    Mixin class that provides common text editing functionalities
    such as font size manipulation, word wrap, and whitespace rendering.
    Expects to be mixed into a QTextEdit or QTextBrowser.
    """
    def getFontSize(self):
        if hasattr(self, 'fs') and self.fs > 0:
            return self.fs

        size = self.font().pointSize()
        if size > 0:
            return size

        return 10 # Safe fallback

    def setFontSize(self, size):
        if size >= 8: # Assuming minimumFontSize is around 8-10.
            self.fs = size
            self.setTextEditFontSize(self.fs)

    def changeFontSize(self, up):
        size = self.getFontSize()

        if up:
            size = min(30, size + 1)
        else:
            size = max(8, size - 1)

        self.setFontSize(size)

    def setTextEditFontSize(self, size):
        f = self.font()
        f.setPointSize(size)
        self.setFont(f)

    def wordWrap(self, state):
        if isinstance(self, QPlainTextEdit):
            if state:
                self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
            else:
                self.setLineWrapMode(QPlainTextEdit.NoWrap)
        else:
            if state:
                self.setLineWrapMode(QTextEdit.WidgetWidth)
            else:
                self.setLineWrapMode(QTextEdit.NoWrap)

    def set_font(self, font):
        self.setFont(font)

    def render_whitespace(self, state):
        text_option = self.document().defaultTextOption()
        if state:
            text_option.setFlags(text_option.flags() | QTextOption.ShowTabsAndSpaces)
        else:
            text_option.setFlags(text_option.flags() & ~QTextOption.ShowTabsAndSpaces)
        self.document().setDefaultTextOption(text_option)

    def set_start_font(self, font_d=None):
        if not font_d:
            return
        family = font_d.get('family', 'monospace')
        pointSize = font_d.get('pointSize', 14)
        italic = font_d.get('italic', False)
        weight = font_d.get('weight', 1)

        family = resolve_font_family(family)

        editor_font = QFont(family, pointSize, weight, italic)
        editor_font.setStyleHint(QFont.Monospace)
        self.setFont(editor_font)
        if hasattr(self, 'fs'):
            self.fs = pointSize

        if hasattr(self, 'completer') and self.completer:
            self.completer.setFont(editor_font)
            if hasattr(self.completer, 'doc_tooltip') and self.completer.doc_tooltip:
                self.completer.doc_tooltip.setFont(editor_font)

    def _delete_selected_text(self):
        self.textCursor().removeSelectedText()

    def _build_fallback_context_menu(self):
        menu = QMenu(self)
        doc = self.document()
        has_selection = self.textCursor().hasSelection()
        read_only = self.isReadOnly()

        if not read_only:
            undo_act = QAction("Undo", menu)
            undo_act.setShortcut(QKeySequence.Undo)
            undo_act.setStatusTip("Undo the last edit")
            undo_act.setEnabled(doc.isUndoAvailable())
            undo_act.triggered.connect(self.undo)
            menu.addAction(undo_act)

            redo_act = QAction("Redo", menu)
            redo_act.setShortcut(QKeySequence.Redo)
            redo_act.setStatusTip("Redo the last undone edit")
            redo_act.setEnabled(doc.isRedoAvailable())
            redo_act.triggered.connect(self.redo)
            menu.addAction(redo_act)

            menu.addSeparator()

            cut_act = QAction("Cut", menu)
            cut_act.setShortcut(QKeySequence.Cut)
            cut_act.setStatusTip("Cut the selected text to the clipboard")
            cut_act.setEnabled(has_selection)
            cut_act.triggered.connect(self.cut)
            menu.addAction(cut_act)

        copy_act = QAction("Copy", menu)
        copy_act.setShortcut(QKeySequence.Copy)
        copy_act.setStatusTip("Copy the selected text to the clipboard")
        copy_act.setEnabled(has_selection)
        copy_act.triggered.connect(self.copy)
        menu.addAction(copy_act)

        if not read_only:
            paste_act = QAction("Paste", menu)
            paste_act.setShortcut(QKeySequence.Paste)
            paste_act.setStatusTip("Paste text from the clipboard")
            paste_act.setEnabled(self.canPaste())
            paste_act.triggered.connect(self.paste)
            menu.addAction(paste_act)

            delete_act = QAction("Delete", menu)
            delete_act.setStatusTip("Delete the selected text")
            delete_act.setEnabled(has_selection)
            delete_act.triggered.connect(self._delete_selected_text)
            menu.addAction(delete_act)

        menu.addSeparator()

        select_all_act = QAction("Select All", menu)
        select_all_act.setShortcut(QKeySequence.SelectAll)
        select_all_act.setStatusTip("Select all text in the editor")
        select_all_act.setEnabled(not doc.isEmpty())
        select_all_act.triggered.connect(self.selectAll)
        menu.addAction(select_all_act)

        return menu

    def _populate_context_menu(self, menu, main_win):
        menu.actions()
        if hasattr(main_win, 'menubar'):
            menubar_font = None
            menubar_style = None
            try:
                menubar_font = main_win.menubar.font()
                menubar_style = main_win.menubar.styleSheet()
            except RuntimeError:
                pass
            if menubar_font is not None:
                menu.setFont(menubar_font)
            if menubar_style is not None:
                menu.setStyleSheet(menubar_style)

        # Resolve file path for Git / File specific actions
        file_path = None
        curr = self
        while curr:
            file_path = getattr(curr, 'file_path', None)
            if file_path:
                break
            if hasattr(curr, 'parent') and callable(curr.parent):
                curr = curr.parent()
            elif hasattr(curr, 'parentWidget') and callable(curr.parentWidget):
                curr = curr.parentWidget()
            else:
                break

        # Selection to tab action
        cursor = self.textCursor()
        if cursor.hasSelection():
            selected_text = cursor.selectedText().replace('\u2029', '\n')
            sel_to_tab_action = QAction('Selection to tab', menu)
            sel_to_tab_action.setStatusTip("Copy the selected text to a new tab")

            def create_selection_tab():
                time_str = datetime.datetime.now().strftime("%H:%M:%S")
                tab_name = f"selection {time_str}"
                if hasattr(main_win, 'tab') and hasattr(main_win.tab, 'addNewTab'):
                    main_win.tab.addNewTab(name=tab_name, text=selected_text)

            sel_to_tab_action.triggered.connect(create_selection_tab)
            if menu.actions():
                first_action = menu.actions()[0]
                menu.insertAction(first_action, sel_to_tab_action)
                menu.insertSeparator(first_action)
            else:
                menu.addAction(sel_to_tab_action)

        # File type specific actions (Markdown Preview / Open in browser) - Available regardless of text selection
        browser_preview_action = getattr(
            self,
            'open_browser_preview_action',
            None,
        )
        if file_path and browser_preview_action is not None:
            _, ext = os.path.splitext(file_path)
            if ext.lower() in ['.html', '.htm']:
                open_action = browser_preview_action
                open_action.setText('Open in browser')
                open_action.setIcon(QIcon(icons['open_in_browser']))
                if menu.actions():
                    first_action = menu.actions()[0]
                    menu.insertAction(first_action, open_action)
                    menu.insertSeparator(first_action)
                else:
                    menu.addAction(open_action)
            elif ext.lower() == '.md':
                preview_action = browser_preview_action
                preview_action.setText("Markdown Preview")
                if 'docs' in icons:
                    preview_action.setIcon(QIcon(icons['docs']))
                if menu.actions():
                    first_action = menu.actions()[0]
                    menu.insertAction(first_action, preview_action)
                    menu.insertSeparator(first_action)
                else:
                    menu.addAction(preview_action)

        # Place Git menu at the very top if file is inside a Git repository and version control is enabled
        if file_path and os.path.exists(file_path) and getattr(main_win, '_version_control_enabled', False):
            if GitManager.is_in_repo(file_path):
                git_menu = QMenu('Git', menu)
                if hasattr(main_win, 'menubar') and main_win.menubar:
                    git_menu.setFont(main_win.menubar.font())
                    git_menu.setStyleSheet(main_win.menubar.styleSheet())
                elif menu.font():
                    git_menu.setFont(menu.font())
                    git_menu.setStyleSheet(menu.styleSheet())
                if 'git' in icons:
                    git_menu.setIcon(QIcon(icons['git']))
                tab_widget = getattr(main_win, 'tab', None)
                if tab_widget and hasattr(tab_widget, 'build_git_menu'):
                    tab_idx = tab_widget.indexOf(curr) if hasattr(tab_widget, 'indexOf') else -1
                    if tab_idx < 0:
                        tab_idx = tab_widget.currentIndex()
                    if tab_idx >= 0:
                        try:
                            tab_widget.build_git_menu(git_menu, tab_idx)
                        except RuntimeError:
                            pass

                actions = menu.actions()
                if actions:
                    first_act = actions[0]
                    menu.insertMenu(first_act, git_menu)
                    menu.insertSeparator(first_act)
                else:
                    menu.addMenu(git_menu)
        try:
            menubar_hidden = hasattr(main_win, 'menubar') and not main_win.menubar.isVisible()
        except RuntimeError:
            menubar_hidden = False
        if menubar_hidden:
            menu.addSeparator()
            show_menus_action = QAction("Show menus\tCtrl+Alt+M", menu)
            show_menus_action.setStatusTip("Show the menu bar")
            if 'menu' in icons:
                show_menus_action.setIcon(QIcon(icons['menu']))
            if hasattr(main_win, 'toggleMenus_act'):
                show_menus_action.triggered.connect(main_win.toggleMenus_act.trigger)
            menu.addAction(show_menus_action)

    def contextMenuEvent(self, event):
        global_pos = event.globalPos() if hasattr(event, 'globalPos') else QCursor.pos()
        main_win = self.window()
        if not hasattr(main_win, 'menubar') and getattr(self, 'p', None) is not None:
            main_win = self.p
        try:
            menu = self.createStandardContextMenu()
        except RuntimeError:
            menu = None
        if menu is not None:
            try:
                self._populate_context_menu(menu, main_win)
            except RuntimeError:
                try:
                    menu.deleteLater()
                except RuntimeError:
                    pass
                menu = None
        used_fallback = False
        if menu is None:
            menu = self._build_fallback_context_menu()
            self._populate_context_menu(menu, main_win)
            used_fallback = True

        self._active_context_menu = menu
        try:
            try:
                menu.exec_(global_pos)
            except RuntimeError:
                if used_fallback:
                    return
                try:
                    menu.deleteLater()
                except RuntimeError:
                    pass
                menu = self._build_fallback_context_menu()
                self._populate_context_menu(menu, main_win)
                self._active_context_menu = menu
                try:
                    menu.exec_(global_pos)
                except RuntimeError:
                    return
        finally:
            self._active_context_menu = None
            try:
                menu.deleteLater()
            except RuntimeError:
                pass


def configure_tab_stops(editor, spaces=4):
    metrics = QFontMetrics(editor.document().defaultFont())
    if hasattr(metrics, 'horizontalAdvance'):
        width = metrics.horizontalAdvance(' ')
    else:
        width = metrics.width(' ')
    if hasattr(editor, 'setTabStopDistance'):
        editor.setTabStopDistance(spaces * width)
    else:
        editor.setTabStopWidth(spaces * width)
