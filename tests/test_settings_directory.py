"""Isolated settings roots must never read, migrate or write standalone preferences."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.settings_model import SettingsModel, ThemesModel, SnippetsModel, ClipboardModel
from multi_script_editor.core.session_model import SessionModel
from multi_script_editor.core.shortcut_model import ShortcutProfilesModel
from multi_script_editor.widgets.clipboardWidget import ClipboardManager


class SettingsDirectoryTests(unittest.TestCase):
    def test_directories_and_caches_do_not_cross(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first, second = root / 'dcc', root / 'standalone'
            with patch.dict(os.environ, {'HOME': str(second)}, clear=False), \
                 patch.object(SettingsModel, '_cached_settings', None), \
                 patch.object(ThemesModel, '_cached_settings', None):
                standalone = SettingsModel()
                data = standalone.read_settings().copy()
                data['recent_files'] = ['standalone-only.py']
                standalone.write_settings(data)
                before = Path(standalone.path).read_bytes()
                owner = SimpleNamespace(settings_dir=first)
                child = SimpleNamespace(p=owner)
                embedded = SettingsModel(owner=child)
                self.assertEqual(Path(embedded.path).parent, first)
                self.assertEqual(embedded.read_settings()['recent_files'], [])
                data = embedded.read_settings().copy()
                data['recent_files'] = ['embedded-only.py']
                embedded.write_settings(data)
                self.assertEqual(SettingsModel(owner=owner).read_settings()['recent_files'],
                                 ['embedded-only.py'])
                self.assertEqual(SettingsModel().read_settings()['recent_files'],
                                 ['standalone-only.py'])
                for model_class in (ThemesModel, SnippetsModel, ClipboardModel):
                    autonomous = model_class()
                    original = autonomous.read_settings().copy()
                    original['isolation_probe'] = 'standalone'
                    autonomous.write_settings(original)
                    snapshot = Path(autonomous.path).read_bytes()
                    local = model_class(settings_dir=first)
                    self.assertEqual(Path(local.path).parent, first)
                    self.assertNotIn('isolation_probe', local.read_settings())
                    data = local.read_settings().copy()
                    data['isolation_probe'] = 'embedded'
                    local.write_settings(data)
                    self.assertEqual(model_class(settings_dir=first).read_settings()['isolation_probe'],
                                     'embedded')
                    self.assertEqual(model_class().read_settings()['isolation_probe'], 'standalone')
                    self.assertEqual(Path(autonomous.path).read_bytes(), snapshot)
                self.assertEqual(Path(SessionModel(settings_dir=first).path).parent, first)
                self.assertEqual(Path(ShortcutProfilesModel(folder=first).folder).parent, first)
                self.assertEqual(Path(standalone.path).read_bytes(), before)

    def test_explicit_directory_does_not_migrate_home_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy = root / 'pw_scriptEditor_pref.json'
            legacy.write_text('standalone legacy data', encoding='utf-16')
            with patch.dict(os.environ, {'HOME': str(root)}):
                model = SettingsModel(settings_dir=root / 'dcc' / 'mse_settings')
                model.read_settings()
            self.assertTrue(legacy.exists())
            self.assertEqual(legacy.read_text(encoding='utf-16'), 'standalone legacy data')
            self.assertFalse((root / 'mse_settings').exists())

    def test_clipboard_buffers_and_files_are_scoped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = SimpleNamespace(settings_dir=root / 'first')
            second = SimpleNamespace(settings_dir=root / 'second')
            SettingsModel(owner=first)
            SettingsModel(owner=second)
            first_manager = ClipboardManager.for_owner(first)
            second_manager = ClipboardManager.for_owner(second)
            self.assertIs(first_manager, ClipboardManager.for_owner(first))
            self.assertIsNot(first_manager, second_manager)
            previous = list(ClipboardManager._history)
            first_manager.add_text('first editor only')
            self.assertEqual(first_manager._history, ['first editor only'])
            self.assertEqual(second_manager._history, [])
            self.assertEqual(ClipboardManager._history, previous)
            self.assertEqual(ClipboardModel(owner=first).read_settings()['history'],
                             ['first editor only'])
            self.assertEqual(ClipboardModel(owner=second).read_settings()['history'], [])

    def test_environment_override_and_explicit_precedence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.dict(os.environ, {'MSE_SETTINGS_DIR': str(root / 'environment')}):
                self.assertEqual(Path(SettingsModel().path).parent, root / 'environment')
                self.assertEqual(Path(SettingsModel(settings_dir=root / 'explicit').path).parent,
                                 root / 'explicit')
                self.assertEqual(Path(SessionModel().path).parent, root / 'environment')
                self.assertEqual(Path(ShortcutProfilesModel().folder).parent, root / 'environment')


if __name__ == '__main__':
    unittest.main()
