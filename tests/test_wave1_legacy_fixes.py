import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

import multi_script_editor  # noqa: E402
from multi_script_editor.core.git_manager import GitManager  # noqa: E402
from multi_script_editor.core.json_store import read_json, write_json  # noqa: E402
from multi_script_editor.core.language_registry import (  # noqa: E402
    FILE_TYPE_COLORS,
    LANGUAGE_NAME_BY_EXTENSION,
    SUPPORTED_EXTENSIONS,
    get_language_spec,
)
from multi_script_editor.core.session_model import SessionModel  # noqa: E402
from multi_script_editor.core.settings_model import SettingsModel  # noqa: E402
from multi_script_editor.scriptEditor import _configure_standalone_high_dpi, scriptEditorClass  # noqa: E402
from multi_script_editor.vendor import help as quick_help  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMainWindow, QWidget  # noqa: E402
from multi_script_editor.widgets.about import aboutClass  # noqa: E402
from multi_script_editor.widgets.findWidget import findWidgetClass  # noqa: E402
from multi_script_editor.widgets.outputWidget import outputClass  # noqa: E402
from multi_script_editor.widgets.pythonSyntax import design  # noqa: E402
from multi_script_editor.widgets.themeEditor import themeEditorClass  # noqa: E402


class Wave1LegacyFixesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _restore_module(module_name, previous):
        managers_pkg = sys.modules.get('multi_script_editor.managers')
        attr = module_name.rsplit('.', 1)[-1]
        if previous is None:
            sys.modules.pop(module_name, None)
            if managers_pkg is not None and hasattr(managers_pkg, attr):
                delattr(managers_pkg, attr)
        else:
            sys.modules[module_name] = previous
            if managers_pkg is not None:
                setattr(managers_pkg, attr, previous)

    def _import_adapter(self, name, modules):
        module_name = 'multi_script_editor.managers.' + name
        previous = sys.modules.pop(module_name, None)
        managers_pkg = sys.modules.get('multi_script_editor.managers')
        if managers_pkg is not None and hasattr(managers_pkg, name):
            delattr(managers_pkg, name)
        self.addCleanup(self._restore_module, module_name, previous)
        script_editor = ModuleType('multi_script_editor.scriptEditor')
        modules = dict(modules)
        modules['multi_script_editor.scriptEditor'] = script_editor
        with patch.dict(sys.modules, modules), patch.object(
            multi_script_editor,
            'scriptEditor',
            script_editor,
            create=True,
        ):
            return importlib.import_module(module_name)

    def test_houdini_read_and_save_node_sections_work_on_python3(self):
        hou = ModuleType('hou')
        category_calls = []

        class FakeParm:
            def __init__(self, name, value):
                self._name = name
                self._value = value

            def name(self):
                return self._name

            def eval(self):
                return self._value

            def set(self, value):
                self._value = value

        class FakeSection:
            def __init__(self, name, value):
                self._name = name
                self._value = value

            def name(self):
                return self._name

            def contents(self):
                return self._value

            def setContents(self, value):
                self._value = value

        section = FakeSection('PythonModule', 'print(1)')
        parm = FakeParm('python', 'x = 2')

        class FakeNode:
            def name(self):
                return 'geo1'

            def path(self):
                return '/obj/geo1'

            def type(self):
                return SimpleNamespace(
                    definition=lambda: SimpleNamespace(
                        sections=lambda: {'PythonModule': section}
                    )
                )

        hou.Parm = FakeParm
        hou.HDASection = FakeSection
        hou.nodeTypeCategories = lambda: category_calls.append(1) or {}
        hou.node = lambda path: None
        hou.parm = lambda path: parm
        hou.selectedNodes = lambda: [FakeNode()]
        hou.ui = SimpleNamespace(
            displayMessage=lambda msg: None,
            selectFromList=lambda keys, **kwargs: (0,),
        )
        hou.qt = SimpleNamespace(mainWindow=lambda: None)

        adapter = self._import_adapter('_houdini', {'hou': hou})
        # Node types should not be queried eagerly at import time.
        self.assertEqual(category_calls, [])

        added = []
        fake_parent = SimpleNamespace(
            ver='6.9',
            tab=SimpleNamespace(
                addNewTab=lambda name, text: added.append((name, text)),
                getCurrentText=lambda: 'updated = 3',
                currentTabName=lambda: 'geo1|PythonModule',
            ),
        )
        menu = adapter.houdiniMenuClass(None)
        menu.par = fake_parent
        with patch.dict(sys.modules, {'hou': hou}):
            menu.readFromNode()
            self.assertEqual(added, [('geo1|PythonModule', 'print(1)')])
            menu.saveToNode()
            self.assertEqual(section.contents(), 'updated = 3')

    def test_maya_adapter_is_lazy_and_prefers_workspace_control(self):
        maya = ModuleType('maya')
        maya.__path__ = []
        cmds = ModuleType('maya.cmds')
        mel = ModuleType('maya.mel')
        open_maya_ui = ModuleType('maya.OpenMayaUI')
        calls = []
        all_node_calls = []

        cmds.allNodeTypes = lambda: all_node_calls.append(1) or ['transform']
        cmds.ls = lambda: []
        cmds.window = lambda *args, **kwargs: False
        cmds.workspaceControl = lambda *args, **kwargs: (
            False if kwargs.get('query') else (calls.append(('workspaceControl', args, kwargs)) or 'pw_scriptEditorDock')
        )
        cmds.dockControl = lambda *args, **kwargs: (
            False if kwargs.get('q') else calls.append(('dockControl', args, kwargs))
        )
        open_maya_ui.MQtUtil = SimpleNamespace(
            mainWindow=lambda: 0,
            findControl=lambda name: None,
        )
        maya.cmds = cmds
        maya.mel = mel

        adapter = self._import_adapter(
            '_maya',
            {
                'maya': maya,
                'maya.cmds': cmds,
                'maya.mel': mel,
                'maya.OpenMayaUI': open_maya_ui,
            },
        )
        self.assertEqual(all_node_calls, [])
        items, _ = adapter.completer('cmds.createNode("tr', {})
        self.assertEqual(items, [('transform', 'ansform', True)])
        self.assertEqual(len(all_node_calls), 1)

    def test_maya_show_dock_control_embeds_editor_in_workspace_control(self):
        maya = ModuleType('maya')
        maya.__path__ = []
        cmds = ModuleType('maya.cmds')
        mel = ModuleType('maya.mel')
        open_maya_ui = ModuleType('maya.OpenMayaUI')
        created = []
        deleted = []

        def fake_workspace_control(name, *args, **kwargs):
            if kwargs.get('query'):
                return name in created
            created.append(name)
            return name

        def fake_delete_ui(name, *args, **kwargs):
            deleted.append((name, kwargs))
            if name in created:
                created.remove(name)

        cmds.window = lambda *args, **kwargs: False
        cmds.workspaceControl = fake_workspace_control
        cmds.deleteUI = fake_delete_ui
        open_maya_ui.MQtUtil = SimpleNamespace(
            mainWindow=lambda: 1,
            findControl=lambda name: 12345,
        )
        maya.cmds = cmds
        maya.mel = mel

        adapter = self._import_adapter(
            '_maya',
            {
                'maya': maya,
                'maya.cmds': cmds,
                'maya.mel': mel,
                'maya.OpenMayaUI': open_maya_ui,
            },
        )
        container = QWidget()
        container.resize(700, 500)
        fake_script_editor = SimpleNamespace(
            create_editor_instance=lambda parent=None: QMainWindow(parent)
        )
        try:
            with (
                patch.object(adapter, 'wrapInstance', return_value=container),
                patch.dict(
                    sys.modules,
                    {'multi_script_editor.scriptEditor': fake_script_editor},
                ),
                patch.object(
                    multi_script_editor,
                    'scriptEditor',
                    fake_script_editor,
                    create=True,
                ),
            ):
                editor = adapter.showDockControl()
                container.show()
                self.app.processEvents()

            self.assertFalse(editor.isWindow())
            self.assertIs(editor.parentWidget(), container)
            self.assertGreaterEqual(container.layout().indexOf(editor), 0)
            self.assertTrue(editor.isVisible())
            self.assertEqual(editor.size(), container.size())
            self.assertEqual(deleted, [])
        finally:
            container.close()
            container.deleteLater()
            self.app.processEvents()

    def test_maya_show_dock_control_cleans_up_before_fallback(self):
        maya = ModuleType('maya')
        maya.__path__ = []
        cmds = ModuleType('maya.cmds')
        mel = ModuleType('maya.mel')
        open_maya_ui = ModuleType('maya.OpenMayaUI')
        events = []
        active_controls = set()

        def fake_workspace_control(name, *args, **kwargs):
            if kwargs.get('query'):
                return name in active_controls
            active_controls.add(name)
            events.append(('workspaceControl', name))
            return name

        def fake_delete_ui(name, *args, **kwargs):
            active_controls.discard(name)
            events.append(('deleteUI', name, kwargs.get('control')))

        def fake_dock_control(name, *args, **kwargs):
            if kwargs.get('q'):
                return False
            self.assertNotIn(name, active_controls)
            events.append(('dockControl', name))

        cmds.window = lambda *args, **kwargs: False
        cmds.workspaceControl = fake_workspace_control
        cmds.deleteUI = fake_delete_ui
        cmds.dockControl = fake_dock_control
        open_maya_ui.MQtUtil = SimpleNamespace(
            mainWindow=lambda: 1,
            findControl=lambda name: None,
        )
        maya.cmds = cmds
        maya.mel = mel

        adapter = self._import_adapter(
            '_maya',
            {
                'maya': maya,
                'maya.cmds': cmds,
                'maya.mel': mel,
                'maya.OpenMayaUI': open_maya_ui,
            },
        )
        parent = QWidget()
        fake_script_editor = SimpleNamespace(
            create_editor_instance=lambda parent=None: QMainWindow(parent)
        )
        try:
            with (
                patch.object(adapter, 'getMayaWindow', return_value=parent),
                patch.dict(
                    sys.modules,
                    {'multi_script_editor.scriptEditor': fake_script_editor},
                ),
                patch.object(
                    multi_script_editor,
                    'scriptEditor',
                    fake_script_editor,
                    create=True,
                ),
            ):
                editor = adapter.showDockControl()
                self.assertEqual(
                    events,
                    [
                        ('workspaceControl', 'pw_scriptEditorDock'),
                        ('deleteUI', 'pw_scriptEditorDock', True),
                        ('dockControl', 'pw_scriptEditorDock'),
                    ],
                )
                editor.deleteLater()

                # When dockControl is absent, fallback opens editor directly without error.
                delattr(cmds, 'dockControl')
                events.clear()
                editor2 = adapter.showDockControl()
                self.assertTrue(editor2.isVisible())
                self.assertEqual(
                    events,
                    [
                        ('workspaceControl', 'pw_scriptEditorDock'),
                        ('deleteUI', 'pw_scriptEditorDock', True),
                    ],
                )
                editor2.close()
                editor2.deleteLater()
        finally:
            parent.deleteLater()
            self.app.processEvents()

    def test_quick_help_deduplicates_maya_urls_and_respects_context(self):
        probed = []

        def fake_exists(url, timeout=2.0):
            probed.append(url)
            return False

        with patch.object(quick_help, 'url_exists', side_effect=fake_exists), patch.object(
            quick_help.managers, 'context', None
        ):
            quick_help._resolve_help_url('MVector')
            maya_api_probes = [u for u in probed if 'MAYA-API-REF' in u]
            self.assertEqual(len(maya_api_probes), 1)
            self.assertFalse(any('CommandsPython' in u for u in probed))

            probed.clear()
            quick_help._resolve_help_url('len')
            self.assertFalse(any('CommandsPython' in u for u in probed))
            self.assertTrue(any('docs.python.org' in u for u in probed))

    def test_output_zoom_preserves_theme_stylesheet(self):
        output = outputClass()
        try:
            theme_qss = 'QPlainTextEdit { background-color: #112233; color: #ddeeff; }'
            output.setStyleSheet(theme_qss)
            initial_size = output.getFontSize()

            output.changeFontSize(True)

            self.assertEqual(output.getFontSize(), initial_size + 1)
            self.assertEqual(output.styleSheet(), theme_qss)
            self.assertEqual(output.font().pointSize(), initial_size + 1)
        finally:
            output.deleteLater()
            self.app.processEvents()

    def test_high_dpi_view_option_persists_and_configures_standalone_env(self):
        with tempfile.TemporaryDirectory() as folder:
            editor = scriptEditorClass(settings_dir=folder)
            try:
                self.assertIn(editor.highDpiScaling_act, editor.view_menu.actions())
                self.assertTrue(editor.highDpiScaling_act.isCheckable())
                self.assertFalse(editor.highDpiScaling_act.isChecked())
                self.assertTrue(editor.highDpiScaling_act.statusTip())

                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop('QT_ENABLE_HIGHDPI_SCALING', None)
                    _configure_standalone_high_dpi(settings_dir=folder)
                    self.assertEqual(os.environ.get('QT_ENABLE_HIGHDPI_SCALING'), '0')

                editor.highDpiScaling_act.setChecked(True)
                saved = SettingsModel(settings_dir=folder, read_only=True).read_settings_from_disk()
                self.assertTrue(saved.get('high_dpi_scaling'))

                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop('QT_ENABLE_HIGHDPI_SCALING', None)
                    _configure_standalone_high_dpi(settings_dir=folder)
                    self.assertEqual(os.environ.get('QT_ENABLE_HIGHDPI_SCALING'), '1')
            finally:
                editor.saveSession = lambda *args, **kwargs: None
                editor.close()
                editor.deleteLater()
                self.app.processEvents()

    def test_qss_template_substitution_preserves_css_attribute_selectors(self):
        colors = dict(design.getColors('Multi Script Editor'))
        colors['background'] = (10, 20, 30)
        qss = design.applyColorToMainStyle(colors)
        self.assertIn('[isSelected="true"]', qss)
        self.assertIn('[isDirty="true"]', qss)
        self.assertIn('#0a141e', qss)
        self.assertNotIn('rgb[background]', qss)

    def test_output_highlight_word_is_capped_for_large_documents(self):
        output = outputClass()
        try:
            output.setPlainText(' '.join(['token'] * 1200))
            output.highlight_word('token')
            self.assertEqual(len(output.extraSelections()), 500)
        finally:
            output.deleteLater()
            self.app.processEvents()

    def test_git_branch_header_parsing_covers_common_states(self):
        self.assertEqual(GitManager._parse_porcelain_branch('## main...origin/main'), 'main')
        self.assertEqual(GitManager._parse_porcelain_branch('## develop [ahead 2]'), 'develop')
        self.assertEqual(GitManager._parse_porcelain_branch('## No commits yet on feature/x'), 'feature/x')
        self.assertEqual(GitManager._parse_porcelain_branch('## HEAD (no branch)'), 'HEAD')

    def test_language_registry_unifies_extensions_and_python_variants(self):
        self.assertEqual(LANGUAGE_NAME_BY_EXTENSION['.pyw'], 'Python')
        self.assertEqual(LANGUAGE_NAME_BY_EXTENSION['.pyx'], 'Python')
        self.assertEqual(LANGUAGE_NAME_BY_EXTENSION['.usd'], 'USD')
        self.assertEqual(LANGUAGE_NAME_BY_EXTENSION['.usda'], 'USD')
        self.assertEqual(LANGUAGE_NAME_BY_EXTENSION['.log'], 'Log')
        self.assertEqual(LANGUAGE_NAME_BY_EXTENSION['.cmd'], 'Batch')
        self.assertTrue(get_language_spec('.pyw').executable)
        self.assertEqual(set(FILE_TYPE_COLORS.keys()), SUPPORTED_EXTENSIONS)

    def test_json_store_writes_utf8_and_reads_legacy_utf16(self):
        with tempfile.TemporaryDirectory() as folder:
            legacy_path = os.path.join(folder, 'legacy.json')
            with open(legacy_path, 'w', encoding='utf-16') as stream:
                json.dump({'theme': 'Multi Script Editor', 'label': 'café'}, stream)

            self.assertEqual(read_json(legacy_path)['label'], 'café')

            modern_path = os.path.join(folder, 'modern.json')
            write_json(modern_path, {'theme': 'Dark', 'label': 'café'})
            raw_bytes = Path(modern_path).read_bytes()
            self.assertFalse(raw_bytes.startswith((b'\xff\xfe', b'\xfe\xff')))
            self.assertEqual(json.loads(raw_bytes.decode('utf-8'))['label'], 'café')

    def test_session_read_skips_rewrite_when_already_normalized(self):
        with tempfile.TemporaryDirectory() as folder:
            model = SessionModel(settings_dir=folder)
            model.writeSession([{'name': 'Tab 1', 'text': 'x = 1', 'session_id': 'abc'}])
            with patch.object(model, '_write_json', wraps=model._write_json) as writer:
                tabs = model.readSession()
            self.assertEqual(len(tabs), 1)
            writer.assert_not_called()

    def test_consolidated_dialogs_construct_without_legacy_ui_modules(self):
        for obsolete in ('findWidget_UIs.py', 'about_UIs.py', 'themeEditor_UIs.py'):
            self.assertFalse((PACKAGE_ROOT / 'widgets' / obsolete).exists())

        anchor = QWidget()
        find_widget = findWidgetClass(anchor, anchor_widget=anchor)
        self.assertEqual(find_widget.objectName(), 'findReplaceOverlay')
        self.assertTrue(find_widget.find_btn.statusTip())
        find_widget.deleteLater()
        anchor.deleteLater()

        with tempfile.TemporaryDirectory() as folder:
            editor = scriptEditorClass(settings_dir=folder)
            try:
                about_dialog = aboutClass(editor)
                self.assertIn('Blender', about_dialog.textBrowser.toPlainText())
                self.assertTrue(about_dialog.donate_btn.statusTip())
                about_dialog.deleteLater()

                theme_dialog = themeEditorClass(editor)
                self.assertGreater(theme_dialog.colors_lwd.count(), 0)
                self.assertTrue(theme_dialog.save_btn.statusTip())
                self.assertTrue(theme_dialog.apply_btn.statusTip())
                self.assertTrue(theme_dialog.cancel_btn.statusTip())
                theme_dialog.deleteLater()
            finally:
                editor.saveSession = lambda *args, **kwargs: None
                editor.close()
                editor.deleteLater()
                self.app.processEvents()

    def test_imports_succeed_when_colliding_top_level_packages_exist(self):
        code = (
            "import importlib, pathlib, sys, tempfile\n"
            "project_root = pathlib.Path(%r)\n"
            "package_root = project_root / 'multi_script_editor'\n"
            "colliding = ('widgets', 'core', 'icons', 'presenters', 'style', 'docs', 'managers')\n"
            "with tempfile.TemporaryDirectory() as decoy_root:\n"
            "    for name in colliding:\n"
            "        pkg = pathlib.Path(decoy_root) / name\n"
            "        pkg.mkdir()\n"
            "        (pkg / '__init__.py').write_text('DECOY = True\\n', encoding='utf-8')\n"
            "    sys.path[:] = [decoy_root, str(project_root)] + [\n"
            "        p for p in sys.path if pathlib.Path(p or '.').resolve() != package_root.resolve()\n"
            "    ]\n"
            "    for name in colliding:\n"
            "        importlib.import_module(name)\n"
            "    skip = {'_blender', '_houdini', '_maya', '_nuke', '__main__'}\n"
            "    for py in sorted(package_root.rglob('*.py')):\n"
            "        if '.history' in py.parts or 'vendor' in py.parts or py.stem in skip:\n"
            "            continue\n"
            "        rel = py.relative_to(project_root).with_suffix('')\n"
            "        mod_name = '.'.join(rel.parts)\n"
            "        if mod_name.endswith('.__init__'):\n"
            "            mod_name = mod_name[:-9]\n"
            "        importlib.import_module(mod_name)\n"
            "    assert str(package_root) not in sys.path\n"
        ) % str(PROJECT_ROOT)
        result = subprocess.run(
            [sys.executable, '-c', code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)


if __name__ == '__main__':
    unittest.main()
