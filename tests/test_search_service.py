import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402
from multi_script_editor.core.search_service import SearchService  # noqa: E402


class SearchEditor(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.plain_text_reads = 0

    def toPlainText(self):
        self.plain_text_reads += 1
        return QPlainTextEdit.toPlainText(self)


class SearchServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = SearchEditor()
        self.service = SearchService(self.editor)

    def tearDown(self):
        self.editor.deleteLater()
        self.app.processEvents()

    def test_reuses_matches_for_unchanged_document(self):
        self.editor.setPlainText('alpha beta alpha')

        self.service.select_word('alpha', 0)
        self.service.select_word('alpha', 1)

        self.assertEqual(self.editor.plain_text_reads, 1)
        self.assertEqual(self.editor.textCursor().selectionStart(), 11)

    def test_document_change_invalidates_match_cache(self):
        self.editor.setPlainText('alpha beta')
        self.service.select_word('alpha', 0)

        self.editor.appendPlainText('alpha')
        self.service.select_word('alpha', 1)

        self.assertEqual(self.editor.plain_text_reads, 2)
        self.assertEqual(self.editor.textCursor().selectedText(), 'alpha')

    def test_case_sensitivity_is_part_of_match_cache(self):
        self.editor.setPlainText('Alpha alpha')

        self.service.select_word('alpha', 1, case_sensitive=False)
        self.service.select_word('alpha', 0, case_sensitive=True)

        self.assertEqual(self.editor.plain_text_reads, 2)
        self.assertEqual(self.editor.textCursor().selectionStart(), 6)

    def test_replace_invalidates_cache_through_document_revision(self):
        self.editor.setPlainText('alpha alpha')

        self.service.select_word('alpha', 0, replace='beta')
        self.service.select_word('alpha', 0)

        self.assertEqual(self.editor.plain_text_reads, 2)
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'beta alpha',
        )
        self.assertEqual(self.editor.textCursor().selectionStart(), 5)

    def test_replace_all_is_one_undo_operation(self):
        source = 'Alpha alpha\nalpha'
        self.editor.setPlainText(source)
        self.editor.document().clearUndoRedoStacks()

        self.service.replace_all('alpha', 'beta')

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'beta beta\nbeta',
        )
        self.editor.undo()
        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            source,
        )
        self.assertFalse(self.editor.document().isUndoAvailable())

    def test_replace_all_respects_case_sensitivity(self):
        self.editor.setPlainText('Alpha alpha')

        self.service.replace_all(
            'alpha',
            'beta',
            case_sensitive=True,
        )

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'Alpha beta',
        )

    def test_replace_all_skips_new_matches_inside_replacement(self):
        self.editor.setPlainText('alpha alpha')

        self.service.replace_all('alpha', 'alphaalpha')

        self.assertEqual(
            QPlainTextEdit.toPlainText(self.editor),
            'alphaalpha alphaalpha',
        )


if __name__ == '__main__':
    unittest.main()
