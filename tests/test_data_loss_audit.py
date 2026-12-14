import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from multi_script_editor.core.file_utils import (
    read_file_text_with_info,
    write_file_text_atomic,
)
from multi_script_editor.core.line_operations import align_lines
from multi_script_editor.core.search_service import SearchService
from multi_script_editor.core.session_model import SessionModel
from multi_script_editor.core.shortcut_model import ShortcutProfilesModel
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import Qt
from multi_script_editor.vendor.Qt.QtGui import QKeyEvent, QTextCursor
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMessageBox, QWidget
from multi_script_editor.widgets.inputWidget import inputClass
from multi_script_editor.widgets.tabWidget import tabWidgetClass


class DataLossAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_write_file_text_atomic_preserves_original_on_encode_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'script.py'
            target.write_text('original = 1\n', encoding='utf-8')
            with self.assertRaises(UnicodeEncodeError):
                write_file_text_atomic(str(target), 'emoji = "\U0001f600"\n', encoding='ascii')
            self.assertEqual(target.read_text(encoding='utf-8'), 'original = 1\n')

    def test_read_file_text_with_info_raise_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'missing.py'
            with self.assertRaises(FileNotFoundError):
                read_file_text_with_info(str(missing), raise_on_error=True)

    def test_open_file_read_error_does_not_create_empty_tab(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'source.py'
            original = 'valuable = 123\n'
            target.write_text(original, encoding='utf-8')
            editor = scriptEditorClass(settings_dir=Path(tmp) / 'settings')
            try:
                editor.tab.current().setPlainText('keep current buffer')
                tab_count = editor.tab.count()
                recent = list(editor._current_settings.get('recent_files', []))
                for route in ('direct', 'dialog', 'recent'):
                    with self.subTest(route=route), patch(
                        'multi_script_editor.core.file_utils.open',
                        side_effect=PermissionError('read denied'),
                    ), patch.object(editor, 'show_warning_msg') as warning, patch(
                        'multi_script_editor.scriptEditor.QFileDialog.getOpenFileName',
                        return_value=(str(target), ''),
                    ):
                        if route == 'recent':
                            editor.openRecentFile(str(target))
                        else:
                            editor.loadScript(str(target) if route == 'direct' else None)
                        warning.assert_called_once()
                        self.assertEqual(editor.tab.count(), tab_count)
                        self.assertEqual(editor.tab.getCurrentText(), 'keep current buffer')
                        self.assertEqual(editor._current_settings.get('recent_files', []), recent)
                    self.assertEqual(target.read_text(encoding='utf-8'), original)
            finally:
                editor.autosave_timer.stop()
                editor.session_save_timer.stop()
                editor.saveSession = lambda *args, **kwargs: None
                editor.deleteLater()
                self.app.processEvents()

    def test_default_file_read_propagates_io_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'source.py'
            target.write_text('original', encoding='utf-8')
            with patch('multi_script_editor.core.file_utils.open',
                       side_effect=PermissionError('read denied')):
                with self.assertRaises(PermissionError):
                    read_file_text_with_info(str(target))

    def test_failed_session_file_read_keeps_deferred_state_for_retry(self):
        for active in (False, True):
            with self.subTest(active=active), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'source.py'
                target.write_text('valuable = 123\n', encoding='utf-8')
                editor = scriptEditorClass(settings_dir=Path(tmp) / 'settings')
                try:
                    with patch('multi_script_editor.core.file_utils.open',
                               side_effect=PermissionError('read denied')):
                        editor.loadSession([
                            {'name': 'scratch', 'active': not active},
                            {'name': target.name, 'file_path': str(target),
                             'active': active, 'line': 1, 'column': 4},
                        ])
                        editor.tab.setCurrentIndex(1)
                        editor.tab.onTabChanged(1)
                        edit = editor.tab.current()
                        self.assertTrue(edit.isReadOnly())
                        self.assertEqual(edit.needs_loading_file, str(target))
                        self.assertEqual(edit.needs_loading_column, 4)
                        with self.assertRaises(PermissionError):
                            editor.tab.getTabText(1)
                    moved_target = target.with_suffix('.unavailable')
                    target.rename(moved_target)
                    editor.tab.onTabChanged(1)
                    self.assertTrue(edit.isReadOnly())
                    self.assertEqual(edit.needs_loading_file, str(target))
                    moved_target.rename(target)
                    editor.tab.onTabChanged(1)
                    self.assertEqual(edit.toPlainText(), 'valuable = 123\n')
                    self.assertFalse(hasattr(edit, 'needs_loading_file'))
                    self.assertFalse(edit.isReadOnly())
                    self.assertEqual(edit.textCursor().positionInBlock(), 4)
                    self.assertFalse(editor.tab.signalsBlocked())
                finally:
                    editor.autosave_timer.stop()
                    editor.session_save_timer.stop()
                    editor.saveSession = lambda *args, **kwargs: None
                    editor.deleteLater()
                    self.app.processEvents()

    def test_align_preserves_backslash_continued_strings(self):
        for quote in ("'", '"'):
            for separator in ('=', ':', '#'):
                with self.subTest(quote=quote, separator=separator):
                    lines = [
                        's = ' + quote + 'start' + '\\',
                        'inside' + separator + 'literal' + '\\',
                        'longer' + separator + 'literal' + quote,
                        'x = 1',
                    ]
                    aligned = align_lines(lines, separator)
                    self.assertEqual(aligned[1:3], lines[1:3])
                    before, after = {}, {}
                    exec('\n'.join(lines), before)
                    exec('\n'.join(aligned), after)
                    self.assertEqual(after['s'], before['s'])

    def test_atomic_save_preserves_relative_symlink_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'real.py'
            link = Path(tmp) / 'link.py'
            alias = Path(tmp) / 'alias.py'
            target.write_text('original', encoding='utf-8')
            try:
                link.symlink_to(target.name)
                alias.symlink_to(link.name)
            except OSError as exc:
                self.skipTest('Symbolic links unavailable: %s' % exc)
            with self.assertRaises(UnicodeEncodeError):
                write_file_text_atomic(str(alias), '\U0001f600', encoding='ascii')
            self.assertEqual(target.read_text(encoding='utf-8'), 'original')
            write_file_text_atomic(str(alias), 'replacement')
            self.assertTrue(link.is_symlink())
            self.assertTrue(alias.is_symlink())
            self.assertEqual(target.read_text(encoding='utf-8'), 'replacement')
            self.assertEqual(alias.read_text(encoding='utf-8'), 'replacement')

    def test_save_as_confirms_before_replacing_dirty_target(self):
        for deferred in (False, True):
            for answer in (QMessageBox.No, QMessageBox.Yes):
                with self.subTest(deferred=deferred, answer=answer), tempfile.TemporaryDirectory() as tmp:
                    target = Path(tmp) / 'target.py'
                    target.write_text('disk original', encoding='utf-8')
                    tabs = tabWidgetClass()
                    try:
                        tabs.addNewTab('target.py', 'pending edits', file_path=str(target))
                        target_edit = tabs.widget(0).edit
                        target_edit.document().setModified(True)
                        if deferred:
                            target_edit.needs_loading_file = str(target)
                            target_edit.needs_loading_text = 'pending edits'
                            target_edit.needs_loading_modified = True
                        tabs.addNewTab('source', 'replacement')
                        host = SimpleNamespace(
                            tab=tabs,
                            trimAutoWhitespace_act=SimpleNamespace(isChecked=lambda: False),
                            addRecentFile=lambda path: None,
                            out=SimpleNamespace(showMessage=lambda message: None),
                            show_warning_msg=lambda *args: self.fail('Unexpected save error'),
                        )
                        def confirm(*args):
                            self.assertEqual(target.read_text(encoding='utf-8'), 'disk original')
                            self.assertEqual(tabs.getTabText(0), 'pending edits')
                            return answer
                        host.show_question_msg = confirm
                        with patch('multi_script_editor.scriptEditor.QFileDialog.getSaveFileName',
                                   return_value=(str(target), '')):
                            scriptEditorClass.saveScriptAs(host)
                        if answer == QMessageBox.No:
                            self.assertEqual(target.read_text(encoding='utf-8'), 'disk original')
                            self.assertEqual(tabs.getTabText(0), 'pending edits')
                            self.assertTrue(tabs.tabNeedsSaving(0))
                            self.assertEqual(tabs.currentIndex(), 1)
                        else:
                            self.assertEqual(target.read_text(encoding='utf-8'), 'replacement')
                            self.assertEqual(tabs.getTabText(0), 'replacement')
                            self.assertFalse(tabs.tabNeedsSaving(0))
                    finally:
                        tabs.deleteLater()

    def test_deferred_untitled_tab_needs_saving_and_duplicates_text(self):
        tabs = tabWidgetClass()
        try:
            container = QWidget()
            container.file_path = None
            container.edit = inputClass(container)
            container.edit.needs_loading_text = 'important_untitled_code = 42'
            tabs.addTab(container, 'New Tab')

            self.assertTrue(tabs.tabNeedsSaving(0))
            self.assertEqual(tabs.getTabText(0), 'important_untitled_code = 42')
            tabs.duplicateTab(0)
            self.assertEqual(tabs.count(), 2)
            self.assertEqual(tabs.getTabText(1), 'important_untitled_code = 42')
        finally:
            tabs.deleteLater()

    def test_session_model_corrupt_backup_and_name_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = SessionModel(settings_dir=tmp)
            Path(model.path).write_text('{bad json', encoding='utf-8')
            self.assertEqual(model.readSession(), [])
            self.assertTrue(os.path.exists(model.path + '.corrupt'))

            with self.assertRaises(ValueError):
                model.writeNamedSession('../escape', [])

    def test_session_model_merge_preserves_remote_unsaved_text(self):
        base = [{'session_id': 'a', 'name': 'x.py', 'text': '', 'modified': False, 'line': 1}]
        local = [{'session_id': 'a', 'name': 'x.py', 'text': '', 'modified': False, 'line': 5}]
        remote = [{'session_id': 'a', 'name': 'x.py', 'text': 'unsaved', 'modified': True, 'line': 2}]
        merged = SessionModel._merge_session_tabs(base, local, remote)
        self.assertEqual(merged[0]['text'], 'unsaved')
        self.assertTrue(merged[0]['modified'])
        self.assertEqual(merged[0]['line'], 5)

    def test_shortcut_profile_write_uses_atomic_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = ShortcutProfilesModel(folder=tmp)
            model.write_profile('custom', {'save': ['Ctrl+S']})
            self.assertEqual(model.read_profile('custom'), {'save': ['Ctrl+S']})
            self.assertFalse(any(p.endswith('.tmp') for p in os.listdir(model.folder)))

    def test_readonly_blocks_structural_edits_and_multicursor(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('alpha\nbeta')
            editor.setReadOnly(True)
            editor.deleteLine()
            editor.duplicate()
            editor.move_selected_lines(1)
            editor.commentSelected()
            editor.multi_cursor_manager.add_cursor_at(editor.textCursor())
            ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_X, Qt.NoModifier, 'x')
            editor.multi_cursor_manager.handle_key_press(ev)
            self.assertEqual(editor.toPlainText(), 'alpha\nbeta')
        finally:
            editor.deleteLater()

    def test_overlapping_multicursor_selections_merge(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('abcdef')
            c1 = editor.textCursor()
            c1.setPosition(0)
            c1.setPosition(3, QTextCursor.KeepAnchor)
            c2 = editor.textCursor()
            c2.setPosition(2)
            c2.setPosition(5, QTextCursor.KeepAnchor)
            mgr = editor.multi_cursor_manager
            editor.setTextCursor(c1)
            mgr.add_cursor_at(c2)
            self.assertEqual(len(mgr.multi_cursors), 1)
            self.assertEqual(mgr.multi_cursors[0].selectionStart(), 0)
            self.assertEqual(mgr.multi_cursors[0].selectionEnd(), 5)
        finally:
            editor.deleteLater()

    def test_duplicate_with_emoji_does_not_split_surrogate_pair(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('abc\U0001f600')
            c = editor.textCursor()
            c.movePosition(QTextCursor.End)
            editor.setTextCursor(c)
            editor.duplicate()
            editor.insertPlainText('X')
            self.assertEqual(editor.toPlainText(), 'abc\U0001f600\nabc\U0001f600X')
        finally:
            editor.deleteLater()

    def test_backspace_with_selection_deletes_selection_not_leading_spaces(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('    hello')
            c = editor.textCursor()
            c.setPosition(4)
            c.setPosition(9, QTextCursor.KeepAnchor)
            editor.setTextCursor(c)
            ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Backspace, Qt.NoModifier)
            editor.keyPressEvent(ev)
            self.assertEqual(editor.toPlainText(), '    ')
        finally:
            editor.deleteLater()

    def test_align_lines_skips_multiline_triple_quoted_strings(self):
        lines = [
            'a = 1',
            's = """',
            'inside = not_aligned',
            '"""',
            'longer_var = 2',
        ]
        aligned = align_lines(lines, '=')
        self.assertEqual(aligned[2], 'inside = not_aligned')

    def test_search_service_empty_pattern_noop_and_single_undo(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('hello world')
            svc = SearchService(editor)
            svc.select_word('', 0, replace='XYZ')
            self.assertEqual(editor.toPlainText(), 'hello world')

            svc.select_word('world', 0, replace='earth')
            self.assertEqual(editor.toPlainText(), 'hello earth')
            editor.undo()
            self.assertEqual(editor.toPlainText(), 'hello world')
        finally:
            editor.deleteLater()

    def test_word_wrap_comment_and_indent_operate_on_logical_block(self):
        editor = inputClass(QWidget())
        try:
            editor.resize(120, 200)
            editor.wordWrap(True)
            editor.setPlainText('aaaa bbbb cccc dddd eeee ffff')
            c = editor.textCursor()
            c.movePosition(QTextCursor.End)
            editor.setTextCursor(c)
            editor.commentSelected()
            self.assertTrue(editor.toPlainText().startswith('# aaaa bbbb'))
        finally:
            editor.deleteLater()

    def test_check_unsaved_changes_aborts_on_save_error(self):
        self.assertTrue(hasattr(scriptEditorClass, 'show_warning_msg'))
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / 'a.py'
            fp.write_text('x = 1\n', encoding='utf-8')
            w = QWidget()
            w.file_path = str(fp)
            w.edit = inputClass(w)
            w.edit.setPlainText('x = 2\n')
            w.edit.document().setModified(True)

            tabs = tabWidgetClass()
            tabs.addTab(w, 'a.py')

            class HostStub:
                pass

            host = HostStub()
            host.tab = tabs
            host.out = type('Out', (), {'showMessage': lambda self, m: None})()
            host.show_question_msg = lambda *a, **kw: QMessageBox.Save
            warnings = []
            host.show_warning_msg = lambda title, msg: warnings.append((title, msg))

            with patch(
                'multi_script_editor.scriptEditor.write_file_text_atomic',
                side_effect=PermissionError('denied'),
            ):
                res = scriptEditorClass.checkUnsavedChanges(host)
            self.assertFalse(res)
            self.assertEqual(len(warnings), 1)
            tabs.deleteLater()

    def test_move_selected_lines_down_col0_last_line_no_name_error(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('aaa\nbbb\nccc')
            c = editor.textCursor()
            c.setPosition(0)
            c.setPosition(8, QTextCursor.KeepAnchor)
            editor.setTextCursor(c)
            editor.move_selected_lines(1)
            self.assertEqual(editor.toPlainText(), 'ccc\naaa\nbbb')
        finally:
            editor.deleteLater()

    def test_session_model_multi_instance_snapshot_and_clean_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = SessionModel(settings_dir=tmp)
            b = SessionModel(settings_dir=tmp)
            a.readSession()
            b.readSession()

            b.writeSession([{'session_id': 'b1', 'name': 'b.py', 'text': '', 'modified': False}])
            a.writeSession([{'session_id': 'a1', 'name': 'a.py', 'text': '', 'modified': False}])
            a.writeSession([{'session_id': 'a1', 'name': 'a.py', 'text': '', 'modified': False, 'line': 3}])
            ids = {t['session_id'] for t in a.readSession()}
            self.assertIn('b1', ids)
            self.assertIn('a1', ids)

    def test_tab_widget_get_tab_text_on_deferred_unmodified_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / 'deferred.py'
            fp.write_text('print("ok")\n', encoding='utf-8')
            tabs = tabWidgetClass()
            try:
                w = QWidget()
                w.file_path = str(fp)
                w.edit = inputClass(w)
                w.edit.needs_loading_file = str(fp)
                w.edit.needs_loading_text = ''
                w.edit.needs_loading_modified = False
                tabs.addTab(w, 'deferred.py')
                self.assertEqual(tabs.getTabText(0), 'print("ok")\n')
            finally:
                tabs.deleteLater()

    def test_multicursor_merges_empty_cursor_at_selection_start(self):
        editor = inputClass(QWidget())
        try:
            editor.setPlainText('abcdef')
            c1 = editor.textCursor()
            c1.setPosition(0)
            c2 = editor.textCursor()
            c2.setPosition(0)
            c2.setPosition(3, QTextCursor.KeepAnchor)
            mgr = editor.multi_cursor_manager
            editor.setTextCursor(c1)
            mgr.add_cursor_at(c2)
            self.assertEqual(len(mgr.multi_cursors), 1)
            self.assertEqual(mgr.multi_cursors[0].selectionStart(), 0)
            self.assertEqual(mgr.multi_cursors[0].selectionEnd(), 3)
        finally:
            editor.deleteLater()
