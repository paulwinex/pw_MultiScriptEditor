import sys
import types
from unittest.mock import MagicMock

import pytest

from multi_script_editor import managers
from multi_script_editor.core.autocomplete_provider import AutocompleteProvider
from multi_script_editor.core.mel_autocomplete import MelAutocompleteProvider
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import QEvent, Qt
from multi_script_editor.vendor.Qt.QtGui import QKeyEvent, QTextCursor
from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.widgets.inputWidget import inputClass


@pytest.fixture
def isolated_editor(tmp_path):
    app = QApplication.instance() or QApplication([])
    editor = scriptEditorClass(settings_dir=str(tmp_path))
    editor.show()
    editor.clearHistory()
    app.processEvents()
    try:
        yield editor
    finally:
        for index in range(editor.tab.count()):
            editor.tab.widget(index).edit.document().setModified(False)
        editor.saveSession = lambda *args, **kwargs: None
        editor.close()
        editor.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


def _fake_maya():
    cmds = MagicMock()

    def help_side_effect(cmd=None, **kwargs):
        if kwargs.get("list") == "*":
            return ["polyCube", "polySphere", "print"]
        if cmd == "polySphere":
            return (
                "Flags:\n"
                "  -r -radius       Length\n"
                "  -n -name         String\n"
                " -sx -subdivisionsX Int\n"
            )
        return f"Help for {cmd}"

    cmds.help.side_effect = help_side_effect
    mel = MagicMock()
    mel.eval.return_value = ["$gMainWindow", "$gSelect"]
    return cmds, mel


def test_mel_static_keywords_and_builtins_outside_maya():
    provider = MelAutocompleteProvider()

    items = provider.get_completions("ev", 1, 2, fuzzy=False, context="standalone")
    names = [item.name for item in items]
    assert "eval" in names
    assert "evalDeferred" in names

    fuzzy_items = provider.get_completions("evd", 1, 3, fuzzy=True, context="standalone")
    assert "evalDeferred" in [item.name for item in fuzzy_items]


def test_mel_script_variables_and_procs_and_no_self_suggestion():
    provider = MelAutocompleteProvider()
    script = (
        "global proc string buildRig(string $root)\n"
        "{\n"
        "    string $myVar = $root;\n"
        "    $my\n"
        "}\n"
    )

    var_items = provider.get_completions(script, 4, 7, fuzzy=False, context="standalone")
    var_names = [item.name for item in var_items]
    assert "$myVar" in var_names
    assert "$my" not in var_names

    proc_items = provider.get_completions(script + "bui", 6, 3, fuzzy=False, context="standalone")
    proc_map = {item.name: item for item in proc_items}
    assert "buildRig" in proc_map
    assert "global proc string buildRig(string $root)" in proc_map["buildRig"].docstring()


def test_mel_skips_comments_and_strings():
    provider = MelAutocompleteProvider()
    assert provider.get_completions("// poly", 1, 7, fuzzy=True, context="maya") == []
    assert provider.get_completions('print "poly', 1, 11, fuzzy=True, context="maya") == []


def test_mel_maya_commands_flags_and_env_vars_are_cached():
    cmds, mel = _fake_maya()
    provider = MelAutocompleteProvider(cmds_module=cmds, mel_module=mel)

    # Commands cached after first query, lazy docstring on demand
    cmd_items = provider.get_completions("polyS", 1, 5, fuzzy=False, context="maya")
    assert [item.name for item in cmd_items] == ["polySphere"]
    assert cmd_items[0].docstring().startswith("Flags:")
    provider.get_completions("polyC", 1, 5, fuzzy=False, context="maya")
    cmds.help.assert_any_call(list="*")
    assert sum(1 for call in cmds.help.call_args_list if call.kwargs.get("list") == "*") == 1

    # Flags parsed and cached per command
    flag_items = provider.get_completions("polySphere -r", 1, 13, fuzzy=False, context="maya")
    flag_names = [item.name for item in flag_items]
    assert "-r" in flag_names
    assert "-radius" in flag_names
    provider.get_completions("polySphere -n", 1, 13, fuzzy=False, context="maya")
    assert sum(1 for call in cmds.help.call_args_list if call.args == ("polySphere",)) == 1

    # Global env vars cached
    env_items = provider.get_completions("$g", 1, 2, fuzzy=False, context="maya")
    assert [item.name for item in env_items] == ["$gMainWindow", "$gSelect"]
    provider.get_completions("$gM", 1, 3, fuzzy=False, context="maya")
    mel.eval.assert_called_once_with("env")


