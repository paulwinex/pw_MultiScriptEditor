"""Restoring a maximized window must finish initialization and run startup code."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtWidgets import QApplication


class MaximizedStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_restored_maximized_window_runs_startup_once_without_qt_exceptions(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(maximized=True, startup_script_enabled=True,
                        startup_script_mode='inline', startup_script_code=(
                            "self_output.setProperty('startup_regression_runs', "
                            "(self_output.property('startup_regression_runs') or 0) + 1)"))
            settings.write_settings(data)
            editor = None
            qt_errors = []
            with patch('sys.excepthook', side_effect=lambda *args: qt_errors.append(args)):
                try:
                    editor = scriptEditorClass(settings_dir=folder)
                    editor.show()
                    for _ in range(3):
                        self.app.processEvents()
                    self.assertEqual(qt_errors, [])
                    self.assertTrue(editor.isMaximized())
                    self.assertTrue(editor._startup_script_scheduled)
                    self.assertEqual(editor.out.property('startup_regression_runs'), 1)
                    editor.hide()
                    editor.show()
                    self.app.processEvents()
                    self.assertEqual(editor.out.property('startup_regression_runs'), 1)
                finally:
                    if editor is not None:
                        editor.close()
                        editor.saveSession = lambda *args, **kwargs: None
                        editor.deleteLater()
                        self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
