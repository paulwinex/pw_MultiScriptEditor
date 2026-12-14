import sys
from collections import deque
from threading import Lock

from multi_script_editor.vendor.Qt.QtCore import QObject, Qt, QTimer, Signal
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QMenu


def default_levels_from_spec(levels_spec):
    """Return a dict with every level key enabled by default."""
    return {key: True for key, _, _ in levels_spec}


def normalize_levels_from_spec(levels, levels_spec):
    """Return a sanitized boolean dict for all keys in levels_spec."""
    normalized = default_levels_from_spec(levels_spec)
    if isinstance(levels, dict):
        for key in normalized:
            if key in levels:
                normalized[key] = bool(levels[key])
    return normalized


class _StreamTee:
    """Wrap a standard text stream and forward written chunks to a callback."""

    def __init__(self, original, stream_name, on_chunk, is_suppressed=None):
        self._original = original
        self._stream_name = stream_name
        self._on_chunk = on_chunk
        self._is_suppressed = is_suppressed
        self._pending = ''
        self._lock = Lock()

    def write(self, text):
        if self._original is not None:
            self._original.write(text)
        if not text:
            return
        if callable(self._is_suppressed) and self._is_suppressed():
            return
        lines = []
        with self._lock:
            self._pending += str(text).replace('\r\n', '\n').replace('\r', '\n')
            if '\n' in self._pending:
                parts = self._pending.split('\n')
                self._pending = parts.pop()
                lines.extend(parts)
        for line in lines:
            if line.strip():
                self._on_chunk(line, self._stream_name)

    def flush(self):
        if self._original is not None and hasattr(self._original, 'flush'):
            self._original.flush()
        pending = ''
        with self._lock:
            if self._pending.strip():
                pending = self._pending
            self._pending = ''
        if pending and not (callable(self._is_suppressed) and self._is_suppressed()):
            self._on_chunk(pending, self._stream_name)

    def __getattr__(self, name):
        return getattr(self._original, name)


class StreamLogCapture:
    """Safely intercept sys.stdout and sys.stderr while preserving original output."""

    def __init__(self, on_line, is_suppressed=None):
        self._on_line = on_line
        self._is_suppressed = is_suppressed
        self._active = False
        self._orig_stdout = None
        self._orig_stderr = None
        self._stdout_tee = None
        self._stderr_tee = None

    def start(self):
        if self._active:
            return
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._stdout_tee = _StreamTee(
            self._orig_stdout, 'stdout', self._on_line, self._is_suppressed
        )
        self._stderr_tee = _StreamTee(
            self._orig_stderr, 'stderr', self._on_line, self._is_suppressed
        )
        sys.stdout = self._stdout_tee
        sys.stderr = self._stderr_tee
        self._active = True

    def stop(self):
        if not self._active:
            return
        if sys.stdout is self._stdout_tee:
            sys.stdout = self._orig_stdout
        if sys.stderr is self._stderr_tee:
            sys.stderr = self._orig_stderr
        self._stdout_tee = None
        self._stderr_tee = None
        self._orig_stdout = None
        self._orig_stderr = None
        self._active = False


