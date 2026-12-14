import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.vendor import Qt as qt
from multi_script_editor.vendor.Qt.QtCore import QEventLoop, QMimeData, QTimer, Qt
from multi_script_editor.vendor.Qt.QtGui import QInputMethodEvent, QTextCursor
from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.core.autocomplete_provider import CompletionItem
from multi_script_editor.scriptEditor import scriptEditorClass

QTest = importlib.import_module(qt.__binding__ + '.QtTest').QTest


def wait_for_events():
    loop = QEventLoop()
    QTimer.singleShot(350, loop.quit)
    loop.exec_()


class ClipboardAutocompleteTests(unittest.TestCase):
    def test_navigation_selection_and_structural_edits_do_not_complete(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            window = scriptEditorClass(settings_dir=folder)
            window.show()
            window.activateWindow()
            if hasattr(app, 'setActiveWindow'):
                app.setActiveWindow(window)
            edit = window.tab.current()
            window.autocomplete_act.setChecked(True)
            window.highlightAllOccurrences_act.setChecked(False)
            wait_for_events()
            try:
                operations = (
                    'navigate', 'select', 'multi', 'select_all_occurrences',
                    'tab', 'outdent', 'indent_selection', 'outdent_selection',
                    'enter', 'backspace', 'delete', 'duplicate', 'comment',
                    'move_line', 'undo', 'replace', 'mouse',
                )
                for operation in operations:
                    with self.subTest(operation=operation):
                        edit._cancel_pending_autocomplete()
                        edit.multi_cursor_manager.clear()
                        edit.setPlainText('import os\nos.pa\n    pr')
                        cursor = edit.textCursor()
                        cursor.movePosition(QTextCursor.End)
                        edit.setTextCursor(cursor)
                        edit.setFocus()
                        with patch.object(window._presenter, 'request_autocomplete', return_value=[]) as request:
                            QTest.keyClicks(edit, 'i')
                            self.assertTrue(edit.autocomplete_timer.isActive())
                            if operation == 'navigate':
                                QTest.keyClick(edit, Qt.Key_Up)
                                QTest.keyClick(edit, Qt.Key_End)
                            elif operation == 'select':
                                cursor.setPosition(len('import os\n'))
                                cursor.setPosition(len('import os\nos.pa'), QTextCursor.KeepAnchor)
                                edit.setTextCursor(cursor)
                            elif operation == 'multi':
                                cursor.setPosition(len('import os\nos.pa'))
                                edit.multi_cursor_manager.add_cursor_at(cursor)
                                edit.parseText()
                            elif operation == 'select_all_occurrences':
                                edit.select_all_occurrences()
                            elif operation in ('indent_selection', 'outdent_selection'):
                                cursor = edit.textCursor()
                                cursor.select(QTextCursor.LineUnderCursor)
                                edit.setTextCursor(cursor)
                                QTest.keyClick(edit, Qt.Key_Tab if operation == 'indent_selection' else Qt.Key_Backtab)
                            elif operation in ('tab', 'outdent', 'enter', 'backspace', 'delete'):
                                key = {'tab': Qt.Key_Tab, 'outdent': Qt.Key_Backtab,
                                       'enter': Qt.Key_Return, 'backspace': Qt.Key_Backspace,
                                       'delete': Qt.Key_Delete}[operation]
                                if operation == 'delete':
                                    cursor = edit.textCursor()
                                    cursor.movePosition(QTextCursor.PreviousCharacter)
                                    edit.setTextCursor(cursor)
                                QTest.keyClick(edit, key)
                            elif operation == 'duplicate':
                                edit.duplicate()
                            elif operation == 'comment':
                                edit.commentSelected()
                            elif operation == 'move_line':
                                edit.move_line_up()
                            elif operation == 'undo':
                                edit.undo()
                            elif operation == 'replace':
                                edit.insertPlainText('nt')
                            elif operation == 'mouse':
                                QTest.mouseClick(edit.viewport(), Qt.LeftButton, Qt.NoModifier, edit.cursorRect().center())
                            self.assertFalse(edit.autocomplete_timer.isActive())
                            wait_for_events()
                            request.assert_not_called()
                            self.assertFalse(edit.completer.isVisible())
                            edit.multi_cursor_manager.clear()
                            if operation == 'comment':
                                edit.commentSelected()
                            cursor = edit.textCursor()
                            cursor.clearSelection()
                            cursor.movePosition(QTextCursor.End)
                            edit.setTextCursor(cursor)
                            QTest.keyClicks(edit, 'a')
                            wait_for_events()
                            request.assert_called_once()
                for text in ('i', '.', '_', 'ime'):
                    with self.subTest(typing=text):
                        edit._cancel_pending_autocomplete()
                        edit.multi_cursor_manager.clear()
                        edit.setPlainText('pr')
                        cursor = edit.textCursor()
                        cursor.movePosition(QTextCursor.End)
                        edit.setTextCursor(cursor)
                        window.activateWindow()
                        edit.setFocus()
                        items = [CompletionItem('print', 'nt', 'function', prefix_length=3)]
                        with patch.object(window._presenter, 'request_autocomplete', return_value=items) as request:
                            if text == 'ime':
                                event = QInputMethodEvent()
                                event.setCommitString('i')
                                app.sendEvent(edit, event)
                            else:
                                QTest.keyClicks(edit, text)
                            wait_for_events()
                            request.assert_called_once()
                            self.assertTrue(edit.completer.isVisible())
                            QTest.keyClick(edit, Qt.Key_Down)
                            QTest.keyClick(edit.completer, Qt.Key_Return)
                            wait_for_events()
                            request.assert_called_once()
                            self.assertFalse(edit.completer.isVisible())
                            if text in ('i', 'ime'):
                                self.assertEqual(edit.toPlainText(), 'print()')
                edit.multi_cursor_manager.clear()
                edit.setPlainText('os.')
                cursor = edit.textCursor()
                cursor.movePosition(QTextCursor.End)
                edit.setTextCursor(cursor)
                with patch.object(window._presenter, 'request_autocomplete', return_value=[]) as request:
                    edit.parseText(force=True)
                    request.assert_called_once()
            finally:
                window.close()
                window.saveSession = lambda *args, **kwargs: None
                window.deleteLater()
                app.processEvents()

    def test_clipboard_cancels_without_rearming_and_typing_recovers(self):
        app = QApplication.instance() or QApplication([])
        previous_text = app.clipboard().text()
        try:
            with tempfile.TemporaryDirectory() as folder:
                window = scriptEditorClass(settings_dir=folder)
                window.show()
                window.activateWindow()
                edit = window.tab.current()
                window.autocomplete_act.setChecked(True)
                wait_for_events()
                try:
                    for operation in ('copy', 'cut', 'paste', 'mime'):
                        with self.subTest(operation=operation):
                            edit.blockSignals(True)
                            edit.setPlainText('priXYZ')
                            edit.blockSignals(False)
                            cursor = edit.textCursor()
                            cursor.setPosition(3)
                            cursor.setPosition(6, QTextCursor.KeepAnchor)
                            edit.setTextCursor(cursor)
                            edit._suppress_autocomplete = False
                            app.clipboard().setText('nt')
                            window.activateWindow()
                            edit.setFocus()
                            edit.completer.updateCompleteList([
                                CompletionItem('print', 'nt', 'function')])
                            app.processEvents()
                            self.assertTrue(edit.completer.isVisible())
                            edit.autocomplete_timer.start(200)
                            with patch.object(window._presenter, 'request_autocomplete', return_value=[]) as request:
                                if operation == 'mime':
                                    mime = QMimeData()
                                    mime.setText('nt')
                                    edit.insertFromMimeData(mime)
                                else:
                                    getattr(edit, operation)()
                                self.assertFalse(edit.autocomplete_timer.isActive())
                                self.assertFalse(edit.completer.isVisible())
                                wait_for_events()
                                request.assert_not_called()
                                edit.multi_cursor_manager.clear()
                                cursor = edit.textCursor()
                                cursor.clearSelection()
                                edit.setTextCursor(cursor)
                                edit.setFocus()
                                QTest.keyClicks(edit, 'a')
                                self.assertTrue(edit.autocomplete_timer.isActive())
                                wait_for_events()
                                request.assert_called_once()
                finally:
                    window.close()
                    window.saveSession = lambda *args, **kwargs: None
                    window.deleteLater()
                    app.processEvents()
        finally:
            app.clipboard().setText(previous_text)


if __name__ == '__main__':
    unittest.main()
