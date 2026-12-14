import sys
import types
from unittest.mock import MagicMock

import pytest

from multi_script_editor import managers
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import QEvent, QSize
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget


@pytest.fixture(autouse=True)
def _restore_maya_sys_modules():
    """Restore sys.modules['maya*'] and managers._maya entries after each test."""
    saved = {
        k: v
        for k, v in sys.modules.items()
        if k == "maya" or k.startswith("maya.") or k == "multi_script_editor.managers._maya"
    }
    had_attr = hasattr(managers, "_maya")
    saved_attr = getattr(managers, "_maya", None)
    try:
        yield
    finally:
        for k in list(sys.modules):
            if k == "maya" or k.startswith("maya.") or k == "multi_script_editor.managers._maya":
                sys.modules.pop(k, None)
        sys.modules.update(saved)
        if had_attr:
            setattr(managers, "_maya", saved_attr)
        elif hasattr(managers, "_maya"):
            delattr(managers, "_maya")


@pytest.fixture
def isolated_editor(tmp_path):
    app = QApplication.instance() or QApplication([])
    editor = scriptEditorClass(settings_dir=str(tmp_path))
    editor.clearHistory()
    try:
        yield editor
    finally:
        for index in range(editor.tab.count()):
            editor.tab.widget(index).edit.document().setModified(False)
        editor.saveSession = lambda *args, **kwargs: None
        editor.checkUnsavedChanges = lambda: True
        editor.close()
        editor.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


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
        cmds_mod.__name__ = "maya.cmds"
        cmds_mod.resourceManager.return_value = ["pythonFamily.png", "polyCube.png"]
        cmds_mod.tabLayout.return_value = "Custom"
        cmds_mod.shelfLayout.return_value = 32
        maya_mod.cmds = cmds_mod
        sys.modules["maya.cmds"] = cmds_mod

    if not hasattr(maya_mod, "mel"):
        mel_mod = MagicMock()
        mel_mod.__name__ = "maya.mel"
        mel_mod.eval.return_value = "ShelfLayout"
        maya_mod.mel = mel_mod
        sys.modules["maya.mel"] = mel_mod

    sys.modules.pop("multi_script_editor.managers._maya", None)
    if hasattr(managers, "_maya"):
        delattr(managers, "_maya")
    return maya_mod


class _DummyParent(QWidget):
    def __init__(self):
        super().__init__()
        self.ver = "test"
        self.out = MagicMock()
        self.tab = MagicMock()
        self.tab.getCurrentText.return_value = 'polySphere -r 1;'


def test_maya_menu_new_mel_tab_action():
    app = QApplication.instance() or QApplication([])
    _ensure_maya_mocks()
    from multi_script_editor.managers import _maya

    parent = _DummyParent()
    menu = _maya.mayaMenuClass(parent)
    assert hasattr(menu, "new_mel_tab_act")
    assert menu.new_mel_tab_act.text() == "New MEL Tab"
    assert menu.new_mel_tab_act.statusTip()
    assert not menu.new_mel_tab_act.icon().isNull()

    menu.new_mel_tab_act.trigger()
    parent.tab.addNewMelTab.assert_called_once_with()
    assert app is not None


def test_add_new_mel_tab_naming_highlighter_and_icon(isolated_editor):
    editor = isolated_editor
    tab = editor.tab

    edit1 = tab.addNewMelTab()
    idx1 = tab.currentIndex()
    cont1 = tab.widget(idx1)

    assert tab.tabText(idx1) == "MEL 1"
    assert cont1.language == "mel"
    assert cont1.effective_extension() == ".mel"
    assert cont1.is_mel() is True
    assert edit1.comment_prefix == "//"
    assert edit1.hgl.__class__.__name__ == "MelHighlighterClass"
    assert not tab.tabIcon(idx1).isNull()

    # Verify MEL tab icon is colored (teal/cyan) rather than greyscale
    icon_img = tab.tabIcon(idx1).pixmap(QSize(14, 14)).toImage()
    chromatic_teal = any(
        icon_img.pixelColor(x, y).alpha() > 0
        and max(icon_img.pixelColor(x, y).red(), icon_img.pixelColor(x, y).green(), icon_img.pixelColor(x, y).blue())
        - min(icon_img.pixelColor(x, y).red(), icon_img.pixelColor(x, y).green(), icon_img.pixelColor(x, y).blue()) > 40
        and icon_img.pixelColor(x, y).green() > icon_img.pixelColor(x, y).red()
        and icon_img.pixelColor(x, y).blue() > icon_img.pixelColor(x, y).red()
        for x in range(icon_img.width())
        for y in range(icon_img.height())
    )
    assert chromatic_teal is True

    # Dedicated output composes both icons without clearing the Maya icon
    cont1.has_dedicated_output = True
    tab.update_tab_output_indicator(idx1)
    combined_icon = tab.tabIcon(idx1)
    assert not combined_icon.isNull()
    assert combined_icon.actualSize(QSize(32, 16)).width() >= 28

    # Second MEL tab increments counter
    tab.addNewMelTab()
    idx2 = tab.currentIndex()
    assert tab.tabText(idx2) == "MEL 2"


