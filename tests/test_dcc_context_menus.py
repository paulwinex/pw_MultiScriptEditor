import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from multi_script_editor.vendor.Qt.QtCore import QPoint
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget


def _get_app():
    return QApplication.instance() or QApplication([])


def _ensure_nuke_mocks():
    """Install minimal fake nuke/nukescripts modules so _nuke can be imported."""
    nuke_mod = sys.modules.get("nuke")
    if nuke_mod is None:
        nuke_mod = types.ModuleType("nuke")
        nuke_mod.nodes = types.SimpleNamespace(Blur=object, Grade=object)
        nuke_mod.selectedNodes = MagicMock(return_value=[])
        nuke_mod.allNodes = MagicMock(return_value=[])
        nuke_mod.toNode = MagicMock(return_value=None)
        nuke_mod.message = MagicMock()
        sys.modules["nuke"] = nuke_mod

    if "nukescripts" not in sys.modules:
        nukescripts_mod = types.ModuleType("nukescripts")
        nukescripts_mod.panels = MagicMock()
        sys.modules["nukescripts"] = nukescripts_mod

    return nuke_mod


def _ensure_maya_mocks():
    """Install minimal fake maya modules so _maya can be imported outside Maya."""
    maya_mod = sys.modules.get("maya")
    if maya_mod is None:
        maya_mod = types.ModuleType("maya")
        sys.modules["maya"] = maya_mod

    if "maya.OpenMayaUI" not in sys.modules:
        omui_mod = types.ModuleType("maya.OpenMayaUI")
        omui_mod.MQtUtil = MagicMock()
        sys.modules["maya.OpenMayaUI"] = omui_mod
        maya_mod.OpenMayaUI = omui_mod

    if not hasattr(maya_mod, "cmds"):
        cmds_mod = MagicMock()
        cmds_mod.resourceManager.return_value = ["pythonFamily.png"]
        cmds_mod.tabLayout.return_value = "Custom"
        cmds_mod.shelfLayout.return_value = 32
        maya_mod.cmds = cmds_mod
        sys.modules["maya.cmds"] = cmds_mod

    if not hasattr(maya_mod, "mel"):
        mel_mod = MagicMock()
        mel_mod.eval.return_value = "ShelfLayout"
        maya_mod.mel = mel_mod
        sys.modules["maya.mel"] = mel_mod

    return maya_mod


def _ensure_hou_mocks():
    """Install minimal fake hou module so _houdini can be imported outside Houdini."""
    hou_mod = sys.modules.get("hou")
    if hou_mod is None:
        hou_mod = types.ModuleType("hou")
        hou_mod.Parm = type("Parm", (), {})
        hou_mod.HDASection = type("HDASection", (), {})
        hou_mod.selectedNodes = MagicMock(return_value=[])
        hou_mod.parm = MagicMock(return_value=None)
        hou_mod.sessionModuleSource = MagicMock(return_value="")
        hou_mod.setSessionModuleSource = MagicMock()
        hou_mod.ui = MagicMock()
        sys.modules["hou"] = hou_mod
    return hou_mod


class _DummyEditor(QWidget):
    def __init__(self):
        super().__init__()
        self.ver = "1.0"
        self.out = MagicMock()
        self.tab = MagicMock()
        self.tab.currentTabName.return_value = "New Tab"
        self.tab.getCurrentText.return_value = "print('hello')"
        self.inserted = []

    def insertText(self, text):
        self.inserted.append(text)
        self.tab.addToCurrent(text)


class NukeContextMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_app()
        cls.nuke_mod = _ensure_nuke_mocks()
        from multi_script_editor.managers import _nuke

        cls._nuke = _nuke

    def test_node_to_code_inserts_selected_nodes(self):
        editor = _DummyEditor()
        menu = self._nuke.contextMenu(editor)
        node1 = MagicMock()
        node1.name.return_value = "Blur1"
        node2 = MagicMock()
        node2.name.return_value = "Grade1"
        self.nuke_mod.selectedNodes.return_value = [node1, node2]

        menu.nodeToCode()

        self.assertEqual(
            editor.inserted,
            ["nuke.toNode('Blur1')\nnuke.toNode('Grade1')"],
        )

    def test_nodes_from_clipboard_handles_windows_crlf_and_lf(self):
        editor = _DummyEditor()
        menu = self._nuke.contextMenu(editor)
        clipboard_text = "Blur {\r\n name Blur1\r\n}\r\nGrade {\n name Grade2\n}\r\n"
        QApplication.clipboard().setText(clipboard_text)

        menu.nodesFromClipboard()

        editor.tab.addToCurrent.assert_any_call('nuke.toNode("Blur1")\n')
        editor.tab.addToCurrent.assert_any_call('nuke.toNode("Grade2")\n')
        self.assertEqual(editor.tab.addToCurrent.call_count, 2)

    def test_select_dialog_inherits_parent_has_status_tip_and_defaults_first_row(self):
        editor = _DummyEditor()
        dialog = self._nuke.selectDialog(
            ["knobA", "knobB"],
            "Select Python Knob",
            sel="nonexistent",
            parent=editor,
        )

        self.assertIs(dialog.parent(), editor)
        self.assertTrue(bool(dialog.btn.statusTip()))
        self.assertIsNotNone(dialog.list.currentItem())
        self.assertEqual(dialog.list.currentItem().text(), "knobA")

    def test_read_and_save_pyscript_knob_use_selected_knob(self):
        editor = _DummyEditor()
        menu = self._nuke.contextMenu(editor)

        knob = MagicMock()
        knob.Class.return_value = "PyScript_Knob"
        knob.name.return_value = "run_btn"
        knob.value.return_value = "print('from knob')"
        node = MagicMock()
        node.name.return_value = "NoOp1"
        node.knobs.return_value = {"run_btn": knob}
        knob.node.return_value = node
        self.nuke_mod.selectedNodes.return_value = [node]

        with patch.object(
            self._nuke.selectDialog, "exec", create=True, return_value=1
        ), patch.object(self._nuke.selectDialog, "exec_", create=True, return_value=1):
            menu.readPyScriptKnob()
            editor.tab.addNewTab.assert_called_once_with(
                "NoOp1 | run_btn", "print('from knob')"
            )

            editor.tab.getCurrentText.return_value = "print('saved')"
            menu.saveToKnob()
            knob.setValue.assert_called_once_with("print('saved')")

    def test_nuke_output_log_escapes_ampersands(self):
        editor = _DummyEditor()
        menu = self._nuke.contextMenu(editor)
        texts = [act.text() for act in menu.dcc_log_menu.actions()]
        self.assertIn("Warnings && errors only", texts)
        self.assertIn("Errors && Warnings (stderr)", texts)


class MayaContextMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_app()
        cls.maya_mod = _ensure_maya_mocks()
        from multi_script_editor.managers import _maya

        cls._maya = _maya

    def test_center_on_parent_uses_parent_global_center(self):
        editor = _DummyEditor()
        editor.resize(400, 300)
        editor.move(100, 120)
        dialog = self._maya.saveToShelfClass(editor)

        expected_center = editor.mapToGlobal(editor.rect().center())
        actual_center = dialog.frameGeometry().center()
        delta = actual_center - expected_center
        self.assertLessEqual(abs(delta.x()), 2)
        self.assertLessEqual(abs(delta.y()), 2)

    def test_get_icons_handles_none_resource_manager(self):
        editor = _DummyEditor()
        self.maya_mod.cmds.resourceManager.return_value = None
        icons_widget = self._maya.mayaIconsClass(editor, auto_load=False)
        res, files = icons_widget.getIcons()
        self.assertEqual(res, [])
        self.assertIsInstance(files, list)

    def test_maya_output_log_escapes_ampersands(self):
        editor = _DummyEditor()
        menu = self._maya.contextMenu(editor)
        texts = [act.text() for act in menu.dcc_log_menu.actions()]
        self.assertIn("Warnings && errors only", texts)
        self.assertIn("Info && Display", texts)


class HoudiniContextMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_app()
        cls.hou_mod = _ensure_hou_mocks()
        from multi_script_editor.managers import _houdini

        cls._houdini = _houdini

    def test_read_and_save_hou_session(self):
        editor = _DummyEditor()
        menu = self._houdini.contextMenu(editor)

        self.hou_mod.sessionModuleSource.return_value = "x = 42"
        menu.readFromSession()
        editor.tab.addNewTab.assert_called_once_with("hou.session", "x = 42")

        editor.tab.getCurrentText.return_value = "x = 99"
        menu.saveToSession()
        self.hou_mod.setSessionModuleSource.assert_called_once_with("x = 99")

    def test_save_to_node_preselects_python_sop_for_python_tab(self):
        editor = _DummyEditor()
        editor.tab.currentTabName.return_value = "python1|python"
        editor.tab.getCurrentText.return_value = "print('sop')"
        menu = self._houdini.contextMenu(editor)

        node = MagicMock()
        node.path.return_value = "/obj/geo1/python1"
        node.type.return_value.definition.return_value = None
        py_parm = self._houdini.hou.Parm()
        py_parm.set = MagicMock()
        self.hou_mod.selectedNodes.return_value = [node]
        self.hou_mod.parm.return_value = py_parm
        self.hou_mod.ui.selectFromList.return_value = (0,)

        menu.saveToNode()

        self.hou_mod.ui.selectFromList.assert_called_once_with(
            ["PythonSOP"], default_choices=(0,), exclusive=1
        )
        py_parm.set.assert_called_once_with("print('sop')")
