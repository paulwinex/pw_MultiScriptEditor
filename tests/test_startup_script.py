"""Startup script execution and compact inline editor dialog tests."""

import builtins
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.session_model import SessionModel
from multi_script_editor.core.settings_model import FileStateModel, SettingsModel, ThemesModel
from multi_script_editor.scriptEditor import create_editor_instance, scriptEditorClass
from multi_script_editor.widgets.clipboardWidget import ClipboardManager
from multi_script_editor.vendor.Qt.QtCore import Qt, QTimer, qInstallMessageHandler
from multi_script_editor.vendor.Qt.QtGui import QKeySequence
from multi_script_editor.vendor.Qt.QtTest import QTest
from multi_script_editor.vendor.Qt.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
)


class StartupScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _cleanup_editor(self, editor):
        if editor is None:
            return
        for index in range(editor.tab.count()):
            editor.tab.widget(index).edit.document().setModified(False)
        editor.close()
        editor.saveSession = lambda *args, **kwargs: None
        editor.deleteLater()
        self.app.processEvents()

    def test_inline_startup_script_runs_without_echo_or_execution_record(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            code = "startup_marker = 'ok'\nprint('startup output')"
            data.update(
                echo_executed_code=True,
                record_execution_time=True,
                startup_script_enabled=True,
                startup_script_mode='inline',
                startup_script_code=code,
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                self.assertEqual(editor.namespace.get('startup_marker'), 'ok')
                output_text = editor.out.toPlainText()
                self.assertIn('startup output', output_text)
                self.assertNotIn("startup_marker = 'ok'", output_text)
                self.assertNotIn("print('startup output')", output_text)
                self.assertEqual(editor.out.executions, [])
                self.assertEqual(editor.output_navigation.selector.count(), 0)
                self.assertFalse(editor.output_navigation.start_button.isEnabled())

                editor.execute_command_requested.emit("print('manual run')", False)
                self.app.processEvents()
                self.assertEqual(len(editor.out.executions), 1)
                self.assertEqual(editor.output_navigation.selector.count(), 1)
                self.assertIn("print('manual run')", editor.out.toPlainText())
                self.assertIn('manual run', editor.out.toPlainText())
            finally:
                if editor is not None:
                    editor.namespace.pop('startup_marker', None)
                self._cleanup_editor(editor)

    def test_file_startup_script_runs_without_echo_or_execution_record(self):
        with tempfile.TemporaryDirectory() as folder:
            script_file = Path(folder) / 'startup_hook.py'
            script_file.write_text(
                "file_startup_marker = 42\nprint('file startup ran')\n",
                encoding='utf-8',
            )
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                echo_executed_code=True,
                record_execution_time=True,
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path=str(script_file),
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                self.assertEqual(editor.namespace.get('file_startup_marker'), 42)
                output_text = editor.out.toPlainText()
                self.assertIn('file startup ran', output_text)
                self.assertNotIn('file_startup_marker = 42', output_text)
                self.assertEqual(editor.out.executions, [])
                self.assertEqual(editor.output_navigation.selector.count(), 0)
            finally:
                if editor is not None:
                    editor.namespace.pop('file_startup_marker', None)
                self._cleanup_editor(editor)

    def test_configure_startup_script_uses_compact_isolated_editor_and_saves(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                maximized=True,
                always_ontop=True,
                startup_script_enabled=True,
                startup_script_mode='inline',
                startup_script_code="startup_runs = globals().get('startup_runs', 0) + 1",
            )
            settings.write_settings(data)

            editor = None
            qt_errors = []
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                self.assertEqual(editor.namespace.get('startup_runs'), 1)
                expected_main = editor.namespace['self_main']
                expected_out = editor.namespace['self_output']
                settings_before = Path(settings.path).read_bytes()

                observed = {}

                def interact_and_accept():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact_and_accept)
                        return
                    dialog = dialogs[-1]
                    inline_editor = dialog._startup_script_editor
                    observed['isinstance'] = isinstance(inline_editor, scriptEditorClass)
                    observed['compact'] = inline_editor.compact
                    observed['isolated'] = inline_editor._isolated
                    observed['is_window'] = bool(inline_editor.windowFlags() & Qt.Window)
                    observed['is_maximized'] = inline_editor.isMaximized()
                    observed['menubar_visible'] = inline_editor.menubar.isVisible()
                    observed['tabbar_visible'] = inline_editor.tab.tabBar().isVisible()
                    observed['out_visible'] = inline_editor.out.isVisible()
                    observed['tab_count'] = inline_editor.tab.count()
                    observed['initial_text'] = inline_editor.tab.current().toPlainText()
                    observed['code_font_size'] = inline_editor.tab.current().font().pointSize()
                    observed['ui_font_size'] = dialog.font().pointSize()
                    observed['enabled_in_inline'] = inline_editor.isEnabled()

                    combo = dialog.findChild(QComboBox)
                    combo.setCurrentIndex(0)
                    self.app.processEvents()
                    observed['inline_visible_in_file'] = dialog._startup_script_inline_section.isVisible()
                    observed['file_visible_in_file'] = dialog._startup_script_file_section.isVisible()
                    observed['file_label'] = dialog._startup_script_file_label.text()
                    combo.setCurrentIndex(1)
                    self.app.processEvents()
                    observed['inline_visible_in_inline'] = dialog._startup_script_inline_section.isVisible()
                    observed['file_visible_in_inline'] = dialog._startup_script_file_section.isVisible()
                    observed['label_back_in_inline'] = dialog._startup_script_editor_label.text()
                    observed['text_back_in_inline'] = inline_editor.tab.current().toPlainText()

                    inline_editor.tab.current().setPlainText("updated_var = 'saved'")
                    observed['settings_unchanged_while_open'] = (
                        Path(settings.path).read_bytes() == settings_before
                    )
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()

                with patch('sys.excepthook', side_effect=lambda *args: qt_errors.append(args)):
                    QTimer.singleShot(0, interact_and_accept)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertEqual(qt_errors, [])
                self.assertTrue(observed['isinstance'])
                self.assertTrue(observed['compact'])
                self.assertTrue(observed['isolated'])
                self.assertFalse(observed['is_window'])
                self.assertFalse(observed['is_maximized'])
                self.assertFalse(observed['menubar_visible'])
                self.assertFalse(observed['tabbar_visible'])
                self.assertFalse(observed['out_visible'])
                self.assertEqual(observed['tab_count'], 1)
                self.assertEqual(
                    observed['initial_text'],
                    "startup_runs = globals().get('startup_runs', 0) + 1",
                )
                self.assertEqual(
                    observed['code_font_size'],
                    editor.tab.current().font().pointSize(),
                )
                self.assertEqual(
                    observed['ui_font_size'],
                    editor.menubar.font().pointSize(),
                )
                self.assertTrue(observed['enabled_in_inline'])
                self.assertFalse(observed['inline_visible_in_file'])
                self.assertTrue(observed['file_visible_in_file'])
                self.assertEqual(observed['file_label'], 'File script:')
                self.assertTrue(observed['inline_visible_in_inline'])
                self.assertFalse(observed['file_visible_in_inline'])
                self.assertEqual(observed['label_back_in_inline'], 'Inline script:')
                self.assertEqual(
                    observed['text_back_in_inline'],
                    "startup_runs = globals().get('startup_runs', 0) + 1",
                )
                self.assertTrue(observed['settings_unchanged_while_open'])

                # Opening the dialog must not re-run startup code or clobber host namespace
                self.assertEqual(editor.namespace.get('startup_runs'), 1)
                self.assertIs(editor.namespace['self_main'], expected_main)
                self.assertIs(editor.namespace['self_output'], expected_out)
                self.assertEqual(
                    editor._current_settings['startup_script_code'],
                    "updated_var = 'saved'",
                )
                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_code'], "updated_var = 'saved'")
            finally:
                if editor is not None:
                    editor.namespace.pop('startup_runs', None)
                self._cleanup_editor(editor)

    def test_configure_startup_script_cancel_discards_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='inline',
                startup_script_code="original = True",
            )
            settings.write_settings(data)

            editor = None
            qt_errors = []
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                expected_main = editor.namespace['self_main']
                expected_out = editor.namespace['self_output']

                def edit_and_cancel():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, edit_and_cancel)
                        return
                    dialog = dialogs[-1]
                    dialog._startup_script_editor.tab.current().setPlainText("discarded = True")
                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                with patch('sys.excepthook', side_effect=lambda *args: qt_errors.append(args)):
                    QTimer.singleShot(0, edit_and_cancel)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertEqual(qt_errors, [])
                self.assertEqual(editor._current_settings['startup_script_code'], 'original = True')
                self.assertIs(editor.namespace['self_main'], expected_main)
                self.assertIs(editor.namespace['self_output'], expected_out)
            finally:
                if editor is not None:
                    editor.namespace.pop('original', None)
                self._cleanup_editor(editor)

    def test_inline_and_file_startup_script_runs_both_in_order_without_echo_or_record(self):
        with tempfile.TemporaryDirectory() as folder:
            script_file = Path(folder) / 'startup_hook.py'
            script_file.write_text(
                "startup_order.append('file')\nprint('from file')\n",
                encoding='utf-8',
            )
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                clear_execute=True,
                echo_executed_code=True,
                record_execution_time=True,
                startup_script_enabled=True,
                startup_script_mode='inline_and_file',
                startup_script_path=str(script_file),
                startup_script_code="startup_order = ['inline']\nprint('from inline')",
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                self.assertEqual(editor.namespace.get('startup_order'), ['inline', 'file'])
                output_text = editor.out.toPlainText()
                self.assertIn('from inline', output_text)
                self.assertIn('from file', output_text)
                self.assertNotIn("startup_order = ['inline']", output_text)
                self.assertNotIn("startup_order.append('file')", output_text)
                self.assertEqual(editor.out.executions, [])
                self.assertEqual(editor.output_navigation.selector.count(), 0)
            finally:
                if editor is not None:
                    editor.namespace.pop('startup_order', None)
                self._cleanup_editor(editor)

    def test_configure_startup_script_persists_dialog_size_and_both_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(startup_script_enabled=False, startup_script_mode='file')
            settings.write_settings(data)

            editor = None
            reloaded = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}

                def select_both_and_resize():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, select_both_and_resize)
                        return
                    dialog = dialogs[-1]
                    combo = dialog.findChild(QComboBox)
                    both_index = combo.findData('inline_and_file')
                    observed['both_index'] = both_index
                    observed['both_label'] = combo.itemText(both_index)
                    combo.setCurrentIndex(both_index)
                    self.app.processEvents()

                    file_le = dialog.findChild(QLineEdit)
                    browse_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Browse...'
                    )
                    observed['file_enabled'] = file_le.isEnabled()
                    observed['browse_enabled'] = browse_btn.isEnabled()
                    observed['inline_enabled'] = dialog._startup_script_editor.isEnabled()
                    observed['inline_section_visible'] = dialog._startup_script_inline_section.isVisible()
                    observed['file_section_visible'] = dialog._startup_script_file_section.isVisible()

                    target_height = max(610, dialog.minimumSizeHint().height() + 20)
                    observed['target_size'] = [760, target_height]
                    dialog.resize(760, target_height)
                    self.app.processEvents()
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()

                QTimer.singleShot(0, select_both_and_resize)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertGreaterEqual(observed['both_index'], 0)
                self.assertEqual(observed['both_label'], 'Inline code + File')
                self.assertTrue(observed['file_enabled'])
                self.assertTrue(observed['browse_enabled'])
                self.assertTrue(observed['inline_enabled'])
                self.assertTrue(observed['inline_section_visible'])
                self.assertTrue(observed['file_section_visible'])
                self.assertEqual(editor._current_settings['startup_script_dialog_size'], observed['target_size'])
                self.assertEqual(editor._current_settings['startup_script_mode'], 'inline_and_file')

                self._cleanup_editor(editor)
                editor = None

                # Simulate a new session reading from disk
                reloaded = scriptEditorClass(settings_dir=folder)
                reloaded.show()
                for _ in range(3):
                    self.app.processEvents()

                restored = {}

                def check_restored_and_cancel_with_resize():
                    dialogs = [d for d in reloaded.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, check_restored_and_cancel_with_resize)
                        return
                    dialog = dialogs[-1]
                    combo = dialog.findChild(QComboBox)
                    file_le = dialog.findChild(QLineEdit)
                    browse_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Browse...'
                    )
                    restored['size'] = [dialog.width(), dialog.height()]
                    restored['mode'] = combo.currentData()
                    restored['file_enabled'] = file_le.isEnabled()
                    restored['browse_enabled'] = browse_btn.isEnabled()
                    restored['inline_enabled'] = dialog._startup_script_editor.isEnabled()

                    cancel_height = max(640, dialog.minimumSizeHint().height() + 20)
                    restored['cancel_size'] = [820, cancel_height]
                    dialog.resize(820, cancel_height)
                    self.app.processEvents()
                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                QTimer.singleShot(0, check_restored_and_cancel_with_resize)
                reloaded.configureStartupScript()
                self.app.processEvents()

                self.assertEqual(restored['size'], observed['target_size'])
                self.assertEqual(restored['mode'], 'inline_and_file')
                self.assertTrue(restored['file_enabled'])
                self.assertTrue(restored['browse_enabled'])
                self.assertTrue(restored['inline_enabled'])

                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_dialog_size'], restored['cancel_size'])
                self.assertEqual(saved['startup_script_mode'], 'inline_and_file')
            finally:
                self._cleanup_editor(editor)
                self._cleanup_editor(reloaded)

    def test_configure_startup_script_file_and_both_modes_edit_and_save_file(self):
        with tempfile.TemporaryDirectory() as folder:
            first_py = Path(folder) / 'first.py'
            second_py = Path(folder) / 'second.py'
            first_py.write_text("first_val = 1\n", encoding='utf-8')
            second_py.write_text("second_val = 2\n", encoding='utf-8')

            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path=str(first_py),
                startup_script_code="keep_me = 1\n",
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}

                def edit_file_and_save():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, edit_file_and_save)
                        return
                    dialog = dialogs[-1]
                    file_editor = dialog._startup_script_file_editor
                    file_code = file_editor.tab.current()
                    file_le = dialog.findChild(QLineEdit)

                    observed['file_editor_type'] = isinstance(file_editor, scriptEditorClass)
                    observed['file_editor_compact'] = file_editor.compact
                    observed['file_editor_isolated'] = file_editor._isolated
                    observed['initial_inline_visible'] = dialog._startup_script_inline_section.isVisible()
                    observed['initial_file_visible'] = dialog._startup_script_file_section.isVisible()
                    observed['initial_label'] = dialog._startup_script_file_label.text()
                    observed['initial_readonly'] = file_code.isReadOnly()
                    observed['initial_text'] = file_code.toPlainText()

                    file_le.setText(str(second_py))
                    self.app.processEvents()
                    observed['switched_text'] = file_code.toPlainText()
                    observed['switched_readonly'] = file_code.isReadOnly()

                    file_code.setPlainText("second_val = 22\n")
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()

                QTimer.singleShot(0, edit_file_and_save)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertTrue(observed['file_editor_type'])
                self.assertTrue(observed['file_editor_compact'])
                self.assertTrue(observed['file_editor_isolated'])
                self.assertFalse(observed['initial_inline_visible'])
                self.assertTrue(observed['initial_file_visible'])
                self.assertEqual(observed['initial_label'], 'File script:')
                self.assertFalse(observed['initial_readonly'])
                self.assertEqual(observed['initial_text'], "first_val = 1\n")
                self.assertEqual(observed['switched_text'], "second_val = 2\n")
                self.assertFalse(observed['switched_readonly'])

                self.assertEqual(second_py.read_text(encoding='utf-8'), "second_val = 22\n")
                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_mode'], 'file')
                self.assertEqual(saved['startup_script_path'], str(second_py))
                self.assertEqual(saved['startup_script_code'], "keep_me = 1\n")

                # Switch to Inline code + File mode, edit both editors, and verify both save
                both_observed = {}

                def edit_both_and_save():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, edit_both_and_save)
                        return
                    dialog = dialogs[-1]
                    combo = dialog.findChild(QComboBox)
                    combo.setCurrentIndex(combo.findData('inline_and_file'))
                    self.app.processEvents()

                    inline_code = dialog._startup_script_editor.tab.current()
                    file_code = dialog._startup_script_file_editor.tab.current()
                    both_observed['inline_visible'] = dialog._startup_script_inline_section.isVisible()
                    both_observed['file_visible'] = dialog._startup_script_file_section.isVisible()
                    both_observed['inline_readonly'] = inline_code.isReadOnly()
                    both_observed['file_readonly'] = file_code.isReadOnly()

                    inline_code.setPlainText("keep_me = 99\n")
                    file_code.setPlainText("second_val = 999\n")
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()

                QTimer.singleShot(0, edit_both_and_save)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertTrue(both_observed['inline_visible'])
                self.assertTrue(both_observed['file_visible'])
                self.assertFalse(both_observed['inline_readonly'])
                self.assertFalse(both_observed['file_readonly'])
                self.assertEqual(second_py.read_text(encoding='utf-8'), "second_val = 999\n")
                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_mode'], 'inline_and_file')
                self.assertEqual(saved['startup_script_code'], "keep_me = 99\n")

                # Editing the file editor and clicking Cancel must not modify the file on disk
                def edit_file_and_cancel():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, edit_file_and_cancel)
                        return
                    dialog = dialogs[-1]
                    dialog._startup_script_file_editor.tab.current().setPlainText("discarded = True\n")
                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                QTimer.singleShot(0, edit_file_and_cancel)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertEqual(second_py.read_text(encoding='utf-8'), "second_val = 999\n")
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_creates_new_file_after_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            new_py = Path(folder) / 'sub' / 'new_startup.py'
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path='',
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}
                exec_attr = 'exec' if hasattr(QMessageBox, 'exec') else 'exec_'
                replies = [QMessageBox.Cancel, QMessageBox.Ok]

                def fake_msg_exec(msg_box):
                    observed.setdefault('prompts', []).append(
                        (msg_box.windowTitle(), msg_box.text())
                    )
                    return replies.pop(0)

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    file_le = dialog.findChild(QLineEdit)
                    file_code = dialog._startup_script_file_editor.tab.current()
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )

                    file_le.setText(str(new_py))
                    self.app.processEvents()
                    observed['readonly_for_new'] = file_code.isReadOnly()
                    file_code.setPlainText("created_flag = True\n")

                    # First Save cancels creation: dialog stays open and file is not created
                    save_btn.click()
                    self.app.processEvents()
                    observed['exists_after_cancel'] = new_py.exists()
                    observed['dialog_visible_after_cancel'] = dialog.isVisible()
                    observed['text_after_cancel'] = file_code.toPlainText()

                    # Second Save confirms creation: file is created and dialog closes
                    save_btn.click()

                with patch.object(QMessageBox, exec_attr, new=fake_msg_exec):
                    QTimer.singleShot(0, interact)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertFalse(observed['readonly_for_new'])
                self.assertFalse(observed['exists_after_cancel'])
                self.assertTrue(observed['dialog_visible_after_cancel'])
                self.assertEqual(observed['text_after_cancel'], "created_flag = True\n")
                self.assertEqual(len(observed['prompts']), 2)
                self.assertEqual(observed['prompts'][0][0], 'Create startup script')
                self.assertIn(str(new_py), observed['prompts'][0][1])

                self.assertTrue(new_py.is_file())
                self.assertEqual(new_py.read_text(encoding='utf-8'), "created_flag = True\n")
                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_mode'], 'file')
                self.assertEqual(saved['startup_script_path'], str(new_py))
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_embedded_shortcuts_isolated_no_ambiguity(self):
        with tempfile.TemporaryDirectory() as folder:
            script_file = Path(folder) / 'hook.py'
            script_file.write_text("shortcut_test_file_var = 1\n", encoding='utf-8')
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='inline_and_file',
                startup_script_path=str(script_file),
                startup_script_code="shortcut_test_alpha = 1\nshortcut_test_beta = 2",
            )
            settings.write_settings(data)

            editor = None
            qt_errors = []
            qt_warnings = []
            prev_handler = None

            def qt_msg_handler(mode, context, message):
                qt_warnings.append(str(message))
                if prev_handler is not None:
                    prev_handler(mode, context, message)

            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                # Trigger theme mismatch between parent in-memory theme and disk settings
                editor._current_settings['theme'] = 'Dark'
                observed = {}

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    inline_ed = dialog._startup_script_editor
                    file_ed = dialog._startup_script_file_editor
                    inline_code = inline_ed.tab.current()
                    file_code = file_ed.tab.current()

                    inline_code.setFocus()
                    self.app.processEvents()

                    # Comment toggle (Alt+C) on focused inline editor
                    QTest.keyClick(inline_code, Qt.Key_C, Qt.AltModifier)
                    self.app.processEvents()
                    observed['inline_after_comment'] = inline_code.toPlainText()

                    # Delete line (Ctrl+D) on first line
                    QTest.keyClick(inline_code, Qt.Key_D, Qt.ControlModifier)
                    self.app.processEvents()
                    observed['inline_after_delete_line'] = inline_code.toPlainText()

                    # Find widget (Ctrl+F) opens inside inline_ed
                    QTest.keyClick(inline_code, Qt.Key_F, Qt.ControlModifier)
                    self.app.processEvents()
                    observed['find_visible'] = bool(getattr(inline_ed, '_find_widget', None) and inline_ed._find_widget.isVisible())
                    if getattr(inline_ed, '_find_widget', None):
                        inline_ed._find_widget.hide()

                    # Zoom in (Ctrl+=) must not raise read-only OSError
                    QTest.keyClick(inline_code, Qt.Key_Equal, Qt.ControlModifier)
                    self.app.processEvents()

                    # Window/execution/tab shortcuts must be inert
                    inline_code.setPlainText("never_executed_marker = 999")
                    QTest.keyClick(inline_code, Qt.Key_F11)
                    QTest.keyClick(inline_code, Qt.Key_Q, Qt.ControlModifier)
                    QTest.keyClick(inline_code, Qt.Key_W, Qt.ControlModifier)
                    QTest.keyClick(inline_code, Qt.Key_Return, Qt.ControlModifier)
                    QTest.keyClick(inline_code, Qt.Key_Return, Qt.AltModifier)
                    QTest.keyClick(inline_code, Qt.Key_Enter, Qt.KeypadModifier)
                    self.app.processEvents()

                    observed['inline_compact'] = inline_ed.compact
                    observed['inline_visible'] = inline_ed.isVisible()
                    observed['inline_menubar'] = inline_ed.menubar.isVisible()
                    observed['inline_tab_count'] = inline_ed.tab.count()
                    observed['inline_out_text'] = inline_ed.out.toPlainText()
                    observed['never_executed_in_inline'] = 'never_executed_marker' in inline_ed.namespace

                    # Focus file editor and verify Alt+C works there independently
                    file_code.setFocus()
                    self.app.processEvents()
                    QTest.keyClick(file_code, Qt.Key_C, Qt.AltModifier)
                    self.app.processEvents()
                    observed['file_after_comment'] = file_code.toPlainText()

                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                prev_handler = qInstallMessageHandler(qt_msg_handler)
                with patch('sys.excepthook', side_effect=lambda *args: qt_errors.append(args)):
                    QTimer.singleShot(0, interact)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertEqual(qt_errors, [])
                self.assertFalse(
                    any('Ambiguous shortcut overload' in msg for msg in qt_warnings),
                    qt_warnings,
                )
                self.assertTrue(observed['inline_after_comment'].startswith('# '))
                self.assertEqual(observed['inline_after_delete_line'].strip(), 'shortcut_test_beta = 2')
                self.assertTrue(observed['find_visible'])
                self.assertTrue(observed['inline_compact'])
                self.assertTrue(observed['inline_visible'])
                self.assertFalse(observed['inline_menubar'])
                self.assertEqual(observed['inline_tab_count'], 1)
                self.assertEqual(observed['inline_out_text'], '')
                self.assertFalse(observed['never_executed_in_inline'])
                self.assertTrue(observed['file_after_comment'].startswith('# '))
                self.assertNotIn('never_executed_marker', editor.namespace)
            finally:
                if prev_handler is not None or qt_warnings is not None:
                    qInstallMessageHandler(prev_handler)
                if editor is not None:
                    for key in ('shortcut_test_alpha', 'shortcut_test_beta', 'shortcut_test_file_var'):
                        editor.namespace.pop(key, None)
                self._cleanup_editor(editor)

    def test_isolated_editor_creates_no_files_or_folders_in_clean_home(self):
        with tempfile.TemporaryDirectory() as home_dir:
            isolated_ed = None
            env_updates = {
                'HOME': home_dir,
                'USERPROFILE': home_dir,
            }
            orig_mse_dir = os.environ.pop('MSE_SETTINGS_DIR', None)
            try:
                with patch.dict(os.environ, env_updates):
                    isolated_ed = create_editor_instance(compact=True, isolated=True)
                    self.app.processEvents()
                self.assertEqual(os.listdir(home_dir), [])
            finally:
                if orig_mse_dir is not None:
                    os.environ['MSE_SETTINGS_DIR'] = orig_mse_dir
                self._cleanup_editor(isolated_ed)

    def test_configure_startup_script_editing_path_through_existing_dir_preserves_unsaved_code(self):
        with tempfile.TemporaryDirectory() as folder:
            sub_dir = Path(folder) / 'sub'
            sub_dir.mkdir()
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path='',
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    file_le = dialog.findChild(QLineEdit)
                    file_code = dialog._startup_script_file_editor.tab.current()

                    file_le.setText(str(sub_dir / 'new_one.py'))
                    self.app.processEvents()
                    file_code.setPlainText("keep_draft = 123\n")

                    # Typing passes through existing directory before reaching the new filename
                    file_le.setText(str(sub_dir))
                    self.app.processEvents()
                    observed['readonly_on_dir'] = file_code.isReadOnly()
                    file_le.setText(str(sub_dir / 'new_two.py'))
                    self.app.processEvents()
                    observed['text_after_dir'] = file_code.toPlainText()
                    observed['readonly_after_dir'] = file_code.isReadOnly()

                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                QTimer.singleShot(0, interact)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertTrue(observed['readonly_on_dir'])
                self.assertEqual(observed['text_after_dir'], "keep_draft = 123\n")
                self.assertFalse(observed['readonly_after_dir'])
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_save_existing_file_oserror_keeps_dialog_open(self):
        with tempfile.TemporaryDirectory() as folder:
            script_file = Path(folder) / 'readonly_hook.py'
            script_file.write_text("old = 1\n", encoding='utf-8')
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path=str(script_file),
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}
                exec_attr = 'exec' if hasattr(QMessageBox, 'exec') else 'exec_'
                real_replace = os.replace

                def guarded_replace(src, dst, *args, **kwargs):
                    if os.path.abspath(os.fspath(dst)) == os.path.abspath(str(script_file)):
                        raise PermissionError('Permission denied')
                    return real_replace(src, dst, *args, **kwargs)

                def fake_msg_exec(msg_box):
                    observed.setdefault('warnings', []).append(
                        (msg_box.windowTitle(), msg_box.text())
                    )
                    return QMessageBox.Ok

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    file_code = dialog._startup_script_file_editor.tab.current()
                    file_code.setPlainText("updated = 2\n")
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()
                    self.app.processEvents()
                    observed['visible_after_error'] = dialog.isVisible()
                    observed['text_after_error'] = file_code.toPlainText()

                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                with patch('multi_script_editor.core.file_utils.os.replace', side_effect=guarded_replace), patch.object(
                    QMessageBox, exec_attr, new=fake_msg_exec
                ):
                    QTimer.singleShot(0, interact)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertEqual(len(observed['warnings']), 1)
                self.assertEqual(observed['warnings'][0][0], 'Save startup script')
                self.assertTrue(observed['visible_after_error'])
                self.assertEqual(observed['text_after_error'], "updated = 2\n")
                self.assertEqual(script_file.read_text(encoding='utf-8'), "old = 1\n")
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_disable_with_missing_path_does_not_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            missing_py = Path(folder) / 'deleted_hook.py'
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path=str(missing_py),
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                prompts = []
                exec_attr = 'exec' if hasattr(QMessageBox, 'exec') else 'exec_'

                def unexpected_prompt(msg_box):
                    prompts.append(msg_box.text())
                    return QMessageBox.Cancel

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    checkbox = dialog.findChild(QCheckBox)
                    checkbox.setChecked(False)
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()

                with patch.object(QMessageBox, exec_attr, new=unexpected_prompt):
                    QTimer.singleShot(0, interact)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertEqual(prompts, [])
                self.assertFalse(missing_py.exists())
                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertFalse(saved['startup_script_enabled'])
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_cancel_in_both_mode_does_not_persist_min_height(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=False,
                startup_script_mode='inline_and_file',
                startup_script_dialog_size=[680, 320],
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                QTimer.singleShot(0, interact)
                editor.configureStartupScript()
                self.app.processEvents()

                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_dialog_size'], [680, 320])
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_lossy_encoding_warns_before_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            latin1_py = Path(folder) / 'latin1_hook.py'
            # Even-length Latin-1 bytes without BOM (14 bytes) to cover UTF-16 BOM check
            raw_bytes = b"# caf\xe9\nx = 10\n"
            latin1_py.write_bytes(raw_bytes)
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path=str(latin1_py),
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}
                exec_attr = 'exec' if hasattr(QMessageBox, 'exec') else 'exec_'

                def fake_msg_exec(msg_box):
                    observed.setdefault('warnings', []).append(
                        (msg_box.windowTitle(), msg_box.text())
                    )
                    return QMessageBox.Cancel

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    file_code = dialog._startup_script_file_editor.tab.current()
                    observed['loaded_readonly'] = file_code.isReadOnly()
                    observed['loaded_text'] = file_code.toPlainText()
                    file_code.setPlainText(file_code.toPlainText() + "y = 2\n")
                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()
                    self.app.processEvents()
                    observed['visible_after_cancel'] = dialog.isVisible()

                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                with patch.object(QMessageBox, exec_attr, new=fake_msg_exec):
                    QTimer.singleShot(0, interact)
                    editor.configureStartupScript()
                    self.app.processEvents()

                self.assertFalse(observed['loaded_readonly'])
                self.assertIn('x = 10', observed['loaded_text'])
                self.assertEqual(len(observed['warnings']), 1)
                self.assertIn('non-UTF-8', observed['warnings'][0][1])
                self.assertTrue(observed['visible_after_cancel'])
                self.assertEqual(latin1_py.read_bytes(), raw_bytes)
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_editing_existing_file_via_intermediate_path_saves(self):
        with tempfile.TemporaryDirectory() as folder:
            existing_py = Path(folder) / 'existing.py'
            existing_py.write_text("x = 1\n", encoding='utf-8')
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path=str(existing_py),
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    file_le = dialog.findChild(QLineEdit)
                    file_code = dialog._startup_script_file_editor.tab.current()
                    file_code.setPlainText("x = 999\n")

                    # Simulate typing through a non-existent path back to the existing file
                    file_le.setText(str(Path(folder) / 'existing.p'))
                    self.app.processEvents()
                    file_le.setText(str(existing_py))
                    self.app.processEvents()

                    save_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Save'
                    )
                    save_btn.click()

                QTimer.singleShot(0, interact)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertEqual(existing_py.read_text(encoding='utf-8'), "x = 999\n")
            finally:
                self._cleanup_editor(editor)

    def test_configure_startup_script_draft_preserved_through_dir_to_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            sub_dir = Path(folder) / 'sub'
            sub_dir.mkdir()
            other_py = sub_dir / 'other.py'
            other_py.write_text("other = 1\n", encoding='utf-8')

            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                startup_script_enabled=True,
                startup_script_mode='file',
                startup_script_path='',
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    file_le = dialog.findChild(QLineEdit)
                    file_code = dialog._startup_script_file_editor.tab.current()

                    file_le.setText(str(sub_dir / 'draft.py'))
                    self.app.processEvents()
                    file_code.setPlainText("my_unsaved_draft = 42\n")

                    file_le.setText(str(sub_dir))
                    self.app.processEvents()
                    file_le.setText(str(other_py))
                    self.app.processEvents()
                    observed['text_at_other'] = file_code.toPlainText()
                    observed['readonly_at_other'] = file_code.isReadOnly()

                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )
                    cancel_btn.click()

                QTimer.singleShot(0, interact)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertEqual(observed['text_at_other'], "my_unsaved_draft = 42\n")
                self.assertFalse(observed['readonly_at_other'])
                self.assertEqual(other_py.read_text(encoding='utf-8'), "other = 1\n")
            finally:
                self._cleanup_editor(editor)

    def test_themes_model_readonly_does_not_poison_migration_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            pref_model = SettingsModel(settings_dir=folder)
            pref = pref_model.read_settings()
            pref['colors'] = {'LegacyTheme': {'default': [10, 20, 30]}}
            pref_model.write_settings(pref)

            ro_themes = ThemesModel(settings_dir=folder, read_only=True).read_settings()
            self.assertIn('LegacyTheme', ro_themes.get('colors', {}))
            themes_path = Path(folder) / ThemesModel.settings_filename
            self.assertFalse(themes_path.exists())

            rw_themes = ThemesModel(settings_dir=folder, read_only=False).read_settings()
            self.assertIn('LegacyTheme', rw_themes.get('colors', {}))
            self.assertTrue(themes_path.is_file())

    def test_readonly_models_and_isolated_clipboard_do_not_write_disk(self):
        with tempfile.TemporaryDirectory() as home_dir:
            isolated_ed = None
            env_updates = {
                'HOME': home_dir,
                'USERPROFILE': home_dir,
            }
            orig_mse_dir = os.environ.pop('MSE_SETTINGS_DIR', None)
            orig_clipboard_init = ClipboardManager._initialized
            orig_clipboard_history = list(ClipboardManager._history)
            try:
                ClipboardManager._initialized = False
                ClipboardManager._history = []
                with patch.dict(os.environ, env_updates):
                    ro_session = SessionModel(read_only=True)
                    self.assertEqual(ro_session.getSessionTabNames(), [])
                    self.assertEqual(ro_session.readSession(), [])
                    with self.assertRaises(OSError):
                        ro_session.writeSession([])

                    ro_fstate = FileStateModel(read_only=True)
                    ro_fstate.write_file_state(os.path.join(home_dir, 'x.py'), '1', '')

                    isolated_ed = create_editor_instance(compact=True, isolated=True)
                    isolated_ed.show()
                    self.app.processEvents()
                    code_edit = isolated_ed.tab.current()
                    code_edit.setFocus()
                    QTest.keyClick(code_edit, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
                    self.app.processEvents()
                    self.assertFalse(ClipboardManager._initialized)

                self.assertEqual(os.listdir(home_dir), [])
            finally:
                ClipboardManager._initialized = orig_clipboard_init
                ClipboardManager._history = orig_clipboard_history
                if orig_mse_dir is not None:
                    os.environ['MSE_SETTINGS_DIR'] = orig_mse_dir
                self._cleanup_editor(isolated_ed)

    def test_isolated_editor_keeps_execution_actions_disabled_after_status_timer(self):
        with tempfile.TemporaryDirectory() as folder:
            script_file = Path(folder) / 'sample.py'
            script_file.write_text("should_not_run = True\n", encoding='utf-8')
            isolated_ed = None
            try:
                isolated_ed = create_editor_instance(
                    settings_dir=folder,
                    compact=False,
                    isolated=True,
                )
                isolated_ed.tab.addNewTab('sample.py', "should_not_run = True\n", file_path=str(script_file))
                isolated_ed._updateStatusBarInfo()
                self.app.processEvents()

                for attr in (
                    'execAll_act',
                    'execLine_act',
                    'execSel_act',
                    'clear_exec_act',
                    'diffTool_act',
                ):
                    self.assertFalse(getattr(isolated_ed, attr).isEnabled(), attr)

                isolated_ed.execAll_act.trigger()
                isolated_ed.executeAll()
                isolated_ed.executeLine()
                isolated_ed.executeSelected()
                self.app.processEvents()
                self.assertNotIn('should_not_run', isolated_ed.namespace)
                self.assertEqual(isolated_ed.out.toPlainText(), '')
            finally:
                if isolated_ed is not None:
                    isolated_ed.namespace.pop('should_not_run', None)
                self._cleanup_editor(isolated_ed)

    def test_settings_model_readonly_does_not_poison_legacy_migration_cache(self):
        with tempfile.TemporaryDirectory() as home_dir:
            legacy_path = Path(home_dir) / SettingsModel.settings_filename
            legacy_path.write_text(json.dumps({'theme': 'Monokai'}), encoding='utf-8')

            orig_mse_dir = os.environ.pop('MSE_SETTINGS_DIR', None)
            orig_cached = SettingsModel._cached_settings
            orig_migrated_dirs = set(SettingsModel._migrated_dirs)
            try:
                SettingsModel._cached_settings = None
                SettingsModel._directory_caches.clear()
                SettingsModel._migrated_dirs.clear()
                with patch.dict(os.environ, {'HOME': home_dir, 'USERPROFILE': home_dir}):
                    ro_data = SettingsModel(read_only=True).read_settings()
                    self.assertIsNone(ro_data.get('theme'))
                    self.assertFalse((Path(home_dir) / 'mse_settings').exists())

                    rw_data = SettingsModel(read_only=False).read_settings()
                    self.assertEqual(rw_data.get('theme'), 'Monokai')
            finally:
                SettingsModel._cached_settings = orig_cached
                SettingsModel._directory_caches.clear()
                SettingsModel._migrated_dirs = orig_migrated_dirs
                if orig_mse_dir is not None:
                    os.environ['MSE_SETTINGS_DIR'] = orig_mse_dir

    def test_configure_startup_script_run_button_tests_scripts_and_reports_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            script_file = Path(folder) / 'startup_test.py'
            script_file.write_text(
                "run_order.append('file')\nprint('file ok')\n",
                encoding='utf-8',
            )
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(
                echo_executed_code=True,
                record_execution_time=True,
                startup_script_enabled=False,
                startup_script_mode='inline',
                startup_script_path=str(script_file),
                startup_script_code='',
            )
            settings.write_settings(data)

            editor = None
            try:
                editor = scriptEditorClass(settings_dir=folder)
                editor.show()
                for _ in range(3):
                    self.app.processEvents()

                observed = {}

                def interact():
                    dialogs = [d for d in editor.findChildren(QDialog) if d.isVisible()]
                    if not dialogs:
                        QTimer.singleShot(10, interact)
                        return
                    dialog = dialogs[-1]
                    combo = dialog.findChild(QComboBox)
                    inline_code = dialog._startup_script_editor.tab.current()
                    run_btn = dialog._startup_script_run_button
                    run_status = dialog._startup_script_run_status
                    cancel_btn = next(
                        btn for btn in dialog.findChildren(QPushButton)
                        if btn.text() == 'Cancel'
                    )

                    # Empty script -> Nothing to run
                    run_btn.click()
                    self.app.processEvents()
                    observed['empty_status'] = run_status.text()

                    # Valid inline script
                    inline_code.setPlainText("test_run_val = 7\nprint('test run ok')")
                    run_btn.click()
                    self.app.processEvents()
                    observed['visible_after_run'] = dialog.isVisible()
                    observed['val_after_ok'] = editor.namespace.get('test_run_val')
                    observed['out_after_ok'] = editor.out.toPlainText()
                    observed['execs_after_ok'] = list(editor.out.executions)
                    observed['ok_status'] = run_status.text()

                    # Broken inline script
                    inline_code.setPlainText("1 / 0")
                    run_btn.click()
                    self.app.processEvents()
                    observed['error_status'] = run_status.text()
                    observed['out_after_error'] = editor.out.toPlainText()
                    observed['execs_after_error'] = list(editor.out.executions)

                    # Inline code + File mode runs both in order
                    combo.setCurrentIndex(combo.findData('inline_and_file'))
                    self.app.processEvents()
                    observed['status_cleared_on_mode_change'] = run_status.text()
                    inline_code.setPlainText("run_order = ['inline']\nprint('inline ok')")
                    run_btn.click()
                    self.app.processEvents()
                    observed['both_status'] = run_status.text()
                    observed['both_order'] = list(editor.namespace.get('run_order', []))
                    observed['out_after_both'] = editor.out.toPlainText()

                    cancel_btn.click()

                QTimer.singleShot(0, interact)
                editor.configureStartupScript()
                self.app.processEvents()

                self.assertEqual(observed['empty_status'], 'Nothing to run')
                self.assertTrue(observed['visible_after_run'])
                self.assertEqual(observed['val_after_ok'], 7)
                self.assertIn('test run ok', observed['out_after_ok'])
                self.assertNotIn('test_run_val = 7', observed['out_after_ok'])
                self.assertEqual(observed['execs_after_ok'], [])
                self.assertEqual(observed['ok_status'], 'Executed successfully')
                self.assertEqual(observed['error_status'], 'Error — see Output panel')
                self.assertIn('ZeroDivisionError', observed['out_after_error'])
                self.assertEqual(observed['execs_after_error'], [])
                self.assertEqual(observed['status_cleared_on_mode_change'], '')
                self.assertEqual(observed['both_status'], 'Executed successfully')
                self.assertEqual(observed['both_order'], ['inline', 'file'])
                self.assertIn('inline ok', observed['out_after_both'])
                self.assertIn('file ok', observed['out_after_both'])

                saved = SettingsModel(settings_dir=folder).read_settings_from_disk()
                self.assertEqual(saved['startup_script_mode'], 'inline')
                self.assertEqual(saved['startup_script_code'], '')
            finally:
                editor.namespace.pop('test_run_val', None)
                editor.namespace.pop('run_order', None)
                self._cleanup_editor(editor)


if __name__ == '__main__':
    unittest.main()
