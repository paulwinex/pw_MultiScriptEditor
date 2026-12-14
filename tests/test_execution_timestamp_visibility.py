"""Output timestamp visibility never disables execution history measurements."""

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import QTimer
from multi_script_editor.vendor.Qt.QtWidgets import QApplication


class ExecutionTimestampVisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)
        self.editor.clearHistory()
        self.editor.recordExecutionTime_act.setChecked(False)

    def tearDown(self):
        for index in range(self.editor.tab.count()):
            self.editor.tab.widget(index).edit.document().setModified(False)
        self.editor.autosave_timer.stop()
        self.editor.session_save_timer.stop()
        self.editor.close()
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def execute(self, command):
        self.editor.execute_command_requested.emit(command, False)

    def test_query_end_reaches_last_wrapped_line_and_preserves_its_position(self):
        self.editor.resize(650, 500)
        self.editor.show()
        self.editor.echo_code_act.setChecked(False)
        output = self.editor.out
        output.wordWrap(True)
        self.app.processEvents()
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('query_target')
        edit.selectAll()
        for text in ('long result ' * 2000, 'header\n' + 'long result ' * 2000):
            with self.subTest(multiline='\n' in text):
                output.clear()
                output.showMessage('previous output')
                start = output.document().lastBlock().position()
                self.editor.namespace['query_target'] = text
                self.editor.print_act.trigger()
                self.app.processEvents()
                last = output.document().lastBlock().previous()
                end = last.position() + len(last.text())
                nav = output.execution_navigation
                nav.start_button.click()
                self.assertEqual(output.textCursor().position(), start)
                nav.start_button.click()
                self.assertEqual(output.textCursor().position(), end)
                self.assertGreater(output.verticalScrollBar().maximum(), 20)
                self.assertGreaterEqual(output.verticalScrollBar().value(), output.verticalScrollBar().maximum() - 2)
                self.assertFalse(output.textCursor().hasSelection())
                output.showMessage('unrelated later output')
                nav.start_button.click()
                nav.start_button.click()
                self.assertEqual(output.textCursor().position(), end)
                self.assertEqual(output.executions, [])
        output.clear()
        self.assertFalse(output.execution_navigation.start_button.isEnabled())

    def test_queries_toggle_between_result_bounds_without_history(self):
        self.editor.echo_code_act.setChecked(False)
        self.editor.namespace['query_target'] = [101, 202]
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('query_target')
        edit.selectAll()
        output = self.editor.out
        nav = output.execution_navigation
        for action in (self.editor.dir_act, self.editor.help_act, self.editor.print_act, self.editor.type_act):
            with self.subTest(action=action.text()):
                output.clear()
                output.showMessage('previous output')
                start = output.document().lastBlock().blockNumber()
                action.trigger()
                block = output.document().lastBlock()
                while not block.text() and block.previous().blockNumber() >= start:
                    block = block.previous()
                end = block.blockNumber()
                self.assertTrue(nav.start_button.isEnabled())
                self.assertEqual(nav.start_button.isChecked(), action is self.editor.help_act)
                if nav.start_button.isChecked():
                    nav.start_button.click()
                    self.assertEqual(output.textCursor().blockNumber(), end)
                nav.start_button.click()
                self.assertEqual(output.textCursor().blockNumber(), start)
                self.assertFalse(output.textCursor().hasSelection())
                nav.start_button.click()
                self.assertEqual(output.textCursor().blockNumber(), end)
                output.showMessage('unrelated later output')
                nav.start_button.click()
                nav.start_button.click()
                self.assertEqual(output.textCursor().blockNumber(), end)
                self.assertEqual(output.executions, [])
                self.assertEqual(nav.selector.count(), 0)

    def test_empty_print_query_still_has_a_safe_navigation_range(self):
        self.editor.echo_code_act.setChecked(False)
        self.editor.namespace['empty_query'] = ''
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('empty_query')
        edit.selectAll()
        self.editor.print_act.trigger()
        nav = self.editor.output_navigation
        self.assertTrue(nav.start_button.isEnabled())
        nav.start_button.click()
        self.assertEqual(self.editor.out.textCursor().blockNumber(), 0)
        nav.start_button.click()
        self.assertEqual(self.editor.out.textCursor().blockNumber(), 0)
        self.assertEqual(self.editor.out.executions, [])

    def test_query_navigation_returns_to_selected_execution_and_clears(self):
        self.editor.echo_code_act.setChecked(False)
        self.execute("print('recorded')")
        output = self.editor.out
        record = output.executions[0]
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('list')
        edit.selectAll()
        self.editor.help_act.trigger()
        nav = output.execution_navigation
        self.assertEqual(len(output.executions), 1)
        self.assertEqual(nav.selector.count(), 1)
        self.assertEqual(nav.selector.currentIndex(), -1)
        self.assertIn('query', nav.start_button.statusTip())
        nav.selector.setCurrentIndex(0)
        self.assertEqual(output.textCursor().blockNumber(), record['end'].blockNumber())
        nav.start_button.click()
        self.assertEqual(output.textCursor().blockNumber(), record['start'].blockNumber())
        self.assertNotIn('query', nav.start_button.statusTip())
        self.editor.help_act.trigger()
        self.execute("print('new execution')")
        nav.start_button.click()
        self.assertEqual(output.textCursor().blockNumber(), output.executions[1]['start'].blockNumber())
        output.clear()
        self.assertFalse(nav.start_button.isEnabled())
        self.assertFalse(nav.start_button.isChecked())
        self.assertEqual(nav.selector.count(), 0)

    def test_help_scrolls_to_first_result_line_with_previous_output_and_code_echo(self):
        self.editor.show()
        self.editor.out.resize(850, 300)
        self.app.processEvents()
        self.editor.recordExecutionTime_act.setChecked(True)
        self.editor.echo_code_act.setChecked(True)
        self.editor.namespace['help_target'] = list
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('help_target')
        edit.selectAll()
        output = self.editor.out
        output.showMessage('\n'.join('previous {}'.format(index) for index in range(150)))
        first_result = output.document().lastBlock().blockNumber() + 1
        self.editor.help_act.trigger()
        self.app.processEvents()
        self.assertEqual(output.textCursor().blockNumber(), first_result)
        self.assertTrue(output.textCursor().block().text().startswith('Help on class list'))
        self.assertFalse(output.textCursor().hasSelection())
        self.assertEqual(output.textCursor().selectedText(), '')
        self.assertTrue(output.viewport().rect().contains(output.cursorRect().topLeft()))
        self.assertGreater(output.document().blockCount(), first_result + 40)
        self.assertLess(output.verticalScrollBar().value(), output.verticalScrollBar().maximum())
        self.assertEqual(output.executions, [])
        self.assertEqual(output.execution_navigation.selector.count(), 0)
        self.editor.print_act.trigger()
        self.assertEqual(output.textCursor().blockNumber(), output.document().lastBlock().blockNumber())

    def test_help_does_not_restore_a_position_discarded_by_output_clear(self):
        output = self.editor.out

        def clearing_help(value):
            print('obsolete help header')
            output.clear()
            for index in range(80):
                print('after clear {}'.format(index))

        self.editor.namespace.update(help=clearing_help, help_target=list)
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('help_target')
        edit.selectAll()
        try:
            self.editor.help_act.trigger()
            self.assertNotIn('obsolete help header', output.toPlainText())
            self.assertIn('after clear 79', output.toPlainText())
            self.assertEqual(output.textCursor().blockNumber(), output.document().lastBlock().blockNumber())
            self.assertEqual(output.executions, [])
        finally:
            self.editor.namespace.pop('help', None)

    def test_run_query_actions_keep_results_without_clocks_history_or_clearing(self):
        self.editor.recordExecutionTime_act.setChecked(True)
        self.editor.echo_code_act.setChecked(False)
        self.execute('pass')
        output = self.editor.out
        records = list(output.executions)
        prefix = output.toPlainText()
        self.editor.clear_exec_act.setChecked(True)
        self.editor.namespace['query_target'] = [101, 202]
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('query_target')
        edit.selectAll()
        for action, marker in ((self.editor.dir_act, 'append'), (self.editor.help_act, 'Help on list'),
                               (self.editor.print_act, '[101, 202]'), (self.editor.type_act, "<class 'list'>")):
            with self.subTest(action=action.text()):
                before = output.toPlainText()
                with patch('multi_script_editor.presenters.main_presenter.time.perf_counter') as clock, \
                        patch('multi_script_editor.presenters.main_presenter.datetime') as wall_clock:
                    wall_clock.now.return_value = datetime(2026, 11, 22, 12, 0, 0)
                    clock.return_value = 1.
                    action.trigger()
                clock.assert_not_called()
                wall_clock.now.assert_not_called()
                self.assertEqual(output.executions, records)
                self.assertEqual(output.execution_navigation.selector.count(), 1)
                self.assertTrue(output.toPlainText().startswith(prefix))
                self.assertIn(marker, output.toPlainText()[len(before):])
                self.assertEqual(self.editor._presenter._execution_stack, [])

    def test_query_error_has_no_history_and_normal_print_is_still_recorded(self):
        self.editor.recordExecutionTime_act.setChecked(True)
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('missing_query_value')
        edit.selectAll()
        self.editor.type_act.trigger()
        self.assertIn('NameError', self.editor.out.toPlainText())
        self.assertEqual(self.editor.out.executions, [])
        self.assertEqual(self.editor.output_navigation.selector.count(), 0)
        self.execute('print(42)')
        self.assertEqual(len(self.editor.out.executions), 1)
        self.assertTrue(self.editor.out.executions[0]['success'])

    def test_query_inside_a_script_preserves_its_only_execution_record(self):
        edit = self.editor.tab.currentWidget().edit
        edit.setPlainText('query_target')
        edit.selectAll()
        self.editor.namespace.update(query_target=[101, 202], run_query=self.editor.print_act.trigger)
        self.execute('run_query()\nouter_completed = True')
        self.assertTrue(self.editor.namespace['outer_completed'])
        self.assertIn('[101, 202]', self.editor.out.toPlainText())
        self.assertEqual(len(self.editor.out.executions), 1)
        self.assertEqual(self.editor.output_navigation.selector.count(), 1)
        self.assertEqual(self.editor._presenter._execution_stack, [])

    def test_echo_code_toggle_keeps_results_and_execution_history(self):
        self.assertTrue(self.editor.echo_code_act.isChecked())
        self.editor.echo_code_act.setChecked(False)
        self.execute("print('result')")
        self.assertEqual(self.editor.out.toPlainText(), 'result\n')
        self.assertTrue(self.editor.out.executions[0]['success'])
        self.editor.echo_code_act.setChecked(True)
        self.execute("print('next')")
        self.assertEqual(self.editor.out.toPlainText(), "result\nprint('next')\nnext\n")

    def test_echo_code_setting_is_saved_and_restored(self):
        self.editor.echo_code_act.setChecked(False)
        self.editor.saveSettings()
        reloaded = scriptEditorClass(settings_dir=self.folder.name)
        try:
            self.assertFalse(reloaded.echo_code_act.isChecked())
            self.assertFalse(reloaded.print_command_act.isChecked())
            self.assertFalse(reloaded.print_command_act.isEnabled())
        finally:
            reloaded.saveSession = lambda *args, **kwargs: None
            reloaded.close()
            reloaded.deleteLater()
            self.app.processEvents()

    def test_disabling_echo_code_unchecks_and_disables_echo_command(self):
        self.assertTrue(self.editor.echo_code_act.isChecked())
        self.assertTrue(self.editor.print_command_act.isEnabled())
        self.editor.print_command_act.setChecked(True)
        self.assertTrue(self.editor.print_command_act.isChecked())

        self.editor.echo_code_act.setChecked(False)
        self.assertFalse(self.editor.print_command_act.isChecked())
        self.assertFalse(self.editor.print_command_act.isEnabled())

        self.editor.echo_code_act.setChecked(True)
        self.assertTrue(self.editor.print_command_act.isEnabled())
        self.assertFalse(self.editor.print_command_act.isChecked())

        # Conflicting persisted flags must keep Echo executed command unchecked and disabled.
        self.editor._current_settings['echo_executed_code'] = False
        self.editor._current_settings['echo_execute'] = True
        self.editor.loadSettings()
        self.assertFalse(self.editor.echo_code_act.isChecked())
        self.assertFalse(self.editor.print_command_act.isChecked())
        self.assertFalse(self.editor.print_command_act.isEnabled())

    def test_silent_runs_with_hidden_timestamps_and_no_code_echo_keep_valid_navigation(self):
        self.editor.echo_code_act.setChecked(False)
        self.execute("print('first')")
        self.execute('x = 1')
        self.execute("print('third')")

        executions = self.editor.out.executions
        self.assertIsNotNone(executions[0]['start'])
        self.assertIsNotNone(executions[0]['end'])
        self.assertIsNone(executions[1]['start'])
        self.assertIsNone(executions[1]['end'])
        self.assertIsNotNone(executions[2]['start'])
        self.assertIsNotNone(executions[2]['end'])

        nav = self.editor.output_navigation
        nav.selector.setCurrentIndex(2)
        nav.selector.activated.emit(2)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'third')
        nav.selector.setCurrentIndex(1)
        nav.selector.activated.emit(1)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'third')
        nav.start_button.click()
        self.assertEqual(self.editor.out.textCursor().block().text(), 'third')
        nav.selector.setCurrentIndex(0)
        nav.selector.activated.emit(0)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'first')

        self.editor.clearHistory()
        self.execute('y = 2')
        self.execute("print('second')")
        self.assertIsNone(self.editor.out.executions[0]['start'])
        self.assertIsNone(self.editor.out.executions[0]['end'])
        self.assertEqual(self.editor.out.executions[1]['start'].block().text(), 'second')
        self.assertEqual(self.editor.out.executions[1]['end'].block().text(), 'second')

        # Active silent run must not jump to the trailing empty block for Start or End.
        self.editor.out.jump_to_execution(1, end=False)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'second')
        running = self.editor.out.begin_execution(datetime.now(), 'Tab', show_timestamps=False)
        self.editor.out.jump_to_execution(running['index'], end=True)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'second')
        self.editor.out.jump_to_execution(running['index'], end=False)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'second')
        self.editor.out.finish_execution(running, datetime.now(), .01, True)

    def test_hidden_messages_keep_exact_times_in_combo_and_navigation(self):
        start = datetime(2026, 11, 21, 14, 32, 10)
        end = datetime(2026, 11, 21, 14, 32, 11)
        with patch('multi_script_editor.presenters.main_presenter.time.perf_counter', side_effect=[10., 11.25]), \
                patch('multi_script_editor.presenters.main_presenter.datetime') as clock:
            clock.now.side_effect = [start, end]
            self.execute("print('result')")
        self.assertEqual(self.editor.out.toPlainText(), "print('result')\nresult\n")
        record = self.editor.out.executions[0]
        self.assertEqual((record['time'], record['end_time'], record['elapsed']), (start, end, 1.25))
        label = self.editor.tab.tabText(self.editor.tab.currentIndex())
        nav = self.editor.output_navigation
        self.assertEqual(nav.selector.itemText(0),
                         '#1 · {} · Elapsed 1.250 s · Start 14:32:10 · End 14:32:11'.format(label))
        nav.start_button.click()
        self.assertEqual(self.editor.out.textCursor().block().text(), "print('result')")
        nav.selector.activated.emit(nav.selector.currentIndex())
        self.assertEqual(self.editor.out.textCursor().block().text(), 'result')

    def test_visibility_toggle_only_changes_messages_for_subsequent_runs(self):
        self.execute('pass')
        first_summary = self.editor.output_navigation.selector.itemText(0)
        self.editor.recordExecutionTime_act.setChecked(True)
        self.execute('pass')
        self.assertNotIn('#1 ·', self.editor.out.toPlainText())
        label = self.editor.tab.tabText(self.editor.tab.currentIndex())
        self.assertIn('#2 · {} · Start '.format(label), self.editor.out.toPlainText())
        self.assertIn(self.editor.output_navigation.selector.itemText(1), self.editor.out.toPlainText())
        self.assertEqual(self.editor.output_navigation.selector.itemText(0), first_summary)
        self.assertIn('Elapsed ', first_summary)

    def test_hidden_nested_runs_keep_separate_measurements(self):
        self.editor.namespace['nested_run'] = lambda: self.execute('pass')
        with patch('multi_script_editor.presenters.main_presenter.time.perf_counter', side_effect=[10., 11., 12., 13.]), \
                patch('multi_script_editor.presenters.main_presenter.datetime') as clock:
            clock.now.side_effect = [datetime(2026, 11, 21, 14, 32, second) for second in (10, 11, 12, 13)]
            self.execute('nested_run()')
        self.assertEqual(self.editor.out.toPlainText(), 'nested_run()\npass\n')
        self.assertEqual([record['elapsed'] for record in self.editor.out.executions], [3., 1.])
        nav = self.editor.output_navigation
        self.assertIn('Elapsed 3.000 s · Start 14:32:10 · End 14:32:13', nav.selector.itemText(0))
        self.assertIn('Elapsed 1.000 s · Start 14:32:11 · End 14:32:12', nav.selector.itemText(1))

    def test_hidden_navigation_still_collects_times(self):
        self.editor.showExecutionNavigation_act.setChecked(False)
        self.execute('pass')
        record = self.editor.out.executions[0]
        self.assertIsNotNone(record['time'])
        self.assertIsNotNone(record['end_time'])
        self.assertIsNotNone(record['elapsed'])
        self.assertEqual(self.editor.out.toPlainText(), 'pass\n')
        self.editor.showExecutionNavigation_act.setChecked(True)
        self.assertIn('Elapsed ', self.editor.output_navigation.selector.itemText(0))

    def test_hidden_failed_run_keeps_times_and_status_in_combo(self):
        self.execute("raise ValueError('failure')")
        summary = self.editor.output_navigation.selector.itemText(0)
        self.assertIn('Elapsed ', summary)
        self.assertIn('Start ', summary)
        self.assertIn('End ', summary)
        self.assertTrue(summary.endswith(' · Failed'))
        self.assertNotIn('#1 ·', self.editor.out.toPlainText())
        self.assertIn('ValueError: failure', self.editor.out.toPlainText())

    def test_hidden_stopped_run_keeps_times_and_status_in_combo(self):
        self.editor.namespace['start_stop_timer'] = lambda: QTimer.singleShot(10, self.editor.out.stop_button.click)
        self.execute('try:\n    start_stop_timer()\n    for value in range(3000000):\n'
                     '        last = value\nfinally:\n    cleaned = True\ncompleted = True')
        summary = self.editor.output_navigation.selector.itemText(0)
        self.assertIn('Elapsed ', summary)
        self.assertIn('Start ', summary)
        self.assertIn('End ', summary)
        self.assertTrue(summary.endswith(' · Stopped'))
        self.assertNotIn('#1 ·', self.editor.out.toPlainText())
        self.assertTrue(self.editor.namespace['cleaned'])
        self.assertNotIn('completed', self.editor.namespace)


if __name__ == '__main__':
    unittest.main()
