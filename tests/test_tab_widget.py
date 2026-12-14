import importlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtCore import QEvent, Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QFont, QKeyEvent  # noqa: E402
from multi_script_editor.vendor.Qt.QtTest import QTest  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import (  # noqa: E402
    QApplication,
    QMessageBox,
    QLabel,
    QPlainTextEdit,
    QMenu,
    QTabBar,
    QToolButton,
    QWidget,
)
from multi_script_editor.core.session_model import (  # noqa: E402
    get_restored_modified_state,
    get_session_editor_state,
    prepare_tabs_for_session_save,
)
from multi_script_editor.widgets.breadcrumbsWidget import BreadcrumbItemWidget  # noqa: E402
from multi_script_editor.widgets.tabWidget import TabCloseButton, tabWidgetClass  # noqa: E402
from multi_script_editor.widgets.inputWidget import inputClass  # noqa: E402


class ReloadEditor(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.restore_file_state = Mock()

    def addText(self, text):
        self.setPlainText(text)


class RecentFilesParent(QWidget):
    def __init__(self):
        super().__init__()
        self.recent_files = []

    def addRecentFile(self, file_path):
        self.recent_files.append(file_path)


class GitParent(QWidget):
    def __init__(self):
        super().__init__()
        self._version_control_enabled = True


class StatusParent(QWidget):
    def __init__(self):
        super().__init__()
        self.updateDocumentStatusBarInfo = Mock()


class TabWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        exception_hook = patch('sys.excepthook')
        unhandled_exception = exception_hook.start()
        self.addCleanup(exception_hook.stop)
        self.addCleanup(unhandled_exception.assert_not_called)

    def test_corner_buttons_use_toolbar_button_styling(self):
        tabs = tabWidgetClass()

        self.assertIsInstance(tabs.toggleExplorer_btn, QToolButton)
        self.assertEqual(
            len(tabs.corner_widget.findChildren(QToolButton)),
            2,
        )
        tabs.deleteLater()

    def test_pyside6_tab_button_reserves_trailing_spacing(self):
        with patch("multi_script_editor.widgets.tabWidget.vendor.Qt.IsPySide6", False):
            qt5_button = TabCloseButton()
        with patch("multi_script_editor.widgets.tabWidget.vendor.Qt.IsPySide6", True):
            qt6_button = TabCloseButton()

        self.assertEqual(qt5_button.width(), 16)
        self.assertEqual(qt6_button.width(), 20)
        self.assertEqual(qt6_button._right_spacing, 4)
        qt5_button.deleteLater()
        qt6_button.deleteLater()

    def test_get_tab_text_uses_editor_document_cache(self):
        tabs = tabWidgetClass()
        container = QWidget()
        container.file_path = None
        container.edit = Mock()
        container.edit._document_text.return_value = "cached text"
        container.edit.toPlainText.return_value = "uncached text"
        tabs.blockSignals(True)
        tabs.addTab(container, "cached.py")
        tabs.blockSignals(False)

        self.assertEqual(tabs.getTabText(0), "cached text")
        container.edit._document_text.assert_called_once_with()
        container.edit.toPlainText.assert_not_called()

    def test_get_current_text_uses_editor_document_cache(self):
        tabs = tabWidgetClass()
        container = QWidget()
        container.file_path = None
        container.edit = Mock()
        container.edit._document_text.return_value = "cached text"
        container.edit.toPlainText.return_value = "uncached text"
        tabs.blockSignals(True)
        tabs.addTab(container, "cached.py")
        tabs.blockSignals(False)

        self.assertEqual(tabs.getCurrentText(), "cached text")
        container.edit._document_text.assert_called_once_with()
        container.edit.toPlainText.assert_not_called()
        tabs.deleteLater()

    def test_get_tab_text_supports_plain_text_editors(self):
        tabs = tabWidgetClass()
        container = QWidget()
        container.file_path = None
        container.edit = QPlainTextEdit(container)
        container.edit.setPlainText("plain text")
        tabs.blockSignals(True)
        tabs.addTab(container, "plain.py")
        tabs.blockSignals(False)

        self.assertEqual(tabs.getTabText(0), "plain text")

    def test_markdown_preview_uses_editor_document_cache(self):
        editor = type("EditorStub", (), {})()
        editor._document_text = Mock(return_value="# Cached")

        with patch(
            "multi_script_editor.widgets.inputWidget.MarkdownPreviewEdit",
        ) as preview_class:
            inputClass.show_markdown_preview(editor)

        preview_class.assert_called_once_with(editor)
        editor._document_text.assert_called_once_with()
        preview_class.return_value.setMarkdown.assert_called_once_with(
            "# Cached"
        )

    def test_delete_file_closes_without_unsaved_confirmation(self):
        tabs = tabWidgetClass()
        container = QWidget()
        container.file_path = str(PROJECT_ROOT / "deleted.py")
        container.edit = QPlainTextEdit(container)
        container.edit.completer = type(
            "CompleterStub",
            (),
            {"hideMe": lambda self: None},
        )()
        container.edit.setPlainText("unsaved text")
        container.edit.document().setModified(True)
        tabs.addTab(container, "deleted.py")
        close_state = []

        def capture_close(index):
            close_state.append(
                (
                    container.file_path,
                    container.edit.document().isModified(),
                )
            )

        tabs.closeTab = capture_close
        def confirm_delete(msg_box):
            self.assertEqual(
                msg_box.defaultButton(),
                msg_box.button(QMessageBox.No),
            )
            return QMessageBox.Yes

        with (
            patch.object(QMessageBox, "exec_", new=confirm_delete),
            patch("multi_script_editor.widgets.tabWidget.os.path.exists", return_value=True),
            patch("multi_script_editor.widgets.tabWidget.os.remove") as remove_file,
        ):
            tabs.deleteFile(0)

        remove_file.assert_called_once_with(container.file_path)
        self.assertEqual(close_state, [(container.file_path, False)])
        tabs.deleteLater()

    def test_question_defaults_to_yes(self):
        tabs = tabWidgetClass()
        default_button = []

        def capture_default(msg_box):
            default_button.append(msg_box.defaultButton().text())
            return 0

        with patch.object(QMessageBox, "exec_", new=capture_default):
            tabs.yes_no_question("Continue?")

        self.assertEqual(default_button, ["Yes"])
        tabs.deleteLater()

    def test_close_modified_tab_defaults_to_no(self):
        tabs = tabWidgetClass()
        container = QWidget()
        container.edit = QPlainTextEdit(container)
        container.edit.restore_file_state = Mock()
        container.edit.setPlainText("unsaved")
        tabs.addTab(container, "New Tab")
        tabs.yes_no_question = Mock(return_value=False)

        tabs.closeTab(0)

        tabs.yes_no_question.assert_called_once_with(
            "Close this tab without saving?\nNew Tab",
            QMessageBox.No,
        )
        self.assertEqual(tabs.count(), 1)
        tabs.deleteLater()

    def test_update_all_git_statuses_uses_batch_query(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            parent = GitParent()
            tabs = tabWidgetClass(parent)
            first_path = str(Path(temp_dir) / "first.py")
            second_path = str(Path(temp_dir) / "second.py")
            Path(first_path).write_text("", encoding="utf-8")
            Path(second_path).write_text("", encoding="utf-8")

            tabs.blockSignals(True)
            containers = []
            for file_path in (first_path, second_path):
                container = QWidget()
                container.file_path = file_path
                container.edit = QPlainTextEdit(container)
                tabs.addTab(container, Path(file_path).name)
                containers.append(container)
            tabs.blockSignals(False)

            statuses = {}
            for file_path in (first_path, second_path):
                statuses[os.path.normcase(os.path.abspath(file_path))] = {
                    "in_repo": True,
                    "branch": "develop",
                    "status_code": "CLEAN",
                    "status_text": "Clean",
                }

            with (
                patch(
                    "multi_script_editor.widgets.tabWidget.GitManager.get_files_status",
                    return_value=statuses,
                ) as get_files_status,
                patch(
                    "multi_script_editor.widgets.tabWidget.GitManager.get_file_status",
                ) as get_file_status,
            ):
                tabs.update_all_tabs_git_status()

            get_files_status.assert_called_once_with(
                [first_path, second_path]
            )
            get_file_status.assert_not_called()
            self.assertEqual(
                containers[0]._git_status_info,
                statuses[os.path.normcase(os.path.abspath(first_path))],
            )
            tabs.deleteLater()
            parent.deleteLater()

    def test_session_state_keeps_text_for_modified_editor(self):
        container = QWidget()
        container.edit = QPlainTextEdit(container)
        container.edit.setPlainText("modified text")
        container.edit.document().setModified(True)

        text, modified = get_session_editor_state(
            container.edit,
            container.edit.toPlainText(),
        )

        self.assertEqual(text, "modified text")
        self.assertTrue(modified)
        container.deleteLater()

    def test_session_state_marks_unmodified_editor_as_clean(self):
        container = QWidget()
        container.edit = QPlainTextEdit(container)
        container.edit.setPlainText("disk text")
        container.edit.document().setModified(False)

        text, modified = get_session_editor_state(
            container.edit,
            container.edit.toPlainText(),
        )

        self.assertEqual(text, "disk text")
        self.assertFalse(modified)
        container.deleteLater()

    def test_session_state_preserves_deferred_modified_text(self):
        container = QWidget()
        container.edit = QPlainTextEdit(container)
        container.edit.needs_loading_text = "deferred changes"
        container.edit.needs_loading_modified = True

        text, modified = get_session_editor_state(
            container.edit,
            container.edit.toPlainText(),
        )

        self.assertEqual(text, "deferred changes")
        self.assertTrue(modified)
        container.deleteLater()

    def test_restored_untitled_tab_starts_clean(self):
        self.assertFalse(get_restored_modified_state(None, True))

    def test_restored_file_tab_preserves_modified_state(self):
        self.assertTrue(
            get_restored_modified_state("modified.py", True)
        )

    def test_session_save_marks_only_untitled_data_as_clean(self):
        tabs = [
            {'file_path': None, 'text': 'draft', 'modified': True},
            {
                'file_path': 'modified.py',
                'text': 'changes',
                'modified': True,
            },
        ]

        saved_tabs = prepare_tabs_for_session_save(tabs)

        self.assertFalse(saved_tabs[0]['modified'])
        self.assertTrue(saved_tabs[1]['modified'])
        self.assertTrue(tabs[0]['modified'])

    def test_session_save_clears_only_untitled_tab_indicator(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)

        untitled = QWidget()
        untitled.file_path = None
        untitled.edit = QPlainTextEdit(untitled)
        untitled.edit.needs_loading_modified = True
        untitled.edit.document().setModified(True)
        untitled._custom_close_btn = TabCloseButton(untitled)
        untitled._custom_close_btn.set_dirty(True)
        tabs.addTab(untitled, "New Tab")

        file_tab = QWidget()
        file_tab.file_path = "modified.py"
        file_tab.edit = QPlainTextEdit(file_tab)
        file_tab.edit.document().setModified(True)
        tabs.addTab(file_tab, "modified.py")
        tabs.blockSignals(False)

        tabs.mark_untitled_tabs_session_saved()

        self.assertFalse(untitled.edit.needs_loading_modified)
        self.assertFalse(untitled.edit.document().isModified())
        self.assertFalse(untitled._custom_close_btn._is_dirty)
        self.assertTrue(file_tab.edit.document().isModified())
        tabs.deleteLater()

    def test_reload_file_replaces_text_and_clears_modified_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "reload.py"
            file_path.write_text("new\nfile content", encoding="utf-8")
            tabs = tabWidgetClass()
            container = QWidget()
            container.file_path = str(file_path)
            container.edit = ReloadEditor(container)
            container.edit.completer = type(
                "CompleterStub",
                (),
                {"hideMe": lambda self: None},
            )()
            container.edit.setPlainText("old\nmodified content")
            tabs.addTab(container, "reload.py")
            block = container.edit.document().findBlockByNumber(1)
            cursor = container.edit.textCursor()
            cursor.setPosition(block.position() + 2)
            container.edit.setTextCursor(cursor)
            container.edit.document().setModified(True)
            tabs.yes_no_question = lambda *args, **kwargs: True

            tabs.reloadFile(0)

            cursor = container.edit.textCursor()
            self.assertEqual(container.edit.toPlainText(), "new\nfile content")
            self.assertFalse(container.edit.document().isModified())
            self.assertFalse(container.edit.document().isUndoAvailable())
            self.assertEqual(cursor.blockNumber(), 1)
            self.assertEqual(cursor.columnNumber(), 2)
            tabs.deleteLater()

    def test_reload_clean_tab_reads_external_file_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "external.py"
            file_path.write_text("external change", encoding="utf-8")
            tabs = tabWidgetClass()
            tabs.blockSignals(True)
            container = QWidget()
            container.file_path = str(file_path)
            container.edit = ReloadEditor(container)
            container.edit.setPlainText("previous disk content")
            container.edit.document().setModified(False)
            tabs.addTab(container, "external.py")
            tabs.blockSignals(False)

            tabs.reloadFile(0)

            self.assertEqual(
                container.edit.toPlainText(),
                "external change",
            )
            self.assertFalse(container.edit.document().isModified())
            tabs.deleteLater()

    def test_reload_refreshes_status_only_for_current_tab(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            parent = StatusParent()
            tabs = tabWidgetClass(parent)
            editors = []
            for index, text in enumerate(("one\ntwo", "one\ntwo\nthree")):
                file_path = Path(temp_dir) / ("reload_%d.py" % index)
                file_path.write_text(text, encoding="utf-8")
                container = QWidget()
                container.file_path = str(file_path)
                container.edit = ReloadEditor(container)
                tabs.addTab(container, file_path.name)
                editors.append(container.edit)
            tabs.setCurrentIndex(0)

            tabs.reloadFile(0)

            parent.updateDocumentStatusBarInfo.assert_called_once_with()
            self.assertEqual(editors[0].document().blockCount(), 2)
            parent.updateDocumentStatusBarInfo.reset_mock()

            tabs.reloadFile(1)

            parent.updateDocumentStatusBarInfo.assert_not_called()
            self.assertEqual(editors[1].document().blockCount(), 3)
            self.app.removeEventFilter(tabs)
            tabs.deleteLater()
            parent.deleteLater()

    def test_reload_file_shortcut_reloads_current_tab(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "shortcut.py"
            file_path.write_text("reloaded", encoding="utf-8")
            tabs = tabWidgetClass()
            tabs.blockSignals(True)
            container = QWidget()
            container.file_path = str(file_path)
            container.edit = ReloadEditor(container)
            container.edit.setPlainText("old")
            tabs.addTab(container, "shortcut.py")
            tabs.blockSignals(False)

            self.assertEqual(
                tabs.reload_file_shortcut.key().toString(),
                "Ctrl+Alt+Shift+L",
            )
            self.assertEqual(
                tabs.reload_file_shortcut.context(),
                Qt.WidgetWithChildrenShortcut,
            )
            tabs.reload_file_shortcut.activated.emit()

            self.assertEqual(container.edit.toPlainText(), "reloaded")
            tabs.deleteLater()

    def test_reload_file_menu_action_shows_shortcut(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        container = QWidget()
        container.file_path = str(PROJECT_ROOT / "menu.py")
        container.edit = QPlainTextEdit(container)
        tabs.addTab(container, "menu.py")
        tabs.blockSignals(False)
        actions = []

        menu = QMenu(tabs)
        with patch(
            "multi_script_editor.widgets.tabWidget.QMenu",
            return_value=menu,
        ), patch.object(menu, "exec_", lambda *_args: actions.extend(menu.actions())):
            tabs.openMenu()

        reload_action = next(
            action for action in actions if action.text() == "Reload file"
        )
        self.assertEqual(
            reload_action.shortcut().toString(),
            "Ctrl+Alt+Shift+L",
        )
        tabs.deleteLater()

    def test_file_tab_needs_saving_in_loaded_and_deferred_states(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        container = QWidget()
        container.file_path = str(PROJECT_ROOT / "modified.py")
        container.edit = QPlainTextEdit(container)
        tabs.addTab(container, "modified.py")

        self.assertFalse(tabs.tabNeedsSaving(0))
        container.edit.document().setModified(True)
        self.assertTrue(tabs.tabNeedsSaving(0))
        container.edit.needs_loading_modified = False
        self.assertFalse(tabs.tabNeedsSaving(0))
        container.edit.needs_loading_modified = True
        self.assertTrue(tabs.tabNeedsSaving(0))
        tabs.blockSignals(False)
        tabs.deleteLater()

    def test_quick_tab_indices_keep_tab_geometry_and_buttons(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        buttons = []
        for index in range(12):
            container = QWidget()
            container.edit = QPlainTextEdit(container)
            container.edit.restore_file_state = Mock()
            container.edit.completer = type(
                "CompleterStub",
                (),
                {"hideMe": lambda self: None},
            )()
            tabs.addTab(container, "tab_%02d.py" % index)
            button = TabCloseButton()
            tabs.tabBar().setTabButton(
                index,
                QTabBar.RightSide,
                button,
            )
            buttons.append(button)
        tabs.blockSignals(False)
        tabs.resize(500, 200)
        tabs.show()
        tabs.setCurrentIndex(7)
        self.app.processEvents()
        before = [
            (
                tabs.tabBar().tabRect(index).x(),
                tabs.tabBar().tabRect(index).width(),
            )
            for index in range(tabs.count())
        ]

        tabs.show_tab_numbers(True)
        self.app.processEvents()

        after = [
            (
                tabs.tabBar().tabRect(index).x(),
                tabs.tabBar().tabRect(index).width(),
            )
            for index in range(tabs.count())
        ]
        self.assertEqual(after, before)
        for index, button in enumerate(buttons):
            self.assertIs(
                tabs.tabBar().tabButton(
                    index,
                    QTabBar.RightSide,
                ),
                button,
            )
            expected = index + 1 if index < 9 else None
            self.assertEqual(button._quick_index, expected)

        tabs.show_tab_numbers(False)
        self.app.processEvents()
        self.assertEqual(
            [
                (
                    tabs.tabBar().tabRect(index).x(),
                    tabs.tabBar().tabRect(index).width(),
                )
                for index in range(tabs.count())
            ],
            before,
        )
        tabs.close()
        tabs.deleteLater()

    def test_event_filter_ignores_unrelated_events_immediately(self):
        parent = QWidget()
        parent.quickTabSwitching_act = Mock()
        tabs = tabWidgetClass(parent)
        event = Mock()
        event.type.return_value = QEvent.Paint

        self.assertFalse(tabs.eventFilter(parent, event))
        event.type.assert_called_once_with()
        parent.quickTabSwitching_act.isChecked.assert_not_called()

        self.app.removeEventFilter(tabs)
        tabs.deleteLater()
        parent.deleteLater()

    def test_event_filter_reads_quick_setting_only_for_control_press(self):
        parent = QWidget()
        parent.quickTabSwitching_act = Mock()
        parent.quickTabSwitching_act.isChecked.return_value = True
        tabs = tabWidgetClass(parent)
        tabs.show_tab_numbers = Mock()
        parent.show()
        tabs.show()
        parent.activateWindow()
        tabs.setFocus()
        self.app.processEvents()

        press = QKeyEvent(
            QEvent.KeyPress,
            Qt.Key_Control,
            Qt.ControlModifier,
        )
        release = QKeyEvent(
            QEvent.KeyRelease,
            Qt.Key_Control,
            Qt.NoModifier,
        )

        self.assertFalse(tabs.eventFilter(parent, press))
        self.assertTrue(tabs._ctrl_pressed)
        parent.quickTabSwitching_act.isChecked.assert_called_once_with()
        tabs.show_tab_numbers.assert_called_once_with(True)

        self.assertFalse(tabs.eventFilter(parent, release))
        self.assertFalse(tabs._ctrl_pressed)
        parent.quickTabSwitching_act.isChecked.assert_called_once_with()
        tabs.show_tab_numbers.assert_called_with(False)

        self.app.removeEventFilter(tabs)
        parent.close()
        tabs.deleteLater()
        parent.deleteLater()

    def test_page_navigation_focuses_editor_after_tab_changes(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        containers = []
        for name in ("one.py", "two.py"):
            container = QWidget()
            container.edit = QPlainTextEdit(container)
            container.edit.restore_file_state = Mock()
            tabs.addTab(container, name)
            containers.append(container)
        tabs.blockSignals(False)
        tabs.setCurrentIndex(0)
        tabs.show()
        self.app.processEvents()
        containers[0].edit.setFocus()
        event = QKeyEvent(
            QEvent.KeyPress,
            Qt.Key_PageDown,
            Qt.ControlModifier,
        )

        self.assertFalse(tabs.eventFilter(containers[0].edit, event))
        tabs.setCurrentIndex(1)
        tabs.tabBar().setFocus()
        self.app.processEvents()

        self.assertIs(QApplication.focusWidget(), containers[1].edit)

        self.assertFalse(tabs.eventFilter(containers[1].edit, event))
        tabs.tabBar().setFocus()
        self.app.processEvents()
        self.assertIs(QApplication.focusWidget(), tabs.tabBar())

        self.app.removeEventFilter(tabs)
        tabs.close()
        tabs.deleteLater()

    def test_clicking_tab_focuses_its_editor(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        containers = []
        for name in ("one.py", "two.py"):
            container = QWidget()
            container.edit = QPlainTextEdit(container)
            container.edit.restore_file_state = Mock()
            tabs.addTab(container, name)
            containers.append(container)
        tabs.blockSignals(False)
        tabs.setCurrentIndex(0)
        tabs.resize(500, 300)
        tabs.show()
        self.app.processEvents()
        containers[0].edit.setFocus()

        QTest.mouseClick(
            tabs.tabBar(),
            Qt.LeftButton,
            Qt.NoModifier,
            tabs.tabBar().tabRect(1).center(),
        )
        self.app.processEvents()

        self.assertEqual(tabs.currentIndex(), 1)
        self.assertIs(QApplication.focusWidget(), containers[1].edit)

        self.app.removeEventFilter(tabs)
        tabs.close()
        tabs.deleteLater()

    def test_double_clicking_tab_starts_inline_rename(self):
        tabs = tabWidgetClass()
        container = QWidget()
        container.edit = QPlainTextEdit(container)
        container.edit.restore_file_state = Mock()
        tabs.addTab(container, 'Original')
        tabs.resize(500, 300)
        tabs.show()
        self.app.processEvents()

        QTest.mouseDClick(
            tabs.tabBar(),
            Qt.LeftButton,
            Qt.NoModifier,
            tabs.tabBar().tabRect(0).center(),
        )
        self.app.processEvents()

        rename_edit = getattr(tabs, '_rename_edit', None)
        self.assertIsNotNone(rename_edit)
        self.assertEqual(rename_edit.text(), 'Original')
        rename_edit.setText('Renamed')
        QTest.keyClick(rename_edit, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(tabs.tabText(0), 'Renamed')
        self.assertIs(QApplication.focusWidget(), container.edit)
        self.app.removeEventFilter(tabs)
        tabs.close()
        tabs.deleteLater()

    def test_middle_click_closes_tab_through_event_filter(self):
        tabs = tabWidgetClass()
        for name in ('First', 'Second'):
            container = QWidget()
            container.edit = QPlainTextEdit(container)
            container.edit.restore_file_state = Mock()
            tabs.addTab(container, name)
        tabs.resize(500, 300)
        tabs.show()
        self.app.processEvents()

        QTest.mouseClick(
            tabs.tabBar(),
            Qt.MiddleButton,
            Qt.NoModifier,
            tabs.tabBar().tabRect(0).center(),
        )
        self.app.processEvents()

        self.assertEqual(tabs.count(), 1)
        self.assertEqual(tabs.tabText(0), 'Second')
        self.app.removeEventFilter(tabs)
        tabs.close()
        tabs.deleteLater()

    def test_tab_change_updates_only_previous_and_current_close_buttons(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        buttons = []
        for index in range(3):
            container = QWidget()
            tabs.addTab(container, f"tab_{index}.py")
            button = TabCloseButton()
            container._custom_close_btn = button
            tabs.tabBar().setTabButton(index, QTabBar.RightSide, button)
            buttons.append(button)

        tabs.setCurrentIndex(0)
        tabs._selected_close_button = buttons[0]
        with (
            patch.object(buttons[0], "set_selected") as previous_selected,
            patch.object(buttons[1], "set_selected") as current_selected,
            patch.object(buttons[2], "set_selected") as untouched_selected,
        ):
            tabs.setCurrentIndex(1)
            tabs.update_custom_close_buttons(1)

        previous_selected.assert_called_once_with(False)
        current_selected.assert_called_once_with(True)
        untouched_selected.assert_not_called()
        tabs.blockSignals(False)
        tabs.deleteLater()

    def test_tab_change_hides_only_previous_editor_completer(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        editors = []
        for index in range(3):
            container = QWidget()
            container.edit = QPlainTextEdit(container)
            container.edit.restore_file_state = Mock()
            container.edit.completer = type(
                "CompleterStub",
                (),
                {"hideMe": Mock()},
            )()
            tabs.addTab(container, f"tab_{index}.py")
            editors.append(container.edit)

        tabs._current_editor = editors[0]
        with patch.object(tabs, "update_tab_git_status"):
            tabs.onTabChanged(1)

        editors[0].completer.hideMe.assert_called_once_with()
        editors[1].completer.hideMe.assert_not_called()
        editors[2].completer.hideMe.assert_not_called()
        self.assertIs(tabs._current_editor, editors[1])
        tabs.blockSignals(False)
        tabs.deleteLater()

    def test_tab_change_schedules_lint_for_active_editor(self):
        tabs = tabWidgetClass()
        tabs.blockSignals(True)
        container = QWidget()
        container.edit = QPlainTextEdit(container)
        container.edit.restore_file_state = Mock()
        container.edit._lint_timer = Mock()
        tabs.addTab(container, "tab.py")

        with patch.object(tabs, "update_tab_git_status"):
            tabs.onTabChanged(0)

        container.edit._lint_timer.start.assert_called_once_with(0)
        tabs.blockSignals(False)
        tabs.deleteLater()

    def test_new_tab_initializes_font_and_highlighter_once(self):
        parent = QWidget()
        settings_model = Mock()
        settings = {
            "theme": "Multi Script Editor",
            "show_whitespace": False,
            "wrap": False,
            "font": {
                "family": "Courier New",
                "pointSize": 11,
            },
        }
        settings_model.read_settings.return_value = settings
        parent._presenter = type(
            "PresenterStub",
            (),
            {"settings_model": settings_model},
        )()
        parent._current_settings = settings
        parent._current_colors_cache = {
            "window": (30, 30, 30),
            "tab_selected_text": (220, 220, 220),
        }
        parent._current_editor_style_cache = "cached-editor-style"
        parent.current_outline_font = QFont("Courier New", 11)
        tabs = tabWidgetClass(parent)
        font_calls = []
        highlighter_calls = []
        original_font = inputClass.set_start_font
        original_highlighter = inputClass.applyHightLighter

        def count_font(editor, *args, **kwargs):
            font_calls.append((args, kwargs))
            return original_font(editor, *args, **kwargs)

        def count_highlighter(editor, *args, **kwargs):
            highlighter_calls.append((args, kwargs))
            return original_highlighter(editor, *args, **kwargs)

        with (
            patch.object(inputClass, "set_start_font", count_font),
            patch.object(
                inputClass,
                "applyHightLighter",
                count_highlighter,
            ),
        ):
            tabs.addNewTab(
                "example.json",
                file_path=str(PROJECT_ROOT / "example.json"),
            )

        self.assertEqual(len(font_calls), 1)
        self.assertEqual(len(highlighter_calls), 1)
        self.assertEqual(
            highlighter_calls[0][1].get("ext"),
            ".json",
        )
        self.assertIs(
            highlighter_calls[0][1].get("colors"),
            parent._current_colors_cache,
        )
        self.assertEqual(
            highlighter_calls[0][1].get("style"),
            parent._current_editor_style_cache,
        )
        self.assertEqual(font_calls[0][0], (settings["font"],))
        breadcrumb_buttons = tabs.currentWidget().breadcrumbs.findChildren(
            BreadcrumbItemWidget,
        )
        self.assertTrue(breadcrumb_buttons)
        self.assertEqual(
            breadcrumb_buttons[-1].font().family(),
            parent.current_outline_font.family(),
        )
        self.assertEqual(
            breadcrumb_buttons[-1].font().pointSize(),
            parent.current_outline_font.pointSize(),
        )
        settings_model.read_settings.assert_called_once_with()
        tabs.deleteLater()
        parent.deleteLater()

    def test_background_tab_does_not_take_focus(self):
        parent = QWidget()
        tabs = tabWidgetClass(parent)

        with patch.object(inputClass, "setFocus") as set_focus:
            tabs.addNewTab("Background", make_current=False)
            set_focus.assert_not_called()

            tabs.addNewTab("Foreground", make_current=True)
            set_focus.assert_called_once_with()

        tabs.deleteLater()
        parent.deleteLater()

    def test_empty_untitled_tab_shows_breadcrumb_indicator(self):
        tabs = tabWidgetClass()

        tabs.addNewTab("New Tab")

        breadcrumbs = tabs.currentWidget().breadcrumbs
        self.assertEqual(
            [label.text() for label in breadcrumbs.findChildren(QLabel)],
            [">"],
        )
        tabs.deleteLater()

    def test_duplicate_file_adds_copy_to_recent_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.py"
            source_path.write_text("print('copy')", encoding="utf-8")
            parent = RecentFilesParent()
            tabs = tabWidgetClass(parent)
            tabs.blockSignals(True)
            container = QWidget()
            container.file_path = str(source_path)
            container.edit = QPlainTextEdit(container)
            container.edit.setPlainText("print('copy')")
            tabs.addTab(container, source_path.name)
            tabs.setCurrentIndex(0)
            tabs.blockSignals(False)
            added_tabs = []
            tabs.addNewTab = lambda *args, **kwargs: added_tabs.append(
                (args, kwargs)
            )

            tabs.duplicateTab(0)

            copy_path = Path(temp_dir) / "source (copy).py"
            self.assertTrue(copy_path.exists())
            self.assertEqual(parent.recent_files, [str(copy_path)])
            self.assertEqual(
                added_tabs[0][1]["file_path"],
                str(copy_path),
            )
            tabs.deleteLater()
            parent.deleteLater()

    def test_git_status_cache_is_reused_for_current_tab_ui(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "tracked.py"
            file_path.write_text("value = 1", encoding="utf-8")
            parent = RecentFilesParent()
            parent._version_control_enabled = True
            tabs = tabWidgetClass(parent)
            tabs.blockSignals(True)
            container = QWidget()
            container.file_path = str(file_path)
            container.edit = QPlainTextEdit(container)
            tabs.addTab(container, "tracked.py")
            tabs.blockSignals(False)
            status = {
                "in_repo": True,
                "branch": "main",
                "status_code": "M",
                "status_text": "Modified",
            }

            with patch(
                "multi_script_editor.widgets.tabWidget.GitManager.get_file_status",
                return_value=status,
            ) as get_status:
                first = tabs.update_tab_git_status(0)
                second = tabs.git_status_for_tab(0)

            self.assertEqual(first, status)
            self.assertIs(second, status)
            get_status.assert_called_once_with(str(file_path))
            tabs.deleteLater()
            parent.deleteLater()

    def test_tab_change_reuses_cached_git_status(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            file_paths = [
                Path(temp_dir) / "first.py",
                Path(temp_dir) / "second.py",
            ]
            for file_path in file_paths:
                file_path.write_text("value = 1", encoding="utf-8")
            parent = RecentFilesParent()
            parent._version_control_enabled = True
            tabs = tabWidgetClass(parent)
            tabs.blockSignals(True)
            for file_path in file_paths:
                container = QWidget()
                container.file_path = str(file_path)
                container.edit = QPlainTextEdit(container)
                container.edit.restore_file_state = Mock()
                tabs.addTab(container, file_path.name)
            tabs.blockSignals(False)
            status = {
                "in_repo": True,
                "branch": "main",
                "status_code": "CLEAN",
                "status_text": "Clean",
            }

            with patch(
                "multi_script_editor.widgets.tabWidget.GitManager.get_file_status",
                return_value=status,
            ) as get_status:
                tabs.onTabChanged(0)
                tabs.onTabChanged(1)
                tabs.onTabChanged(0)
                tabs.onTabChanged(1)

            self.assertEqual(
                get_status.call_args_list,
                [
                    unittest.mock.call(str(file_paths[0])),
                    unittest.mock.call(str(file_paths[1])),
                ],
            )
            tabs.deleteLater()
            parent.deleteLater()

    def test_tab_close_button_uses_compact_height(self):
        btn = TabCloseButton()
        self.assertEqual(btn.height(), 16)
        btn.deleteLater()

    def test_blender_show_configures_high_dpi_when_no_qapp(self):
        bpy_stub = types.SimpleNamespace(
            app=types.SimpleNamespace(
                timers=types.SimpleNamespace(
                    is_registered=lambda fn: True,
                    register=lambda *args, **kwargs: None,
                )
            )
        )
        call_order = []
        fake_window = Mock()

        with patch.dict(sys.modules, {"bpy": bpy_stub}):
            blender_mod = importlib.import_module(
                "multi_script_editor.managers._blender"
            )
            blender_mod._blender_app = None
            blender_mod._blender_window = None
            with (
                patch.object(
                    blender_mod.QApplication,
                    "instance",
                    return_value=None,
                ),
                patch.object(
                    blender_mod,
                    "QApplication",
                    wraps=blender_mod.QApplication,
                ) as qapp_cls,
                patch.object(
                    blender_mod.scriptEditor,
                    "_configure_standalone_high_dpi",
                    side_effect=lambda: call_order.append("high_dpi"),
                ) as configure_dpi,
                patch.object(
                    blender_mod.scriptEditor,
                    "create_editor_instance",
                    return_value=fake_window,
                ),
            ):
                qapp_cls.instance.return_value = None
                qapp_cls.side_effect = (
                    lambda *args: call_order.append("qapp") or Mock()
                )
                blender_mod.show()

        configure_dpi.assert_called_once_with()
        self.assertEqual(call_order, ["high_dpi", "qapp"])


if __name__ == "__main__":
    unittest.main()
