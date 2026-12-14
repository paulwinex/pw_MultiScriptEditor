import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget  # noqa: E402
from multi_script_editor.widgets.completeWidget import completeMenuClass  # noqa: E402
from multi_script_editor.widgets.pythonSyntax import design  # noqa: E402


class CompleteWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_hidden_completer_applies_pending_style_before_show(self):
        parent = QWidget()
        editor = Mock()
        editor.font.return_value = QApplication.font()
        editor.moveCompleter = Mock()
        completer = completeMenuClass(parent, editor)

        with patch.object(completer, "setStyleSheet") as set_style:
            completer.updateStyle(style="QListWidget { color: red; }")
            set_style.assert_not_called()

            completer.showMe()

        set_style.assert_called_once_with("QListWidget { color: red; }")
        editor.moveCompleter.assert_called_once_with()
        completer.close()
        completer.deleteLater()
        parent.deleteLater()

    def test_visible_completer_applies_theme_change_immediately(self):
        parent = QWidget()
        editor = Mock()
        editor.font.return_value = QApplication.font()
        completer = completeMenuClass(parent, editor)
        completer.show()
        self.app.processEvents()

        with patch.object(completer, "setStyleSheet") as set_style:
            completer.updateStyle(style="QListWidget { color: blue; }")

        set_style.assert_called_once_with("QListWidget { color: blue; }")
        completer.close()
        completer.deleteLater()
        parent.deleteLater()

    def test_completer_builds_style_from_supplied_theme_colors(self):
        parent = QWidget()
        editor = Mock()
        editor.font.return_value = QApplication.font()
        editor.moveCompleter = Mock()
        completer = completeMenuClass(parent, editor)
        colors = design.getColors("Multi Script Editor")
        colors["completer_background"] = (1, 2, 3)
        colors["completer_alt_background"] = (4, 5, 6)

        completer.updateStyle(colors=colors)
        completer.showMe()

        self.assertIn("background-color: #010203", completer.styleSheet())
        self.assertIn("alternate-background-color: #040506", completer.styleSheet())
        completer.close()
        completer.deleteLater()
        parent.deleteLater()

    def test_completion_rows_store_theme_backgrounds_for_host_delegates(self):
        editor = Mock()
        editor.font.return_value = QApplication.font()
        completer = completeMenuClass(editor=editor)
        completer.showMe = Mock()
        colors = design.getColors("Multi Script Editor")
        colors["completer_background"] = (1, 2, 3)
        colors["completer_alt_background"] = (4, 5, 6)

        completer.updateStyle(colors=colors)
        completer.updateCompleteList(
            [SimpleNamespace(name="Alpha"), SimpleNamespace(name="Beta")]
        )

        self.assertEqual(completer.item(0).background().color().name(), "#010203")
        self.assertEqual(completer.item(1).background().color().name(), "#040506")
        completer.deleteLater()

    def test_initial_open_triggers_docstring_request_and_tooltip(self):
        parent = QWidget()
        editor = Mock()
        editor.font.return_value = QApplication.font()
        editor.moveCompleter = Mock()
        editor.p = SimpleNamespace(
            show_docstrings_act=SimpleNamespace(isChecked=lambda: True)
        )
        completer = completeMenuClass(parent, editor)
        try:
            requests = []
            comp = SimpleNamespace(
                name="alpha_func",
                request_docstring=lambda cb: requests.append(cb),
                docstring=lambda: "Alpha documentation",
            )

            completer.updateCompleteList([comp])
            self.app.processEvents()

            self.assertTrue(completer.isVisible())
            self.assertEqual(len(requests), 1)
            self.assertTrue(completer.doc_tooltip.isVisible())
            self.assertEqual(completer.doc_tooltip.text(), "Alpha documentation")
        finally:
            completer.close()
            completer.deleteLater()
            parent.deleteLater()
            self.app.processEvents()

    def test_initial_open_measures_width_with_pending_stylesheet_font(self):
        parent = QWidget()
        editor = Mock()
        editor.font.return_value = QApplication.font()
        editor.moveCompleter = Mock()
        small = completeMenuClass(parent, editor)
        large = completeMenuClass(parent, editor)
        try:
            items = [SimpleNamespace(name="x" * 60)]
            small.updateStyle(style="QListWidget { font-size: 9pt; }")
            large.updateStyle(style="QListWidget { font-size: 24pt; }")

            small.updateCompleteList(items)
            large.updateCompleteList(items)

            self.assertGreater(large.width(), small.width())
        finally:
            small.close()
            large.close()
            small.deleteLater()
            large.deleteLater()
            parent.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
