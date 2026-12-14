"""Tests for DCC native window icon behavior and standalone fallback."""

import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor import managers, scriptEditor
from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.icons import icons
from multi_script_editor.vendor.Qt.QtGui import QColor, QIcon, QPixmap  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget


def _make_solid_icon(color_name):
    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor(color_name))
    return QIcon(pixmap)


class WindowIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        self.app.setWindowIcon(QIcon())

    def test_standalone_sets_pw_icon_and_dcc_preserves_host_icon(self):
        host_icon = _make_solid_icon('magenta')
        self.app.setWindowIcon(host_icon)
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(maximized=False, startup_script_enabled=False)
            settings.write_settings(data)

            with patch.object(managers, 'context', 'maya'):
                with patch.object(scriptEditor.scriptEditorClass, 'appContextMenu', return_value=None):
                    editor = scriptEditor.scriptEditorClass(settings_dir=folder)
                    try:
                        self.assertEqual(
                            editor.windowIcon().pixmap(16, 16).toImage(),
                            host_icon.pixmap(16, 16).toImage(),
                        )
                    finally:
                        editor.close()
                        editor.saveSession = lambda *args, **kwargs: None
                        editor.deleteLater()

            with patch.object(managers, 'context', None):
                standalone_editor = scriptEditor.scriptEditorClass(settings_dir=folder)
                try:
                    expected_pw = QIcon(icons['pw'])
                    self.assertEqual(
                        standalone_editor.windowIcon().pixmap(16, 16).toImage(),
                        expected_pw.pixmap(16, 16).toImage(),
                    )
                finally:
                    standalone_editor.close()
                    standalone_editor.saveSession = lambda *args, **kwargs: None
                    standalone_editor.deleteLater()
            self.app.processEvents()

    def test_blender_show_uses_native_binary_icon_when_available(self):
        native_icon = _make_solid_icon('cyan')
        dummy_window = SimpleNamespace(
            show=lambda: None,
            raise_=lambda: None,
            activateWindow=lambda: None,
            isVisible=lambda: False,
        )
        with tempfile.TemporaryDirectory() as folder:
            fake_blender = Path(folder) / 'blender.exe'
            fake_blender.write_bytes(b'')
            fake_bpy = SimpleNamespace(
                app=SimpleNamespace(
                    binary_path=str(fake_blender),
                    timers=SimpleNamespace(is_registered=lambda fn: True),
                )
            )
            with patch.dict(sys.modules, {'bpy': fake_bpy}):
                _blender = importlib.import_module('multi_script_editor.managers._blender')
                self.app.setWindowIcon(QIcon())
                with patch.object(_blender, 'bpy', fake_bpy):
                    with patch.object(_blender.sys, 'platform', 'win32'):
                        with patch.object(_blender, '_blender_window', dummy_window):
                            with patch.object(_blender.QFileIconProvider, 'icon', return_value=native_icon):
                                _blender.show()
                                self.assertEqual(
                                    self.app.windowIcon().pixmap(16, 16).toImage(),
                                    native_icon.pixmap(16, 16).toImage(),
                                )

    def test_blender_show_falls_back_to_bundled_icon(self):
        dummy_window = SimpleNamespace(
            show=lambda: None,
            raise_=lambda: None,
            activateWindow=lambda: None,
            isVisible=lambda: False,
        )
        fake_bpy = SimpleNamespace(
            app=SimpleNamespace(
                binary_path='',
                timers=SimpleNamespace(is_registered=lambda fn: True),
            )
        )
        with patch.dict(sys.modules, {'bpy': fake_bpy}):
            _blender = importlib.import_module('multi_script_editor.managers._blender')
            with patch.object(_blender, 'bpy', fake_bpy):
                with patch.object(_blender, '_blender_window', dummy_window):
                    _blender.show()
                    expected = QIcon(icons['blender'])
                    self.assertEqual(
                        self.app.windowIcon().pixmap(16, 16).toImage(),
                        expected.pixmap(16, 16).toImage(),
                    )


if __name__ == '__main__':
    unittest.main()
