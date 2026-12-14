import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtCore import QEvent, QPointF, Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QMouseEvent, QTextCursor  # noqa: E402
from multi_script_editor.vendor.Qt.QtTest import QTest  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QPlainTextEdit, QShortcut  # noqa: E402
from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402


class MainWindowShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._settings_dir = tempfile.TemporaryDirectory()
        self._editors = []

    def tearDown(self):
        for editor in self._editors:
            editor.saveSession = lambda *args, **kwargs: None
            editor.saveSettings = lambda *args, **kwargs: None
            editor.close()
            editor.deleteLater()
        self.app.processEvents()
        self._settings_dir.cleanup()

    def _create_editor(self):
        editor = scriptEditorClass(settings_dir=self._settings_dir.name)
        editor.saveSession = lambda *args, **kwargs: None
        editor.saveSettings = lambda *args, **kwargs: None
        self._editors.append(editor)
        return editor

    def _pump(self, ms):
        end = time.perf_counter() + (ms / 1000.0)
        while time.perf_counter() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_visible_commands_do_not_duplicate_qaction_shortcuts(self):
        editor = self._create_editor()
        window_action_names = (
            'add_quotes_act',
            'f_string_act',
            'dir_act',
            'help_act',
            'print_act',
            'type_act',
            'quick_help_act',
            'comment_cat',
            'moveLineUp_act',
            'moveLineDown_act',
            'duplicateLine_act',
            'deleteLine_act',
        )
        action_names = window_action_names + (
            'zoom_in_act',
            'execSel_act',
            'execAll_act',
            'execLine_act',
        )
        action_shortcuts = {
            shortcut.toString()
            for name in action_names
            for shortcut in getattr(editor, name).shortcuts()
        }
        duplicate_shortcuts = {
            shortcut.key().toString()
            for shortcut in editor.findChildren(QShortcut)
        } & action_shortcuts

        for name in window_action_names:
            self.assertEqual(
                getattr(editor, name).shortcutContext(),
                Qt.WidgetWithChildrenShortcut,
            )
        self.assertEqual(
            {item.toString() for item in editor.execSel_act.shortcuts()},
            {'Ctrl+Return', 'Ctrl+Enter'},
        )
        self.assertEqual(
            {item.toString() for item in editor.execAll_act.shortcuts()},
            {'Alt+Return'},
        )
        self.assertEqual(
            {item.toString() for item in editor.execLine_act.shortcuts()},
            {'Ctrl+Shift+Return', 'Ctrl+Shift+Enter'},
        )
        self.assertEqual(
            {item.toString() for item in editor.zoom_in_act.shortcuts()},
            {'Ctrl++', 'Ctrl+='},
        )
        self.assertEqual(duplicate_shortcuts, set())

        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_line_actions_work_with_editor_focus(self):
        editor = self._create_editor()
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        edit.setPlainText('from functools import partial\ntwo')
        edit.moveCursor(QTextCursor.Start)
        edit.moveCursor(QTextCursor.EndOfLine)
        edit.setFocus()

        QTest.keyClick(edit, Qt.Key_D, Qt.ControlModifier | Qt.ShiftModifier)
        self._pump(250)
        self.app.processEvents()
        self.assertEqual(
            edit.toPlainText(),
            'from functools import partial\n'
            'from functools import partial\n'
            'two',
        )
        self.assertFalse(edit.completer.isVisible())

        edit.setPlainText('one\ntwo')
        edit.moveCursor(QTextCursor.Start)
        edit.setFocus()
        QTest.keyClick(edit, Qt.Key_D, Qt.ControlModifier)
        self.app.processEvents()
        self.assertEqual(edit.toPlainText(), 'two')

        edit.document().setModified(False)
        editor.hide()
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_edit_actions_apply_to_ctrl_l_multi_line_selections(self):
        editor = self._create_editor()
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit

        def select_lines(*lines):
            cursors = []
            for line in lines:
                block = edit.document().findBlockByNumber(line)
                cursor = QTextCursor(block)
                cursors.append(cursor)
            edit.multi_cursor_manager.multi_cursors = cursors
            edit.multi_cursor_manager.deduplicate_and_sort_cursors()
            edit.setTextCursor(cursors[0])
            editor.selectLine_act.trigger()

        edit.setPlainText('zero\none\ntwo\nthree\nfour')
        select_lines(1, 3)
        editor.copy_act.trigger()
        self.assertEqual(QApplication.clipboard().text(), 'one\nthree')

        editor.duplicateLine_act.trigger()
        self.assertEqual(
            edit.toPlainText(),
            'zero\none\none\ntwo\nthree\nthree\nfour',
        )

        edit.setPlainText('zero\none\ntwo\nthree\nfour')
        select_lines(1, 3)
        editor.moveLineUp_act.trigger()
        self.assertEqual(
            edit.toPlainText(),
            'one\nzero\nthree\ntwo\nfour',
        )

        editor.deleteLine_act.trigger()
        self.assertEqual(edit.toPlainText(), 'zero\ntwo\nfour')

        edit.document().setModified(False)
        editor.hide()
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_context_menu_copy_uses_manual_multi_cursor_selections(self):
        editor = self._create_editor()
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        edit.setPlainText('zero\none\ntwo\nthree\nfour')
        cursors = []
        for line in (1, 3):
            cursors.append(
                QTextCursor(edit.document().findBlockByNumber(line))
            )
        edit.multi_cursor_manager.multi_cursors = cursors
        edit.multi_cursor_manager.deduplicate_and_sort_cursors()
        edit.setTextCursor(cursors[0])
        editor.selectLine_act.trigger()
        mouse_event = QMouseEvent(
            QEvent.MouseButtonPress,
            QPointF(edit.cursorRect().center()),
            Qt.RightButton,
            Qt.RightButton,
            Qt.NoModifier,
        )
        edit.mousePressEvent(mouse_event)
        menu = edit.createStandardContextMenu()
        copy_action = next(
            action
            for action in menu.actions()
            if action.text().replace('&', '').split('\t')[0] == 'Copy'
        )

        copy_action.trigger()

        self.assertEqual(QApplication.clipboard().text(), 'one\nthree')
        edit.document().setModified(False)
        editor.hide()
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_execute_selected_shortcuts_are_handled_by_action(self):
        editor = self._create_editor()
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        edit.setPlainText('selected_text')
        edit.selectAll()
        edit.setFocus()
        editor.print_command_act.setChecked(False)
        emitted = []
        editor.execute_command_requested.connect(
            lambda text, clear_output: emitted.append(text)
        )

        QTest.keyClick(edit, Qt.Key_Return, Qt.ControlModifier)
        QTest.keyClick(edit, Qt.Key_Enter, Qt.ControlModifier)
        self.app.processEvents()

        self.assertEqual(emitted, ['selected_text', 'selected_text'])
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_execute_line_shortcut_uses_full_wrapped_text_block(self):
        editor = self._create_editor()
        editor.resize(260, 180)
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        line = 'prefix ' + ('wrapped segment ' * 12).rstrip()
        edit.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        edit.setPlainText('before\n{0}\nafter'.format(line))
        block = edit.document().findBlockByNumber(1)
        cursor = edit.textCursor()
        cursor.setPosition(block.position() + len('prefix wrapped segment wrapped'))
        edit.setTextCursor(cursor)
        edit.setFocus()
        editor.print_command_act.setChecked(False)
        emitted = []
        editor.execute_command_requested.connect(
            lambda text, clear_output: emitted.append(text)
        )

        editor.execLine_act.trigger()
        self.app.processEvents()

        self.assertEqual(emitted, [line])
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_ctrl_tab_is_handled_by_global_shortcut(self):
        editor = self._create_editor()
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        edit.setFocus()
        with patch.object(editor, 'showOpenTabs') as show_open_tabs:
            QTest.keyClick(edit, Qt.Key_Tab, Qt.ControlModifier)
            self.app.processEvents()

        show_open_tabs.assert_called_once_with()
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_page_shortcuts_cycle_tabs_from_editor(self):
        editor = self._create_editor()
        editor.tab.addNewTab('Second', 'two')
        editor.tab.setCurrentIndex(0)
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        edit.setFocus()

        QTest.keyClick(edit, Qt.Key_PageDown, Qt.ControlModifier)
        self.app.processEvents()
        self.assertEqual(editor.tab.currentIndex(), 1)

        current_edit = editor.tab.currentWidget().edit
        QTest.keyClick(current_edit, Qt.Key_PageUp, Qt.ControlModifier)
        self.app.processEvents()
        self.assertEqual(editor.tab.currentIndex(), 0)

        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_programmatic_edit_actions_keep_autocomplete_hidden(self):
        editor = self._create_editor()
        editor.show()
        self.app.processEvents()
        edit = editor.tab.currentWidget().edit
        edit.file_path = 'autocomplete_audit.py'
        visible_after = []

        def reset(text):
            edit.setPlainText(text)
            edit.autocomplete_timer.stop()
            edit.completer.hide()
            edit._suppress_autocomplete = False
            edit._skip_autocomplete_once = False

        def set_cursor(line, column=None):
            block = edit.document().findBlockByNumber(line)
            cursor = QTextCursor(block)
            if column is None:
                cursor.movePosition(QTextCursor.EndOfBlock)
            else:
                cursor.setPosition(block.position() + column)
            edit.setTextCursor(cursor)

        def select_line(line):
            block = edit.document().findBlockByNumber(line)
            cursor = QTextCursor(block)
            cursor.movePosition(
                QTextCursor.EndOfBlock,
                QTextCursor.KeepAnchor,
            )
            edit.setTextCursor(cursor)

        def assert_hidden(name):
            self._pump(250)
            self.app.processEvents()
            if edit.completer.isVisible():
                visible_after.append(name)

        reset(('x' * 80) + '\nfrom functools import partial')
        set_cursor(0)
        edit.deleteLine()
        assert_hidden('delete line')

        reset('    from functools import partial')
        set_cursor(0)
        edit._outdent_current_line()
        assert_hidden('outdent line')

        reset('from functools import partial')
        select_line(0)
        edit.moveSelected(True)
        assert_hidden('indent selection')

        reset('partial')
        set_cursor(0)
        edit.addQuotesSelected()
        assert_hidden('add quotes')

        reset('partial')
        select_line(0)
        edit.fStringSelected()
        assert_hidden('f-string')

        reset('from functools import partial')
        set_cursor(0)
        edit.commentSelected()
        assert_hidden('comment')

        reset('first\nfrom functools import partial')
        set_cursor(1)
        edit.move_line_up()
        assert_hidden('move line up')

        reset('from functools import partial\nsecond')
        set_cursor(0)
        edit.move_line_down()
        assert_hidden('move line down')

        reset('from functools import partial\ntrailing   ')
        set_cursor(0)
        editor.trimTrailingWhitespace()
        assert_hidden('trim trailing whitespace')

        reset('placeholder')
        edit.search_service.replace_all('placeholder', 'partial')
        assert_hidden('replace all')

        reset('\tfrom functools import partial')
        set_cursor(0)
        editor.tabsToSpaces()
        assert_hidden('tabs to spaces')

        reset('    from functools import partial')
        set_cursor(0)
        editor.spacesToTabs()
        assert_hidden('spaces to tabs')

        reset('placeholder')
        edit.search_service.select_word('placeholder', 0, 'partial')
        assert_hidden('replace current')

        reset('')
        editor.insertText('partial')
        assert_hidden('insert text')

        reset('')
        QApplication.clipboard().setText('partial')
        edit.paste()
        assert_hidden('paste')

        reset('partial remove')
        cursor = edit.textCursor()
        cursor.setPosition(len('partial'))
        cursor.setPosition(len('partial remove'), QTextCursor.KeepAnchor)
        edit.setTextCursor(cursor)
        edit.cut()
        assert_hidden('cut')

        actual_visible_after = list(visible_after)
        edit.document().setModified(False)
        editor.hide()
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()
        self.assertEqual(actual_visible_after, [])

if __name__ == '__main__':
    unittest.main()
