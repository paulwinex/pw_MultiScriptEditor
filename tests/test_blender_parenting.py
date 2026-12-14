"""Tests for native Blender window parenting and Always on Top support."""

import ctypes
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor import managers, scriptEditor
from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.vendor.Qt.QtCore import QEvent
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QWidget


def _make_fake_bpy():
    return SimpleNamespace(
        app=SimpleNamespace(
            binary_path='',
            timers=SimpleNamespace(is_registered=lambda fn: True),
        )
    )


def _import_blender_module():
    fake_bpy = _make_fake_bpy()
    with patch.dict(sys.modules, {'bpy': fake_bpy}):
        return importlib.import_module('multi_script_editor.managers._blender')


class BlenderParentingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_platform_dispatch_win32_windows(self):
        _blender = _import_blender_module()
        dummy_window = SimpleNamespace(winId=lambda: 12345)
        with patch.object(_blender.sys, 'platform', 'win32'):
            with patch.object(_blender, '_get_qt_platform_name', return_value='windows'):
                with patch.object(_blender, '_parent_window_win32', return_value=True) as win32_mock:
                    with patch.object(_blender, '_parent_window_x11') as x11_mock:
                        result = _blender.parent_window_to_blender(dummy_window)
        self.assertTrue(result)
        win32_mock.assert_called_once_with(12345)
        x11_mock.assert_not_called()

    def test_platform_dispatch_linux_xcb(self):
        _blender = _import_blender_module()
        dummy_window = SimpleNamespace(winId=lambda: 67890)
        with patch.object(_blender.sys, 'platform', 'linux'):
            with patch.object(_blender, '_get_qt_platform_name', return_value='xcb'):
                with patch.object(_blender, '_parent_window_x11', return_value=True) as x11_mock:
                    with patch.object(_blender, '_parent_window_win32') as win32_mock:
                        result = _blender.parent_window_to_blender(dummy_window)
        self.assertTrue(result)
        x11_mock.assert_called_once_with(67890)
        win32_mock.assert_not_called()

    def test_platform_dispatch_linux_wayland_returns_false(self):
        _blender = _import_blender_module()
        dummy_window = SimpleNamespace(winId=lambda: 67890)
        with patch.object(_blender.sys, 'platform', 'linux'):
            with patch.object(_blender, '_get_qt_platform_name', return_value='wayland'):
                with patch.object(_blender, '_parent_window_x11') as x11_mock:
                    with patch.object(_blender, '_parent_window_win32') as win32_mock:
                        result = _blender.parent_window_to_blender(dummy_window)
        self.assertFalse(result)
        x11_mock.assert_not_called()
        win32_mock.assert_not_called()

    def test_platform_dispatch_darwin_returns_false(self):
        _blender = _import_blender_module()
        dummy_window = SimpleNamespace(winId=lambda: 67890)
        with patch.object(_blender.sys, 'platform', 'darwin'):
            with patch.object(_blender, '_get_qt_platform_name', return_value='cocoa'):
                result = _blender.parent_window_to_blender(dummy_window)
        self.assertFalse(result)

    def test_win32_find_blender_hwnd_filtering_and_priority(self):
        _blender = _import_blender_module()
        pid = os.getpid()
        qt_hwnd = 100
        windows = {
            qt_hwnd: (True, pid, 'Qt672QWindowIcon', 0),
            101: (False, pid, 'GHOST_WindowClass', 0),
            102: (True, pid + 1, 'GHOST_WindowClass', 0),
            103: (True, pid, 'OtherWindowClass', 0),
            104: (True, pid, 'GHOST_WindowClass', 999),  # owned
            105: (True, pid, 'GHOST_WindowClass', 0),    # top-level unowned
            106: (True, pid, 'GHOST_WindowClass', 888),  # foreground
        }

        def make_user32(fg_hwnd):
            user32 = MagicMock()

            def enum_windows(cb, lparam):
                for hwnd in windows:
                    if not cb(hwnd, lparam):
                        break
                return 1

            user32.EnumWindows.side_effect = enum_windows
            user32.IsWindowVisible.side_effect = lambda h: 1 if windows[int(h)][0] else 0

            def get_pid(h, pid_ptr):
                ctypes.cast(pid_ptr, ctypes.POINTER(ctypes.c_ulong))[0] = windows[int(h)][1]
                return 1

            user32.GetWindowThreadProcessId.side_effect = get_pid

            def get_class(h, buf, max_len):
                name = windows[int(h)][2]
                buf.value = name
                return len(name)

            user32.GetClassNameW.side_effect = get_class
            user32.GetForegroundWindow.return_value = fg_hwnd
            user32.GetWindow.side_effect = lambda h, cmd: windows[int(h)][3]
            return user32

        # Unowned top-level window (GW_OWNER == 0) beats an owned foreground window
        self.assertEqual(
            _blender._find_blender_hwnd_win32(make_user32(106), pid, qt_hwnd),
            105,
        )
        # Among unowned windows, foreground wins
        windows[107] = (True, pid, 'GHOST_WindowClass', 0)
        self.assertEqual(
            _blender._find_blender_hwnd_win32(make_user32(107), pid, qt_hwnd),
            107,
        )
        # Otherwise first unowned top-level window wins
        self.assertEqual(
            _blender._find_blender_hwnd_win32(make_user32(999), pid, qt_hwnd),
            105,
        )

    def test_win32_parent_window_uses_64bit_and_32bit_setters(self):
        _blender = _import_blender_module()
        user32 = MagicMock()

        with patch.object(_blender, '_get_user32', return_value=user32):
            with patch.object(_blender, '_find_blender_hwnd_win32', return_value=555):
                with patch.object(_blender.ctypes, 'sizeof', return_value=8):
                    self.assertTrue(_blender._parent_window_win32(100))
                    user32.SetWindowLongPtrW.assert_called_once_with(100, -8, 555)

                user32.reset_mock()
                with patch.object(_blender.ctypes, 'sizeof', return_value=4):
                    self.assertTrue(_blender._parent_window_win32(100))
                    user32.SetWindowLongW.assert_called_once_with(100, -8, 555)

    def test_get_user32_uses_private_windll_instance(self):
        _blender = _import_blender_module()
        private_user32 = MagicMock()
        with patch.object(_blender, '_USER32_DLL', None):
            with patch.object(
                _blender.ctypes, 'WinDLL', return_value=private_user32, create=True
            ) as windll_cls:
                first = _blender._get_user32()
                second = _blender._get_user32()

        self.assertIs(first, private_user32)
        self.assertIs(second, private_user32)
        windll_cls.assert_called_once_with('user32')

    def test_x11_parent_window_sets_transient_and_closes_display(self):
        _blender = _import_blender_module()
        pid = os.getpid()
        qt_xid = 200
        x11 = MagicMock()
        x11.XOpenDisplay.return_value = 0xDEAD
        x11.XDefaultRootWindow.return_value = 1

        atoms = {
            b'_NET_CLIENT_LIST': 10,
            b'_NET_ACTIVE_WINDOW': 11,
            b'_NET_WM_PID': 12,
            b'WM_TRANSIENT_FOR': 13,
        }
        x11.XInternAtom.side_effect = lambda dpy, name, only_if_exists: atoms[name]

        props = {
            (1, 10): [qt_xid, 201, 202, 203, 204],
            (1, 11): [204],
            (201, 12): [pid + 1],
            (202, 12): [pid],
            (203, 12): [pid],
            (204, 12): [pid],
            (204, 13): [202],  # transient dialog, even when active
        }

        def fake_get_prop(x11_lib, display, win_xid, atom, max_items=4096):
            return props.get((win_xid, atom), [])

        with patch.object(_blender.ctypes, 'CDLL', return_value=x11):
            with patch.object(_blender, '_get_x11_property_ulongs', side_effect=fake_get_prop):
                result = _blender._parent_window_x11(qt_xid)

        self.assertTrue(result)
        x11.XSetTransientForHint.assert_called_once_with(0xDEAD, qt_xid, 202)
        x11.XFlush.assert_called_once_with(0xDEAD)
        x11.XCloseDisplay.assert_called_once_with(0xDEAD)

    def test_x11_parent_window_closes_display_when_no_match(self):
        _blender = _import_blender_module()
        x11 = MagicMock()
        x11.XOpenDisplay.return_value = 0xBEEF

        with patch.object(_blender.ctypes, 'CDLL', return_value=x11):
            with patch.object(_blender, '_find_blender_xid_x11', return_value=0):
                result = _blender._parent_window_x11(200)

        self.assertFalse(result)
        x11.XSetTransientForHint.assert_not_called()
        x11.XCloseDisplay.assert_called_once_with(0xBEEF)

    def test_event_filter_reapplies_parenting_on_show_and_winid_change(self):
        _blender = _import_blender_module()
        widget = QWidget()
        fake_bpy = _make_fake_bpy()
        try:
            with patch.dict(sys.modules, {'bpy': fake_bpy}):
                with patch.object(_blender, 'bpy', fake_bpy):
                    with patch.object(_blender, '_blender_window', widget):
                        with patch.object(_blender, 'parent_window_to_blender', return_value=True) as parent_mock:
                            _blender.show()
                            _blender.show()
                            self.assertIsNotNone(getattr(widget, '_blender_parent_event_filter', None))
                            self.assertIs(widget._blender_parent_event_filter.parent(), widget)

                            parent_mock.reset_mock()
                            with patch.object(widget, 'isVisible', return_value=True):
                                QApplication.sendEvent(widget, QEvent(QEvent.Show))
                                self.app.processEvents()
                                QApplication.sendEvent(widget, QEvent(QEvent.WinIdChange))
                                self.app.processEvents()
                            self.assertEqual(parent_mock.call_count, 2)
                            parent_mock.assert_called_with(widget)
        finally:
            widget.close()
            widget.deleteLater()
            self.app.processEvents()

    def test_always_on_top_enabled_in_blender_context(self):
        _blender = _import_blender_module()
        with tempfile.TemporaryDirectory() as folder:
            settings = SettingsModel(settings_dir=folder)
            data = settings.read_settings()
            data.update(maximized=False, startup_script_enabled=False, always_ontop=False)
            settings.write_settings(data)

            with patch.object(managers, 'context', 'blender'):
                editor = scriptEditor.scriptEditorClass(settings_dir=folder)
                try:
                    self.assertTrue(editor.always_ontop_act.isEnabled())
                    self.assertTrue(editor.always_ontop_act.isVisible())
                    _blender._install_parent_event_filter(editor)
                    with patch.object(_blender, 'parent_window_to_blender', return_value=True) as parent_mock:
                        editor.always_ontop_act.setChecked(True)
                        editor.always_ontop()
                        self.app.processEvents()
                        self.assertGreaterEqual(parent_mock.call_count, 1)
                finally:
                    editor.close()
                    editor.saveSession = lambda *args, **kwargs: None
                    editor.deleteLater()
                    self.app.processEvents()

    def test_importing_script_editor_in_blender_context_has_no_circular_import(self):
        code = (
            "import sys, types; "
            "sys.modules['bpy'] = types.SimpleNamespace("
            "app=types.SimpleNamespace(binary_path='', timers=types.SimpleNamespace(is_registered=lambda fn: True))); "
            "from multi_script_editor import scriptEditor; "
            "assert hasattr(scriptEditor, 'create_editor_instance')"
        )
        proc = subprocess.run(
            [sys.executable, '-c', code],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)


if __name__ == '__main__':
    unittest.main()
