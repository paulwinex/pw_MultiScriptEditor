import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from multi_script_editor.core import line_operations
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtGui import QTextCursor
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMessageBox
from multi_script_editor.widgets.commandPaletteWidget import _iter_menu_command_entries
from multi_script_editor.widgets.inputWidget import inputClass


class LineOperationsCoreTests(unittest.TestCase):
    def test_sort_lines_alphabetical_and_case_sensitivity(self):
        lines = ['banana', 'Apple', 'cherry']
        self.assertEqual(
            line_operations.sort_lines(lines),
            ['Apple', 'banana', 'cherry'],
        )
        self.assertEqual(
            line_operations.sort_lines(lines, reverse=True),
            ['cherry', 'banana', 'Apple'],
        )
        self.assertEqual(
            line_operations.sort_lines(lines, case_sensitive=True),
            ['Apple', 'banana', 'cherry'],
        )
        self.assertEqual(
            line_operations.sort_lines(['b', 'A'], case_sensitive=True),
            ['A', 'b'],
        )
        self.assertEqual(
            line_operations.sort_lines(['b', 'A'], case_sensitive=False),
            ['A', 'b'],
        )

    def test_sort_lines_natural_and_by_length(self):
        self.assertEqual(
            line_operations.sort_lines(['item10', 'item2', 'item1'], natural=True),
            ['item1', 'item2', 'item10'],
        )
        self.assertEqual(
            line_operations.sort_lines(['item10', 'item2', 'item1'], natural=True, reverse=True),
            ['item10', 'item2', 'item1'],
        )
        self.assertEqual(
            line_operations.sort_lines(['bbb', 'a', 'cc'], by_length=True),
            ['a', 'cc', 'bbb'],
        )
        self.assertEqual(
            line_operations.sort_lines(['bbb', 'a', 'cc'], by_length=True, reverse=True),
            ['bbb', 'cc', 'a'],
        )

    def test_reverse_and_clean_operations(self):
        self.assertEqual(
            line_operations.reverse_lines(['a', 'b', 'c']),
            ['c', 'b', 'a'],
        )
        self.assertEqual(
            line_operations.remove_duplicate_lines(['a', 'b', 'a', 'c', 'b']),
            ['a', 'b', 'c'],
        )
        self.assertEqual(
            line_operations.remove_empty_lines(['a', '', '   ', '\t', 'b']),
            ['a', 'b'],
        )
        self.assertEqual(
            line_operations.collapse_blank_lines(['a', '', '   ', 'b', '', '', 'c']),
            ['a', '', 'b', '', 'c'],
        )

    def test_join_lines_preserves_first_indent(self):
        self.assertEqual(
            line_operations.join_lines(['    alpha  ', '  beta', '', '  gamma  ']),
            '    alpha beta gamma',
        )
        self.assertEqual(
            line_operations.join_lines(['', '  alpha']),
            'alpha',
        )
        self.assertEqual(
            line_operations.join_lines(['    ', '  alpha']),
            '    alpha',
        )

    def test_transform_case_modes(self):
        self.assertEqual(line_operations.transform_case('Hello World', 'upper'), 'HELLO WORLD')
        self.assertEqual(line_operations.transform_case('Hello World', 'lower'), 'hello world')
        self.assertEqual(line_operations.transform_case('hello world', 'title'), 'Hello World')
        self.assertEqual(
            line_operations.transform_case('my_var_name', 'toggle_snake_camel'),
            'myVarName',
        )
        self.assertEqual(
            line_operations.transform_case('myVarName', 'toggle_snake_camel'),
            'my_var_name',
        )
        self.assertEqual(
            line_operations.transform_case('_private_var_', 'toggle_snake_camel'),
            '_privateVar_',
        )
        self.assertEqual(
            line_operations.transform_case('HTTPServer', 'toggle_snake_camel'),
            'http_server',
        )

    def test_align_lines_separators(self):
        self.assertEqual(
            line_operations.align_lines(
                ['x=1', 'longer_name = 2', 'if a == b:'],
                '=',
            ),
            ['x           = 1', 'longer_name = 2', 'if a == b:'],
        )
        self.assertEqual(
            line_operations.align_lines(
                ["'a': 1,", "'longer': 2,"],
                ':',
            ),
            ["'a'     : 1,", "'longer': 2,"],
        )
        self.assertEqual(
            line_operations.align_lines(
                ['# full comment', 'x = 1 # first', 'longer = 2 # second'],
                '#',
            ),
            ['# full comment', 'x = 1       # first', 'longer = 2  # second'],
        )
        self.assertEqual(
            line_operations.align_lines(
                ['x += 1', 'longer_var = 2', 'if (y := 3):'],
                '=',
            ),
            ['x += 1', 'longer_var = 2', 'if (y := 3):'],
        )
        self.assertEqual(
            line_operations.align_lines(
                ['if (x := 1):', 'other: int = 2'],
                ':',
            ),
            ['if (x := 1):', 'other      : int = 2'],
        )
        self.assertEqual(
            line_operations.align_lines(
                ['color = "#ff0000"  # red', 'bg = "#000"  # black'],
                '#',
            ),
            ['color = "#ff0000"  # red', 'bg = "#000"        # black'],
        )


class InputWidgetLineOperationsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make_editor(self, text):
        editor = inputClass(None)
        editor.setPlainText(text)
        return editor

    def test_ctrl_l_trailing_newline_selection_does_not_absorb_next_line(self):
        editor = self._make_editor('cherry\napple\nbanana\nkeep')
        doc = editor.document()
        cursor = editor.textCursor()
        cursor.setPosition(0)
        # Select through the start of block 3 ('keep'), mimicking Ctrl+L on lines 0..2
        cursor.setPosition(doc.findBlockByNumber(3).position(), QTextCursor.KeepAnchor)
        editor.setTextCursor(cursor)

        changed = editor.sort_lines()
        self.assertTrue(changed)
        self.assertEqual(editor.toPlainText(), 'apple\nbanana\ncherry\nkeep')

        editor.undo()
        self.assertEqual(editor.toPlainText(), 'cherry\napple\nbanana\nkeep')

    def test_insert_line_above_and_below_preserve_indent(self):
        editor = self._make_editor('    hello')
        cursor = editor.textCursor()
        cursor.setPosition(6)
        editor.setTextCursor(cursor)

        editor.insert_line_above()
        self.assertEqual(editor.toPlainText(), '    \n    hello')
        self.assertEqual(editor.textCursor().blockNumber(), 0)
        self.assertEqual(editor.textCursor().positionInBlock(), 4)

        editor.insert_line_below()
        self.assertEqual(editor.toPlainText(), '    \n    \n    hello')
        self.assertEqual(editor.textCursor().blockNumber(), 1)
        self.assertEqual(editor.textCursor().positionInBlock(), 4)

    def test_join_lines_without_and_with_selection(self):
        editor = self._make_editor('    first\n    second\n    third')
        cursor = editor.textCursor()
        cursor.setPosition(2)
        editor.setTextCursor(cursor)

        editor.join_lines()
        self.assertEqual(editor.toPlainText(), '    first second\n    third')

        editor.setPlainText('one\ntwo\nthree')
        cursor = editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(7, QTextCursor.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.join_lines()
        self.assertEqual(editor.toPlainText(), 'one two\nthree')

    def test_non_bmp_unicode_safety(self):
        editor = self._make_editor('first\n😀z')
        cursor = editor.textCursor()
        cursor.setPosition(0)
        editor.setTextCursor(cursor)
        editor.join_lines()
        self.assertEqual(editor.toPlainText(), 'first 😀z')

        editor.setPlainText('    x = (😀)')
        cursor = editor.textCursor()
        cursor.setPosition(4)
        editor.setTextCursor(cursor)
        editor.insert_line_below()
        self.assertEqual(editor.toPlainText(), '    x = (😀)\n    ')

        editor.setPlainText('b😀\na😀\nc')
        cursor = editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(editor.document().findBlockByNumber(2).position() + 1, QTextCursor.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.sort_lines()
        self.assertEqual(editor.textCursor().selectedText().replace('\u2029', '\n'), 'a😀\nb😀\nc')

    def test_insert_line_above_preserves_block_user_data(self):
        editor = self._make_editor('def foo():\n    pass')
        cursor = editor.textCursor()
        cursor.setPosition(0)
        editor.setTextCursor(cursor)
        editor.toggle_bookmark()

        editor.insert_line_above()
        new_blank = editor.document().findBlockByNumber(0)
        shifted = editor.document().findBlockByNumber(1)
        self.assertIsNone(editor._capture_block_state(new_blank))
        self.assertEqual(editor._capture_block_state(shifted), (False, True))

    def test_remove_empty_lines_on_only_empty_selection(self):
        editor = self._make_editor('a\n\n\nb')
        doc = editor.document()
        cursor = editor.textCursor()
        cursor.setPosition(doc.findBlockByNumber(1).position())
        cursor.setPosition(doc.findBlockByNumber(3).position(), QTextCursor.KeepAnchor)
        editor.setTextCursor(cursor)
        self.assertTrue(editor.remove_empty_lines())
        self.assertEqual(editor.toPlainText(), 'a\nb')

    def test_transform_case_shrink_keeps_cursor_on_word_and_multicursor(self):
        editor = self._make_editor('hello_world_foo_bar = 1')
        cursor = editor.textCursor()
        cursor.setPosition(19)
        editor.setTextCursor(cursor)
        editor.transform_case('toggle_snake_camel')
        self.assertEqual(editor.toPlainText(), 'helloWorldFooBar = 1')
        editor.transform_case('toggle_snake_camel')
        self.assertEqual(editor.toPlainText(), 'hello_world_foo_bar = 1')

        editor.setPlainText('foo_bar\nbaz_qux')
        c1 = QTextCursor(editor.document())
        c1.setPosition(1)
        c2 = QTextCursor(editor.document())
        c2.setPosition(editor.document().findBlockByNumber(1).position() + 1)
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        editor.transform_case('toggle_snake_camel')
        self.assertEqual(editor.toPlainText(), 'fooBar\nbazQux')

        editor.indent_lines()
        self.assertEqual(editor.toPlainText(), '    fooBar\n    bazQux')
        editor.unindent_lines()
        self.assertEqual(editor.toPlainText(), 'fooBar\nbazQux')

    def test_multicursor_indent_preserves_utf16_cursor_and_anchor(self):
        editor = self._make_editor('\U0001f600\ny')
        cursors = [QTextCursor(editor.document()) for _ in range(2)]
        for cursor, position in zip(cursors, (2, 4)):
            cursor.setPosition(position)
        editor.multi_cursor_manager.multi_cursors = cursors
        editor.indent_lines()
        self.assertEqual(editor.toPlainText(), '    \U0001f600\n    y')
        self.assertEqual(
            [(c.positionInBlock(), c.anchor() - c.block().position())
             for c in editor.multi_cursor_manager.multi_cursors],
            [(6, 6), (5, 5)],
        )
        for cursor in reversed(editor.multi_cursor_manager.multi_cursors):
            cursor.insertText('X')
        self.assertEqual(editor.toPlainText(), '    \U0001f600X\n    yX')

    def test_multicursor_case_transforms_each_original_word_once(self):
        for text, positions, expected, offsets in (
            ('foo_bar', (1, 5), 'fooBar', (1, 5)),
            ('fooBar', (1, 5), 'foo_bar', (1, 5)),
            ('foo_bar baz_qux', (1, 5, 10), 'fooBar bazQux', (1, 5, 9)),
        ):
            with self.subTest(text=text):
                editor = self._make_editor(text)
                cursors = [QTextCursor(editor.document()) for _ in positions]
                for cursor, position in zip(cursors, positions):
                    cursor.setPosition(position)
                editor.multi_cursor_manager.multi_cursors = cursors
                editor.transform_case('toggle_snake_camel')
                self.assertEqual(editor.toPlainText(), expected)
                self.assertEqual(tuple(c.position() for c in
                                       editor.multi_cursor_manager.multi_cursors), offsets)
                editor.undo()
                self.assertEqual(editor.toPlainText(), text)

    def test_multicursor_case_shared_word_with_separate_selection(self):
        editor = self._make_editor('foo_bar baz_qux')
        cursors = [QTextCursor(editor.document()) for _ in range(3)]
        cursors[0].setPosition(0)
        cursors[0].setPosition(7, QTextCursor.KeepAnchor)
        cursors[1].setPosition(9)
        cursors[2].setPosition(13)
        editor.multi_cursor_manager.multi_cursors = cursors
        editor.transform_case('toggle_snake_camel')
        self.assertEqual(editor.toPlainText(), 'fooBar bazQux')
        self.assertEqual(
            [(c.anchor(), c.position()) for c in
             editor.multi_cursor_manager.multi_cursors],
            [(0, 6), (8, 8), (12, 12)],
        )
        editor.undo()
        self.assertEqual(editor.toPlainText(), 'foo_bar baz_qux')
        editor.redo()
        self.assertEqual(editor.toPlainText(), 'fooBar bazQux')

    def test_transform_case_word_under_cursor_and_indent_unindent(self):
        editor = self._make_editor('hello_world')
        cursor = editor.textCursor()
        cursor.setPosition(2)
        editor.setTextCursor(cursor)

        editor.transform_case('toggle_snake_camel')
        self.assertEqual(editor.toPlainText(), 'helloWorld')

        editor.indent_lines()
        self.assertEqual(editor.toPlainText(), '    helloWorld')

        editor.unindent_lines()
        self.assertEqual(editor.toPlainText(), 'helloWorld')

    def test_join_lines_non_first_line_and_multicursor_regressions(self):
        editor = self._make_editor('line0\nline1\n    c\n  d')
        doc = editor.document()
        cursor = editor.textCursor()
        cursor.setPosition(doc.findBlockByNumber(2).position() + 1)
        editor.setTextCursor(cursor)
        self.assertTrue(editor.join_lines())
        self.assertEqual(editor.toPlainText(), 'line0\nline1\n    c d')
        self.assertEqual(editor.textCursor().blockNumber(), 2)
        self.assertEqual(editor.textCursor().positionInBlock(), 5)

        editor.setPlainText('    a\n  b\n    c\n  d')
        doc = editor.document()
        c1 = QTextCursor(doc)
        c1.setPosition(doc.findBlockByNumber(0).position() + 1)
        c2 = QTextCursor(doc)
        c2.setPosition(doc.findBlockByNumber(2).position() + 1)
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        self.assertTrue(editor.join_lines())
        self.assertEqual(editor.toPlainText(), '    a b\n    c d')
        positions = [
            (c.blockNumber(), c.positionInBlock())
            for c in editor.multi_cursor_manager.multi_cursors
        ]
        self.assertEqual(positions, [(0, 5), (1, 5)])

        editor.setPlainText('a\nb\nc')
        doc = editor.document()
        c1 = QTextCursor(doc)
        c1.setPosition(doc.findBlockByNumber(0).position())
        c2 = QTextCursor(doc)
        c2.setPosition(doc.findBlockByNumber(2).position())
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        self.assertTrue(editor.join_lines())
        self.assertEqual(editor.toPlainText(), 'a b\nc')
        positions = [
            (c.blockNumber(), c.positionInBlock())
            for c in editor.multi_cursor_manager.multi_cursors
        ]
        self.assertEqual(positions, [(0, 1), (1, 0)])

    def test_insert_line_above_and_below_multicursor_positions(self):
        editor = self._make_editor('    hello\n    world')
        doc = editor.document()
        c1 = QTextCursor(doc)
        c1.setPosition(doc.findBlockByNumber(0).position() + 4)
        c2 = QTextCursor(doc)
        c2.setPosition(doc.findBlockByNumber(1).position() + 4)
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        editor.insert_line_above()
        self.assertEqual(editor.toPlainText(), '    \n    hello\n    \n    world')
        self.assertEqual(
            [(c.blockNumber(), c.positionInBlock()) for c in editor.multi_cursor_manager.multi_cursors],
            [(0, 4), (2, 4)],
        )

        editor.setPlainText('    hello\n    world')
        doc = editor.document()
        c1 = QTextCursor(doc)
        c1.setPosition(doc.findBlockByNumber(0).position() + 4)
        c2 = QTextCursor(doc)
        c2.setPosition(doc.findBlockByNumber(1).position() + 4)
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        editor.insert_line_below()
        self.assertEqual(editor.toPlainText(), '    hello\n    \n    world\n    ')
        self.assertEqual(
            [(c.blockNumber(), c.positionInBlock()) for c in editor.multi_cursor_manager.multi_cursors],
            [(1, 4), (3, 4)],
        )

    def test_line_transform_clears_stale_multicursors_and_mixed_case_preserves_backward_selection(self):
        editor = self._make_editor('z\na\nkeep\ny\nb')
        doc = editor.document()
        c1 = QTextCursor(doc)
        c1.setPosition(0)
        c1.setPosition(3, QTextCursor.KeepAnchor)
        c2 = QTextCursor(doc)
        c2.setPosition(9)
        c2.setPosition(12, QTextCursor.KeepAnchor)
        editor.setTextCursor(c1)
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        self.assertTrue(editor.sort_lines(whole_document=False))
        self.assertFalse(editor.multi_cursor_manager.has_manual_cursors())

        editor.setPlainText('HELLO\nworld')
        doc = editor.document()
        c1 = QTextCursor(doc)
        c1.setPosition(5)
        c1.setPosition(0, QTextCursor.KeepAnchor)
        c2 = QTextCursor(doc)
        c2.setPosition(doc.findBlockByNumber(1).position() + 2)
        editor.multi_cursor_manager.multi_cursors = [c1, c2]
        editor.transform_case('upper')
        self.assertEqual(editor.toPlainText(), 'HELLO\nWORLD')
        first = editor.multi_cursor_manager.multi_cursors[0]
        self.assertEqual((first.selectionStart(), first.selectionEnd()), (0, 5))


class ScriptEditorLineOperationsIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make_main_editor(self):
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        editor = scriptEditorClass(settings_dir=tmp_dir.name)
        self.addCleanup(editor.deleteLater)
        return editor

    def test_whole_document_prompt_when_no_selection(self):
        editor = self._make_main_editor()
        try:
            edit = editor.tab.current()
            edit.setPlainText('b\na\nc')
            cursor = edit.textCursor()
            cursor.clearSelection()
            edit.setTextCursor(cursor)

            with patch.object(editor, 'show_question_msg', return_value=QMessageBox.No) as mock_msg:
                editor.sortLinesAsc()
                mock_msg.assert_called_once()
                self.assertEqual(mock_msg.call_args.kwargs.get('defaultButton'), QMessageBox.No)
                self.assertEqual(edit.toPlainText(), 'b\na\nc')

            with patch.object(editor, 'show_question_msg', return_value=QMessageBox.Yes) as mock_msg:
                editor.sortLinesAsc()
                mock_msg.assert_called_once()
                self.assertEqual(edit.toPlainText(), 'a\nb\nc')
        finally:
            with patch.object(editor, 'checkUnsavedChanges', return_value=True):
                editor.close()

    def test_no_prompt_when_text_is_selected(self):
        editor = self._make_main_editor()
        try:
            edit = editor.tab.current()
            edit.setPlainText('b\na\nc')
            cursor = edit.textCursor()
            cursor.setPosition(0)
            cursor.setPosition(3, QTextCursor.KeepAnchor)
            edit.setTextCursor(cursor)

            with patch.object(editor, 'show_question_msg') as mock_msg:
                editor.sortLinesAsc()
                mock_msg.assert_not_called()
                self.assertEqual(edit.toPlainText(), 'a\nb\nc')
        finally:
            with patch.object(editor, 'checkUnsavedChanges', return_value=True):
                editor.close()

    def test_actions_registered_in_shortcuts_and_command_palette(self):
        editor = self._make_main_editor()
        try:
            entry_ids = {entry['id'] for entry in editor.shortcutEntries()}
            self.assertIn('sortLinesAsc_act', entry_ids)
            self.assertIn('insertLineAbove_act', entry_ids)
            self.assertIn('alignEquals_act', entry_ids)
            self.assertEqual(editor.insertLineAbove_act.shortcut().toString(), 'Alt+Shift+Up')
            self.assertEqual(editor.insertLineBelow_act.shortcut().toString(), 'Alt+Shift+Down')

            tools_actions = set(editor.tools_menu.actions())
            line_ops_actions = set(editor.line_operations_menu.actions())
            for moved_act in (
                editor.deleteLine_act,
                editor.duplicateLine_act,
                editor.moveLineUp_act,
                editor.moveLineDown_act,
                editor.selectLine_act,
            ):
                self.assertNotIn(moved_act, tools_actions)
                self.assertIn(moved_act, line_ops_actions)

            def assert_menu_icons(menu):
                self.assertFalse(menu.icon().isNull(), f'Missing icon on menu {menu.title()}')
                for act in menu.actions():
                    if act.isSeparator():
                        continue
                    sub = act.menu()
                    if sub is not None:
                        assert_menu_icons(sub)
                    else:
                        self.assertFalse(act.icon().isNull(), f'Missing icon on action {act.text()}')

            assert_menu_icons(editor.line_operations_menu)

            mapping = editor.defaultShortcutMapping()
            mapping['sortLinesAsc_act'] = ['Ctrl+Alt+Shift+Z']
            editor.applyShortcutMapping(mapping)
            self.assertIn(editor.sortLinesAsc_act, editor.actions())

            palette_entries = _iter_menu_command_entries(editor)
            palette_titles = {entry[1] for entry in palette_entries}
            self.assertIn('Sort lines (A-Z)', palette_titles)
            self.assertIn('Join lines', palette_titles)
            self.assertIn('Toggle snake_case / camelCase', palette_titles)
        finally:
            with patch.object(editor, 'checkUnsavedChanges', return_value=True):
                editor.close()