def test_mel_tab_editor_triggers_and_insertion_without_parens(isolated_editor, monkeypatch):
    cmds, mel = _fake_maya()
    editor = isolated_editor
    monkeypatch.setattr(managers, "context", "maya")
    editor._presenter.mel_autocomplete_provider = MelAutocompleteProvider(
        cmds_module=cmds,
        mel_module=mel,
    )

    edit = editor.tab.addNewMelTab()
    edit.setPlainText("polyS")
    cursor = edit.textCursor()
    cursor.movePosition(QTextCursor.End)
    edit.setTextCursor(cursor)
    edit.parseText()

    assert edit.completer.isVisible()
    comp = edit.completer.item(0).data(Qt.UserRole)
    assert comp.name == "polySphere"
    edit.insertText(comp)
    assert edit.toPlainText() == "polySphere "

    # Variable replacement does not duplicate '$'
    edit.setPlainText("string $myVar = \"a\";\n$my")
    cursor = edit.textCursor()
    cursor.movePosition(QTextCursor.End)
    edit.setTextCursor(cursor)
    edit.parseText()
    assert edit.completer.isVisible()
    var_comp = next(
        edit.completer.item(i).data(Qt.UserRole)
        for i in range(edit.completer.count())
        if edit.completer.item(i).data(Qt.UserRole).name == "$myVar"
    )
    edit.insertText(var_comp)
    assert edit.toPlainText().endswith("$myVar")

    # Flag replacement does not duplicate '-'
    edit.setPlainText("polySphere -r")
    cursor = edit.textCursor()
    cursor.movePosition(QTextCursor.End)
    edit.setTextCursor(cursor)
    edit.parseText()
    assert edit.completer.isVisible()
    flag_comp = next(
        edit.completer.item(i).data(Qt.UserRole)
        for i in range(edit.completer.count())
        if edit.completer.item(i).data(Qt.UserRole).name == "-radius"
    )
    edit.insertText(flag_comp)
    assert edit.toPlainText() == "polySphere -radius "


def test_mel_maya_commands_handles_string_help_list_and_mel_fallback():
    cmds = MagicMock()
    cmds.help.return_value = "polyCube\npolySphere\nsphere\n"
    provider = MelAutocompleteProvider(cmds_module=cmds)

    items = provider.get_completions("sph", 1, 3, fuzzy=False, context="maya")
    assert [item.name for item in items] == ["sphere"]
    poly_items = provider.get_completions("poly", 1, 4, fuzzy=False, context="maya")
    assert [item.name for item in poly_items] == ["polyCube", "polySphere"]

    # Fallback to mel.eval('help -list "*"') when cmds.help(list='*') returns empty
    cmds_empty = MagicMock()
    cmds_empty.help.return_value = ""
    mel = MagicMock()
    mel.eval.return_value = "polySphere\nsphere\n"
    fallback_provider = MelAutocompleteProvider(cmds_module=cmds_empty, mel_module=mel)
    fb_items = fallback_provider.get_completions("polyS", 1, 5, fuzzy=False, context="maya")
    assert [item.name for item in fb_items] == ["polySphere"]
    mel.eval.assert_called_once_with('help -list "*"')


