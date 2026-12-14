import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.git_manager import GitManager
from multi_script_editor.core.settings_model import SettingsModel, SnippetsModel, ThemesModel
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.widgets.pythonSyntax import design


class StartupSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_restore_batches_git_and_preserves_deferred_state(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [str(Path(folder) / name) for name in ('first.py', 'second.py', 'plain.py')]
            for path in paths:
                Path(path).write_text('disk text', encoding='utf-8')
            missing = str(Path(folder) / 'missing.py')
            statuses = {}
            for path, code in zip(paths + [missing], ('M', 'S', 'CLEAN', 'CLEAN')):
                info = GitManager._empty_file_status()
                info.update(in_repo=path in paths[:2], branch='main',
                            status_code=code, status_text=code)
                statuses[os.path.normcase(os.path.abspath(path))] = info
            with (
                patch.object(SettingsModel, '_get_user_pref_folder', return_value=folder),
                patch.object(SettingsModel, '_cached_settings', None),
                patch.object(SnippetsModel, '_cached_settings', None),
                patch.object(ThemesModel, '_cached_settings', None),
            ):
                window = scriptEditorClass()
                window.versionControl_act.setChecked(True)
                window.toggleVersionControl()
                sessions = [
                    {'name': 'modified', 'file_path': paths[0], 'text': 'unsaved text',
                     'modified': True, 'line': 1, 'column': 2, 'scroll_v': 3,
                     'bookmarks': [0], 'folds': [0]},
                    {'name': 'active', 'file_path': paths[1], 'active': True},
                    {'name': 'plain', 'file_path': paths[2]},
                    {'name': 'missing', 'file_path': missing, 'text': 'recovered'},
                ]
                with (
                    patch.object(GitManager, 'get_files_status', return_value=statuses) as batch,
                    patch.object(GitManager, 'get_file_status') as single,
                ):
                    window.loadSession(sessions)
                    batch.assert_called_once_with(paths + [missing])
                    single.assert_not_called()
                    self.assertEqual(window.tab.currentIndex(), 1)
                    self.assertEqual(window.tab.currentWidget().edit.toPlainText(), 'disk text')
                    deferred = window.tab.widget(0).edit
                    self.assertEqual(deferred.needs_loading_text, 'unsaved text')
                    self.assertTrue(deferred.needs_loading_modified)
                    self.assertEqual(deferred.needs_loading_column, 2)
                    self.assertEqual(deferred.needs_loading_bookmarks, [0])
                    self.assertEqual(deferred.needs_loading_folds, [0])
                    self.assertIs(window.tab.widget(0)._git_status_info,
                                  statuses[os.path.normcase(os.path.abspath(paths[0]))])
                    window.tab.setCurrentIndex(0)
                    self.assertEqual(deferred.toPlainText(), 'unsaved text')
                    self.assertTrue(deferred.document().isModified())
                    single.assert_not_called()
                window._version_control_enabled = False
                with patch.object(GitManager, 'get_files_status') as batch:
                    window.loadSession(sessions)
                    batch.assert_not_called()
                window.deleteLater()


    def test_theme_is_applied_once_after_restoration_and_on_later_reload(self):
        original_apply = scriptEditorClass.applyTheme
        for randomize in (False, True):
            with self.subTest(randomize=randomize), tempfile.TemporaryDirectory() as folder:
                settings = SettingsModel.get_defaults()
                settings.update(theme='Startup Test', randomize_custom_at_startup=randomize)
                theme = dict(font={'family': 'Courier New', 'pointSize': 13},
                             output_text_size=7, outline_text_size=8,
                             status_bar_text_size=9, menu_text_size=10, tab_text_size=11)
                with (
                    patch.object(SettingsModel, '_get_user_pref_folder', return_value=folder),
                    patch.object(SettingsModel, '_cached_settings', settings),
                    patch.object(SnippetsModel, '_cached_settings', None),
                    patch.object(ThemesModel, '_cached_settings', {'colors': {'Startup Test': theme}}),
                    patch('multi_script_editor.scriptEditor.random.choice', return_value='Startup Test') as choose,
                    patch.object(scriptEditorClass, 'applyTheme', autospec=True,
                                 side_effect=original_apply) as apply_theme,
                ):
                    window = scriptEditorClass()
                    apply_theme.assert_called_once_with(window, 'Startup Test')
                    self.assertEqual(window.tab.currentWidget().edit.font().pointSize(), 13)
                    self.assertEqual(window.out.font().pointSize(), 7)
                    self.assertEqual(window.current_outline_font.pointSize(), 8)
                    self.assertEqual(window.lbl_lang.font().pointSize(), 9)
                    self.assertEqual(window.menubar.font().pointSize(), 10)
                    self.assertEqual(window.tab._tab_text_size, 11)
                    checked = [a.text() for a in window.theme_menu.actions()
                               if a.isCheckable() and a.isChecked()
                               and a is not window.randomize_custom_act]
                    self.assertEqual(checked, ['Startup Test'])
                    if randomize:
                        choose.assert_called_once()
                    else:
                        choose.assert_not_called()
                    self.assertEqual(window._current_colors_cache['font'], theme['font'])
                    window.loadSettings()
                    self.assertEqual(apply_theme.call_count, 2)
                    window.applyTheme('Multi Script Editor')
                    self.assertEqual(window._current_settings['theme'], 'Multi Script Editor')
                    window.deleteLater()

if __name__ == '__main__':
    unittest.main()
