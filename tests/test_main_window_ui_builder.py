import os
import sys
import tempfile
import unittest
from pathlib import Path


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.shortcut_model import ShortcutProfilesModel  # noqa: E402
from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication  # noqa: E402


class MainWindowUIBuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)

    def tearDown(self):
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def test_menubar_order_and_key_menu_placements(self):
        titles = [
            action.menu().title()
            for action in self.editor.menubar.actions()
            if action.menu() is not None
        ]
        self.assertEqual(
            titles,
            [
                'File',
                'Bookmarks',
                'Edit',
                'Options',
                'Run',
                'Sessions',
                'Snippets',
                'Theme',
                'View',
                'Help',
            ],
        )

        # File submenus
        file_submenus = [
            action.menu()
            for action in self.editor.file_menu.actions()
            if action.menu() is not None
        ]
        self.assertIn(self.editor.recent_files_menu, file_submenus)
        self.assertIn(self.editor.saveOutput_menu, file_submenus)

        # Options menu ends with startupScript_act and shortcuts_act
        option_actions = [
            action for action in self.editor.options_menu.actions() if not action.isSeparator()
        ]
        self.assertEqual(option_actions[-2], self.editor.startupScript_act)
        self.assertEqual(option_actions[-1], self.editor.shortcuts_act)
        self.assertNotIn(self.editor.shortcuts_act, self.editor.help_menu.actions())

        # View menu contains execution navigation, timestamps, and compact mode in order
        view_actions = [
            action for action in self.editor.view_menu.actions() if not action.isSeparator()
        ]
        self.assertLess(
            view_actions.index(self.editor.showExecutionNavigation_act),
            view_actions.index(self.editor.showOutput_act),
        )
        self.assertLess(
            view_actions.index(self.editor.outputBottom_act),
            view_actions.index(self.editor.recordExecutionTime_act),
        )
        self.assertEqual(view_actions[-1], self.editor.compactMode_act)

        # Stop execution widget precedes execute actions in the top toolbar
        toolbar_actions = self.editor.toolBar.actions()
        self.assertEqual(toolbar_actions[0], self.editor.stopExecution_act)
        self.assertEqual(toolbar_actions[1], self.editor.execAll_act)

    def test_critical_object_names_and_shortcuts_preserved(self):
        self.assertEqual(self.editor.objectName(), 'pw_scriptEditor')
        self.assertEqual(self.editor.editor_toolbar.objectName(), 'editorToolBar')
        self.assertEqual(self.editor.verticalLayoutWidget.objectName(), 'verticalLayoutWidget')
        self.assertEqual(self.editor.verticalLayoutWidget_2.objectName(), 'verticalLayoutWidget_2')

        # Persistent shortcut profile IDs
        self.assertEqual(self.editor.always_ontop_act.objectName(), 'ontop_act')
        self.assertEqual(self.editor.comment_cat.objectName(), 'comment_cat')
        self.assertEqual(self.editor.saveSeccion_act.objectName(), 'saveSeccion_act')
        self.assertEqual(self.editor.shortcuts_act.objectName(), 'shortcuts_act')
        self.assertEqual(self.editor.compactMode_act.objectName(), 'compactMode_act')

        # Shortcuts previously inherited from scriptEditor_UIs.retranslateUi
        defaults = self.editor.defaultShortcutMapping()
        self.assertEqual(defaults['showAutocomplete_act'], ['Ctrl+Space'])
        self.assertEqual(defaults['trimWhitespace_act'], ['Alt+Shift+W'])
        self.assertEqual(defaults['toggleMenus_act'], ['Ctrl+Alt+M'])
        self.assertEqual(defaults['zoom_out_act'], ['Ctrl+-'])

    def test_menus_and_actions_have_status_tips(self):
        self.assertTrue(self.editor.menu_toggle_act.statusTip())
        self.assertTrue(self.editor.stopExecution_act.statusTip())

        def verify_menu(menu):
            self.assertTrue(
                menu.menuAction().statusTip(),
                f'Missing statusTip on menu {menu.title()!r}',
            )
            for action in menu.actions():
                if action.isSeparator():
                    continue
                submenu = action.menu()
                if submenu is not None:
                    verify_menu(submenu)
                    continue
                if not action.isEnabled():
                    continue
                self.assertTrue(
                    action.statusTip(),
                    f'Missing statusTip on action {action.objectName()!r} ({action.text()!r})',
                )

        for menu_action in self.editor.menubar.actions():
            menu = menu_action.menu()
            if menu is not None:
                verify_menu(menu)

    def test_legacy_ui_module_and_orphan_actions_removed(self):
        self.assertFalse((PACKAGE_ROOT / 'widgets' / 'scriptEditor_UIs.py').exists())
        self.assertFalse(hasattr(self.editor, 'exit_act'))
        self.assertFalse(hasattr(self.editor, 'quickHelp_act'))
        self.assertFalse(hasattr(self.editor, 'setupUi'))

    def test_all_shortcut_entries_have_defaults_and_survive_profile_apply(self):
        defaults = self.editor.defaultShortcutMapping()
        entry_ids = {entry['id'] for entry in self.editor.shortcutEntries()}

        self.assertTrue(entry_ids.issubset(defaults.keys()))
        self.assertEqual(defaults['manageSnippet_act'], ['Alt+S'])
        self.assertEqual(defaults['saveSeccion_act'], ['Ctrl+Alt+S'])

        # Applying Default profile must preserve Alt+S and Ctrl+Alt+S
        self.editor.applyShortcutProfile(ShortcutProfilesModel.DEFAULT_PROFILE)
        self.assertEqual(
            [seq.toString() for seq in self.editor.manageSnippet_act.shortcuts()],
            ['Alt+S'],
        )
        self.assertEqual(
            [seq.toString() for seq in self.editor.saveSeccion_act.shortcuts()],
            ['Ctrl+Alt+S'],
        )

        # Custom bindings for manageSnippet_act and saveSeccion_act must persist across profile apply
        custom = self.editor.defaultShortcutMapping()
        custom['manageSnippet_act'] = ['Alt+Shift+S']
        custom['saveSeccion_act'] = ['Ctrl+Alt+Shift+S']
        self.editor.saveShortcutProfile('Custom', custom, activate=True)
        self.editor.applyShortcutProfile('Custom')
        self.assertEqual(
            [seq.toString() for seq in self.editor.manageSnippet_act.shortcuts()],
            ['Alt+Shift+S'],
        )
        self.assertEqual(
            [seq.toString() for seq in self.editor.saveSeccion_act.shortcuts()],
            ['Ctrl+Alt+Shift+S'],
        )


if __name__ == '__main__':
    unittest.main()
