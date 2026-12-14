from contextlib import contextmanager
from contextvars import ContextVar

from multi_script_editor.core.dcc_log import (
    BaseDCCLogBridge,
    default_levels_from_spec,
    normalize_levels_from_spec,
)

try:
    import maya.api.OpenMaya as om
except ImportError:
    om = None

try:
    from maya import cmds, mel
except ImportError:
    cmds = None
    mel = None


MAYA_LOG_LEVELS = (
    ('history', 'Commands / History', 'Show MEL and Python commands echoed by Maya'),
    ('result', 'Results', 'Show command results returned by Maya'),
    ('info', 'Info && Display', 'Show Maya informational and general display messages'),
    ('warning', 'Warnings', 'Show Maya warning messages'),
    ('error', 'Errors', 'Show Maya error messages'),
    ('stack_trace', 'Stack traces', 'Show Maya error stack traces'),
)

_LEVEL_PREFIXES = {
    'warning': ('// Warning:', '# Warning:'),
    'error': ('// Error:', '# Error:'),
    'result': ('// Result:', '# Result:'),
    'info': ('// Info:', '# Info:'),
}

_DEFAULT_PREFIX = {
    'warning': '// Warning: ',
    'error': '// Error: ',
    'result': '// Result: ',
    'info': '// Info: ',
}

_mel_output_route = ContextVar('mel_output_route', default=None)


@contextmanager
def capture_mel_output(output_callback):
    """Route explicit MEL display output independently of the global log filters."""
    if om is None:
        yield
        return
    route = object()

    def on_output(message, message_type, client_data=None):
        if _mel_output_route.get() is not route:
            return
        level = resolve_message_level(message_type, om)
        if level == 'info':
            formatted = format_maya_message(message, level)
            if formatted:
                output_callback(formatted)

    callback_id = om.MCommandMessage.addCommandOutputCallback(on_output, None)
    token = _mel_output_route.set(route)
    try:
        yield
    finally:
        _mel_output_route.reset(token)
        om.MMessage.removeCallback(callback_id)


def default_maya_log_levels():
    """Return the default enabled state for all Maya log priority levels."""
    return default_levels_from_spec(MAYA_LOG_LEVELS)


def normalize_maya_log_levels(levels):
    """Return a sanitized dict containing boolean flags for every Maya log level."""
    return normalize_levels_from_spec(levels, MAYA_LOG_LEVELS)


def resolve_message_level(message_type, openmaya_module=None):
    """Map an OpenMaya MCommandMessage messageType enum to a normalized level key."""
    module = openmaya_module if openmaya_module is not None else om
    cmd_msg = getattr(module, 'MCommandMessage', None)
    if cmd_msg is not None:
        mapping = {
            getattr(cmd_msg, 'kHistory', None): 'history',
            getattr(cmd_msg, 'kResult', None): 'result',
            getattr(cmd_msg, 'kInfo', None): 'info',
            getattr(cmd_msg, 'kDisplay', None): 'info',
            getattr(cmd_msg, 'kWarning', None): 'warning',
            getattr(cmd_msg, 'kError', None): 'error',
            getattr(cmd_msg, 'kStackTrace', None): 'stack_trace',
        }
        mapping.pop(None, None)
        if message_type in mapping:
            return mapping[message_type]
    return 'info'


def format_maya_message(message, level):
    """Normalize line endings and ensure clear severity prefixes for Maya log lines."""
    if message is None:
        return ''
    text = str(message).replace('\r\n', '\n').replace('\r', '\n').rstrip('\n')
    if not text.strip():
        return ''
    prefixes = _LEVEL_PREFIXES.get(level)
    if prefixes:
        stripped = text.lstrip()
        if not any(stripped.startswith(prefix) for prefix in prefixes):
            return _DEFAULT_PREFIX[level] + text
    return text


def classify_history_line(line):
    """Infer the Maya log priority level from an existing Script Editor history line."""
    stripped = line.lstrip()
    if stripped.startswith(('// Error:', '# Error:')):
        return 'error'
    if stripped.startswith(('// Warning:', '# Warning:')):
        return 'warning'
    if stripped.startswith(('// Result:', '# Result:')):
        return 'result'
    if stripped.startswith(('// Info:', '# Info:')):
        return 'info'
    if stripped.startswith(('Traceback (most recent call last):', '# Traceback', '  File "')):
        return 'stack_trace'
    return 'history'


