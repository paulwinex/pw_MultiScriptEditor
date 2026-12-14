import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor import managers  # noqa: E402
from multi_script_editor.core.session_model import SessionModel  # noqa: E402
from multi_script_editor.core.settings_model import (  # noqa: E402
    ClipboardModel,
    FileStateModel,
    SettingsModel,
    SnippetsModel,
    ThemesModel,
)


class DccVersionHelpersTests(unittest.TestCase):
    def test_get_dcc_folder_name(self):
        self.assertEqual(managers.get_dcc_folder_name('maya'), 'maya')
        self.assertEqual(managers.get_dcc_folder_name('hou'), 'hou')
        self.assertEqual(managers.get_dcc_folder_name('nuke'), 'nuke')
        self.assertEqual(managers.get_dcc_folder_name('blender'), 'blender')
        self.assertEqual(managers.get_dcc_folder_name(None), 'standalone')
        self.assertEqual(managers.get_dcc_folder_name('unknown'), 'standalone')

    def test_normalize_dcc_version(self):
        self.assertEqual(managers.normalize_dcc_version('maya', '2024'), '2024')
        self.assertEqual(managers.normalize_dcc_version('maya', '2024.2'), '2024')
        self.assertEqual(managers.normalize_dcc_version('maya', 'Maya 2027 Update 1'), '2027')
        self.assertEqual(managers.normalize_dcc_version('hou', '20.5.332'), '20.5')
        self.assertEqual(managers.normalize_dcc_version('nuke', '15.1v3'), '15.1')
        self.assertEqual(managers.normalize_dcc_version('blender', (4, 2, 1)), '4.2')
        self.assertIsNone(managers.normalize_dcc_version(None, '3.10'))
        self.assertIsNone(managers.normalize_dcc_version('standalone', '3.10'))
        self.assertIsNone(managers.normalize_dcc_version('maya', ''))

    def test_get_dcc_version_queries_host_modules(self):
        self.assertIsNone(managers.get_dcc_version(None))

        fake_maya_cmds = SimpleNamespace(about=lambda version=False: '2024.2' if version else '')
        fake_maya = SimpleNamespace(cmds=fake_maya_cmds)
        fake_hou = SimpleNamespace(applicationVersionString=lambda: '20.5.332')
        fake_nuke = SimpleNamespace(NUKE_VERSION_MAJOR=15, NUKE_VERSION_MINOR=1)
        fake_bpy = SimpleNamespace(app=SimpleNamespace(version=(4, 2, 1)))

        with patch.dict(sys.modules, {
            'maya': fake_maya,
            'maya.cmds': fake_maya_cmds,
            'hou': fake_hou,
            'nuke': fake_nuke,
            'bpy': fake_bpy,
        }):
            self.assertEqual(managers.get_dcc_version('maya'), '2024')
            self.assertEqual(managers.get_dcc_version('hou'), '20.5')
            self.assertEqual(managers.get_dcc_version('nuke'), '15.1')
            self.assertEqual(managers.get_dcc_version('blender'), '4.2')


