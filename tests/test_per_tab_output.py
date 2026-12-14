"""Hybrid per-tab output windows, lifecycle safety, and adaptive elapsed formatting."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import QEvent, QEventLoop, QTimer
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QApplication, QMenu
from multi_script_editor.widgets.outputWidget import format_elapsed


class FormatElapsedTests(unittest.TestCase):
    def test_adaptive_units_and_rounding_boundaries(self):
        self.assertEqual(format_elapsed(-1.5), '0.0 ms')
        self.assertEqual(format_elapsed(0.0), '0.0 ms')
        self.assertEqual(format_elapsed(0.00012), '0.1 ms')
        self.assertEqual(format_elapsed(0.99994), '999.9 ms')
        self.assertEqual(format_elapsed(0.99995), '1.000 s')
        self.assertEqual(format_elapsed(12.3456), '12.346 s')
        self.assertEqual(format_elapsed(59.9994), '59.999 s')
        self.assertEqual(format_elapsed(59.9995), '00:01:00.000')
        self.assertEqual(format_elapsed(3661.005), '01:01:01.005')


class PerTabOutputWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        argv_patch = mock.patch.object(sys, 'argv', ['mse-test'])
        argv_patch.start()
        self.addCleanup(argv_patch.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)
        self.editor.clearHistory()

    def tearDown(self):
        for index in range(self.editor.tab.count()):
            self.editor.tab.widget(index).edit.document().setModified(False)
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.folder.cleanup()

    def execute(self, command):
        self.editor.execute_command_requested.emit(command, False)

    def test_cross_tab_execution_output_stays_bound_to_originating_tab(self):
        self.editor.tab.addNewTab('Second', '')
        self.editor.set_tab_dedicated_output(0, True)
        self.editor.set_tab_dedicated_output(1, True)

        self.editor.tab.setCurrentIndex(0)
        out0 = self.editor.out
        self.editor.tab.setCurrentIndex(1)
        out1 = self.editor.out
        self.assertIsNot(out0, out1)
        self.assertIsNot(out0, self.editor.shared_out)
        self.assertIsNot(out1, self.editor.shared_out)

        self.editor.tab.setCurrentIndex(0)
        self.editor.namespace['switch_to_second'] = lambda: self.editor.tab.setCurrentIndex(1)
        self.execute("print('before')\nswitch_to_second()\nprint('after')")

        self.assertIn('before', out0.toPlainText())
        self.assertIn('after', out0.toPlainText())
        self.assertNotIn('after', out1.toPlainText())
        self.assertIs(self.editor.out, out1)

    def test_global_and_per_tab_modes_icons_and_scope_badge(self):
        self.editor.tab.addNewTab('Second', '')
        self.editor.tab.setCurrentIndex(0)
        self.assertIs(self.editor.out, self.editor.shared_out)
        self.assertTrue(self.editor.tab.tabIcon(0).isNull())
        self.assertTrue(self.editor.shared_out.execution_navigation.scope_label.isHidden())

        self.editor.set_tab_dedicated_output(0, True)
        out0 = self.editor.out
        self.assertIsNot(out0, self.editor.shared_out)
        self.assertFalse(self.editor.tab.tabIcon(0).isNull())
        self.assertTrue(self.editor.tab.tabIcon(1).isNull())
        self.assertFalse(out0.execution_navigation.scope_label.isHidden())
        self.assertEqual(
            out0.execution_navigation.scope_label.text(),
            self.editor.tab.tabText(0),
        )

        # Global mode gives all tabs dedicated outputs while preserving individual flags.
        self.editor.togglePerTabOutput(True)
        self.assertFalse(self.editor.tab.tabIcon(1).isNull())
        self.editor.tab.setCurrentIndex(1)
        out1 = self.editor.out
        self.assertIsNot(out1, self.editor.shared_out)
        self.assertIsNot(out1, out0)

        # Turning off global mode discards non-pinned tab outputs but keeps pinned ones.
        self.editor.togglePerTabOutput(False)
        self.assertIs(self.editor.out, self.editor.shared_out)
        self.assertTrue(self.editor.tab.tabIcon(1).isNull())
        self.assertFalse(self.editor.tab.tabIcon(0).isNull())
        self.editor.tab.setCurrentIndex(0)
        self.assertIs(self.editor.out, out0)

    def test_settings_and_session_persistence(self):
        self.editor.tab.addNewTab('Pinned', 'x = 1')
        self.editor.set_tab_dedicated_output(1, True)
        self.editor.togglePerTabOutput(True)
        self.editor.saveSettings()
        self.editor.saveSession()

        reloaded = scriptEditorClass(settings_dir=self.folder.name)
        try:
            self.assertTrue(reloaded.perTabOutput_act.isChecked())
            self.assertFalse(reloaded.tab.widget(0).has_dedicated_output)
            self.assertTrue(reloaded.tab.widget(1).has_dedicated_output)
            reloaded.togglePerTabOutput(False)
            self.assertFalse(reloaded.tab.tabIcon(1).isNull())
            self.assertTrue(reloaded.tab.tabIcon(0).isNull())
        finally:
            for index in range(reloaded.tab.count()):
                reloaded.tab.widget(index).edit.document().setModified(False)
            reloaded.saveSession = lambda *args, **kwargs: None
            reloaded.close()
            reloaded.deleteLater()
            self.app.processEvents()

    def test_tab_close_clear_and_rename_sync_outputs(self):
        self.editor.tab.addNewTab('Work', '')
        self.editor.set_tab_dedicated_output(1, True)
        self.editor.tab.setCurrentIndex(1)
        out1 = self.editor.out
        self.assertEqual(self.editor.output_stack.count(), 2)

        self.editor.tab.setTabText(1, 'RenamedWork')
        self.editor.refresh_tab_output_scope(self.editor.tab.widget(1))
        self.assertEqual(out1.execution_navigation.scope_label.text(), 'RenamedWork')

        self.editor.tab.closeTab(1)
        self.assertTrue(out1._discarded)
        self.assertEqual(self.editor.output_stack.count(), 1)
        self.assertIs(self.editor.out, self.editor.shared_out)

        self.editor.set_tab_dedicated_output(0, True)
        out0 = self.editor.out
        self.assertEqual(self.editor.output_stack.count(), 2)
        self.editor.tab.clear()
        self.assertTrue(out0._discarded)
        self.assertEqual(self.editor.output_stack.count(), 1)
        self.assertIs(self.editor.out, self.editor.shared_out)

    def test_discard_during_finish_execution_footer_with_nested_event_loop_is_safe(self):
        self.editor.recordExecutionTime_act.setChecked(True)
        self.editor.set_tab_dedicated_output(0, True)
        out0 = self.editor.out
        discarded_once = []
        emitted_after_discard = []

        def on_text_changed():
            if not discarded_once and 'Elapsed ' in out0.toPlainText():
                discarded_once.append(True)
                self.editor.set_tab_dedicated_output(0, False)
                loop = QEventLoop()
                QTimer.singleShot(0, loop.quit)
                loop.exec_()

        def on_exec_changed(index):
            if out0._discarded:
                emitted_after_discard.append(index)

        out0.textChanged.connect(on_text_changed)
        out0.execution_changed.connect(on_exec_changed)
        try:
            self.execute("print('hello')")
        finally:
            self.app.processEvents()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)

        self.assertEqual(discarded_once, [True])
        self.assertEqual(emitted_after_discard, [])
        self.assertIs(self.editor.out, self.editor.shared_out)
        self.assertEqual(self.editor._presenter._execution_stack, [])

    def test_output_font_zoom_syncs_across_outputs_and_preserves_stop_button_font(self):
        self.editor.tab.addNewTab('Second', '')
        self.editor.set_tab_dedicated_output(0, True)
        self.editor.tab.setCurrentIndex(0)
        out0 = self.editor.out
        base_size = out0.getFontSize()

        out0.changeFontSize(True)
        out0.changeFontSize(True)
        expected_size = base_size + 2

        self.assertEqual(out0.getFontSize(), expected_size)
        self.assertEqual(self.editor.shared_out.getFontSize(), expected_size)
        self.assertEqual(self.editor.stop_button.font().pointSize(), expected_size)

        # Lazily creating another dedicated output inherits the zoomed font size.
        self.editor.set_tab_dedicated_output(1, True)
        self.editor.tab.setCurrentIndex(1)
        out1 = self.editor.out
        self.assertEqual(out1.getFontSize(), expected_size)
        self.assertEqual(self.editor.stop_button.font().pointSize(), expected_size)

    def test_tab_context_menu_does_not_leak_actions_and_shows_submenu_status_tip(self):
        before_count = len(self.editor.tab.findChildren(QAction))
        seen_menus = []

        class _NoExecMenu(QMenu):
            def exec_(self, *args, **kwargs):
                seen_menus.append(self)
                return None

        temp_file = Path(self.folder.name) / 'sample.py'
        temp_file.write_text('', encoding='utf-8')
        self.editor.tab.widget(0).file_path = str(temp_file)

        with mock.patch('multi_script_editor.widgets.tabWidget.QMenu', _NoExecMenu):
            pos = self.editor.tab.tabBar().tabRect(0).center()
            for _ in range(5):
                self.editor.tab.openMenu(pos)
            compare_actions = [
                act for act in seen_menus[-1].actions()
                if act.text() == 'Compare with...'
            ]
            self.assertEqual(len(compare_actions), 1)
            self.assertTrue(bool(compare_actions[0].statusTip()))
            seen_menus[-1].hovered.emit(compare_actions[0])
            self.assertEqual(
                self.editor.statusBar().currentMessage(),
                compare_actions[0].statusTip(),
            )
        seen_menus.clear()
        self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        after_count = len(self.editor.tab.findChildren(QAction))
        self.assertEqual(after_count, before_count)

    def test_tab_context_menu_toggles_dedicated_output(self):
        seen_menus = []

        class _NoExecMenu(QMenu):
            def exec_(self, *args, **kwargs):
                seen_menus.append(self)
                return None

        with mock.patch('multi_script_editor.widgets.tabWidget.QMenu', _NoExecMenu):
            pos = self.editor.tab.tabBar().tabRect(0).center()
            self.editor.tab.openMenu(pos)
            enable_act = next(
                act for act in seen_menus[-1].actions()
                if act.text() == 'Dedicated Output Window'
            )
            self.assertFalse(enable_act.isChecked())
            enable_act.trigger()
            self.assertTrue(self.editor.tab.widget(0).has_dedicated_output)

            pos = self.editor.tab.tabBar().tabRect(0).center()
            self.editor.tab.openMenu(pos)
            disable_act = next(
                act for act in seen_menus[-1].actions()
                if act.text() == 'Disable Dedicated Output'
            )
            self.assertTrue(disable_act.isChecked())
            disable_act.trigger()
            self.assertFalse(self.editor.tab.widget(0).has_dedicated_output)
        seen_menus.clear()


if __name__ == '__main__':
    unittest.main()