def test_mel_tab_execution_autocomplete_lint_and_status_bar(isolated_editor, monkeypatch):
    maya_mod = _ensure_maya_mocks()
    maya_mod.mel.eval.reset_mock()
    maya_mod.mel.eval.return_value = "pSphere1"

    from multi_script_editor import managers

    monkeypatch.setattr(managers, "context", "maya")

    editor = isolated_editor
    editor._isolated = False
    tab = editor.tab
    tab.addNewMelTab(text='polySphere -n "pSphere1";')
    editor._updateStatusBarInfo()

    assert editor.lbl_lang.text() == "MEL"
    assert editor.execAll_act.isEnabled() is True

    # Execution routes to maya.mel.eval instead of Python ExecutionManager
    py_run = MagicMock()
    monkeypatch.setattr(editor._presenter.execution_manager, "run_command", py_run)
    editor.recordExecutionTime_act.setChecked(True)
    editor.echo_code_act.setChecked(False)
    editor.clearHistory()
    success = editor._presenter.handle_execute_command('polySphere -n "pSphere1";', language=None)
    assert success is True
    maya_mod.mel.eval.assert_called_once_with('polySphere -n "pSphere1";')
    py_run.assert_not_called()

    out_lines = [line for line in editor.out.toPlainText().splitlines() if line.strip()]
    assert out_lines[0].startswith("// #1 · MEL 1 · Start ")
    assert out_lines[1] == "// Result: pSphere1"
    assert out_lines[2].startswith("// #1 · MEL 1 · Elapsed ")

    # MEL result/error formatting helpers
    assert editor._presenter._format_mel_result(["pSphere1", "polySphere1"]) == "// Result: pSphere1 polySphere1"
    assert editor._presenter._format_mel_result(True) == "// Result: 1"
    assert editor._presenter._format_mel_result("line1\nline2") == "// Result: line1\n// line2"
    assert editor._presenter._format_mel_error("bad\ndetail") == "// Error: bad\n// detail"

    # Bare MEL variable selection wraps in print(...) while full statements stay unchanged
    maya_mod.mel.eval.reset_mock()
    editor.echo_code_act.setChecked(True)
    editor.clearHistory()
    assert editor._presenter.handle_execute_command("$test", language=None) is True
    maya_mod.mel.eval.assert_called_with("print($test);")
    assert "print($test);" in editor.out.toPlainText()

    assert editor._presenter.handle_execute_command(" $test; ", language=None) is True
    maya_mod.mel.eval.assert_called_with("print($test);")

    assert editor._presenter.handle_execute_command("$items[0]", language=None) is True
    maya_mod.mel.eval.assert_called_with("print($items[0]);")

    assert editor._presenter.handle_execute_command('string $test = "dsd";', language=None) is True
    maya_mod.mel.eval.assert_called_with('string $test = "dsd";')

    # Autocomplete returns MEL completions and linter skips Python checks on MEL tabs
    maya_mod.cmds.help.return_value = ["polySphere", "polyCube"]
    mel_items = editor._presenter.request_autocomplete("poly", 1, 4, {}, False, "maya")
    assert any(item.name == "polySphere" for item in mel_items)
    editor.show_syntax_errors = MagicMock()
    editor._presenter.request_lint("string $a = 1;")
    editor.show_syntax_errors.assert_called_once_with({})


