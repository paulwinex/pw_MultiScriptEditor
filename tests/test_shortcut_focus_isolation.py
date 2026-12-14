import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402
from multi_script_editor.vendor.Qt.QtCore import QEvent, Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QKeyEvent, QWindow  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import (  # noqa: E402
    QAction,
    QApplication,
    QMainWindow,
    QPlainTextEdit,
    QShortcut,
    QTabBar,
    QVBoxLayout,
    QWidget,
)


def _send_key_event(target, event_type, key, modifiers=Qt.NoModifier):
    event = QKeyEvent(event_type, key, modifiers)
    return QApplication.sendEvent(target, event)


def _quick_index_texts(tab_widget):
    texts = []
    for i in range(min(tab_widget.count(), 9)):
        btn = tab_widget.tabBar().tabButton(i, QTabBar.RightSide)
        if btn is not None:
            texts.append(getattr(btn, '_quick_index', None))
    return texts


class ShortcutFocusIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.editor = scriptEditorClass(settings_dir=self.folder.name)
        self.editor.quickTabSwitching_act.setChecked(True)
        while self.editor.tab.count() < 2:
            self.editor.tab.addNewTab()

    def tearDown(self):
        popup = getattr(self.editor, 'generic_symbol_widget', None)
        if popup is not None:
            popup.close()
            popup.deleteLater()
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def test_isolated_editor_does_not_claim_tab_management_shortcuts(self):
        isolated = scriptEditorClass(settings_dir=self.folder.name, compact=True, isolated=True)
        try:
            isolated.show()
            self.app.setActiveWindow(isolated)
            edit = isolated.tab.current()
            edit.setFocus()
            self.app.processEvents()
            with patch.object(isolated.tab, 'close_current_tab') as close_tab, \
                    patch.object(isolated, 'showOpenTabs') as open_tabs:
                for key in (Qt.Key_W, Qt.Key_Tab):
                    event = QKeyEvent(QEvent.ShortcutOverride, key, Qt.ControlModifier)
                    event.ignore()
                    self.assertFalse(isolated.tab._handle_editor_shortcut_event(edit, event))
                    self.assertFalse(event.isAccepted())
                    _send_key_event(edit, QEvent.KeyPress, key, Qt.ControlModifier)
                close_tab.assert_not_called()
                open_tabs.assert_not_called()
        finally:
            isolated.close()
            isolated.deleteLater()
            self.app.processEvents()

    def test_no_application_or_window_shortcuts_registered(self):
        disallowed = (Qt.ApplicationShortcut, Qt.WindowShortcut)
        for act in self.editor.findChildren(QAction):
            if act.shortcut() and not act.shortcut().isEmpty():
                self.assertNotIn(
                    act.shortcutContext(),
                    disallowed,
                    f'Action {act.objectName()!r} uses global/window shortcut context',
                )
        for sc in self.editor.findChildren(QShortcut):
            if not sc.key().isEmpty():
                self.assertNotIn(
                    sc.context(),
                    disallowed,
                    f'QShortcut {sc.key().toString()!r} uses global/window shortcut context',
                )
        for sc in getattr(self.editor.tab, '_tab_shortcuts', ()):
            self.assertEqual(sc.context(), Qt.WidgetWithChildrenShortcut)

    def test_external_window_ctrl_keypress_is_ignored(self):
        self.editor.show()
        external_widget = QPlainTextEdit()
        external_widget.show()
        self.app.setActiveWindow(external_widget)
        external_widget.setFocus()
        self.app.processEvents()

        try:
            _send_key_event(external_widget, QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier)
            self.assertFalse(self.editor.tab._ctrl_pressed)
            self.assertTrue(all(idx is None for idx in _quick_index_texts(self.editor.tab)))

            # Also verify non-QWidget targets (e.g. QWindow) while external widget holds focus.
            external_window = QWindow()
            _send_key_event(external_window, QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier)
            self.assertFalse(self.editor.tab._ctrl_pressed)
            self.assertTrue(all(idx is None for idx in _quick_index_texts(self.editor.tab)))
        finally:
            external_widget.close()
            external_widget.deleteLater()
            self.app.processEvents()

    def test_docked_host_sibling_vs_editor_focus_ctrl_handling(self):
        host = QMainWindow()
        central = QWidget(host)
        layout = QVBoxLayout(central)
        viewport_sibling = QPlainTextEdit(central)
        dock_container = QWidget(central)
        dock_layout = QVBoxLayout(dock_container)

        self.editor.setParent(dock_container)
        self.editor.setWindowFlags(Qt.Widget)
        dock_layout.addWidget(self.editor)

        layout.addWidget(viewport_sibling)
        layout.addWidget(dock_container)
        host.setCentralWidget(central)
        host.show()
        self.editor.show()
        self.app.setActiveWindow(host)
        self.app.processEvents()

        try:
            # 1. Focus sibling viewport inside the same host QMainWindow: Ctrl must be ignored.
            viewport_sibling.setFocus()
            self.app.processEvents()
            _send_key_event(viewport_sibling, QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier)
            self.assertFalse(self.editor.tab._ctrl_pressed)
            self.assertTrue(all(idx is None for idx in _quick_index_texts(self.editor.tab)))

            # 2. Focus inside MSE editor: Ctrl activates quick tab numbers.
            edit = self.editor.tab.current()
            edit.setFocus()
            self.app.processEvents()
            _send_key_event(edit, QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier)
            self.assertTrue(self.editor.tab._ctrl_pressed)
            self.assertEqual(_quick_index_texts(self.editor.tab)[:2], [1, 2])

            # 3. Moving focus back to sibling viewport clears _ctrl_pressed via FocusOut.
            viewport_sibling.setFocus()
            self.app.processEvents()
            self.assertFalse(self.editor.tab._ctrl_pressed)
            self.assertTrue(all(idx is None for idx in _quick_index_texts(self.editor.tab)))

            # 4. Releasing Ctrl also clears _ctrl_pressed.
            edit.setFocus()
            self.app.processEvents()
            _send_key_event(edit, QEvent.KeyPress, Qt.Key_Control, Qt.ControlModifier)
            self.assertTrue(self.editor.tab._ctrl_pressed)
            _send_key_event(edit, QEvent.KeyRelease, Qt.Key_Control, Qt.NoModifier)
            self.assertFalse(self.editor.tab._ctrl_pressed)
            self.assertTrue(all(idx is None for idx in _quick_index_texts(self.editor.tab)))
        finally:
            self.editor.setParent(None)
            host.close()
            host.deleteLater()
            self.app.processEvents()

    def test_open_tabs_and_recent_files_shortcuts_are_widget_scoped(self):
        self.assertEqual(
            self.editor._open_tabs_sc.context(),
            Qt.WidgetWithChildrenShortcut,
        )
        self.assertEqual(
            self.editor._recent_files_sc.context(),
            Qt.WidgetWithChildrenShortcut,
        )

        self.editor.show()
        self.editor.showOpenTabs()
        popup = self.editor.generic_symbol_widget
        self.assertTrue(popup.isVisible())
        popup_shortcuts = popup.findChildren(QShortcut)
        popup_keys = {sc.key().toString(): sc.context() for sc in popup_shortcuts}
        self.assertEqual(popup_keys.get('Ctrl+Tab'), Qt.WidgetWithChildrenShortcut)
        self.assertEqual(popup_keys.get('Ctrl+Shift+Tab'), Qt.WidgetWithChildrenShortcut)
        popup.reject()

        with tempfile.NamedTemporaryFile(suffix='.py', delete=False) as tmp:
            tmp_path = tmp.name
        try:
            self.editor._current_settings['recent_files'] = [tmp_path]
            self.editor.showRecentFiles()
            popup = self.editor.generic_symbol_widget
            self.assertTrue(popup.isVisible())
            popup_keys = {
                sc.key().toString(): sc.context()
                for sc in popup.findChildren(QShortcut)
            }
            self.assertEqual(popup_keys.get('Ctrl+P'), Qt.WidgetWithChildrenShortcut)
            popup.reject()
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def test_ctrl_tab_overrides_host_application_shortcut_only_when_focused(self):
        host = QMainWindow()
        central = QWidget(host)
        layout = QVBoxLayout(central)
        viewport_sibling = QPlainTextEdit(central)
        dock_container = QWidget(central)
        dock_layout = QVBoxLayout(dock_container)

        host_action = QAction('Host Ctrl+Tab', host)
        host_action.setShortcut('Ctrl+Tab')
        host_action.setShortcutContext(Qt.ApplicationShortcut)
        host.addAction(host_action)

        self.editor.setParent(dock_container)
        self.editor.setWindowFlags(Qt.Widget)
        dock_layout.addWidget(self.editor)

        layout.addWidget(viewport_sibling)
        layout.addWidget(dock_container)
        host.setCentralWidget(central)
        host.show()
        self.editor.show()
        self.app.setActiveWindow(host)
        self.app.processEvents()

        try:
            # 1. Focus outside MSE: ShortcutOverride for Ctrl+Tab must NOT be claimed.
            viewport_sibling.setFocus()
            self.app.processEvents()
            outside_override = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_Tab, Qt.ControlModifier)
            outside_override.ignore()
            QApplication.sendEvent(viewport_sibling, outside_override)
            self.assertFalse(outside_override.isAccepted())

            # 2. Focus inside MSE: ShortcutOverride IS accepted and KeyPress opens tabs popup
            # without inserting indentation into the editor.
            edit = self.editor.tab.current()
            edit.setPlainText('')
            edit.setFocus()
            self.app.processEvents()

            inside_override = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_Tab, Qt.ControlModifier)
            inside_override.ignore()
            QApplication.sendEvent(edit, inside_override)
            self.assertTrue(inside_override.isAccepted())

            _send_key_event(edit, QEvent.KeyPress, Qt.Key_Tab, Qt.ControlModifier)
            self.app.processEvents()
            popup = self.editor.generic_symbol_widget
            self.assertIsNotNone(popup)
            self.assertTrue(popup.isVisible())
            self.assertEqual(edit.toPlainText(), '')

            # 3. While popup is open, Ctrl+Tab and Ctrl+Shift+Tab also override ApplicationShortcut
            # and cycle through popup items.
            initial_row = popup.list_widget.currentRow()
            popup_target = QApplication.focusWidget() or popup
            popup_override = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_Tab, Qt.ControlModifier)
            popup_override.ignore()
            QApplication.sendEvent(popup_target, popup_override)
            self.assertTrue(popup_override.isAccepted())

            _send_key_event(popup_target, QEvent.KeyPress, Qt.Key_Tab, Qt.ControlModifier)
            self.assertNotEqual(popup.list_widget.currentRow(), initial_row)

            _send_key_event(
                popup_target,
                QEvent.KeyPress,
                Qt.Key_Backtab,
                Qt.ControlModifier | Qt.ShiftModifier,
            )
            self.assertEqual(popup.list_widget.currentRow(), initial_row)
            popup.reject()
        finally:
            self.editor.setParent(None)
            host.close()
            host.deleteLater()
            self.app.processEvents()

    def test_ctrl_w_overrides_host_application_shortcut_only_when_focused(self):
        host = QMainWindow()
        central = QWidget(host)
        layout = QVBoxLayout(central)
        viewport_sibling = QPlainTextEdit(central)
        dock_container = QWidget(central)
        dock_layout = QVBoxLayout(dock_container)

        host_action = QAction('Host Ctrl+W', host)
        host_action.setShortcut('Ctrl+W')
        host_action.setShortcutContext(Qt.ApplicationShortcut)
        host.addAction(host_action)

        self.editor.setParent(dock_container)
        self.editor.setWindowFlags(Qt.Widget)
        dock_layout.addWidget(self.editor)

        layout.addWidget(viewport_sibling)
        layout.addWidget(dock_container)
        host.setCentralWidget(central)
        host.show()
        self.editor.show()
        self.app.setActiveWindow(host)
        self.app.processEvents()

        try:
            initial_count = self.editor.tab.count()
            self.assertGreaterEqual(initial_count, 2)

            # 1. Focus outside MSE: ShortcutOverride for Ctrl+W must NOT be claimed.
            viewport_sibling.setFocus()
            self.app.processEvents()
            outside_override = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_W, Qt.ControlModifier)
            outside_override.ignore()
            QApplication.sendEvent(viewport_sibling, outside_override)
            self.assertFalse(outside_override.isAccepted())
            self.assertEqual(self.editor.tab.count(), initial_count)

            # 2. Focus inside MSE: ShortcutOverride IS accepted and KeyPress closes current tab.
            edit = self.editor.tab.current()
            edit.setFocus()
            self.app.processEvents()

            inside_override = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_W, Qt.ControlModifier)
            inside_override.ignore()
            QApplication.sendEvent(edit, inside_override)
            self.assertTrue(inside_override.isAccepted())

            _send_key_event(edit, QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier)
            self.app.processEvents()
            self.assertEqual(self.editor.tab.count(), initial_count - 1)
        finally:
            self.editor.setParent(None)
            host.close()
            host.deleteLater()
            self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
