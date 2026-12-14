import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor import managers  # noqa: E402
from multi_script_editor.core.settings_model import SettingsModel  # noqa: E402
from multi_script_editor.managers import _maya_log  # noqa: E402
from multi_script_editor.managers._maya_log import (  # noqa: E402
    MAYA_LOG_LEVELS,
    MayaLogBridge,
    default_maya_log_levels,
    format_maya_message,
    normalize_maya_log_levels,
    resolve_message_level,
)
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMenu  # noqa: E402
from multi_script_editor.presenters.main_presenter import MainPresenter  # noqa: E402
from multi_script_editor.widgets.outputWidget import OutputHighlighterClass, outputClass  # noqa: E402
from multi_script_editor.widgets.pythonSyntax.extraSyntaxes import (  # noqa: E402
    BaseHighlighterClass,
    MelHighlighterClass,
)


class FakeMCommandMessage:
    kDisplay = 0
    kInfo = 1
    kWarning = 2
    kError = 3
    kResult = 4
    kStackTrace = 5
    kHistory = 6

    def __init__(self):
        self.callbacks = {}
        self._next_id = 100

    def addCommandOutputCallback(self, func, client_data=None):
        cb_id = self._next_id
        self._next_id += 1
        self.callbacks[cb_id] = (func, client_data)
        return cb_id

    def emit(self, message, message_type):
        for func, client_data in list(self.callbacks.values()):
            func(message, message_type, client_data)


class FakeMMessage:
    def __init__(self, cmd_msg):
        self._cmd_msg = cmd_msg
        self.removed_ids = []

    def removeCallback(self, cb_id):
        self.removed_ids.append(cb_id)
        self._cmd_msg.callbacks.pop(cb_id, None)


class FakeOpenMaya:
    def __init__(self):
        self.MCommandMessage = FakeMCommandMessage()
        self.MMessage = FakeMMessage(self.MCommandMessage)


class FakeCmds:
    def __init__(self):
        self.echo_state = False

    def commandEcho(self, query=False, state=None):
        if query:
            return self.echo_state
        if state is not None:
            self.echo_state = bool(state)
        return self.echo_state


class MayaLogHelpersTests(unittest.TestCase):
    def test_default_and_normalize_levels(self):
        defaults = default_maya_log_levels()
        self.assertEqual(set(defaults.keys()), {k for k, _, _ in MAYA_LOG_LEVELS})
        self.assertTrue(all(defaults.values()))

        normalized = normalize_maya_log_levels({'history': False, 'unknown': False})
        self.assertFalse(normalized['history'])
        self.assertTrue(normalized['error'])
        self.assertNotIn('unknown', normalized)

    def test_resolve_message_level_and_formatting(self):
        fake_om = FakeOpenMaya()
        self.assertEqual(resolve_message_level(fake_om.MCommandMessage.kHistory, fake_om), 'history')
        self.assertEqual(resolve_message_level(fake_om.MCommandMessage.kWarning, fake_om), 'warning')
        self.assertEqual(resolve_message_level(fake_om.MCommandMessage.kError, fake_om), 'error')
        self.assertEqual(resolve_message_level(fake_om.MCommandMessage.kResult, fake_om), 'result')
        self.assertEqual(resolve_message_level(fake_om.MCommandMessage.kStackTrace, fake_om), 'stack_trace')

        self.assertEqual(format_maya_message('History is off\n', 'warning'), '// Warning: History is off')
        self.assertEqual(format_maya_message('// Warning: Already prefixed\n', 'warning'), '// Warning: Already prefixed')
        self.assertEqual(format_maya_message('No object\n', 'error'), '// Error: No object')
        self.assertEqual(format_maya_message('polyCube;\n', 'history'), 'polyCube;')
        self.assertEqual(format_maya_message('   \n', 'info'), '')


class MayaLogBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.fake_om = FakeOpenMaya()
        self.fake_cmds = FakeCmds()
        self.output = outputClass()
        self.bridge = MayaLogBridge(
            lambda: self.output,
            openmaya_module=self.fake_om,
            cmds_module=self.fake_cmds,
            flush_interval_ms=10,
        )

    def tearDown(self):
        self.bridge.stop()
        self.output.deleteLater()
        self.app.processEvents()

    def test_explicit_mel_print_bypasses_filters_without_duplicate_log_output(self):
        commands = []

        def eval_mel(command):
            commands.append(command)
            self.fake_om.MCommandMessage.emit('printed value\n', self.fake_om.MCommandMessage.kDisplay)
            return None

        fake_maya = types.ModuleType('multi_script_editor.managers._maya')
        fake_maya.eval_mel = eval_mel
        fake_maya.capture_mel_output = _maya_log.capture_mel_output
        with patch.object(managers, 'context', 'maya'), \
                patch.object(managers, '_maya', fake_maya, create=True), \
                patch.dict(sys.modules, {'multi_script_editor.managers._maya': fake_maya}), \
                patch.object(_maya_log, 'om', self.fake_om):
            self.bridge.start_capture()
            for enabled, info_enabled in ((False, True), (True, False), (True, True)):
                with self.subTest(enabled=enabled, info_enabled=info_enabled):
                    self.bridge.set_enabled(enabled)
                    self.bridge.set_level('info', info_enabled)
                    self.output.clear()
                    self.assertTrue(MainPresenter._execute_mel_command('$test', self.output.showMessage))
                    self.bridge.flush()
                    self.assertEqual(self.output.toPlainText().count('printed value'), 1)
                    self.assertEqual(len(self.fake_om.MCommandMessage.callbacks), 1)
            self.assertEqual(commands, ['print($test);'] * 3)

            self.fake_om.MCommandMessage.emit('outside execution', self.fake_om.MCommandMessage.kInfo)
            self.bridge.flush()
            self.assertIn('outside execution', self.output.toPlainText())

    def test_explicit_mel_capture_restores_outer_route_and_cleans_up_on_error(self):
        outer, inner = [], []
        with patch.object(_maya_log, 'om', self.fake_om):
            with _maya_log.capture_mel_output(outer.append):
                with self.assertRaisesRegex(RuntimeError, 'MEL failed'):
                    with _maya_log.capture_mel_output(inner.append):
                        self.fake_om.MCommandMessage.emit('inner', self.fake_om.MCommandMessage.kInfo)
                        raise RuntimeError('MEL failed')
                self.fake_om.MCommandMessage.emit('outer', self.fake_om.MCommandMessage.kDisplay)
            self.assertEqual(inner, ['// Info: inner'])
            self.assertEqual(outer, ['// Info: outer'])
            self.assertEqual(self.fake_om.MCommandMessage.callbacks, {})

    def test_explicit_mel_print_preserves_warning_order_across_batches(self):
        self.bridge._max_batch_size = 2
        self.bridge.set_enabled(True)
        messages = self.fake_om.MCommandMessage
        with patch.object(_maya_log, 'om', self.fake_om):
            with _maya_log.capture_mel_output(self.output.showMessage):
                for index in range(5):
                    messages.emit('before {}'.format(index), messages.kWarning)
                messages.emit('printed', messages.kDisplay)
                messages.emit('after', messages.kWarning)
            self.bridge.flush()
        self.assertEqual(
            self.output.toPlainText(),
            ''.join('// Warning: before {}\n'.format(index) for index in range(5))
            + '// Info: printed\n// Warning: after\n',
        )

    def test_explicit_mel_print_respects_warning_filter_and_disabled_log(self):
        messages = self.fake_om.MCommandMessage
        self.bridge.start_capture()
        for enabled, warning_enabled in ((True, False), (False, True)):
            with self.subTest(enabled=enabled, warning_enabled=warning_enabled):
                self.bridge.set_enabled(enabled)
                self.bridge.set_level('warning', warning_enabled)
                self.output.clear()
                with patch.object(_maya_log, 'om', self.fake_om):
                    with _maya_log.capture_mel_output(self.output.showMessage):
                        messages.emit('before', messages.kWarning)
                        messages.emit('printed', messages.kDisplay)
                        messages.emit('after', messages.kWarning)
                self.bridge.flush()
                self.assertEqual(self.output.toPlainText(), '// Info: printed\n')

    def test_outside_mel_capture_keeps_messages_batched(self):
        self.bridge.set_enabled(True)
        messages = self.fake_om.MCommandMessage
        messages.emit('before', messages.kWarning)
        messages.emit('display', messages.kDisplay)
        messages.emit('after', messages.kWarning)
        self.assertEqual(self.output.toPlainText(), '')
        self.bridge.flush()
        self.assertEqual(
            self.output.toPlainText(),
            '// Warning: before\n// Info: display\n// Warning: after\n',
        )

    def test_enable_disable_and_idempotent_stop(self):
        self.assertFalse(self.bridge.is_enabled())
        self.assertFalse(self.bridge.is_capturing())
        self.assertTrue(self.bridge.set_enabled(True))
        self.assertTrue(self.bridge.is_enabled())
        self.assertTrue(self.bridge.is_capturing())
        self.assertEqual(len(self.fake_om.MCommandMessage.callbacks), 1)

        # Toggling display OFF must keep background capture active.
        self.assertFalse(self.bridge.set_enabled(False))
        self.assertFalse(self.bridge.is_enabled())
        self.assertTrue(self.bridge.is_capturing())
        self.assertEqual(len(self.fake_om.MCommandMessage.callbacks), 1)

        # Emitting while display is OFF buffers messages until display is turned ON.
        self.fake_om.MCommandMessage.emit('Buffered\n', self.fake_om.MCommandMessage.kInfo)
        self.bridge.flush()
        self.assertEqual(self.output.toPlainText(), '')

        self.bridge.set_enabled(True)
        self.bridge.flush()
        self.assertIn('// Info: Buffered', self.output.toPlainText())

        # Calling stop multiple times detaches the callback idempotently.
        self.bridge.stop()
        self.bridge.stop()
        self.assertFalse(self.bridge.is_capturing())
        self.assertEqual(len(self.fake_om.MCommandMessage.callbacks), 0)
        self.assertEqual(len(self.fake_om.MMessage.removed_ids), 1)

    def test_priority_filtering_and_presets(self):
        self.bridge.set_enabled(True)
        self.bridge.apply_preset('warnings_errors')

        self.fake_om.MCommandMessage.emit('polyCube;\n', self.fake_om.MCommandMessage.kHistory)
        self.fake_om.MCommandMessage.emit('pCube1\n', self.fake_om.MCommandMessage.kResult)
        self.fake_om.MCommandMessage.emit('Careful\n', self.fake_om.MCommandMessage.kWarning)
        self.fake_om.MCommandMessage.emit('Boom\n', self.fake_om.MCommandMessage.kError)
        self.bridge.flush()

        text = self.output.toPlainText()
        self.assertNotIn('polyCube;', text)
        self.assertNotIn('pCube1', text)
        self.assertIn('// Warning: Careful', text)
        self.assertIn('// Error: Boom', text)

        self.output.clear()
        self.bridge.apply_preset('errors_only')
        self.fake_om.MCommandMessage.emit('Warn2\n', self.fake_om.MCommandMessage.kWarning)
        self.fake_om.MCommandMessage.emit('Err2\n', self.fake_om.MCommandMessage.kError)
        self.bridge.flush()

        text = self.output.toPlainText()
        self.assertNotIn('Warn2', text)
        self.assertIn('// Error: Err2', text)

    def test_reentrancy_guard_blocks_nested_maya_callbacks(self):
        self.bridge.set_enabled(True)
        original_show = self.output.showMessages

        def reentrant_show(messages):
            self.fake_om.MCommandMessage.emit('Nested\n', self.fake_om.MCommandMessage.kInfo)
            original_show(messages)

        self.output.showMessages = reentrant_show
        self.fake_om.MCommandMessage.emit('Outer\n', self.fake_om.MCommandMessage.kInfo)
        self.bridge.flush()
        self.bridge.flush()

        text = self.output.toPlainText()
        self.assertIn('// Info: Outer', text)
        self.assertNotIn('Nested', text)

    def test_echo_all_commands_sync(self):
        self.assertFalse(self.bridge.get_echo_all_commands())
        self.assertTrue(self.bridge.set_echo_all_commands(True))
        self.assertTrue(self.bridge.get_echo_all_commands())
        self.assertTrue(self.fake_cmds.echo_state)

    def test_deleted_cpp_object_detaches_callback_without_raising(self):
        self.bridge.set_enabled(True)
        self.assertEqual(len(self.fake_om.MCommandMessage.callbacks), 1)

        class DeletedSignal:
            def emit(self):
                raise RuntimeError('Internal C++ object (MayaLogBridge) already deleted.')

        self.bridge._pending_flush = DeletedSignal()
        self.fake_om.MCommandMessage.emit('Trigger\n', self.fake_om.MCommandMessage.kInfo)

        self.assertFalse(self.bridge.is_enabled())
        self.assertEqual(len(self.fake_om.MCommandMessage.callbacks), 0)
        self.assertEqual(len(self.fake_om.MMessage.removed_ids), 1)

    def test_initial_history_loaded_once_from_command_reporter(self):
        class FakeMel:
            def eval(self, expr):
                return 'commandReporter1'

        class HistoryCmds(FakeCmds):
            def cmdScrollFieldReporter(self, name, query=False, text=False):
                if name == 'commandReporter1' and query and text:
                    return 'polyCube;\n// Result: pCube1 //\n// Warning: Old warn\n'
                return ''

        bridge = MayaLogBridge(
            lambda: self.output,
            openmaya_module=self.fake_om,
            cmds_module=HistoryCmds(),
            mel_module=FakeMel(),
            flush_interval_ms=10,
        )
        bridge.set_levels({'history': False, 'result': True, 'info': True, 'warning': True, 'error': True, 'stack_trace': True})
        bridge.set_enabled(True)
        bridge.flush()

        text = self.output.toPlainText()
        self.assertNotIn('polyCube;', text)
        self.assertIn('// Result: pCube1 //', text)
        self.assertIn('// Warning: Old warn', text)

        # Toggling off and back on must not duplicate the initial history.
        self.output.clear()
        bridge.set_enabled(False)
        bridge.set_enabled(True)
        bridge.flush()
        self.assertEqual(self.output.toPlainText(), '')
        bridge.stop()

    def test_initial_history_falls_back_to_temp_reporter_when_script_editor_closed(self):
        class EmptyMel:
            def eval(self, expr):
                return ''

        class TempReporterCmds(FakeCmds):
            def __init__(self):
                super().__init__()
                self.deleted_windows = []

            def lsUI(self, type=None):
                return []

            def window(self, visible=True):
                return 'mseTempHistoryWin'

            def columnLayout(self):
                return 'mseTempCol'

            def cmdScrollFieldReporter(self, name=None, query=False, text=False, **kwargs):
                if name is None:
                    return 'mseTempReporter'
                if name == 'mseTempReporter' and query and text:
                    return 'Maya console: Init\n// Warning: Arnold not loaded.\n'
                return ''

            def deleteUI(self, name, window=False):
                self.deleted_windows.append((name, window))

        cmds_mock = TempReporterCmds()
        bridge = MayaLogBridge(
            lambda: self.output,
            openmaya_module=self.fake_om,
            cmds_module=cmds_mock,
            mel_module=EmptyMel(),
            flush_interval_ms=10,
        )
        bridge.set_enabled(True)
        bridge.flush()

        text = self.output.toPlainText()
        self.assertIn('Maya console: Init', text)
        self.assertIn('// Warning: Arnold not loaded.', text)
        self.assertEqual(cmds_mock.deleted_windows, [('mseTempHistoryWin', True)])
        bridge.stop()

    def test_flush_initial_history_shows_startup_log_even_when_disabled(self):
        class FakeMel:
            def eval(self, expr):
                return 'commandReporter1'

        class HistoryCmds(FakeCmds):
            def cmdScrollFieldReporter(self, name, query=False, text=False):
                if name == 'commandReporter1' and query and text:
                    return 'polyCube;\n// Warning: Startup warn\n// Error: Startup err\n'
                return ''

        bridge = MayaLogBridge(
            lambda: self.output,
            openmaya_module=self.fake_om,
            cmds_module=HistoryCmds(),
            mel_module=FakeMel(),
            flush_interval_ms=10,
        )
        bridge.set_levels({'history': False, 'result': True, 'info': True, 'warning': True, 'error': True, 'stack_trace': True})
        bridge.flush_initial_history()

        text = self.output.toPlainText()
        self.assertNotIn('polyCube;', text)
        self.assertIn('// Warning: Startup warn', text)
        self.assertIn('// Error: Startup err', text)
        self.assertFalse(bridge.is_enabled())

        # Subsequent live messages while disabled must remain hidden until enabled.
        self.output.clear()
        self.fake_om.MCommandMessage.emit('Live info\n', self.fake_om.MCommandMessage.kInfo)
        bridge.flush()
        self.assertEqual(self.output.toPlainText(), '')

        bridge.set_enabled(True)
        bridge.flush()
        text = self.output.toPlainText()
        self.assertIn('// Info: Live info', text)
        self.assertNotIn('Startup warn', text)
        bridge.stop()


class OutputWidgetMayaLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.output = outputClass()

    def tearDown(self):
        self.output.deleteLater()
        self.app.processEvents()

    def test_output_uses_maya_aware_highlighter_and_batch_show_messages(self):
        self.assertTrue(issubclass(MelHighlighterClass, BaseHighlighterClass))
        self.assertIsInstance(self.output.hgl, OutputHighlighterClass)
        self.output.showMessages(['// Info: Ready', '// Warning: Check', '// Error: Failed', 'select -cl $gMainPane;'])
        self.assertEqual(
            self.output.toPlainText(),
            '// Info: Ready\n// Warning: Check\n// Error: Failed\nselect -cl $gMainPane;\n',
        )
        mel_block = self.output.document().findBlockByNumber(3)
        formats = mel_block.layout().formats()
        self.assertTrue(any(r.start == 0 and r.length == 6 for r in formats))
        self.assertTrue(any(r.start == 7 and r.length == 3 for r in formats))
        self.assertTrue(any(r.start == 11 and r.length == 10 for r in formats))

    def test_settings_model_defaults_include_maya_log(self):
        defaults = SettingsModel.get_defaults()
        self.assertIn('maya_log_enabled', defaults)
        self.assertTrue(defaults['maya_log_enabled'])
        self.assertEqual(defaults['maya_log_levels'], default_maya_log_levels())

    def test_mel_language_spec_and_execution_routing(self):
        from multi_script_editor.core.language_registry import get_language_spec
        from multi_script_editor.presenters.main_presenter import MainPresenter
        from multi_script_editor.widgets.inputWidget import inputClass

        spec = get_language_spec('.mel')
        self.assertIsNotNone(spec)
        self.assertEqual(spec.highlighter_name, 'MelHighlighterClass')
        self.assertEqual(spec.comment_prefix, '//')
        self.assertTrue(spec.executable)
        self.assertIn('MelHighlighterClass', inputClass._HIGHLIGHTER_CLASSES)

        errors = []
        self.assertFalse(MainPresenter._execute_mel_command('polyCube;', errors.append))
        self.assertTrue(errors and 'only available inside Maya' in errors[0])

    def test_output_highlighter_treats_mel_banner_comments_as_comment_without_multiline_state(self):
        self.output.showMessage('// #1 · New MEL Tab 1 · Start 10:00:00 """')
        block = self.output.document().findBlockByNumber(0)
        self.assertEqual(block.userState(), 0)
        formats = block.layout().formats()
        comment_fg = self.output.hgl.comment_format.foreground().color()
        self.assertTrue(
            any(r.start == 0 and r.format.foreground().color() == comment_fg for r in formats)
        )


if __name__ == '__main__':
    unittest.main()
