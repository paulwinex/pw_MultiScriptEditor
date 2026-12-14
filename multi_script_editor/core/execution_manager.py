import os
import sys
import time
import traceback
from collections import deque
from threading import Event, Lock, Thread, get_ident

from multi_script_editor.vendor.Qt.QtCore import QCoreApplication, QObject, Signal


class ExecutionStopped(BaseException):
    """Stop one execution without being swallowed by ordinary exception handlers."""

    def __init__(self, execution=None):
        super().__init__()
        self.execution = execution


class StdoutProxy:
    def __init__(self, write_func, checkpoint=None):
        self.write_func = write_func
        self.checkpoint = checkpoint
        self.owner_thread = get_ident()
        self.next_events = 0
        self.pending = ''
        self.lines = deque()
        self.draining = False
        self.buffer_lock = Lock()

    def write(self, text):
        with self.buffer_lock:
            self.pending += text
            if '\n' not in text:
                return
            lines = self.pending.split('\n')
            self.pending = lines.pop()
            self.lines.extend(lines)
        self._drain(sys._getframe(1))

    def _drain(self, frame, process_events=True):
        with self.buffer_lock:
            if self.draining:
                return
            self.draining = True
        cancellation = None
        try:
            while True:
                with self.buffer_lock:
                    if not self.lines:
                        self.draining = False
                        break
                    line = self.lines.popleft()
                try:
                    self._publish(line, frame, process_events)
                except ExecutionStopped as error:
                    # Finish accepted output without recursively entering another drain.
                    if cancellation is None:
                        cancellation = error
        except BaseException:
            with self.buffer_lock:
                self.draining = False
            raise
        if cancellation is not None:
            raise cancellation

    def _publish(self, text, frame, process_events=True):
        self.write_func(text)
        if process_events and self.checkpoint is not None and get_ident() == self.owner_thread:
            now = time.monotonic()
            if now >= self.next_events:
                self.next_events = now + .03
                self.checkpoint(frame)

    def flush(self, process_events=True):
        with self.buffer_lock:
            if self.pending:
                self.lines.append(self.pending)
                self.pending = ''
        self._drain(sys._getframe(1), process_events)


