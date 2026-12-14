import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtGui import QFont  # noqa: E402
from multi_script_editor.widgets.inputWidget import SettingsModel, design, inputClass  # noqa: E402


class FakeBlock:
    def __init__(self, number, bookmarked=False):
        self._number = number
        self.bookmarked = bookmarked

    def blockNumber(self):
        return self._number


class BookmarkReader:
    get_bookmarks = inputClass.get_bookmarks

    def __init__(self, blocks):
        self.blocks = blocks

    def _iter_blocks(self):
        return iter(self.blocks)

    @staticmethod
    def _is_bookmarked_block(block):
        return block.bookmarked


class PopupStyleReader:
    _search_popup_style_args = inputClass._search_popup_style_args

    def __init__(self, colors):
        self.p = SimpleNamespace(
            _current_colors_cache=colors,
            styleSheet=lambda: "cached-qss",
        )

    @staticmethod
    def font():
        return QFont("Courier New", 12)


class InputWidgetBookmarkTests(unittest.TestCase):
    def test_get_bookmarks_serializes_document_order_in_one_pass(self):
        reader = BookmarkReader(
            [
                FakeBlock(0, bookmarked=True),
                FakeBlock(1),
                FakeBlock(4, bookmarked=True),
            ]
        )

        self.assertEqual(reader.get_bookmarks(), "1,5")

    def test_popup_style_reuses_current_theme_cache(self):
        colors = {
            "font": {"family": "Courier New", "pointSize": 11},
            "symbols_text_size": 9,
        }
        reader = PopupStyleReader(colors)

        with (
            patch.object(
                SettingsModel,
                "read_settings",
                side_effect=AssertionError("settings must stay cached"),
            ),
            patch.object(
                design,
                "getColors",
                side_effect=AssertionError("theme must stay cached"),
            ),
        ):
            qss, actual_colors, font = reader._search_popup_style_args()

        self.assertEqual(qss, "cached-qss")
        self.assertIs(actual_colors, colors)
        self.assertEqual(font.family(), "Courier New")
        self.assertEqual(font.pointSize(), 9)


if __name__ == "__main__":
    unittest.main()
