import ast
from types import SimpleNamespace

import pytest

from multi_script_editor import managers
from multi_script_editor.core.settings_model import SnippetsModel
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMessageBox


@pytest.mark.parametrize('host, title, module', [
    ('maya', 'Maya', 'maya.cmds'),
    ('nuke', 'Nuke', 'nuke'),
    ('hou', 'Houdini', 'hou'),
    ('blender', 'Blender', 'bpy'),
    (None, None, None),
    ('unknown', None, None),
])
def test_defaults_match_active_host(monkeypatch, host, title, module):
    monkeypatch.setattr(managers, 'context', host)
    snippets = SnippetsModel.get_defaults()['snippets']
    assert 'Qt: Basic Window' in snippets
    examples = {name: code for name, code in snippets.items() if name != 'Qt: Basic Window'}
    if title is None:
        assert examples == {}
    else:
        assert list(examples) == [title + ': Basic Scene']
        tree = ast.parse(examples[title + ': Basic Scene'])
        assert isinstance(tree.body[0], ast.Import)
        assert tree.body[0].names[0].name == module
        compile(tree, title, 'exec')


def test_user_snippets_survive_merge_and_save(monkeypatch, tmp_path):
    monkeypatch.setattr(managers, 'context', 'maya')
    editor = SimpleNamespace(settings_dir=str(tmp_path))
    model = SnippetsModel(owner=editor)
    custom = {'Maya: Basic Scene': 'print("custom")', 'My snippet': 'value = 1'}
    model.write_settings({'snippets': custom})

    merged = scriptEditorClass._get_snippets(editor)
    assert merged['Maya: Basic Scene'] == custom['Maya: Basic Scene']
    assert merged['My snippet'] == custom['My snippet']
    assert 'Qt: Basic Window' in merged

    scriptEditorClass._save_snippets(editor, merged)
    assert model.read_settings_from_disk()['snippets'] == custom


def test_builtin_snippets_are_not_saved_as_user_content(monkeypatch, tmp_path):
    monkeypatch.setattr(managers, 'context', 'blender')
    editor = SimpleNamespace(settings_dir=str(tmp_path))
    merged = scriptEditorClass._get_snippets(editor)
    assert 'Blender: Basic Scene' in merged
    scriptEditorClass._save_snippets(editor, merged)
    assert editor._snippets_model.read_settings_from_disk()['snippets'] == {}

    monkeypatch.setattr(managers, 'context', 'nuke')
    merged = scriptEditorClass._get_snippets(editor)
    assert 'Nuke: Basic Scene' in merged
    assert 'Blender: Basic Scene' not in merged


@pytest.mark.parametrize('host, name', [
    ('maya', 'Maya: Basic Scene'),
    ('nuke', 'Nuke: Basic Scene'),
    ('hou', 'Houdini: Basic Scene'),
    ('blender', 'Blender: Basic Scene'),
    (None, 'Qt: Basic Window'),
])
def test_delete_menu_reverts_customized_default(monkeypatch, tmp_path, host, name):
    app = QApplication.instance() or QApplication([])
    editor = scriptEditorClass(settings_dir=str(tmp_path))
    monkeypatch.setattr(editor, 'saveSession', lambda *args: None)
    monkeypatch.setattr(editor, 'saveSettings', lambda *args: None)
    monkeypatch.setattr(managers, 'context', host)
    monkeypatch.setattr(editor, 'show_question_msg', lambda *args: QMessageBox.Yes)
    try:
        default_code = SnippetsModel.get_defaults()['snippets'][name]
        editor._save_snippets({name: 'print("custom")'})
        editor.fillSnippetsMenu()
        actions = editor.delete_snippet_menu.actions()
        assert [action.text() for action in actions] == [name]
        assert actions[0].isEnabled()
        actions[0].trigger()

        assert editor._snippets_model.read_settings_from_disk()['snippets'] == {}
        assert editor._get_snippets()[name] == default_code
        actions = editor.delete_snippet_menu.actions()
        assert [action.text() for action in actions] == ['No saved snippets']
        assert not actions[0].isEnabled()
    finally:
        editor.close()
        editor.deleteLater()
        app.processEvents()
