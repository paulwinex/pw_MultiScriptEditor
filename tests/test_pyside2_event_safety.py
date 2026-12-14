import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from multi_script_editor.vendor.Qt.QtCore import QEvent, QPoint, Qt
from multi_script_editor.vendor.Qt.QtGui import QContextMenuEvent
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMenu, QPlainTextEdit, QWidget
from multi_script_editor.widgets.explorerWidget import FileBrowserTree
from multi_script_editor.widgets.inputWidget import inputClass
from multi_script_editor.widgets.numBarWidget import lineNumberBarClass
from multi_script_editor.widgets.outputWidget import outputClass
from multi_script_editor.widgets.tabWidget import tabWidgetClass


class TestPySide2EventSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tab_widget_event_filter_ignores_mouse_event_without_button(self):
        parent = QWidget()
        tabs = tabWidgetClass(parent)
        try:
            for event_type in (
                QEvent.MouseButtonPress,
                QEvent.MouseButtonRelease,
                QEvent.MouseButtonDblClick,
            ):
                event = Mock(spec=["type"])
                event.type.return_value = event_type
                self.assertFalse(tabs.eventFilter(parent, event))
        finally:
            self.app.removeEventFilter(tabs)
            tabs.deleteLater()
            parent.deleteLater()

    def test_tab_widget_event_filter_ignores_key_events_without_key_or_modifiers(self):
        parent = QWidget()
        tabs = tabWidgetClass(parent)
        try:
            for event_type in (
                QEvent.ShortcutOverride,
                QEvent.KeyPress,
                QEvent.KeyRelease,
            ):
                event = Mock(spec=["type", "modifiers"])
                event.type.return_value = event_type
                event.modifiers.return_value = Qt.ControlModifier
                self.assertFalse(tabs.eventFilter(parent, event))

                plain_event = Mock(spec=["type"])
                plain_event.type.return_value = event_type
                self.assertFalse(tabs.eventFilter(parent, plain_event))
        finally:
            self.app.removeEventFilter(tabs)
            tabs.deleteLater()
            parent.deleteLater()

    def test_input_mouse_press_ignores_context_menu_event(self):
        editor = inputClass(None)
        try:
            event = QContextMenuEvent(
                QContextMenuEvent.Mouse,
                QPoint(1, 1),
                QPoint(10, 10),
                Qt.ControlModifier,
            )
            editor.mousePressEvent(event)
            self.assertFalse(editor.multi_cursor_manager.has_cursors())
        finally:
            editor.deleteLater()

    def test_file_browser_tree_and_num_bar_mouse_press_ignore_context_menu_event(self):
        tree = FileBrowserTree()
        editor = inputClass(None)
        num_bar = lineNumberBarClass(editor)
        try:
            initial_pressed_index = tree._pressed_index
            event = QContextMenuEvent(
                QContextMenuEvent.Mouse,
                QPoint(1, 1),
                QPoint(10, 10),
            )
            tree.mousePressEvent(event)
            self.assertEqual(tree._pressed_index, initial_pressed_index)
            num_bar.mousePressEvent(event)
        finally:
            num_bar.deleteLater()
            editor.deleteLater()
            tree.deleteLater()

    def test_input_create_standard_context_menu_handles_deleted_menu(self):
        editor = inputClass(None)
        try:
            fake_menu = Mock(spec=QMenu)
            fake_menu.actions.side_effect = RuntimeError(
                "Internal C++ object (PySide2.QtWidgets.QMenu) already deleted."
            )
            with patch.object(QPlainTextEdit, "createStandardContextMenu", return_value=fake_menu):
                self.assertIsNone(editor.createStandardContextMenu())
        finally:
            editor.deleteLater()

    def test_input_context_menu_handles_deleted_qmenu_runtime_error(self):
        editor = inputClass(None)
        try:
            editor.setPlainText("hello")
            editor.selectAll()
            real_menu = QMenu(editor)
            fallback_menu = editor._build_fallback_context_menu()
            fallback_menu.exec_ = Mock(return_value=None)
            with (
                patch.object(editor, "createStandardContextMenu", return_value=real_menu),
                patch.object(
                    real_menu,
                    "actions",
                    side_effect=RuntimeError(
                        "Internal C++ object (PySide2.QtWidgets.QMenu) already deleted."
                    ),
                ) as mock_actions,
                patch.object(editor, "_build_fallback_context_menu", return_value=fallback_menu),
                patch.object(real_menu, "deleteLater") as mock_delete_later,
            ):
                event = QContextMenuEvent(
                    QContextMenuEvent.Mouse,
                    QPoint(1, 1),
                    QPoint(10, 10),
                )
                editor.contextMenuEvent(event)
                mock_actions.assert_called()
                mock_delete_later.assert_called_once_with()
                fallback_menu.exec_.assert_called_once_with(QPoint(10, 10))
                action_texts = [a.text() for a in fallback_menu.actions()]
                for expected in ("Selection to tab", "Cut", "Copy", "Paste", "Select All"):
                    self.assertIn(expected, action_texts)
        finally:
            editor.deleteLater()

    def test_input_context_menu_without_selection_falls_back_when_menu_deleted(self):
        editor = inputClass(None)
        try:
            editor.setPlainText("hello")
            self.assertFalse(editor.textCursor().hasSelection())
            real_menu = QMenu(editor)
            fallback_menu = editor._build_fallback_context_menu()
            fallback_menu.exec_ = Mock(return_value=None)
            with (
                patch.object(editor, "createStandardContextMenu", return_value=real_menu),
                patch.object(
                    real_menu,
                    "actions",
                    side_effect=RuntimeError(
                        "Internal C++ object (PySide2.QtWidgets.QMenu) already deleted."
                    ),
                ) as mock_actions,
                patch.object(editor, "_build_fallback_context_menu", return_value=fallback_menu),
                patch.object(real_menu, "deleteLater") as mock_delete_later,
            ):
                event = QContextMenuEvent(
                    QContextMenuEvent.Mouse,
                    QPoint(1, 1),
                    QPoint(10, 10),
                )
                editor.contextMenuEvent(event)
                mock_actions.assert_called()
                mock_delete_later.assert_called_once_with()
                fallback_menu.exec_.assert_called_once_with(QPoint(10, 10))
                action_texts = [a.text() for a in fallback_menu.actions()]
                for expected in ("Cut", "Copy", "Paste", "Select All"):
                    self.assertIn(expected, action_texts)
        finally:
            editor.deleteLater()

    def test_input_context_menu_falls_back_when_exec_raises_runtime_error(self):
        editor = inputClass(None)
        try:
            editor.setPlainText("hello")
            self.assertFalse(editor.textCursor().hasSelection())
            real_menu = QMenu(editor)
            fallback_menu = editor._build_fallback_context_menu()
            fallback_menu.exec_ = Mock(return_value=None)
            with (
                patch.object(editor, "createStandardContextMenu", return_value=real_menu),
                patch.object(
                    real_menu,
                    "exec_",
                    side_effect=RuntimeError(
                        "Internal C++ object (PySide2.QtWidgets.QMenu) already deleted."
                    ),
                ),
                patch.object(editor, "_build_fallback_context_menu", return_value=fallback_menu),
            ):
                event = QContextMenuEvent(
                    QContextMenuEvent.Mouse,
                    QPoint(1, 1),
                    QPoint(10, 10),
                )
                editor.contextMenuEvent(event)
                fallback_menu.exec_.assert_called_once_with(QPoint(10, 10))
        finally:
            editor.deleteLater()

    def test_input_context_menu_without_global_pos_uses_cursor_pos(self):
        editor = inputClass(None)
        try:
            real_menu = QMenu(editor)
            event = Mock(spec=["type"])
            with (
                patch.object(editor, "createStandardContextMenu", return_value=real_menu),
                patch.object(real_menu, "exec_") as mock_exec,
                patch("multi_script_editor.core.base_text_widget.QCursor.pos", return_value=QPoint(42, 84)),
            ):
                editor.contextMenuEvent(event)
                mock_exec.assert_called_once_with(QPoint(42, 84))
        finally:
            editor.deleteLater()

    def test_input_context_menu_parents_temp_actions_to_menu_and_schedules_delete_later(self):
        editor = inputClass(None)
        try:
            editor.setPlainText("hello")
            editor.selectAll()
            real_menu = QMenu(editor)
            with (
                patch.object(editor, "createStandardContextMenu", return_value=real_menu),
                patch.object(real_menu, "exec_") as mock_exec,
                patch.object(real_menu, "deleteLater") as mock_delete_later,
            ):
                event = QContextMenuEvent(
                    QContextMenuEvent.Mouse,
                    QPoint(1, 1),
                    QPoint(10, 10),
                )
                editor.contextMenuEvent(event)
                mock_exec.assert_called_once()
                mock_delete_later.assert_called_once_with()
                sel_actions = [
                    act for act in real_menu.actions() if act.text() == "Selection to tab"
                ]
                self.assertEqual(len(sel_actions), 1)
                self.assertIs(sel_actions[0].parent(), real_menu)
        finally:
            editor.deleteLater()

    def test_output_context_menu_handles_deleted_qmenu_runtime_error(self):
        output = outputClass()
        try:
            fake_menu = Mock(spec=QMenu)
            fake_menu.actions.side_effect = RuntimeError(
                "Internal C++ object (PySide2.QtWidgets.QMenu) already deleted."
            )
            fallback_menu = output._build_fallback_context_menu()
            fallback_menu.exec_ = Mock(return_value=None)
            with (
                patch.object(output, "createStandardContextMenu", return_value=fake_menu),
                patch.object(output, "_build_fallback_context_menu", return_value=fallback_menu),
            ):
                event = QContextMenuEvent(
                    QContextMenuEvent.Mouse,
                    QPoint(1, 1),
                    QPoint(10, 10),
                )
                output.contextMenuEvent(event)
            fake_menu.actions.assert_called()
            fake_menu.exec_.assert_not_called()
            fake_menu.deleteLater.assert_called_once_with()
            fallback_menu.exec_.assert_called_once_with(QPoint(10, 10))
            action_texts = [a.text() for a in fallback_menu.actions()]
            for expected in ("Copy", "Select All", "Output to tab", "Save output to..."):
                self.assertIn(expected, action_texts)
        finally:
            output.deleteLater()


if __name__ == "__main__":
    unittest.main()