class UnifiedFolderAndMigrationTests(unittest.TestCase):
    def setUp(self):
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        ThemesModel._file_signatures.clear()
        SettingsModel._directory_caches.clear()
        SettingsModel._version_caches.clear()
        SettingsModel._migrated_dirs.clear()

    def tearDown(self):
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        ThemesModel._file_signatures.clear()
        SettingsModel._directory_caches.clear()
        SettingsModel._version_caches.clear()
        SettingsModel._migrated_dirs.clear()

    def test_unified_dcc_folder_layout_and_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            with patch.dict(os.environ, {'HOME': str(home)}, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)
                for ctx, expected_folder in (
                    ('maya', 'maya'),
                    ('hou', 'hou'),
                    ('nuke', 'nuke'),
                    ('blender', 'blender'),
                    (None, 'standalone'),
                ):
                    with patch.object(managers, 'context', ctx), \
                         patch.object(managers, 'get_dcc_version', return_value='2024' if ctx else None):
                        model = SettingsModel()
                        self.assertEqual(
                            Path(model._get_user_pref_folder()),
                            home / '.config' / 'mse' / expected_folder,
                        )

                env_dir = Path(tmp) / 'custom_env'
                explicit_dir = Path(tmp) / 'explicit'
                with patch.dict(os.environ, {'MSE_SETTINGS_DIR': str(env_dir)}, clear=False), \
                     patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    self.assertEqual(Path(SettingsModel()._get_user_pref_folder()), env_dir)
                    self.assertEqual(
                        Path(SettingsModel(settings_dir=explicit_dir)._get_user_pref_folder()),
                        explicit_dir,
                    )

    def test_copy_migration_preserves_legacy_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            home.mkdir()

            # Legacy Maya
            maya_legacy = root / 'maya_app' / 'mse_settings'
            maya_legacy.mkdir(parents=True)
            (maya_legacy / 'pw_scriptEditor_pref.json').write_text(
                json.dumps({'theme': 'MayaDark', 'wrap': False}), encoding='utf-8'
            )
            (maya_legacy / 'pw_scriptEditor_themes.json').write_text(
                json.dumps({'colors': {'MayaDark': {}}}), encoding='utf-8'
            )

            # Legacy Nuke
            nuke_legacy = home / '.nuke' / 'mse_settings'
            nuke_legacy.mkdir(parents=True)
            (nuke_legacy / 'pw_scriptEditor_pref.json').write_text(
                json.dumps({'theme': 'NukeDark'}), encoding='utf-8'
            )

            # Legacy Houdini
            hou_legacy = root / 'hou_pref' / 'mse_settings'
            hou_legacy.mkdir(parents=True)
            (hou_legacy / 'pw_scriptEditor_pref.json').write_text(
                json.dumps({'theme': 'HouDark'}), encoding='utf-8'
            )

            # Legacy Standalone
            standalone_legacy = home / 'mse_settings'
            standalone_legacy.mkdir(parents=True)
            (standalone_legacy / 'pw_scriptEditor_pref.json').write_text(
                json.dumps({'theme': 'StandaloneDark'}), encoding='utf-8'
            )

            with patch.dict(os.environ, {
                'HOME': str(home),
                'MAYA_APP_DIR': str(root / 'maya_app'),
                'HOUDINI_USER_PREF_DIR': str(root / 'hou_pref'),
            }, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)

                with patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    maya_data = SettingsModel().read_settings()
                    self.assertEqual(maya_data['theme'], 'MayaDark')
                    self.assertFalse(maya_data['wrap'])
                    self.assertTrue((maya_legacy / 'pw_scriptEditor_pref.json').exists())

                with patch.object(managers, 'context', 'nuke'), \
                     patch.object(managers, 'get_dcc_version', return_value='15.1'):
                    nuke_data = SettingsModel().read_settings()
                    self.assertEqual(nuke_data['theme'], 'NukeDark')
                    self.assertTrue((nuke_legacy / 'pw_scriptEditor_pref.json').exists())

                with patch.object(managers, 'context', 'hou'), \
                     patch.object(managers, 'get_dcc_version', return_value='20.5'):
                    hou_data = SettingsModel().read_settings()
                    self.assertEqual(hou_data['theme'], 'HouDark')
                    self.assertTrue((hou_legacy / 'pw_scriptEditor_pref.json').exists())

                with patch.object(managers, 'context', None), \
                     patch.object(managers, 'get_dcc_version', return_value=None):
                    standalone_data = SettingsModel().read_settings()
                    self.assertEqual(standalone_data['theme'], 'StandaloneDark')
                    self.assertTrue((standalone_legacy / 'pw_scriptEditor_pref.json').exists())


