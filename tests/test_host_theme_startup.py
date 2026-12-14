"""Host QSS must not override the editor theme on its first display."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtGui import QColor
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget


class HostThemeStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_first_display_matches_reapplied_theme_with_styled_host(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(theme='Monokai', maximized=False,
                        startup_script_enabled=False)
            settings.write_settings(data)
            host = QWidget()
            host.setStyleSheet(
                'QWidget { background-color: #383838; } '
                'QTabBar::tab { background: #555555; }'
            )
            editor = scriptEditorClass(host, settings_dir=folder)
            try:
                editor.show()
                for _ in range(3):
                    self.app.processEvents()
                gutter = editor.tab.currentWidget().lineNum
                widgets = (editor.tab.tabBar(), gutter)
                initial = [widget.grab().toImage() for widget in widgets]
                self.assertEqual(
                    gutter.palette().window().color(),
                    QColor(*editor._current_colors_cache['window']),
                )
                editor.applyTheme('Monokai')
                for _ in range(3):
                    self.app.processEvents()
                reapplied = [widget.grab().toImage() for widget in widgets]
                self.assertEqual(initial, reapplied)
            finally:
                editor.close()
                editor.saveSession = lambda *args, **kwargs: None
                editor.deleteLater()
                host.deleteLater()
                self.app.processEvents()

    def test_hidden_explorer_defers_filesystem_model_until_shown(self):
        with tempfile.TemporaryDirectory() as folder:
            subdir = Path(folder) / 'sub'
            subdir.mkdir()
            script_file = subdir / 'script.py'
            script_file.write_text('x = 1\n', encoding='utf-8')
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                show_explorer=False,
                explorer_current_path=folder,
                explorer_auto_sync=True,
                output_bottom=False,
                show_output=False,
                maximized=False,
                startup_script_enabled=False,
            )
            settings.write_settings(data)
            editor = scriptEditorClass(settings_dir=folder)
            try:
                editor.show()
                for _ in range(3):
                    self.app.processEvents()
                self.assertEqual(
                    os.path.abspath(editor.explorer_widget.get_current_root()),
                    os.path.abspath(folder),
                )
                self.assertFalse(editor.explorer_widget._is_initialized)
                editor.tab.addNewTab('script.py', 'x = 1\n', file_path=str(script_file))
                self.app.processEvents()
                self.assertEqual(
                    os.path.abspath(editor.explorer_widget.get_current_root()),
                    os.path.abspath(str(subdir)),
                )
                self.assertFalse(editor.explorer_widget._is_initialized)
                editor.horizontal_splitter.setSizes([280, 520])
                for _ in range(3):
                    self.app.processEvents()
                self.assertTrue(editor.explorer_widget._is_initialized)
            finally:
                editor.close()
                editor.saveSession = lambda *args, **kwargs: None
                editor.deleteLater()
                self.app.processEvents()

    def test_close_stops_background_timers_and_removes_app_event_filter(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(maximized=False, startup_script_enabled=False)
            settings.write_settings(data)
            editor = scriptEditorClass(settings_dir=folder)
            try:
                editor.show()
                self.app.processEvents()
                self.assertTrue(editor.tab._app_event_filter_installed)
                self.assertTrue(editor.autosave_timer.isActive())
                container = editor.tab.widget(0)
                container._git_status_info = {'in_repo': True, 'status_code': 'M'}
                editor._version_control_enabled = False
                editor.refresh_git_status()
                self.assertIsNone(container._git_status_info)
                editor.close()
                self.assertFalse(editor.tab._app_event_filter_installed)
                self.assertFalse(editor.autosave_timer.isActive())
            finally:
                editor.saveSession = lambda *args, **kwargs: None
                editor.deleteLater()
                self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
