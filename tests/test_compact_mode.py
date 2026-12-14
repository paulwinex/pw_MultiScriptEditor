"""Compact mode must remain reversible while menus are hidden."""

import sys
import tempfile
import time
import unittest
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import multi_script_editor.vendor.Qt

from multi_script_editor import vendor
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import Qt
from multi_script_editor.vendor.Qt.QtWidgets import QApplication

QTest = import_module(vendor.Qt.__binding__ + '.QtTest').QTest


class CompactModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_menu_and_shortcut_restore_layout_after_settings_reload(self):
        for initial_compact in (False, True):
            with self.subTest(initial_compact=initial_compact), tempfile.TemporaryDirectory() as folder:
                editor = scriptEditorClass(settings_dir=folder, compact=initial_compact)
                editor.show()
                editor.activateWindow()
                try:
                    deadline = time.monotonic() + .15
                    while time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(.005)
                    action = editor.compactMode_act
                    self.assertIn(action, editor.view_menu.actions())
                    self.assertIn(action, editor.actions())
                    self.assertTrue(action.statusTip())
                    self.assertEqual(editor.defaultShortcutMapping()['compactMode_act'],
                                     ['F11'])
                    self.assertEqual(action.isChecked(), initial_compact)
                    if not initial_compact:
                        editor.toggleEditorToolbar_act.setChecked(False)
                        editor.showOutput_act.setChecked(False)
                        editor.toggleOutput(False)
                        action.trigger()
                    self.assertTrue(editor.compact)
                    editor.tab.addNewTab('compact.py', 'value = 1\n')
                    editor.saveSettings()
                    editor.loadSettings()
                    self.assertFalse(editor.menubar.isVisible())
                    self.assertFalse(editor.editor_toolbar.isVisible())
                    self.assertFalse(editor.out.isVisible())
                    self.assertFalse(editor.tab.tabBar().isVisible())
                    self.assertTrue(editor.tab.currentWidget().lineNum.isVisible())
                    editor.tab.current().setFocus()
                    QTest.keyClick(editor.tab.current(), Qt.Key_F11)
                    self.app.processEvents()
                    self.assertFalse(editor.compact)
                    self.assertFalse(action.isChecked())
                    self.assertTrue(editor.menubar.isVisible())
                    self.assertTrue(editor.tab.tabBar().isVisible())
                    self.assertTrue(editor.statusBar().isVisible())
                    self.assertEqual(editor.editor_toolbar.isVisible(), initial_compact)
                    self.assertEqual(editor.out.isVisible(), initial_compact)
                finally:
                    for index in range(editor.tab.count()):
                        editor.tab.widget(index).edit.document().setModified(False)
                    editor.close()
                    editor.saveSession = lambda *args, **kwargs: None
                    editor.deleteLater()
                    self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
