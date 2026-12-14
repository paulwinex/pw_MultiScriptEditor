import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.dcc_log import DCCLogMenuController, StreamLogCapture  # noqa: E402
from multi_script_editor.core.settings_model import SettingsModel  # noqa: E402
from multi_script_editor.managers._nuke_log import NUKE_LOG_LEVELS, NukeLogBridge  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMenu, QTextEdit  # noqa: E402
from multi_script_editor.widgets.outputWidget import outputClass  # noqa: E402


class FakeKnob:
    def __init__(self, value=False):
        self._value = value

    def value(self):
        return self._value

    def setValue(self, val):
        self._value = bool(val)


class FakeNuke:
    def __init__(self):
        self.prefs = {'echoPythonCommands': FakeKnob(False)}

    def toNode(self, name):
        if name == 'preferences':
            return self.prefs
        return None


class StreamLogCaptureTests(unittest.TestCase):
    def test_captures_stdout_and_stderr_and_restores_streams(self):
        orig_out = sys.stdout
        orig_err = sys.stderr
        captured = []
        capture = StreamLogCapture(lambda line, name: captured.append((name, line)))
        capture.start()
        try:
            print('hello stdout')
            sys.stderr.write('boom stderr\n')
        finally:
            capture.stop()

        self.assertIs(sys.stdout, orig_out)
        self.assertIs(sys.stderr, orig_err)
        self.assertIn(('stdout', 'hello stdout'), captured)
        self.assertIn(('stderr', 'boom stderr'), captured)


class NukeLogBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.output = outputClass()
        self.nuke_output = QTextEdit()
        self.fake_nuke = FakeNuke()
        self.bridge = NukeLogBridge(
            lambda: self.output,
            nuke_module=self.fake_nuke,
            widget_finder=lambda: [self.nuke_output],
            flush_interval_ms=10,
        )

    def tearDown(self):
        self.bridge.stop()
        self.nuke_output.deleteLater()
        self.output.deleteLater()
        self.app.processEvents()

    def test_captures_nuke_script_editor_document_changes_and_filters(self):
        self.bridge.set_enabled(True)
        self.nuke_output.append('nukescripts.create_read()')
        self.nuke_output.append('# Error: bad node')
        self.bridge.flush()

        text = self.output.toPlainText()
        self.assertIn('nukescripts.create_read()', text)
        self.assertIn('# Error: bad node', text)

        self.output.clear()
        self.bridge.apply_preset('errors_only')
        self.nuke_output.append('nuke.nodeCopy("x")')
        self.nuke_output.append('Traceback (most recent call last):')
        self.bridge.flush()

        text = self.output.toPlainText()
        self.assertNotIn('nuke.nodeCopy', text)
        self.assertIn('// Error: Traceback (most recent call last):', text)

    def test_always_on_capture_buffers_while_display_is_off(self):
        self.bridge.start_capture()
        self.assertTrue(self.bridge.is_capturing())
        self.assertFalse(self.bridge.is_enabled())

        self.nuke_output.append('nukescripts.create_read()')
        self.bridge.flush()
        self.assertEqual(self.output.toPlainText(), '')

        self.bridge.set_enabled(True)
        self.bridge.flush()
        self.assertIn('nukescripts.create_read()', self.output.toPlainText())

    def test_flush_initial_history_shows_nuke_startup_log_even_when_disabled(self):
        preexisting = QTextEdit()
        preexisting.setPlainText('import nuke\n# Error: Startup issue\n')
        try:
            bridge = NukeLogBridge(
                lambda: self.output,
                nuke_module=self.fake_nuke,
                widget_finder=lambda: [preexisting],
                flush_interval_ms=10,
            )
            bridge.flush_initial_history()
            text = self.output.toPlainText()
            self.assertIn('import nuke', text)
            self.assertIn('# Error: Startup issue', text)
            self.assertFalse(bridge.is_enabled())

            self.output.clear()
            preexisting.append('nukescripts.create_read()')
            bridge.flush()
            self.assertEqual(self.output.toPlainText(), '')

            bridge.set_enabled(True)
            bridge.flush()
            text = self.output.toPlainText()
            self.assertIn('nukescripts.create_read()', text)
            self.assertNotIn('# Error: Startup issue', text)
            bridge.stop()
        finally:
            preexisting.deleteLater()

    def test_broadcasts_to_all_active_outputs_and_only_new_logs_to_new_outputs(self):
        dedicated_1 = outputClass()
        discarded = outputClass()
        discarded.mark_discarded()
        outputs = [self.output, dedicated_1, discarded]

        bridge = NukeLogBridge(
            lambda: list(outputs),
            nuke_module=self.fake_nuke,
            widget_finder=lambda: [self.nuke_output],
            flush_interval_ms=10,
        )
        try:
            bridge.set_enabled(True)
            self.nuke_output.append('first_line()')
            bridge.flush()

            self.assertIn('first_line()', self.output.toPlainText())
            self.assertIn('first_line()', dedicated_1.toPlainText())
            self.assertEqual(discarded.toPlainText(), '')

            dedicated_2 = outputClass()
            outputs.append(dedicated_2)
            self.nuke_output.append('second_line()')
            bridge.flush()

            self.assertIn('second_line()', dedicated_2.toPlainText())
            self.assertNotIn('first_line()', dedicated_2.toPlainText())
        finally:
            bridge.stop()
            dedicated_1.deleteLater()
            if 'dedicated_2' in locals():
                dedicated_2.deleteLater()
            discarded.deleteLater()

    def test_echo_python_commands_sync(self):
        self.assertTrue(self.bridge.supports_echo_all())
        self.assertFalse(self.bridge.get_echo_all_commands())
        self.assertTrue(self.bridge.set_echo_all_commands(True))
        self.assertTrue(self.bridge.get_echo_all_commands())
        self.assertTrue(self.fake_nuke.prefs['echoPythonCommands'].value())

    def test_dead_widget_detaches_without_disabling_bridge(self):
        self.bridge.set_enabled(True)
        self.assertTrue(self.bridge.is_enabled())

        class DeadWidget:
            def toPlainText(self):
                raise RuntimeError('Internal C++ object already deleted.')

        self.bridge._attached_widgets[999] = {'widget': DeadWidget(), 'slot': lambda: None, 'last_len': 0}
        self.bridge._on_widget_text_changed(999, DeadWidget())
        self.assertTrue(self.bridge.is_enabled())
        self.assertNotIn(999, self.bridge._attached_widgets)

    def test_attaches_only_one_script_output_widget_to_avoid_duplicates(self):
        second_output = QTextEdit()
        try:
            bridge = NukeLogBridge(
                lambda: self.output,
                nuke_module=self.fake_nuke,
                widget_finder=lambda: [self.nuke_output, second_output],
                flush_interval_ms=10,
            )
            bridge.set_enabled(True)
            self.assertEqual(len(bridge._attached_widgets), 1)
            self.nuke_output.append('nukescripts.createNodeLocal("Blur")')
            second_output.append('nukescripts.createNodeLocal("Blur")')
            bridge.flush()
            self.assertEqual(
                self.output.toPlainText().count('nukescripts.createNodeLocal("Blur")'),
                1,
            )
            bridge.stop()
        finally:
            second_output.deleteLater()


class DCCLogMenuAndButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_menu_controller_and_output_button_label(self):
        output = outputClass()
        parent_menu = QMenu('Nuke')
        ctrl = DCCLogMenuController(
            parent_menu,
            output,
            title='Nuke Output Log',
            capture_label='Capture Nuke output',
            levels_spec=NUKE_LOG_LEVELS,
            echo_label='Echo all commands (Nuke)',
        )
        self.assertTrue(bool(ctrl.menu.menuAction().statusTip()))
        self.assertTrue(bool(ctrl.capture_act.statusTip()))
        self.assertIsNotNone(ctrl.echo_all_act)
        self.assertIn('dcc_log_settings', SettingsModel.get_defaults())

        output.deleteLater()
        parent_menu.deleteLater()
        self.app.processEvents()

    def test_initial_history_flushes_to_active_dedicated_output_on_startup(self):
        import tempfile
        from types import ModuleType, SimpleNamespace
        from unittest.mock import patch
        from multi_script_editor import managers
        from multi_script_editor.scriptEditor import scriptEditorClass

        class FakeBridge(object):
            def __init__(self, output_provider=None):
                self._provider = output_provider
                self._flushed = False
                self._enabled = True

            def set_levels(self, _levels):
                pass

            def levels(self):
                return ()

            def set_enabled(self, enabled):
                self._enabled = bool(enabled)

            def is_enabled(self):
                return self._enabled

            def stop(self):
                pass

            def flush_initial_history(self):
                if self._flushed or not self._enabled or not callable(self._provider):
                    return
                self._flushed = True
                outs = self._provider() or []
                for out in outs:
                    out.setPlainText('STARTUP_LOG_LINE')

        nuke_mod = ModuleType('nuke')
        nuke_mod.nodes = SimpleNamespace()
        nuke_mod.allNodes = lambda: []
        nuke_mod.selectedNodes = lambda: []
        nukescripts_mod = ModuleType('nukescripts')
        nukescripts_mod.panels = SimpleNamespace(registerWidgetAsPanel=lambda *a: None)

        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(maximized=False, startup_script_enabled=False, per_tab_output=True)
            settings.write_settings(data)

            with patch.dict(sys.modules, {'nuke': nuke_mod, 'nukescripts': nukescripts_mod}):
                prev_nuke_mgr = sys.modules.pop('multi_script_editor.managers._nuke', None)
                if prev_nuke_mgr is None and hasattr(managers, '_nuke'):
                    delattr(managers, '_nuke')
                try:
                    from multi_script_editor.managers import _nuke
                    # Pytest's final .py argument must not open another dedicated-output tab.
                    with patch.object(managers, 'context', 'nuke'), patch.object(sys, 'argv', ['mse-test']):
                        with patch.object(_nuke.nukeContextMenu, 'create_log_bridge', side_effect=lambda _self, provider=None, **_kw: FakeBridge(provider), autospec=True):
                            editor = scriptEditorClass(settings_dir=folder)
                            try:
                                active_out = editor.out
                                self.assertIsNot(active_out, editor.shared_out)
                                self.assertIn('STARTUP_LOG_LINE', active_out.toPlainText())
                            finally:
                                editor.saveSession = lambda *args, **kwargs: None
                                editor.close()
                                editor.deleteLater()
                                self.app.processEvents()
                finally:
                    if prev_nuke_mgr is None:
                        sys.modules.pop('multi_script_editor.managers._nuke', None)
                        if hasattr(managers, '_nuke'):
                            delattr(managers, '_nuke')
                    else:
                        sys.modules['multi_script_editor.managers._nuke'] = prev_nuke_mgr
                        setattr(managers, '_nuke', prev_nuke_mgr)


if __name__ == '__main__':
    unittest.main()
