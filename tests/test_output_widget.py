import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtGui import QTextCursor  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication  # noqa: E402
from multi_script_editor.widgets.outputWidget import outputClass  # noqa: E402


class StubAction:
    def __init__(self, checked):
        self.checked = checked

    def isChecked(self):
        return self.checked


class StubTimer:
    def __init__(self):
        self.started = []

    def start(self, interval):
        self.started.append(interval)


class OutputHighlightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.output = outputClass()
        self.output.highlightAllOccurrences_act = StubAction(True)

    def tearDown(self):
        self.output.deleteLater()
        self.app.processEvents()

    def test_reuses_highlights_for_same_word_and_document_revision(self):
        self.output.setPlainText('alpha beta alpha')
        self.output.highlight_word('alpha')
        first_selections = self.output.extraSelections()
        first_cache = self.output._highlight_word_cache

        self.output.highlight_word('alpha')

        self.assertEqual(self.output._highlight_word_cache, first_cache)
        self.assertEqual(len(first_selections), 2)
        self.assertEqual(len(self.output.extraSelections()), 2)

    def test_document_change_invalidates_highlight_cache(self):
        self.output.setPlainText('alpha beta')
        self.output.highlight_word('alpha')
        first_revision = self.output._highlight_word_cache[1]

        self.output.appendPlainText('alpha')
        self.output.highlight_word('alpha')

        self.assertNotEqual(
            self.output._highlight_word_cache[1],
            first_revision,
        )
        self.assertEqual(len(self.output.extraSelections()), 2)

    def test_disabled_highlighting_clears_existing_selections(self):
        self.output.setPlainText('alpha beta alpha')
        self.output.highlight_word('alpha')
        self.output.highlightAllOccurrences_act.checked = False

        self.output.highlight_word('alpha')

        self.assertEqual(self.output.extraSelections(), [])

    def test_selection_highlighting_is_debounced(self):
        timer = StubTimer()
        self.output._selection_highlight_timer = timer
        calls = []
        self.output.highlight_word = calls.append
        self.output.setPlainText('alpha beta')
        cursor = self.output.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, QTextCursor.KeepAnchor)
        self.output.setTextCursor(cursor)

        self.output._on_selection_changed()
        self.output._on_selection_changed()

        self.assertGreaterEqual(len(timer.started), 2)
        self.assertTrue(all(interval == 75 for interval in timer.started))
        self.assertEqual(calls, [])

        self.output._apply_selection_highlight()

        self.assertEqual(calls, ['alpha'])

    def test_show_message_appends_after_existing_cursor_selection(self):
        self.output.setPlainText('alpha\nbeta\n')
        cursor = self.output.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, QTextCursor.KeepAnchor)
        self.output.setTextCursor(cursor)

        self.output.showMessage('gamma')

        self.assertEqual(
            self.output.toPlainText(),
            'alpha\nbeta\ngamma\n',
        )
        self.assertFalse(self.output.textCursor().hasSelection())
        self.assertTrue(self.output.textCursor().atEnd())


if __name__ == '__main__':
    unittest.main()
