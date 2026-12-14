import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget  # noqa: E402
from multi_script_editor.widgets.symbolWidget import SymbolWidget  # noqa: E402


class SymbolWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.symbols = [
            {"name": "Alpha", "line": 10, "type": "class"},
            {"name": "beta", "line": 20, "type": "function"},
            {"name": "gamma", "line": 30, "type": "variable"},
        ]
        self.widget = SymbolWidget(self.symbols, colors={})

    def tearDown(self):
        self.widget.deleteLater()
        self.app.processEvents()

    def test_filter_reuses_rendered_items(self):
        original_items = dict(self.widget._items_by_symbol_id)

        self.widget.populate_list("beta")
        self.assertEqual(self.widget.list_widget.count(), 1)
        self.widget.populate_list("")

        self.assertEqual(self.widget.list_widget.count(), 3)
        self.assertEqual(self.widget._items_by_symbol_id, original_items)

    def test_symbol_list_uses_uniform_item_sizes(self):
        self.assertTrue(self.widget.list_widget.uniformItemSizes())

    def test_removing_symbol_discards_cached_item(self):
        removed_symbol_id = id(self.symbols[1])

        self.widget.remove_item_by_data(20)

        self.assertNotIn(removed_symbol_id, self.widget._items_by_symbol_id)
        self.assertEqual([symbol["line"] for symbol in self.symbols], [10, 30])

    def test_alphabetical_sort_preserves_parent_child_groups(self):
        parent = QWidget()
        parent.outline_widget = type(
            "OutlineState",
            (),
            {"_sort_alphabetical": True},
        )()
        symbols = [
            {
                "name": "Zulu",
                "line": 1,
                "type": "class",
                "children": [
                    {"name": "beta", "line": 3, "type": "method"},
                    {"name": "Alpha", "line": 2, "type": "method"},
                ],
            },
            {"name": "alpha", "line": 4, "type": "function"},
        ]
        widget = SymbolWidget(
            symbols,
            parent=parent,
            colors={},
        )

        self.assertEqual(
            [symbol["name"] for symbol in widget.symbols],
            ["alpha", "Zulu", "Alpha", "beta"],
        )
        parent.deleteLater()

    def test_short_symbol_list_uses_wider_default_and_compact_height(self):
        editor = QWidget()
        editor.resize(1000, 800)
        widget = SymbolWidget(self.symbols, center_widget=editor, colors={})
        try:
            self.assertGreaterEqual(widget.width(), 500)
            self.assertLessEqual(widget.width(), editor.width() - 40)
            self.assertLessEqual(widget.height(), 300)
        finally:
            widget.deleteLater()
            editor.deleteLater()

    def test_long_symbol_list_expands_to_available_editor_height(self):
        editor = QWidget()
        editor.resize(1000, 800)
        many_symbols = [
            {"name": "sym_{}".format(i), "line": i + 1, "type": "function"}
            for i in range(80)
        ]
        widget = SymbolWidget(many_symbols, center_widget=editor, colors={})
        try:
            self.assertEqual(widget.height(), 760)
            self.assertLessEqual(widget.height(), editor.height() - 40)
        finally:
            widget.deleteLater()
            editor.deleteLater()

    def test_small_editor_clamps_popup_inside_bounds(self):
        editor = QWidget()
        editor.resize(360, 260)
        many_symbols = [
            {"name": "very_long_symbol_name_{}".format(i), "line": i + 1, "type": "function"}
            for i in range(80)
        ]
        widget = SymbolWidget(many_symbols, center_widget=editor, colors={})
        try:
            self.assertLessEqual(widget.width(), 360)
            self.assertLessEqual(widget.height(), 260)
        finally:
            widget.deleteLater()
            editor.deleteLater()

    def test_resize_and_move_without_item_count_is_backwards_compatible(self):
        editor = QWidget()
        editor.resize(1000, 800)
        widget = SymbolWidget(self.symbols, center_widget=editor, colors={})
        try:
            widget.resize_and_move(120)
            self.assertGreaterEqual(widget.width(), 480)
            self.assertGreaterEqual(widget.height(), 200)
        finally:
            widget.deleteLater()
            editor.deleteLater()


if __name__ == "__main__":
    unittest.main()
