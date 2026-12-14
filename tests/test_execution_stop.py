"""Stop applies to the innermost execution and leaves paused scripts available."""

import os
import sys
import tempfile
import time
import unittest
from contextlib import nullcontext
from datetime import datetime
from threading import Thread, get_ident
from unittest import mock
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.execution_manager import ExecutionManager, ExecutionStopped, StdoutProxy
from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtCore import QEvent, QObject, QTimer
from multi_script_editor.vendor.Qt.QtGui import QFont
from multi_script_editor.vendor.Qt.QtWidgets import QApplication


LOOP = 'try:\n    for value in range(3000000):\n        last_value = value\nfinally:\n    cleaned = True\ncompleted = True'


class ExecutionStopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_stop_without_print_runs_finally_and_restores_stdout_and_trace(self):
        manager = ExecutionManager()
        counts = []
        manager.active_count_changed.connect(counts.append)
        namespace = {'start_stop_timer': lambda: QTimer.singleShot(10, manager.request_stop)}
        stdout = sys.stdout
        trace = sys.gettrace()
        with self.assertRaises(ExecutionStopped):
            manager.run_command(LOOP.replace('try:\n', 'try:\n    start_stop_timer()\n'),
                                namespace, lambda text: None, lambda: None)
        self.assertTrue(namespace['cleaned'])
        self.assertNotIn('completed', namespace)
        self.assertEqual(counts, [1, 0])
        self.assertIs(sys.stdout, stdout)
        self.assertIs(sys.gettrace(), trace)

    def test_stdout_checkpoints_are_throttled_without_dropping_messages(self):
        messages = []
        checkpoints = []
        proxy = StdoutProxy(messages.append, lambda frame: checkpoints.append(len(messages)))
        with mock.patch('multi_script_editor.core.execution_manager.time.monotonic', side_effect=[0., .01, .02, .03, .04]):
            for index in range(5):
                proxy.write('index {}'.format(index))
                proxy.write('\n')
        self.assertEqual(messages, ['index {}'.format(index) for index in range(5)])
        self.assertEqual(checkpoints, [1, 4])

    def test_qt_stop_during_multiline_write_preserves_lines_and_only_stops_current_run(self):
        for nested in (False, True):
            with self.subTest(nested=nested):
                manager = ExecutionManager()
                messages, outer_messages, counts, callbacks, stopped = [], [], [], [], []
                manager.active_count_changed.connect(counts.append)
                stdout, trace, hook = sys.stdout, sys.gettrace(), sys.excepthook

                def stop_from_qt():
                    callbacks.append(list(messages))
                    sys.stdout.write('UI diagnostic\n')
                    manager.request_stop()

                namespace = {'sys': sys, 'schedule': lambda: QTimer.singleShot(0, stop_from_qt)}
                code = ("try:\n    schedule(); sys.stdout.write('first\\nsecond\\n\\nthird\\n')\n"
                        "finally:\n    print('cleanup')\ncompleted = True")

                def run_inner():
                    try:
                        manager.run_command(code, namespace, messages.append, lambda: None)
                    except ExecutionStopped:
                        stopped.append('inner')

                if nested:
                    outer = {'run_inner': run_inner}
                    self.assertTrue(manager.run_command(
                        "run_inner()\nprint('outer resumed')\ncompleted = True",
                        outer, outer_messages.append, lambda: None))
                    self.assertTrue(outer['completed'])
                    self.assertEqual(outer_messages, ['outer resumed'])
                else:
                    run_inner()
                self.assertEqual(callbacks, [['first']])
                self.assertEqual(messages, ['first', 'second', '', 'third', 'UI diagnostic', 'cleanup'])
                self.assertEqual(stopped, ['inner'])
                self.assertNotIn('completed', namespace)
                self.assertEqual(counts, [1, 2, 1, 0] if nested else [1, 0])
                self.assertIs(sys.stdout, stdout)
                self.assertIs(sys.gettrace(), trace)
                self.assertIs(sys.excepthook, hook)

    def test_repeated_qt_stdout_callbacks_keep_bounded_stack_and_individual_nested_stop(self):
        for mode in ('normal', 'debugger', 'debugger_fallback'):
            with self.subTest(mode=mode):
                manager = ExecutionManager()
                messages, outer_messages, child_messages, depths, callbacks, stopped, counts = [], [], [], [], [], [], []
                manager.active_count_changed.connect(counts.append)
                stdout, trace, hook = sys.stdout, sys.gettrace(), sys.excepthook
                lines = ['line {}'.format(index) for index in range(200)]
                clock = [0.]

                def now():
                    clock[0] += .04
                    return clock[0]

                def debugger(frame, event, arg):
                    return debugger if frame.f_code.co_filename == '<string>' else None

                def observe():
                    frame, depth = sys._getframe(), 0
                    while frame is not None:
                        depth += 1
                        frame = frame.f_back
                    depths.append(depth)
                    callbacks.append(len(callbacks))
                    return callbacks[-1]

                def child():
                    namespace = {'sys': sys, 'arm': lambda: QTimer.singleShot(0, manager.request_stop)}
                    try:
                        manager.run_command("try:\n    arm(); sys.stdout.write('child first\\nchild second\\n')\n"
                                            "finally:\n    print('child cleanup')",
                                            namespace, child_messages.append, lambda: None)
                    except ExecutionStopped:
                        stopped.append('child')

                inner = {'sys': sys, 'observe': observe, 'child': child, 'request_stop': manager.request_stop,
                         'payload': '\n'.join(lines) + '\n'}
                inner['schedule'] = lambda: QTimer.singleShot(0, inner['ui_callback'])
                code = ("def ui_callback():\n    index = observe()\n"
                        "    if index == 6:\n        child()\n"
                        "    if index < 23:\n        schedule()\n"
                        "    sys.stdout.write('UI {}'.format(index))\n    sys.stdout.flush()\n"
                        "    if index == 3:\n        request_stop()\n"
                        "try:\n    schedule(); sys.stdout.write(payload)\n"
                        "finally:\n    print('cleanup')\ncompleted = True")

                def nested():
                    try:
                        manager.run_command(code, inner, messages.append, lambda: None)
                    except ExecutionStopped:
                        stopped.append('inner')

                try:
                    if mode != 'normal':
                        sys.settrace(debugger)
                    with mock.patch('multi_script_editor.core.execution_manager.time.monotonic', side_effect=now):
                        with mock.patch.object(sys, 'monitoring', None, create=True) if mode == 'debugger_fallback' else nullcontext():
                            self.assertTrue(manager.run_command("nested()\nprint('outer resumed')",
                                                                {'nested': nested}, outer_messages.append, lambda: None))
                    self.assertIs(sys.gettrace(), debugger if mode != 'normal' else trace)
                finally:
                    sys.settrace(trace)
                self.assertEqual(callbacks, list(range(24)))
                self.assertLess(max(depths) - min(depths), 20, 'Qt writes accumulated recursive drains')
                self.assertEqual(messages, lines + ['UI {}'.format(index) for index in range(24)] + ['cleanup'])
                self.assertEqual(child_messages, ['child first', 'child second', 'child cleanup'])
                self.assertEqual(outer_messages, ['outer resumed'])
                self.assertEqual(stopped, ['child', 'inner'])
                self.assertNotIn('completed', inner)
                self.assertEqual(counts, [1, 2, 3, 2, 1, 0])
                self.assertIs(sys.stdout, stdout)
                self.assertIs(sys.excepthook, hook)

    def test_qt_reentrant_tail_preserves_order_with_nested_stop_and_debugger(self):
        for mode in ('normal', 'debugger', 'debugger_fallback'):
            debug = mode != 'normal'
            for stop in (False, True):
                for flush in (False, True):
                    with self.subTest(mode=mode, stop=stop, flush=flush):
                        manager = ExecutionManager()
                        messages, outer_messages, callbacks, counts, stopped = [], [], [], [], []
                        manager.active_count_changed.connect(counts.append)
                        stdout, trace, hook = sys.stdout, sys.gettrace(), sys.excepthook

                        def debugger(frame, event, arg):
                            return debugger if frame.f_code.co_filename == '<string>' else None

                        inner = {'sys': sys, 'callbacks': callbacks, 'stop_requested': stop,
                                 'flush_requested': flush, 'request_stop': manager.request_stop}
                        inner['schedule'] = lambda: QTimer.singleShot(0, inner['ui_callback'])
                        code = ("def ui_callback():\n    callbacks.append(True)\n"
                                "    sys.stdout.write('UI ')\n"
                                "    if flush_requested:\n        sys.stdout.flush()\n"
                                "    sys.stdout.write('diagnostic\\n')\n"
                                "    if stop_requested:\n        request_stop()\n"
                                "try:\n    schedule(); sys.stdout.write('first\\nsecond\\npartial ')\n"
                                "finally:\n    print('cleanup')\ncompleted = True")

                        def nested():
                            try:
                                manager.run_command(code, inner, messages.append, lambda: None)
                            except ExecutionStopped:
                                stopped.append('inner')

                        outer = {'nested': nested}
                        try:
                            if debug:
                                sys.settrace(debugger)
                            with mock.patch.object(sys, 'monitoring', None, create=True) if mode == 'debugger_fallback' else nullcontext():
                                self.assertTrue(manager.run_command("nested()\nprint('outer resumed')",
                                                                    outer, outer_messages.append, lambda: None))
                            self.assertIs(sys.gettrace(), debugger if debug else trace)
                        finally:
                            sys.settrace(trace)
                        expected = ['first', 'second']
                        expected += ['partial UI ', 'diagnostic'] if flush else ['partial UI diagnostic']
                        self.assertEqual(messages, expected + ['cleanup'])
                        self.assertEqual(callbacks, [True])
                        self.assertEqual(stopped, ['inner'] if stop else [])
                        self.assertEqual(inner.get('completed', False), not stop)
                        self.assertEqual(outer_messages, ['outer resumed'])
                        self.assertEqual(counts, [1, 2, 1, 0])
                        self.assertIs(sys.stdout, stdout)
                        self.assertIs(sys.excepthook, hook)

    def test_multiline_drain_with_debugger_keeps_script_qt_callback_and_outer_run_alive(self):
        manager = ExecutionManager()
        messages, callbacks, stopped, counts = [], [], [], []
        manager.active_count_changed.connect(counts.append)
        original_trace = sys.gettrace()

        def debugger(frame, event, arg):
            return debugger if frame.f_code.co_filename == '<string>' else None

        def stop_from_qt():
            manager.request_stop()
            QTimer.singleShot(0, inner['ui_callback'])

        def publish(text):
            messages.append(text)
            time.sleep(.001)

        inner = {'sys': sys, 'callbacks': callbacks, 'request_stop': manager.request_stop,
                 'schedule': lambda: QTimer.singleShot(0, stop_from_qt), 'payload': 'line\n' * 100}
        code = ("def ui_callback():\n    callbacks.append(True)\n"
                "    sys.stdout.write('UI diagnostic\\n')\n    request_stop()\n"
                "try:\n    schedule(); sys.stdout.write(payload)\nfinally:\n    print('cleanup')")

        def nested():
            try:
                manager.run_command(code, inner, publish, lambda: None)
            except ExecutionStopped:
                stopped.append('inner')

        outer = {'nested': nested}
        try:
            sys.settrace(debugger)
            with mock.patch.object(sys, 'monitoring', None, create=True):
                self.assertTrue(manager.run_command('nested()\ncompleted = True', outer,
                                                    lambda text: None, lambda: None))
            self.assertIs(sys.gettrace(), debugger)
        finally:
            sys.settrace(original_trace)
        self.assertEqual(callbacks, [True])
        self.assertEqual(messages.count('line'), 100)
        self.assertEqual(messages.count('UI diagnostic'), 1)
        self.assertEqual(messages[-1], 'cleanup')
        self.assertEqual(stopped, ['inner'])
        self.assertTrue(outer['completed'])
        self.assertEqual(counts, [1, 2, 1, 0])

    def test_qt_stdout_write_during_finally_keeps_every_cleanup_line(self):
        manager = ExecutionManager()
        messages = []
        callback_counts = []
        counts = []
        manager.active_count_changed.connect(counts.append)
        stdout = sys.stdout

        def ui_write():
            callback_counts.append(len(messages))
            sys.stdout.write('UI diagnostic\n')
            sys.stdout.write('UI fragment ')
            sys.stdout.write('continued\n')

        namespace = {'QTimer': QTimer, 'ui_write': ui_write,
                     'arm_stop': lambda: QTimer.singleShot(10, manager.request_stop)}
        code = ('try:\n    arm_stop()\n    for value in range(10000000):\n        last = value\n'
                'finally:\n    QTimer.singleShot(0, ui_write)\n'
                '    for index in range(5):\n        print(f"cleanup {index}")\n    cleaned = True')
        try:
            with self.assertRaises(ExecutionStopped):
                manager.run_command(code, namespace, messages.append, lambda: None)
        finally:
            self.app.processEvents()
        self.assertEqual(callback_counts, [1])
        self.assertEqual(messages, ['cleanup 0', 'UI diagnostic', 'UI fragment continued',
                                    'cleanup 1', 'cleanup 2', 'cleanup 3', 'cleanup 4'])
        self.assertTrue(namespace['cleaned'])
        self.assertEqual(counts, [1, 0])
        self.assertIs(sys.stdout, stdout)

    def test_stdout_checkpoints_stay_on_execution_thread(self):
        checkpoints = []
        proxy = StdoutProxy(lambda text: None, lambda frame: checkpoints.append(get_ident()))
        worker = Thread(target=lambda: proxy.write('worker\n'))
        worker.start()
        worker.join()
        self.assertEqual(checkpoints, [])
        proxy.write('owner\n')
        self.assertEqual(checkpoints, [get_ident()])

    def test_stdout_preserves_fragments_blank_lines_and_explicit_flush(self):
        messages = []
        proxy = StdoutProxy(messages.append)
        with mock.patch.object(sys, 'stdout', proxy):
            print('first', 'second', sep=' / ')
            print()
            sys.stdout.write('fragment ')
            sys.stdout.write('continued\n')
            print('partial', end='', flush=True)
        self.assertEqual(messages, ['first / second', '', 'fragment continued', 'partial'])

    def test_stdout_callback_can_write_reentrantly_without_corrupting_lines(self):
        messages = []

        def publish(text):
            messages.append(text)
            if text == 'outer first':
                proxy.write('callback first\ncallback second\n')

        proxy = StdoutProxy(publish)
        proxy.write('outer first\nouter second\n')
        self.assertEqual(messages, ['outer first', 'outer second', 'callback first', 'callback second'])

    def test_partial_stdout_precedes_evaluated_result_even_when_repr_writes(self):
        class Result:
            def __repr__(self):
                sys.stdout.write('repr-tail')
                return 'Result'

        messages = []
        namespace = {'sys': sys, 'result': Result()}
        self.assertTrue(ExecutionManager().run_command('(sys.stdout.write("prefix "), result)[1]',
                                                     namespace, messages.append, lambda: None))
        self.assertEqual(messages, ['prefix repr-tail', 'Result'])

    def test_partial_stdout_is_flushed_before_error_and_after_close_callback(self):
        class LoggedError(Exception):
            def __str__(self):
                sys.stdout.write('error diagnostic')
                return 'failure'

        manager = ExecutionManager()
        messages = []
        self.assertFalse(manager.run_command('raise error()', {'error': LoggedError}, messages.append, lambda: None))
        self.assertEqual(messages[0], 'error diagnostic')
        self.assertIn('LoggedError: failure', messages[1])
        messages.clear()
        self.assertTrue(manager.run_command('raise SystemExit()', {}, messages.append,
                                            lambda: sys.stdout.write('close diagnostic')))
        self.assertEqual(messages, ['close diagnostic'])

    def test_failed_partial_stdout_flush_still_restores_execution_state(self):
        manager = ExecutionManager()
        counts = []
        manager.active_count_changed.connect(counts.append)
        stdout, trace, hook = sys.stdout, sys.gettrace(), sys.excepthook

        def failed_output(text):
            raise OSError('output failure')

        with self.assertRaises(OSError):
            manager.run_command('import sys\nsys.stdout.write("tail")', {}, failed_output, lambda: None)
        self.assertEqual(counts, [1, 0])
        self.assertIs(sys.stdout, stdout)
        self.assertIs(sys.gettrace(), trace)
        self.assertIs(sys.excepthook, hook)

    def test_partial_stdout_is_flushed_on_success_failure_exit_and_stop(self):
        cases = (
            ('success', 'pass', True),
            ('failure', 'raise ValueError("failure")', False),
            ('exit', 'raise SystemExit()', True),
            ('stop', 'try:\n    arm_stop()\n    for value in range(10000000):\n'
                     '        last = value\nfinally:\n    cleaned = True', None),
        )
        for name, code, expected in cases:
            with self.subTest(case=name):
                manager = ExecutionManager()
                messages, counts, closed = [], [], []
                manager.active_count_changed.connect(counts.append)
                namespace = {'arm_stop': lambda: QTimer.singleShot(10, manager.request_stop)}
                stdout, trace, hook = sys.stdout, sys.gettrace(), sys.excepthook
                command = 'import sys\nsys.stdout.write("tail")\n' + code
                if name == 'stop':
                    with self.assertRaises(ExecutionStopped):
                        manager.run_command(command, namespace, messages.append, lambda: closed.append(True))
                    self.assertTrue(namespace['cleaned'])
                else:
                    result = manager.run_command(command, namespace, messages.append, lambda: closed.append(True))
                    self.assertIs(result, expected)
                self.assertEqual(messages[0], 'tail')
                if name == 'failure':
                    self.assertIn('ValueError: failure', messages[1])
                else:
                    self.assertEqual(messages, ['tail'])
                self.assertEqual(closed, [True] if name == 'exit' else [])
                self.assertEqual(counts, [1, 0])
                self.assertIs(sys.stdout, stdout)
                self.assertIs(sys.gettrace(), trace)
                self.assertIs(sys.excepthook, hook)

    def test_nested_stop_keeps_qt_callback_logs_and_outer_partial_line_separate(self):
        manager = ExecutionManager()
        outer_messages, inner_messages, counts, stopped = [], [], [], []
        manager.active_count_changed.connect(counts.append)
        inner = {'QTimer': QTimer, 'ui_write': lambda: sys.stdout.write('UI diagnostic\n'),
                 'arm_stop': lambda: QTimer.singleShot(10, manager.request_stop)}

        def nested():
            code = ('try:\n    arm_stop()\n    for value in range(10000000):\n        last = value\n'
                    'finally:\n    QTimer.singleShot(0, ui_write)\n'
                    '    for index in range(5):\n        print(f"cleanup {index}")\n    cleaned = True')
            try:
                manager.run_command(code, inner, inner_messages.append, lambda: None)
            except ExecutionStopped:
                stopped.append('inner')

        outer = {'nested_run': nested}
        code = ('import sys\nsys.stdout.write("outer-prefix ")\nnested_run()\n'
                'print("outer-tail")\nouter_completed = True')
        try:
            self.assertTrue(manager.run_command(code, outer, outer_messages.append, lambda: None))
        finally:
            self.app.processEvents()
        self.assertEqual(outer_messages, ['outer-prefix outer-tail'])
        self.assertEqual(inner_messages, ['cleanup 0', 'UI diagnostic', 'cleanup 1',
                                         'cleanup 2', 'cleanup 3', 'cleanup 4'])
        self.assertEqual(stopped, ['inner'])
        self.assertTrue(inner['cleaned'])
        self.assertTrue(outer['outer_completed'])
        self.assertEqual(counts, [1, 2, 1, 0])

    def test_stop_only_inner_execution_and_resume_outer(self):
        manager = ExecutionManager()
        counts = []
        manager.active_count_changed.connect(counts.append)
        inner = {}
        outer = {}
        stopped = []

        def nested():
            QTimer.singleShot(10, manager.request_stop)
            try:
                manager.run_command(LOOP, inner, lambda text: None, lambda: None)
            except ExecutionStopped:
                stopped.append('inner')

        QTimer.singleShot(0, nested)
        self.assertTrue(manager.run_command(LOOP, outer, lambda text: None, lambda: None))
        self.assertEqual(stopped, ['inner'])
        self.assertTrue(inner['cleaned'])
        self.assertNotIn('completed', inner)
        self.assertTrue(outer['completed'])
        self.assertEqual(counts, [1, 2, 1, 0])

    def test_two_stop_requests_stop_inner_then_resumed_outer(self):
        manager = ExecutionManager()
        counts = []
        manager.active_count_changed.connect(counts.append)
        stopped = []

        def nested():
            QTimer.singleShot(10, manager.request_stop)
            try:
                manager.run_command(LOOP, {}, lambda text: None, lambda: None)
            except ExecutionStopped:
                stopped.append('inner')
            QTimer.singleShot(10, manager.request_stop)

        QTimer.singleShot(0, nested)
        try:
            manager.run_command(LOOP.replace('3000000', '10000000'), {}, lambda text: None, lambda: None)
        except ExecutionStopped:
            stopped.append('outer')
        self.assertEqual(stopped, ['inner', 'outer'])
        self.assertEqual(counts, [1, 2, 1, 0])

    def test_error_system_exit_and_idle_stop_leave_no_active_execution(self):
        manager = ExecutionManager()
        counts = []
        manager.active_count_changed.connect(counts.append)
        output = []
        closed = []
        manager.request_stop()
        self.assertFalse(manager.run_command("raise ValueError('test')", {}, output.append, lambda: None))
        self.assertIn('ValueError: test', '\n'.join(output))
        self.assertNotIn('SyntaxError', '\n'.join(output))
        self.assertNotIn('execution_manager.py', '\n'.join(output))
        self.assertTrue(manager.run_command('raise SystemExit()', {}, output.append, lambda: closed.append(True)))
        self.assertEqual(closed, [True])
        self.assertEqual(counts, [1, 0, 1, 0])
        manager.request_stop()

    def test_stop_does_not_interrupt_long_finally_cleanup_a_second_time(self):
        manager = ExecutionManager()
        namespace = {}
        QTimer.singleShot(10, manager.request_stop)
        code = ('try:\n    for value in range(10000000):\n        running = value\n'
                'finally:\n    for value in range(2000000):\n        cleanup_progress = value\n'
                '    cleaned = True')
        with self.assertRaises(ExecutionStopped):
            manager.run_command(code, namespace, lambda text: None, lambda: None)
        self.assertTrue(namespace['cleaned'])
        self.assertEqual(namespace['cleanup_progress'], 1999999)

    def test_stop_in_helper_preserves_the_callers_long_finally_cleanup(self):
        manager = ExecutionManager()

        def helper():
            for value in range(10000000):
                last = value

        namespace = {'helper': helper}
        QTimer.singleShot(10, manager.request_stop)
        code = ('try:\n    helper()\nfinally:\n'
                '    for value in range(2000000):\n        cleanup_progress = value\n'
                '    cleaned = True')
        with self.assertRaises(ExecutionStopped):
            manager.run_command(code, namespace, lambda text: None, lambda: None)
        self.assertTrue(namespace['cleaned'])
        self.assertEqual(namespace['cleanup_progress'], 1999999)

    def test_existing_trace_is_restored_after_stop(self):
        manager = ExecutionManager()
        original = sys.gettrace()
        events = []

        def local_trace(frame, event, arg):
            events.append(event)
            return local_trace

        def existing_trace(frame, event, arg):
            return local_trace if frame.f_code.co_filename == '<string>' else None

        try:
            sys.settrace(existing_trace)
            QTimer.singleShot(10, manager.request_stop)
            with self.assertRaises(ExecutionStopped):
                manager.run_command(LOOP, {}, lambda text: None, lambda: None)
            self.assertIs(sys.gettrace(), existing_trace)
            self.assertIn('line', events)
        finally:
            sys.settrace(original)

    def test_stop_swallowed_by_qt_callback_is_retried_without_losing_cleanup(self):
        manager = ExecutionManager()
        namespace = {'app': self.app, 'QTimer': QTimer}
        cleaned = []
        errors = []

        started = []

        def callback():
            started.append(True)
            try:
                manager.request_stop()
                until = time.monotonic() + 1.0
                while time.monotonic() < until:
                    pass
            finally:
                until = time.monotonic() + .08
                while time.monotonic() < until:
                    pass
                cleaned.append(True)

        namespace['callback'] = callback
        namespace['started'] = started
        code = ('QTimer.singleShot(0, callback)\n'
                'while not started:\n    app.processEvents()\n'
                'for value in range(3000000):\n    progress = value\ncompleted = True')
        with mock.patch.object(sys, 'excepthook', side_effect=lambda *args: errors.append(args)) as hook:
            with self.assertRaises(ExecutionStopped):
                manager.run_command(code, namespace, lambda text: None, lambda: None)
            self.assertIs(sys.excepthook, hook)
        self.assertEqual(errors, [])
        self.assertEqual(cleaned, [True])
        self.assertNotIn('completed', namespace)

    def test_qt_exception_hook_still_forwards_unrelated_errors(self):
        manager = ExecutionManager()
        errors = []
        messages = []
        callbacks = []
        expected_error = ValueError('unrelated Qt error')

        def callback():
            callbacks.append(True)
            raise expected_error

        with mock.patch.object(sys, 'excepthook', side_effect=lambda *args: errors.append(args)) as hook:
            namespace = {'app': self.app, 'QTimer': QTimer, 'callback': callback}
            result = manager.run_command('QTimer.singleShot(0, callback)\napp.processEvents()',
                                         namespace, messages.append, lambda: None)
            self.assertIs(sys.excepthook, hook)
        self.assertEqual(callbacks, [True])
        # Qt may forward callback errors to the hook or propagate them to processEvents().
        if errors:
            self.assertIs(result, True)
            self.assertEqual(len(errors), 1)
            self.assertIs(errors[0][0], ValueError)
            self.assertIs(errors[0][1], expected_error)
            self.assertIsNotNone(errors[0][2])
            self.assertEqual(messages, [])
        else:
            self.assertIs(result, False)
            self.assertEqual(len(messages), 1)
            self.assertTrue(messages[0].startswith('Traceback (most recent call last):\n'))
            self.assertIn('in callback\n', messages[0])
            self.assertEqual(messages[0].splitlines()[-1], 'ValueError: unrelated Qt error')
            self.assertEqual(messages[0].count('ValueError: unrelated Qt error'), 1)

        # Always verify qt_exception forwards non-stop errors to previous_excepthook
        # on both Qt5 and Qt6 (Qt6 propagates QTimer callback exceptions directly).
        forwarded = []
        direct_error = ValueError('direct hook error')
        with mock.patch.object(sys, 'excepthook', side_effect=lambda *args: forwarded.append(args)) as hook:
            namespace = {'sys': sys, 'direct_error': direct_error}
            result = manager.run_command(
                'try:\n    raise direct_error\nexcept ValueError:\n    sys.excepthook(*sys.exc_info())',
                namespace, lambda text: None, lambda: None,
            )
            self.assertIs(sys.excepthook, hook)
        self.assertIs(result, True)
        self.assertEqual(len(forwarded), 1)
        self.assertIs(forwarded[0][0], ValueError)
        self.assertIs(forwarded[0][1], direct_error)
        self.assertIsNotNone(forwarded[0][2])

    def test_qt_swallowed_stop_in_nested_run_leaves_outer_running(self):
        manager = ExecutionManager()
        counts = []
        results = []
        errors = []
        manager.active_count_changed.connect(counts.append)
        namespace = {'app': self.app, 'QTimer': QTimer}

        def callback():
            manager.request_stop()
            until = time.monotonic() + .12
            while time.monotonic() < until:
                pass

        def nested():
            code = 'QTimer.singleShot(0, callback)\napp.processEvents()\ninner_completed = True'
            try:
                manager.run_command(code, namespace, lambda text: None, lambda: None)
            except ExecutionStopped:
                results.append('inner')

        namespace['callback'] = callback
        QTimer.singleShot(0, nested)
        with mock.patch.object(sys, 'excepthook', side_effect=lambda *args: errors.append(args)):
            self.assertTrue(manager.run_command(LOOP, namespace, lambda text: None, lambda: None))
        self.assertEqual(results, ['inner'])
        self.assertEqual(counts, [1, 2, 1, 0])
        self.assertNotIn('inner_completed', namespace)
        self.assertTrue(namespace['completed'])
        self.assertEqual(errors, [])

    def test_eight_nested_executions_stop_only_innermost_and_restore_hooks(self):
        manager = ExecutionManager()
        counts = []
        results = []
        manager.active_count_changed.connect(counts.append)
        hook = sys.excepthook
        trace = sys.gettrace()

        def nested(depth):
            if depth < 8:
                QTimer.singleShot(0, lambda: nested(depth + 1))
            else:
                QTimer.singleShot(10, manager.request_stop)
            try:
                result = manager.run_command(LOOP, {}, lambda text: None, lambda: None)
            except ExecutionStopped:
                result = 'stopped'
            results.append((depth, result))

        nested(1)
        self.assertEqual(counts, list(range(1, 9)) + list(range(7, -1, -1)))
        self.assertEqual(results, [(8, 'stopped')] + [(depth, True) for depth in range(7, 0, -1)])
        self.assertIs(sys.excepthook, hook)
        self.assertIs(sys.gettrace(), trace)

    @unittest.skipIf(sys.version_info >= (3, 12), 'Legacy sampling is only used before Python 3.12')
    def test_legacy_sampling_does_not_trace_every_function_call(self):
        namespace = {}
        code = ('import sys\ntraced_calls = 0\n'
                'def work(value):\n    global traced_calls\n'
                '    if sys._getframe().f_trace is not None:\n        traced_calls += 1\n'
                '    return value + 1\n'
                'for value in range(100000):\n    result = work(value)')
        with mock.patch.object(sys, 'monitoring', None, create=True):
            self.assertTrue(ExecutionManager().run_command(code, namespace, lambda text: None, lambda: None))
        self.assertEqual(namespace['result'], 100000)
        self.assertLess(namespace['traced_calls'], 100)

    @unittest.skipIf(sys.version_info >= (3, 12), 'Legacy sampling is only used before Python 3.12')
    def test_legacy_sampling_stops_single_line_loop_and_preserves_finally(self):
        manager = ExecutionManager()
        namespace = {}
        stdout = sys.stdout
        trace = sys.gettrace()
        QTimer.singleShot(60, manager.request_stop)
        code = ('try:\n    for value in range(10000000): pass\n'
                'finally:\n    cleaned = True\ncompleted = True')
        with mock.patch.object(sys, 'monitoring', None, create=True):
            with self.assertRaises(ExecutionStopped):
                manager.run_command(code, namespace, lambda text: None, lambda: None)
        self.assertTrue(namespace['cleaned'])
        self.assertNotIn('completed', namespace)
        self.assertIs(sys.stdout, stdout)
        self.assertIs(sys.gettrace(), trace)

    @unittest.skipIf(sys.version_info >= (3, 12), 'Legacy sampling is only used before Python 3.12')
    def test_legacy_sampling_preserves_eight_nested_executions(self):
        with mock.patch.object(sys, 'monitoring', None, create=True):
            self.test_eight_nested_executions_stop_only_innermost_and_restore_hooks()

    @unittest.skipIf(sys.version_info >= (3, 12), 'Legacy sampling is only used before Python 3.12')
    def test_legacy_sampling_retries_qt_stop_only_in_nested_run(self):
        with mock.patch.object(sys, 'monitoring', None, create=True):
            self.test_qt_swallowed_stop_in_nested_run_leaves_outer_running()

    @unittest.skipIf(sys.version_info >= (3, 12), 'Legacy sampling is only used before Python 3.12')
    def test_legacy_sampling_preserves_existing_debugger_events(self):
        with mock.patch.object(sys, 'monitoring', None, create=True):
            self.test_existing_trace_is_restored_after_stop()

    @unittest.skipUnless(hasattr(sys, 'monitoring'), 'Requires Python 3.12 monitoring')
    def test_waiting_for_worker_does_not_monitor_every_worker_line(self):
        monitoring = sys.monitoring
        register = monitoring.register_callback
        worker_events = 0
        namespace = {}

        def counted_register(tool, event, callback):
            if callback is None:
                return register(tool, event, None)

            def counted(*args):
                nonlocal worker_events
                if get_ident() == namespace.get('worker_ident'):
                    worker_events += 1
                return callback(*args)

            return register(tool, event, counted)

        code = ('from threading import Thread, get_ident\n'
                'def work():\n    global worker_ident, result\n    worker_ident = get_ident()\n'
                '    result = 0\n    for value in range(4000000):\n        result += value\n'
                'worker = Thread(target=work)\nworker.start()\nworker.join()')
        with mock.patch.object(monitoring, 'register_callback', side_effect=counted_register):
            self.assertTrue(ExecutionManager().run_command(code, namespace, lambda text: None, lambda: None))
        self.assertEqual(namespace['result'], sum(range(4000000)))
        self.assertEqual(worker_events, 0)

    @unittest.skipUnless(hasattr(sys, 'monitoring'), 'Requires Python 3.12 monitoring')
    def test_monitoring_samples_events_and_releases_its_tool_after_stop(self):
        monitoring = sys.monitoring
        original_tools = [monitoring.get_tool(i) for i in range(6)]
        register = monitoring.register_callback
        events = []

        def counted_register(tool, event, callback):
            if callback is None:
                return register(tool, event, None)

            def counted(*args):
                events.append(event)
                return callback(*args)

            return register(tool, event, counted)

        manager = ExecutionManager()
        QTimer.singleShot(60, manager.request_stop)
        with mock.patch.object(monitoring, 'register_callback', side_effect=counted_register):
            with self.assertRaises(ExecutionStopped):
                manager.run_command('for value in range(10000000): pass', {}, lambda text: None, lambda: None)
        self.assertGreater(len(events), 0)
        self.assertLess(len(events), 1000)
        self.assertEqual([monitoring.get_tool(i) for i in range(6)], original_tools)

    @unittest.skipUnless(hasattr(sys, 'monitoring'), 'Requires Python 3.12 monitoring')
    def test_busy_monitoring_tools_fall_back_without_modifying_other_tools(self):
        monitoring = sys.monitoring
        reserved = []
        try:
            for tool in range(6):
                if monitoring.get_tool(tool) is None:
                    monitoring.use_tool_id(tool, 'Stop regression test')
                    reserved.append(tool)
            original_tools = [monitoring.get_tool(i) for i in range(6)]
            manager = ExecutionManager()
            QTimer.singleShot(10, manager.request_stop)
            with self.assertRaises(ExecutionStopped):
                manager.run_command(LOOP, {}, lambda text: None, lambda: None)
            self.assertEqual([monitoring.get_tool(i) for i in range(6)], original_tools)
        finally:
            for tool in reserved:
                monitoring.free_tool_id(tool)


class ExecutionStopWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)
        self.editor.clearHistory()

    def tearDown(self):
        self.editor.close()
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def execute(self, code):
        self.editor.execute_command_requested.emit(code, False)

    def test_multiline_stop_drains_all_lines_with_qt_events_and_nested_runs(self):
        self.editor.show()
        self.app.processEvents()
        output = self.editor.out
        manager = self.editor._exec_manager
        messages, outer_messages, callback_messages, counts, progress, painted, stopped = [], [], [], [], [], [], []
        manager.active_count_changed.connect(counts.append)
        line_count = 12000
        lines = ['index {}'.format(index) for index in range(line_count)]
        draining = False

        class PaintProbe(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Paint and draining and len(messages) < line_count:
                    painted.append(len(messages))
                return False

        probe = PaintProbe(output)
        output.viewport().installEventFilter(probe)
        heartbeat = QTimer()
        heartbeat.setInterval(1)

        def inspect_drain():
            if len(messages) >= line_count:
                return
            progress.append(len(messages))
            if not callback_messages:
                manager.run_command("print('callback execution')", {}, callback_messages.append, lambda: None)
            sys.stdout.write('UI diagnostic\n')
            manager.request_stop()

        heartbeat.timeout.connect(inspect_drain)

        def stop_from_qt():
            nonlocal draining
            draining = True
            manager.request_stop()
            heartbeat.start()

        def publish(text):
            if text != 'UI diagnostic':
                messages.append(text)
            output.showMessage(text)

        inner = {'sys': sys, 'payload': '\n'.join(lines) + '\n',
                 'schedule': lambda: QTimer.singleShot(0, stop_from_qt)}

        def nested():
            try:
                manager.run_command("try:\n    schedule(); sys.stdout.write(payload)\n"
                                    "finally:\n    print('cleanup')\ncompleted = True",
                                    inner, publish, lambda: None)
            except ExecutionStopped:
                stopped.append('inner')
            finally:
                heartbeat.stop()

        outer = {'nested': nested}
        stdout, trace, hook = sys.stdout, sys.gettrace(), sys.excepthook
        try:
            self.assertTrue(manager.run_command("nested()\nprint('outer resumed')\ncompleted = True",
                                                outer, outer_messages.append, lambda: None))
        finally:
            heartbeat.stop()
            output.viewport().removeEventFilter(probe)
        self.assertTrue(progress, 'Qt callbacks were blocked throughout the drain')
        self.assertTrue(all(0 < count < line_count for count in progress))
        self.assertTrue(painted, 'Output did not repaint during the drain')
        self.assertEqual(messages, lines + ['cleanup'])
        self.assertEqual([line for line in output.toPlainText().splitlines() if line != 'UI diagnostic'],
                         lines + ['cleanup'])
        self.assertEqual(callback_messages, ['callback execution'])
        self.assertEqual(outer_messages, ['outer resumed'])
        self.assertEqual(stopped, ['inner'])
        self.assertTrue(outer['completed'])
        self.assertNotIn('completed', inner)
        self.assertEqual(counts, [1, 2, 3, 2, 1, 0])
        self.assertIs(sys.stdout, stdout)
        self.assertIs(sys.gettrace(), trace)
        self.assertIs(sys.excepthook, hook)

    def test_notification_nested_run_sees_all_paused_labels_and_stops_only_itself(self):
        for separate in (False, True):
            for stop in (False, True):
                with self.subTest(separate=separate, stop=stop):
                    self.editor.clearHistory()
                    first = self.editor.out
                    second = type(first)(settings_dir=self.folder.name) if separate else first
                    selected = [first]
                    snapshots, entered = {}, []

                    def inspect(stage):
                        snapshots[stage] = [output.execution_navigation.selector.itemText(index).split(' · ')[-1]
                                            for output in (first, second)[:2 if separate else 1]
                                            for index, record in enumerate(output.executions)
                                            if record['success'] is None]

                    def from_notification(index):
                        if index == 1 - int(separate) and not entered:
                            entered.append(True)
                            self.execute("inspect_state('third')\n" +
                                         ("arm_stop(); print('third stop')" if stop else 'third_completed = True'))

                    def middle():
                        selected[0] = second
                        try:
                            self.execute("inspect_state('middle')\nmiddle_completed = True")
                        finally:
                            selected[0] = first

                    namespace = self.editor.namespace
                    namespace.pop('third_completed', None)
                    namespace.update(inspect_state=inspect, run_middle=middle,
                                     arm_stop=lambda: QTimer.singleShot(0, self.editor._exec_manager.request_stop))
                    second.execution_changed.connect(from_notification)
                    try:
                        with mock.patch.object(self.editor, 'get_execution_output', side_effect=lambda: selected[0]):
                            self.execute("run_middle()\ninspect_state('outer')\nouter_completed = True")
                        self.assertEqual(snapshots['third'], ['Paused…', 'Paused…', 'Running…'])
                        self.assertEqual(snapshots['middle'], ['Paused…', 'Running…'])
                        self.assertEqual(snapshots['outer'], ['Running…'])
                        self.assertTrue(namespace['middle_completed'])
                        self.assertTrue(namespace['outer_completed'])
                        self.assertEqual('third_completed' in namespace, not stop)
                        self.assertEqual(second.executions[-1]['success'], 'stopped' if stop else True)
                        self.assertEqual(self.editor._presenter._execution_stack, [])
                    finally:
                        second.execution_changed.disconnect(from_notification)
                        if separate:
                            second.close()
                            second.deleteLater()
                            self.app.processEvents()

    def test_nested_rows_pause_and_resume_after_completion_stop_error_and_exit(self):
        for outcome in ('complete', 'stop', 'error', 'exit'):
            with self.subTest(outcome=outcome):
                self.editor.clearHistory()
                output = self.editor.out
                snapshots, counts = {}, []
                manager = self.editor._exec_manager
                manager.active_count_changed.connect(counts.append)

                def inspect(stage):
                    nav = output.execution_navigation.selector
                    snapshots[stage] = [nav.itemText(index).split(' · ')[-1]
                                        for index, record in enumerate(output.executions)
                                        if record['success'] is None]

                endings = dict(complete='pass', error="raise ValueError('inner failure')",
                               exit='raise SystemExit()', stop="arm_stop(); print('stop checkpoint')")
                namespace = self.editor.namespace
                namespace.update(inspect_state=inspect,
                                 arm_stop=lambda: QTimer.singleShot(0, manager.request_stop))
                namespace['run_inner'] = lambda: self.execute("inspect_state('inner')\n" + endings[outcome])
                namespace['run_middle'] = lambda: self.execute(
                    "inspect_state('middle')\nrun_inner()\ninspect_state('middle resumed')")
                try:
                    with mock.patch.object(self.editor, 'close') as close:
                        self.execute("inspect_state('outer')\nrun_middle()\ninspect_state('outer resumed')")
                    self.assertEqual(close.call_count, int(outcome == 'exit'))
                finally:
                    manager.active_count_changed.disconnect(counts.append)
                self.assertEqual(snapshots, {
                    'outer': ['Running…'], 'middle': ['Paused…', 'Running…'],
                    'inner': ['Paused…', 'Paused…', 'Running…'],
                    'middle resumed': ['Paused…', 'Running…'], 'outer resumed': ['Running…']})
                self.assertEqual(counts, [1, 2, 3, 2, 1, 0])
                self.assertEqual(output.executions[2]['success'],
                                 'stopped' if outcome == 'stop' else outcome != 'error')
                self.assertEqual(self.editor._presenter._execution_stack, [])

    def test_nested_states_are_shared_across_outputs_and_restore_after_stop(self):
        first = self.editor.out
        second = type(first)(settings_dir=self.folder.name)
        selected = [first]
        snapshots = []

        def inspect():
            snapshots.append((first.execution_navigation.selector.itemText(0),
                              second.execution_navigation.selector.itemText(0)))

        def nested():
            selected[0] = second
            try:
                self.execute("inspect_state()\narm_stop(); print('inner')")
            finally:
                selected[0] = first

        self.editor.namespace.update(inspect_state=inspect, run_inner=nested,
                                     arm_stop=lambda: QTimer.singleShot(0, self.editor._exec_manager.request_stop))
        try:
            with mock.patch.object(self.editor, 'get_execution_output', side_effect=lambda: selected[0]):
                self.execute('run_inner()\ninspect_state()')
            self.assertTrue(snapshots[0][0].endswith(' · Paused…'))
            self.assertTrue(snapshots[0][1].endswith(' · Running…'))
            self.assertTrue(snapshots[1][0].endswith(' · Running…'))
            self.assertTrue(snapshots[1][1].endswith(' · Stopped'))
            self.assertEqual(self.editor._presenter._execution_stack, [])
        finally:
            second.close()
            second.deleteLater()
            self.app.processEvents()

    def test_clear_during_nested_run_does_not_restore_stale_rows(self):
        output = self.editor.out
        self.editor.namespace.update(clear_running_output=output.clear,
                                     run_after_clear=lambda: self.execute('pass'))
        self.editor.namespace['run_inner'] = lambda: self.execute(
            'clear_running_output()\nrun_after_clear()')
        self.execute('run_inner()')
        self.assertEqual(len(output.executions), 1)
        self.assertEqual(output.execution_navigation.selector.count(), 1)
        self.assertTrue(output.executions[0]['success'])
        self.assertEqual(self.editor._presenter._execution_stack, [])
        self.execute('pass')
        self.assertEqual(len(output.executions), 2)
        self.assertNotIn('Paused', output.execution_navigation.selector.currentText())

    def test_finish_execution_synchronizes_stack_and_labels_before_reentry(self):
        output = self.editor.out
        self.editor.recordExecutionTime_act.setChecked(True)
        nav = output.execution_navigation.selector
        reentered = []
        during_third = []
        on_middle_completed = []

        def on_text_changed():
            if not reentered and '#2 · ' in output.toPlainText() and 'Elapsed ' in output.toPlainText():
                reentered.append(True)
                self.execute("inspect_third()")

        def inspect_third():
            during_third.extend(
                (i, rec['success'], rec['paused'], nav.itemText(i))
                for i, rec in enumerate(output.executions)
            )

        def on_execution_changed(index):
            if index == 1 and len(output.executions) > 1 and output.executions[1]['success'] is True:
                on_middle_completed.append((
                    output.executions[0]['paused'],
                    nav.itemText(0),
                    nav.itemText(1),
                ))

        self.editor.namespace.update(
            inspect_third=inspect_third,
            run_middle=lambda: self.execute("print('middle')"),
        )
        output.textChanged.connect(on_text_changed)
        output.execution_changed.connect(on_execution_changed)
        try:
            self.execute("run_middle()\nouter_done = True")
        finally:
            output.textChanged.disconnect(on_text_changed)
            output.execution_changed.disconnect(on_execution_changed)

        self.assertEqual(reentered, [True])
        self.assertTrue(self.editor.namespace['outer_done'])
        self.assertEqual(len(during_third), 3)
        # #1 is paused, #2 is already finished (not paused, not Running), #3 is running.
        self.assertIsNone(during_third[0][1])
        self.assertTrue(during_third[0][2])
        self.assertTrue(during_third[0][3].endswith(' · Paused…'))
        self.assertTrue(during_third[1][1])
        self.assertFalse(during_third[1][2])
        self.assertNotIn('Running…', during_third[1][3])
        self.assertIn('Elapsed ', during_third[1][3])
        self.assertIsNone(during_third[2][1])
        self.assertFalse(during_third[2][2])
        self.assertTrue(during_third[2][3].endswith(' · Running…'))
        # When #2 emits completion, outer #1 is already resumed.
        self.assertTrue(on_middle_completed)
        self.assertFalse(on_middle_completed[0][0])
        self.assertTrue(on_middle_completed[0][1].endswith(' · Running…'))
        self.assertEqual(self.editor._presenter._execution_stack, [])

    def test_clear_from_pause_notification_does_not_print_a_stale_header(self):
        output = self.editor.out
        outer = output.begin_execution(None, 'Outer')
        cleared = []

        def clear_when_paused(index):
            if index == 0 and output.executions and output.executions[0]['paused']:
                cleared.append(True)
                output.clear()

        output.execution_changed.connect(clear_when_paused)
        try:
            now = datetime.now()
            inner = output.begin_execution(now, 'Inner')
            self.assertEqual(cleared, [True])
            self.assertEqual(output.toPlainText(), '')
            output.finish_execution(inner, now, .01, True)
            output.finish_execution(outer, now, .02, True)
            self.assertEqual(output.execution_navigation.selector.count(), 0)
            self.assertEqual(output._execution_stack, [])
        finally:
            output.execution_changed.disconnect(clear_when_paused)

    def test_prints_repaint_and_stop_while_large_loop_is_running(self):
        self.editor.show()
        self.app.processEvents()
        output = self.editor.out
        painted = []
        partial = []
        editor = self.editor

        class PaintProbe(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Paint and editor._exec_manager._executions:
                    if 'index 0\n' in output.toPlainText():
                        painted.append(True)
                return False

        probe = PaintProbe(output)
        output.viewport().installEventFilter(probe)

        def inspect_and_stop():
            partial.append(output.toPlainText())
            output.stop_button.click()

        self.editor.namespace['start_probe'] = lambda: QTimer.singleShot(60, inspect_and_stop)
        self.execute('try:\n    start_probe()\n    for i in range(50000):\n'
                     '        print(f"index {i}")\nfinally:\n    cleaned = True\ncompleted = True')
        output.viewport().removeEventFilter(probe)
        self.assertTrue(painted, 'No output repaint occurred while the script was running')
        self.assertEqual(len(partial), 1)
        self.assertIn('index 0\n', partial[0])
        self.assertNotIn('index 49999\n', partial[0])
        self.assertEqual(output.executions[-1]['success'], 'stopped')
        self.assertTrue(self.editor.namespace['cleaned'])
        self.assertNotIn('completed', self.editor.namespace)

    def test_cleanup_logs_repaint_without_interrupting_finally_again(self):
        self.editor.show()
        self.app.processEvents()
        output = self.editor.out
        painted = []
        editor = self.editor

        class PaintProbe(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Paint and editor._exec_manager._executions:
                    if editor.namespace.get('cleaning') and not editor.namespace.get('cleaned'):
                        painted.append(True)
                return False

        probe = PaintProbe(output)
        output.viewport().installEventFilter(probe)
        self.editor.namespace['cleaned'] = False
        self.editor.namespace['start_stop_timer'] = lambda: QTimer.singleShot(10, output.stop_button.click)
        self.execute('try:\n    start_stop_timer()\n    for i in range(3000000):\n    '
                     '    last = i\nfinally:\n    cleaning = True\n    for i in range(1000):\n'
                     '        print(f"cleanup {i}")\n    cleaned = True\ncompleted = True')
        output.viewport().removeEventFilter(probe)
        self.assertTrue(painted)
        self.assertTrue(self.editor.namespace['cleaned'])
        self.assertNotIn('completed', self.editor.namespace)
        self.assertIn('cleanup 999\n', output.toPlainText())
        self.assertEqual(output.executions[-1]['success'], 'stopped')

    def test_stop_button_cancels_current_run_and_updates_summary(self):
        output = self.editor.out
        button = output.stop_button
        states = []
        self.editor._exec_manager.active_count_changed.connect(lambda count: states.append(button.active_count))
        self.assertFalse(button.isEnabled())
        self.editor.namespace['start_stop_timer'] = lambda: QTimer.singleShot(10, button.click)
        self.execute(LOOP.replace('try:\n', 'try:\n    start_stop_timer()\n'))
        self.assertEqual(states, [1, 0])
        self.assertFalse(button.isEnabled())
        self.assertEqual(output.executions[-1]['success'], 'stopped')
        self.assertIn('Stopped', output.toPlainText())
        self.assertIn('Stopped', self.editor.output_navigation.selector.currentText())
        self.assertTrue(self.editor.namespace['cleaned'])

    def test_nested_button_stop_leaves_outer_running_and_count_correct(self):
        output = self.editor.out
        button = output.stop_button
        states = []
        self.editor._exec_manager.active_count_changed.connect(lambda count: states.append(button.active_count))

        def nested():
            QTimer.singleShot(10, button.click)
            self.execute(LOOP)

        QTimer.singleShot(0, nested)
        self.execute('for value in range(100000):\n    outer_last = value\nouter_completed = True')
        self.assertEqual(states, [1, 2, 1, 0])
        self.assertEqual([record['success'] for record in output.executions], [True, 'stopped'])
        self.assertTrue(self.editor.namespace['outer_completed'])

    def test_stop_button_keeps_output_font_and_remains_when_navigation_hidden(self):
        self.editor.show()
        self.editor.showExecutionNavigation_act.setChecked(False)
        output = self.editor.out
        output.setFont(QFont('Consolas', 16))
        self.app.processEvents()
        self.assertFalse(output.stop_button.isHidden())
        self.assertEqual(output.stop_button.font().family(), output.font().family())
        self.assertEqual(output.stop_button.font().pointSize(), output.font().pointSize())
        self.assertTrue(output.stop_button.statusTip())
        self.assertTrue(self.editor.toolBar.isAncestorOf(output.stop_button))
        actions = self.editor.toolBar.actions()
        self.assertLess(actions.index(self.editor.stopExecution_act), actions.index(self.editor.execAll_act))


if __name__ == '__main__':
    unittest.main()