class MayaLogBridge(BaseDCCLogBridge):
    """Capture Maya MCommandMessage output and flush filtered batches to the output widget."""

    LEVELS_SPEC = MAYA_LOG_LEVELS

    def __init__(
        self,
        output_getter,
        parent=None,
        *,
        openmaya_module=None,
        cmds_module=None,
        mel_module=None,
        flush_interval_ms=50,
        max_batch_size=250,
        max_queue_size=5000,
    ):
        self._om = openmaya_module if openmaya_module is not None else om
        self._cmds = cmds_module if cmds_module is not None else cmds
        self._mel = mel_module if mel_module is not None else mel
        self._callback_id = None
        self._history_loaded = False
        super().__init__(
            output_getter,
            parent=parent,
            flush_interval_ms=flush_interval_ms,
            max_batch_size=max_batch_size,
            max_queue_size=max_queue_size,
        )

    def is_available(self):
        return bool(
            self._om is not None
            and hasattr(self._om, 'MCommandMessage')
            and hasattr(self._om.MCommandMessage, 'addCommandOutputCallback')
        )

    def supports_echo_all(self):
        return self._cmds is not None and hasattr(self._cmds, 'commandEcho')

    def _start_capture(self):
        self._callback_id = self._om.MCommandMessage.addCommandOutputCallback(
            self._on_maya_message,
            None,
        )
        return True

    def _after_start_capture(self):
        self._load_initial_history()

    def get_history_text(self):
        """Read accumulated Script Editor history from Maya's cmdScrollFieldReporter."""
        if self._cmds is None or not hasattr(self._cmds, 'cmdScrollFieldReporter'):
            return ''
        reporter = ''
        if self._mel is not None and hasattr(self._mel, 'eval'):
            try:
                reporter = self._mel.eval('string $tmp = $gCommandReporter;') or ''
            except Exception:
                reporter = ''
        if not reporter and hasattr(self._cmds, 'lsUI'):
            try:
                reporters = self._cmds.lsUI(type='cmdScrollFieldReporter') or []
                if reporters:
                    reporter = reporters[0]
            except Exception:
                reporter = ''
        if reporter:
            try:
                return self._cmds.cmdScrollFieldReporter(reporter, query=True, text=True) or ''
            except Exception:
                return ''

        # Maya lazily creates $gCommandReporter only when its Script Editor opens;
        # a temporary hidden cmdScrollFieldReporter receives the full session buffer.
        if not hasattr(self._cmds, 'window') or not hasattr(self._cmds, 'deleteUI'):
            return ''
        tmp_win = None
        try:
            tmp_win = self._cmds.window(visible=False)
            if hasattr(self._cmds, 'columnLayout'):
                self._cmds.columnLayout()
            tmp_reporter = self._cmds.cmdScrollFieldReporter(
                suppressErrors=False,
                suppressWarnings=False,
                suppressInfo=False,
                suppressResults=False,
            )
            return self._cmds.cmdScrollFieldReporter(tmp_reporter, query=True, text=True) or ''
        except Exception:
            return ''
        finally:
            if tmp_win:
                try:
                    self._cmds.deleteUI(tmp_win, window=True)
                except Exception:
                    pass

    def _load_initial_history(self):
        if self._history_loaded:
            return
        self._history_loaded = True
        history_text = self.get_history_text()
        if not history_text:
            return
        normalized = history_text.replace('\r\n', '\n').replace('\r', '\n')
        for raw_line in normalized.split('\n'):
            if not raw_line.strip():
                continue
            level = classify_history_line(raw_line)
            self.enqueue(raw_line, level=level)

    def _stop_capture(self):
        if self._callback_id is None:
            return
        callback_id = self._callback_id
        self._callback_id = None
        if self._om is not None and hasattr(self._om, 'MMessage'):
            try:
                self._om.MMessage.removeCallback(callback_id)
            except Exception:
                pass

    def get_echo_all_commands(self):
        if self._cmds is None or not hasattr(self._cmds, 'commandEcho'):
            return False
        try:
            return bool(self._cmds.commandEcho(query=True, state=True))
        except Exception:
            return False

    def set_echo_all_commands(self, enabled):
        if self._cmds is None or not hasattr(self._cmds, 'commandEcho'):
            return False
        try:
            self._cmds.commandEcho(state=bool(enabled))
            return True
        except Exception:
            return False

    def _on_maya_message(self, message, message_type, client_data=None):
        if self._in_callback or not self._capturing:
            return
        try:
            level = resolve_message_level(message_type, self._om)
            if level == 'info' and _mel_output_route.get() is not None:
                # Keep queued log lines ahead of the synchronous MEL display callback.
                with self._lock:
                    pending_seq = self._next_seq - 1
                while self._enabled and self._capturing:
                    with self._lock:
                        if self._flushed_seq >= pending_seq or not self._history:
                            break
                    self.flush()
                return
            formatted = format_maya_message(message, level)
            if formatted:
                self.enqueue(formatted, level=level)
        except Exception:
            pass