@pytest.mark.parametrize("saved_source", [False, True])
def test_duplicate_mel_tab_preserves_language(isolated_editor, monkeypatch, tmp_path, saved_source):
    maya_mod = _ensure_maya_mocks()
    maya_mod.mel.eval.reset_mock()

    monkeypatch.setattr(managers, "context", "maya")
    editor = isolated_editor
    editor._isolated = False
    tab = editor.tab
    command = 'polySphere -r 1;'
    if saved_source:
        source = tmp_path / "source.mel"
        source.write_text(command)
        tab.addNewTab(source.name, command, file_path=str(source))

        def fail_copy(*args, **kwargs):
            raise OSError("copy denied")

    else:
        tab.addNewMelTab(text=command)

    if saved_source:
        with monkeypatch.context() as copy_patch:
            copy_patch.setattr("builtins.open", fail_copy)
            tab.duplicateTab()
    else:
        tab.duplicateTab()
    duplicate = tab.currentWidget()
    assert duplicate.file_path is None
    assert duplicate.language == "mel"
    assert duplicate.effective_extension() == ".mel"
    assert duplicate.edit.toPlainText() == command
    assert duplicate.edit.comment_prefix == "//"
    assert duplicate.edit.hgl.__class__.__name__ == "MelHighlighterClass"
    py_run = MagicMock()
    monkeypatch.setattr(editor._presenter.execution_manager, "run_command", py_run)
    assert editor._presenter.handle_execute_command(command, language=None) is True
    maya_mod.mel.eval.assert_called_once_with(command)
    py_run.assert_not_called()


def test_mel_tab_session_roundtrip(isolated_editor):
    editor = isolated_editor
    tab = editor.tab
    tab.addNewMelTab(text='print "hi\\n";')

    tabs_data = editor._get_tabs_data()
    mel_entries = [t for t in tabs_data if t.get("language") == "mel"]
    assert len(mel_entries) == 1
    assert mel_entries[0]["name"] == "MEL 1"

    editor.loadSession(tabs_data)
    restored_mel = [
        tab.widget(i)
        for i in range(tab.count())
        if hasattr(tab.widget(i), "is_mel") and tab.widget(i).is_mel()
    ]
    assert len(restored_mel) == 1
    assert restored_mel[0].edit.comment_prefix == "//"


def test_save_to_shelf_uses_mel_source_type():
    app = QApplication.instance() or QApplication([])
    maya_mod = _ensure_maya_mocks()
    maya_mod.cmds.shelfButton.reset_mock()

    from multi_script_editor.managers import _maya

    parent = _DummyParent()
    mel_container = MagicMock()
    mel_container.is_mel.return_value = True
    parent.tab.currentWidget.return_value = mel_container

    dialog = _maya.saveToShelfClass(parent)
    dialog.lineEdit.setText("MelTool")
    dialog.createButton()

    maya_mod.cmds.shelfButton.assert_called_once()
    kwargs = maya_mod.cmds.shelfButton.call_args.kwargs
    assert kwargs["sourceType"] == "mel"
    assert kwargs["image1"] == "commandButton.png"
    assert app is not None


def test_mel_tab_run_menu_help_and_print_use_mel_syntax(isolated_editor, monkeypatch):
    maya_mod = _ensure_maya_mocks()
    maya_mod.mel.eval.reset_mock()
    maya_mod.mel.eval.return_value = "ok"

    from multi_script_editor import managers

    monkeypatch.setattr(managers, "context", "maya")

    editor = isolated_editor
    monkeypatch.setattr(editor, "checkUnsavedChanges", lambda: True)
    py_run = MagicMock()
    monkeypatch.setattr(editor._presenter.execution_manager, "run_command", py_run)

    # Python tab keeps Python help()/print() syntax
    py_edit = editor.tab.currentWidget().edit
    py_edit.setPlainText("polySphere")
    py_cursor = py_edit.textCursor()
    py_cursor.setPosition(4)
    py_edit.setTextCursor(py_cursor)
    editor.function_cmd("print")
    py_run.assert_called_once()
    assert py_run.call_args.args[0] == "print(polySphere)"
    maya_mod.mel.eval.assert_not_called()

    # MEL tab uses MEL help <cmd>; and print($var);
    py_run.reset_mock()
    mel_edit = editor.tab.addNewMelTab(text='string $test = "dsd";\npolySphere -r 1;')
    mel_cursor = mel_edit.textCursor()
    mel_cursor.setPosition(mel_edit.toPlainText().index("polySphere") + 3)
    mel_edit.setTextCursor(mel_cursor)
    editor.function_cmd("help")
    maya_mod.mel.eval.assert_called_with("help polySphere;")
    py_run.assert_not_called()

    # Cursor on $test without selecting '$' explicitly still includes '$'
    mel_cursor = mel_edit.textCursor()
    mel_cursor.setPosition(mel_edit.toPlainText().index("$test") + 3)
    mel_edit.setTextCursor(mel_cursor)
    editor.function_cmd("print")
    maya_mod.mel.eval.assert_called_with("print($test);")
    py_run.assert_not_called()


