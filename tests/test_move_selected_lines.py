import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtCore import QEvent, QPointF, Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import (  # noqa: E402
    QKeyEvent,
    QMouseEvent,
    QTextCursor,
    QTextFormat,
)
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402
from multi_script_editor.core.multi_cursor import MultiCursorManager  # noqa: E402
from multi_script_editor.core.settings_model import SettingsModel  # noqa: E402
from multi_script_editor.widgets.inputWidget import BlockUserData, inputClass  # noqa: E402


class MoveLinesEditor(inputClass):
    def __init__(self):
        QPlainTextEdit.__init__(self)
        self._skip_autocomplete_once = False
        self._is_undo_redo = False
        self._fail_on_to_plain_text = False
        self.to_plain_text_calls = 0
        self._line_move_history = []
        self.p = type('DummyParent', (), {})()
        self.completer = None
        self.multi_cursor_manager = MultiCursorManager(self)
        self.document().undoAvailable.connect(
            self._on_undo_availability_changed
        )

    def highlight_current_line(self):
        pass

    def toPlainText(self):
        if self._fail_on_to_plain_text:
            raise AssertionError('toPlainText should not be called')
        self.to_plain_text_calls += 1
        return QPlainTextEdit.toPlainText(self)


class HighlightEditor(MoveLinesEditor):
    def __init__(self):
        super().__init__()
        self._highlight_color_cache = (85, 85, 85)
        self._last_highlight_cursor_state = None
        self._last_highlight_multi_selections = None
        self.highlight_updates = 0
        self.last_extra_selections = []

    def highlight_current_line(self):
        return inputClass.highlight_current_line(self)

    def setExtraSelections(self, selections):
        self.highlight_updates += 1
        self.last_extra_selections = selections
        QPlainTextEdit.setExtraSelections(self, selections)


class StubCompleter:
    def __init__(self):
        self.updated = 0
        self.hidden = 0

    def updateCompleteList(self, lines=None, extra=None):
        self.updated += 1

    def hide(self):
        self.hidden += 1

    def isVisible(self):
        return False

    def isAncestorOf(self, widget):
        return False


class StubTimer:
    def __init__(self):
        self.started = []
        self.stopped = 0

    def start(self, interval):
        self.started.append(interval)

    def stop(self):
        self.stopped += 1


class StubAction:
    def __init__(self, checked):
        self._checked = checked

    def isChecked(self):
        return self._checked


class StubPresenter:
    def __init__(self):
        self.autocomplete_calls = 0
        self.lint_calls = 0

    def request_autocomplete(self, **kwargs):
        self.autocomplete_calls += 1
        return []

    def request_lint(self, code):
        self.lint_calls += 1


class MoveSelectedLinesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = MoveLinesEditor()

    def tearDown(self):
        self.editor.deleteLater()
        self.app.processEvents()

    def _set_cursor(self, line, column=0):
        block = self.editor.document().findBlockByNumber(line)
        cursor = self.editor.textCursor()
        cursor.setPosition(block.position() + column)
        self.editor.setTextCursor(cursor)

    def _set_selection(self, start_line, start_column, end_line, end_column):
        document = self.editor.document()
        start_block = document.findBlockByNumber(start_line)
        end_block = document.findBlockByNumber(end_line)
        cursor = self.editor.textCursor()
        cursor.setPosition(start_block.position() + start_column)
        cursor.setPosition(
            end_block.position() + end_column,
            QTextCursor.KeepAnchor,
        )
        self.editor.setTextCursor(cursor)

    def _block_state(self, line):
        data = self.editor.document().findBlockByNumber(line).userData()
        if data is None:
            return None
        return data.folded, data.bookmarked

    def _set_multi_cursors(self, *line_columns):
        cursors = []
        for line, column in line_columns:
            block = self.editor.document().findBlockByNumber(line)
            cursor = QTextCursor(self.editor.document())
            cursor.setPosition(block.position() + column)
            cursors.append(cursor)
        self.editor.multi_cursor_manager.multi_cursors = cursors
        self.editor.multi_cursor_manager.deduplicate_and_sort_cursors()
        self.editor.setTextCursor(cursors[0])

    def _select_multi_lines(self, *lines):
        self._set_multi_cursors(*((line, 0) for line in lines))
        self.editor.select_line()

    def _select_automatic_occurrences(self, text, start, end):
        self.editor._is_auto_selecting = True
        self.editor.p.occurrencesCaseSensitive_act = StubAction(False)
        self.editor.setPlainText(text)
        cursor = self.editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        self.editor.setTextCursor(cursor)
        self.editor.multi_cursor_manager.select_all_occurrences()
        self.editor._is_auto_selecting = False

    def _press_key(self, key, modifiers=Qt.NoModifier):
        event = QKeyEvent(QEvent.KeyPress, key, modifiers, '')
        self.editor.keyPressEvent(event)

    def test_return_before_indented_text_preserves_existing_indent(self):
        self.editor.completer = StubCompleter()
        self.editor.setPlainText('    else:')
        self._set_cursor(0)

        self._press_key(Qt.Key_Return)

        self.assertEqual(self.editor.toPlainText(), '\n    else:')

    def test_delete_last_line_preserves_column_on_previous_line(self):
        self.editor.setPlainText('abcd\nx')
        self._set_cursor(1, 1)

        self.editor.deleteLine()

        self.assertEqual(self.editor.toPlainText(), 'abcd')
        self.assertEqual(self.editor.textCursor().blockNumber(), 0)
        self.assertEqual(self.editor.textCursor().positionInBlock(), 1)

    def test_moves_single_line_up_with_cursor_aware_undo_and_redo(self):
        self.editor.setPlainText('alpha\nbeta\ngamma')
        self.editor.document().clearUndoRedoStacks()
        self._set_cursor(1, 2)

        self.editor.move_selected_lines(-1)

        self.assertEqual(self.editor.toPlainText(), 'beta\nalpha\ngamma')
        self.assertEqual(self.editor.textCursor().blockNumber(), 0)
        self.assertEqual(self.editor.textCursor().columnNumber(), 2)
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), 'alpha\nbeta\ngamma')
        self.assertEqual(self.editor.textCursor().blockNumber(), 1)
        self.assertEqual(self.editor.textCursor().columnNumber(), 2)
        self.assertFalse(self.editor.document().isUndoAvailable())
        self.editor.redo()
        self.assertEqual(self.editor.toPlainText(), 'beta\nalpha\ngamma')
        self.assertEqual(self.editor.textCursor().blockNumber(), 0)
        self.assertEqual(self.editor.textCursor().columnNumber(), 2)

    def test_duplicate_line_stops_pending_autocomplete(self):
        self.editor.setPlainText('from functools import partial')
        self.editor.moveCursor(QTextCursor.End)
        self.editor.autocomplete_timer = StubTimer()
        self.editor.completer = StubCompleter()

        self.editor.duplicate()

        self.assertEqual(
            self.editor.toPlainText(),
            'from functools import partial\nfrom functools import partial',
        )
        self.assertEqual(self.editor.autocomplete_timer.stopped, 1)
        self.assertEqual(self.editor.completer.hidden, 1)

    def test_duplicate_wrapped_line_uses_full_text_block(self):
        line = 'prefix ' + ('wrapped segment ' * 12).rstrip()
        self.editor.resize(240, 120)
        self.editor.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.editor.setPlainText('before\n{0}\nafter'.format(line))
        self.editor.show()
        self.app.processEvents()
        self._set_cursor(1, len('prefix wrapped segment wrapped'))

        self.editor.duplicate()

        self.assertEqual(
            self.editor.toPlainText(),
            'before\n{0}\n{0}\nafter'.format(line),
        )

    def test_tracks_consecutive_moves_through_undo_and_redo(self):
        self.editor.setPlainText('a\nb\nc\nd')
        self.editor.document().clearUndoRedoStacks()
        self._set_cursor(1)

        self.editor.move_selected_lines(1)
        self.editor.move_selected_lines(1)
        self.assertEqual(self.editor.toPlainText(), 'a\nc\nd\nb')
        self.assertEqual(self.editor.textCursor().blockNumber(), 3)

        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), 'a\nc\nb\nd')
        self.assertEqual(self.editor.textCursor().blockNumber(), 2)
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), 'a\nb\nc\nd')
        self.assertEqual(self.editor.textCursor().blockNumber(), 1)

        self.editor.redo()
        self.assertEqual(self.editor.toPlainText(), 'a\nc\nb\nd')
        self.assertEqual(self.editor.textCursor().blockNumber(), 2)
        self.editor.redo()
        self.assertEqual(self.editor.toPlainText(), 'a\nc\nd\nb')
        self.assertEqual(self.editor.textCursor().blockNumber(), 3)

    def test_moves_multiline_selection_down_and_preserves_selection(self):
        self.editor.setPlainText('zero\none\nthree\nfour')
        self._set_selection(1, 1, 2, 2)
        selected_text = self.editor.textCursor().selectedText()

        self.editor.move_selected_lines(1)

        cursor = self.editor.textCursor()
        self.assertEqual(self.editor.toPlainText(), 'zero\nfour\none\nthree')
        self.assertEqual(cursor.selectedText(), selected_text)
        self.assertEqual((cursor.anchor(), cursor.position()), (11, 16))

    def test_preserves_reversed_selection_through_undo_and_redo(self):
        self.editor.setPlainText('zero\none\nthree\nfour')
        document = self.editor.document()
        start = document.findBlockByNumber(1).position() + 1
        end = document.findBlockByNumber(2).position() + 2
        cursor = self.editor.textCursor()
        cursor.setPosition(end)
        cursor.setPosition(start, QTextCursor.KeepAnchor)
        self.editor.setTextCursor(cursor)
        selected_text = cursor.selectedText()

        self.editor.move_selected_lines(1)

        cursor = self.editor.textCursor()
        self.assertEqual(self.editor.toPlainText(), 'zero\nfour\none\nthree')
        self.assertEqual(cursor.selectedText(), selected_text)
        self.assertGreater(cursor.anchor(), cursor.position())
        self.editor.undo()
        cursor = self.editor.textCursor()
        self.assertEqual(self.editor.toPlainText(), 'zero\none\nthree\nfour')
        self.assertEqual(cursor.selectedText(), selected_text)
        self.assertGreater(cursor.anchor(), cursor.position())
        self.editor.redo()
        cursor = self.editor.textCursor()
        self.assertEqual(self.editor.toPlainText(), 'zero\nfour\none\nthree')
        self.assertEqual(cursor.selectedText(), selected_text)
        self.assertGreater(cursor.anchor(), cursor.position())

    def test_preserves_block_metadata_through_undo_and_redo(self):
        self.editor.setPlainText('a\nb\nc\nd')
        states = ((True, False), (False, True), (True, True), None)
        for line, state in enumerate(states):
            if state is None:
                continue
            data = BlockUserData()
            data.folded, data.bookmarked = state
            self.editor.document().findBlockByNumber(line).setUserData(data)
        self._set_cursor(2)

        self.editor.move_selected_lines(-1)

        self.assertEqual(self.editor.toPlainText(), 'a\nc\nb\nd')
        self.assertEqual(
            [self._block_state(line) for line in range(4)],
            [(True, False), (True, True), (False, True), None],
        )
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), 'a\nb\nc\nd')
        self.assertEqual(
            [self._block_state(line) for line in range(4)],
            [(True, False), (False, True), (True, True), None],
        )
        self.editor.redo()
        self.assertEqual(self.editor.toPlainText(), 'a\nc\nb\nd')
        self.assertEqual(
            [self._block_state(line) for line in range(4)],
            [(True, False), (True, True), (False, True), None],
        )

    def test_normal_edit_is_undone_before_line_move(self):
        self.editor.setPlainText('alpha\nbeta\ngamma')
        self.editor.document().clearUndoRedoStacks()
        self._set_cursor(1)
        self.editor.move_selected_lines(-1)
        self.editor.insertPlainText('X')

        self.editor.undo()

        self.assertEqual(self.editor.toPlainText(), 'beta\nalpha\ngamma')
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), 'alpha\nbeta\ngamma')
        self.assertEqual(self.editor.textCursor().blockNumber(), 1)

    def test_boundary_move_is_a_noop_and_restores_autocomplete(self):
        self.editor.setPlainText('alpha\nbeta')
        self.editor.document().clearUndoRedoStacks()
        self.editor._skip_autocomplete_once = True
        self._set_cursor(0)

        self.editor.move_selected_lines(-1)

        self.assertEqual(self.editor.toPlainText(), 'alpha\nbeta')
        self.assertFalse(self.editor._skip_autocomplete_once)
        self.assertFalse(self.editor.document().isUndoAvailable())

    def test_moves_last_nonempty_line_across_trailing_empty_block(self):
        self.editor.setPlainText('alpha\nbeta\n')
        self._set_cursor(1)

        self.editor.move_selected_lines(1)

        self.assertEqual(self.editor.toPlainText(), 'alpha\n\nbeta')
        self.assertEqual(self.editor.textCursor().blockNumber(), 2)

    def test_large_document_change_is_limited_to_adjacent_lines(self):
        text = '\n'.join('line_{0:04d}'.format(line) for line in range(1000))
        self.editor.setPlainText(text)
        self._set_cursor(500)
        changes = []
        self.editor.document().contentsChange.connect(
            lambda position, removed, added: changes.append(
                (position, removed, added)
            )
        )

        self.editor.move_selected_lines(-1)

        self.assertTrue(changes)
        self.assertLess(
            max(max(removed, added) for _, removed, added in changes),
            100,
        )

    def test_keyboard_undo_and_redo_preserve_cursor_after_line_move(self):
        self.editor.setPlainText(
            '\n'.join('line_{0:04d}'.format(line) for line in range(20))
        )
        self.editor.document().clearUndoRedoStacks()
        self._set_cursor(10, 3)

        self.editor.move_selected_lines(-1)

        self.assertEqual(self.editor.textCursor().blockNumber(), 9)
        self.assertEqual(self.editor.textCursor().columnNumber(), 3)
        self._press_key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(self.editor.toPlainText().splitlines()[10], 'line_0010')
        self.assertEqual(self.editor.textCursor().blockNumber(), 10)
        self.assertEqual(self.editor.textCursor().columnNumber(), 3)
        self._press_key(Qt.Key_Y, Qt.ControlModifier)
        self.assertEqual(self.editor.toPlainText().splitlines()[9], 'line_0010')
        self.assertEqual(self.editor.textCursor().blockNumber(), 9)
        self.assertEqual(self.editor.textCursor().columnNumber(), 3)

    def test_keyboard_undo_and_redo_preserve_scroll_after_line_move(self):
        self.editor.resize(800, 260)
        self.editor.show()
        self.app.processEvents()
        self.editor.setPlainText(
            '\n'.join('line_{0:04d}'.format(line) for line in range(200))
        )
        self.editor.document().clearUndoRedoStacks()
        self.app.processEvents()
        scroll_bar = self.editor.verticalScrollBar()
        scroll_bar.setValue(20)
        self.app.processEvents()
        self._set_cursor(40, 3)
        scroll_bar.setValue(20)
        self.app.processEvents()

        self.editor.move_selected_lines(-1)
        scroll_bar.setValue(20)
        self.app.processEvents()
        self._press_key(Qt.Key_Z, Qt.ControlModifier)

        self.assertEqual(scroll_bar.value(), 20)
        self.assertEqual(self.editor.textCursor().blockNumber(), 40)

        scroll_bar.setValue(20)
        self.app.processEvents()
        self._press_key(Qt.Key_Y, Qt.ControlModifier)

        self.assertEqual(scroll_bar.value(), 20)
        self.assertEqual(self.editor.textCursor().blockNumber(), 39)

    def test_initial_horizontal_scroll_starts_at_zero_for_visible_cursor(self):
        self.editor.resize(240, 100)
        self.editor.setPlainText('short line\n' + ('x' * 500))
        self.editor.show()
        self.app.processEvents()
        self.editor.horizontalScrollBar().setValue(100)

        cursor = self.editor.textCursor()
        cursor.setPosition(0)
        self.editor.setTextCursor(cursor)
        self.editor.reset_horizontal_scroll_for_cursor()

        self.assertEqual(self.editor.horizontalScrollBar().value(), 0)

    def test_initial_horizontal_scroll_reveals_restored_cursor(self):
        self.editor.resize(240, 100)
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setPlainText('x' * 500)
        self.editor.show()
        self.app.processEvents()

        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.editor.setTextCursor(cursor)
        self.editor.reset_horizontal_scroll_for_cursor()

        self.assertGreater(self.editor.horizontalScrollBar().value(), 0)
        self.assertLessEqual(
            self.editor.cursorRect().right(),
            self.editor.viewport().width(),
        )

    def test_keyboard_shift_z_redo_preserves_cursor_after_line_move(self):
        self.editor.setPlainText('alpha\nbeta\ngamma')
        self.editor.document().clearUndoRedoStacks()
        self._set_cursor(1, 2)

        self.editor.move_selected_lines(1)
        self._press_key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(self.editor.textCursor().blockNumber(), 1)

        self._press_key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)

        self.assertEqual(self.editor.toPlainText(), 'alpha\ngamma\nbeta')
        self.assertEqual(self.editor.textCursor().blockNumber(), 2)
        self.assertEqual(self.editor.textCursor().columnNumber(), 2)

    def test_parse_text_skips_full_document_read_when_completion_is_not_needed(self):
        self.editor.completer = StubCompleter()
        self.editor._lint_timer = StubTimer()
        self.editor.setPlainText('alpha ')
        self._set_cursor(0, 6)

        self.editor._fail_on_to_plain_text = True
        self.editor.parseText()

        self.assertEqual(self.editor.completer.updated, 1)

    def test_parse_text_does_not_reschedule_linter(self):
        self.editor.completer = StubCompleter()
        self.editor.moveCompleter = lambda: None
        self.editor.p._presenter = StubPresenter()
        self.editor.file_path = 'script.py'
        self.editor.setPlainText('alpha')
        self._set_cursor(0, 5)
        self.editor._lint_timer = StubTimer()

        self.editor.parseText(force=True)

        self.assertEqual(self.editor._lint_timer.started, [])

    def test_text_change_cancels_autocomplete_and_schedules_lint(self):
        self.editor.autocomplete_timer = StubTimer()
        self.editor._lint_timer = StubTimer()

        self.editor._on_text_changed()

        self.assertEqual(self.editor.autocomplete_timer.started, [])
        self.assertEqual(self.editor.autocomplete_timer.stopped, 1)
        self.assertEqual(self.editor._lint_timer.started, [500])

    def test_undo_text_change_schedules_only_lint(self):
        self.editor.autocomplete_timer = StubTimer()
        self.editor._lint_timer = StubTimer()
        self.editor._is_undo_redo = True

        self.editor._on_text_changed()

        self.assertEqual(self.editor.autocomplete_timer.started, [])
        self.assertEqual(self.editor._lint_timer.started, [500])

    def test_text_change_skips_disabled_autocomplete_timer(self):
        self.editor.autocomplete_timer = StubTimer()
        self.editor._lint_timer = StubTimer()
        self.editor.p.autocomplete_act = StubAction(False)

        self.editor._on_text_changed()

        self.assertEqual(self.editor.autocomplete_timer.started, [])
        self.assertEqual(self.editor._lint_timer.started, [500])

    def test_text_change_skips_non_python_autocomplete_timer(self):
        self.editor.autocomplete_timer = StubTimer()
        self.editor._lint_timer = StubTimer()
        self.editor.p._presenter = StubPresenter()
        self.editor.file_path = 'template.html'

        self.editor._on_text_changed()

        self.assertEqual(self.editor.autocomplete_timer.started, [])
        self.assertEqual(self.editor._lint_timer.started, [500])

    def test_parse_text_skips_full_document_read_for_non_python_presenter(self):
        presenter = StubPresenter()
        self.editor.completer = StubCompleter()
        self.editor._lint_timer = StubTimer()
        self.editor.p._presenter = presenter
        self.editor.file_path = 'template.html'
        self.editor.setPlainText('alpha')
        self._set_cursor(0, 5)

        self.editor._fail_on_to_plain_text = True
        self.editor.parseText(force=True)

        self.assertEqual(self.editor.completer.updated, 1)
        self.assertEqual(presenter.autocomplete_calls, 0)

    def test_parse_text_allows_python_completion_extensions(self):
        self.editor.moveCompleter = lambda: None
        for extension in ('.pyw', '.pyx'):
            with self.subTest(extension=extension):
                presenter = StubPresenter()
                self.editor.completer = StubCompleter()
                self.editor._lint_timer = StubTimer()
                self.editor.p._presenter = presenter
                self.editor.file_path = 'module' + extension
                self.editor.setPlainText('alpha')
                self._set_cursor(0, 5)

                self.editor.parseText(force=True)

                self.assertEqual(presenter.autocomplete_calls, 1)

    def test_run_linter_skips_full_document_read_when_disabled(self):
        self.editor._lint_timer = StubTimer()
        self.editor.p.syntaxCheck_act = StubAction(False)
        self.editor.setPlainText('alpha')

        self.editor._fail_on_to_plain_text = True
        self.editor.runLinter()

        self.assertEqual(self.editor.syntax_errors, {})

    def test_run_linter_skips_full_document_read_for_non_python_presenter(self):
        presenter = StubPresenter()
        self.editor._lint_timer = StubTimer()
        self.editor.p._presenter = presenter
        self.editor.file_path = 'template.html'
        self.editor.setPlainText('alpha')

        self.editor._fail_on_to_plain_text = True
        self.editor.runLinter()

        self.assertEqual(self.editor.syntax_errors, {})
        self.assertEqual(presenter.lint_calls, 0)

    def test_run_linter_ignores_inactive_editor(self):
        presenter = StubPresenter()
        self.editor.p._presenter = presenter
        self.editor.p.tab = type(
            'TabStub',
            (),
            {'current': lambda _self: object()},
        )()
        self.editor.setPlainText('alpha')

        self.editor.runLinter()

        self.assertEqual(presenter.lint_calls, 0)

    def test_run_linter_reuses_result_until_document_changes(self):
        presenter = StubPresenter()
        self.editor.p._presenter = presenter
        self.editor.p.tab = type(
            'TabStub',
            (),
            {'current': lambda _self: self.editor},
        )()
        self.editor.setPlainText('alpha')

        self.editor.runLinter()
        self.editor.runLinter()
        self.assertEqual(presenter.lint_calls, 1)

        self.editor.setPlainText('beta')
        self.editor.runLinter()

        self.assertEqual(presenter.lint_calls, 2)

    def test_autocomplete_and_linter_share_document_text_cache(self):
        presenter = StubPresenter()
        self.editor.completer = StubCompleter()
        self.editor._lint_timer = StubTimer()
        self.editor.moveCompleter = lambda: None
        self.editor.p._presenter = presenter
        self.editor.setPlainText('alpha')
        self._set_cursor(0, 5)
        self.editor.to_plain_text_calls = 0

        self.editor.parseText(force=True)
        self.editor.runLinter()

        self.assertEqual(self.editor.to_plain_text_calls, 1)

        self.editor.setPlainText('beta')
        self._set_cursor(0, 4)
        self.editor.parseText(force=True)
        self.editor.runLinter()

        self.assertEqual(self.editor.to_plain_text_calls, 2)

    def test_char_before_cursor_reads_only_the_current_block(self):
        self.editor.setPlainText('first\nsecond:')
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.editor._fail_on_to_plain_text = True

        self.assertEqual(self.editor.charBeforeCursor(cursor), ':')

        cursor.movePosition(QTextCursor.StartOfBlock)
        self.assertEqual(self.editor.charBeforeCursor(cursor), '\n')

        cursor.movePosition(QTextCursor.Start)
        self.assertIsNone(self.editor.charBeforeCursor(cursor))

    def test_occurrence_selection_uses_loaded_action_state(self):
        self.editor._is_auto_selecting = False
        self.editor.p.highlightAllOccurrences_act = StubAction(False)
        self.editor.setPlainText('alpha alpha')
        cursor = self.editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, QTextCursor.KeepAnchor)
        self.editor.setTextCursor(cursor)
        original_read_settings = SettingsModel.read_settings

        def fail_read_settings(_model):
            raise AssertionError('settings should not be read')

        SettingsModel.read_settings = fail_read_settings
        try:
            self.editor.auto_select_all_occurrences()
        finally:
            SettingsModel.read_settings = original_read_settings

        self.assertFalse(self.editor.multi_cursor_manager.has_cursors())

    def test_occurrence_selection_is_debounced(self):
        self.editor._is_auto_selecting = False
        self.editor.p.highlightAllOccurrences_act = StubAction(True)
        self.editor.p.occurrencesCaseSensitive_act = StubAction(False)
        self.editor.setPlainText('alpha beta alpha')
        self._set_selection(0, 0, 0, 5)
        timer = StubTimer()
        self.editor._occurrence_selection_timer = timer

        self.editor.auto_select_all_occurrences()
        self.editor.auto_select_all_occurrences()
        self.editor.auto_select_all_occurrences()

        self.assertEqual(timer.started, [75, 75, 75])
        self.assertFalse(self.editor.multi_cursor_manager.has_cursors())

        self.editor._apply_auto_select_all_occurrences()

        self.assertEqual(len(self.editor.multi_cursor_manager.multi_cursors), 2)

    def test_manual_multi_select_cancels_pending_auto_selection(self):
        timer = StubTimer()
        self.editor._occurrence_selection_timer = timer
        callbacks = []

        self.editor._run_manual_multi_select(
            lambda: callbacks.append(True)
        )

        self.assertEqual(timer.stopped, 1)
        self.assertEqual(callbacks, [True])

    def test_select_all_occurrences_reuses_matching_cursor_cache(self):
        self.editor._is_auto_selecting = True
        self.editor.p.occurrencesCaseSensitive_act = StubAction(False)
        self.editor.setPlainText('alpha beta alpha')
        self._set_selection(0, 0, 0, 5)
        manager = self.editor.multi_cursor_manager
        refreshes = []
        self.editor.highlight_current_line = lambda: refreshes.append(True)

        manager.select_all_occurrences()
        first_cursors = manager.multi_cursors
        manager.select_all_occurrences()

        self.assertIs(manager.multi_cursors, first_cursors)
        self.assertEqual(len(manager.multi_cursors), 2)
        self.assertEqual(len(refreshes), 1)

    def test_extra_selection_cache_invalidates_when_cursors_clear(self):
        self.editor._is_auto_selecting = True
        self.editor.p.occurrencesCaseSensitive_act = StubAction(False)
        self.editor.setPlainText('alpha beta alpha')
        self._set_selection(0, 0, 0, 5)
        manager = self.editor.multi_cursor_manager
        manager.select_all_occurrences()

        first_selections = manager.get_extra_selections()
        self.assertIs(manager.get_extra_selections(), first_selections)

        manager.clear()
        empty_selections = manager.get_extra_selections()

        self.assertIsNot(empty_selections, first_selections)
        self.assertEqual(empty_selections, [])

    def test_extra_selection_cache_invalidates_after_cursor_move(self):
        self.editor._is_auto_selecting = True
        self.editor.p.occurrencesCaseSensitive_act = StubAction(False)
        self.editor.setPlainText('alpha beta alpha')
        self._set_selection(0, 0, 0, 5)
        manager = self.editor.multi_cursor_manager
        manager.select_all_occurrences()
        first_selections = manager.get_extra_selections()

        manager.multi_cursors[0].movePosition(QTextCursor.Right)
        manager.deduplicate_and_sort_cursors()
        moved_selections = manager.get_extra_selections()

        self.assertIsNot(moved_selections, first_selections)

    def test_occurrence_cache_invalidates_when_document_changes(self):
        self.editor._is_auto_selecting = True
        self.editor.p.occurrencesCaseSensitive_act = StubAction(False)
        self.editor.setPlainText('alpha beta')
        self._set_selection(0, 0, 0, 5)
        manager = self.editor.multi_cursor_manager
        manager.select_all_occurrences()
        first_cursors = manager.multi_cursors

        self.editor.setPlainText('alpha beta alpha')
        self._set_selection(0, 0, 0, 5)
        manager.select_all_occurrences()

        self.assertIsNot(manager.multi_cursors, first_cursors)
        self.assertEqual(len(manager.multi_cursors), 2)

    def test_occurrence_cache_respects_case_sensitive_action(self):
        self.editor._is_auto_selecting = True
        action = StubAction(False)
        self.editor.p.occurrencesCaseSensitive_act = action
        self.editor.setPlainText('Alpha alpha')
        self._set_selection(0, 0, 0, 5)
        manager = self.editor.multi_cursor_manager

        manager.select_all_occurrences()
        self.assertEqual(len(manager.multi_cursors), 2)

        action._checked = True
        manager.select_all_occurrences()
        self.assertEqual(len(manager.multi_cursors), 1)

    def test_select_next_visible_occurrence_preserves_vertical_scroll(self):
        lines = [f'line {line}' for line in range(100)]
        lines[35] = 'target first'
        lines[37] = 'target second'
        self.editor.resize(700, 500)
        self.editor.setPlainText('\n'.join(lines))
        self.editor.show()
        self.app.processEvents()
        self.editor.verticalScrollBar().setValue(25)
        self._set_selection(35, 0, 35, 6)
        self.app.processEvents()
        scroll_before = self.editor.verticalScrollBar().value()

        self.editor.multi_cursor_manager.select_next_occurrence()
        self.app.processEvents()

        self.assertEqual(self.editor.textCursor().blockNumber(), 37)
        self.assertEqual(
            self.editor.verticalScrollBar().value(),
            scroll_before,
        )

    def test_select_next_hidden_occurrence_scrolls_into_view(self):
        lines = [f'line {line}' for line in range(100)]
        lines[5] = 'target first'
        lines[90] = 'target second'
        self.editor.resize(700, 300)
        self.editor.setPlainText('\n'.join(lines))
        self.editor.show()
        self.app.processEvents()
        self.editor.verticalScrollBar().setValue(0)
        self._set_selection(5, 0, 5, 6)
        self.app.processEvents()
        scroll_before = self.editor.verticalScrollBar().value()

        self.editor.multi_cursor_manager.select_next_occurrence()
        self.app.processEvents()

        self.assertEqual(self.editor.textCursor().blockNumber(), 90)
        self.assertGreater(
            self.editor.verticalScrollBar().value(),
            scroll_before,
        )

    def test_next_selection_preserves_scroll_when_target_is_visible(self):
        lines = [f'line {line}' for line in range(100)]
        self.editor.resize(700, 500)
        self.editor.setPlainText('\n'.join(lines))
        self.editor.show()
        self.app.processEvents()
        self.editor.verticalScrollBar().setValue(25)
        self._set_cursor(35)
        manager = self.editor.multi_cursor_manager
        current = QTextCursor(self.editor.textCursor())
        target = QTextCursor(current)
        target.setPosition(
            self.editor.document().findBlockByNumber(37).position()
        )
        manager.multi_cursors = [current, target]
        scroll_before = self.editor.verticalScrollBar().value()

        manager.next_selection()
        self.app.processEvents()

        self.assertEqual(self.editor.textCursor().blockNumber(), 37)
        self.assertEqual(
            self.editor.verticalScrollBar().value(),
            scroll_before,
        )

    def test_previous_selection_preserves_scroll_when_target_is_visible(self):
        lines = [f'line {line}' for line in range(100)]
        self.editor.resize(700, 500)
        self.editor.setPlainText('\n'.join(lines))
        self.editor.show()
        self.app.processEvents()
        self.editor.verticalScrollBar().setValue(25)
        self._set_cursor(37)
        manager = self.editor.multi_cursor_manager
        current = QTextCursor(self.editor.textCursor())
        target = QTextCursor(current)
        target.setPosition(
            self.editor.document().findBlockByNumber(35).position()
        )
        manager.multi_cursors = [target, current]
        scroll_before = self.editor.verticalScrollBar().value()

        manager.previous_selection()
        self.app.processEvents()

        self.assertEqual(self.editor.textCursor().blockNumber(), 35)
        self.assertEqual(
            self.editor.verticalScrollBar().value(),
            scroll_before,
        )

    def test_next_selection_scrolls_when_target_is_hidden(self):
        lines = [f'line {line}' for line in range(100)]
        self.editor.resize(700, 300)
        self.editor.setPlainText('\n'.join(lines))
        self.editor.show()
        self.app.processEvents()
        self.editor.verticalScrollBar().setValue(0)
        self._set_cursor(5)
        manager = self.editor.multi_cursor_manager
        current = QTextCursor(self.editor.textCursor())
        target = QTextCursor(current)
        target.setPosition(
            self.editor.document().findBlockByNumber(90).position()
        )
        manager.multi_cursors = [current, target]
        scroll_before = self.editor.verticalScrollBar().value()

        manager.next_selection()
        self.app.processEvents()

        self.assertEqual(self.editor.textCursor().blockNumber(), 90)
        self.assertGreater(
            self.editor.verticalScrollBar().value(),
            scroll_before,
        )

    def test_highlight_skips_unchanged_visual_state(self):
        editor = HighlightEditor()
        try:
            editor.setPlainText('alpha beta')
            editor.highlight_current_line()
            first_updates = editor.highlight_updates

            editor.highlight_current_line()
            self.assertEqual(editor.highlight_updates, first_updates)

            cursor = editor.textCursor()
            cursor.movePosition(QTextCursor.Right)
            editor.multi_cursor_manager.add_cursor_at(cursor)
            editor.highlight_current_line()
            self.assertEqual(editor.highlight_updates, first_updates + 1)
        finally:
            editor.deleteLater()

    def test_highlight_current_line_covers_each_wrapped_visual_row(self):
        editor = HighlightEditor()
        try:
            line = 'prefix ' + ('wrapped segment ' * 12).rstrip()
            editor.resize(240, 120)
            editor.setLineWrapMode(QPlainTextEdit.WidgetWidth)
            editor.setPlainText('before\n{0}\nafter'.format(line))
            editor.show()
            self.app.processEvents()

            block = editor.document().findBlockByNumber(1)
            cursor = editor.textCursor()
            cursor.setPosition(block.position() + len('prefix wrapped segment'))
            editor.setTextCursor(cursor)
            editor.highlight_current_line()

            visual_line_count = block.layout().lineCount()
            highlight_selections = editor.last_extra_selections[
                :visual_line_count
            ]
            self.assertGreater(visual_line_count, 1)
            self.assertEqual(len(highlight_selections), visual_line_count)
            self.assertEqual(
                [
                    selection.cursor.position() - block.position()
                    for selection in highlight_selections
                ],
                [
                    block.layout().lineAt(index).textStart()
                    for index in range(visual_line_count)
                ],
            )
            self.assertFalse(
                any(selection.cursor.hasSelection() for selection in highlight_selections)
            )
            self.assertTrue(
                all(
                    selection.format.property(QTextFormat.FullWidthSelection)
                    for selection in highlight_selections
                )
            )
        finally:
            editor.deleteLater()

    def test_add_quotes_reads_only_current_block_for_plain_word(self):
        self.editor.setPlainText('alpha beta')
        self._set_cursor(0, 2)
        self.editor._fail_on_to_plain_text = True

        self.editor.addQuotesSelected()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '"alpha" beta',
        )

    def test_add_quotes_selects_quoted_text_from_current_block(self):
        self.editor.setPlainText('value = "alpha beta"')
        self._set_cursor(0, 12)
        self.editor._fail_on_to_plain_text = True

        self.editor.addQuotesSelected()

        self.assertEqual(
            self.editor.textCursor().selectedText(),
            'alpha beta',
        )

    def test_add_quotes_scans_document_for_multiline_string(self):
        self.editor.setPlainText('"""alpha\nbeta\ngamma"""')
        first_block = self.editor.document().firstBlock()
        first_block.setUserState(2)
        first_block.next().setUserState(2)
        self._set_cursor(1, 2)

        self.editor.addQuotesSelected()

        self.assertEqual(
            self.editor.textCursor().selectedText(),
            'alpha\u2029beta\u2029gamma',
        )

    def test_comment_selection_preserves_forward_selection(self):
        self.editor.setPlainText('alpha\n  beta\ngamma')
        self._set_selection(0, 0, 1, 6)

        self.editor.commentSelected()

        cursor = self.editor.textCursor()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '# alpha\n#   beta\ngamma',
        )
        self.assertEqual((cursor.anchor(), cursor.position()), (0, 16))
        self.assertEqual(cursor.selectedText(), '# alpha\u2029#   beta')

    def test_comment_selection_preserves_reversed_selection(self):
        self.editor.setPlainText('alpha\n  beta\ngamma')
        self._set_selection(1, 6, 0, 0)

        self.editor.commentSelected()

        cursor = self.editor.textCursor()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '# alpha\n#   beta\ngamma',
        )
        self.assertEqual((cursor.anchor(), cursor.position()), (16, 0))
        self.assertEqual(cursor.selectedText(), '# alpha\u2029#   beta')

    def test_comment_current_line_preserves_cursor_column(self):
        self.editor.setPlainText('alpha\n  beta\ngamma')
        self._set_cursor(1, 2)

        self.editor.commentSelected()

        cursor = self.editor.textCursor()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'alpha\n#   beta\ngamma',
        )
        self.assertEqual((cursor.anchor(), cursor.position()), (10, 10))

    def test_comment_applies_to_all_multi_cursor_lines(self):
        self.editor.setPlainText('alpha\nbeta\ngamma')
        self._set_multi_cursors((0, 1), (2, 2))

        self.editor.commentSelected()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '# alpha\nbeta\n# gamma',
        )
        self.assertEqual(
            [
                (cursor.blockNumber(), cursor.columnNumber())
                for cursor in self.editor.multi_cursor_manager.multi_cursors
            ],
            [(0, 3), (2, 4)],
        )

        self.editor.commentSelected()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'alpha\nbeta\ngamma',
        )

    def test_copy_selected_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)

        self.editor.copy()

        self.assertEqual(QApplication.clipboard().text(), 'one\nthree')
        self.assertEqual(len(self.editor.multi_cursor_manager.multi_cursors), 2)

    def test_context_menu_copy_selected_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)
        menu = self.editor.createStandardContextMenu()
        copy_action = next(
            action
            for action in menu.actions()
            if action.text().replace('&', '').split('\t')[0] == 'Copy'
        )

        copy_action.trigger()

        self.assertEqual(QApplication.clipboard().text(), 'one\nthree')

    def test_ctrl_c_copies_selected_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)

        self._press_key(Qt.Key_C, Qt.ControlModifier)

        self.assertEqual(QApplication.clipboard().text(), 'one\nthree')

    def test_right_click_preserves_manual_multi_cursor_selections(self):
        self.editor.completer = StubCompleter()
        self.editor.resize(500, 300)
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)
        self.editor.show()
        self.app.processEvents()

        event = QMouseEvent(
            QEvent.MouseButtonPress,
            QPointF(self.editor.cursorRect().center()),
            Qt.RightButton,
            Qt.RightButton,
            Qt.NoModifier,
        )
        self.editor.mousePressEvent(event)

        self.assertEqual(len(self.editor.multi_cursor_manager.multi_cursors), 2)

    def test_automatic_occurrences_use_single_cursor_copy(self):
        self._select_automatic_occurrences('alpha beta alpha', 0, 5)
        manager = self.editor.multi_cursor_manager

        self.editor.copy()

        self.assertTrue(manager.is_auto_populated)
        self.assertEqual(QApplication.clipboard().text(), 'alpha')

    def test_automatic_occurrences_use_single_cursor_typing(self):
        self._select_automatic_occurrences('alpha beta alpha', 0, 5)
        event = QKeyEvent(
            QEvent.KeyPress,
            Qt.Key_X,
            Qt.NoModifier,
            'x',
        )

        self.editor.keyPressEvent(event)

        self.assertEqual(QPlainTextEdit.toPlainText(self.editor), 'x beta alpha')

    def test_automatic_occurrences_use_single_cursor_edit_actions(self):
        source = 'target\nmiddle\ntarget\nend'
        cases = (
            (self.editor.duplicate, 'targettarget\nmiddle\ntarget\nend'),
            (self.editor.deleteLine, 'middle\ntarget\nend'),
            (self.editor.commentSelected, '# target\nmiddle\ntarget\nend'),
            (self.editor.move_line_down, 'middle\ntarget\ntarget\nend'),
            (self.editor.addQuotesSelected, '"target"\nmiddle\ntarget\nend'),
            (self.editor.fStringSelected, 'f"{target}"\nmiddle\ntarget\nend'),
        )
        for action, expected in cases:
            self.editor.multi_cursor_manager.clear()
            self._select_automatic_occurrences(source, 0, 6)

            action()

            self.assertEqual(QPlainTextEdit.toPlainText(self.editor), expected)

    def test_select_line_ignores_automatic_occurrences(self):
        self._select_automatic_occurrences(
            'target\nmiddle\ntarget',
            0,
            6,
        )

        self.editor.select_line()

        self.assertFalse(self.editor.multi_cursor_manager.has_cursors())
        self.assertEqual(self.editor.textCursor().selectedText(), 'target')

    def test_cut_selected_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)

        self.editor.cut()

        self.assertEqual(QApplication.clipboard().text(), 'one\nthree')
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\ntwo\nfour',
        )

        self.editor.paste()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\none\ntwo\nthree\nfour',
        )

    def test_paste_replaces_each_multi_cursor_selection(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)
        QApplication.clipboard().setText('replacement')

        self.editor.paste()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\nreplacement\ntwo\nreplacement\nfour',
        )

    def test_duplicate_selected_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)

        self.editor.duplicate()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\none\none\ntwo\nthree\nthree\nfour',
        )
        self.assertEqual(
            [
                cursor.blockNumber()
                for cursor in self.editor.multi_cursor_manager.multi_cursors
            ],
            [2, 5],
        )

    def test_delete_selected_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)

        self.editor.deleteLine()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\ntwo\nfour',
        )

    def test_delete_first_and_last_multi_cursor_lines(self):
        self.editor.setPlainText('zero\none\ntwo')
        self._select_multi_lines(0, 2)

        self.editor.deleteLine()

        self.assertEqual(QPlainTextEdit.toPlainText(self.editor), 'one')

    def test_delete_all_multi_cursor_lines_leaves_empty_document(self):
        self.editor.setPlainText('zero\none')
        self._select_multi_lines(0, 1)

        self.editor.deleteLine()

        self.assertEqual(QPlainTextEdit.toPlainText(self.editor), '')

    def test_text_transform_actions_apply_to_each_multi_cursor_selection(self):
        self.editor.setPlainText('alpha\nbeta\ngamma')
        self._select_multi_lines(0, 2)

        self.editor.addQuotesSelected()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '"alpha"\nbeta\n"gamma"',
        )

        self.editor.setPlainText('alpha\nbeta\ngamma')
        self._select_multi_lines(0, 2)
        self.editor.fStringSelected()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'f"{alpha}"\nbeta\nf"{gamma}"',
        )

    def test_move_multi_cursor_lines_independently(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self.editor.document().clearUndoRedoStacks()
        self._select_multi_lines(1, 3)

        self.editor.move_line_up()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'one\nzero\nthree\ntwo\nfour',
        )
        self.assertEqual(
            [
                cursor.blockNumber()
                for cursor in self.editor.multi_cursor_manager.multi_cursors
            ],
            [0, 2],
        )

        self.editor.undo()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\none\ntwo\nthree\nfour',
        )

    def test_move_multi_cursor_lines_down_independently(self):
        self.editor.setPlainText('zero\none\ntwo\nthree\nfour')
        self._select_multi_lines(1, 3)

        self.editor.move_line_down()

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\ntwo\none\nfour\nthree',
        )
        self.assertEqual(
            [
                cursor.blockNumber()
                for cursor in self.editor.multi_cursor_manager.multi_cursors
            ],
            [2, 4],
        )

    def test_multi_cursor_line_edits_are_single_undo_operations(self):
        source = 'zero\none\ntwo\nthree\nfour'
        actions = (
            self.editor.duplicate,
            self.editor.deleteLine,
            self.editor.cut,
        )
        for action in actions:
            self.editor.multi_cursor_manager.clear()
            self.editor.setPlainText(source)
            self.editor.document().clearUndoRedoStacks()
            self._select_multi_lines(1, 3)

            action()
            self.editor.undo()

            self.assertEqual(
                QPlainTextEdit.toPlainText(self.editor),
                source,
            )
            self.assertFalse(self.editor.document().isUndoAvailable())

    def test_indent_selection_is_a_single_undo_operation(self):
        self.editor.setPlainText('alpha\n  beta\ngamma')
        self.editor.document().clearUndoRedoStacks()
        self._set_selection(0, 2, 1, 3)

        self.editor.moveSelected(True)

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '    alpha\n      beta\ngamma',
        )
        self.editor.undo()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'alpha\n  beta\ngamma',
        )
        self.assertFalse(self.editor.document().isUndoAvailable())

    def test_indent_preserves_reversed_selection(self):
        self.editor.setPlainText('alpha\n  beta\ngamma')
        self._set_selection(1, 3, 0, 2)

        self.editor.moveSelected(True)

        cursor = self.editor.textCursor()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '    alpha\n      beta\ngamma',
        )
        self.assertEqual((cursor.anchor(), cursor.position()), (20, 0))
        self.assertEqual(
            cursor.selectedText(),
            '    alpha\u2029      beta',
        )

    def test_outdent_selection_is_a_single_undo_operation(self):
        self.editor.setPlainText('    alpha\n      beta\ngamma')
        self.editor.document().clearUndoRedoStacks()
        self._set_selection(0, 0, 1, 10)

        self.editor.moveSelected(False)

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'alpha\n  beta\ngamma',
        )
        self.editor.undo()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            '    alpha\n      beta\ngamma',
        )
        self.assertFalse(self.editor.document().isUndoAvailable())

    def test_outdent_current_line_preserves_cursor_without_selection(self):
        self.editor.setPlainText('zero\n    alpha\nomega')
        self._set_cursor(1, 6)

        self.editor._outdent_current_line()

        cursor = self.editor.textCursor()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'zero\nalpha\nomega',
        )
        self.assertFalse(cursor.hasSelection())
        self.assertEqual(cursor.blockNumber(), 1)
        self.assertEqual(cursor.columnNumber(), 2)

    def test_outdent_preserves_tabs_inside_line_content(self):
        result = self.editor.removeTabs(
            '    left\tright\n'
            '\talpha\n'
            '  beta\n'
            '      gamma'
        )

        self.assertEqual(
            result,
            'left\tright\n'
            'alpha\n'
            'beta\n'
            '  gamma',
        )

    def test_recompute_folding_regions_handles_nested_blocks(self):
        self.editor.setPlainText(
            'def main():\n'
            '    if value:\n'
            '        run()\n'
            '    done()\n'
            '\n'
            'after()'
        )

        self.editor.recompute_folding_regions()

        self.assertEqual(
            self.editor.folding_regions,
            {
                0: (1, 3),
                1: (2, 2),
            },
        )

    def test_finds_innermost_folding_region_for_line(self):
        self.editor.setPlainText(
            'def main():\n'
            '    if value:\n'
            '        run()\n'
            '    done()\n'
            'after()'
        )
        self.editor.recompute_folding_regions()

        self.assertEqual(self.editor._fold_region_for_line(2), 1)
        self.assertEqual(self.editor._fold_region_for_line(3), 0)
        self.assertEqual(self.editor._fold_region_for_line(4), -1)

    def test_get_folded_blocks_uses_document_order(self):
        self.editor.setPlainText('zero\none\ntwo\nthree')
        for line in (1, 3):
            block = self.editor.document().findBlockByNumber(line)
            data = BlockUserData()
            data.folded = True
            block.setUserData(data)

        self.assertEqual(self.editor.get_folded_blocks(), '1,3')

    def test_recompute_folding_regions_keeps_two_trailing_empty_lines_visible(self):
        self.editor.setPlainText(
            'def main():\n'
            '    run()\n'
            '\n'
            '\n'
            'after()'
        )

        self.editor.recompute_folding_regions()

        self.assertEqual(self.editor.folding_regions, {0: (1, 1)})

    def test_folding_recompute_ignores_non_structural_text_change(self):
        self.editor.setPlainText('root\n    child\nother')
        self.editor.recompute_folding_regions()
        self.editor.folding_timer = StubTimer()
        self.editor.document().contentsChange.connect(
            self.editor._on_folding_contents_change
        )
        block = self.editor.document().findBlockByNumber(1)
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + 6)
        cursor.insertText('x')

        self.assertEqual(self.editor.folding_timer.started, [])

    def test_folding_recompute_is_scheduled_for_indentation_change(self):
        self.editor.setPlainText('root\n    child\nother')
        self.editor.recompute_folding_regions()
        self.editor.folding_timer = StubTimer()
        self.editor.document().contentsChange.connect(
            self.editor._on_folding_contents_change
        )
        block = self.editor.document().findBlockByNumber(1)
        cursor = QTextCursor(block)
        cursor.insertText(' ')

        self.assertEqual(self.editor.folding_timer.started, [200])

    def test_folding_recompute_is_scheduled_for_block_count_change(self):
        self.editor.setPlainText('root\n    child\nother')
        self.editor.recompute_folding_regions()
        self.editor.folding_timer = StubTimer()
        self.editor.document().contentsChange.connect(
            self.editor._on_folding_contents_change
        )
        block = self.editor.document().findBlockByNumber(1)
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.EndOfBlock)
        cursor.insertBlock()

        self.assertEqual(self.editor.folding_timer.started, [200])

    def test_folding_timer_skips_visibility_pass_without_active_folds(self):
        self.editor.setPlainText('root\n    child\nother')
        visibility_updates = []
        self.editor.apply_folding_visibility = lambda: visibility_updates.append(True)

        self.editor.on_folding_timer_timeout()

        self.assertEqual(visibility_updates, [])

    def test_folding_timer_applies_visibility_for_active_fold(self):
        self.editor.setPlainText('root\n    child\nother')
        data = BlockUserData()
        data.folded = True
        self.editor.document().firstBlock().setUserData(data)
        visibility_updates = []
        self.editor.apply_folding_visibility = lambda: visibility_updates.append(True)

        self.editor.on_folding_timer_timeout()

        self.assertEqual(visibility_updates, [True])

    def test_apply_folding_visibility_hides_region_and_restores_it(self):
        self.editor.setPlainText(
            'def main():\n'
            '    if value:\n'
            '        run()\n'
            '    done()\n'
            'after()'
        )
        self.editor.recompute_folding_regions()
        folded_block = self.editor.document().firstBlock()
        data = BlockUserData()
        data.folded = True
        folded_block.setUserData(data)

        cursor = self.editor.textCursor()
        cursor.setPosition(
            self.editor.document().findBlockByNumber(2).position()
        )
        self.editor.setTextCursor(cursor)
        self.editor.apply_folding_visibility()

        self.assertEqual(self.editor.textCursor().blockNumber(), 0)
        self.assertTrue(folded_block.isVisible())
        self.assertFalse(
            self.editor.document().findBlockByNumber(1).isVisible()
        )
        self.assertFalse(
            self.editor.document().findBlockByNumber(3).isVisible()
        )
        self.assertTrue(
            self.editor.document().findBlockByNumber(4).isVisible()
        )

        data.folded = False
        self.editor.apply_folding_visibility()

        block = self.editor.document().firstBlock()
        while block.isValid():
            self.assertTrue(block.isVisible())
            block = block.next()


if __name__ == '__main__':
    unittest.main()