class BaseDCCLogBridge(QObject):
    """Thread-safe, batched DCC log bridge with priority filtering."""

    enabled_changed = Signal(bool)
    levels_changed = Signal(dict)

    LEVELS_SPEC = ()
    WARNING_LEVEL_KEYS = frozenset(('warning',))
    ERROR_LEVEL_KEYS = frozenset(('error', 'stack_trace', 'stderr'))

    def __init__(
        self,
        output_getter,
        parent=None,
        *,
        flush_interval_ms=50,
        max_batch_size=250,
        max_queue_size=5000,
    ):
        super().__init__(parent)
        self._output_getter = output_getter
        self._capturing = False
        self._enabled = False
        self._initial_history_flushed = False
        self._levels = default_levels_from_spec(self.LEVELS_SPEC)
        self._history = deque(maxlen=max_queue_size)
        self._next_seq = 1
        self._flushed_seq = 0
        self._lock = Lock()
        self._in_callback = False
        self._max_batch_size = max(1, int(max_batch_size))

        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(max(10, int(flush_interval_ms)))
        self._flush_timer.timeout.connect(self.flush)
        self._pending_flush.connect(self._ensure_timer_running, Qt.QueuedConnection)

    _pending_flush = Signal()

    def is_available(self):
        return True

    def supports_echo_all(self):
        return False

    def get_echo_all_commands(self):
        return False

    def set_echo_all_commands(self, enabled):
        return False

    def _start_capture(self):
        return True

    def _after_start_capture(self):
        pass

    def _stop_capture(self):
        pass

    def is_capturing(self):
        return self._capturing

    def start_capture(self):
        """Start background log collection if available and not already capturing."""
        if self._capturing:
            return True
        if not self.is_available() or not self._start_capture():
            return False
        self._capturing = True
        self._after_start_capture()
        return True

    def is_enabled(self):
        return self._enabled

    def set_enabled(self, enabled):
        """Toggle displaying captured logs in the output panel (capture stays active)."""
        target = bool(enabled)
        if target == self._enabled:
            return self._enabled
        if target:
            if not self.start_capture():
                return False
            self._enabled = True
            self._ensure_timer_running()
            self.enabled_changed.emit(True)
            return True

        try:
            self._flush_timer.stop()
        except RuntimeError:
            pass
        self._enabled = False
        self.enabled_changed.emit(False)
        return False

    def levels(self):
        with self._lock:
            return dict(self._levels)

    def set_levels(self, levels):
        normalized = normalize_levels_from_spec(levels, self.LEVELS_SPEC)
        with self._lock:
            if self._levels == normalized:
                return
            self._levels = normalized
        self.levels_changed.emit(dict(normalized))

    def set_level(self, level, enabled):
        with self._lock:
            if level not in self._levels:
                return
            target = bool(enabled)
            if self._levels[level] == target:
                return
            self._levels[level] = target
            snapshot = dict(self._levels)
        self.levels_changed.emit(snapshot)

    def apply_preset(self, preset):
        if preset == 'all':
            self.set_levels(default_levels_from_spec(self.LEVELS_SPEC))
        elif preset == 'warnings_errors':
            allowed = self.WARNING_LEVEL_KEYS | self.ERROR_LEVEL_KEYS
            self.set_levels({key: key in allowed for key, _, _ in self.LEVELS_SPEC})
        elif preset == 'errors_only':
            self.set_levels(
                {key: key in self.ERROR_LEVEL_KEYS for key, _, _ in self.LEVELS_SPEC}
            )

    def is_level_enabled(self, level):
        with self._lock:
            return bool(self._levels.get(level, True))

    def enqueue(self, formatted_text, level='info'):
        """Store formatted text in the background buffer and schedule flush if display is ON."""
        if self._in_callback or not self._capturing or not formatted_text:
            return
        try:
            with self._lock:
                seq = self._next_seq
                self._next_seq += 1
                self._history.append((seq, level, formatted_text))
            if self._enabled:
                self._pending_flush.emit()
        except RuntimeError:
            # Qt C++ object was already deleted; detach immediately to prevent error loops.
            self._capturing = False
            self._enabled = False
            self._stop_capture()
            with self._lock:
                self._history.clear()
        except Exception:
            pass

    def _ensure_timer_running(self):
        if not self._enabled:
            return
        with self._lock:
            has_items = bool(self._history) and self._history[-1][0] > self._flushed_seq
        try:
            if has_items and not self._flush_timer.isActive():
                self._flush_timer.start()
        except RuntimeError:
            self.stop()

    def flush(self, *, force=False):
        if not self._enabled and not force:
            try:
                self._flush_timer.stop()
            except RuntimeError:
                self.stop()
            return

        batch = []
        with self._lock:
            scanned = 0
            for seq, level, text in self._history:
                if seq <= self._flushed_seq:
                    continue
                self._flushed_seq = seq
                scanned += 1
                if self._levels.get(level, True):
                    batch.append(text)
                if scanned >= self._max_batch_size:
                    break
            has_more = bool(self._history) and self._history[-1][0] > self._flushed_seq

        if not has_more:
            try:
                self._flush_timer.stop()
            except RuntimeError:
                self.stop()
        if not batch:
            return

        self._in_callback = True
        try:
            raw_targets = self._output_getter() if callable(self._output_getter) else None
            if raw_targets is None:
                return
            if isinstance(raw_targets, (list, tuple, set)):
                targets = raw_targets
            else:
                targets = (raw_targets,)
            for output in targets:
                if output is None or getattr(output, '_discarded', False):
                    continue
                if hasattr(output, 'showMessages'):
                    output.showMessages(batch)
                elif hasattr(output, 'showMessage'):
                    for line in batch:
                        output.showMessage(line)
        finally:
            self._in_callback = False

    def flush_initial_history(self):
        """Show pre-existing DCC session history once on startup, even if display is OFF."""
        if self._initial_history_flushed:
            return
        self._initial_history_flushed = True
        if not self.start_capture():
            return
        while True:
            with self._lock:
                has_pending = bool(self._history) and self._history[-1][0] > self._flushed_seq
            if not has_pending:
                break
            self.flush(force=True)

    def stop(self):
        """Idempotently stop background capture and detach any external callbacks."""
        self._stop_capture()
        self._capturing = False
        try:
            self._flush_timer.stop()
        except RuntimeError:
            pass
        with self._lock:
            self._history.clear()
        was_enabled = self._enabled
        self._enabled = False
        if was_enabled:
            try:
                self.enabled_changed.emit(False)
            except RuntimeError:
                pass


