"""Execution controls retain their position while scroll bars appear and disappear."""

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
from multi_script_editor.vendor.Qt.QtCore import QPoint, Qt
from multi_script_editor.vendor.Qt.QtGui import QIcon
from multi_script_editor.vendor.Qt.QtWidgets import QApplication


class OutputExecutionControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)
        self.editor.resize(1000, 750)
        self.editor.show()
        self.editor.clearHistory()
        self.editor.out.wordWrap(False)
        self.app.processEvents()

    def tearDown(self):
        for index in range(self.editor.tab.count()):
            self.editor.tab.widget(index).edit.document().setModified(False)
        self.editor.close()
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def test_python_sources_ignore_active_mel_tab_but_tab_execution_uses_mel(self):
        self.editor.tab.currentWidget().file_path = os.path.join(self.folder.name, 'script.mel')
        presenter = self.editor._presenter
        with patch.object(presenter, '_execute_mel_command', return_value=True) as mel:
            self.editor.startup_script_requested.emit('startup_language = "python"', False)
            self.editor.query_command_requested.emit('query_language = "python"')
            presenter.handle_execute_command(
                'dialog_language = "python"', record_execution=False,
                echo_code=False, track_query_range=False,
            )
            for name in ('startup_language', 'query_language', 'dialog_language'):
                self.assertEqual(self.editor.get_namespace().pop(name), 'python')
            mel.assert_not_called()

            self.editor.execute_command_requested.emit('polyCube;', False)
            mel.assert_called_once()
            self.assertEqual(mel.call_args.args[0], 'polyCube;')

    def test_combo_goes_to_end_and_reselection_returns_from_start_to_end(self):
        self.editor.execute_command_requested.emit("print('first')", False)
        self.editor.execute_command_requested.emit("print('second')", False)
        output = self.editor.out
        nav = self.editor.output_navigation
        self.assertFalse(hasattr(nav, 'previous_button'))
        self.assertFalse(hasattr(nav, 'next_button'))
        self.assertEqual(nav.start_button.text(), '')
        self.assertTrue(nav.start_button.isCheckable())
        self.assertFalse(hasattr(nav, 'end_button'))
        self.assertFalse(nav.start_button.icon().isNull())
        icon_key = nav.start_button.icon().cacheKey()
        nav.selector.setCurrentIndex(0)
        self.assertEqual(output.textCursor().blockNumber(), output.executions[0]['end'].blockNumber())
        nav.start_button.click()
        self.assertEqual(output.textCursor().blockNumber(), output.executions[0]['start'].blockNumber())
        self.assertTrue(nav.start_button.isChecked())
        self.assertIn('end', nav.start_button.statusTip())
        nav.start_button.click()
        self.assertEqual(output.textCursor().blockNumber(), output.executions[0]['end'].blockNumber())
        self.assertFalse(nav.start_button.isChecked())
        self.assertIn('start', nav.start_button.statusTip())
        self.assertEqual(nav.start_button.icon().cacheKey(), icon_key)
        nav.start_button.click()
        nav.selector.activated.emit(0)
        self.assertEqual(output.textCursor().blockNumber(), output.executions[0]['end'].blockNumber())
        self.assertFalse(nav.start_button.isChecked())
        self.app.processEvents()
        self.assertLess(nav.start_button.geometry().right(), nav.selector.x())
        nav.start_button.click()
        nav.start_button.click()
        self.assertEqual(output.textCursor().blockNumber(), output.executions[0]['end'].blockNumber())

    def test_toggle_resets_for_new_execution_selection_and_clear(self):
        nav = self.editor.output_navigation
        self.editor.execute_command_requested.emit('pass', False)
        nav.start_button.click()
        self.assertTrue(nav.start_button.isChecked())
        self.editor.execute_command_requested.emit('pass', False)
        self.assertFalse(nav.start_button.isChecked())
        nav.start_button.click()
        self.assertTrue(nav.start_button.isChecked())
        nav.selector.setCurrentIndex(0)
        self.assertFalse(nav.start_button.isChecked())
        nav.start_button.click()
        self.editor.clearHistory()
        self.assertFalse(nav.start_button.isChecked())
        self.assertFalse(nav.start_button.isEnabled())

    def test_selecting_running_execution_goes_to_latest_log(self):
        output = self.editor.out
        output.begin_execution(datetime.now(), 'Running', show_timestamps=False)
        output.showMessage('latest log')
        self.editor.output_navigation.selector.activated.emit(0)
        self.assertEqual(output.textCursor().block().text(), 'latest log')

    def test_scrollbar_space_keeps_controls_and_viewport_in_place(self):
        if self.editor.out_wordWrap_act.isChecked():
            self.editor.out_wordWrap_act.trigger()
        self.app.processEvents()
        output = self.editor.out
        start = self.editor.output_navigation.start_button
        stop = output.stop_button
        before = (start.mapToGlobal(QPoint()), stop.mapToGlobal(QPoint()), output.viewport().geometry())
        output.showMessage('long output ' * 500)
        self.app.processEvents()
        self.app.processEvents()
        self.assertTrue(output.horizontalScrollBar().isVisible())
        self.assertEqual((start.mapToGlobal(QPoint()), stop.mapToGlobal(QPoint()), output.viewport().geometry()), before)
        output.clear()
        output.showMessage('short\n' * 200)
        self.app.processEvents()
        self.app.processEvents()
        self.assertTrue(output.verticalScrollBar().isVisible())
        self.assertFalse(output.horizontalScrollBar().isVisible())
        self.assertEqual((start.mapToGlobal(QPoint()), stop.mapToGlobal(QPoint()), output.viewport().geometry()), before)

    def test_stop_icon_counter_is_in_execution_toolbar_and_keeps_its_size(self):
        output = self.editor.out
        stop = output.stop_button
        self.assertTrue(self.editor.toolBar.isAncestorOf(stop))
        self.assertFalse(stop.isEnabled())
        self.assertEqual(stop.toolButtonStyle(), Qt.ToolButtonIconOnly)
        geometry = stop.geometry()
        idle_image = stop.icon().pixmap(stop.iconSize()).toImage()

        def is_reddish(img):
            return any(img.pixelColor(x, y).alpha() > 0 and img.pixelColor(x, y).red() - img.pixelColor(x, y).green() > 20
                       for x in range(img.width()) for y in range(img.height()))

        def has_pixels(img):
            return any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))

        for mode in (QIcon.Normal, QIcon.Disabled):
            idle_mode_image = stop.icon().pixmap(stop.iconSize(), mode).toImage()
            self.assertTrue(has_pixels(idle_mode_image))
            self.assertFalse(is_reddish(idle_mode_image))
        output.set_active_execution_count(2)
        self.app.processEvents()
        self.assertTrue(stop.isEnabled())
        self.assertEqual(stop.active_count, 2)
        self.assertIn('2 active', stop.toolTip())
        self.assertEqual(stop.geometry(), geometry)
        image = stop.icon().pixmap(stop.iconSize()).toImage()
        if self.app.platformName() != 'offscreen':
            self.assertNotEqual(image, idle_image)
        self.assertTrue(any(image.pixelColor(x, y).red() > 180 and image.pixelColor(x, y).green() < 120
                            for x in range(image.width()) for y in range(image.height())))
        self.editor.showExecutionNavigation_act.setChecked(False)
        self.editor.showOutput_act.setChecked(False)
        self.app.processEvents()
        self.assertTrue(stop.isVisible())
        output.set_active_execution_count(0)
        self.assertFalse(stop.isEnabled())
        self.assertFalse(is_reddish(stop.icon().pixmap(stop.iconSize()).toImage()))
