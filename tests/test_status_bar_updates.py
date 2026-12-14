import os
import sys
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import Mock, patch


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_PREFERRED_BINDING', 'PySide6')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor import managers  # noqa: E402
from multi_script_editor.core.language_registry import (  # noqa: E402
    is_extension_executable,
)
from multi_script_editor.scriptEditor import (  # noqa: E402
    _STATUS_UPDATE_ALL,
    _STATUS_UPDATE_CONTEXT,
    _STATUS_UPDATE_CURSOR,
    _STATUS_UPDATE_DOCUMENT,
    scriptEditorClass,
)


class StubTimer:
    def __init__(self):
        self.started = []

    def start(self, interval):
        self.started.append(interval)


class StubLabel:
    def __init__(self):
        self.text = None

    def setText(self, text):
        self.text = text


class StubAction:
    def __init__(self, name, checked=False):
        self.name = name
        self.checked = checked
        self.enabled = True

    def objectName(self):
        return self.name

    def isChecked(self):
        return self.checked

    def setEnabled(self, enabled):
        self.enabled = enabled


class StubCursor:
    def blockNumber(self):
        return 4

    def columnNumber(self):
        return 2


class StubMultiCursor:
    def has_cursors(self):
        return False


class StubEditor:
    def __init__(self):
        self.multi_cursor_manager = StubMultiCursor()

    def textCursor(self):
        return StubCursor()


class StubContainer:
    file_path = 'example.py'

    def __init__(self):
        self.edit = StubEditor()


class StubTabs:
    def __init__(self):
        self.container = StubContainer()

    def currentIndex(self):
        return 0

    def widget(self, index):
        return self.container


class StatusBarHost:
    def __init__(self):
        self._pending_status_bar_updates = 0
        self.status_bar_timer = StubTimer()
        self.tab = StubTabs()
        self.lbl_cursor = StubLabel()
        self.lbl_msg = StubLabel()
        self._schedule_status_bar_update = MethodType(
            scriptEditorClass._schedule_status_bar_update,
            self,
        )


class SessionTabs:
    def __init__(self):
        self.editors = []
        self.current_index = -1
        self.changed_indexes = []

    def clear(self):
        self.editors = []
        self.current_index = -1

    def blockSignals(self, _state):
        pass

    def addNewTab(self, *_args, **_kwargs):
        editor = SimpleNamespace(restore_file_state=Mock())
        self.editors.append(editor)
        if self.current_index < 0:
            self.current_index = 0
        return editor

    def currentIndex(self):
        return self.current_index

    def setCurrentIndex(self, index):
        if index != self.current_index:
            self.current_index = index
            self.onTabChanged(index)

    def onTabChanged(self, index):
        self.changed_indexes.append(index)

    def count(self):
        return len(self.editors)

    def widget(self, index):
        return SimpleNamespace(edit=self.editors[index])

    def update_all_tabs_output_indicators(self):
        pass