class DCCLogMenuController:
    """Build and synchronize a DCC Output Log submenu for any BaseDCCLogBridge."""

    def __init__(
        self,
        parent_menu,
        editor,
        *,
        title,
        capture_label,
        levels_spec,
        echo_label=None,
        echo_tip=None,
    ):
        self.editor = editor
        self.bridge = None
        self.menu = QMenu(title, parent_menu)
        self.menu.setTearOffEnabled(True)
        ver = getattr(editor, 'ver', '')
        self.menu.setWindowTitle(f'MSE {ver} {title}'.strip())
        self.menu.menuAction().setStatusTip(
            f'Capture and filter {title} messages in the output panel'
        )

        self.capture_act = QAction(capture_label, self.menu)
        self.capture_act.setCheckable(True)
        self.capture_act.setChecked(False)
        capture_tip = f'Toggle {title} capture into the output panel'
        self.capture_act.setStatusTip(capture_tip)
        self.capture_act.setToolTip(capture_tip)
        self.menu.addAction(self.capture_act)

        self.echo_all_act = None
        if echo_label:
            self.menu.addSeparator()
            self.echo_all_act = QAction(echo_label, self.menu)
            self.echo_all_act.setCheckable(True)
            self.echo_all_act.setChecked(False)
            tip = echo_tip or f'Toggle {echo_label}'
            self.echo_all_act.setStatusTip(tip)
            self.echo_all_act.setToolTip(tip)
            self.menu.addAction(self.echo_all_act)

        self.menu.addSeparator()

        self.show_all_act = QAction('Show all', self.menu)
        self.show_all_act.setStatusTip('Enable all log priority levels')
        self.show_all_act.setToolTip(self.show_all_act.statusTip())
        self.menu.addAction(self.show_all_act)

        self.warnings_errors_act = QAction('Warnings && errors only', self.menu)
        self.warnings_errors_act.setStatusTip('Show only warnings and errors')
        self.warnings_errors_act.setToolTip(self.warnings_errors_act.statusTip())
        self.menu.addAction(self.warnings_errors_act)

        self.errors_only_act = QAction('Errors only', self.menu)
        self.errors_only_act.setStatusTip('Show only errors and stack traces')
        self.errors_only_act.setToolTip(self.errors_only_act.statusTip())
        self.menu.addAction(self.errors_only_act)

        self.menu.addSeparator()

        self.level_actions = {}
        for key, label, tip in levels_spec:
            act = QAction(label, self.menu)
            act.setCheckable(True)
            act.setChecked(True)
            act.setStatusTip(tip)
            act.setToolTip(tip)
            self.level_actions[key] = act
            self.menu.addAction(act)

    def attach_bridge(self, bridge):
        self.bridge = bridge
        self.capture_act.toggled.connect(self._on_capture_toggled)
        if self.echo_all_act is not None:
            self.echo_all_act.toggled.connect(self._on_echo_all_toggled)
            self.menu.aboutToShow.connect(self._sync_echo_all)
        self.show_all_act.triggered.connect(lambda: self._apply_preset('all'))
        self.warnings_errors_act.triggered.connect(
            lambda: self._apply_preset('warnings_errors')
        )
        self.errors_only_act.triggered.connect(
            lambda: self._apply_preset('errors_only')
        )
        for key, act in self.level_actions.items():
            act.toggled.connect(
                lambda checked, level_key=key: self._on_level_toggled(level_key, checked)
            )
        bridge.enabled_changed.connect(self.sync_from_bridge)
        bridge.levels_changed.connect(self.sync_from_bridge)
        self.sync_from_bridge()

    def _save_settings(self):
        if hasattr(self.editor, 'saveSettings'):
            self.editor.saveSettings()

    def _on_capture_toggled(self, checked):
        if self.bridge is None:
            return
        self.bridge.set_enabled(checked)
        self._save_settings()

    def _on_echo_all_toggled(self, checked):
        if self.bridge is None:
            return
        self.bridge.set_echo_all_commands(checked)

    def _apply_preset(self, preset):
        if self.bridge is None:
            return
        self.bridge.apply_preset(preset)
        self._save_settings()

    def _on_level_toggled(self, level_key, checked):
        if self.bridge is None:
            return
        self.bridge.set_level(level_key, checked)
        self._save_settings()

    def _sync_echo_all(self):
        if self.bridge is None or self.echo_all_act is None:
            return
        blocked = self.echo_all_act.blockSignals(True)
        self.echo_all_act.setChecked(self.bridge.get_echo_all_commands())
        self.echo_all_act.blockSignals(blocked)

    def sync_from_bridge(self, *_args):
        if self.bridge is None:
            return
        blocked = self.capture_act.blockSignals(True)
        self.capture_act.setChecked(self.bridge.is_enabled())
        self.capture_act.blockSignals(blocked)

        levels = self.bridge.levels()
        for key, act in self.level_actions.items():
            was_blocked = act.blockSignals(True)
            act.setChecked(bool(levels.get(key, True)))
            act.blockSignals(was_blocked)
        self._sync_echo_all()
