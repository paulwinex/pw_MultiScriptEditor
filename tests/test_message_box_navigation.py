import os
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from multi_script_editor.vendor.Qt.QtCore import QEvent, QObject, Qt
from multi_script_editor.vendor.Qt.QtGui import QKeyEvent
from multi_script_editor.vendor.Qt.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QMessageBox,
    QVBoxLayout,
)
from multi_script_editor.widgets.explorerWidget import ExplorerWidget
from multi_script_editor.widgets.message_box_utils import (
    enable_message_box_keyboard_navigation,
)
from multi_script_editor.widgets.tabWidget import tabWidgetClass


class _HostSwallowingFilter(QObject):
    """Simulates a DCC host (such as Maya) swallowing navigation keys at app level."""

    def __init__(self):
        super(_HostSwallowingFilter, self).__init__()
        self.swallowed_keys = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() in (
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Tab,
            Qt.Key_Backtab,
        ):
            self.swallowed_keys.append(event.key())
            event.accept()
            return True
        return False


class _FakeMessageBox(QDialog):
    """QDialog with QMessageBox-compatible button API safe under PySide2 offscreen."""

    def __init__(self, ignore_close=False):
        super(_FakeMessageBox, self).__init__()
        self._ignore_close = ignore_close
        self._default_button = None
        layout = QVBoxLayout(self)
        self._button_box = QDialogButtonBox(self)
        layout.addWidget(self._button_box)

    def addButton(self, text, role):
        return self._button_box.addButton(text, role)

    def buttons(self):
        return self._button_box.buttons()

    def defaultButton(self):
        return self._default_button

    def setDefaultButton(self, button):
        self._default_button = button

    def closeEvent(self, event):
        if self._ignore_close:
            event.ignore()
            return
        super(_FakeMessageBox, self).closeEvent(event)


class MessageBoxNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _build_yes_no_box(self):
        msg_box = _FakeMessageBox()
        yes_btn = msg_box.addButton('Yes', QDialogButtonBox.YesRole)
        no_btn = msg_box.addButton('No', QDialogButtonBox.NoRole)
        # Simulate Maya style forcing ClickFocus on dialog buttons.
        yes_btn.setFocusPolicy(Qt.ClickFocus)
        no_btn.setFocusPolicy(Qt.ClickFocus)
        msg_box.setDefaultButton(no_btn)
        return msg_box, yes_btn, no_btn

    def test_real_qmessagebox_enforces_strong_focus_and_autodefault(self):
        msg_box = QMessageBox()
        yes_btn = msg_box.addButton('Yes', QMessageBox.YesRole)
        no_btn = msg_box.addButton('No', QMessageBox.NoRole)
        yes_btn.setFocusPolicy(Qt.ClickFocus)
        no_btn.setFocusPolicy(Qt.ClickFocus)
        msg_box.setDefaultButton(no_btn)

        nav_filter = enable_message_box_keyboard_navigation(msg_box, default_button=no_btn)
        try:
            self.assertEqual(yes_btn.focusPolicy(), Qt.StrongFocus)
            self.assertEqual(no_btn.focusPolicy(), Qt.StrongFocus)
            self.assertTrue(yes_btn.autoDefault())
            self.assertTrue(no_btn.autoDefault())
            self.assertIs(msg_box._keyboard_nav_filter, nav_filter)
        finally:
            msg_box.deleteLater()
            self.app.processEvents()

    def test_enforces_strong_focus_and_navigates_with_arrows_and_tab(self):
        msg_box, yes_btn, no_btn = self._build_yes_no_box()
        enable_message_box_keyboard_navigation(msg_box, default_button=no_btn)

        self.assertEqual(yes_btn.focusPolicy(), Qt.StrongFocus)
        self.assertEqual(no_btn.focusPolicy(), Qt.StrongFocus)
        self.assertTrue(yes_btn.autoDefault())
        self.assertTrue(no_btn.autoDefault())

        msg_box.show()
        self.app.processEvents()
        try:
            self.assertIs(QApplication.focusWidget(), no_btn)

            QApplication.sendEvent(
                no_btn,
                QKeyEvent(QEvent.KeyPress, Qt.Key_Left, Qt.NoModifier),
            )
            self.app.processEvents()
            self.assertIs(QApplication.focusWidget(), yes_btn)
            self.assertIs(msg_box.defaultButton(), yes_btn)

            QApplication.sendEvent(
                yes_btn,
                QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier),
            )
            self.app.processEvents()
            self.assertIs(QApplication.focusWidget(), no_btn)
            self.assertIs(msg_box.defaultButton(), no_btn)

            QApplication.sendEvent(
                no_btn,
                QKeyEvent(QEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier),
            )
            self.app.processEvents()
            self.assertIs(QApplication.focusWidget(), yes_btn)

            QApplication.sendEvent(
                yes_btn,
                QKeyEvent(QEvent.KeyPress, Qt.Key_Backtab, Qt.ShiftModifier),
            )
            self.app.processEvents()
            self.assertIs(QApplication.focusWidget(), no_btn)
        finally:
            msg_box.close()
            msg_box.deleteLater()
            self.app.processEvents()

    def test_claims_shortcut_override_for_navigation_and_action_keys(self):
        msg_box, yes_btn, no_btn = self._build_yes_no_box()
        enable_message_box_keyboard_navigation(msg_box, default_button=no_btn)
        msg_box.show()
        self.app.processEvents()
        try:
            for key in (
                Qt.Key_Left,
                Qt.Key_Right,
                Qt.Key_Tab,
                Qt.Key_Backtab,
                Qt.Key_Return,
                Qt.Key_Enter,
                Qt.Key_Space,
                Qt.Key_Escape,
            ):
                ev = QKeyEvent(QEvent.ShortcutOverride, key, Qt.NoModifier)
                ev.ignore()
                QApplication.sendEvent(no_btn, ev)
                self.assertTrue(ev.isAccepted(), f'Expected ShortcutOverride accepted for {key}')

            ctrl_ev = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_Left, Qt.ControlModifier)
            ctrl_ev.ignore()
            QApplication.sendEvent(no_btn, ctrl_ev)
            self.assertFalse(ctrl_ev.isAccepted())
        finally:
            msg_box.close()
            msg_box.deleteLater()
            self.app.processEvents()

    def test_runs_before_host_app_event_filter_and_cleans_up_on_hide(self):
        host_filter = _HostSwallowingFilter()
        self.app.installEventFilter(host_filter)
        msg_box, yes_btn, no_btn = self._build_yes_no_box()
        nav_filter = enable_message_box_keyboard_navigation(msg_box, default_button=no_btn)

        try:
            msg_box.show()
            self.app.processEvents()
            self.assertTrue(nav_filter._app_filter_installed)

            QApplication.sendEvent(
                no_btn,
                QKeyEvent(QEvent.KeyPress, Qt.Key_Left, Qt.NoModifier),
            )
            QApplication.sendEvent(
                yes_btn,
                QKeyEvent(QEvent.KeyPress, Qt.Key_Tab, Qt.NoModifier),
            )
            self.app.processEvents()

            self.assertEqual(host_filter.swallowed_keys, [])
            self.assertIs(QApplication.focusWidget(), no_btn)

            msg_box.close()
            self.app.processEvents()
            self.assertFalse(nav_filter._app_filter_installed)
        finally:
            self.app.removeEventFilter(host_filter)
            msg_box.deleteLater()
            self.app.processEvents()

    def test_ignored_close_keeps_app_filter_until_hide(self):
        msg_box = _FakeMessageBox(ignore_close=True)
        yes_btn = msg_box.addButton('Yes', QDialogButtonBox.AcceptRole)
        msg_box.addButton('Apply', QDialogButtonBox.ApplyRole)
        nav_filter = enable_message_box_keyboard_navigation(msg_box, default_button=yes_btn)
        msg_box.show()
        self.app.processEvents()
        try:
            self.assertTrue(nav_filter._app_filter_installed)
            msg_box.close()
            self.app.processEvents()
            self.assertTrue(msg_box.isVisible())
            self.assertTrue(nav_filter._app_filter_installed)

            msg_box.hide()
            self.app.processEvents()
            self.assertFalse(nav_filter._app_filter_installed)
        finally:
            msg_box.deleteLater()
            self.app.processEvents()

    def test_single_button_dialog_consumes_nav_keys_without_leaking_to_host(self):
        host_filter = _HostSwallowingFilter()
        self.app.installEventFilter(host_filter)
        msg_box = _FakeMessageBox()
        ok_btn = msg_box.addButton('OK', QDialogButtonBox.AcceptRole)
        enable_message_box_keyboard_navigation(msg_box, default_button=ok_btn)
        msg_box.show()
        self.app.processEvents()
        try:
            for key in (Qt.Key_Left, Qt.Key_Tab):
                ev = QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier)
                ev.ignore()
                QApplication.sendEvent(ok_btn, ev)
                self.assertTrue(ev.isAccepted())
            self.assertEqual(host_filter.swallowed_keys, [])
        finally:
            self.app.removeEventFilter(host_filter)
            msg_box.close()
            msg_box.deleteLater()
            self.app.processEvents()

    def test_ctrl_w_defers_close_current_tab_and_clears_ctrl_pressed(self):
        tabs = tabWidgetClass(parent=None)
        tabs.addNewTab()
        tabs.show()
        self.app.processEvents()
        try:
            edit = tabs.current()
            edit.setFocus()
            self.app.processEvents()
            tabs._ctrl_pressed = True

            with patch.object(tabs, 'close_current_tab') as close_mock:
                QApplication.sendEvent(
                    edit,
                    QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier),
                )
                self.assertFalse(tabs._ctrl_pressed)
                close_mock.assert_not_called()
                self.app.processEvents()
                close_mock.assert_called_once_with()
        finally:
            tabs.close()
            tabs.deleteLater()
            self.app.processEvents()

    def test_explorer_show_warning_dialog_enables_keyboard_navigation(self):
        explorer = ExplorerWidget()
        try:
            captured = {}

            def fake_exec(msg_box):
                captured['msg_box'] = msg_box
                return QMessageBox.Ok

            with patch.object(explorer, '_exec_dialog', side_effect=fake_exec):
                result = explorer._show_warning_dialog('Error', 'Boom')

            self.assertEqual(result, QMessageBox.Ok)
            msg_box = captured['msg_box']
            self.assertEqual(msg_box.defaultButton(), msg_box.button(QMessageBox.Ok))
            self.assertIsNotNone(getattr(msg_box, '_keyboard_nav_filter', None))
        finally:
            explorer.close()
            explorer.deleteLater()
            self.app.processEvents()

    def test_ctrl_w_close_and_delete_later_does_not_open_dialog_or_crash(self):
        tabs = tabWidgetClass(parent=None)
        tabs.addNewTab()
        tabs.show()
        self.app.processEvents()
        edit = tabs.current()
        edit.setPlainText('unsaved_change = 1')
        edit.setFocus()
        self.app.processEvents()

        with patch.object(tabs, 'yes_no_question') as question_mock:
            QApplication.sendEvent(
                edit,
                QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier),
            )
            tabs.close()
            tabs.deleteLater()
            self.app.processEvents()
            question_mock.assert_not_called()

    def test_ctrl_w_auto_repeat_and_double_press_coalesce_single_close(self):
        tabs = tabWidgetClass(parent=None)
        tabs.addNewTab()
        tabs.show()
        self.app.processEvents()
        try:
            edit = tabs.current()
            edit.setFocus()
            self.app.processEvents()

            with patch.object(tabs, 'close_current_tab') as close_mock:
                QApplication.sendEvent(
                    edit,
                    QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier, autorep=False),
                )
                QApplication.sendEvent(
                    edit,
                    QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier, autorep=True),
                )
                QApplication.sendEvent(
                    edit,
                    QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier, autorep=False),
                )
                self.app.processEvents()
                close_mock.assert_called_once_with()
        finally:
            tabs.close()
            tabs.deleteLater()
            self.app.processEvents()

    def test_explorer_show_warning_dialog_enables_keyboard_navigation(self):
        explorer = ExplorerWidget()
        try:
            captured = {}

            def fake_exec(msg_box):
                captured['msg_box'] = msg_box
                return QMessageBox.Ok

            with patch.object(explorer, '_exec_dialog', side_effect=fake_exec):
                result = explorer._show_warning_dialog('Error', 'Boom')

            self.assertEqual(result, QMessageBox.Ok)
            msg_box = captured['msg_box']
            self.assertEqual(msg_box.defaultButton(), msg_box.button(QMessageBox.Ok))
            self.assertIsNotNone(getattr(msg_box, '_keyboard_nav_filter', None))
        finally:
            explorer.close()
            explorer.deleteLater()
            self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
