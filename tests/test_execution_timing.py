"""Execution timestamps bracket output without reserving any horizontal space."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtGui import QFont
from multi_script_editor.vendor.Qt.QtCore import QPoint, QRect
from multi_script_editor.vendor.Qt.QtWidgets import QPlainTextEdit
from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.widgets.pythonSyntax import design
from multi_script_editor.widgets.outputWidget import execution_summary


class ExecutionTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)
        self.editor.clearHistory()

    def tearDown(self):
        for index in range(self.editor.tab.count()):
            self.editor.tab.widget(index).edit.document().setModified(False)
        self.editor.close()
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def labels(self):
        return [line for line in self.editor.out.toPlainText().splitlines()
                if line.startswith('#') and (' · Start ' in line or ' · End ' in line)]

    def execute(self, command):
        self.editor.execute_command_requested.emit(command, False)

    def test_silent_execution_has_start_before_code_and_end_after_code(self):
        label = self.editor.tab.tabText(self.editor.tab.currentIndex())
        with patch('multi_script_editor.presenters.main_presenter.time.perf_counter', side_effect=[10.0, 11.25]), \
                patch('multi_script_editor.presenters.main_presenter.datetime') as clock:
            clock.now.side_effect = [datetime(2026, 11, 20, 14, 32, 10, 125000),
                                     datetime(2026, 11, 20, 14, 32, 11, 375000)]
            self.execute('value = 42')
        self.assertEqual(self.editor.out.toPlainText().splitlines(), [
            '#1 · {} · Start 14:32:10'.format(label),
            'value = 42',
            '#1 · {} · Elapsed 1.250 s · Start 14:32:10 · End 14:32:11'.format(label),
            '',
        ])
        self.assertEqual(self.editor.output_navigation.selector.itemText(0),
                         '#1 · {} · Elapsed 1.250 s · Start 14:32:10 · End 14:32:11'.format(label))

    def test_error_is_finalized_and_stdout_restored(self):
        stdout = sys.stdout
        self.execute("raise ValueError('timing failure')")
        self.assertIs(sys.stdout, stdout)
        self.assertIn('timing failure', self.editor.out.toPlainText())
        self.assertTrue(self.labels()[-1].endswith(' · Failed'))
        text = self.editor.out.toPlainText()
        self.assertLess(text.index('ValueError: timing failure'), text.rindex(' · End '))

    def test_one_action_controls_timestamps_and_duration(self):
        self.editor.recordExecutionTime_act.setChecked(False)
        self.execute('pass')
        self.assertEqual(self.labels(), [])
        self.editor.clearHistory()
        self.editor.recordExecutionTime_act.setChecked(True)
        self.execute('pass')
        self.assertEqual(len(self.labels()), 2)
        self.assertIn(' · End ', self.labels()[-1])
        self.assertIn('Elapsed', self.labels()[-1])
        self.assertFalse(hasattr(self.editor, 'measureExecutionDuration_act'))

    def test_messages_keep_originating_tab_label_when_code_switches_tabs(self):
        self.editor.tab.addNewTab('Origin label', '')
        self.editor.namespace['switch_execution_tab'] = lambda: self.editor.tab.addNewTab('Other label', '')
        self.execute('switch_execution_tab()')
        self.assertTrue(self.labels()[0].startswith('#1 · Origin label · Start '))
        self.assertTrue(self.labels()[-1].startswith('#1 · Origin label · '))
        self.assertEqual(self.editor.tab.tabText(self.editor.tab.currentIndex()), 'Other label')
        self.assertTrue(self.editor.output_navigation.selector.itemText(0).startswith('#1 · Origin label · '))
        self.execute('pass')
        self.assertTrue(self.labels()[-2].startswith('#2 · Other label · Start '))
        self.assertTrue(self.labels()[-1].startswith('#2 · Other label · '))
        self.assertTrue(self.editor.output_navigation.selector.itemText(1).startswith('#2 · Other label · '))

    def test_duration_format_carries_minutes_and_preserves_hours_beyond_a_day(self):
        for elapsed, expected in (
            (0, '0.0 ms'),
            (0.0004, '0.4 ms'),
            (0.012, '12.0 ms'),
            (0.0342, '34.2 ms'),
            (0.9999, '999.9 ms'),
            (0.99996, '1.000 s'),
            (1.25, '1.250 s'),
            (59.999, '59.999 s'),
            (59.9996, '00:01:00.000'),
            (3661.125, '01:01:01.125'),
            (90061.001, '25:01:01.001'),
        ):
            with self.subTest(elapsed=elapsed):
                text = execution_summary(dict(time=None, end_time=None, elapsed=elapsed,
                                              success=True, tab_label='Source'))
                self.assertEqual(text, 'Source · Elapsed {}'.format(expected))

    def test_old_duration_preference_does_not_disable_unified_option(self):
        self.editor._current_settings['measure_execution_duration'] = False
        self.editor.loadSettings()
        self.execute('pass')
        self.assertIn('Elapsed', self.labels()[-1])
        self.editor.saveSettings()
        self.assertNotIn('measure_execution_duration', self.editor._presenter.settings_model.read_settings())

    def test_hidden_timestamps_still_measure_without_adding_markers(self):
        self.editor.recordExecutionTime_act.setChecked(False)
        with patch('multi_script_editor.presenters.main_presenter.time.perf_counter', side_effect=[10., 11.]) as clock, \
                patch('multi_script_editor.presenters.main_presenter.datetime') as wall_clock:
            wall_clock.now.return_value = datetime(2026, 11, 21, 14, 32, 10)
            self.execute('pass')
        self.assertEqual(clock.call_count, 2)
        self.assertEqual(wall_clock.now.call_count, 2)
        self.assertEqual(self.labels(), [])
        self.assertEqual(self.editor.out.toPlainText(), 'pass\n')

    def test_output_is_not_indented_and_obsolete_actions_are_removed(self):
        self.execute("print('hello')")
        self.assertEqual(self.editor.out.viewportMargins().left(), 0)
        self.assertFalse(hasattr(self.editor.out, 'execution_margin'))
        self.assertFalse(hasattr(self.editor, 'showExecutionTimes_act'))
        self.assertFalse(hasattr(self.editor, 'executionSummary_act'))
        self.assertEqual(self.editor.out.toPlainText().splitlines()[2], 'hello')
        self.editor.clearHistory()
        self.assertEqual(self.labels(), [])

    def test_options_persist_including_false_values(self):
        action = self.editor.recordExecutionTime_act
        self.assertTrue(action.isChecked())
        self.assertTrue(action.statusTip())
        action.setChecked(False)
        stored = self.editor._presenter.settings_model.read_settings()
        self.assertFalse(stored['record_execution_time'])
        self.assertNotIn('measure_execution_duration', stored)
        action.blockSignals(True)
        action.setChecked(True)
        action.blockSignals(False)
        self.editor.loadSettings()
        self.assertFalse(self.editor.recordExecutionTime_act.isChecked())

    def test_clear_during_execution_does_not_restore_deleted_records(self):
        self.editor.namespace['clear_output_for_test'] = self.editor.clearHistory
        self.execute('clear_output_for_test()')
        self.assertEqual(self.editor.out.toPlainText(), '')
        self.assertEqual(self.labels(), [])

    def test_all_user_execution_entry_points_are_tracked(self):
        self.editor.tab.addNewTab('timing.py', 'value = 42')
        for execute in (self.editor.executeAll, self.editor.executeLine,
                        self.editor.executeSelected,
                        lambda: self.editor._execute_snippet_text('value = 42')):
            with self.subTest(execute=execute):
                self.editor.clearHistory()
                self.editor.tab.current().selectAll()
                execute()
                self.assertEqual(len(self.labels()), 2)
                self.assertEqual(self.editor.namespace['value'], 42)

    def test_nested_execution_keeps_both_start_and_end_marks(self):
        self.editor.namespace['nested_run'] = lambda: self.execute('pass')
        self.execute('nested_run()')
        self.assertEqual([' · End ' in line for line in self.labels()],
                         [False, False, True, True])
        self.assertEqual([line.split()[0] for line in self.labels()], ['#1', '#2', '#2', '#1'])

    def test_system_exit_finishes_record_before_closing(self):
        snapshots = []
        with patch.object(self.editor, 'close', side_effect=lambda: snapshots.append(self.labels())):
            self.execute('raise SystemExit()')
        self.assertEqual(len(snapshots), 1)
        self.assertIn(' · End ', snapshots[0][-1])

    def test_font_and_wrapping_changes_do_not_reserve_a_margin(self):
        self.editor.show()
        self.execute("print('long output ' * 150)")
        self.editor.out.wordWrap(True)
        self.app.processEvents()
        font = QFont(self.editor.out.font())
        font.setPointSize(font.pointSize() + 4)
        self.editor.out.setFont(font)
        self.app.processEvents()
        self.assertEqual(self.editor.out.viewportMargins().left(), 0)

    def test_navigation_selects_start_and_end_after_more_output_is_appended(self):
        nav = self.editor.output_navigation
        self.assertFalse(nav.start_button.isEnabled())
        self.execute("print('first result')")
        self.execute("print('second result')")
        self.assertEqual(nav.selector.count(), 2)
        self.assertEqual(nav.selector.currentIndex(), 1)
        self.assertTrue(nav.selector.itemText(0).startswith('#1 · '))
        self.assertIn('Elapsed ', nav.selector.itemText(0))
        nav.selector.setCurrentIndex(0)
        self.assertEqual(nav.selector.currentIndex(), 0)
        self.assertIn(' · End ', self.editor.out.textCursor().block().text())
        self.assertFalse(self.editor.out.textCursor().hasSelection())
        selections = self.editor.out.extraSelections()
        self.assertFalse(selections[0].cursor.hasSelection())
        first_end = self.editor.out.textCursor().blockNumber()
        nav.start_button.click()
        self.assertIn(' · Start ', self.editor.out.textCursor().block().text())
        nav.selector.activated.emit(0)
        self.assertEqual(self.editor.out.textCursor().blockNumber(), first_end)
        nav.selector.setCurrentIndex(1)
        self.assertGreater(self.editor.out.textCursor().blockNumber(), first_end)
        nav.start_button.click()
        self.assertEqual(self.editor.out.textCursor().blockNumber(),
                         self.editor.out.executions[1]['start'].blockNumber())

    def test_navigation_keeps_times_without_visible_timing_lines(self):
        self.editor.recordExecutionTime_act.setChecked(False)
        with patch('multi_script_editor.presenters.main_presenter.time.perf_counter', side_effect=[10., 11., 12., 13.]) as clock, \
                patch('multi_script_editor.presenters.main_presenter.datetime') as wall_clock:
            wall_clock.now.return_value = datetime(2026, 11, 21, 14, 32, 10)
            self.execute("print('first result')")
            self.execute("print('second result')")
        self.assertEqual(clock.call_count, 4)
        self.assertEqual(wall_clock.now.call_count, 4)
        self.assertEqual(self.labels(), [])
        nav = self.editor.output_navigation
        self.assertTrue(nav.selector.itemText(0).startswith('#1 · {} · Elapsed '.format(
            self.editor.tab.tabText(self.editor.tab.currentIndex()))))
        nav.selector.setCurrentIndex(0)
        self.assertEqual(self.editor.out.textCursor().block().text(), 'first result')
        nav.start_button.click()
        self.assertEqual(self.editor.out.textCursor().block().text(), "print('first result')")

    def test_navigation_does_not_parse_user_printed_timing_markers(self):
        self.execute("print('── Start fake ──')\nprint('── End fake ──')")
        self.assertEqual(self.editor.output_navigation.selector.count(), 1)
        self.editor.output_navigation.selector.activated.emit(0)
        self.assertNotIn('fake', self.editor.out.textCursor().block().text())

    def test_navigation_clear_discards_marks_and_ends_highlight(self):
        self.execute('pass')
        nav = self.editor.output_navigation
        nav.start_button.click()
        self.assertTrue(self.editor.out._navigation_highlight_timer.isActive())
        self.assertEqual(len(self.editor.out.extraSelections()), 1)
        self.editor.clearHistory()
        self.assertEqual(self.editor.out.executions, [])
        self.assertEqual(nav.selector.count(), 0)
        self.assertFalse(nav.start_button.isEnabled())
        self.assertFalse(self.editor.out._navigation_highlight_timer.isActive())
        self.assertEqual(self.editor.out.extraSelections(), [])
        self.execute('pass')
        self.assertTrue(nav.selector.currentText().startswith('#1 · '))

    def test_navigation_disables_end_while_running_and_labels_errors(self):
        nav = self.editor.output_navigation
        snapshots = []
        self.editor.namespace['inspect_navigation'] = lambda: snapshots.append(
            (nav.selector.currentText(), nav.start_button.isEnabled()))
        self.execute('inspect_navigation()')
        self.assertIn('Running', snapshots[0][0])
        self.assertTrue(snapshots[0][1])
        self.assertTrue(nav.start_button.isEnabled())
        self.execute("raise ValueError('failed execution')")
        self.assertIn('Failed', nav.selector.currentText())

    def test_navigation_visibility_is_saved_and_does_not_stop_recording(self):
        action = self.editor.showExecutionNavigation_act
        action.setChecked(False)
        self.assertTrue(self.editor.output_navigation.isHidden())
        self.execute('pass')
        self.assertEqual(self.editor.output_navigation.selector.count(), 1)
        self.assertFalse(self.editor._presenter.settings_model.read_settings()['show_execution_navigation'])
        action.blockSignals(True)
        action.setChecked(True)
        action.blockSignals(False)
        self.editor.loadSettings()
        self.assertFalse(action.isChecked())
        action.setChecked(True)
        self.assertFalse(self.editor.output_navigation.isHidden())

    def test_navigation_is_inside_output_without_covering_text_or_scrollbars(self):
        self.editor.show()
        output = self.editor.out
        nav = self.editor.output_navigation
        self.assertIs(nav.parentWidget(), output)
        self.assertEqual(self.editor.out_ly.indexOf(nav), -1)
        output.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.execute("print('x' * 4000)")
        self.app.processEvents()
        for width, height in ((950, 300), (650, 220)):
            output.resize(width, height)
            self.app.processEvents()
            self.assertTrue(output.contentsRect().contains(nav.geometry()))
            self.assertLess(nav.geometry().bottom(), output.viewport().geometry().top())
            self.assertEqual(nav.height(), output.viewportMargins().top())
            self.assertEqual(output.viewportMargins().bottom(), 0)
            bar = output.horizontalScrollBar()
            self.assertTrue(bar.isVisible())
            bar_rect = QRect(bar.mapTo(output, QPoint()), bar.size())
            self.assertFalse(nav.geometry().intersects(bar_rect))
        self.editor.showExecutionNavigation_act.setChecked(False)
        self.app.processEvents()
        self.assertEqual(output.viewportMargins().top(), 0)
        self.editor.showExecutionNavigation_act.setChecked(True)
        self.app.processEvents()
        self.assertEqual(output.viewportMargins().top(), nav.height())

    def test_navigation_uses_theme_font_even_when_menus_use_system_font(self):
        for family, size in (('Consolas', 16), ('Courier New', 19)):
            colors = design.defaultColors.copy()
            colors.update(font=dict(family=family, pointSize=size),
                          use_theme_font_on_menus=False, menu_text_size=8,
                          output_text_size=size - 3)
            with patch.object(design, 'getColors', return_value=colors):
                self.editor.applyTheme('Navigation font test')
            self.app.processEvents()
            nav = self.editor.output_navigation
            for widget in (nav, nav.start_button,
                           nav.selector, nav.selector.view()):
                self.assertEqual(widget.font().family(), family)
                self.assertEqual(widget.font().pointSize(), self.editor.out.font().pointSize())
            self.assertEqual(self.editor.out.viewportMargins().top(), nav.sizeHint().height())

    def test_navigation_font_follows_output_zoom_and_font_changes(self):
        output = self.editor.out
        font = QFont('Courier New', 18)
        font.setItalic(True)
        output.setFont(font)
        output.setTextEditFontSize(21)
        self.app.processEvents()
        nav = self.editor.output_navigation
        for widget in (nav, nav.start_button, nav.selector, nav.selector.view()):
            self.assertEqual(widget.font().family(), output.font().family())
            self.assertEqual(widget.font().pointSizeF(), output.font().pointSizeF())
            self.assertEqual(widget.font().pixelSize(), output.font().pixelSize())
            self.assertEqual(widget.font().italic(), output.font().italic())

    def test_navigation_and_timing_actions_are_grouped_in_the_right_menus(self):
        view = self.editor.view_menu.actions()
        nav_index = view.index(self.editor.showExecutionNavigation_act)
        self.assertIs(view[nav_index + 1], self.editor.showOutput_act)
        time_index = view.index(self.editor.recordExecutionTime_act)
        self.assertIs(view[time_index - 2], self.editor.outputBottom_act)
        self.assertIs(view[time_index - 1], self.editor.perTabOutput_act)
        self.assertTrue(view[time_index + 1].isSeparator())
        options = self.editor.options_menu.actions()
        self.assertNotIn(self.editor.recordExecutionTime_act, options)
        self.assertFalse(hasattr(self.editor, 'measureExecutionDuration_act'))
        self.assertTrue(self.editor.showExecutionNavigation_act.statusTip())

    def test_navigation_highlight_expires_without_losing_word_highlighting(self):
        self.execute('pass')
        self.editor.output_navigation.start_button.click()
        self.editor.out._apply_selection_highlight()
        self.assertEqual(len(self.editor.out.extraSelections()), 1)
        self.editor.out._navigation_highlight_timer.stop()
        self.editor.out._apply_selection_highlight()
        self.assertEqual(self.editor.out.extraSelections(), [])


if __name__ == '__main__':
    unittest.main()
