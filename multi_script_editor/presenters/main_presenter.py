import os
import re
import time
from datetime import datetime

from multi_script_editor.core.execution_manager import ExecutionStopped
from multi_script_editor.core.outline_parser import OutlineParser
from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.core.session_model import SessionModel
from multi_script_editor.core.autocomplete_provider import (
    AutocompleteProvider,
    CompletionItem,
)
from multi_script_editor.core.language_registry import PYTHON_COMPLETION_EXTENSIONS
from multi_script_editor.core.linter_provider import LinterProvider
from multi_script_editor.core.mel_autocomplete import MelAutocompleteProvider
from multi_script_editor.core.autocomplete_process import AutocompleteProcess
from multi_script_editor import managers
from multi_script_editor.vendor.Qt.QtGui import QTextCursor
from multi_script_editor.vendor.Qt.QtWidgets import QApplication

class MainPresenter:
    def __init__(self, view, execution_manager):
        self.view = view
        self.execution_manager = execution_manager
        self._execution_stack = []
        self.settings_model = SettingsModel(
            owner=view,
            read_only=getattr(view, '_isolated', False),
        )
        self.session_model = SessionModel(
            settings_dir=self.settings_model.settings_dir,
            read_only=self.settings_model.read_only,
        )
        self.autocomplete_provider = AutocompleteProvider()
        self.mel_autocomplete_provider = MelAutocompleteProvider()
        self.linter_provider = LinterProvider()

        # Connect view signals to presenter slots
        self.view.execute_command_requested.connect(
            lambda command, clear_history=False: self.handle_execute_command(
                command, clear_history, language=None,
            )
        )
        if hasattr(self.view, 'startup_script_requested'):
            self.view.startup_script_requested.connect(
                lambda command, clear_history=False: self.handle_execute_command(
                    command,
                    clear_history,
                    record_execution=False,
                    echo_code=False,
                    track_query_range=False,
                )
            )
        self.view.query_command_requested.connect(
            lambda command: self.handle_execute_command(
                command,
                record_execution=False,
                scroll_to_start=command.startswith('help('),
                track_query_range=True,
            )
        )
        if hasattr(self.view, 'mel_query_command_requested'):
            self.view.mel_query_command_requested.connect(
                lambda command: self.handle_execute_command(
                    command,
                    record_execution=False,
                    scroll_to_start=command.startswith('help '),
                    track_query_range=True,
                    language='mel',
                )
            )
        if hasattr(self.view, 'stop_button'):
            self.view.stop_button.clicked.connect(self.execution_manager.request_stop)
            self.execution_manager.active_count_changed.connect(
                self.view.stop_button.set_active_count
            )
        else:
            self.view.out.stop_requested.connect(self.execution_manager.request_stop)
            self.execution_manager.active_count_changed.connect(
                self.view.out.set_active_execution_count
            )
        self.view.update_outline_requested.connect(self.handle_update_outline)
        if hasattr(self.view, 'save_settings_requested') and not self.settings_model.read_only:
            self.view.save_settings_requested.connect(self.handle_save_settings)
        if hasattr(self.view, 'load_settings_requested'):
            self.view.load_settings_requested.connect(self.handle_load_settings)

        # Push initial settings to the view
        self.handle_load_settings()

    def handle_load_settings(self):
        settings = self.settings_model.read_settings()
        self.view.apply_settings(settings)

    def handle_save_settings(self, settings_data):
        if self.settings_model.read_only:
            return
        self.settings_model.write_settings(settings_data)

    # SESSION METHODS
    def get_session_tabs(self):
        return self.session_model.readSession()

    def save_session(self, tabs):
        return self.session_model.writeSession(tabs)

    def get_backup_tabs(self):
        return self.session_model.readBackup()

    def save_backup(self, tabs):
        self.session_model.writeBackup(tabs)

    def backup_exists(self):
        return self.session_model.backupExists()

    def remove_backup(self):
        self.session_model.removeBackup()

    def get_named_sessions(self):
        return self.session_model.listNamedSessions()

    def save_named_session(self, name, tabs):
        self.session_model.writeNamedSession(name, tabs)

    def get_named_session_tabs(self, name):
        return self.session_model.readNamedSession(name)

    def delete_named_session(self, name):
        self.session_model.deleteNamedSession(name)

    def handle_update_outline(self, code, ext):
        """
        Parses the code for the outline view and updates the UI.
        """
        tree = (
            self.linter_provider.syntax_tree_for(code)
            if ext == '.py'
            else None
        )
        symbols = OutlineParser.parse(code, ext, tree=tree)
        self.view.set_outline_symbols(symbols, ext)

    def handle_execute_command(self, command, clear_history=False, *,
                               record_execution=True, scroll_to_start=False,
                               echo_code=None, track_query_range=None, language='python'):
        """
        Handles the execution of a command triggered from the View.
        """
        self.view.saveSession()

        output = (
            self.view.get_execution_output()
            if hasattr(self.view, 'get_execution_output')
            else self.view.out
        )

        if clear_history:
            output.clear()

        if not command:
            return
        if track_query_range is None:
            track_query_range = not record_execution
        # Only tab executions infer their language from the active file.
        if language is None:
            current_widget = self.view.tab.currentWidget() if hasattr(self.view, 'tab') else None
            ext = self._container_extension(current_widget, default='')
            language = 'mel' if ext == '.mel' else 'python'
        if language == 'mel':
            command = self._prepare_mel_command(command)
        record = None
        if record_execution:
            show_timestamps = self.view.recordExecutionTime_act.isChecked()
            start = datetime.now()
            tab_label = self.view.tab.tabText(self.view.tab.currentIndex())
            comment_prefix = '//' if language == 'mel' else '#'
            record = output.begin_execution(start, tab_label, show_timestamps=show_timestamps,
                                            execution_stack=self._execution_stack,
                                            comment_prefix=comment_prefix)
        should_echo = (
            self.view.echo_code_act.isChecked()
            if echo_code is None
            else bool(echo_code)
        )
        if should_echo:
            output.showMessage(command)

        namespace = self.view.get_namespace()

        first_output = None
        output_generation = None

        def output_callback(text):
            nonlocal first_output, output_generation
            if track_query_range and first_output is None and not output._discarded:
                first_output = QTextCursor(output.document().lastBlock())
                first_output.setKeepPositionOnInsert(True)
                output_generation = output._execution_generation
            output.showMessage(text)

        close_requested = False

        def close_callback():
            nonlocal close_requested
            close_requested = True

        clock_start = time.perf_counter() if record is not None else None
        success = False
        try:
            if language == 'mel':
                success = self._execute_mel_command(command, output_callback)
            else:
                success = self.execution_manager.run_command(
                    command, namespace, output_callback, close_callback)
        except ExecutionStopped:
            success = 'stopped'
        finally:
            if record is not None:
                elapsed = time.perf_counter() - clock_start
                end = datetime.now()
                output.finish_execution(record, end, elapsed, success)
            if (first_output is not None and not first_output.isNull() and not output._discarded
                    and output_generation == output._execution_generation):
                first_output.clearSelection()
                block = output.document().lastBlock()
                while (not block.text() and block.previous().isValid()
                       and block.previous().position() >= first_output.position()):
                    block = block.previous()
                last_output = QTextCursor(block)
                last_output.movePosition(QTextCursor.EndOfBlock)
                output.execution_navigation.set_query_range(
                    first_output, last_output, at_start=scroll_to_start)
                if (scroll_to_start and not output._discarded
                        and output_generation == output._execution_generation):
                    output.setTextCursor(first_output)
                    output.ensureCursorVisible()
            if close_requested:
                self.view.close()
        return success

    @staticmethod
    def _container_extension(container, default=''):
        if container is None:
            return default
        if hasattr(container, 'effective_extension'):
            ext = container.effective_extension()
            return ext if ext else default
        file_path = getattr(container, 'file_path', None)
        if file_path:
            return os.path.splitext(file_path)[1].lower()
        return default

    @classmethod
    def _format_mel_value(cls, value):
        if isinstance(value, bool):
            return '1' if value else '0'
        if isinstance(value, (list, tuple)):
            return ' '.join(cls._format_mel_value(item) for item in value)
        return str(value)

    @classmethod
    def _format_mel_result(cls, result):
        text = cls._format_mel_value(result).replace('\r\n', '\n').replace('\r', '\n')
        lines = text.split('\n')
        formatted = [f'// Result: {lines[0]}' if lines[0] else '// Result:']
        for line in lines[1:]:
            formatted.append(f'// {line}' if line else '//')
        return '\n'.join(formatted)

    @staticmethod
    def _format_mel_error(error):
        text = str(error).replace('\r\n', '\n').replace('\r', '\n')
        lines = text.split('\n')
        first = lines[0] if lines[0].lstrip().startswith('// Error:') else f'// Error: {lines[0]}'
        formatted = [first]
        for line in lines[1:]:
            if line.lstrip().startswith('//'):
                formatted.append(line)
            else:
                formatted.append(f'// {line}' if line else '//')
        return '\n'.join(formatted)

    @staticmethod
    def _prepare_mel_command(command):
        if not command:
            return command
        lines = command.split('\n')
        code_indices = [
            idx for idx, line in enumerate(lines)
            if line.strip() and not line.lstrip().startswith('//')
        ]
        if len(code_indices) != 1:
            return command
        code_idx = code_indices[0]
        match = re.match(
            r'^(\s*)(\$[A-Za-z_]\w*(?:\s*\[[^\]]+\])?)\s*;?(\s*(?://.*)?)$',
            lines[code_idx],
        )
        if not match:
            return command
        indent, expr, trailing = match.groups()
        if len(lines) == 1 and not trailing.strip():
            return f'print({expr});'
        lines[code_idx] = f'{indent}print({expr});{trailing}'
        return '\n'.join(lines)

    @classmethod
    def _execute_mel_command(cls, command, output_callback):
        if managers.context != 'maya':
            output_callback('// Error: MEL execution is only available inside Maya.')
            return False
        command = cls._prepare_mel_command(command)
        from multi_script_editor.managers import _maya
        try:
            with _maya.capture_mel_output(output_callback):
                result = _maya.eval_mel(command)
        except Exception as error:
            output_callback(cls._format_mel_error(error))
            return False
        if result is not None:
            output_callback(cls._format_mel_result(result))
        return True

    def request_autocomplete(self, text, line, column, namespace, fuzzy, context, on_ready=None):
        """
        Return live completions immediately; deliver static results through on_ready.
        Calls without on_ready retain the synchronous provider API.
        """
        edit = self.view.tab.widget(self.view.tab.currentIndex())
        ext = self._container_extension(edit, default='.py')

        if ext == '.mel':
            self.cancel_autocomplete()
            return self.mel_autocomplete_provider.get_completions(
                text=text,
                line=line,
                column=column,
                fuzzy=fuzzy,
                context=context,
            )

        if ext not in PYTHON_COMPLETION_EXTENSIONS:
            return []

        # Check if the user prefers single quotes
        prefer_single_quotes = self.view.preferSingleQuotes_act.isChecked() if hasattr(self.view, 'preferSingleQuotes_act') else False

        arguments = dict(
            text=text,
            line=line,
            column=column,
            namespace=namespace,
            fuzzy=fuzzy,
            context=context,
            prefer_single_quotes=prefer_single_quotes
        )
        if on_ready is None:
            return self.autocomplete_provider.get_completions(**arguments)

        self.cancel_autocomplete()
        local = self.autocomplete_provider.get_completions(**arguments, runtime_only=True)
        if local is None:
            return []
        if local:
            return local

        current_line = text.split('\n')[line - 1][:column] if text else ''
        prefix = re.search(r'\b([A-Za-z_]\w*)$', current_line)
        live_names = []
        in_quoted_key = AutocompleteProvider.is_in_quoted_dict_key(text, line, column)
        if (
            prefix
            and not in_quoted_key
            and not re.search(r'\.\w*$', current_line)
            and not current_line.lstrip().startswith(('import ', 'from '))
        ):
            prefix = prefix.group(1)
            for name, value in (namespace or {}).items():
                if not isinstance(name, str):
                    continue
                letters = iter(name.lower())
                matches = all(char in letters for char in prefix.lower()) if fuzzy else name.startswith(prefix)
                if matches:
                    live_names.append(CompletionItem(
                        name, name[len(prefix):],
                        'class' if isinstance(value, type) else 'function' if callable(value) else 'statement',
                        prefix_length=len(prefix),
                        docstring_loader=lambda obj=value: getattr(obj, '__doc__', '') or '',
                    ))
        process = getattr(self, '_autocomplete_process', None)
        if process is None:
            process = self._autocomplete_process = AutocompleteProcess(self.view)
            process.failed.connect(lambda message: self.view.out.showMessage(
                'Autocomplete: ' + message))
            QApplication.instance().aboutToQuit.connect(process.close)
        self._autocomplete_editor = edit.edit if hasattr(edit, 'edit') else edit
        auto_import = managers.autoImport.get(context, '')
        static_arguments = dict(
            text=auto_import + text,
            line=line + auto_import.count('\n'), column=column,
            fuzzy=fuzzy, prefer_single_quotes=prefer_single_quotes,
        )

        in_dcc_kwarg = (
            context in AutocompleteProvider._DOC_KWARG_CONTEXTS
            and bool(AutocompleteProvider._find_call_kwarg_context(text, line, column))
        )

        def completed(items):
            if in_dcc_kwarg:
                param_items = [
                    item for item in items
                    if item.type == 'param' or item.name.endswith('=')
                ]
                if param_items:
                    on_ready(param_items)
                    return
            live_keys = {item.name for item in live_names}
            on_ready(live_names + [item for item in items if item.name not in live_keys])

        process.submit(static_arguments, completed)
        return live_names

    def cancel_autocomplete(self, editor=None):
        process = getattr(self, '_autocomplete_process', None)
        if process is not None and (editor is None or getattr(self, '_autocomplete_editor', None) is editor):
            process.cancel()

    def request_lint(self, code):
        """
        Delegates the lint request to the model (LinterProvider).
        Updates the view with the syntax errors.
        """
        edit = self.view.tab.widget(self.view.tab.currentIndex())
        ext = self._container_extension(edit, default='.py')

        if ext != '.py':
            self.view.show_syntax_errors({})
            return

        errors = self.linter_provider.check_syntax(code)
        self.view.show_syntax_errors(errors)
