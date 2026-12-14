import sys
import types
from unittest.mock import MagicMock

from multi_script_editor.vendor.Qt.QtCore import Qt
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget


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
        cmds_mod.resourceManager.return_value = ["pythonFamily.png", "polyCube.png"]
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


class _DummyParent(QWidget):
    def __init__(self):
        super().__init__()
        self.out = MagicMock()
        self.tab = MagicMock()
        self.tab.getCurrentText.return_value = "print('hello')"


def test_save_to_shelf_defers_icon_loading(monkeypatch):
    app = QApplication.instance() or QApplication([])
    maya_mod = _ensure_maya_mocks()
    maya_mod.cmds.resourceManager.return_value = ["pythonFamily.png", "polyCube.png"]
    maya_mod.cmds.resourceManager.reset_mock()
    maya_mod.cmds.shelfButton.reset_mock()

    from multi_script_editor.managers import _maya

    parent = _DummyParent()
    dialog = _maya.saveToShelfClass(parent)

    # Icons must NOT be queried or shown when the dialog opens
    assert maya_mod.cmds.resourceManager.call_count == 0
    assert dialog.listWidget.isHidden()
    assert dialog.listWidget.count() == 0
    assert dialog.iconButton.statusTip()
    assert dialog.pushButton.statusTip()

    # Clicking the icon button loads icons once and reveals the list
    dialog.iconButton.click()
    assert maya_mod.cmds.resourceManager.call_count == 1
    assert not dialog.listWidget.isHidden()
    assert dialog.listWidget.count() >= 2

    # Toggling again hides the list without re-scanning icons
    dialog.iconButton.click()
    assert maya_mod.cmds.resourceManager.call_count == 1
    assert dialog.listWidget.isHidden()

    # Saving without a selected icon falls back to pythonFamily.png
    dialog.lineEdit.setText("MyTool")
    dialog.createButton()
    maya_mod.cmds.shelfButton.assert_called_once()
    kwargs = maya_mod.cmds.shelfButton.call_args.kwargs
    assert kwargs["label"] == "MyTool"
    assert kwargs["image1"] == "pythonFamily.png"

    # Selecting an icon uses its UserRole path when saving
    maya_mod.cmds.shelfButton.reset_mock()
    dialog.iconButton.click()
    item = dialog.listWidget.item(0)
    expected_icon = item.data(Qt.UserRole)
    item.setSelected(True)
    dialog.listWidget.itemClicked.emit(item)
    dialog.createButton()
    maya_mod.cmds.shelfButton.assert_called_once()
    assert maya_mod.cmds.shelfButton.call_args.kwargs["image1"] == expected_icon
    assert app is not None