class ExecutionManager(QObject):
    active_count_changed = Signal(int)

    def __init__(self):
        super().__init__()
        self._executions = []

    def request_stop(self):
        if self._executions:
            self._executions[-1]['stop'] = True

    def run_command(self, command, namespace, output_callback, close_callback):
        """
        Executes a python command within the given namespace.
        Output is redirected to output_callback.
        If a SystemExit is raised, close_callback is called.
        """
        if not command:
            return

        execution = {'stop': False}
        frames = set()
        inherited_traces = {}
        ticks = 0
        next_events = 0
        editor_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + os.sep
        monitoring = getattr(sys, 'monitoring', None)
        tool_id = None
        pulse_done = Event()
        pulse_thread = None
        owner_thread = get_ident()
        execution_code = None
        armed_code = None
        armed_frame = None
        frame_trace = None
        arm_lock = Lock()
        unwinding = set()

        def arm(code):
            nonlocal armed_code
            with arm_lock:
                if armed_code is not None:
                    monitoring.set_local_events(tool_id, armed_code, 0)
                armed_code = code
                if code is not None:
                    monitoring.set_local_events(tool_id, code, monitoring.events.LINE | monitoring.events.JUMP)

        def arm_frame(frame):
            nonlocal armed_frame, frame_trace
            with arm_lock:
                if armed_frame is not None and armed_frame.f_trace is sample:
                    armed_frame.f_trace, armed_frame.f_trace_lines = frame_trace
                armed_frame = frame
                frame_trace = None
                if frame is not None:
                    frame_trace = (frame.f_trace, frame.f_trace_lines)
                    frame.f_trace = sample
                    frame.f_trace_lines = True

        def checkpoint(frame):
            if self._executions[-1] is not execution:
                return
            ancestor = frame
            while ancestor is not None:
                if ancestor in unwinding:
                    QCoreApplication.processEvents()
                    return
                ancestor = ancestor.f_back
            QCoreApplication.processEvents()
            stop(frame)

        def sample(frame, event, arg):
            arm_frame(None)
            if frame.f_trace is sample:
                frame.f_trace = None
            if event in ('line', 'return'):
                checkpoint(frame)

        def sampled_dispatch(frame, event, arg):
            # Keep tracing enabled, but leave ordinary calls without local events.
            if frame.f_code is execution_code:
                return sample

        def stop(frame):
            if execution['stop'] and not unwinding:
                while frame is not None:
                    unwinding.add(frame)
                    if frame.f_code is execution_code:
                        break
                    frame = frame.f_back
                raise ExecutionStopped(execution)

        def qt_exception(error_type, error, tb):
            if isinstance(error, ExecutionStopped) and error.execution is execution:
                # Qt swallowed the control exception; retry after its callback unwinds.
                unwinding.clear()
                if tool_id is None:
                    sys.settrace(sampled_dispatch if sampled_tracing else trace)
                    if sampled_tracing:
                        frame = sys._getframe()
                        while frame is not None and frame.f_code is not execution_code:
                            frame = frame.f_back
                        if frame is not None:
                            arm_frame(frame)
                else:
                    arm(execution_code)
                return
            previous_excepthook(error_type, error, tb)

        def monitor(code, *args):
            if get_ident() != owner_thread:
                return
            frame = sys._getframe(1)
            if code.co_filename.startswith(editor_root):
                return
            while frame is not None and frame.f_globals is not namespace:
                frame = frame.f_back
            if frame is None:
                return
            arm(None)
            checkpoint(sys._getframe(1))

        def pulse():
            while not pulse_done.wait(.03):
                if self._executions[-1] is execution:
                    frame = sys._current_frames().get(owner_thread)
                    target = frame
                    while frame is not None:
                        if frame in unwinding:
                            break
                        if frame.f_code is execution_code:
                            if tool_id is not None:
                                arm(target.f_code)
                            elif not target.f_code.co_filename.startswith(editor_root):
                                arm_frame(target)
                            break
                        frame = frame.f_back
                    del frame, target

        def trace(frame, event, arg):
            nonlocal ticks, next_events
            if previous_trace is not None:
                inherited = previous_trace if event == 'call' else inherited_traces.get(frame)
                if inherited is not None:
                    following = inherited(frame, event, arg)
                    if event == 'return' or following is None:
                        inherited_traces.pop(frame, None)
                    else:
                        inherited_traces[frame] = following
            if event == 'call':
                if frame.f_code.co_filename.startswith(editor_root):
                    return trace if frame in inherited_traces else None
                if frame.f_globals is not namespace and frame.f_back not in frames:
                    return trace if frame in inherited_traces else None
                frames.add(frame)
            if frame not in frames:
                return trace if frame in inherited_traces else None
            if event == 'line' and self._executions[-1] is execution:
                if execution['stop']:
                    stop(frame)
                ticks += 1
                if ticks == 1 or ticks % 256 == 0:
                    if time.monotonic() >= next_events:
                        QCoreApplication.processEvents()
                        next_events = time.monotonic() + .03
                    if execution['stop']:
                        stop(frame)
            elif event == 'return':
                frames.discard(frame)
            return trace

        def execute():
            nonlocal execution_code
            try:
                try:
                    code = compile(command, '<string>', 'eval')
                except SyntaxError:
                    code = None
                if code is None:
                    code = compile(command, '<string>', 'exec')
                execution_code = code
                if tool_id is not None:
                    arm(code)
                result = eval(code, namespace, namespace)
                if result is not None:
                    rendered = repr(result)
                    stdout_proxy.flush(process_events=False)
                    output_callback(rendered)
            finally:
                # Publish partial lines without dispatching Qt while unwinding.
                stdout_proxy.flush(process_events=False)

        tmp_stdout = sys.stdout
        previous_trace = sys.gettrace()
        sampled_tracing = sys.version_info < (3, 12) and (previous_trace is None or any(
            previous_trace is parent.get('sampled_trace') for parent in self._executions))
        previous_excepthook = sys.excepthook
        self._executions.append(execution)
        self.active_count_changed.emit(len(self._executions))
        stdout_proxy = StdoutProxy(output_callback, checkpoint)
        sys.stdout = stdout_proxy

        try:
            sys.excepthook = qt_exception
            if monitoring is not None:
                for candidate in range(5, -1, -1):
                    try:
                        monitoring.use_tool_id(candidate, 'Multi Script Editor Stop')
                    except ValueError:
                        continue
                    tool_id = candidate
                    break
            if tool_id is None:
                if sampled_tracing:
                    execution['sampled_trace'] = sampled_dispatch
                    sys.settrace(sampled_dispatch)
                else:
                    # Preserve an external debugger's full stream of trace events.
                    sys.settrace(trace)
            else:
                monitoring.register_callback(tool_id, monitoring.events.LINE, monitor)
                monitoring.register_callback(tool_id, monitoring.events.JUMP, monitor)
            if tool_id is not None or sampled_tracing:
                pulse_thread = Thread(target=pulse, name='MSE Stop pulse', daemon=True)
                pulse_thread.start()
            # Nested runs can start inside the trace callback's Qt event processing.
            sys.call_tracing(execute, ())
            if execution['stop']:
                raise ExecutionStopped(execution)
        except SystemExit:
            close_callback()
        except Exception as error:
            error_traceback = error.__traceback__
            while error_traceback is not None and error_traceback.tb_frame.f_code.co_filename == __file__:
                error_traceback = error_traceback.tb_next
            formatted_error = ''.join(traceback.format_exception(type(error), error, error_traceback)).rstrip()
            stdout_proxy.flush(process_events=False)
            output_callback(formatted_error)
            return False
        finally:
            pulse_done.set()
            if pulse_thread is not None:
                pulse_thread.join()
            if tool_id is not None:
                arm(None)
                monitoring.register_callback(tool_id, monitoring.events.LINE, None)
                monitoring.register_callback(tool_id, monitoring.events.JUMP, None)
                monitoring.free_tool_id(tool_id)
            elif sampled_tracing:
                arm_frame(None)
            sys.settrace(previous_trace)
            if sys.excepthook is qt_exception:
                sys.excepthook = previous_excepthook
            try:
                stdout_proxy.flush(process_events=False)
            finally:
                sys.stdout = tmp_stdout
                frames.clear()
                inherited_traces.clear()
                unwinding.clear()
                self._executions.pop()
                self.active_count_changed.emit(len(self._executions))
        return True
