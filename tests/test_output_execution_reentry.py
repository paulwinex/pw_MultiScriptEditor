"""Synchronous output signals must not duplicate execution numbers or lose entries."""

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.widgets.outputWidget import outputClass


class OutputExecutionReentryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_clear_during_footer_discards_stale_notification_and_keeps_navigation_usable(self):
        with tempfile.TemporaryDirectory() as folder:
            output = outputClass(settings_dir=folder)
            now = datetime(2026, 11, 21, 10, 0, 0)
            notifications = []
            output.execution_changed.connect(notifications.append)
            record = output.begin_execution(now, 'Outer')
            cleared = False

            def clear_on_footer():
                nonlocal cleared
                if not cleared and 'Elapsed' in output.toPlainText():
                    cleared = True
                    output.clear()

            output.textChanged.connect(clear_on_footer)
            qt_errors = []
            try:
                with patch('sys.excepthook', side_effect=lambda *args: qt_errors.append(args)):
                    output.finish_execution(record, now, .01, True)
                self.assertTrue(cleared)
                self.assertEqual(qt_errors, [])
                self.assertEqual(notifications, [0, -1])
                self.assertEqual(output.executions, [])
                self.assertEqual(output.toPlainText(), '')
                nav = output.execution_navigation
                self.assertEqual(nav.selector.count(), 0)
                self.assertFalse(nav.selector.signalsBlocked())
                next_record = output.begin_execution(now, 'After clear')
                output.showMessage('next code')
                output.finish_execution(next_record, now, .02, True)
                self.assertEqual(nav.selector.count(), 1)
                self.assertTrue(nav.selector.currentText().startswith('#1 · After clear'))
                nav.start_button.click()
                self.assertEqual(output.textCursor().block().text(), '#1 · After clear · Start 10:00:00')
                nav.selector.activated.emit(nav.selector.currentIndex())
                self.assertIn(' · End 10:00:00', output.textCursor().block().text())
            finally:
                output.textChanged.disconnect(clear_on_footer)
                output.close()
                output.deleteLater()
                self.app.processEvents()

    def test_clear_and_new_run_from_notification_discards_pending_state_updates(self):
        with tempfile.TemporaryDirectory() as folder:
            output = outputClass(settings_dir=folder)
            outer = output.begin_execution(None, 'Outer')
            cleared = []

            def clear_and_run(index):
                if index == 1 and not cleared:
                    cleared.append(True)
                    output.clear()
                    fresh = output.begin_execution(None, 'After clear', show_timestamps=False)
                    self.assertEqual(output.execution_navigation.selector.count(), 1)
                    self.assertTrue(output.execution_navigation.selector.currentText().endswith(' · Running…'))
                    output.finish_execution(fresh, None, .01, True)

            output.execution_changed.connect(clear_and_run)
            errors = []
            try:
                with patch('sys.excepthook', side_effect=lambda *args: errors.append(args)):
                    middle = output.begin_execution(datetime.now(), 'Middle')
                    output.finish_execution(middle, None, .02, True)
                    output.finish_execution(outer, None, .03, True)
                self.assertEqual(errors, [])
                self.assertEqual(cleared, [True])
                self.assertEqual(output.toPlainText(), '')
                self.assertEqual(output.execution_navigation.selector.count(), 1)
                self.assertTrue(output.execution_navigation.selector.currentText().startswith('#1 · After clear'))
                self.assertTrue(output.executions[0]['success'])
                self.assertEqual(output._execution_stack, [])
            finally:
                output.execution_changed.disconnect(clear_and_run)
                output.close()
                output.deleteLater()
                self.app.processEvents()

    def test_text_changed_reentry_keeps_both_execution_numbers_and_navigation_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            output = outputClass(settings_dir=folder)
            nested_started = False
            now = datetime(2026, 11, 21, 10, 0, 0)

            def execute_nested_once():
                nonlocal nested_started
                if not nested_started:
                    nested_started = True
                    nested = output.begin_execution(now, 'Nested')
                    output.showMessage('nested code')
                    output.finish_execution(nested, now, .01, True)

            output.textChanged.connect(execute_nested_once)
            try:
                outer = output.begin_execution(now, 'Outer')
                output.showMessage('outer code')
                output.finish_execution(outer, now, .02, True)
                output.textChanged.disconnect(execute_nested_once)

                self.assertTrue(nested_started)
                self.assertEqual([record['index'] for record in output.executions], [0, 1])
                labels = [line.split()[0] for line in output.toPlainText().splitlines()
                          if line.startswith('#')]
                self.assertEqual(labels, ['#1', '#2', '#2', '#1'])
                nav = output.execution_navigation
                self.assertEqual(nav.selector.count(), 2)
                for index, label in enumerate(('Outer', 'Nested')):
                    prefix = '#{} · '.format(index + 1)
                    self.assertTrue(nav.selector.itemText(index).startswith(prefix + label))
                    nav.selector.setCurrentIndex(index)
                    nav.start_button.click()
                    self.assertEqual(output.textCursor().block().text(), prefix + label + ' · Start 10:00:00')
                    nav.selector.activated.emit(nav.selector.currentIndex())
                    self.assertTrue(output.textCursor().block().text().startswith(prefix + label))
                    self.assertIn(' · End 10:00:00', output.textCursor().block().text())
            finally:
                output.close()
                output.deleteLater()
                self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
