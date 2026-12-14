"""Exercise Nuke window lookup without importing the host-only module."""

import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from multi_script_editor.vendor.Qt import QtCompat as RealQtCompat
from multi_script_editor.vendor.Qt.QtCore import Qt as RealQt


class NukeWindowParentTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / 'multi_script_editor/managers/_nuke.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in ('getMainWindow', 'showWindow')]
        self.app = Mock()
        self.namespace = {'QApplication': Mock(), 'scriptEditor': Mock(),
                          'Qt': SimpleNamespace(WindowType_Mask=0xff, Dialog=3,
                                                WA_DeleteOnClose=55,
                                                WindowFlags=int),
                          'QtCompat': SimpleNamespace(enumValue=int),
                          'managers': SimpleNamespace(_s='w'), '_nuke_window': None}
        self.namespace['scriptEditor'].create_editor_instance.return_value._session_shutdown_saved = False
        self.namespace['QApplication'].instance.return_value = self.app
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), 'exec'),
             self.namespace)

    def test_no_application(self):
        self.namespace['QApplication'].instance.return_value = None
        self.assertIsNone(self.namespace['getMainWindow']())

    def test_lookup_includes_derived_host_window(self):
        unrelated = Mock()
        unrelated.inherits.return_value = False
        host = Mock()
        host.inherits.return_value = True
        self.app.topLevelWidgets.return_value = [unrelated, host]
        self.assertIs(self.namespace['getMainWindow'](), host)
        host.inherits.assert_called_once_with('Foundry::UI::DockMainWindow')

    def test_host_created_after_initial_lookup_is_used_at_launch(self):
        self.app.topLevelWidgets.return_value = []
        self.assertIsNone(self.namespace['getMainWindow']())
        host = Mock()
        host.inherits.return_value = True
        self.app.topLevelWidgets.return_value = [host]
        editor = self.namespace['showWindow']()
        self.namespace['scriptEditor'].create_editor_instance.assert_called_once_with(host)
        self.assertIs(self.namespace['showWindow'](), editor)
        self.namespace['scriptEditor'].create_editor_instance.assert_called_once()

    def test_linux_dialog_preserves_parent_and_window_hints(self):
        self.namespace['managers']._s = 'l'
        host = Mock()
        host.inherits.return_value = True
        self.app.topLevelWidgets.return_value = [host]
        editor = self.namespace['scriptEditor'].create_editor_instance.return_value
        # Qt.Window with minimize, maximize, close and always-on-top hints.
        hints = 0x4000 | 0x8000 | 0x8000000 | 0x40000
        editor.windowFlags.return_value = 1 | hints

        self.assertIs(self.namespace['showWindow'](), editor)

        self.namespace['scriptEditor'].create_editor_instance.assert_called_once_with(host)
        editor.setWindowFlags.assert_called_once_with(hints | 3)
        editor.setParent.assert_not_called()
        editor.setAttribute.assert_called_once_with(55, True)
        editor.setWindowModality.assert_not_called()
        editor.show.assert_called_once_with()
        self.assertIs(self.namespace['showWindow'](), editor)
        editor.setWindowFlags.assert_called_once()
        editor.raise_.assert_called_once_with()
        editor.activateWindow.assert_called_once_with()

    def test_linux_dialog_preserves_close_button_with_real_qt_flags(self):
        self.namespace['Qt'] = RealQt
        self.namespace['QtCompat'] = RealQtCompat
        self.namespace['managers']._s = 'l'
        host = Mock()
        host.inherits.return_value = True
        self.app.topLevelWidgets.return_value = [host]
        editor = self.namespace['scriptEditor'].create_editor_instance.return_value
        initial_flags = (
            RealQt.Window
            | RealQt.WindowMinimizeButtonHint
            | RealQt.WindowMaximizeButtonHint
            | RealQt.WindowCloseButtonHint
            | RealQt.WindowStaysOnTopHint
        )
        editor.windowFlags.return_value = initial_flags

        self.assertIs(self.namespace['showWindow'](), editor)

        editor.setWindowFlags.assert_called_once()
        result = editor.setWindowFlags.call_args[0][0]
        self.assertEqual(result & RealQt.WindowType_Mask, RealQt.Dialog)
        self.assertTrue(bool(result & RealQt.WindowCloseButtonHint))
        self.assertTrue(bool(result & RealQt.WindowMinimizeButtonHint))
        self.assertTrue(bool(result & RealQt.WindowMaximizeButtonHint))
        self.assertTrue(bool(result & RealQt.WindowStaysOnTopHint))

    def test_windows_and_mac_keep_original_window_flags(self):
        for platform in ('w', 'x'):
            with self.subTest(platform=platform):
                self.namespace['managers']._s = platform
                self.namespace['_nuke_window'] = None
                self.app.topLevelWidgets.return_value = []
                editor = self.namespace['showWindow']()
                editor.windowFlags.assert_not_called()
                editor.setWindowFlags.assert_not_called()
                editor.setParent.assert_not_called()


if __name__ == '__main__':
    unittest.main()