def test_mel_bare_variable_prints_with_echo_executed_command(isolated_editor, monkeypatch):
    maya_mod = _ensure_maya_mocks()
    maya_mod.mel.eval.reset_mock()
    monkeypatch.setattr(managers, "context", "maya")

    editor = isolated_editor
    editor._isolated = False
    editor.print_command_act.setChecked(True)
    mel_edit = editor.tab.addNewMelTab(text="$test")

    # executeAll
    editor.executeAll()
    assert maya_mod.mel.eval.call_args.args[0] == "print($test);\n// Execute All"

    # executeLine
    maya_mod.mel.eval.reset_mock()
    editor.executeLine()
    assert maya_mod.mel.eval.call_args.args[0] == "print($test);\n// Execute Line"

    # executeSelected
    maya_mod.mel.eval.reset_mock()
    mel_edit.selectAll()
    editor.executeSelected()
    assert maya_mod.mel.eval.call_args.args[0] == "print($test);\n// Execute Selected"


def test_unsaved_mel_tab_outline_breadcrumbs_and_go_to_symbol(isolated_editor, monkeypatch):
    monkeypatch.setattr(managers, "context", "maya")
    editor = isolated_editor
    editor._isolated = False
    editor.tab.addNewMelTab(text="global proc buildRig(string $root) {\n    polySphere;\n}\n")
    editor._is_symbol_parsing_needed = lambda: True
    editor._updateOutlineNow()
    QApplication.processEvents()
    if hasattr(editor, "outline_widget"):
        assert editor.outline_widget._ext == ".mel"

    container = editor.tab.currentWidget()
    if hasattr(container, "breadcrumbs") and container.breadcrumbs is not None:
        assert container.breadcrumbs._ext == ".mel"

    with pytest.MonkeyPatch.context() as mp:
        called = []
        mp.setattr("multi_script_editor.widgets.symbolWidget.SymbolWidget", lambda *a, **kw: called.append(kw.get("ext")) or MagicMock())
        editor.goToSymbol()
        assert called == [".mel"]


def test_finish_rename_syncs_mel_tab_icon_and_status_bar(isolated_editor, monkeypatch, tmp_path):
    monkeypatch.setattr(managers, "context", "maya")
    editor = isolated_editor
    editor._isolated = False

    py_file = tmp_path / "sample.py"
    py_file.write_text("print(1)\n")
    editor.tab.addNewTab(py_file.name, "print(1)\n", file_path=str(py_file))
    idx = editor.tab.currentIndex()
    assert editor.tab.tabIcon(idx).isNull()

    status_calls = []
    monkeypatch.setattr(editor, "updateStatusBarInfo", lambda: status_calls.append(True))

    # Rename .py -> .mel
    editor.tab.renameTab(idx)
    editor.tab._rename_edit.setText("sample.mel")
    editor.tab.finishRename(commit=True)
    assert not editor.tab.tabIcon(idx).isNull()
    assert len(status_calls) == 1

    # Rename .mel -> .py
    editor.tab.renameTab(idx)
    editor.tab._rename_edit.setText("sample.py")
    editor.tab.finishRename(commit=True)
    assert editor.tab.tabIcon(idx).isNull()
    assert len(status_calls) == 2

