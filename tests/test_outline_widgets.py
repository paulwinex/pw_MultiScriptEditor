import os
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor import Qt as qt_binding  # noqa: E402
from multi_script_editor.vendor.Qt.QtCore import QDir, QEvent, QPoint, QPointF, Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QFont, QImage, QPainter, QWheelEvent  # noqa: E402
from multi_script_editor.vendor.Qt.QtTest import QTest  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QMenu,
    QWidget,
)
from multi_script_editor.widgets import explorerWidget  # noqa: E402
from multi_script_editor.widgets.breadcrumbsWidget import (  # noqa: E402
    BreadcrumbBar,
    BreadcrumbItemWidget,
)
from multi_script_editor.widgets.outlineWidget import OutlineWidget  # noqa: E402
from multi_script_editor.widgets.outline_utils import (  # noqa: E402
    format_html_symbol_name,
    get_symbol_text_color,
)


class CountingSymbols(list):
    def __init__(self, *args):
        super().__init__(*args)
        self.iterations = 0

    def __iter__(self):
        self.iterations += 1
        return super().__iter__()


class OutlineWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _file_tree_indexes(self, popup, minimum_rows=1):
        tree = popup.file_tree
        model = tree.model()
        for _attempt in range(100):
            self.app.processEvents()
            root_index = tree.rootIndex()
            if model.rowCount(root_index) >= minimum_rows:
                break
            time.sleep(0.01)
        root_index = tree.rootIndex()
        return [
            model.index(row, 0, root_index)
            for row in range(model.rowCount(root_index))
        ]

    def test_equivalent_symbols_do_not_rebuild_outline(self):
        widget = OutlineWidget()
        rebuilds = []
        original_rebuild = widget.rebuild_tree

        def count_rebuilds():
            rebuilds.append(True)
            original_rebuild()

        widget.rebuild_tree = count_rebuilds
        symbols = [{"name": "alpha", "line": 1, "type": "function"}]

        widget.set_symbols(symbols, {}, ext=".py")
        widget.set_symbols([dict(symbols[0])], {}, ext=".py")

        self.assertEqual(rebuilds, [True])
        widget.deleteLater()

    def test_theme_change_rebuilds_existing_outline_symbols(self):
        widget = OutlineWidget()
        symbols = [{"name": "alpha", "line": 1, "type": "function"}]
        widget.set_symbols(symbols, {"keyword": (1, 2, 3)}, ext=".py")
        rebuild = Mock(wraps=widget.rebuild_tree)
        widget.rebuild_tree = rebuild

        widget.apply_theme({"keyword": (4, 5, 6)}, widget.font())

        rebuild.assert_called_once_with()
        self.assertEqual(widget._raw_symbols, symbols)
        self.assertEqual(widget._theme_colors, {"keyword": (4, 5, 6)})
        widget.deleteLater()

    def test_sort_reorders_existing_items_and_restores_source_order(self):
        widget = OutlineWidget()
        symbols = [
            {
                "name": "beta",
                "raw_name": "beta",
                "line": 1,
                "type": "class",
                "children": [
                    {"name": "zeta", "raw_name": "zeta", "line": 3, "type": "method"},
                    {"name": "alpha", "raw_name": "alpha", "line": 2, "type": "method"},
                ],
            },
            {"name": "alpha", "raw_name": "alpha", "line": 5, "type": "function"},
        ]
        widget.set_symbols(symbols)
        tree = widget.tree_widget
        beta_item = tree.topLevelItem(0)
        alpha_item = tree.topLevelItem(1)
        child_items = [beta_item.child(0), beta_item.child(1)]
        beta_item.setExpanded(False)
        tree.setCurrentItem(child_items[0])

        widget._on_sort_toggled(True)

        self.assertIs(tree.topLevelItem(0), alpha_item)
        self.assertIs(tree.topLevelItem(1), beta_item)
        self.assertIs(beta_item.child(0), child_items[1])
        self.assertIs(beta_item.child(1), child_items[0])
        self.assertFalse(beta_item.isExpanded())
        self.assertIs(tree.currentItem(), child_items[0])

        widget._on_sort_toggled(False)

        self.assertIs(tree.topLevelItem(0), beta_item)
        self.assertIs(tree.topLevelItem(1), alpha_item)
        self.assertIs(beta_item.child(0), child_items[0])
        self.assertIs(beta_item.child(1), child_items[1])
        widget.deleteLater()

    def test_outline_follow_cursor_uses_line_index(self):
        widget = OutlineWidget()
        symbols = [
            {"name": "later", "line": 20, "type": "function"},
            {"name": "first", "line": 1, "type": "function"},
            {"name": "middle", "line": 10, "type": "function"},
        ]
        widget.set_symbols(symbols)
        widget._follow_cursor = True

        with patch.object(
            widget.tree_widget,
            "topLevelItem",
            side_effect=AssertionError(
                "cursor tracking must not traverse the tree"
            ),
        ):
            widget.highlight_symbol_at_line(15)

        current_item = widget.tree_widget.currentItem()
        self.assertEqual(current_item.data(0, Qt.UserRole), 10)
        widget.deleteLater()

    def test_outline_follow_cursor_skips_same_symbol(self):
        widget = OutlineWidget()
        widget.set_symbols([
            {"name": "alpha", "line": 1, "type": "function"},
            {"name": "beta", "line": 10, "type": "function"},
        ])
        widget._follow_cursor = True
        scrolls = []
        original_scroll = widget.tree_widget.scrollToItem

        def count_scrolls(item):
            scrolls.append(item)
            original_scroll(item)

        widget.tree_widget.scrollToItem = count_scrolls

        widget.highlight_symbol_at_line(2)
        widget.highlight_symbol_at_line(5)

        self.assertEqual(len(scrolls), 1)
        widget.deleteLater()

    def test_breadcrumb_context_rebuilds_once_and_skips_equivalent_state(self):
        widget = BreadcrumbBar()
        rebuilds = []
        index_rebuilds = []
        original_rebuild = widget.rebuild_breadcrumbs
        original_index_rebuild = widget._rebuild_symbol_line_indexes

        def count_rebuilds():
            rebuilds.append(True)
            original_rebuild()

        def count_index_rebuilds():
            index_rebuilds.append(True)
            original_index_rebuild()

        widget.rebuild_breadcrumbs = count_rebuilds
        widget._rebuild_symbol_line_indexes = count_index_rebuilds
        symbols = [{"name": "alpha", "line": 1, "type": "function"}]
        colors = {"window": (30, 30, 30)}

        widget.set_outline_context(
            symbols,
            fallback_name="test.py",
            theme_colors=colors,
            line_num=5,
        )
        widget.set_outline_context(
            [dict(symbols[0])],
            fallback_name="test.py",
            theme_colors=dict(colors),
            line_num=5,
        )

        self.assertEqual(rebuilds, [True])
        self.assertEqual(index_rebuilds, [True])

        widget.set_outline_context(
            symbols,
            fallback_name="test.py",
            theme_colors=colors,
            line_num=6,
        )
        self.assertEqual(rebuilds, [True, True])
        self.assertEqual(index_rebuilds, [True])
        widget.deleteLater()

    def test_breadcrumb_path_is_available_on_initial_build(self):
        file_path = str(Path(__file__).resolve())
        with patch(
            "multi_script_editor.widgets.breadcrumbsWidget.os.path.isdir",
            side_effect=AssertionError("initial path should not query the filesystem"),
        ):
            widget = BreadcrumbBar(
                file_path=file_path,
                fallback_name="fallback.py",
            )
        buttons = widget.findChildren(BreadcrumbItemWidget)

        self.assertTrue(buttons)
        self.assertEqual(buttons[-1].text(), Path(file_path).name)
        self.assertTrue(all(button.menu() is None for button in buttons))
        self.assertEqual(widget._raw_symbols, [])
        widget.deleteLater()

    def test_breadcrumb_popup_is_created_once_on_demand(self):
        file_path = str(Path(__file__).resolve())
        font = QFont("Courier New", 11)
        widget = BreadcrumbBar(file_path=file_path, font=font)
        button = widget.findChildren(BreadcrumbItemWidget)[-1]

        popup = button._setup_lazy_popup()

        self.assertIsNone(button.menu())
        self.assertIs(popup.parentWidget(), button)
        self.assertIs(button._setup_lazy_popup(), popup)
        self.assertEqual(popup.tree.font().family(), font.family())
        self.assertTrue(
            popup.palette().color(popup.backgroundRole()).isValid()
        )
        widget.deleteLater()

    def test_symbol_breadcrumb_popup_filters_items(self):
        symbols = [
            {"name": "alpha", "line": 1, "type": "function"},
            {"name": "Beta", "line": 2, "type": "function"},
            {"name": "alphabet", "line": 3, "type": "variable"},
        ]
        button = BreadcrumbItemWidget(
            title="alpha",
            path_or_data=symbols[0],
            siblings=symbols,
        )
        popup = button._setup_lazy_popup()
        popup.populate("symbol", symbols[0], symbols)

        popup.filter_edit.setText("ALP")

        self.assertEqual(
            [
                popup.tree.topLevelItem(index).text(0)
                for index in range(popup.tree.topLevelItemCount())
                if not popup.tree.topLevelItem(index).isHidden()
            ],
            ["alpha", "alphabet"],
        )
        popup.filter_edit.clear()
        self.assertTrue(
            all(
                not popup.tree.topLevelItem(index).isHidden()
                for index in range(popup.tree.topLevelItemCount())
            )
        )
        button.deleteLater()

    def test_symbol_filter_arrows_focus_and_navigate_tree(self):
        symbols = [
            {"name": "alpha", "line": 1, "type": "function"},
            {"name": "beta", "line": 2, "type": "function"},
        ]
        button = BreadcrumbItemWidget(
            title="alpha",
            path_or_data=symbols[0],
            siblings=symbols,
        )
        popup = button._setup_lazy_popup()
        popup.populate("symbol", symbols[0], symbols)
        popup.show()
        popup.filter_edit.setFocus()

        QTest.keyClick(popup.filter_edit, Qt.Key_Down)
        self.app.processEvents()

        self.assertTrue(popup.tree.hasFocus())
        self.assertEqual(popup.tree.currentItem().text(0), "alpha")

        QTest.keyClick(popup.tree, Qt.Key_Down)
        self.assertEqual(popup.tree.currentItem().text(0), "beta")

        popup.filter_edit.setFocus()
        QTest.keyClick(popup.filter_edit, Qt.Key_Up)
        self.assertTrue(popup.tree.hasFocus())
        self.assertEqual(popup.tree.currentItem().text(0), "alpha")
        popup.close()
        button.deleteLater()

    def test_symbol_tree_typing_and_backspace_edit_filter(self):
        symbols = [
            {"name": "alpha", "line": 1, "type": "function"},
            {"name": "beta", "line": 2, "type": "function"},
        ]
        button = BreadcrumbItemWidget(
            title="alpha",
            path_or_data=symbols[0],
            siblings=symbols,
        )
        popup = button._setup_lazy_popup()
        popup.populate("symbol", symbols[0], symbols)
        popup.show()
        popup.tree.setFocus()

        QTest.keyClicks(popup.tree, "a")
        self.app.processEvents()

        self.assertEqual(popup.filter_edit.text(), "a")
        self.assertTrue(popup.filter_edit.hasFocus())

        QTest.keyClick(popup.filter_edit, Qt.Key_Down)
        QTest.keyClick(popup.tree, Qt.Key_Backspace)
        self.assertEqual(popup.filter_edit.text(), "")
        popup.close()
        button.deleteLater()

    def test_symbol_tree_return_and_enter_navigate_to_item(self):
        symbols = [
            {"name": "alpha", "line": 11, "type": "function"},
            {"name": "beta", "line": 22, "type": "function"},
        ]
        for key in (Qt.Key_Return, Qt.Key_Enter):
            button = BreadcrumbItemWidget(
                title="alpha",
                path_or_data=symbols[0],
                siblings=symbols,
            )
            popup = button._setup_lazy_popup()
            selected_lines = []
            popup.symbolSelected.connect(selected_lines.append)
            popup.populate("symbol", symbols[0], symbols)
            popup.show()
            popup.tree.setCurrentItem(popup.tree.topLevelItem(1))
            popup.tree.setFocus()

            QTest.keyClick(popup.tree, key)
            self.app.processEvents()

            self.assertEqual(selected_lines, [22])
            button.deleteLater()

    def test_directory_breadcrumb_popup_filters_paths(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "alpha.py").write_text("", encoding="utf-8")
            (root / "beta.py").write_text("", encoding="utf-8")
            button = BreadcrumbItemWidget(
                "root",
                node_type="dir",
                path_or_data=str(root / "current"),
            )
            popup = button._setup_lazy_popup()
            popup.populate("dir", str(root / "current"))
            self._file_tree_indexes(popup, minimum_rows=2)
            self.assertIs(popup._layout.itemAt(0).widget(), popup.filter_edit)
            self.assertIs(popup._layout.itemAt(1).widget(), popup.file_tree)

            popup.file_tree.filter_edit.setText("alpha")
            self.app.processEvents()
            indexes = self._file_tree_indexes(popup)

            self.assertTrue(popup.filter_edit.isHidden())
            self.assertFalse(popup.file_tree.filter_edit.isHidden())
            self.assertEqual([index.data() for index in indexes], ["alpha.py"])

            popup.populate("symbol", siblings=[])
            popup.populate("dir", str(root / "current"))
            indexes = self._file_tree_indexes(popup, minimum_rows=2)
            self.assertEqual(
                [index.data() for index in indexes],
                ["alpha.py", "beta.py"],
            )
            button.deleteLater()

    def test_file_breadcrumb_popup_uses_theme_background(self):
        expected = (12, 34, 56)
        button = BreadcrumbItemWidget(
            "GitHub",
            node_type="dir",
            path_or_data=str(Path.cwd()),
            theme_colors={"background": expected},
        )
        popup = button._setup_lazy_popup()
        popup._ensure_file_tree()
        popup.resize(320, 240)
        popup.show()
        self.app.processEvents()

        actual = (
            popup.file_tree.viewport()
            .palette()
            .base()
            .color()
            .getRgb()[:3]
        )

        self.assertEqual(actual, expected)
        popup.close()
        button.deleteLater()

    def test_directory_breadcrumb_popup_lists_siblings_not_children(self):
        with TemporaryDirectory() as temp_dir:
            parent = Path(temp_dir)
            current = parent / "widgets"
            current.mkdir()
            (parent / "core").mkdir()
            (parent / "root.py").write_text("", encoding="utf-8")
            (current / "inside.py").write_text("", encoding="utf-8")
            button = BreadcrumbItemWidget(
                "widgets",
                node_type="dir",
                path_or_data=str(current),
            )

            popup = button._setup_lazy_popup()
            popup.populate("dir", str(current))
            indexes = self._file_tree_indexes(
                popup,
                minimum_rows=3,
            )
            item_names = [index.data() for index in indexes]

            self.assertIn("widgets", item_names)
            self.assertIn("core", item_names)
            self.assertIn("root.py", item_names)
            self.assertNotIn("inside.py", item_names)

            widgets_index = next(
                index
                for index in indexes
                if index.data() == "widgets"
            )
            popup.file_tree._expand_clicked_directory(
                widgets_index
            )
            for _attempt in range(100):
                self.app.processEvents()
                widgets_index = next(
                    (
                        index
                        for index in self._file_tree_indexes(
                            popup,
                            minimum_rows=3,
                        )
                        if index.data() == "widgets"
                    ),
                    None,
                )
                if (
                    widgets_index is not None
                    and popup.file_tree.model().rowCount(widgets_index) >= 1
                ):
                    break
                time.sleep(0.01)
            self.assertIsNotNone(widgets_index)
            self.assertTrue(
                popup.file_tree.isExpanded(widgets_index)
            )
            self.assertEqual(
                [
                    popup.file_tree.model()
                    .index(row, 0, widgets_index)
                    .data()
                    for row in range(
                        popup.file_tree.model().rowCount(
                            widgets_index
                        )
                    )
                ],
                ["inside.py"],
            )
            button.deleteLater()

    def test_file_breadcrumb_popup_lists_its_directory(self):
        with TemporaryDirectory() as temp_dir:
            parent = Path(temp_dir)
            current = parent / "widgets"
            current.mkdir()
            file_path = current / "about.py"
            file_path.write_text("", encoding="utf-8")
            (current / "sibling.py").write_text("", encoding="utf-8")
            (parent / "outside.py").write_text("", encoding="utf-8")
            button = BreadcrumbItemWidget(
                "about.py",
                node_type="file",
                path_or_data=str(file_path),
            )

            popup = button._setup_lazy_popup()
            popup.populate("file", str(file_path))
            item_names = [
                index.data()
                for index in self._file_tree_indexes(
                    popup,
                    minimum_rows=2,
                )
            ]

            self.assertIn("about.py", item_names)
            self.assertIn("sibling.py", item_names)
            self.assertNotIn("outside.py", item_names)
            button.deleteLater()

    def test_file_breadcrumb_popup_matches_explorer_sort_and_filter(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_names = [
                "zeta.txt",
                "beta.py",
                "alpha.py",
                "config.json",
                "ignored.unsupported_breadcrumb",
            ]
            for file_name in file_names:
                (directory / file_name).write_text("", encoding="utf-8")

            button = BreadcrumbItemWidget(
                "alpha.py",
                node_type="file",
                path_or_data=str(directory / "alpha.py"),
            )
            popup = button._setup_lazy_popup()
            model = explorerWidget.FileSystemFilterProxyModel()
            previous_filter = (
                explorerWidget.is_supported_files_filter_enabled()
            )
            try:
                model.setFilterSupportedOnly(True)
                popup.populate(
                    "file",
                    str(directory / "alpha.py"),
                )
                filtered_names = [
                    index.data()
                    for index in self._file_tree_indexes(
                        popup,
                        minimum_rows=4,
                    )
                ]
                self.assertEqual(
                    filtered_names,
                    [
                        "config.json",
                        "alpha.py",
                        "beta.py",
                        "zeta.txt",
                    ],
                )

                model.setFilterSupportedOnly(False)
                popup.populate(
                    "file",
                    str(directory / "alpha.py"),
                )
                all_names = [
                    index.data()
                    for index in self._file_tree_indexes(
                        popup,
                        minimum_rows=5,
                    )
                ]
                self.assertEqual(
                    all_names,
                    [
                        "config.json",
                        "alpha.py",
                        "beta.py",
                        "zeta.txt",
                        "ignored.unsupported_breadcrumb",
                    ],
                )
            finally:
                model.setFilterSupportedOnly(previous_filter)
                model.deleteLater()
                button.deleteLater()

    def test_file_breadcrumb_uses_shared_tree_and_context_menu(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_path = directory / "example.py"
            file_path.write_text("", encoding="utf-8")
            handler = explorerWidget.ExplorerWidget(
                root_path=str(directory)
            )
            button = BreadcrumbItemWidget(
                file_path.name,
                node_type="file",
                path_or_data=str(file_path),
            )
            popup = button._setup_lazy_popup()
            popup.populate("file", str(file_path))
            popup.file_tree.set_action_handler(handler)
            indexes = self._file_tree_indexes(popup)
            file_index = next(
                index
                for index in indexes
                if index.data() == file_path.name
            )

            self.assertIsInstance(
                popup.file_tree,
                explorerWidget.FileBrowserTree,
            )
            self.assertEqual(
                popup.file_tree.contextMenuPolicy(),
                Qt.CustomContextMenu,
            )

            menu = QMenu()
            popup.file_tree._populate_single_path_menu(
                menu,
                str(file_path),
                file_index,
            )
            action_names = {
                action.text()
                for action in menu.actions()
                if not action.isSeparator()
            }
            self.assertTrue(
                {
                    "Open in editor",
                    "Reveal in file explorer",
                    "Copy file path",
                    "New file...",
                    "New folder...",
                    "Rename...",
                    "Delete",
                }.issubset(action_names)
            )

            menu.deleteLater()
            popup.close()
            button.deleteLater()
            handler.deleteLater()

    def test_file_breadcrumb_first_popup_uses_loaded_tree_geometry(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_path = directory / (
                "a_very_long_file_name_for_popup_geometry.py"
            )
            file_path.write_text("", encoding="utf-8")
            for index in range(20):
                (directory / "item_{:02d}.py".format(index)).write_text(
                    "",
                    encoding="utf-8",
                )

            button = BreadcrumbItemWidget(
                file_path.name,
                node_type="file",
                path_or_data=str(file_path),
            )
            button.show()
            popup = button._setup_lazy_popup()
            popup.show_for(button, "file", str(file_path))

            for _attempt in range(200):
                self.app.processEvents()
                if popup.isVisible():
                    break
                time.sleep(0.01)

            self.assertTrue(popup.isVisible())
            first_size = popup.size()
            self.assertGreater(first_size.width(), 220)

            popup.hide()
            popup.show_for(button, "file", str(file_path))
            self.app.processEvents()

            self.assertTrue(popup.isVisible())
            self.assertEqual(popup.size(), first_size)
            popup.close()
            button.deleteLater()

    def test_breadcrumb_refinement_does_not_raise_over_context_menu(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_path = directory / "current.py"
            file_path.write_text("", encoding="utf-8")
            button = BreadcrumbItemWidget(
                file_path.name,
                node_type="file",
                path_or_data=str(file_path),
            )
            button.show()
            popup = button._setup_lazy_popup()
            popup.populate("file", str(file_path))
            popup._pending_button = button
            popup._pending_node_type = "file"
            popup.show()
            context_menu = QMenu(popup.file_tree)

            with patch.object(
                QApplication,
                "activePopupWidget",
                return_value=context_menu,
            ), patch.object(popup, "show") as show_popup, patch.object(
                popup,
                "raise_",
            ) as raise_popup, patch.object(
                popup.file_tree.filter_edit,
                "setFocus",
            ) as focus_filter:
                popup._show_pending(
                    popup._show_request_id,
                    force=True,
                    refine=True,
                )

            show_popup.assert_not_called()
            raise_popup.assert_not_called()
            focus_filter.assert_not_called()
            context_menu.deleteLater()
            popup.close()
            button.deleteLater()

    def test_file_breadcrumb_width_updates_after_directory_expands(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_path = directory / "current.py"
            file_path.write_text("", encoding="utf-8")
            nested = directory / "nested"
            nested.mkdir()
            long_name = "a_very_long_file_name_loaded_after_expansion.py"
            (nested / long_name).write_text("", encoding="utf-8")

            button = BreadcrumbItemWidget(
                file_path.name,
                node_type="file",
                path_or_data=str(file_path),
            )
            button.show()
            popup = button._setup_lazy_popup()
            popup.show_for(button, "file", str(file_path))

            for _attempt in range(200):
                self.app.processEvents()
                if popup.isVisible():
                    break
                time.sleep(0.01)

            root_indexes = self._file_tree_indexes(
                popup,
                minimum_rows=2,
            )
            nested_index = next(
                index
                for index in root_indexes
                if index.data() == nested.name
            )
            initial_width = popup.width()
            popup.file_tree.expand(nested_index)

            for _attempt in range(200):
                self.app.processEvents()
                if (
                    popup.file_tree.model().rowCount(nested_index) > 0
                    and popup.width() > initial_width
                ):
                    break
                time.sleep(0.01)

            self.assertGreater(popup.width(), initial_width)
            popup.close()
            button.deleteLater()

    def test_file_breadcrumb_popup_reopens_after_close(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_path = directory / "example.py"
            file_path.write_text("", encoding="utf-8")

            button = BreadcrumbItemWidget(
                file_path.name,
                node_type="file",
                path_or_data=str(file_path),
            )
            button.show()

            button.click()
            popup = button._popup
            for _attempt in range(200):
                self.app.processEvents()
                if popup.isVisible():
                    break
                time.sleep(0.01)
            self.assertTrue(popup.isVisible())

            popup.close()
            self.app.processEvents()
            button.click()
            for _attempt in range(200):
                self.app.processEvents()
                if popup.isVisible():
                    break
                time.sleep(0.01)

            self.assertTrue(popup.isVisible())
            popup.close()
            button.deleteLater()

    def test_new_breadcrumb_opens_after_previous_button_is_deleted(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            first_path = directory / "first.py"
            second_path = directory / "second.py"
            first_path.write_text("", encoding="utf-8")
            second_path.write_text("", encoding="utf-8")

            first_button = BreadcrumbItemWidget(
                first_path.name,
                node_type="file",
                path_or_data=str(first_path),
            )
            first_button.show()
            first_button.click()
            first_popup = first_button._popup
            for _attempt in range(200):
                self.app.processEvents()
                if first_popup.isVisible():
                    break
                time.sleep(0.01)
            self.assertTrue(first_popup.isVisible())

            first_button.deleteLater()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)

            second_button = BreadcrumbItemWidget(
                second_path.name,
                node_type="file",
                path_or_data=str(second_path),
            )
            second_button.show()
            second_button.click()
            second_popup = second_button._popup
            for _attempt in range(200):
                self.app.processEvents()
                if second_popup.isVisible():
                    break
                time.sleep(0.01)

            self.assertTrue(second_popup.isVisible())
            second_popup.close()
            second_button.deleteLater()

    def test_opening_breadcrumb_cancels_previous_pending_popup(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            first_path = directory / "first.py"
            second_path = directory / "second.py"
            first_path.write_text("", encoding="utf-8")
            second_path.write_text("", encoding="utf-8")

            first_button = BreadcrumbItemWidget(
                first_path.name,
                node_type="file",
                path_or_data=str(first_path),
            )
            second_button = BreadcrumbItemWidget(
                second_path.name,
                node_type="file",
                path_or_data=str(second_path),
            )
            first_button.show()
            second_button.show()
            first_popup = first_button._setup_lazy_popup()
            second_popup = second_button._setup_lazy_popup()

            first_popup._ensure_file_tree()
            with patch.object(
                first_popup.file_tree,
                "is_root_loaded",
                return_value=False,
            ):
                first_popup.show_for(
                    first_button,
                    "file",
                    str(first_path),
                )
            stale_request = first_popup._show_request_id

            second_popup.show_for(
                second_button,
                "file",
                str(second_path),
            )
            for _attempt in range(200):
                self.app.processEvents()
                if second_popup.isVisible():
                    break
                time.sleep(0.01)

            first_popup._show_pending(stale_request, force=True)
            self.app.processEvents()

            self.assertFalse(first_popup.isVisible())
            self.assertTrue(second_popup.isVisible())
            second_popup.close()
            first_button.deleteLater()
            second_button.deleteLater()

    def test_hiding_breadcrumb_cancels_pending_popup_show(self):
        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            file_path = directory / "pending.py"
            file_path.write_text("", encoding="utf-8")
            button = BreadcrumbItemWidget(
                file_path.name,
                node_type="file",
                path_or_data=str(file_path),
            )
            button.show()
            popup = button._setup_lazy_popup()
            popup._ensure_file_tree()

            with patch.object(
                popup.file_tree,
                "is_root_loaded",
                return_value=False,
            ):
                popup.show_for(
                    button,
                    "file",
                    str(file_path),
                )
            stale_request = popup._show_request_id

            popup.hide()
            self.app.processEvents()
            popup._show_pending(stale_request, force=True)
            self.app.processEvents()

            self.assertFalse(popup.isVisible())
            button.deleteLater()

    @unittest.skipUnless(os.name == "nt", "Windows drive menu")
    def test_drive_breadcrumb_popup_lists_available_drives(self):
        drive_root = Path.cwd().anchor
        button = BreadcrumbItemWidget(
            drive_root.rstrip("\\/"),
            node_type="dir",
            path_or_data=drive_root,
        )

        popup = button._setup_lazy_popup()
        popup.populate("dir", drive_root)
        indexes = self._file_tree_indexes(popup)
        item_names = {
            os.path.splitdrive(
                os.path.normpath(
                    popup.file_tree.path_for_index(index)
                )
            )[0]
            for index in indexes
        }
        expected_names = {
            os.path.splitdrive(
                os.path.normpath(info.absoluteFilePath())
            )[0]
            for info in QDir.drives()
        }

        self.assertEqual(item_names, expected_names)
        button.deleteLater()

    @unittest.skipUnless(os.name == "nt", "Windows drive menu")
    def test_drive_popup_refines_width_after_first_layout(self):
        drive_root = Path.cwd().anchor
        button = BreadcrumbItemWidget(
            drive_root.rstrip("\\/"),
            node_type="dir",
            path_or_data=drive_root,
        )
        button.show()
        popup = button._setup_lazy_popup()
        popup._ensure_file_tree()

        with patch.object(
            popup.file_tree,
            "sizeHintForColumn",
            side_effect=lambda _column: (
                160 if size_hint.call_count == 1 else 280
            ),
        ) as size_hint:
            popup.show_for(button, "dir", drive_root)
            self.app.processEvents()

        screen_width = button.screen().availableGeometry().width()
        expected_width = min(
            280 + 42,
            max(220, int(screen_width * 0.7)),
        )
        self.assertGreaterEqual(size_hint.call_count, 2)
        self.assertEqual(popup.width(), expected_width)
        popup.close()
        button.deleteLater()

    def test_breadcrumb_initial_build_uses_supplied_theme_font(self):
        file_path = str(Path(__file__).resolve())
        font = QFont("Courier New", 11)
        colors = {
            "window": (30, 30, 30),
            "tab_selected_text": (220, 220, 220),
        }

        widget = BreadcrumbBar(
            file_path=file_path,
            theme_colors=colors,
            font=font,
        )
        buttons = widget.findChildren(BreadcrumbItemWidget)

        self.assertTrue(buttons)
        self.assertEqual(widget._font, font)
        self.assertEqual(buttons[-1].font().family(), font.family())
        self.assertEqual(buttons[-1].font().pointSize(), font.pointSize())
        widget.deleteLater()

    def test_breadcrumb_width_ignores_host_tool_button_limit(self):
        previous_style = self.app.styleSheet()
        widget = None
        try:
            self.app.setStyleSheet("QToolButton { max-width: 40px; }")
            file_path = "/workspace/project/packages/multi_script_editor/widgets/deeply_nested/test_outline_widgets.py"
            widget = BreadcrumbBar(file_path=file_path)
            widget.resize(370, 26)
            widget.show()
            self.app.processEvents()

            button = widget.findChildren(BreadcrumbItemWidget)[-1]
            metrics = button.fontMetrics()
            if hasattr(metrics, "horizontalAdvance"):
                text_width = metrics.horizontalAdvance(button.text())
            else:
                text_width = metrics.width(button.text())

            self.assertGreaterEqual(button.minimumWidth(), text_width)
            self.assertGreaterEqual(button.width(), text_width)
            self.assertGreater(
                widget.horizontalScrollBar().maximum(),
                0,
            )
        finally:
            if widget is not None:
                widget.close()
                widget.deleteLater()
            self.app.setStyleSheet(previous_style)

    def test_symbol_breadcrumb_popup_uses_outline_sort_option(self):
        window = QWidget()
        window.outline_widget = Mock(_sort_alphabetical=True)
        siblings = [
            {"name": "zulu", "line": 2, "type": "function"},
            {"name": "Alpha", "line": 1, "type": "function"},
        ]
        button = BreadcrumbItemWidget(
            title="zulu",
            node_type="symbol",
            path_or_data=siblings[0],
            siblings=siblings,
            parent=window,
        )
        popup = Mock()
        button._popup = popup

        button._show_popup()

        popup_siblings = popup.show_for.call_args.args[3]
        self.assertEqual(
            [symbol["name"] for symbol in popup_siblings],
            ["Alpha", "zulu"],
        )
        window.deleteLater()

    def test_symbol_breadcrumb_centers_icon_and_text_as_one_group(self):
        if (
            sys.platform == "win32"
            and qt_binding.__binding__ == "PySide2"
            and os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        ):
            self.skipTest("Qt5 Windows offscreen QPA plugin does not rasterize text")
        file_path = str(Path(__file__).resolve())
        widget = BreadcrumbBar(file_path=file_path)
        widget.set_outline_context(
            [{"name": "shortcuts", "line": 1, "type": "yaml"}],
            file_path=file_path,
            ext=".yml",
            line_num=1,
        )
        widget.resize(1200, 26)
        widget.show()
        self.app.processEvents()
        button = widget.findChildren(BreadcrumbItemWidget)[-1]
        image = QImage(button.size(), QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        button.render(painter, QPoint(0, 0))
        painter.end()
        background = image.pixelColor(0, 0)
        content_x = []
        for y in range(image.height()):
            for x in range(image.width()):
                color = image.pixelColor(x, y)
                color_distance = (
                    abs(color.red() - background.red())
                    + abs(color.green() - background.green())
                    + abs(color.blue() - background.blue())
                )
                if color_distance > 5:
                    content_x.append(x)

        left_margin = min(content_x)
        right_margin = button.width() - 1 - max(content_x)
        self.assertLessEqual(abs(left_margin - right_margin), 4)
        widget.close()
        widget.deleteLater()

    def test_symbol_names_use_code_theme_colors(self):
        colors = {
            "definition": (11, 22, 33),
            "methods": (44, 55, 66),
            "default": (77, 88, 99),
            "digits": (111, 122, 133),
            "keywords": (144, 155, 166),
        }

        self.assertEqual(
            get_symbol_text_color("class", colors).getRgb()[:3],
            colors["definition"],
        )
        self.assertEqual(
            get_symbol_text_color("function", colors).getRgb()[:3],
            colors["methods"],
        )
        self.assertEqual(
            get_symbol_text_color("variable", colors).getRgb()[:3],
            colors["default"],
        )
        self.assertEqual(
            get_symbol_text_color("constant", colors).getRgb()[:3],
            colors["default"],
        )
        self.assertEqual(
            get_symbol_text_color("yaml", colors).getRgb()[:3],
            colors["keywords"],
        )
        self.assertIn(
            'color:#2c3742',
            format_html_symbol_name(
                "def alpha()",
                "function",
                colors,
            ),
        )
        self.assertIn(
            'color:#4d5863',
            format_html_symbol_name(
                "MAX_VALUE =",
                "constant",
                colors,
            ),
        )

    def test_symbol_breadcrumb_uses_code_theme_color(self):
        if (
            sys.platform == "win32"
            and qt_binding.__binding__ == "PySide2"
            and os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        ):
            self.skipTest("Qt5 Windows offscreen QPA plugin does not rasterize text")
        colors = {
            "window": (30, 30, 30),
            "tab_selected_text": (220, 220, 220),
            "methods": (1, 254, 3),
        }
        widget = BreadcrumbBar(theme_colors=colors)
        widget.setStyleSheet(
            widget.styleSheet()
            + "\nQMenu::item { color: rgb(220, 220, 220); }"
        )
        widget.set_outline_context(
            [{"name": "alpha", "line": 1, "type": "function"}],
            theme_colors=colors,
            line_num=1,
        )
        widget.show()
        self.app.processEvents()
        button = widget.findChildren(BreadcrumbItemWidget)[-1]
        image = QImage(button.size(), QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        button.render(painter, QPoint(0, 0))
        painter.end()

        target = get_symbol_text_color("function", colors)
        rendered_colors = {
            image.pixelColor(x, y).getRgb()[:3]
            for y in range(image.height())
            for x in range(image.width())
        }
        has_theme_green = (
            target.getRgb()[:3] in rendered_colors
            or any(g > max(r, b) + 40 for r, g, b in rendered_colors)
        )
        self.assertTrue(
            has_theme_green,
            f"Expected green-dominant theme color near {target.getRgb()[:3]}, got {rendered_colors}",
        )
        widget.close()
        widget.deleteLater()

    def test_symbol_popup_items_use_code_theme_colors(self):
        colors = {
            "window": (30, 30, 30),
            "tab_selected_text": (220, 220, 220),
            "definition": (254, 1, 3),
            "methods": (1, 254, 3),
        }
        widget = BreadcrumbBar(theme_colors=colors)
        widget.setStyleSheet(
            widget.styleSheet()
            + "\nQMenu::item { color: rgb(220, 220, 220); }"
        )
        widget.set_outline_context(
            [
                {"name": "Example", "line": 1, "type": "class"},
                {"name": "alpha", "line": 2, "type": "function"},
            ],
            theme_colors=colors,
            line_num=1,
        )
        button = widget.findChildren(BreadcrumbItemWidget)[-1]
        popup = button._setup_lazy_popup()
        popup.populate("symbol", siblings=button._siblings)

        item_colors = {
            popup.tree.topLevelItem(index).foreground(0).color().getRgb()[:3]
            for index in range(popup.tree.topLevelItemCount())
        }
        self.assertIn(colors["definition"], item_colors)
        self.assertIn(colors["methods"], item_colors)
        widget.deleteLater()

    def test_symbol_popup_selection_uses_theme_highlight(self):
        colors = {
            "window": (30, 30, 30),
            "highlight_line": (17, 33, 49),
            "definition": (254, 1, 3),
            "methods": (1, 254, 3),
        }
        widget = BreadcrumbBar(theme_colors=colors)
        widget.set_outline_context(
            [
                {"name": "Example", "line": 1, "type": "class"},
                {"name": "alpha", "line": 2, "type": "function"},
            ],
            theme_colors=colors,
            line_num=1,
        )
        button = widget.findChildren(BreadcrumbItemWidget)[-1]
        popup = button._setup_lazy_popup()
        popup.show_for(
            button,
            "symbol",
            button._path_or_data,
            button._siblings,
        )
        self.app.processEvents()
        first_item = popup.tree.topLevelItem(0)
        second_item = popup.tree.topLevelItem(1)
        popup.tree.setCurrentItem(second_item)
        self.app.processEvents()

        image = QImage(
            popup.tree.viewport().size(),
            QImage.Format_ARGB32,
        )
        image.fill(0)
        painter = QPainter(image)
        popup.tree.viewport().render(painter, QPoint(0, 0))
        painter.end()

        first_rect = popup.tree.visualItemRect(first_item)
        second_rect = popup.tree.visualItemRect(second_item)
        highlight = colors["highlight_line"]

        def count_highlight(rect):
            return sum(
                image.pixelColor(x, y).getRgb()[:3] == highlight
                for y in range(rect.top(), rect.bottom() + 1)
                for x in range(rect.left(), rect.right() + 1)
            )

        self.assertEqual(count_highlight(first_rect), 0)
        self.assertGreater(count_highlight(second_rect), 0)
        popup.close()
        widget.deleteLater()

    def test_first_symbol_popup_refines_geometry_after_layout(self):
        symbols = [
            {
                "name": "symbol_{0}".format(index),
                "line": index + 1,
                "type": "function",
            }
            for index in range(6)
        ]
        widget = BreadcrumbBar(font=QFont("Consolas", 18))
        widget.set_outline_context(symbols, line_num=1)
        button = widget.findChildren(BreadcrumbItemWidget)[-1]
        popup = button._setup_lazy_popup()
        popup.populate(
            "symbol",
            button._path_or_data,
            button._siblings,
        )
        popup.show()
        self.app.processEvents()
        settled_row_height = popup.tree.sizeHintForRow(0)
        popup.hide()

        with patch.object(
            popup.tree,
            "sizeHintForRow",
            side_effect=[
                max(1, settled_row_height - 2),
                settled_row_height,
            ],
        ) as size_hint:
            popup.show_for(
                button,
                "symbol",
                button._path_or_data,
                button._siblings,
            )
            self.app.processEvents()
            self.app.processEvents()

        self.assertEqual(size_hint.call_count, 2)
        self.assertEqual(popup.tree.verticalScrollBar().maximum(), 0)
        self.assertFalse(popup.tree.verticalScrollBar().isVisible())
        popup.close()
        widget.deleteLater()

    def test_long_breadcrumb_popup_uses_native_vertical_scrollbar(self):
        symbols = [
            {
                "name": "function_{0}".format(index),
                "line": index + 1,
                "type": "function",
            }
            for index in range(100)
        ]
        widget = BreadcrumbBar()
        widget.set_outline_context(
            symbols,
            line_num=1,
        )
        button = widget.findChildren(BreadcrumbItemWidget)[-1]
        popup = button._setup_lazy_popup()
        popup.show_for(
            button,
            "symbol",
            button._path_or_data,
            button._siblings,
        )
        self.app.processEvents()

        screen_height = QApplication.primaryScreen().availableGeometry().height()
        maximum_height = min(600, max(240, int(screen_height * 0.7)))

        self.assertLessEqual(popup.height(), maximum_height)
        self.assertEqual(popup.tree.columnCount(), 1)
        self.assertTrue(popup.tree.verticalScrollBar().isVisible())
        self.assertGreater(popup.tree.verticalScrollBar().maximum(), 0)
        scroll_bar = popup.tree.verticalScrollBar()
        scroll_before = scroll_bar.value()
        viewport_position = QPoint(5, 5)
        wheel_event = QWheelEvent(
            QPointF(viewport_position),
            QPointF(
                popup.tree.viewport().mapToGlobal(viewport_position)
            ),
            QPoint(),
            QPoint(0, -120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(
            popup.tree.viewport(),
            wheel_event,
        )
        self.assertGreater(scroll_bar.value(), scroll_before)
        popup.close()
        widget.deleteLater()

    def test_unsaved_tab_shows_empty_breadcrumb_indicator(self):
        widget = BreadcrumbBar(fallback_name="New Tab")

        self.assertEqual(widget.findChildren(BreadcrumbItemWidget), [])
        self.assertEqual(
            [label.text() for label in widget.findChildren(QLabel)],
            [">"],
        )
        widget.deleteLater()

    def test_unsaved_tab_symbol_has_no_leading_separator(self):
        widget = BreadcrumbBar(fallback_name="New Tab")
        widget.set_outline_context(
            [{"name": "alpha", "line": 1, "type": "function"}],
            fallback_name="New Tab",
            line_num=1,
        )

        buttons = widget.findChildren(BreadcrumbItemWidget)
        separators = [
            label
            for label in widget.findChildren(QLabel)
            if label.text() == ">"
        ]
        self.assertEqual([button.text() for button in buttons], ["alpha"])
        self.assertEqual(separators, [])
        widget.deleteLater()

    def test_cursor_line_only_rebuilds_when_symbol_chain_changes(self):
        widget = BreadcrumbBar()
        symbols = [
            {"name": "alpha", "line": 1, "type": "function"},
            {"name": "beta", "line": 10, "type": "function"},
        ]
        widget.set_outline_context(symbols, line_num=2)
        rebuilds = []
        original_rebuild = widget.rebuild_breadcrumbs

        def count_rebuilds():
            rebuilds.append(True)
            original_rebuild()

        widget.rebuild_breadcrumbs = count_rebuilds

        widget.set_cursor_line(5)
        self.assertEqual(rebuilds, [])

        widget.set_cursor_line(10)
        self.assertEqual(rebuilds, [True])
        widget.deleteLater()

    def test_breadcrumb_adds_selector_for_active_symbol_contents(self):
        widget = BreadcrumbBar()
        symbols = [
            {
                "name": "class Example",
                "line": 10,
                "type": "class",
                "children": [
                    {"name": "value =", "line": 11, "type": "variable"},
                    {
                        "name": "def run()",
                        "line": 12,
                        "type": "method",
                        "children": [
                            {"name": "result =", "line": 13, "type": "variable"},
                        ],
                    },
                ],
            },
        ]

        widget.set_outline_context(symbols, line_num=10)
        buttons = [
            widget.layout.itemAt(index).widget()
            for index in range(widget.layout.count())
            if isinstance(
                widget.layout.itemAt(index).widget(),
                BreadcrumbItemWidget,
            )
        ]
        self.assertEqual([button.text() for button in buttons], ["Example", "..."])
        self.assertEqual(
            [item["name"] for item in buttons[-1]._siblings],
            ["value =", "def run()"],
        )
        popup = buttons[-1]._setup_lazy_popup()
        popup.populate(
            "symbol",
            buttons[-1]._path_or_data,
            buttons[-1]._siblings,
        )
        self.assertEqual(
            [
                popup.tree.topLevelItem(index).text(0)
                for index in range(popup.tree.topLevelItemCount())
            ],
            ["value", "run()"],
        )

        widget.set_outline_context(symbols, line_num=12)
        buttons = [
            widget.layout.itemAt(index).widget()
            for index in range(widget.layout.count())
            if isinstance(
                widget.layout.itemAt(index).widget(),
                BreadcrumbItemWidget,
            )
        ]
        self.assertEqual(
            [button.text() for button in buttons],
            ["Example", "run()", "..."],
        )
        self.assertEqual(
            [item["name"] for item in buttons[-1]._siblings],
            ["result ="],
        )

        widget.set_outline_context(symbols, line_num=1)
        buttons = [
            widget.layout.itemAt(index).widget()
            for index in range(widget.layout.count())
            if isinstance(
                widget.layout.itemAt(index).widget(),
                BreadcrumbItemWidget,
            )
        ]
        self.assertEqual([button.text() for button in buttons], ["..."])
        self.assertEqual(
            [item["name"] for item in buttons[-1]._siblings],
            ["class Example"],
        )
        widget.deleteLater()

    def test_active_chain_handles_unsorted_symbols(self):
        widget = BreadcrumbBar()
        symbols = [
            {"name": "later", "line": 20, "type": "function"},
            {"name": "first", "line": 1, "type": "function"},
            {"name": "middle", "line": 10, "type": "function"},
        ]

        chain = widget._find_active_chain(symbols, 15)

        self.assertEqual(chain[0][0]["name"], "middle")
        widget.deleteLater()

    def test_active_chain_reuses_precomputed_line_index(self):
        widget = BreadcrumbBar()
        symbols = CountingSymbols([
            {"name": "later", "line": 20, "type": "function"},
            {"name": "first", "line": 1, "type": "function"},
            {"name": "middle", "line": 10, "type": "function"},
        ])
        widget.set_outline_context(symbols, line_num=1)
        indexed_iterations = symbols.iterations

        widget._find_active_chain(symbols, 15)
        widget._find_active_chain(symbols, 20)

        self.assertEqual(symbols.iterations, indexed_iterations)
        widget.deleteLater()


if __name__ == "__main__":
    unittest.main()
