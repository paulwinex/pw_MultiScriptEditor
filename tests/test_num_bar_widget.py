import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtCore import QPoint, QRect  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402
from multi_script_editor.widgets.numBarWidget import lineNumberBarClass  # noqa: E402


class LineNumberBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_repaint_does_not_recalculate_line_count(self):
        editor = QPlainTextEdit()
        bar = lineNumberBarClass(editor)
        bar.highest_line = 99
        editor.setPlainText('first\nsecond')

        bar.request_repaint()

        self.assertEqual(bar.highest_line, 99)

        bar.update()

        self.assertEqual(bar.highest_line, 2)

    def test_editor_scroll_request_scrolls_existing_gutter_pixels(self):
        editor = QPlainTextEdit()
        bar = lineNumberBarClass(editor)
        bar.scroll = Mock()
        bar._update_region = Mock()

        bar.update_from_editor(QRect(0, 5, 100, 20), 7)

        bar.scroll.assert_called_once_with(0, 7)
        bar._update_region.assert_not_called()

    def test_editor_update_request_repaints_only_changed_region(self):
        editor = QPlainTextEdit()
        bar = lineNumberBarClass(editor)
        bar.scroll = Mock()
        bar._update_region = Mock()
        rect = QRect(0, 5, 100, 20)

        bar.update_from_editor(rect, 0)

        bar.scroll.assert_not_called()
        bar._update_region.assert_called_once_with(
            rect.y() + bar._viewport_offset(),
            rect.height(),
        )

    def test_block_hit_testing_uses_scrolled_viewport_position(self):
        editor = QPlainTextEdit()
        editor.setPlainText('\n'.join('line %d' % i for i in range(1000)))
        editor.resize(400, 160)
        editor.show()
        self.app.processEvents()
        editor.verticalScrollBar().setValue(500)
        self.app.processEvents()
        bar = lineNumberBarClass(editor)

        viewport_y = editor.viewport().height() // 2
        expected = editor.cursorForPosition(QPoint(0, viewport_y)).block()
        bar_y = viewport_y + bar._viewport_offset()
        original_block_geometry = bar._block_geometry
        bar._block_geometry = Mock(wraps=original_block_geometry)

        block = bar._block_at_y(bar_y)

        self.assertEqual(block.blockNumber(), expected.blockNumber())
        bar._block_geometry.assert_called_once()
        editor.close()
        editor.deleteLater()


if __name__ == '__main__':
    unittest.main()