class VersionScopedSettingsAndSessionTests(unittest.TestCase):
    def setUp(self):
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        ThemesModel._file_signatures.clear()
        SettingsModel._directory_caches.clear()
        SettingsModel._version_caches.clear()
        SettingsModel._migrated_dirs.clear()

    def tearDown(self):
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        ThemesModel._file_signatures.clear()
        SettingsModel._directory_caches.clear()
        SettingsModel._version_caches.clear()
        SettingsModel._migrated_dirs.clear()

    def test_version_overrides_isolated_while_global_and_resources_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            dcc_dir = Path(tmp) / 'maya'
            m2024 = SettingsModel(settings_dir=dcc_dir, dcc_version='2024')
            m2027 = SettingsModel(settings_dir=dcc_dir, dcc_version='2027')

            s2024 = m2024.read_settings().copy()
            s2027 = m2027.read_settings().copy()

            # Modify version-scoped keys in 2027
            s2027['theme'] = 'Dark2027'
            s2027['font'] = {'family': 'Consolas', 'pointSize': 14, 'weight': 50, 'italic': False}
            s2027['outFontSize'] = 11
            s2027['high_dpi_scaling'] = True
            s2027['recent_files'] = ['file_2027.py']
            s2027['explorer_current_path'] = '/proj/2027'
            s2027['startup_script_enabled'] = True
            s2027['startup_script_code'] = 'print(2027)'
            s2027['geometry'] = [10, 20, 800, 600]
            # Modify global key in 2027
            s2027['wrap'] = False
            m2027.write_settings(s2027)

            # Modify a different global key and version key in 2024
            s2024['theme'] = 'Light2024'
            s2024['show_outline'] = True
            m2024.write_settings(s2024)

            # Re-read from disk with fresh instances
            SettingsModel._directory_caches.clear()
            r2024 = SettingsModel(settings_dir=dcc_dir, dcc_version='2024').read_settings()
            r2027 = SettingsModel(settings_dir=dcc_dir, dcc_version='2027').read_settings()

            # Version-scoped keys remain isolated
            self.assertEqual(r2024['theme'], 'Light2024')
            self.assertEqual(r2027['theme'], 'Dark2027')
            self.assertEqual(r2024['recent_files'], [])
            self.assertEqual(r2027['recent_files'], ['file_2027.py'])
            self.assertEqual(r2027['outFontSize'], 11)
            self.assertFalse(r2024['high_dpi_scaling'])
            self.assertTrue(r2027['high_dpi_scaling'])
            self.assertEqual(r2027['explorer_current_path'], '/proj/2027')
            self.assertTrue(r2027['startup_script_enabled'])
            self.assertEqual(r2027['geometry'], [10, 20, 800, 600])

            # Global keys are shared and merged
            self.assertFalse(r2024['wrap'])
            self.assertFalse(r2027['wrap'])
            self.assertTrue(r2024['show_outline'])
            self.assertTrue(r2027['show_outline'])

            # New version 2028 inherits fallback from global pref.json
            r2028 = SettingsModel(settings_dir=dcc_dir, dcc_version='2028').read_settings()
            self.assertFalse(r2028['wrap'])
            self.assertTrue(r2028['show_outline'])
            self.assertEqual(r2028['recent_files'], [])

            # Shared resource models remain unversioned
            for cls in (ThemesModel, SnippetsModel, ClipboardModel, FileStateModel):
                a = cls(settings_dir=dcc_dir, dcc_version='2024')
                b = cls(settings_dir=dcc_dir, dcc_version='2027')
                self.assertEqual(a.path, b.path)
                self.assertIsNone(a.version_path)

    def test_session_model_per_version_and_legacy_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dcc_dir = Path(tmp) / 'maya'
            dcc_dir.mkdir()
            legacy_session = dcc_dir / 'pw_scriptEditor_session.json'
            legacy_session.write_text(
                json.dumps([{'name': 'LegacyTab', 'text': 'print(1)'}]),
                encoding='utf-8',
            )

            s2024 = SessionModel(settings_dir=dcc_dir, dcc_version='2024')
            s2027 = SessionModel(settings_dir=dcc_dir, dcc_version='2027')

            self.assertEqual(Path(s2024.path), dcc_dir / 'versions' / '2024_session.json')
            self.assertEqual(Path(s2027.path), dcc_dir / 'versions' / '2027_session.json')
            self.assertEqual(
                Path(s2024.getBackupPath()),
                dcc_dir / 'versions' / '2024_session_backup.json',
            )
            self.assertEqual(
                Path(s2027.getBackupPath()),
                dcc_dir / 'versions' / '2027_session_backup.json',
            )
            self.assertEqual(s2024.getSessionsFolder(), s2027.getSessionsFolder())

            # Seeded from legacy session on first creation
            self.assertEqual([t['name'] for t in s2024.readSession()], ['LegacyTab'])
            self.assertEqual([t['name'] for t in s2027.readSession()], ['LegacyTab'])

            # Independent writes do not clobber each other
            s2024.writeSession([{'name': 'Tab2024', 'text': 'a'}])
            s2027.writeSession([{'name': 'Tab2027', 'text': 'b'}])
            self.assertEqual([t['name'] for t in s2024.readSession()], ['Tab2024'])
            self.assertEqual([t['name'] for t in s2027.readSession()], ['Tab2027'])

            # Standalone (dcc_version=None) uses root session file directly
            standalone_dir = Path(tmp) / 'standalone'
            s_standalone = SessionModel(settings_dir=standalone_dir, dcc_version=None)
            self.assertEqual(Path(s_standalone.path), standalone_dir / 'pw_scriptEditor_session.json')

    def test_concurrent_second_save_does_not_clobber_remote_global_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            dcc_dir = Path(tmp) / 'maya'
            m2024 = SettingsModel(settings_dir=dcc_dir, dcc_version='2024')
            m2027 = SettingsModel(settings_dir=dcc_dir, dcc_version='2027')

            s2024 = m2024.read_settings().copy()
            s2027 = m2027.read_settings().copy()

            s2027['wrap'] = False
            m2027.write_settings(s2027)

            # Two consecutive saves from 2024 without touching 'wrap'
            s2024['geometry'] = [1, 2, 300, 400]
            m2024.write_settings(s2024)
            s2024['geometry'] = [10, 20, 500, 600]
            m2024.write_settings(s2024)

            self.assertFalse(
                SettingsModel(settings_dir=dcc_dir, dcc_version='2024').read_settings()['wrap']
            )

    def test_migration_falls_back_to_home_when_maya_app_dir_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            legacy_dir = home / 'mse_settings'
            legacy_dir.mkdir(parents=True)
            (legacy_dir / 'pw_scriptEditor_pref.json').write_text(
                json.dumps({'theme': 'LegacyHomeMaya'}), encoding='utf-8'
            )
            with patch.dict(os.environ, {'HOME': str(home)}, clear=False):
                os.environ.pop('MAYA_APP_DIR', None)
                os.environ.pop('MSE_SETTINGS_DIR', None)
                with patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    data = SettingsModel().read_settings()
                    self.assertEqual(data.get('theme'), 'LegacyHomeMaya')

    @unittest.skipUnless(os.name == 'nt', 'Windows-only USERPROFILE vs Documents HOME test')
    def test_windows_documents_home_is_ignored_in_favor_of_user_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'user'
            docs = profile / 'Documents'
            docs.mkdir(parents=True)
            with patch.object(os, 'name', 'nt'), \
                 patch.dict(os.environ, {'HOME': str(docs), 'USERPROFILE': str(profile)}, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)
                with patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    self.assertEqual(
                        Path(SettingsModel()._get_user_pref_folder()),
                        profile / '.config' / 'mse' / 'maya',
                    )