class StatusBarUpdateTests(unittest.TestCase):
    def test_update_requests_are_merged(self):
        host = StatusBarHost()

        scriptEditorClass.updateCursorStatusBarInfo(host)
        scriptEditorClass.updateDocumentStatusBarInfo(host)

        self.assertEqual(
            host._pending_status_bar_updates,
            _STATUS_UPDATE_CURSOR | _STATUS_UPDATE_DOCUMENT,
        )
        self.assertEqual(host.status_bar_timer.started, [50, 50])

        scriptEditorClass.updateStatusBarInfo(host)

        self.assertEqual(
            host._pending_status_bar_updates,
            _STATUS_UPDATE_ALL,
        )

    def test_cursor_update_skips_file_system_context(self):
        host = StatusBarHost()
        host._pending_status_bar_updates = _STATUS_UPDATE_CURSOR

        with patch(
            'multi_script_editor.scriptEditor.os.path.exists',
            side_effect=AssertionError(
                'cursor updates must not access the file system'
            ),
        ):
            scriptEditorClass._updateStatusBarInfo(host)

        self.assertEqual(host.lbl_cursor.text, 'Ln 5, Col 3')
        self.assertEqual(host.lbl_msg.text, '')

    def test_clear_output_remains_enabled_for_non_python_tabs(self):
        host = StatusBarHost()
        host._pending_status_bar_updates = _STATUS_UPDATE_CONTEXT
        host.tab.container.file_path = 'example.json'
        host.wordWrap_act = StubAction('wordWrap_act')
        host.lbl_wrap = StubLabel()
        host.lbl_lang = StubLabel()
        host.execAll_act = StubAction('execAll_act')
        host.execLine_act = StubAction('execLine_act')
        host.execSel_act = StubAction('execSel_act')
        host.clearHistory_act = StubAction('clearHistory_act')
        host.clear_exec_act = StubAction('clear_exec_act')
        host.diffTool_act = StubAction('diffTool_act')

        with patch('multi_script_editor.scriptEditor.os.path.exists', return_value=True):
            scriptEditorClass._updateStatusBarInfo(host)

        self.assertFalse(host.execAll_act.enabled)
        self.assertFalse(host.execLine_act.enabled)
        self.assertFalse(host.execSel_act.enabled)
        self.assertFalse(host.clear_exec_act.enabled)
        self.assertTrue(host.clearHistory_act.enabled)
        self.assertEqual(host.lbl_lang.text, 'JSON')

    def test_outline_refresh_reuses_cached_symbols(self):
        symbols = [{'name': 'alpha', 'line': 1}]
        document = SimpleNamespace(revision=Mock(return_value=7))
        editor = SimpleNamespace(
            document=Mock(return_value=document),
            syntax_errors={},
            toPlainText=Mock(
                side_effect=AssertionError(
                    'cached outline must not read the document',
                ),
            ),
            _outline_cache_key=(7, '.py'),
            _outline_cached_symbols=symbols,
        )
        container = SimpleNamespace(file_path='example.py', edit=editor)
        host = SimpleNamespace(
            tab=SimpleNamespace(
                current=Mock(return_value=editor),
                currentIndex=Mock(return_value=0),
                widget=Mock(return_value=container),
            ),
            _is_symbol_parsing_needed=Mock(return_value=True),
            set_outline_symbols=Mock(),
        )

        scriptEditorClass._updateOutlineNow(host)

        host.set_outline_symbols.assert_called_once_with(symbols, '.py')

    def test_outline_refresh_does_not_read_code_with_syntax_errors(self):
        editor = SimpleNamespace(
            syntax_errors={1: 'invalid syntax'},
            toPlainText=Mock(
                side_effect=AssertionError(
                    'invalid documents must not be read for outline parsing',
                ),
            ),
        )
        container = SimpleNamespace(file_path='example.py', edit=editor)
        outline_widget = Mock()
        host = SimpleNamespace(
            tab=SimpleNamespace(
                current=Mock(return_value=editor),
                currentIndex=Mock(return_value=0),
                widget=Mock(return_value=container),
            ),
            outline_widget=outline_widget,
            _is_symbol_parsing_needed=Mock(return_value=True),
        )

        scriptEditorClass._updateOutlineNow(host)

        outline_widget.set_symbols.assert_called_once_with([])

    def test_outline_refresh_reuses_cached_document_text(self):
        document = SimpleNamespace(revision=Mock(return_value=7))
        editor = SimpleNamespace(
            document=Mock(return_value=document),
            syntax_errors={},
            toPlainText=Mock(
                side_effect=AssertionError(
                    'outline refresh must use the shared text cache',
                ),
            ),
        )
        container = SimpleNamespace(file_path='example.py', edit=editor)
        tab_widget = SimpleNamespace(
            current=Mock(return_value=editor),
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            getTabText=Mock(return_value='cached code'),
        )
        host = SimpleNamespace(
            tab=tab_widget,
            _is_symbol_parsing_needed=Mock(return_value=True),
            update_outline_requested=Mock(),
        )

        scriptEditorClass._updateOutlineNow(host)

        tab_widget.getTabText.assert_called_once_with(0)
        host.update_outline_requested.emit.assert_called_once_with(
            'cached code',
            '.py',
        )

    def test_outline_result_is_cached_on_current_editor(self):
        symbols = [{'name': 'alpha', 'line': 1}]
        colors = {'keyword': (1, 2, 3)}
        document = SimpleNamespace(revision=Mock(return_value=11))
        editor = SimpleNamespace(
            document=Mock(return_value=document),
        )
        container = SimpleNamespace(file_path='example.py', edit=editor)
        host = SimpleNamespace(
            tab=SimpleNamespace(
                currentIndex=Mock(return_value=0),
                widget=Mock(return_value=container),
            ),
            outline_widget=Mock(),
            _current_settings={'theme': 'Dark'},
            _current_colors_cache=colors,
            current_outline_font=None,
        )

        with patch('multi_script_editor.scriptEditor.design.getColors') as get_colors:
            scriptEditorClass.set_outline_symbols(host, symbols, '.py')

        self.assertEqual(editor._outline_cache_key, (11, '.py'))
        self.assertIs(editor._outline_cached_symbols, symbols)
        host.outline_widget.set_symbols.assert_called_once_with(
            symbols,
            colors,
            None,
            ext='.py',
        )
        get_colors.assert_not_called()

    def test_go_to_symbol_reuses_outline_cache(self):
        symbols = []
        document = SimpleNamespace(revision=Mock(return_value=5))
        editor = SimpleNamespace(
            document=Mock(return_value=document),
            _outline_cache_key=(5, '.py'),
            _outline_cached_symbols=symbols,
        )
        container = SimpleNamespace(file_path='example.py', edit=editor)
        tab_widget = SimpleNamespace(
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            getTabText=Mock(
                side_effect=AssertionError(
                    'cached symbols must not read the document',
                ),
            ),
        )
        host = SimpleNamespace(tab=tab_widget)

        with patch('multi_script_editor.scriptEditor.OutlineParser.parse') as parse:
            scriptEditorClass.goToSymbol(host)

        parse.assert_not_called()
        tab_widget.getTabText.assert_not_called()

    def test_go_to_symbol_caches_parsed_symbols(self):
        document = SimpleNamespace(revision=Mock(return_value=8))
        editor = SimpleNamespace(document=Mock(return_value=document))
        container = SimpleNamespace(file_path='EXAMPLE.PY', edit=editor)
        tab_widget = SimpleNamespace(
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            getTabText=Mock(return_value='def example():\n    pass'),
        )
        host = SimpleNamespace(tab=tab_widget)
        symbols = []

        with patch(
            'multi_script_editor.scriptEditor.OutlineParser.parse',
            return_value=symbols,
        ) as parse:
            scriptEditorClass.goToSymbol(host)

        tab_widget.getTabText.assert_called_once_with(0)
        parse.assert_called_once_with('def example():\n    pass', '.py')
        self.assertEqual(editor._outline_cache_key, (8, '.py'))
        self.assertIs(editor._outline_cached_symbols, symbols)

    def test_session_restore_does_not_repeat_changed_tab_callback(self):
        tabs = SessionTabs()
        host = SimpleNamespace(
            tab=tabs,
            out=SimpleNamespace(showMessage=Mock()),
            _on_tab_changed_sync_explorer=Mock(),
            _sync_active_output_for_current_tab=Mock(),
        )
        sessions = [
            {'name': 'first'},
            {'name': 'second', 'active': True},
        ]

        scriptEditorClass.loadSession(host, sessions)

        self.assertEqual(tabs.changed_indexes, [1])

    def test_session_restore_initializes_unchanged_active_tab(self):
        tabs = SessionTabs()
        host = SimpleNamespace(
            tab=tabs,
            out=SimpleNamespace(showMessage=Mock()),
            _on_tab_changed_sync_explorer=Mock(),
            _sync_active_output_for_current_tab=Mock(),
        )
        sessions = [
            {'name': 'first', 'active': True},
            {'name': 'second'},
        ]

        scriptEditorClass.loadSession(host, sessions)

        self.assertEqual(tabs.changed_indexes, [0])

    def test_app_quit_saves_current_session_once(self):
        calls = []
        host = SimpleNamespace(
            plugin_manager=SimpleNamespace(
                unload_plugins=lambda: calls.append('unload_plugins')
            ),
            _presenter=SimpleNamespace(
                remove_backup=lambda: calls.append('remove_backup')
            ),
            saveSession=lambda: calls.append('saveSession'),
            saveSettings=lambda: calls.append('saveSettings'),
        )

        scriptEditorClass._save_session_on_app_quit(host)
        scriptEditorClass._save_session_on_app_quit(host)

        self.assertEqual(
            calls,
            [
                'saveSession',
                'saveSettings',
                'remove_backup',
            ],
        )

    def test_session_autosave_is_deferred_after_tab_changes(self):
        host = SimpleNamespace(session_save_timer=StubTimer())

        scriptEditorClass._schedule_session_autosave(host)

        self.assertEqual(host.session_save_timer.started, [1000])

    def test_session_data_preserves_deferred_editor_state_without_reading(self):
        editor = SimpleNamespace(
            needs_loading_text='deferred text',
            needs_loading_modified=True,
            needs_loading_bookmarks='2,5',
            needs_loading_folds='1,4',
            needs_loading_line=6,
            needs_loading_column=3,
            needs_loading_scroll_v=12,
        )
        container = SimpleNamespace(
            edit=editor,
            file_path='example.py',
        )
        tab_widget = SimpleNamespace(
            count=Mock(return_value=1),
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            tabText=Mock(return_value='example.py'),
            getTabText=Mock(
                side_effect=AssertionError(
                    'deferred tabs must not read the document',
                ),
            ),
        )
        host = SimpleNamespace(tab=tab_widget)

        tabs = scriptEditorClass._get_tabs_data(
            host,
            save_full_text=True,
        )

        self.assertEqual(tabs[0]['text'], 'deferred text')
        self.assertEqual(tabs[0]['bookmarks'], '2,5')
        self.assertEqual(tabs[0]['folds'], '1,4')
        tab_widget.getTabText.assert_not_called()

    def test_session_data_skips_clean_file_text_when_not_requested(self):
        document = SimpleNamespace(isModified=Mock(return_value=False))
        cursor = SimpleNamespace(
            blockNumber=Mock(return_value=0),
            columnNumber=Mock(return_value=0),
        )
        editor = SimpleNamespace(
            document=Mock(return_value=document),
            textCursor=Mock(return_value=cursor),
            verticalScrollBar=Mock(
                return_value=SimpleNamespace(
                    value=Mock(return_value=0),
                ),
            ),
        )
        container = SimpleNamespace(
            edit=editor,
            file_path='example.py',
        )
        tab_widget = SimpleNamespace(
            count=Mock(return_value=1),
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            tabText=Mock(return_value='example.py'),
            getTabText=Mock(
                side_effect=AssertionError(
                    'clean file text will not be stored',
                ),
            ),
        )
        host = SimpleNamespace(tab=tab_widget)

        tabs = scriptEditorClass._get_tabs_data(
            host,
            save_full_text=False,
        )

        self.assertEqual(tabs[0]['text'], '')
        tab_widget.getTabText.assert_not_called()

    def test_session_data_reads_bookmarks_and_folds(self):
        document = SimpleNamespace(isModified=Mock(return_value=False))
        cursor = SimpleNamespace(
            blockNumber=Mock(return_value=0),
            columnNumber=Mock(return_value=0),
        )
        editor = SimpleNamespace(
            document=Mock(return_value=document),
            textCursor=Mock(return_value=cursor),
            verticalScrollBar=Mock(
                return_value=SimpleNamespace(
                    value=Mock(return_value=0),
                ),
            ),
            get_bookmarks=Mock(return_value='2,5'),
            get_folded_blocks=Mock(return_value='1,4'),
            save_file_state=Mock(),
        )
        container = SimpleNamespace(edit=editor, file_path='example.py')
        tab_widget = SimpleNamespace(
            count=Mock(return_value=1),
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            tabText=Mock(return_value='example.py'),
            getTabText=Mock(
                side_effect=AssertionError('clean file text will not be stored'),
            ),
        )
        host = SimpleNamespace(tab=tab_widget)

        tabs = scriptEditorClass._get_tabs_data(host, save_full_text=False)

        self.assertNotIn('bookmarks', tabs[0])
        self.assertNotIn('folds', tabs[0])
        editor.get_bookmarks.assert_called_once_with()
        editor.get_folded_blocks.assert_called_once_with()
        editor.save_file_state.assert_called_once_with()

    def test_session_data_ignores_stale_deferred_editor_state(self):
        document = SimpleNamespace(isModified=Mock(return_value=False))
        cursor = SimpleNamespace(
            blockNumber=Mock(return_value=7),
            columnNumber=Mock(return_value=4),
        )
        scrollbar = SimpleNamespace(value=Mock(return_value=23))
        editor = SimpleNamespace(
            needs_loading_bookmarks='',
            needs_loading_folds='1,4',
            needs_loading_line=3,
            needs_loading_column=2,
            needs_loading_scroll_v=12,
            document=Mock(return_value=document),
            textCursor=Mock(return_value=cursor),
            verticalScrollBar=Mock(return_value=scrollbar),
            get_bookmarks=Mock(return_value='78,86'),
            get_folded_blocks=Mock(return_value='5,9'),
            save_file_state=Mock(),
        )
        container = SimpleNamespace(edit=editor, file_path='example.py')
        tab_widget = SimpleNamespace(
            count=Mock(return_value=1),
            currentIndex=Mock(return_value=0),
            widget=Mock(return_value=container),
            tabText=Mock(return_value='example.py'),
            getTabText=Mock(
                side_effect=AssertionError('clean file text will not be stored'),
            ),
        )
        host = SimpleNamespace(tab=tab_widget)

        tabs = scriptEditorClass._get_tabs_data(host, save_full_text=False)

        self.assertNotIn('bookmarks', tabs[0])
        self.assertNotIn('folds', tabs[0])
        self.assertEqual(tabs[0]['line'], 8)
        self.assertEqual(tabs[0]['column'], 4)
        self.assertEqual(tabs[0]['scroll_v'], 23)
        editor.get_bookmarks.assert_called_once_with()
        editor.get_folded_blocks.assert_called_once_with()
        editor.save_file_state.assert_called_once_with()
        scrollbar.value.assert_called_once_with()

    def test_autosave_skips_identical_backup_state(self):
        tabs = [{'name': 'example.py', 'text': 'alpha'}]
        session_tabs = [{'name': 'example.py', 'text': '', 'modified': False}]
        host = SimpleNamespace(
            _presenter=SimpleNamespace(
                save_backup=Mock(),
                save_session=Mock(),
            ),
            _get_tabs_data=Mock(side_effect=[tabs, session_tabs, tabs]),
        )

        scriptEditorClass.autoSave(host)
        scriptEditorClass.autoSave(host)

        host._presenter.save_backup.assert_called_once_with(tabs)
        host._presenter.save_session.assert_called_once_with(session_tabs)

    def test_autosave_writes_changed_backup_state(self):
        first = [{'name': 'example.py', 'text': 'alpha'}]
        second = [{'name': 'example.py', 'text': 'beta'}]
        first_session = [{'name': 'example.py', 'text': '', 'modified': False}]
        second_session = [{'name': 'example.py', 'text': '', 'modified': False}]
        host = SimpleNamespace(
            _presenter=SimpleNamespace(
                save_backup=Mock(),
                save_session=Mock(),
            ),
            _get_tabs_data=Mock(
                side_effect=[first, first_session, second, second_session]
            ),
        )

        scriptEditorClass.autoSave(host)
        scriptEditorClass.autoSave(host)

        self.assertEqual(host._presenter.save_backup.call_count, 2)
        host._presenter.save_backup.assert_called_with(second)
        self.assertEqual(host._presenter.save_session.call_count, 2)
        host._presenter.save_session.assert_called_with(second_session)


