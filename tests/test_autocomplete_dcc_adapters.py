import importlib
import os
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_PREFERRED_BINDING", "PySide6")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

import multi_script_editor  # noqa: E402
from multi_script_editor import managers  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication  # noqa: E402


class DccAdapterAutocompleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _import_adapter(self, name, modules):
        module_name = "multi_script_editor.managers." + name
        previous_module = sys.modules.pop(module_name, None)
        had_attr = hasattr(managers, name)
        previous_attr = getattr(managers, name, None)
        if had_attr:
            delattr(managers, name)

        def restore_module():
            if previous_module is None:
                sys.modules.pop(module_name, None)
            else:
                sys.modules[module_name] = previous_module
            if had_attr:
                setattr(managers, name, previous_attr)
            elif hasattr(managers, name):
                delattr(managers, name)

        self.addCleanup(restore_module)
        script_editor = ModuleType("multi_script_editor.scriptEditor")
        modules = dict(modules)
        modules["multi_script_editor.scriptEditor"] = script_editor
        with patch.dict(sys.modules, modules), patch.object(
            multi_script_editor,
            "scriptEditor",
            script_editor,
            create=True,
        ):
            return importlib.import_module(module_name)

    def test_maya_context_completion_uses_runtime_without_stub_path(self):
        maya = ModuleType("maya")
        maya.__path__ = []
        cmds = ModuleType("maya.cmds")
        mel = ModuleType("maya.mel")
        open_maya_ui = ModuleType("maya.OpenMayaUI")
        open_maya_ui.MQtUtil = SimpleNamespace(mainWindow=lambda: 0)
        cmds.allNodeTypes = lambda: ["mesh", "transform"]
        cmds.ls = lambda: []
        maya.cmds = cmds
        maya.mel = mel

        adapter = self._import_adapter(
            "_maya",
            {
                "maya": maya,
                "maya.cmds": cmds,
                "maya.mel": mel,
                "maya.OpenMayaUI": open_maya_ui,
            },
        )

        items, extra = adapter.completer('cmds.createNode("tr', {})
        self.assertEqual(items, [("transform", "ansform", True)])
        self.assertIsNone(extra)
        self.assertFalse(any("maya_completion" in path for path in sys.path))

    def test_houdini_context_completion_needs_no_snapshot_modules(self):
        hou = ModuleType("hou")

        class Category:
            @staticmethod
            def nodeTypes():
                return {"geo": object(), "grid": object()}

        hou.nodeTypeCategories = lambda: {"Object": Category()}
        hou.node = lambda path: None
        hou.qt = SimpleNamespace(mainWindow=lambda: None)
        sys.modules.pop("toolutils", None)
        sys.modules.pop("soptoolutils", None)

        adapter = self._import_adapter("_houdini", {"hou": hou})

        items, extra = adapter.completer('node.createNode("ge', {})
        self.assertEqual(items, [("geo", "o", True)])
        self.assertIsNone(extra)
        paths, extra = adapter.completer('hou.node("/o', {})
        self.assertEqual(
            paths,
            [("obj", "bj", None), ("out", "ut", None)],
        )
        self.assertIsNone(extra)
        self.assertNotIn("toolutils", sys.modules)
        self.assertNotIn("soptoolutils", sys.modules)

    def test_nuke_context_completion_uses_runtime_nodes(self):
        class Node:
            def __init__(self, name="grade"):
                self._name = name

            def name(self):
                return self._name

            def allKnobs(self):
                return [Node("gain")]

        nuke = ModuleType("nuke")
        nuke.nodes = SimpleNamespace(Blur=object(), Grade=object())
        nuke.allNodes = lambda: [Node()]
        nuke.selectedNodes = lambda: [Node()]
        nukescripts = ModuleType("nukescripts")
        nukescripts.panels = SimpleNamespace(registerWidgetAsPanel=lambda *args: None)

        adapter = self._import_adapter(
            "_nuke",
            {"nuke": nuke, "nukescripts": nukescripts},
        )

        self.assertIn("Blur", adapter.nuke_nodes)
        self.assertEqual(
            adapter.completer('nuke.createNode("Bl', {})[0],
            [("Blur", "ur", True)],
        )
        self.assertEqual(
            adapter.completer('nuke.allNodes(filter="Bl', {})[0],
            [("Blur", "ur", True)],
        )
        self.assertEqual(
            adapter.completer('nuke.selectedNodes(filter="Gr', {})[0],
            [("Grade", "ade", True)],
        )
        self.assertEqual(
            adapter.completer('nuke.toNode("gr', {})[0],
            [("grade", "ade", True)],
        )
        self.assertEqual(
            adapter.completer('node["ga', {"node": Node()})[0],
            [("gain", "in", True)],
        )


if __name__ == "__main__":
    unittest.main()
