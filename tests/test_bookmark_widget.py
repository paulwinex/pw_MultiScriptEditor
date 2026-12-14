import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtGui import QSyntaxHighlighter  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication  # noqa: E402
from multi_script_editor.widgets.bookmarkWidget import BookmarkWidget  # noqa: E402


class CountingHighlighter(QSyntaxHighlighter):
    instances = 0

    def __init__(self, document, colors):
        super().__init__(document)
        type(self).instances += 1

    def highlightBlock(self, text):
        pass


class BookmarkWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        CountingHighlighter.instances = 0
        self.bookmarks = [
            {'line': 1, 'text': 'alpha'},
            {'line': 20, 'text': 'beta'},
            {'line': 300, 'text': 'gamma'},
        ]
        self.widget = BookmarkWidget(
            self.bookmarks,
            colors={},
            highlighter_class=CountingHighlighter,
        )

    def tearDown(self):
        self.widget.deleteLater()
        self.app.processEvents()

    def test_filter_reuses_bookmark_items(self):
        self.assertEqual(CountingHighlighter.instances, 3)
        original_items = dict(self.widget._items_by_line)

        self.widget.populate_list('beta')
        self.assertEqual(self.widget.list_widget.count(), 1)
        self.widget.populate_list('')

        self.assertEqual(CountingHighlighter.instances, 3)
        self.assertEqual(self.widget.list_widget.count(), 3)
        self.assertEqual(self.widget._items_by_line, original_items)

    def test_removing_bookmark_discards_cached_item(self):
        self.widget.remove_item_by_data(20)

        self.assertNotIn(20, self.widget._items_by_line)
        self.assertEqual(
            [bookmark['line'] for bookmark in self.bookmarks],
            [1, 300],
        )


if __name__ == '__main__':
    unittest.main()
