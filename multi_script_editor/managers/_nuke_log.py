from multi_script_editor.core.dcc_log import BaseDCCLogBridge, StreamLogCapture
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QTextEdit

try:
    import nuke
except ImportError:
    nuke = None


NUKE_LOG_LEVELS = (
    (
        'script_editor',
        'Nuke Script Editor',
        'Capture echoed commands and results from Nuke Script Editor',
    ),
    ('stdout', 'Python Output (stdout)', 'Show Python stdout output'),
    ('stderr', 'Errors && Warnings (stderr)', 'Show Python stderr and error messages'),
)


def classify_nuke_line(line):
    """Classify a Nuke Script Editor output line into a priority level."""
    stripped = line.lstrip()
    if (
        stripped.startswith('# Error:')
        or stripped.startswith('Error:')
        or stripped.startswith('Traceback (most recent call last):')
    ):
        return 'stderr'
    return 'script_editor'


def format_nuke_line(line, level):
    """Ensure stderr lines carry an error prefix for consistent highlighting."""
    text = str(line).rstrip('\r\n')
    if not text.strip():
        return ''
    if level == 'stderr' and not text.lstrip().startswith(('// Error:', '# Error:')):
        return '// Error: ' + text
    return text


class NukeLogBridge(BaseDCCLogBridge):
    """Capture Nuke Script Editor output and Python stdout/stderr streams."""

    LEVELS_SPEC = NUKE_LOG_LEVELS
    WARNING_LEVEL_KEYS = frozenset(('stderr',))
    ERROR_LEVEL_KEYS = frozenset(('stderr',))

    def __init__(
        self,
        output_getter,
        parent=None,
        *,
        nuke_module=None,
        widget_finder=None,
        flush_interval_ms=50,
        max_batch_size=250,
        max_queue_size=5000,
    ):
        self._nuke = nuke_module if nuke_module is not None else nuke
        self._widget_finder = widget_finder
        self._attached_widgets = {}
        self._history_loaded = False
        self._initial_text = ''
        self._stream_capture = StreamLogCapture(
            self._on_stream_line,
            is_suppressed=lambda: self._in_callback,
        )
        super().__init__(
            output_getter,
            parent=parent,
            flush_interval_ms=flush_interval_ms,
            max_batch_size=max_batch_size,
            max_queue_size=max_queue_size,
        )

    def supports_echo_all(self):
        return self._get_echo_knob() is not None

    def _get_echo_knob(self):
        if self._nuke is None or not hasattr(self._nuke, 'toNode'):
            return None
        try:
            prefs = self._nuke.toNode('preferences')
            if prefs is not None:
                return prefs['echoPythonCommands']
        except Exception:
            return None
        return None

    def get_echo_all_commands(self):
        knob = self._get_echo_knob()
        if knob is None:
            return False
        try:
            return bool(knob.value())
        except Exception:
            return False

    def set_echo_all_commands(self, enabled):
        knob = self._get_echo_knob()
        if knob is None:
            return False
        try:
            knob.setValue(bool(enabled))
            return True
        except Exception:
            return False

    def _find_script_output_widgets(self):
        if callable(self._widget_finder):
            return list(self._widget_finder())
        widgets = []
        app = QApplication.instance()
        if app is None:
            return widgets
        for widget in app.allWidgets():
            try:
                if widget.metaObject().className() == 'Foundry::PythonUI::ScriptOutputWidget':
                    widgets.append(widget)
            except RuntimeError:
                continue
        return widgets

    def _start_capture(self):
        self._stream_capture.start()
        candidates = [
            widget
            for widget in self._find_script_output_widgets()
            if isinstance(widget, QTextEdit) or hasattr(widget, 'textChanged')
        ]
        # Nuke mirrors script editor output to every ScriptOutputWidget; attach to only one.
        selected = next(
            (widget for widget in candidates if hasattr(widget, 'isVisible') and widget.isVisible()),
            candidates[0] if candidates else None,
        )
        if selected is not None:
            key = id(selected)
            if key not in self._attached_widgets:
                try:
                    initial_text = selected.toPlainText()
                except RuntimeError:
                    return True
                self._initial_text = initial_text
                slot = lambda w=selected, k=key: self._on_widget_text_changed(k, w)
                selected.textChanged.connect(slot)
                self._attached_widgets[key] = {
                    'widget': selected,
                    'slot': slot,
                    'last_len': len(initial_text),
                }
        return True

    def _after_start_capture(self):
        if self._history_loaded:
            return
        self._history_loaded = True
        initial_text = self._initial_text
        self._initial_text = ''
        if not initial_text:
            return
        for raw_line in initial_text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
            if not raw_line.strip():
                continue
            level = classify_nuke_line(raw_line)
            formatted = format_nuke_line(raw_line, level)
            if formatted:
                self.enqueue(formatted, level=level)

    def _stop_capture(self):
        self._stream_capture.stop()
        for entry in self._attached_widgets.values():
            try:
                entry['widget'].textChanged.disconnect(entry['slot'])
            except Exception:
                pass
        self._attached_widgets.clear()

    def _on_stream_line(self, line, stream_name):
        if not self._capturing or self._in_callback:
            return
        level = 'stderr' if stream_name == 'stderr' else 'stdout'
        formatted = format_nuke_line(line, level)
        if formatted:
            self.enqueue(formatted, level=level)

    def _detach_widget(self, key):
        entry = self._attached_widgets.pop(key, None)
        if entry is not None:
            try:
                entry['widget'].textChanged.disconnect(entry['slot'])
            except Exception:
                pass

    def _on_widget_text_changed(self, key, widget):
        if not self._capturing or self._in_callback:
            return
        entry = self._attached_widgets.get(key)
        if entry is None:
            return
        try:
            text = widget.toPlainText()
        except RuntimeError:
            self._detach_widget(key)
            return
        last_len = entry['last_len']
        current_len = len(text)
        if current_len < last_len:
            entry['last_len'] = current_len
            return
        if current_len == last_len:
            return
        added_text = text[last_len:]
        entry['last_len'] = current_len
        for raw_line in added_text.split('\n'):
            if not raw_line.strip():
                continue
            level = classify_nuke_line(raw_line)
            formatted = format_nuke_line(raw_line, level)
            if formatted:
                self.enqueue(formatted, level=level)