def test_python_maya_cmds_and_pymel_flag_completion(monkeypatch):
    monkeypatch.setitem(managers.contextCompleters, "maya", lambda *a: (None, None))

    cmds, mel = _fake_maya()
    maya_mod = types.ModuleType("maya")
    cmds_mod = types.ModuleType("maya.cmds")
    cmds_mod.help = cmds.help
    pymel_pkg = types.ModuleType("pymel")
    pymel_mod = types.ModuleType("pymel.core")
    utils_mod = types.ModuleType("maya.utils")
    utils_mod.executeDeferred = lambda *a, **kw: None
    maya_mod.cmds = cmds_mod
    maya_mod.utils = utils_mod
    pymel_pkg.core = pymel_mod
    monkeypatch.setitem(sys.modules, "maya", maya_mod)
    monkeypatch.setitem(sys.modules, "maya.cmds", cmds_mod)
    monkeypatch.setitem(sys.modules, "pymel", pymel_pkg)
    monkeypatch.setitem(sys.modules, "pymel.core", pymel_mod)
    monkeypatch.setitem(sys.modules, "maya.utils", utils_mod)

    provider = AutocompleteProvider()
    provider._mel_provider = MelAutocompleteProvider(cmds_module=cmds, mel_module=mel)

    ns = {"cmds": cmds_mod, "mc": cmds_mod, "pm": pymel_mod, "utils": utils_mod}

    # 1. cmds.sphere(r -> r=, radius=
    items = provider.get_completions(
        "from maya import cmds\ncmds.polySphere(r",
        2,
        17,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    )
    names = [item.name for item in items]
    assert "r=" in names
    assert "radius=" in names
    assert all(item.type == "param" for item in items)
    assert all(item.prefix_length == 1 for item in items)
    assert any("Length" in item.docstring() for item in items)

    # 2. Aliased import mc.polySphere(name="a", rad -> radius=
    alias_items = provider.get_completions(
        'import maya.cmds as mc\nmc.polySphere(name="a", rad',
        2,
        27,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    )
    assert [item.name for item in alias_items] == ["radius="]

    # 3. Multiline call with commas inside string
    multi_items = provider.get_completions(
        'cmds.polySphere(\n    name="a, (b)",\n    sx',
        3,
        6,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    )
    assert [item.name for item in multi_items] == ["sx="]

    # 4. PyMel alias pm.polySphere(r
    pm_items = provider.get_completions(
        "import pymel.core as pm\npm.polySphere(r",
        2,
        15,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    )
    assert "r=" in [item.name for item in pm_items]
    assert "radius=" in [item.name for item in pm_items]

    # 5. Does NOT trigger in value position, string literal, or maya.utils
    assert provider.get_completions(
        "cmds.polySphere(name=myVar",
        1,
        26,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    ) == []
    assert provider.get_completions(
        'cmds.polySphere(name="rad',
        1,
        24,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    ) == []
    utils_items = provider.get_completions(
        "utils.executeDeferred(r",
        1,
        23,
        namespace=ns,
        fuzzy=False,
        context="maya",
        runtime_only=True,
    )
    utils_names = [item.name for item in utils_items]
    assert "r=" not in utils_names
    assert "radius=" not in utils_names


def test_mel_provider_is_lazy_loaded_only_when_needed():
    provider = AutocompleteProvider()
    assert provider._mel_provider is None

    provider.get_completions(
        "import os\nos.path.",
        2,
        8,
        namespace={},
        context="houdini",
        runtime_only=True,
    )
    assert provider._mel_provider is None

    mel_provider = provider._get_mel_provider()
    assert isinstance(mel_provider, MelAutocompleteProvider)
    assert provider._get_mel_provider() is mel_provider


def test_maya_command_resolution_handles_none_module_and_name():
    class _NoNameObj:
        __name__ = None

        @staticmethod
        def show():
            pass

    provider = AutocompleteProvider()
    # Builtin bound method has __module__ == None
    items = provider.get_completions(
        "append(x",
        1,
        8,
        namespace={"append": [].append},
        context="maya",
        runtime_only=True,
    )
    assert isinstance(items, list)

    # Dotted call where receiver.__name__ is None
    items_dotted = provider.get_completions(
        "obj.show(x",
        1,
        10,
        namespace={"obj": _NoNameObj()},
        context="maya",
        runtime_only=True,
    )
    assert isinstance(items_dotted, list)


def test_mel_keypress_dollar_and_dash_schedule_autocomplete():
    app = QApplication.instance() or QApplication([])
    del app
    edit = inputClass(None)
    edit._current_file_extension = lambda: ".mel"
    try:
        for ch, key in [("$", Qt.Key_Dollar), ("-", Qt.Key_Minus)]:
            edit.autocomplete_timer.stop()
            event = QKeyEvent(QKeyEvent.KeyPress, key, Qt.NoModifier, ch)
            edit.keyPressEvent(event)
            assert edit.autocomplete_timer.isActive() is True, f"Expected timer active for {ch!r}"
    finally:
        edit.autocomplete_timer.stop()
        edit.deleteLater()
