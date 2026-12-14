import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.autocomplete_provider import AutocompleteProvider  # noqa: E402


class RuntimeAutocompleteTests(unittest.TestCase):
    def setUp(self):
        self.maya = ModuleType("maya")
        self.cmds = ModuleType("maya.cmds")
        self.mel = ModuleType("maya.mel")
        self.qt = ModuleType("PySide6")
        self.widgets = ModuleType("PySide6.QtWidgets")

        def sphere():
            """Create a sphere."""

        def mel_eval():
            """Evaluate MEL."""

        class QWidget:
            pass

        self.cmds.sphere = sphere
        self.mel.eval = mel_eval
        self.widgets.QWidget = QWidget
        self.maya.cmds = self.cmds
        self.maya.mel = self.mel
        self.qt.QtWidgets = self.widgets
        self.modules = {
            "maya": self.maya,
            "maya.cmds": self.cmds,
            "maya.mel": self.mel,
            "PySide6": self.qt,
            "PySide6.QtWidgets": self.widgets,
        }

    def _complete(self, text, line, column):
        provider = AutocompleteProvider()
        jedi = Mock()
        provider._jedi = jedi
        with patch.dict(sys.modules, self.modules):
            items = provider.get_completions(text, line, column)
        jedi.Script.assert_not_called()
        jedi.Interpreter.assert_not_called()
        return {item.name for item in items}

    def test_from_maya_import_cmds_completes_sphere(self):
        text = "from maya import cmds\ncmds."
        self.assertIn("sphere", self._complete(text, 2, 5))

    def test_from_maya_import_mel_completes_eval(self):
        text = "from maya import mel\nmel."
        self.assertIn("eval", self._complete(text, 2, 4))

    def test_from_pyside6_qtwidgets_completes_qwidget(self):
        text = "from PySide6.QtWidgets import"
        self.assertIn("QWidget", self._complete(text, 1, len(text)))

    def test_import_alias_completes_eval(self):
        text = "import maya.mel as mel\nmel."
        self.assertIn("eval", self._complete(text, 2, 4))


if __name__ == "__main__":
    unittest.main()
