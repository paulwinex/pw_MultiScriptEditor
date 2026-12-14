import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtGui import QIcon  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication  # noqa: E402
from multi_script_editor.widgets.completeWidget import completeMenuClass  # noqa: E402


class CompleteWidgetIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_completion_types_use_shared_symbol_icons(self):
        menu = completeMenuClass(editor=Mock())
        menu.showMe = Mock()
        completions = [
            SimpleNamespace(name="Class", type="class"),
            SimpleNamespace(name="Function", type="function"),
            SimpleNamespace(name="Property", type="property"),
            SimpleNamespace(name="Module", type="module"),
        ]

        with patch(
            'multi_script_editor.widgets.completeWidget.get_symbol_type_icon',
            return_value=QIcon(),
        ) as get_icon:
            menu.updateCompleteList(completions)

        self.assertEqual(menu.iconSize().width(), 20)
        self.assertEqual(menu.iconSize().height(), 20)
        self.assertTrue(menu.uniformItemSizes())
        self.assertEqual(
            [call.args[0] for call in get_icon.call_args_list],
            ['class', 'function', 'variable', 'constant'],
        )
        menu.deleteLater()


if __name__ == "__main__":
    unittest.main()