class SharedThemesTests(unittest.TestCase):
    def setUp(self):
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        ThemesModel._file_signatures.clear()
        SettingsModel._directory_caches.clear()
        SettingsModel._version_caches.clear()
        SettingsModel._migrated_dirs.clear()

    def tearDown(self):
        SettingsModel._cached_settings = None
        ThemesModel._cached_settings = None
        ThemesModel._file_signatures.clear()
        SettingsModel._directory_caches.clear()
        SettingsModel._version_caches.clear()
        SettingsModel._migrated_dirs.clear()

    def test_themes_path_shared_across_dccs_but_isolated_with_settings_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            home.mkdir()
            with patch.dict(os.environ, {'HOME': str(home)}, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)
                expected_shared = home / '.config' / 'mse' / ThemesModel.settings_filename
                for ctx in ('maya', 'hou', 'nuke', 'blender', None):
                    with patch.object(managers, 'context', ctx), \
                         patch.object(managers, 'get_dcc_version', return_value='2024' if ctx else None):
                        self.assertEqual(Path(ThemesModel().path), expected_shared)

                env_dir = root / 'env_dir'
                explicit_dir = root / 'explicit_dir'
                with patch.dict(os.environ, {'MSE_SETTINGS_DIR': str(env_dir)}, clear=False), \
                     patch.object(managers, 'context', 'maya'):
                    self.assertEqual(Path(ThemesModel().path), env_dir / ThemesModel.settings_filename)
                    self.assertEqual(
                        Path(ThemesModel(settings_dir=explicit_dir).path),
                        explicit_dir / ThemesModel.settings_filename,
                    )

    def test_themes_shared_across_dccs_while_active_theme_stays_per_dcc_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            with patch.dict(os.environ, {'HOME': str(home)}, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)

                with patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    maya_themes = ThemesModel()
                    data = maya_themes.read_settings().copy()
                    data['colors'] = {'StudioTheme': {'default': [11, 22, 33]}}
                    maya_themes.write_settings(data)

                    maya_settings = SettingsModel()
                    maya_pref = maya_settings.read_settings().copy()
                    maya_pref['theme'] = 'StudioTheme'
                    maya_settings.write_settings(maya_pref)

                with patch.object(managers, 'context', 'hou'), \
                     patch.object(managers, 'get_dcc_version', return_value='20.5'):
                    hou_themes = ThemesModel().read_settings()
                    self.assertIn('StudioTheme', hou_themes.get('colors', {}))
                    hou_pref = SettingsModel().read_settings()
                    self.assertNotEqual(hou_pref.get('theme'), 'StudioTheme')

                with patch.object(managers, 'context', None), \
                     patch.object(managers, 'get_dcc_version', return_value=None):
                    standalone_themes = ThemesModel().read_settings()
                    self.assertIn('StudioTheme', standalone_themes.get('colors', {}))

    def test_initial_migration_merges_per_dcc_themes_and_respects_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            mse_root = home / '.config' / 'mse'
            (mse_root / 'maya').mkdir(parents=True)
            (mse_root / 'hou').mkdir(parents=True)
            (mse_root / 'nuke').mkdir(parents=True)

            (mse_root / 'maya' / 'pw_scriptEditor_themes.json').write_text(
                json.dumps({'colors': {'SharedName': {'source': 'maya'}, 'MayaOnly': {'source': 'maya'}}}),
                encoding='utf-8',
            )
            (mse_root / 'hou' / 'pw_scriptEditor_themes.json').write_text(
                json.dumps({'colors': {'SharedName': {'source': 'hou'}, 'HouOnly': {'source': 'hou'}}}),
                encoding='utf-8',
            )
            (mse_root / 'nuke' / 'pw_scriptEditor_pref.json').write_text(
                json.dumps({'colors': {'NukeLegacy': {'source': 'nuke'}}}),
                encoding='utf-8',
            )

            with patch.dict(os.environ, {'HOME': str(home)}, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)
                with patch.object(managers, 'context', 'hou'), \
                     patch.object(managers, 'get_dcc_version', return_value='20.5'):
                    ro_data = ThemesModel(read_only=True).read_settings()
                    self.assertEqual(ro_data['colors']['SharedName'], {'source': 'hou'})
                    self.assertIn('MayaOnly', ro_data['colors'])
                    self.assertIn('HouOnly', ro_data['colors'])
                    self.assertIn('NukeLegacy', ro_data['colors'])
                    shared_file = mse_root / ThemesModel.settings_filename
                    self.assertFalse(shared_file.exists())

                    rw_data = ThemesModel(read_only=False).read_settings()
                    self.assertTrue(shared_file.is_file())
                    self.assertEqual(rw_data['colors']['SharedName'], {'source': 'hou'})
                    self.assertIn('MayaOnly', rw_data['colors'])
                    self.assertIn('NukeLegacy', rw_data['colors'])

    def test_deferred_legacy_migration_merges_without_resurrecting_deleted_themes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            home.mkdir()

            maya_legacy = root / 'maya_app' / 'mse_settings'
            maya_legacy.mkdir(parents=True)
            (maya_legacy / 'pw_scriptEditor_themes.json').write_text(
                json.dumps({'colors': {'Shared': {'from': 'maya'}, 'TempTheme': {'from': 'maya'}}}),
                encoding='utf-8',
            )

            hou_legacy = root / 'hou_pref' / 'mse_settings'
            hou_legacy.mkdir(parents=True)
            (hou_legacy / 'pw_scriptEditor_themes.json').write_text(
                json.dumps({'colors': {'Shared': {'from': 'hou'}, 'HouLegacy': {'from': 'hou'}}}),
                encoding='utf-8',
            )

            with patch.dict(os.environ, {
                'HOME': str(home),
                'MAYA_APP_DIR': str(root / 'maya_app'),
                'HOUDINI_USER_PREF_DIR': str(root / 'hou_pref'),
            }, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)

                # Maya runs first and creates shared themes file
                with patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    maya_data = ThemesModel().read_settings()
                    self.assertIn('TempTheme', maya_data['colors'])
                    # User deletes TempTheme
                    updated = {'colors': {'Shared': {'from': 'maya'}}}
                    ThemesModel().write_settings(updated)

                # Houdini runs later for the first time: merges HouLegacy, keeps Maya's Shared,
                # and does NOT resurrect TempTheme
                with patch.object(managers, 'context', 'hou'), \
                     patch.object(managers, 'get_dcc_version', return_value='20.5'):
                    SettingsModel().read_settings()
                    hou_data = ThemesModel().read_settings()
                    self.assertEqual(hou_data['colors']['Shared'], {'from': 'maya'})
                    self.assertIn('HouLegacy', hou_data['colors'])
                    self.assertNotIn('TempTheme', hou_data['colors'])

    def test_external_update_to_shared_themes_is_reloaded_automatically(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            with patch.dict(os.environ, {'HOME': str(home)}, clear=False):
                os.environ.pop('MSE_SETTINGS_DIR', None)
                with patch.object(managers, 'context', 'maya'), \
                     patch.object(managers, 'get_dcc_version', return_value='2024'):
                    model = ThemesModel()
                    data = model.read_settings().copy()
                    data['colors'] = {'First': {'a': 1}}
                    model.write_settings(data)

                    # Simulate another DCC process updating the shared file on disk
                    shared_path = Path(model.path)
                    shared_path.write_text(
                        json.dumps({'colors': {'First': {'a': 1}, 'FromOtherDCC': {'b': 222}}}),
                        encoding='utf-8',
                    )
                    reloaded = ThemesModel().read_settings()
                    self.assertIn('FromOtherDCC', reloaded['colors'])


if __name__ == '__main__':
    unittest.main()
