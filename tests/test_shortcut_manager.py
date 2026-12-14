import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.shortcut_model import ShortcutProfilesModel  # noqa: E402
from multi_script_editor.core.settings_model import SettingsModel, ThemesModel  # noqa: E402
from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402
from multi_script_editor.vendor.Qt.QtCore import QEvent, QRect, Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QHeaderView  # noqa: E402
from multi_script_editor.widgets.shortcuts import shortcutsClass  # noqa: E402
from multi_script_editor.widgets.themeEditor import themeEditorClass  # noqa: E402


class ShortcutProfilesModelTests(unittest.TestCase):
    def test_profile_round_trip_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            model = ShortcutProfilesModel(folder)
            shortcuts = {'save_act': ['Ctrl+S', 'Ctrl+Alt+S'], 'load_act': []}

            model.write_profile('Editing', shortcuts)

            self.assertEqual(model.list_profiles(), ['Default', 'Editing'])
            self.assertEqual(model.read_profile('Editing'), shortcuts)
            model.delete_profile('Editing')
            self.assertEqual(model.list_profiles(), ['Default'])

    def test_profile_name_rejects_paths_and_default(self):
        with tempfile.TemporaryDirectory() as folder:
            model = ShortcutProfilesModel(folder)
            for name in ('Default', '../outside', 'bad:name'):
                with self.assertRaises(ValueError):
                    model.write_profile(name, {})

    def test_invalid_profile_shape_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            model = ShortcutProfilesModel(folder)
            os.makedirs(model.folder)
            path = Path(model.folder) / 'Broken.json'
            path.write_text('[]', encoding='utf-8')

            self.assertEqual(model.list_profiles(), ['Default'])
            self.assertEqual(model.read_profile('Broken'), {})


class ShortcutManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.settings_dir = tempfile.TemporaryDirectory()
        self.original_settings_folder = SettingsModel._get_user_pref_folder
        settings_dir = self.settings_dir.name
        SettingsModel._get_user_pref_folder = lambda _model: settings_dir
        if self._testMethodName == 'test_dialog_sizes_are_saved_and_restored':
            current_settings = SettingsModel.get_defaults()
            current_settings.pop('shortcut_manager_size', None)
            current_settings.pop('theme_editor_size', None)
            SettingsModel._cached_settings = current_settings
            ThemesModel._cached_settings = None
        self.editor = scriptEditorClass(settings_dir=settings_dir)
        self.editor._current_settings.pop('shortcut_manager_size', None)
        self.editor._current_settings.pop('theme_editor_size', None)
        if self._testMethodName != 'test_dialog_sizes_are_saved_and_restored':
            self.editor._presenter.settings_model.write_settings = lambda _settings: None

    def tearDown(self):
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.saveSettings = lambda *args, **kwargs: None
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        SettingsModel._get_user_pref_folder = self.original_settings_folder
        self.settings_dir.cleanup()

    def test_manager_is_last_options_action_and_defaults_are_preserved(self):
        options_actions = [
            action for action in self.editor.options_menu.actions()
            if not action.isSeparator()
        ]
        self.assertIs(options_actions[-1], self.editor.shortcuts_act)
        self.assertNotIn(self.editor.shortcuts_act, self.editor.help_menu.actions())
        self.assertEqual(self.editor.save_act.shortcut().toString(), 'Ctrl+S')
        self.assertEqual(
            {item.toString() for item in self.editor.zoom_in_act.shortcuts()},
            {'Ctrl++', 'Ctrl+='},
        )

    def test_initial_size_matches_theme_editor(self):
        class FakeScreen:
            def __init__(self, width, height):
                self._rect = QRect(0, 0, width, height)

            def availableGeometry(self):
                return self._rect

            def geometry(self):
                return self._rect

        for width, height, exact_width in ((1920, 1080, False), (800, 600, True)):
            self.editor._current_settings.pop('shortcut_manager_size', None)
            self.editor._current_settings.pop('theme_editor_size', None)
            fake_screen = FakeScreen(width, height)
            with (
                patch.object(QApplication, 'primaryScreen', return_value=fake_screen),
                patch.object(QGuiApplication, 'primaryScreen', return_value=fake_screen),
                patch.object(self.editor, 'screen', return_value=fake_screen),
            ):
                dialog = shortcutsClass(self.editor)
                theme_dialog = themeEditorClass(self.editor)
                dialog.show()
                theme_dialog.show()
                self.app.processEvents()

                self.assertEqual(dialog.height(), theme_dialog.height())
                if exact_width:
                    self.assertEqual(dialog.width(), theme_dialog.width())
                    self.assertEqual(dialog.width(), width - 40)
                else:
                    self.assertEqual(dialog.width(), 1372)
                    self.assertLessEqual(theme_dialog.width(), width - 40)
                dialog._dirty = False
                theme_dialog._force_close = True
                dialog.close()
                theme_dialog.close()
                dialog.deleteLater()
                theme_dialog.deleteLater()

    def test_dialog_sizes_are_saved_and_restored(self):
        shortcut_dialog = shortcutsClass(self.editor)
        shortcut_dialog.resize(900, 600)
        shortcut_dialog.accept()

        reopened_shortcuts = shortcutsClass(self.editor)
        self.assertEqual(
            (reopened_shortcuts.width(), reopened_shortcuts.height()),
            (900, 600),
        )
        self.assertEqual(
            SettingsModel().read_settings_from_disk()['shortcut_manager_size'],
            [900, 600],
        )
        reopened_shortcuts.reject()

        theme_dialog = themeEditorClass(self.editor)
        theme_dialog.resize(1000, 650)
        theme_dialog._force_close = True
        theme_dialog.close()
        self.app.processEvents()

        reopened_theme = themeEditorClass(self.editor)
        reopened_theme.show()
        self.app.processEvents()
        self.assertEqual(
            (reopened_theme.width(), reopened_theme.height()),
            (1000, 650),
        )
        self.assertEqual(
            SettingsModel().read_settings_from_disk()['theme_editor_size'],
            [1000, 650],
        )

        reopened_theme._force_close = True
        reopened_theme.close()
        shortcut_dialog.deleteLater()
        reopened_shortcuts.deleteLater()
        theme_dialog.deleteLater()
        reopened_theme.deleteLater()

    def test_mapping_can_replace_add_and_remove_shortcuts(self):
        mapping = self.editor.defaultShortcutMapping()
        mapping['save_act'] = ['Ctrl+Alt+S', 'F6']
        mapping['load_act'] = []

        self.editor.applyShortcutMapping(mapping)

        self.assertEqual(
            [item.toString() for item in self.editor.save_act.shortcuts()],
            ['Ctrl+Alt+S', 'F6'],
        )
        self.assertTrue(self.editor.load_act.shortcut().isEmpty())

    def test_numpad_enter_is_exposed_as_a_contextual_execute_all_shortcut(self):
        mapping = self.editor.defaultShortcutMapping()

        self.assertIn('Enter', mapping['execAll_act'])
        self.assertNotIn('Alt+Enter', mapping['execAll_act'])
        self.assertNotIn(
            'Enter',
            [item.toString() for item in self.editor.execAll_act.shortcuts()],
        )
        self.editor.applyShortcutMapping(mapping)
        self.assertIn(
            'Enter',
            self.editor.execAll_act.property('activeContextualShortcuts'),
        )
        dialog = shortcutsClass(self.editor)
        dialog._load_profile(ShortcutProfilesModel.DEFAULT_PROFILE)
        execute_all_item = next(
            dialog.actions_tree.topLevelItem(index)
            for index in range(dialog.actions_tree.topLevelItemCount())
            if dialog.actions_tree.topLevelItem(index).data(0, Qt.UserRole)
            == 'execAll_act'
        )
        self.assertIn('Enter', execute_all_item.text(1).split(', '))
        dialog._dirty = False
        dialog.deleteLater()

        mapping['execAll_act'].remove('Enter')
        self.editor.applyShortcutMapping(mapping)

        self.assertNotIn(
            'Enter',
            self.editor.execAll_act.property('activeContextualShortcuts'),
        )

    def test_numpad_enter_execution_follows_the_active_profile(self):
        edit = self.editor.tab.currentWidget().edit
        executions = []
        self.editor.executeAll = lambda: executions.append('all')
        keypad_enter = QKeyEvent(
            QEvent.KeyPress,
            Qt.Key_Enter,
            Qt.KeypadModifier,
        )

        edit.keyPressEvent(keypad_enter)
        self.assertEqual(executions, ['all'])

        mapping = self.editor.defaultShortcutMapping()
        mapping['execAll_act'].remove('Enter')
        self.editor.applyShortcutMapping(mapping)
        edit.keyPressEvent(keypad_enter)

        self.assertEqual(executions, ['all'])

    def test_conflict_reassignment_removes_shortcut_from_other_action(self):
        dialog = shortcutsClass(self.editor)
        for index in range(dialog.actions_tree.topLevelItemCount()):
            item = dialog.actions_tree.topLevelItem(index)
            if item.data(0, Qt.UserRole) == 'save_act':
                dialog.actions_tree.setCurrentItem(item)
                break
        dialog._confirm_reassign = lambda sequence, conflicts: True

        dialog._assign_shortcut('Ctrl+O')

        self.assertIn('Ctrl+O', dialog._working['save_act'])
        self.assertNotIn('Ctrl+O', dialog._working['load_act'])
        dialog._dirty = False
        dialog.deleteLater()

    def test_search_and_modifier_filters_use_action_names_and_keys(self):
        dialog = shortcutsClass(self.editor)
        dialog.search_edit.setText('save script')
        visible = [
            dialog.actions_tree.topLevelItem(index).text(0)
            for index in range(dialog.actions_tree.topLevelItemCount())
            if not dialog.actions_tree.topLevelItem(index).isHidden()
        ]
        self.assertIn('Save script', visible)

        dialog.search_edit.clear()
        dialog.ctrl_filter.setChecked(True)
        self.assertGreater(int(dialog.result_label.text().split()[0]), 0)
        dialog._dirty = False
        dialog.deleteLater()

    def test_action_and_menu_columns_keep_content_widths(self):
        dialog = shortcutsClass(self.editor)
        header = dialog.actions_tree.header()
        widths = [dialog.actions_tree.columnWidth(column) for column in (0, 2)]

        self.assertEqual(header.sectionResizeMode(0), QHeaderView.Fixed)
        self.assertEqual(header.sectionResizeMode(2), QHeaderView.Fixed)
        dialog.resize(dialog.width() + 200, dialog.height())
        self.app.processEvents()
        self.assertEqual(
            [dialog.actions_tree.columnWidth(column) for column in (0, 2)],
            widths,
        )
        dialog._dirty = False
        dialog.deleteLater()

    def test_profile_combo_matches_profile_button_height(self):
        dialog = shortcutsClass(self.editor)
        dialog.show()
        self.app.processEvents()

        self.assertEqual(dialog.profile_combo.height(), dialog.save_as_button.height())
        self.assertEqual(dialog.profile_combo.height(), dialog.delete_profile_button.height())
        dialog._dirty = False
        dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()