class MelExecutionEnablementTests(unittest.TestCase):
    def test_is_extension_executable_respects_language_and_context(self):
        self.assertTrue(is_extension_executable('.mel', 'maya'))
        self.assertFalse(is_extension_executable('.mel', None))
        self.assertFalse(is_extension_executable('.mel', 'standalone'))
        self.assertFalse(is_extension_executable('.mel', 'nuke'))

        for ctx in (None, 'standalone', 'maya', 'nuke'):
            self.assertTrue(is_extension_executable('.py', ctx))
            self.assertTrue(is_extension_executable('', ctx))
            self.assertFalse(is_extension_executable('.json', ctx))
            self.assertFalse(is_extension_executable('.txt', ctx))

    def _make_context_host(self, file_path, isolated=False):
        host = StatusBarHost()
        host.tab.container.file_path = file_path
        host._pending_status_bar_updates = _STATUS_UPDATE_CONTEXT
        host._isolated = isolated
        host.lbl_wrap = StubLabel()
        host.lbl_lang = StubLabel()
        host.wordWrap_act = StubAction('wordWrap_act', checked=False)
        host.execAll_act = StubAction('execAll_act')
        host.execLine_act = StubAction('execLine_act')
        host.execSel_act = StubAction('execSel_act')
        host.clear_exec_act = StubAction('clear_exec_act')
        return host

    def test_mel_tab_enables_execution_actions_only_in_maya(self):
        host = self._make_context_host('example.mel')
        with patch.object(managers, 'context', 'maya'):
            scriptEditorClass._updateStatusBarInfo(host)
        self.assertEqual(host.lbl_lang.text, 'MEL')
        for act in (host.execAll_act, host.execLine_act, host.execSel_act, host.clear_exec_act):
            self.assertTrue(act.enabled)

        host_nuke = self._make_context_host('example.mel')
        with patch.object(managers, 'context', 'nuke'):
            scriptEditorClass._updateStatusBarInfo(host_nuke)
        for act in (
            host_nuke.execAll_act,
            host_nuke.execLine_act,
            host_nuke.execSel_act,
            host_nuke.clear_exec_act,
        ):
            self.assertFalse(act.enabled)

        host_empty = self._make_context_host('example.mel')
        with patch.object(managers, 'context', ''):
            scriptEditorClass._updateStatusBarInfo(host_empty)
        for act in (
            host_empty.execAll_act,
            host_empty.execLine_act,
            host_empty.execSel_act,
            host_empty.clear_exec_act,
        ):
            self.assertFalse(act.enabled)

    def test_mel_tab_in_maya_stays_disabled_when_isolated(self):
        host = self._make_context_host('example.mel', isolated=True)
        with patch.object(managers, 'context', 'maya'):
            scriptEditorClass._updateStatusBarInfo(host)
        for act in (host.execAll_act, host.execLine_act, host.execSel_act, host.clear_exec_act):
            self.assertFalse(act.enabled)


if __name__ == '__main__':
    unittest.main()
