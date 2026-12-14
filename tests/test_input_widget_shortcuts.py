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

from multi_script_editor.vendor.Qt.QtCore import Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget  # noqa: E402
from multi_script_editor.widgets import inputWidget  # noqa: E402


class InputWidgetShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.parent = QWidget()

    def tearDown(self):
        self.parent.deleteLater()
        self.app.processEvents()

    def test_browser_preview_action_owns_the_shortcut(self):
        with patch.object(
            inputWidget.inputClass,
            'open_browser_or_markdown_preview',
            autospec=True,
        ) as callback:
            editor = inputWidget.inputClass(self.parent)
            action = editor.open_browser_preview_action

            self.assertEqual(
                action.shortcut().toString(),
                'Ctrl+Alt+Shift+B',
            )
            self.assertEqual(action.shortcutContext(), Qt.WidgetShortcut)
            self.assertIn(action, editor.actions())

            action.trigger()
            callback.assert_called_once_with(editor)
            editor.deleteLater()

    def test_browser_preview_action_opens_html_file(self):
        handle = tempfile.NamedTemporaryFile(suffix='.html', delete=False)
        handle.close()
        self.parent.file_path = handle.name
        editor = inputWidget.inputClass(self.parent)

        try:
            with patch.object(inputWidget.webbrowser, 'open') as open_browser:
                editor.open_browser_or_markdown_preview()

            open_browser.assert_called_once_with(handle.name)
        finally:
            editor.deleteLater()
            os.unlink(handle.name)


if __name__ == '__main__':
    unittest.main()
