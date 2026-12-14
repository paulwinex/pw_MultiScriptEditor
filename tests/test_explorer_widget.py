import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QFileSystemModel  # noqa: E402
from multi_script_editor.vendor.Qt.QtCore import QEvent, QPoint  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QFocusEvent  # noqa: E402
from multi_script_editor.widgets import explorerWidget  # noqa: E402


class ExplorerFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_supported_extensions_are_cached(self):
        model = explorerWidget.FileSystemFilterProxyModel()

        with patch.object(
            explorerWidget,
            "get_supported_extensions",
            return_value={".py"},
        ) as get_extensions:
            self.assertEqual(model._get_supported_extensions(), {".py"})
            self.assertEqual(model._get_supported_extensions(), {".py"})
            self.assertEqual(get_extensions.call_count, 1)

        model.deleteLater()

    def test_explorer_uses_shared_file_browser_tree(self):
        widget = explorerWidget.ExplorerWidget()

        self.assertIsInstance(
            widget.tree_view,
            explorerWidget.FileBrowserTree,
        )
        self.assertIs(widget.fs_model, widget.tree_view.fs_model)
        self.assertIs(
            widget.proxy_model,
            widget.tree_view.proxy_model,
        )
        widget.deleteLater()

    def test_cache_artifacts_are_hidden_only_in_supported_files_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "module.py").touch()
            Path(directory, "module.PYC").touch()
            Path(directory, "notes.bin").touch()
            cache_directory = Path(directory, "__pycache__")
            cache_directory.mkdir()
            Path(cache_directory, "module.cpython-310.pyc").touch()

            source_model = QFileSystemModel()
            source_model.setRootPath(directory)
            proxy_model = explorerWidget.FileSystemFilterProxyModel()
            proxy_model.setSourceModel(source_model)
            source_root = source_model.index(directory)

            def visible_names():
                for _attempt in range(100):
                    self.app.processEvents()
                    if source_model.rowCount(source_root) >= 4:
                        break
                return {
                    source_model.fileName(source_model.index(row, 0, source_root))
                    for row in range(source_model.rowCount(source_root))
                    if proxy_model.filterAcceptsRow(row, source_root)
                }

            proxy_model.setFilterSupportedOnly(False)
            self.assertEqual(
                visible_names(),
                {"__pycache__", "module.py", "module.PYC", "notes.bin"},
            )

            proxy_model.setFilterSupportedOnly(True)
            self.assertEqual(visible_names(), {"module.py"})
            proxy_model.deleteLater()
            source_model.deleteLater()

    def test_proxy_rows_keep_filtered_dirs_and_unsupported_only_dirs_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "module.py").touch()
            Path(directory, "module.PYC").touch()
            Path(directory, "notes.bin").touch()

            cache_dir = Path(directory, "__pycache__")
            cache_dir.mkdir()
            Path(cache_dir, "mod.py").touch()
            nested_cache = cache_dir / "nested"
            nested_cache.mkdir()
            Path(nested_cache, "mod.py").touch()

            only_images = Path(directory, "only_images")
            only_images.mkdir()
            Path(only_images, "a.png").touch()

            src_dir = Path(directory, "src")
            src_dir.mkdir()
            Path(src_dir, "app.py").touch()

            source_model = QFileSystemModel()
            source_model.setRootPath(directory)
            proxy_model = explorerWidget.FileSystemFilterProxyModel()
            proxy_model.setSourceModel(source_model)
            source_root = source_model.index(directory)

            def wait_loaded(parent_index, expected_count):
                for _attempt in range(200):
                    if source_model.canFetchMore(parent_index):
                        source_model.fetchMore(parent_index)
                    self.app.processEvents()
                    if source_model.rowCount(parent_index) >= expected_count:
                        break

            wait_loaded(source_root, 6)
            wait_loaded(source_model.index(str(cache_dir)), 2)
            wait_loaded(source_model.index(str(nested_cache)), 1)
            wait_loaded(source_model.index(str(only_images)), 1)
            wait_loaded(source_model.index(str(src_dir)), 1)

            def proxy_root_names():
                proxy_root = proxy_model.mapFromSource(source_root)
                self.assertTrue(proxy_root.isValid())
                return {
                    proxy_model.data(proxy_model.index(row, 0, proxy_root))
                    for row in range(proxy_model.rowCount(proxy_root))
                }

            try:
                proxy_model.setFilterSupportedOnly(True)
                self.app.processEvents()
                self.assertEqual(proxy_root_names(), {"module.py", "src"})

                proxy_model.setFilterFixedString("mod")
                self.app.processEvents()
                self.assertEqual(proxy_root_names(), {"module.py"})

                proxy_model.setFilterFixedString("")
                proxy_model.setFilterSupportedOnly(False)
                self.app.processEvents()
                self.assertEqual(
                    proxy_root_names(),
                    {
                        "__pycache__",
                        "module.py",
                        "module.PYC",
                        "notes.bin",
                        "only_images",
                        "src",
                    },
                )
            finally:
                proxy_model.deleteLater()
                source_model.deleteLater()
                self.app.processEvents()

    def test_select_file_reuses_current_root_and_skips_retries(self):
        with tempfile.TemporaryDirectory() as directory:
            filepath = os.path.join(directory, "example.py")
            Path(filepath).touch()
            widget = explorerWidget.ExplorerWidget(root_path=directory)
            widget._current_root = os.path.abspath(directory)

            with (
                patch.object(widget, "set_root_path") as set_root,
                patch.object(
                    widget,
                    "_select_and_highlight_file",
                    return_value=True,
                ) as select_file,
                patch.object(explorerWidget.QTimer, "singleShot") as single_shot,
            ):
                widget.select_file(filepath)

            set_root.assert_not_called()
            select_file.assert_called_once_with(os.path.abspath(filepath))
            single_shot.assert_not_called()
            self.assertIsNone(widget._pending_select_file)
            widget.deleteLater()

    def test_stale_selection_retry_is_ignored(self):
        widget = explorerWidget.ExplorerWidget()
        widget._pending_select_file = "current.py"

        with patch.object(widget, "_select_and_highlight_file") as select_file:
            widget._retry_pending_selection("previous.py")

        select_file.assert_not_called()
        widget.deleteLater()

    def test_compare_action_requires_two_items_of_the_same_kind(self):
        with tempfile.TemporaryDirectory() as directory:
            file_paths = [
                os.path.join(directory, "first.py"),
                os.path.join(directory, "second.py"),
            ]
            for path in file_paths:
                Path(path).touch()
            folder_paths = [
                os.path.join(directory, "first"),
                os.path.join(directory, "second"),
            ]
            for path in folder_paths:
                Path(path).mkdir()

            tree = explorerWidget.FileBrowserTree()
            selections = (
                (file_paths, "Compare files"),
                (folder_paths, "Compare folders"),
                ([file_paths[0], folder_paths[0]], None),
            )
            with patch.object(
                explorerWidget.DiffManager,
                "run_diff",
            ) as run_diff:
                for selected_paths, expected_label in selections:
                    menu = explorerWidget.QMenu(tree)
                    tree._populate_multi_path_menu(menu, selected_paths)
                    actions = {
                        action.text(): action
                        for action in menu.actions()
                    }

                    if expected_label:
                        actions[expected_label].trigger()
                        run_diff.assert_called_once_with(
                            selected_paths[0],
                            selected_paths[1],
                            parent=tree,
                        )
                        run_diff.reset_mock()
                    else:
                        self.assertNotIn("Compare files", actions)
                        self.assertNotIn("Compare folders", actions)

                    menu.deleteLater()
            tree.deleteLater()

    def test_file_browser_tree_owns_path_filter(self):
        tree = explorerWidget.FileBrowserTree()
        font = tree.font()
        font.setFamily("Courier New")
        font.setPointSize(17)

        tree.setFont(font)
        tree.filter_edit.setText("alpha")

        self.assertEqual(tree.proxy_model._filter_text, "alpha")
        self.assertEqual(tree.filter_edit.font().family(), "Courier New")
        self.assertEqual(tree.filter_edit.font().pointSize(), 17)
        self.assertEqual(
            tree.filter_edit.placeholderText(),
            "Filter paths...",
        )
        self.assertGreater(tree.viewportMargins().top(), 0)
        tree.deleteLater()

    def test_copy_file_path_writes_to_output(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "example.py")
            Path(file_path).touch()
            main_window = Mock()
            main_window.out = Mock()

            class Handler:
                def window(self):
                    return main_window

            tree = explorerWidget.FileBrowserTree(
                action_handler=Handler(),
            )
            menu = explorerWidget.QMenu(tree)
            tree._populate_single_path_menu(
                menu,
                file_path,
                explorerWidget.QModelIndex(),
            )
            copy_action = next(
                action
                for action in menu.actions()
                if action.statusTip()
                == "Copy the absolute file path to clipboard"
            )

            copy_action.trigger()

            normalized_path = os.path.normpath(file_path)
            self.assertEqual(
                explorerWidget.QApplication.clipboard().text(),
                normalized_path,
            )
            main_window.out.showMessage.assert_called_once_with(
                "File path: %s" % normalized_path
            )
            tree.deleteLater()

    def test_context_menu_close_clears_status_tip(self):
        main_window = Mock()
        main_window._show_status_tips = True

        class Handler:
            def window(self):
                return main_window

        tree = explorerWidget.FileBrowserTree(
            action_handler=Handler(),
        )
        selected_path = os.path.normpath("example.py")
        menu = explorerWidget.QMenu(tree)

        def close_menu(_position):
            action = next(
                action
                for action in menu.actions()
                if action.statusTip()
            )
            menu.hovered.emit(action)
            menu.aboutToHide.emit()

        with patch.object(
            tree,
            "_selected_paths",
            return_value=(
                [selected_path],
                explorerWidget.QModelIndex(),
            ),
        ), patch.object(
            explorerWidget,
            "QMenu",
            return_value=menu,
        ), patch.object(
            menu,
            "exec_",
            side_effect=close_menu,
        ):
            tree.show_context_menu(QPoint())

        main_window.statusBar().showMessage.assert_called_once()
        main_window.statusBar().clearMessage.assert_called_once_with()
        tree.deleteLater()

    def test_file_browser_focus_out_clears_status_tip(self):
        main_window = Mock()

        class Handler:
            def window(self):
                return main_window

        tree = explorerWidget.FileBrowserTree(
            action_handler=Handler(),
        )

        tree.focusOutEvent(QFocusEvent(QEvent.FocusOut))

        main_window.statusBar().clearMessage.assert_called_once_with()
        tree.deleteLater()


if __name__ == "__main__":
    unittest.main()
